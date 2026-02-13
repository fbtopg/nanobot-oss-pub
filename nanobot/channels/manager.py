"""
Channel lifecycle management.
Manages creation, initialization, and lifecycle of all channels.
"""

import logging
import asyncio
from typing import Optional, Type, Dict, Any, List
from dataclasses import dataclass

from .base import Channel

logger = logging.getLogger(__name__)


@dataclass
class ChannelConfig:
    """Configuration for a channel."""
    name: str
    channel_type: str
    enabled: bool = True
    config: dict = None
    priority: int = 0
    
    def __post_init__(self):
        if self.config is None:
            self.config = {}


class ChannelManager:
    """
    Manages the lifecycle of all channels.
    Handles initialization, starting, stopping, and cleanup.
    """
    
    def __init__(self):
        self._channels: Dict[str, Channel] = {}
        self._channel_configs: Dict[str, ChannelConfig] = {}
        self._channel_classes: Dict[str, Type[Channel]] = {}
        self._lock = asyncio.Lock()
        self._started = False
        
    def register_channel_type(
        self, 
        channel_type: str, 
        channel_class: Type[Channel]
    ):
        """
        Register a channel type for instantiation.
        
        Args:
            channel_type: Type identifier (e.g., 'telegram')
            channel_class: Class to instantiate for this type
        """
        self._channel_classes[channel_type] = channel_class
        logger.debug(f"Registered channel type: {channel_type}")
        
    async def add_channel(self, config: ChannelConfig) -> Optional[Channel]:
        """
        Add and initialize a channel.
        
        Args:
            config: Channel configuration
            
        Returns:
            The created channel or None if failed
        """
        if not config.enabled:
            logger.info(f"Channel {config.name} is disabled, skipping")
            return None
            
        if config.channel_type not in self._channel_classes:
            logger.error(f"Unknown channel type: {config.channel_type}")
            return None
            
        async with self._lock:
            if config.name in self._channels:
                logger.warning(f"Channel {config.name} already exists")
                return self._channels[config.name]
                
            try:
                channel_class = self._channel_classes[config.channel_type]
                channel = channel_class(config.name, config.config)
                self._channels[config.name] = channel
                self._channel_configs[config.name] = config
                
                logger.info(f"Added channel: {config.name} ({config.channel_type})")
                return channel
                
            except Exception as e:
                logger.error(f"Failed to initialize channel {config.name}: {e}")
                return None
                
    async def remove_channel(self, name: str) -> bool:
        """
        Remove a channel.
        
        Args:
            name: Channel name
            
        Returns:
            True if removed successfully
        """
        async with self._lock:
            if name not in self._channels:
                return False
                
            channel = self._channels[name]
            
            if channel.is_running:
                try:
                    await channel.stop()
                except Exception as e:
                    logger.error(f"Error stopping channel {name}: {e}")
                    
            del self._channels[name]
            del self._channel_configs[name]
            
            logger.info(f"Removed channel: {name}")
            return True
            
    async def start_all(self):
        """Start all registered channels."""
        self._started = True
        
        # Start all channels concurrently
        tasks = []
        for name, channel in self._channels.items():
            task = asyncio.create_task(
                self._start_channel_safely(channel),
                name=f"start_{name}"
            )
            tasks.append(task)
            
        if tasks:
            results = await asyncio.gather(*tasks, return_exceptions=True)
            success_count = sum(1 for r in results if not isinstance(r, Exception))
            logger.info(f"Started {success_count}/{len(tasks)} channels")
            
    async def _start_channel_safely(self, channel: Channel):
        """Start a single channel with error handling."""
        try:
            await channel.start()
        except Exception as e:
            logger.warning(f"Failed to start channel {channel.name}: {e}")
            
    async def stop_all(self):
        """Stop all channels."""
        self._started = False
        
        # Stop all channels concurrently
        tasks = []
        for name, channel in self._channels.items():
            task = asyncio.create_task(
                self._stop_channel_safely(channel),
                name=f"stop_{name}"
            )
            tasks.append(task)
            
        if tasks:
            results = await asyncio.gather(*tasks, return_exceptions=True)
            success_count = sum(1 for r in results if not isinstance(r, Exception))
            logger.info(f"Stopped {success_count}/{len(tasks)} channels")
            
    async def _stop_channel_safely(self, channel: Channel):
        """Stop a single channel with error handling."""
        try:
            await channel.stop()
        except Exception as e:
            logger.error(f"Error stopping channel {channel.name}: {e}")
            
    def get_channel(self, name: str) -> Optional[Channel]:
        """Get a channel by name."""
        return self._channels.get(name)
        
    def get_all_channels(self) -> dict[str, Channel]:
        """Get all registered channels."""
        return self._channels.copy()
        
    def get_running_channels(self) -> list[str]:
        """Get list of running channel names."""
        return [
            name for name, ch in self._channels.items() 
            if ch.is_running
        ]
        
    def get_channel_stats(self) -> dict[str, dict]:
        """Get statistics for all channels."""
        return {
            name: ch.get_stats() 
            for name, ch in self._channels.items()
        }
        
    async def send_to_channel(
        self, 
        channel_name: str, 
        message: Any
    ) -> bool:
        """
        Send a message to a specific channel.
        
        Args:
            channel_name: Target channel name
            message: Message to send
            
        Returns:
            True if sent successfully
        """
        from .base import OutgoingMessage
        
        channel = self._channels.get(channel_name)
        if not channel:
            logger.error(f"Channel not found: {channel_name}")
            return False
            
        if not channel.is_connected:
            logger.error(f"Channel {channel_name} is not connected")
            return False
            
        try:
            await channel.send(message)
            return True
        except Exception as e:
            logger.error(f"Failed to send message to {channel_name}: {e}")
            return False
            
    async def broadcast(self, message: Any) -> dict[str, bool]:
        """
        Send a message to all connected channels.
        
        Args:
            message: Message to broadcast
            
        Returns:
            Dict of channel_name -> success status
        """
        results = {}
        
        for name, channel in self._channels.items():
            if channel.is_connected:
                try:
                    await channel.send(message)
                    results[name] = True
                except Exception as e:
                    logger.error(f"Broadcast failed for {name}: {e}")
                    results[name] = False
            else:
                results[name] = False
                
        return results

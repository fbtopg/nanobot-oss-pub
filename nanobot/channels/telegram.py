"""
Telegram channel integration.
Supports both webhook and polling modes.
"""

import logging
import asyncio
from typing import Optional, Any
from dataclasses import dataclass

logger = logging.getLogger(__name__)

# Try to import telegram library
try:
    from telegram import Update, Bot
    from telegram.ext import (
        Application, 
        CommandHandler, 
        MessageHandler, 
        ContextTypes,
        filters
    )
    TELEGRAM_AVAILABLE = True
except ImportError:
    TELEGRAM_AVAILABLE = False
    logger.warning("python-telegram-bot not installed. Telegram channel unavailable.")

try:
    from aiohttp import web
    AIOHTTP_AVAILABLE = True
except ImportError:
    AIOHTTP_AVAILABLE = False

from .base import Channel, ChannelState, ChannelMessage, OutgoingMessage


@dataclass
class TelegramConfig:
    """Configuration for Telegram channel."""
    token: str
    mode: str = "polling"  # "polling" or "webhook"
    webhook_url: Optional[str] = None
    webhook_port: int = 8443
    webhook_path: str = "/webhook"
    allowed_updates: list = None
    
    def __post_init__(self):
        if self.allowed_updates is None:
            self.allowed_updates = ["message"]


class TelegramChannel(Channel):
    """
    Telegram bot integration supporting webhook and polling modes.
    
    Webhook mode requires a publicly accessible HTTPS endpoint.
    Polling mode continuously polls for updates.
    """
    
    def __init__(self, name: str, config: Optional[dict] = None):
        super().__init__(name, config)
        
        self._telegram_config: Optional[TelegramConfig] = None
        self._application: Optional[Any] = None
        self._bot: Optional[Any] = None
        self._webhook_server: Optional[Any] = None
        self._runner: Optional[Any] = None
        self._site: Optional[Any] = None
        
        # Try to initialize
        try:
            if not TELEGRAM_AVAILABLE:
                raise ImportError("python-telegram-bot not installed")
                
            tg_config = TelegramConfig(**self._config)
            self._telegram_config = tg_config
            self._application = Application.builder().token(tg_config.token).build()
            self._bot = self._application.bot
            
            # Register handlers
            self._application.add_handler(
                MessageHandler(filters.TEXT & ~filters.COMMAND, self._handle_message)
            )
            self._application.add_handler(
                CommandHandler("start", self._handle_command)
            )
            
            logger.info(f"Telegram channel {name} initialized ({tg_config.mode} mode)")
            
        except Exception as e:
            logger.warning(f"Failed to initialize Telegram channel {name}: {e}")
            self._telegram_config = None
            self._application = None
            self._bot = None
            
    async def connect(self):
        """Connect to Telegram."""
        if not self._application:
            raise RuntimeError("Telegram channel not initialized")
            
        await self._set_state(ChannelState.CONNECTING)
        await self._application.initialize()
        await self._application.start()
        await self._set_state(ChannelState.CONNECTED)
        
        logger.info(f"Telegram channel {self._name} connected")
        
    async def disconnect(self):
        """Disconnect from Telegram."""
        await self._set_state(ChannelState.DISCONNECTED)
        
        if self._telegram_config and self._telegram_config.mode == "webhook":
            # Stop webhook server
            if self._site:
                await self._site.stop()
            if self._runner:
                await self._runner.cleanup()
                
        if self._application:
            await self._application.stop()
            await self._application.shutdown()
            
        logger.info(f"Telegram channel {self._name} disconnected")
        
    async def send(self, message: OutgoingMessage) -> bool:
        """
        Send a message via Telegram.
        
        Args:
            message: Must have chat_id and content (text or dict with media)
            
        Returns:
            True if sent successfully
        """
        if not self._bot:
            logger.error("Telegram bot not initialized")
            return False
            
        try:
            chat_id = message.chat_id
            content = message.content
            
            if isinstance(content, str):
                await self._bot.send_message(
                    chat_id=chat_id,
                    text=content,
                    reply_to_message_id=message.reply_to
                )
            elif isinstance(content, dict):
                # Handle media or structured messages
                msg_type = content.get('type', 'text')
                
                if msg_type == 'text':
                    await self._bot.send_message(
                        chat_id=chat_id,
                        text=content.get('text', ''),
                        reply_to_message_id=message.reply_to,
                        parse_mode=content.get('parse_mode')
                    )
                elif msg_type == 'photo':
                    await self._bot.send_photo(
                        chat_id=chat_id,
                        photo=content.get('photo'),
                        caption=content.get('caption'),
                        reply_to_message_id=message.reply_to
                    )
                elif msg_type == 'document':
                    await self._bot.send_document(
                        chat_id=chat_id,
                        document=content.get('document'),
                        caption=content.get('caption'),
                        reply_to_message_id=message.reply_to
                    )
                else:
                    logger.warning(f"Unknown message type: {msg_type}")
                    return False
            else:
                logger.warning(f"Invalid message content type: {type(content)}")
                return False
                
            return True
            
        except Exception as e:
            logger.error(f"Failed to send Telegram message: {e}")
            return False
            
    async def start_listening(self):
        """Start listening for updates (polling or webhook)."""
        if not self._telegram_config:
            raise RuntimeError("Telegram config not available")
            
        if self._telegram_config.mode == "polling":
            await self._start_polling()
        elif self._telegram_config.mode == "webhook":
            await self._start_webhook()
        else:
            raise ValueError(f"Unknown mode: {self._telegram_config.mode}")
            
    async def _start_polling(self):
        """Start in polling mode."""
        logger.info(f"Starting Telegram polling for {self._name}")
        
        # This blocks until stop is called
        # We run it in a separate task
        asyncio.create_task(self._polling_loop())
        
    async def _polling_loop(self):
        """Polling loop."""
        while self._running:
            try:
                # Run one polling iteration
                # In production, use Application.run_polling
                await asyncio.sleep(1)
            except Exception as e:
                logger.error(f"Polling error: {e}")
                await asyncio.sleep(5)
                
    async def _start_webhook(self):
        """Start in webhook mode."""
        if not AIOHTTP_AVAILABLE:
            raise ImportError("aiohttp required for webhook mode")
            
        config = self._telegram_config
        
        logger.info(f"Starting Telegram webhook for {self._name} on port {config.webhook_port}")
        
        # Create aiohttp app
        app = web.Application()
        app.router.add_post(config.webhook_path, self._webhook_handler)
        
        self._runner = web.AppRunner(app)
        await self._runner.setup()
        
        self._site = web.TCPSite(self._runner, "0.0.0.0", config.webhook_port)
        await self._site.start()
        
        # Set webhook with Telegram
        await self._bot.set_webhook(
            url=f"{config.webhook_url}{config.webhook_path}",
            allowed_updates=config.allowed_updates
        )
        
    async def _webhook_handler(self, request):
        """Handle incoming webhook requests."""
        try:
            data = await request.json()
            update = Update.de_json(data, self._bot)
            
            # Process update through application
            await self._application.process_update(update)
            
            return web.Response(status=200)
        except Exception as e:
            logger.error(f"Webhook handler error: {e}")
            return web.Response(status=500)
            
    async def _handle_message(self, update: 'Update', context: 'ContextTypes.DEFAULT_TYPE'):
        """Handle incoming text message."""
        try:
            if not update.message:
                return
                
            message = ChannelMessage(
                content=update.message.text,
                user_id=str(update.message.from_user.id),
                chat_id=str(update.message.chat_id),
                message_id=str(update.message.message_id),
                metadata={
                    'username': update.message.from_user.username,
                    'first_name': update.message.from_user.first_name,
                    'chat_type': update.message.chat.type
                }
            )
            
            await self._notify_message(message)
            
        except Exception as e:
            logger.error(f"Message handler error: {e}")
            await self._notify_error(e)
            
    async def _handle_command(self, update: 'Update', context: 'ContextTypes.DEFAULT_TYPE'):
        """Handle /start command."""
        await update.message.reply_text(
            "Welcome! I'm ready to help you."
        )
        
    async def delete_webhook(self):
        """Delete the webhook (useful for switching to polling)."""
        if self._bot:
            await self._bot.delete_webhook()
            
    def get_bot_info(self) -> Optional[dict]:
        """Get bot information."""
        if not self._bot:
            return None
            
        try:
            # This is async, would need to be awaited in practice
            info = asyncio.get_event_loop().run_until_complete(
                self._bot.get_me()
            )
            return {
                'id': info.id,
                'username': info.username,
                'first_name': info.first_name,
                'can_join_groups': info.can_join_groups,
                'can_read_all_group_messages': info.can_read_all_group_messages
            }
        except Exception as e:
            logger.error(f"Failed to get bot info: {e}")
            return None

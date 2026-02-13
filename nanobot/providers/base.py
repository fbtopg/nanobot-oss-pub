"""Base class for LLM providers."""

import logging
from abc import ABC, abstractmethod
from dataclasses import dataclass
from enum import Enum
from typing import Any, AsyncIterator, Literal, Optional

# Set up logging
logger = logging.getLogger(__name__)


class MessageRole(str, Enum):
    """Message roles for chat completion."""

    SYSTEM = "system"
    USER = "user"
    ASSISTANT = "assistant"
    TOOL = "tool"


class ContentType(str, Enum):
    """Content types for messages."""

    TEXT = "text"
    IMAGE = "image"
    FILE = "file"


@dataclass
class MessageContent:
    """Content of a message."""

    type: ContentType
    content: str
    metadata: Optional[dict[str, Any]] = None


@dataclass
class ChatMessage:
    """A chat message."""

    role: MessageRole
    content: str
    name: Optional[str] = None
    tool_calls: Optional[list[dict[str, Any]]] = None


@dataclass
class ProviderResponse:
    """Response from an LLM provider."""

    content: str
    model: str
    provider: str
    finish_reason: Optional[str] = None
    usage: Optional[dict[str, int]] = None
    metadata: Optional[dict[str, Any]] = None

    @property
    def prompt_tokens(self) -> int:
        """Get prompt tokens from usage."""
        return self.usage.get("prompt_tokens", 0) if self.usage else 0

    @property
    def completion_tokens(self) -> int:
        """Get completion tokens from usage."""
        return self.usage.get("completion_tokens", 0) if self.usage else 0

    @property
    def total_tokens(self) -> int:
        """Get total tokens from usage."""
        return self.usage.get("total_tokens", 0) if self.usage else 0


@dataclass
class StreamChunk:
    """A chunk from a streaming response."""

    content: str
    is_finished: bool = False
    finish_reason: Optional[str] = None


class BaseLLMProvider(ABC):
    """
    Abstract base class for LLM providers.
    
    All LLM provider implementations must inherit from this class
    and implement the abstract methods.
    
    Example:
        >>> from nanobot.providers.base import BaseLLMProvider, ChatMessage
        >>> 
        >>> class MyProvider(BaseLLMProvider):
        ...     async def initialize(self) -> None:
        ...         # Initialize the provider
        ...         pass
        ...     
        ...     async def complete(self, messages, **kwargs):
        ...         # Implement completion logic
        ...         pass
    """

    def __init__(self, provider_name: str, model: str, **kwargs: Any) -> None:
        """
        Initialize the provider.
        
        Args:
            provider_name: Name of the provider.
            model: Default model to use.
            **kwargs: Additional provider-specific configuration.
        """
        self._provider_name = provider_name
        self._model = model
        self._config = kwargs
        self._initialized = False
        self._logger = logging.getLogger(f"{__name__}.{provider_name}")

    @property
    def provider_name(self) -> str:
        """Get the provider name."""
        return self._provider_name

    @property
    def model(self) -> str:
        """Get the default model."""
        return self._model

    @property
    def is_initialized(self) -> bool:
        """Check if the provider has been initialized."""
        return self._initialized

    @abstractmethod
    async def initialize(self) -> None:
        """
        Initialize the provider.
        
        This method should be called before making any API calls.
        It handles authentication, connection setup, etc.
        
        Raises:
            ProviderError: If initialization fails.
        """
        pass

    @abstractmethod
    async def complete(
        self,
        messages: list[ChatMessage],
        model: Optional[str] = None,
        temperature: Optional[float] = None,
        max_tokens: Optional[int] = None,
        **kwargs: Any,
    ) -> ProviderResponse:
        """
        Generate a completion from the LLM.
        
        Args:
            messages: List of chat messages.
            model: Model to use (defaults to self.model).
            temperature: Sampling temperature (0.0 to 2.0).
            max_tokens: Maximum tokens to generate.
            **kwargs: Additional provider-specific parameters.
        
        Returns:
            ProviderResponse: The generated response.
        
        Raises:
            ProviderError: If the completion fails.
            AuthenticationError: If authentication fails.
            RateLimitError: If rate limit is exceeded.
        """
        pass

    @abstractmethod
    async def stream(
        self,
        messages: list[ChatMessage],
        model: Optional[str] = None,
        temperature: Optional[float] = None,
        max_tokens: Optional[int] = None,
        **kwargs: Any,
    ) -> AsyncIterator[StreamChunk]:
        """
        Generate a streaming completion from the LLM.
        
        Args:
            messages: List of chat messages.
            model: Model to use (defaults to self.model).
            temperature: Sampling temperature (0.0 to 2.0).
            max_tokens: Maximum tokens to generate.
            **kwargs: Additional provider-specific parameters.
        
        Yields:
            StreamChunk: Chunks of the generated response.
        
        Raises:
            ProviderError: If the streaming fails.
        """
        pass

    async def health_check(self) -> dict[str, Any]:
        """
        Check the health of the provider.
        
        Returns:
            dict: Health status with keys:
                - status: "healthy", "unhealthy", or "unknown"
                - message: Human-readable status message
                - details: Additional provider-specific details
        """
        if not self._initialized:
            return {
                "status": "unknown",
                "message": "Provider not initialized",
                "details": {"initialized": False},
            }
        
        return {
            "status": "healthy",
            "message": f"{self._provider_name} is ready",
            "details": {
                "initialized": True,
                "model": self._model,
            },
        }

    async def close(self) -> None:
        """
        Close the provider and clean up resources.
        
        This method should be called when shutting down.
        """
        self._initialized = False
        self._logger.info("Provider closed")

    def validate_messages(self, messages: list[ChatMessage]) -> None:
        """
        Validate a list of chat messages.
        
        Args:
            messages: Messages to validate.
        
        Raises:
            ValueError: If messages are invalid.
        """
        if not messages:
            raise ValueError("Messages cannot be empty")
        
        if not isinstance(messages, list):
            raise ValueError("Messages must be a list")
        
        for i, msg in enumerate(messages):
            if not isinstance(msg, ChatMessage):
                raise ValueError(
                    f"Message at index {i} is not a ChatMessage instance"
                )
            if not msg.content:
                raise ValueError(f"Message at index {i} has no content")

    def _format_messages_for_api(
        self,
        messages: list[ChatMessage],
    ) -> list[dict[str, Any]]:
        """
        Format messages for API calls.
        
        Args:
            messages: List of chat messages.
        
        Returns:
            List of formatted messages suitable for API calls.
        """
        return [
            {
                "role": msg.role.value,
                "content": msg.content,
                **({"name": msg.name} if msg.name else {}),
                **({"tool_calls": msg.tool_calls} if msg.tool_calls else {}),
            }
            for msg in messages
        ]

    def __repr__(self) -> str:
        """Get string representation."""
        return (
            f"{self.__class__.__name__}("
            f"provider='{self._provider_name}', "
            f"model='{self._model}', "
            f"initialized={self._initialized}"
            f")"
        )


class ProviderError(Exception):
    """Base exception for provider errors."""

    def __init__(
        self,
        message: str,
        provider: Optional[str] = None,
        details: Optional[dict[str, Any]] = None,
    ):
        super().__init__(message)
        self.provider = provider
        self.details = details or {}


class AuthenticationError(ProviderError):
    """Raised when authentication fails."""
    pass


class RateLimitError(ProviderError):
    """Raised when rate limit is exceeded."""
    
    def __init__(
        self,
        message: str,
        provider: Optional[str] = None,
        retry_after: Optional[int] = None,
        details: Optional[dict[str, Any]] = None,
    ):
        super().__init__(message, provider, details)
        self.retry_after = retry_after


class ModelNotFoundError(ProviderError):
    """Raised when a model is not found."""
    pass


class ContextLengthExceededError(ProviderError):
    """Raised when context length is exceeded."""
    pass

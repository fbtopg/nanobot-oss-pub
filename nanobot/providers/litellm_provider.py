"""LiteLLM provider implementation for multi-provider support."""

import logging
from typing import Any, AsyncIterator, Optional

from nanobot.providers.base import (
    AuthenticationError,
    BaseLLMProvider,
    ChatMessage,
    ContextLengthExceededError,
    ModelNotFoundError,
    ProviderError,
    ProviderResponse,
    RateLimitError,
    StreamChunk,
)

# Set up logging
logger = logging.getLogger(__name__)


class LiteLLMProvider(BaseLLMProvider):
    """
    LiteLLM provider for multi-provider LLM support.
    
    This provider uses the LiteLLM library to interact with various
    LLM providers through a unified interface.
    
    Supported providers include OpenAI, Anthropic, Google, Azure,
    Bedrock, Ollama, and many more.
    
    Example:
        >>> from nanobot.providers.litellm_provider import LiteLLMProvider
        >>> from nanobot.providers.base import ChatMessage
        >>> 
        >>> provider = LiteLLMProvider(
        ...     provider_name="openai",
        ...     model="gpt-4o-mini",
        ...     api_key="your-api-key"
        ... )
        >>> await provider.initialize()
        >>> 
        >>> response = await provider.complete([
        ...     ChatMessage(role="system", content="You are a helpful assistant."),
        ...     ChatMessage(role="user", content="Hello!"),
        ... ])
        >>> print(response.content)
    """

    def __init__(
        self,
        provider_name: str,
        model: str,
        api_key: Optional[str] = None,
        base_url: Optional[str] = None,
        timeout: int = 60,
        retry_count: int = 3,
        **kwargs: Any,
    ) -> None:
        """
        Initialize the LiteLLM provider.
        
        Args:
            provider_name: Name of the provider (e.g., "openai", "anthropic").
            model: Model identifier (e.g., "gpt-4o-mini", "claude-3-sonnet").
            api_key: API key for the provider.
            base_url: Custom base URL for the API.
            timeout: Request timeout in seconds.
            retry_count: Number of retries on failure.
            **kwargs: Additional provider-specific configuration.
        """
        super().__init__(provider_name, model, **kwargs)
        
        self._api_key = api_key
        self._base_url = base_url
        self._timeout = timeout
        self._retry_count = retry_count
        self._litellm = None

    async def initialize(self) -> None:
        """
        Initialize the LiteLLM provider.
        
        This imports the litellm library and sets up the configuration.
        
        Raises:
            ImportError: If litellm is not installed.
            AuthenticationError: If API key is required but not provided.
        """
        try:
            import litellm
            from litellm import acompletion
        except ImportError as e:
            raise ImportError(
                "litellm is required for LiteLLMProvider. "
                "Install it with: pip install litellm"
            ) from e

        self._litellm = litellm
        self._acompletion = acompletion

        # Configure litellm settings
        litellm.drop_params = True  # Drop unsupported params for each provider
        litellm.set_verbose = self._config.get("verbose", False)

        # Validate API key for providers that require it
        if self._requires_api_key(self._provider_name) and not self._api_key:
            raise AuthenticationError(
                f"API key is required for {self._provider_name}",
                provider=self._provider_name,
            )

        self._initialized = True
        self._logger.info(
            f"Initialized {self._provider_name} provider with model {self._model}"
        )

    def _requires_api_key(self, provider_name: str) -> bool:
        """Check if a provider requires an API key."""
        # Ollama and local providers typically don't need API keys
        no_key_providers = ["ollama", "vllm", "llamacpp", "local"]
        return provider_name.lower() not in no_key_providers

    def _build_model_string(self, model: Optional[str] = None) -> str:
        """
        Build the model string for LiteLLM.
        
        LiteLLM uses the format "provider/model" or "provider/model-name".
        
        Args:
            model: Override model name, or use default.
        
        Returns:
            Model string in LiteLLM format.
        """
        model_name = model or self._model
        
        # If model already includes provider prefix, use as-is
        if "/" in model_name:
            return model_name
        
        # Otherwise, prefix with provider
        return f"{self._provider_name}/{model_name}"

    async def complete(
        self,
        messages: list[ChatMessage],
        model: Optional[str] = None,
        temperature: Optional[float] = None,
        max_tokens: Optional[int] = None,
        **kwargs: Any,
    ) -> ProviderResponse:
        """
        Generate a completion using LiteLLM.
        
        Args:
            messages: List of chat messages.
            model: Model to use (defaults to configured model).
            temperature: Sampling temperature.
            max_tokens: Maximum tokens to generate.
            **kwargs: Additional parameters passed to LiteLLM.
        
        Returns:
            ProviderResponse: The generated response.
        
        Raises:
            ProviderError: If the completion fails.
            AuthenticationError: If authentication fails.
            RateLimitError: If rate limit is exceeded.
        """
        if not self._initialized:
            raise ProviderError(
                "Provider not initialized. Call initialize() first.",
                provider=self._provider_name,
            )

        self.validate_messages(messages)

        model_string = self._build_model_string(model)
        
        # Build the request parameters
        request_params: dict[str, Any] = {
            "model": model_string,
            "messages": self._format_messages_for_api(messages),
            "timeout": self._timeout,
        }

        # Add optional parameters
        if temperature is not None:
            request_params["temperature"] = temperature
        if max_tokens is not None:
            request_params["max_tokens"] = max_tokens

        # Add API key and base URL if provided
        if self._api_key:
            request_params["api_key"] = self._api_key
        if self._base_url:
            request_params["api_base"] = self._base_url

        # Merge additional kwargs
        request_params.update(kwargs)

        self._logger.debug(f"Sending completion request to {model_string}")

        try:
            response = await self._acompletion(**request_params)
            
            # Extract response content
            content = response.choices[0].message.content or ""
            
            # Extract usage information
            usage = None
            if hasattr(response, "usage") and response.usage:
                usage = {
                    "prompt_tokens": response.usage.prompt_tokens,
                    "completion_tokens": response.usage.completion_tokens,
                    "total_tokens": response.usage.total_tokens,
                }

            # Extract finish reason
            finish_reason = None
            if hasattr(response.choices[0], "finish_reason"):
                finish_reason = response.choices[0].finish_reason

            return ProviderResponse(
                content=content,
                model=response.model or model_string,
                provider=self._provider_name,
                finish_reason=finish_reason,
                usage=usage,
                metadata={
                    "response_id": getattr(response, "id", None),
                },
            )

        except Exception as e:
            self._logger.error(f"Completion failed: {e}")
            raise self._convert_exception(e)

    async def stream(
        self,
        messages: list[ChatMessage],
        model: Optional[str] = None,
        temperature: Optional[float] = None,
        max_tokens: Optional[int] = None,
        **kwargs: Any,
    ) -> AsyncIterator[StreamChunk]:
        """
        Generate a streaming completion using LiteLLM.
        
        Args:
            messages: List of chat messages.
            model: Model to use (defaults to configured model).
            temperature: Sampling temperature.
            max_tokens: Maximum tokens to generate.
            **kwargs: Additional parameters passed to LiteLLM.
        
        Yields:
            StreamChunk: Chunks of the generated response.
        
        Raises:
            ProviderError: If the streaming fails.
        """
        if not self._initialized:
            raise ProviderError(
                "Provider not initialized. Call initialize() first.",
                provider=self._provider_name,
            )

        self.validate_messages(messages)

        model_string = self._build_model_string(model)
        
        # Build the request parameters
        request_params: dict[str, Any] = {
            "model": model_string,
            "messages": self._format_messages_for_api(messages),
            "stream": True,
            "timeout": self._timeout,
        }

        # Add optional parameters
        if temperature is not None:
            request_params["temperature"] = temperature
        if max_tokens is not None:
            request_params["max_tokens"] = max_tokens

        # Add API key and base URL if provided
        if self._api_key:
            request_params["api_key"] = self._api_key
        if self._base_url:
            request_params["api_base"] = self._base_url

        # Merge additional kwargs
        request_params.update(kwargs)

        self._logger.debug(f"Sending streaming request to {model_string}")

        try:
            stream = await self._acompletion(**request_params)
            
            async for chunk in stream:
                delta = chunk.choices[0].delta
                content = delta.content or ""
                
                # Check if the stream is finished
                finish_reason = chunk.choices[0].finish_reason
                is_finished = finish_reason is not None
                
                yield StreamChunk(
                    content=content,
                    is_finished=is_finished,
                    finish_reason=finish_reason,
                )

        except Exception as e:
            self._logger.error(f"Streaming failed: {e}")
            raise self._convert_exception(e)

    def _convert_exception(self, exc: Exception) -> ProviderError:
        """
        Convert LiteLLM exceptions to our ProviderError types.
        
        Args:
            exc: The original exception.
        
        Returns:
            ProviderError: The converted exception.
        """
        error_msg = str(exc).lower()
        
        # Authentication errors
        if any(kw in error_msg for kw in ["auth", "api key", "unauthorized", "401"]):
            return AuthenticationError(
                str(exc),
                provider=self._provider_name,
            )
        
        # Rate limit errors
        if any(kw in error_msg for kw in ["rate limit", "too many requests", "429"]):
            retry_after = None
            # Try to extract retry_after if available
            if hasattr(exc, "retry_after"):
                retry_after = exc.retry_after
            return RateLimitError(
                str(exc),
                provider=self._provider_name,
                retry_after=retry_after,
            )
        
        # Model not found
        if any(kw in error_msg for kw in ["model not found", "does not exist", "404"]):
            return ModelNotFoundError(
                str(exc),
                provider=self._provider_name,
            )
        
        # Context length exceeded
        if any(kw in error_msg for kw in ["context length", "token limit", "too long"]):
            return ContextLengthExceededError(
                str(exc),
                provider=self._provider_name,
            )
        
        # Generic provider error
        return ProviderError(
            str(exc),
            provider=self._provider_name,
        )

    async def health_check(self) -> dict[str, Any]:
        """
        Check the health of the LiteLLM provider.
        
        Returns:
            dict: Health status with provider details.
        """
        if not self._initialized:
            return {
                "status": "unknown",
                "message": "Provider not initialized",
                "details": {"initialized": False},
            }
        
        # Try a simple completion to verify connectivity
        try:
            test_messages = [ChatMessage(role="user", content="Hi")]
            response = await self.complete(
                messages=test_messages,
                max_tokens=10,
            )
            
            return {
                "status": "healthy",
                "message": f"{self._provider_name} is responding",
                "details": {
                    "initialized": True,
                    "model": self._model,
                    "provider": self._provider_name,
                    "test_response_tokens": response.total_tokens,
                },
            }
        except Exception as e:
            return {
                "status": "unhealthy",
                "message": f"Health check failed: {e}",
                "details": {
                    "initialized": True,
                    "model": self._model,
                    "provider": self._provider_name,
                    "error": str(e),
                },
            }

    async def close(self) -> None:
        """Close the provider and clean up resources."""
        self._litellm = None
        self._acompletion = None
        await super().close()

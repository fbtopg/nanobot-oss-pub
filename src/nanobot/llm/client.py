"""LLM client using LiteLLM."""

import logging
from typing import TYPE_CHECKING, Any

import litellm

if TYPE_CHECKING:
    from nanobot.config import Settings

logger = logging.getLogger(__name__)


class LLMClient:
    """Client for LLM completions via LiteLLM."""

    def __init__(self, settings: "Settings") -> None:
        """Initialize the LLM client.

        Args:
            settings: Application settings.
        """
        self.settings = settings

    async def complete(
        self,
        messages: list[dict[str, str]],
        model: str | None = None,
        temperature: float | None = None,
        max_tokens: int | None = None,
        tools: list[dict[str, Any]] | None = None,
        stream: bool = False,
    ) -> dict[str, Any]:
        """Send a completion request to the LLM.

        Args:
            messages: List of message dicts with role and content.
            model: Override model name.
            temperature: Override temperature.
            max_tokens: Override max tokens.
            tools: Optional tool definitions for function calling.
            stream: Whether to stream the response.

        Returns:
            LiteLLM response dictionary.
        """
        model = model or self.settings.LLM_MODEL
        temperature = temperature if temperature is not None else self.settings.LLM_TEMPERATURE
        max_tokens = max_tokens or self.settings.LLM_MAX_TOKENS

        # Build kwargs
        kwargs: dict[str, Any] = {
            "model": model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
            "api_key": self.settings.LLM_API_KEY or None,
            "stream": stream,
        }

        if self.settings.LLM_BASE_URL:
            kwargs["api_base"] = self.settings.LLM_BASE_URL

        if tools:
            kwargs["tools"] = tools

        try:
            response = await litellm.acompletion(**kwargs)
            logger.debug("LLM response received")
            return response
        except Exception as e:
            logger.exception("LLM request failed")
            raise

    async def embed(
        self,
        texts: list[str],
        model: str = "text-embedding-3-small",
    ) -> list[list[float]]:
        """Get embeddings for texts.

        Args:
            texts: List of texts to embed.
            model: Embedding model name.

        Returns:
            List of embedding vectors.
        """
        try:
            response = await litellm.aembedding(
                model=model,
                input=texts,
                api_key=self.settings.LLM_API_KEY or None,
            )
            return [item["embedding"] for item in response["data"]]
        except Exception as e:
            logger.exception("Embedding request failed")
            raise

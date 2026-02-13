"""Configuration management using Pydantic Settings."""

import logging
import sys
from enum import Enum
from functools import lru_cache
from pathlib import Path
from typing import Any, Optional

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# Environment variable prefix
ENV_PREFIX = "NANOBOT_"


class LogLevel(str, Enum):
    """Log level options."""

    DEBUG = "DEBUG"
    INFO = "INFO"
    WARNING = "WARNING"
    ERROR = "ERROR"
    CRITICAL = "CRITICAL"


class ChannelType(str, Enum):
    """Available channel types."""

    SLACK = "slack"
    DISCORD = "discord"
    TELEGRAM = "telegram"
    WEB = "web"
    CLI = "cli"


class ProviderType(str, Enum):
    """Available LLM provider types."""

    OPENAI = "openai"
    ANTHROPIC = "anthropic"
    GOOGLE = "google"
    AZURE = "azure"
    BEDROCK = "bedrock"
    OLLAMA = "ollama"
    CUSTOM = "custom"


class ChannelConfig(BaseSettings):
    """Configuration for a single channel."""

    model_config = SettingsConfigDict(
        env_prefix=f"{ENV_PREFIX}CHANNEL_",
        extra="allow",
    )

    type: ChannelType = Field(
        description="Type of the channel (e.g., slack, discord)"
    )
    enabled: bool = Field(
        default=True,
        description="Whether this channel is enabled"
    )
    token: Optional[str] = Field(
        default=None,
        description="Channel-specific token/secret (use env var for prod)"
    )
    webhook_url: Optional[str] = Field(
        default=None,
        description="Webhook URL for channels that support it"
    )
    options: dict[str, Any] = Field(
        default_factory=dict,
        description="Additional channel-specific options"
    )

    @field_validator("token", mode="before")
    @classmethod
    def validate_token(cls, v: Optional[str]) -> Optional[str]:
        """Validate token is not hardcoded."""
        if v and len(v) < 10:
            raise ValueError("Token must be at least 10 characters")
        return v


class LLMConfig(BaseSettings):
    """Configuration for LLM providers."""

    model_config = SettingsConfigDict(
        env_prefix=f"{ENV_PREFIX}LLM_",
        extra="allow",
    )

    provider: ProviderType = Field(
        default=ProviderType.OPENAI,
        description="Primary LLM provider"
    )
    model: str = Field(
        default="gpt-4o-mini",
        description="Model name to use"
    )
    temperature: float = Field(
        default=0.7,
        ge=0.0,
        le=2.0,
        description="Sampling temperature"
    )
    max_tokens: int = Field(
        default=4096,
        ge=1,
        le=32000,
        description="Maximum tokens per response"
    )
    timeout: int = Field(
        default=60,
        ge=1,
        le=300,
        description="Request timeout in seconds"
    )
    retry_count: int = Field(
        default=3,
        ge=0,
        le=10,
        description="Number of retries on failure"
    )
    api_key: Optional[str] = Field(
        default=None,
        description="API key for the provider (use env var NANOBOT_LLM_API_KEY)"
    )
    base_url: Optional[str] = Field(
        default=None,
        description="Custom base URL for API endpoints"
    )
    fallback_providers: list[ProviderType] = Field(
        default_factory=list,
        description="Fallback providers to use if primary fails"
    )

    @field_validator("api_key", mode="before")
    @classmethod
    def validate_api_key(cls, v: Optional[str]) -> Optional[str]:
        """Warn if API key appears to be hardcoded."""
        if v and not v.startswith("${") and len(v) > 20:
            logging.getLogger(__name__).warning(
                "LLM API key appears to be hardcoded. "
                "Consider using environment variable NANOBOT_LLM_API_KEY instead."
            )
        return v


class Settings(BaseSettings):
    """
    Nanobot configuration with Pydantic Settings.
    
    All settings can be configured via environment variables
    with the prefix NANOBOT_.
    
    Examples:
        NANOBOT_ENVIRONMENT=production
        NANOBOT_LOGGING_LEVEL=INFO
        NANOBOT_SLACK_TOKEN=xoxb-your-token
        NANOBOT_LLM_API_KEY=your-api-key
    """

    model_config = SettingsConfigDict(
        env_prefix=ENV_PREFIX,
        env_file=".env",
        env_file_encoding="utf-8",
        env_nested_delimiter="__",
        extra="ignore",
    )

    # Core settings
    environment: str = Field(
        default="development",
        description="Deployment environment (development, staging, production)"
    )
    debug: bool = Field(
        default=False,
        description="Enable debug mode"
    )

    # Web server settings
    host: str = Field(
        default="0.0.0.0",
        description="Host to bind the server to"
    )
    port: int = Field(
        default=8000,
        ge=1,
        le=65535,
        description="Port to bind the server to"
    )

    # Logging settings
    logging_level: LogLevel = Field(
        default=LogLevel.INFO,
        description="Logging level"
    )
    logging_format: str = Field(
        default="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
        description="Logging format string"
    )

    # Health check settings
    health_check_interval: int = Field(
        default=30,
        ge=5,
        le=300,
        description="Health check interval in seconds"
    )
    health_timeout: int = Field(
        default=5,
        ge=1,
        le=60,
        description="Health check timeout in seconds"
    )

    # LLM Configuration
    llm: LLMConfig = Field(
        default_factory=LLMConfig,
        description="LLM provider configuration"
    )

    # Channel configurations (dynamic)
    # Each channel can be configured via NANOBOT_CHANNEL_<NAME>__<SETTING>
    # Example: NANOBOT_CHANNEL_SLACK__TYPE=slack
    #          NANOBOT_CHANNEL_SLACK__TOKEN=xoxb-xxx

    # Database settings
    database_url: Optional[str] = Field(
        default=None,
        description="Database connection URL"
    )
    redis_url: Optional[str] = Field(
        default=None,
        description="Redis connection URL"
    )

    # Security settings
    secret_key: Optional[str] = Field(
        default=None,
        description="Secret key for encryption/signing"
    )
    allowed_hosts: list[str] = Field(
        default_factory=lambda: ["localhost", "127.0.0.1"],
        description="List of allowed hosts"
    )
    cors_origins: list[str] = Field(
        default_factory=lambda: ["http://localhost:3000", "http://localhost:8000"],
        description="CORS allowed origins"
    )

    # Rate limiting
    rate_limit_enabled: bool = Field(
        default=True,
        description="Enable rate limiting"
    )
    rate_limit_requests: int = Field(
        default=100,
        ge=1,
        description="Requests per minute limit"
    )

    def configure_logging(self) -> None:
        """Configure Python logging based on settings."""
        level = getattr(logging, self.logging_level.value)
        
        logging.basicConfig(
            level=level,
            format=self.logging_format,
            stream=sys.stdout,
        )

        # Set third-party log levels
        logging.getLogger("httpx").setLevel(logging.WARNING)
        logging.getLogger("uvicorn").setLevel(logging.INFO)
        
        if self.environment != "development":
            logging.getLogger("uvicorn.access").setLevel(logging.WARNING)

    @field_validator("secret_key", mode="before")
    @classmethod
    def validate_secret_key(cls, v: Optional[str]) -> Optional[str]:
        """Warn if secret key appears to be hardcoded or weak."""
        if v and v in ("secret", "changeme", "password", "admin"):
            raise ValueError(
                f"Secret key is set to an insecure value: {v}. "
                "Use a strong, randomly generated key."
            )
        if v and len(v) < 32:
            raise ValueError("Secret key must be at least 32 characters long")
        return v

    @model_validator(mode="after")
    def validate_environment(self) -> "Settings":
        """Validate environment-specific settings."""
        if self.environment == "production":
            if self.debug:
                raise ValueError("Debug mode cannot be enabled in production")
            if not self.secret_key:
                raise ValueError("SECRET_KEY is required in production")
        return self

    def get_channel_config(self, channel_name: str) -> Optional[ChannelConfig]:
        """Get configuration for a specific channel."""
        # Look for NANOBOT_CHANNEL_<NAME>__TYPE, etc.
        prefix = f"{ENV_PREFIX}CHANNEL_{channel_name.upper()}__"
        
        # Check if environment variables exist for this channel
        import os
        env_vars = {k: v for k, v in os.environ.items() if k.startswith(prefix)}
        
        if not env_vars:
            return None
        
        # Build config from environment
        config_data: dict[str, Any] = {}
        for key, value in env_vars.items():
            setting = key[len(prefix):].lower()
            if setting == "type":
                config_data["type"] = value
            elif setting == "enabled":
                config_data["enabled"] = value.lower() in ("true", "1", "yes")
            elif setting == "token":
                config_data["token"] = value
            elif setting == "webhook_url":
                config_data["webhook_url"] = value
            else:
                if "options" not in config_data:
                    config_data["options"] = {}
                config_data["options"][setting] = value
        
        return ChannelConfig(**config_data)

    def list_configured_channels(self) -> list[str]:
        """List all configured channel names."""
        import os
        prefix = f"{ENV_PREFIX}CHANNEL_"
        channels = set()
        
        for key in os.environ:
            if key.startswith(prefix):
                # Extract channel name: NANOBOT_CHANNEL_SLACK__TYPE -> slack
                name = key[len(prefix):].split("__")[0].lower()
                channels.add(name)
        
        return sorted(list(channels))


@lru_cache()
def get_settings() -> Settings:
    """
    Get cached settings instance.
    
    This function uses lru_cache to avoid reloading settings
    on every access. Use this for dependency injection.
    
    Returns:
        Settings: The application settings instance.
    """
    return Settings()


def get_settings_path() -> Optional[Path]:
    """
    Get the path to the settings file if it exists.
    
    Returns:
        Optional[Path]: Path to .env file or None.
    """
    default_path = Path(".env")
    if default_path.exists():
        return default_path
    
    # Check for environment-specific .env files
    for env_file in [".env.local", ".env.development", ".env.production"]:
        path = Path(env_file)
        if path.exists():
            return path
    
    return None

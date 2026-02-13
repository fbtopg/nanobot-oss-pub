"""Configuration management using pydantic-settings."""

from enum import Enum
from pathlib import Path
from typing import Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class LogLevel(str, Enum):
    """Log level enumeration."""

    DEBUG = "DEBUG"
    INFO = "INFO"
    WARNING = "WARNING"
    ERROR = "ERROR"
    CRITICAL = "CRITICAL"


class Settings(BaseSettings):
    """Application settings loaded from environment variables.

    All settings can be overridden via environment variables or .env file.
    """

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=True,
        extra="ignore",
    )

    # =============================================================================
    # Required Settings
    # =============================================================================

    TELEGRAM_BOT_TOKEN: str = Field(
        default="",
        description="Telegram Bot Token from @BotFather",
    )

    LLM_PROVIDER: Literal["openai", "anthropic", "local"] = Field(
        default="openai",
        description="LLM provider name",
    )

    LLM_API_KEY: str = Field(
        default="",
        description="API key for the LLM provider",
    )

    # =============================================================================
    # LLM Settings
    # =============================================================================

    LLM_MODEL: str = Field(
        default="gpt-4o-mini",
        description="Model identifier for the LLM provider",
    )

    LLM_BASE_URL: str | None = Field(
        default=None,
        description="Custom base URL for LLM API",
    )

    LLM_TEMPERATURE: float = Field(
        default=0.7,
        ge=0.0,
        le=2.0,
        description="Temperature for LLM generation",
    )

    LLM_MAX_TOKENS: int = Field(
        default=4096,
        ge=1,
        description="Maximum tokens per response",
    )

    # =============================================================================
    # Bot Behavior
    # =============================================================================

    ALLOWED_USER_IDS: list[int] = Field(
        default_factory=list,
        description="List of allowed Telegram user IDs (empty = allow all)",
    )

    ADMIN_USER_IDS: list[int] = Field(
        default_factory=list,
        description="List of admin Telegram user IDs",
    )

    MAX_CONCURRENT_TASKS: int = Field(
        default=3,
        ge=1,
        description="Maximum concurrent tasks per user",
    )

    TASK_TIMEOUT: int = Field(
        default=300,
        ge=10,
        description="Task timeout in seconds",
    )

    ENABLE_STREAMING: bool = Field(
        default=False,
        description="Enable response streaming if supported",
    )

    # =============================================================================
    # Database
    # =============================================================================

    DATABASE_PATH: Path = Field(
        default=Path("data/nanobot.db"),
        description="Path to SQLite database file",
    )

    DATABASE_WAL_MODE: bool = Field(
        default=True,
        description="Enable WAL mode for better concurrency",
    )

    # =============================================================================
    # Logging
    # =============================================================================

    LOG_LEVEL: LogLevel = Field(
        default=LogLevel.INFO,
        description="Logging level",
    )

    LOG_FORMAT: Literal["json", "text"] = Field(
        default="text",
        description="Log format",
    )

    LOG_FILE: Path | None = Field(
        default=None,
        description="Log file path (stdout if not set)",
    )

    LOG_STRUCTURED: bool = Field(
        default=False,
        description="Enable structured JSON logging",
    )

    # =============================================================================
    # Web Interface
    # =============================================================================

    ENABLE_WEB: bool = Field(
        default=False,
        description="Enable HTTP webhook/API interface",
    )

    WEB_HOST: str = Field(
        default="0.0.0.0",
        description="Host to bind web server",
    )

    WEB_PORT: int = Field(
        default=8080,
        ge=1,
        le=65535,
        description="Port for web server",
    )

    TELEGRAM_WEBHOOK_URL: str | None = Field(
        default=None,
        description="Webhook URL for Telegram",
    )

    TELEGRAM_WEBHOOK_SECRET: str | None = Field(
        default=None,
        description="Secret token for webhook validation",
    )

    # =============================================================================
    # Advanced Settings
    # =============================================================================

    MAX_HISTORY_LENGTH: int = Field(
        default=50,
        ge=1,
        le=1000,
        description="Maximum conversation history length",
    )

    SUBAGENT_TIMEOUT: int = Field(
        default=120,
        ge=10,
        description="Sub-agent timeout in seconds",
    )

    RATE_LIMIT_RPM: int = Field(
        default=10,
        ge=1,
        description="Rate limit: requests per minute per user",
    )

    DEBUG: bool = Field(
        default=False,
        description="Enable debug mode",
    )

    ENABLE_TELEMETRY: bool = Field(
        default=False,
        description="Enable telemetry (opt-in)",
    )

    # =============================================================================
    # Validators
    # =============================================================================

    @field_validator("ALLOWED_USER_IDS", "ADMIN_USER_IDS", mode="before")
    @classmethod
    def parse_comma_separated_ids(cls, v: str | list[int]) -> list[int]:
        """Parse comma-separated user IDs from string."""
        if isinstance(v, str):
            if not v:
                return []
            return [int(x.strip()) for x in v.split(",") if x.strip()]
        return v

    @field_validator("DATABASE_PATH", "LOG_FILE", mode="before")
    @classmethod
    def parse_path(cls, v: str | Path | None) -> Path | None:
        """Convert string to Path."""
        if v is None or v == "":
            return None
        if isinstance(v, str):
            return Path(v)
        return v

    @property
    def database_url(self) -> str:
        """Return database URL for aiosqlite."""
        return f"file:{self.DATABASE_PATH}?mode=rwc"

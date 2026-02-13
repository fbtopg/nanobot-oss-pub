"""Tests for configuration module."""

import pytest
from pydantic import ValidationError

from nanobot.config import Settings


class TestSettings:
    """Test cases for Settings."""

    def test_default_settings(self) -> None:
        """Test default settings values."""
        settings = Settings()
        assert settings.LLM_MODEL == "gpt-4o-mini"
        assert settings.LLM_TEMPERATURE == 0.7
        assert settings.LLM_MAX_TOKENS == 4096
        assert settings.MAX_HISTORY_LENGTH == 50

    def test_temperature_validation(self) -> None:
        """Test temperature range validation."""
        with pytest.raises(ValidationError):
            Settings(LLM_TEMPERATURE=-0.1)
        with pytest.raises(ValidationError):
            Settings(LLM_TEMPERATURE=2.1)

    def test_comma_separated_user_ids(self) -> None:
        """Test parsing of comma-separated user IDs."""
        settings = Settings(ALLOWED_USER_IDS="123,456,789")
        assert settings.ALLOWED_USER_IDS == [123, 456, 789]

        settings = Settings(ALLOWED_USER_IDS="")
        assert settings.ALLOWED_USER_IDS == []

    def test_database_url(self) -> None:
        """Test database URL generation."""
        settings = Settings()
        expected = f"file:{settings.DATABASE_PATH}?mode=rwc"
        assert settings.database_url == expected

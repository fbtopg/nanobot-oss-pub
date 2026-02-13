"""
Nanobot - A flexible multi-channel AI bot.

This package provides the core functionality for Nanobot, including
configuration, LLM providers, and the CLI interface.
"""

__version__ = "0.1.0"
__author__ = "Nanobot Team"

from nanobot.config import Settings
from nanobot.providers.base import BaseLLMProvider

__all__ = ["Settings", "BaseLLMProvider"]

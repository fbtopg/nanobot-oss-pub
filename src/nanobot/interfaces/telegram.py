"""Telegram bot interface using python-telegram-bot."""

import logging
from typing import TYPE_CHECKING, Any

from telegram import Update
from telegram.ext import (
    Application,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

if TYPE_CHECKING:
    from nanobot.config import Settings
    from nanobot.db.connection import Database

logger = logging.getLogger(__name__)


class TelegramInterface:
    """Telegram bot interface handler."""

    def __init__(self, settings: "Settings", database: "Database") -> None:
        """Initialize Telegram interface.

        Args:
            settings: Application settings.
            database: Database connection.
        """
        self.settings = settings
        self.db = database
        self.application: Application | None = None

    async def initialize(self) -> None:
        """Initialize the Telegram bot application."""
        if not self.settings.TELEGRAM_BOT_TOKEN:
            raise ValueError("TELEGRAM_BOT_TOKEN is required")

        self.application = (
            Application.builder()
            .token(self.settings.TELEGRAM_BOT_TOKEN)
            .read_timeout(30)
            .write_timeout(30)
            .build()
        )

        # Register handlers
        self.application.add_handler(CommandHandler("start", self._cmd_start))
        self.application.add_handler(CommandHandler("help", self._cmd_help))
        self.application.add_handler(CommandHandler("status", self._cmd_status))
        self.application.add_handler(
            MessageHandler(filters.TEXT & ~filters.COMMAND, self._handle_message)
        )

        # Error handler
        self.application.add_error_handler(self._handle_error)

        # Initialize the application
        await self.application.initialize()
        await self.application.start()

        # Start polling or webhook
        if self.settings.TELEGRAM_WEBHOOK_URL:
            await self.application.updater.start_webhook(
                listen=self.settings.WEB_HOST,
                port=self.settings.WEB_PORT,
                webhook_url=self.settings.TELEGRAM_WEBHOOK_URL,
                secret_token=self.settings.TELEGRAM_WEBHOOK_SECRET,
            )
        else:
            await self.application.updater.start_polling()

        logger.info("Telegram bot started (username: %s)", self.application.bot.username)

    async def _cmd_start(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        """Handle /start command."""
        if not update.effective_user or not update.effective_message:
            return

        user_id = update.effective_user.id
        if not self._check_user_access(user_id):
            await update.effective_message.reply_text(
                "Sorry, you are not authorized to use this bot."
            )
            return

        welcome_msg = (
            f"👋 Hello, {update.effective_user.first_name}!\n\n"
            "I'm nanobot, your autonomous AI assistant.\n\n"
            "I can help you with:\n"
            "• Research and information gathering\n"
            "• Code analysis and generation\n"
            "• Task planning and execution\n"
            "• General questions and conversations\n\n"
            "Just send me a message to get started!\n\n"
            "Use /help for more information."
        )
        await update.effective_message.reply_text(welcome_msg)

    async def _cmd_help(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        """Handle /help command."""
        if not update.effective_user or not update.effective_message:
            return

        help_msg = (
            "📋 *Available Commands*\n\n"
            "• /start - Start the bot\n"
            "• /help - Show this help message\n"
            "• /status - Check bot status\n\n"
            "*Tips:*\n"
            "• I work best with clear, specific requests\n"
            "• For complex tasks, I'll break them down into steps\n"
            "• Long-running tasks will show progress updates\n"
        )
        await update.effective_message.reply_text(help_msg, parse_mode="Markdown")

    async def _cmd_status(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        """Handle /status command."""
        if not update.effective_user or not update.effective_message:
            return

        status_msg = (
            "🤖 *nanobot Status*\n\n"
            f"Model: `{self.settings.LLM_MODEL}`\n"
            f"Log level: `{self.settings.LOG_LEVEL.value}`\n"
            f"Debug mode: `{'enabled' if self.settings.DEBUG else 'disabled'}`\n\n"
            "System is operational ✅"
        )
        await update.effective_message.reply_text(status_msg, parse_mode="Markdown")

    async def _handle_message(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        """Handle incoming text messages."""
        if not update.effective_user or not update.effective_message or not update.effective_message.text:
            return

        user_id = update.effective_user.id
        if not self._check_user_access(user_id):
            await update.effective_message.reply_text(
                "Sorry, you are not authorized to use this bot."
            )
            return

        # TODO: Integrate with orchestrator for message processing
        # For now, echo back
        await update.effective_message.reply_text(
            f"Received your message: {update.effective_message.text[:100]}...\n\n"
            "(Orchestrator integration coming soon!)"
        )

    async def _handle_error(self, update: object, context: ContextTypes.DEFAULT_TYPE) -> None:
        """Handle errors in handlers."""
        logger.error("Update %s caused error: %s", update, context.error, exc_info=context.error)

    def _check_user_access(self, user_id: int) -> bool:
        """Check if user is allowed to use the bot.

        Args:
            user_id: Telegram user ID.

        Returns:
            True if user is allowed, False otherwise.
        """
        # If no allowed list is set, allow all
        if not self.settings.ALLOWED_USER_IDS:
            return True
        return user_id in self.settings.ALLOWED_USER_IDS

    async def shutdown(self) -> None:
        """Shutdown the Telegram bot."""
        if self.application:
            if self.application.updater:
                await self.application.updater.stop()
            await self.application.stop()
            await self.application.shutdown()
            self.application = None
            logger.info("Telegram bot stopped")

    async def __aenter__(self) -> "TelegramInterface":
        await self.initialize()
        return self

    async def __aexit__(self, *args: Any) -> None:
        await self.shutdown()

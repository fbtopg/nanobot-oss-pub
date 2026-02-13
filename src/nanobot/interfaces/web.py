"""Web interface for HTTP API and webhooks."""

import logging
from typing import TYPE_CHECKING, Any

from aiohttp import web

if TYPE_CHECKING:
    from nanobot.config import Settings
    from nanobot.db.connection import Database

logger = logging.getLogger(__name__)


class WebInterface:
    """HTTP web interface for API and webhooks."""

    def __init__(self, settings: "Settings", database: "Database") -> None:
        """Initialize web interface.

        Args:
            settings: Application settings.
            database: Database connection.
        """
        self.settings = settings
        self.db = database
        self.app: web.Application | None = None
        self.runner: web.AppRunner | None = None

    async def initialize(self) -> None:
        """Initialize and start the web server."""
        self.app = web.Application()

        # Setup routes
        self.app.router.add_get("/health", self._health_check)
        self.app.router.add_get("/api/v1/status", self._api_status)
        self.app.router.add_post("/api/v1/chat", self._api_chat)

        # Telegram webhook endpoint (if configured)
        if self.settings.TELEGRAM_WEBHOOK_URL:
            self.app.router.add_post("/webhook/telegram", self._telegram_webhook)

        # Setup runner
        self.runner = web.AppRunner(self.app)
        await self.runner.setup()

        site = web.TCPSite(
            self.runner,
            host=self.settings.WEB_HOST,
            port=self.settings.WEB_PORT,
        )
        await site.start()

        logger.info("Web server started on http://%s:%d", self.settings.WEB_HOST, self.settings.WEB_PORT)

    async def _health_check(self, request: web.Request) -> web.Response:
        """Health check endpoint."""
        return web.json_response(
            {
                "status": "ok",
                "version": __import__("nanobot").__version__,
            }
        )

    async def _api_status(self, request: web.Request) -> web.Response:
        """API status endpoint."""
        return web.json_response(
            {
                "status": "operational",
                "model": self.settings.LLM_MODEL,
                "interfaces": {
                    "telegram": bool(self.settings.TELEGRAM_BOT_TOKEN),
                    "web": self.settings.ENABLE_WEB,
                },
            }
        )

    async def _api_chat(self, request: web.Request) -> web.Response:
        """Chat API endpoint."""
        try:
            data = await request.json()
            message = data.get("message", "")

            if not message:
                return web.json_response(
                    {"error": "message is required"},
                    status=400,
                )

            # TODO: Integrate with orchestrator
            return web.json_response(
                {
                    "response": f"Echo: {message[:100]}",
                    "status": "success",
                }
            )
        except Exception as e:
            logger.exception("Error processing chat request")
            return web.json_response(
                {"error": str(e)},
                status=500,
            )

    async def _telegram_webhook(self, request: web.Request) -> web.Response:
        """Handle Telegram webhook updates."""
        # Validate webhook secret if configured
        if self.settings.TELEGRAM_WEBHOOK_SECRET:
            header_secret = request.headers.get("X-Telegram-Bot-Api-Secret-Token")
            if header_secret != self.settings.TELEGRAM_WEBHOOK_SECRET:
                return web.Response(status=401)

        try:
            data = await request.json()
            # TODO: Process Telegram update
            logger.debug("Received Telegram webhook: %s", data)
            return web.Response(status=200)
        except Exception as e:
            logger.exception("Error processing webhook")
            return web.Response(status=500)

    async def shutdown(self) -> None:
        """Shutdown the web server."""
        if self.runner:
            await self.runner.cleanup()
            self.runner = None
            self.app = None
            logger.info("Web server stopped")

    async def __aenter__(self) -> "WebInterface":
        await self.initialize()
        return self

    async def __aexit__(self, *args: Any) -> None:
        await self.shutdown()

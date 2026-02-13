"""
Main application entry point for Nanobot.

This module sets up the FastAPI application, initializes all components,
and handles the application lifecycle.
"""

import asyncio
import logging
import signal
import sys
from contextlib import asynccontextmanager
from typing import AsyncGenerator, Optional

from fastapi import FastAPI, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from nanobot.config import Settings, get_settings
from nanobot.health import HealthManager, HealthStatus, SystemHealth, get_health_manager

# Set up logging
logger = logging.getLogger(__name__)

# Global references for cleanup
_health_manager: Optional[HealthManager] = None
_shutdown_event: Optional[asyncio.Event] = None


async def initialize_providers(settings: Settings) -> None:
    """
    Initialize all LLM providers based on configuration.
    
    Args:
        settings: Application settings.
    """
    try:
        from nanobot.providers.litellm_provider import LiteLLMProvider
        
        provider = LiteLLMProvider(
            provider_name=settings.llm.provider.value,
            model=settings.llm.model,
            api_key=settings.llm.api_key,
            base_url=settings.llm.base_url,
            timeout=settings.llm.timeout,
            retry_count=settings.llm.retry_count,
        )
        await provider.initialize()
        
        # Register with health manager
        health_manager = get_health_manager()
        health_manager.register("llm", provider)
        
        logger.info(
            f"Initialized LLM provider: {settings.llm.provider.value}/"
            f"{settings.llm.model}"
        )
    except Exception as e:
        logger.error(f"Failed to initialize LLM provider: {e}")
        raise


async def initialize_channels(settings: Settings) -> None:
    """
    Initialize all configured channels.
    
    Args:
        settings: Application settings.
    """
    channels = settings.list_configured_channels()
    
    if not channels:
        logger.info("No channels configured")
        return
    
    logger.info(f"Initializing channels: {', '.join(channels)}")
    
    for channel_name in channels:
        try:
            config = settings.get_channel_config(channel_name)
            if config and config.enabled:
                logger.info(f"Channel '{channel_name}' ({config.type.value}) enabled")
                # TODO: Initialize actual channel handlers here
            else:
                logger.debug(f"Channel '{channel_name}' disabled or not configured")
        except Exception as e:
            logger.error(f"Failed to initialize channel '{channel_name}': {e}")


async def startup() -> None:
    """
    Run startup tasks.
    
    This function is called when the application starts.
    It initializes all components and services.
    """
    settings = get_settings()
    
    # Configure logging
    settings.configure_logging()
    logger.info(f"Starting Nanobot in {settings.environment} mode")
    
    # Initialize health manager
    global _health_manager
    _health_manager = get_health_manager()
    _health_manager._check_interval = settings.health_check_interval
    _health_manager._timeout = settings.health_timeout
    
    # Initialize LLM providers
    try:
        await initialize_providers(settings)
    except Exception as e:
        logger.warning(f"LLM provider initialization failed: {e}")
        # Don't fail startup if LLM is not available
    
    # Initialize channels
    await initialize_channels(settings)
    
    # Start health monitoring
    await _health_manager.start_monitoring()
    
    logger.info("Nanobot startup complete")


async def shutdown() -> None:
    """
    Run shutdown tasks.
    
    This function is called when the application shuts down.
    It cleans up all resources and connections.
    """
    logger.info("Shutting down Nanobot...")
    
    # Stop health monitoring
    if _health_manager:
        await _health_manager.stop_monitoring()
    
    # Signal shutdown
    if _shutdown_event:
        _shutdown_event.set()
    
    logger.info("Nanobot shutdown complete")


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    """
    FastAPI lifespan context manager.
    
    This handles startup and shutdown events for the application.
    
    Args:
        app: The FastAPI application instance.
    
    Yields:
        None
    """
    await startup()
    yield
    await shutdown()


def create_app(settings: Optional[Settings] = None) -> FastAPI:
    """
    Create and configure the FastAPI application.
    
    Args:
        settings: Optional settings instance. If not provided, will load defaults.
    
    Returns:
        FastAPI: The configured application instance.
    """
    if settings is None:
        settings = get_settings()
    
    # Create FastAPI app
    app = FastAPI(
        title="Nanobot",
        description="A flexible multi-channel AI bot",
        version="0.1.0",
        docs_url="/docs" if settings.debug else None,
        redoc_url="/redoc" if settings.debug else None,
        openapi_url="/openapi.json" if settings.debug else None,
        lifespan=lifespan,
    )
    
    # Add CORS middleware
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    
    # Exception handlers
    @app.exception_handler(Exception)
    async def global_exception_handler(request: Request, exc: Exception) -> JSONResponse:
        """Handle unhandled exceptions globally."""
        logger.exception("Unhandled exception")
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content={
                "error": "Internal server error",
                "detail": str(exc) if settings.debug else "An unexpected error occurred",
            },
        )
    
    # Health check endpoints
    @app.get("/health", tags=["health"])
    async def health_check() -> dict[str, any]:
        """Basic health check endpoint."""
        health_manager = get_health_manager()
        system_health = await health_manager.check_all()
        
        status_code = status.HTTP_200_OK
        if system_health.overall_status == HealthStatus.UNHEALTHY:
            status_code = status.HTTP_503_SERVICE_UNAVAILABLE
        elif system_health.overall_status == HealthStatus.DEGRADED:
            status_code = status.HTTP_200_OK  # Still operational
        
        response_data = {
            "status": system_health.overall_status,
            "timestamp": system_health.results.get("llm", {}).timestamp.isoformat() 
                        if system_health.results else None,
        }
        
        return JSONResponse(
            status_code=status_code,
            content=response_data,
        )
    
    @app.get("/health/details", tags=["health"])
    async def health_details() -> dict[str, any]:
        """Detailed health check with all component statuses."""
        health_manager = get_health_manager()
        system_health = await health_manager.check_all()
        
        return system_health.to_dict()
    
    @app.get("/ready", tags=["health"])
    async def readiness_check() -> dict[str, any]:
        """Kubernetes-style readiness probe."""
        health_manager = get_health_manager()
        system_health = await health_manager.check_all()
        
        is_ready = system_health.is_healthy
        
        return JSONResponse(
            status_code=status.HTTP_200_OK if is_ready else status.HTTP_503_SERVICE_UNAVAILABLE,
            content={
                "ready": is_ready,
                "status": system_health.overall_status,
            },
        )
    
    @app.get("/live", tags=["health"])
    async def liveness_check() -> dict[str, str]:
        """Kubernetes-style liveness probe."""
        return {"status": "alive"}
    
    # API routes
    @app.get("/api/v1/status", tags=["api"])
    async def api_status() -> dict[str, any]:
        """Get API status and version information."""
        from nanobot import __version__
        
        health_manager = get_health_manager()
        system_health = await health_manager.check_all()
        
        return {
            "version": __version__,
            "status": system_health.overall_status,
            "uptime_seconds": health_manager.uptime_seconds,
            "environment": settings.environment,
        }
    
    @app.post("/api/v1/chat", tags=["api"])
    async def chat(request: Request) -> dict[str, any]:
        """Chat endpoint (placeholder for future implementation)."""
        # TODO: Implement chat endpoint
        return {
            "status": "not_implemented",
            "message": "Chat endpoint will be implemented soon",
        }
    
    # Webhook endpoints for channels
    @app.post("/webhook/{channel}", tags=["webhooks"])
    async def webhook_handler(channel: str, request: Request) -> dict[str, str]:
        """Generic webhook handler for channel integrations."""
        # TODO: Implement channel-specific webhook handlers
        return {"status": "received", "channel": channel}
    
    logger.debug("FastAPI application created")
    return app


# Create the application instance
app = create_app()


def run() -> None:
    """
    Run the application with uvicorn.
    
    This is the main entry point when running the application directly.
    """
    settings = get_settings()
    
    try:
        import uvicorn
        
        uvicorn.run(
            "nanobot.main:app",
            host=settings.host,
            port=settings.port,
            log_level=settings.logging_level.value.lower(),
            access_log=settings.debug,
        )
    except ImportError:
        logger.error("uvicorn is required to run the server")
        logger.error("Install it with: pip install uvicorn[standard]")
        sys.exit(1)


def handle_signal(sig: int, frame: any) -> None:
    """
    Handle shutdown signals gracefully.
    
    Args:
        sig: Signal number.
        frame: Current stack frame.
    """
    logger.info(f"Received signal {sig}, shutting down...")
    sys.exit(0)


# Register signal handlers
signal.signal(signal.SIGINT, handle_signal)
signal.signal(signal.SIGTERM, handle_signal)


if __name__ == "__main__":
    run()

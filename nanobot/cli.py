"""Command-line interface for Nanobot."""

import asyncio
import json
import logging
import sys
from pathlib import Path
from typing import Any, Optional

import click

from nanobot.config import Settings, get_settings, get_settings_path

# Set up logging
logger = logging.getLogger(__name__)


def get_version() -> str:
    """Get the version of nanobot."""
    try:
        from nanobot import __version__
        return __version__
    except ImportError:
        return "unknown"


@click.group()
@click.option(
    "--config",
    "-c",
    type=click.Path(exists=True, dir_okay=False),
    help="Path to configuration file (.env)",
)
@click.option(
    "--debug",
    "-d",
    is_flag=True,
    help="Enable debug mode",
)
@click.version_option(version=get_version(), prog_name="nanobot")
@click.pass_context
def cli(ctx: click.Context, config: Optional[str], debug: bool) -> None:
    """
    Nanobot - A flexible multi-channel AI bot.
    
    Use environment variables with prefix NANOBOT_ to configure.
    Example: NANOBOT_ENVIRONMENT=production
    """
    # Ensure context object exists
    ctx.ensure_object(dict)
    
    # Load configuration
    if config:
        ctx.obj["config_path"] = config
    
    ctx.obj["debug"] = debug
    
    # Configure logging
    settings = get_settings()
    if debug:
        settings.debug = True
        settings.logging_level = "DEBUG"
    settings.configure_logging()


@cli.command()
@click.option(
    "--host",
    "-h",
    default=None,
    help="Host to bind to (default: 0.0.0.0)",
)
@click.option(
    "--port",
    "-p",
    type=int,
    default=None,
    help="Port to bind to (default: 8000)",
)
@click.option(
    "--reload",
    is_flag=True,
    help="Enable auto-reload for development",
)
@click.pass_context
def start(
    ctx: click.Context,
    host: Optional[str],
    port: Optional[int],
    reload: bool,
) -> None:
    """Start the Nanobot server."""
    settings = get_settings()
    
    # Override settings with CLI options
    bind_host = host or settings.host
    bind_port = port or settings.port
    
    logger.info(f"Starting Nanobot server on {bind_host}:{bind_port}")
    logger.info(f"Environment: {settings.environment}")
    
    # Import here to avoid circular imports
    try:
        import uvicorn
        
        uvicorn.run(
            "nanobot.main:app",
            host=bind_host,
            port=bind_port,
            reload=reload,
            log_level=settings.logging_level.value.lower(),
        )
    except ImportError:
        logger.error("uvicorn is required to run the server")
        logger.error("Install it with: pip install uvicorn[standard]")
        sys.exit(1)
    except Exception as e:
        logger.error(f"Failed to start server: {e}")
        sys.exit(1)


@cli.command()
@click.option(
    "--format",
    "output_format",
    type=click.Choice(["json", "table", "simple"]),
    default="table",
    help="Output format",
)
@click.pass_context
def status(ctx: click.Context, output_format: str) -> None:
    """Check the health status of Nanobot."""
    settings = get_settings()
    
    async def check_status() -> dict[str, Any]:
        from nanobot.health import HealthManager, HealthStatus
        
        health_manager = HealthManager(
            check_interval=settings.health_check_interval,
            timeout=settings.health_timeout,
        )
        
        # Register LLM provider health check if available
        try:
            from nanobot.providers.litellm_provider import LiteLLMProvider
            
            provider = LiteLLMProvider(
                provider_name=settings.llm.provider.value,
                model=settings.llm.model,
                api_key=settings.llm.api_key,
                base_url=settings.llm.base_url,
                timeout=settings.llm.timeout,
            )
            await provider.initialize()
            health_manager.register("llm", provider)
        except Exception as e:
            logger.warning(f"Could not initialize LLM provider for health check: {e}")
        
        # Run health checks
        system_health = await health_manager.check_all()
        
        # Clean up
        await health_manager.stop_monitoring()
        
        return system_health.to_dict()
    
    try:
        result = asyncio.run(check_status())
        
        if output_format == "json":
            click.echo(json.dumps(result, indent=2))
        elif output_format == "simple":
            status = result.get("status", "unknown")
            click.echo(f"Status: {status}")
            click.echo(f"Healthy: {result.get('summary', {}).get('healthy', 0)}/"
                      f"{result.get('summary', {}).get('total', 0)}")
        else:  # table format
            click.echo(f"\nNanobot Health Status")
            click.echo(f"=====================")
            click.echo(f"Overall Status: {result.get('status', 'unknown')}")
            click.echo(f"Uptime: {result.get('uptime_seconds', 0):.0f}s")
            click.echo(f"\nComponent Checks:")
            click.echo(f"-----------------")
            
            checks = result.get("checks", {})
            if checks:
                for name, check in checks.items():
                    status_icon = "✓" if check.get("status") == HealthStatus.HEALTHY else "✗"
                    click.echo(f"  {status_icon} {name}: {check.get('status')}")
                    click.echo(f"    {check.get('message', 'No message')}")
                    click.echo(f"    Response time: {check.get('response_time_ms', 0):.2f}ms")
            else:
                click.echo("  No components registered")
            
            click.echo(f"\nSummary: {result.get('summary', {}).get('healthy', 0)}/"
                      f"{result.get('summary', {}).get('total', 0)} healthy")
        
        # Exit with error code if not healthy
        if result.get("status") != HealthStatus.HEALTHY:
            sys.exit(1)
            
    except Exception as e:
        logger.error(f"Failed to check status: {e}")
        sys.exit(1)


@cli.command()
@click.option(
    "--format",
    "output_format",
    type=click.Choice(["json", "yaml", "env"]),
    default="yaml",
    help="Output format",
)
@click.option(
    "--sensitive",
    is_flag=True,
    help="Show sensitive values (use with caution)",
)
@click.pass_context
def config(ctx: click.Context, output_format: str, sensitive: bool) -> None:
    """Show the current configuration."""
    settings = get_settings()
    
    def mask_sensitive(value: Any) -> Any:
        """Mask sensitive values in output."""
        if sensitive:
            return value
        if isinstance(value, str) and len(value) > 10:
            # Mask potential secrets
            if any(keyword in str(value).lower() for keyword in 
                   ["key", "token", "secret", "password", "api"]):
                return f"{value[:4]}***{value[-4:]}"
        return value
    
    def settings_to_dict(settings: Settings) -> dict[str, Any]:
        """Convert settings to a dictionary with optional masking."""
        result: dict[str, Any] = {
            "environment": settings.environment,
            "debug": settings.debug,
            "host": settings.host,
            "port": settings.port,
            "logging": {
                "level": settings.logging_level.value,
                "format": settings.logging_format,
            },
            "health_check": {
                "interval": settings.health_check_interval,
                "timeout": settings.health_timeout,
            },
            "llm": {
                "provider": settings.llm.provider.value,
                "model": settings.llm.model,
                "temperature": settings.llm.temperature,
                "max_tokens": settings.llm.max_tokens,
                "timeout": settings.llm.timeout,
                "retry_count": settings.llm.retry_count,
                "api_key": mask_sensitive(settings.llm.api_key),
                "base_url": settings.llm.base_url,
                "fallback_providers": [p.value for p in settings.llm.fallback_providers],
            },
            "channels": settings.list_configured_channels(),
            "database_url": mask_sensitive(settings.database_url),
            "redis_url": mask_sensitive(settings.redis_url),
            "allowed_hosts": settings.allowed_hosts,
            "cors_origins": settings.cors_origins,
            "rate_limit": {
                "enabled": settings.rate_limit_enabled,
                "requests_per_minute": settings.rate_limit_requests,
            },
        }
        return result
    
    config_dict = settings_to_dict(settings)
    
    if output_format == "json":
        click.echo(json.dumps(config_dict, indent=2))
    elif output_format == "yaml":
        try:
            import yaml
            click.echo(yaml.dump(config_dict, default_flow_style=False))
        except ImportError:
            # Fallback to JSON-like format if PyYAML not installed
            def print_yaml_like(data: Any, indent: int = 0) -> None:
                prefix = "  " * indent
                if isinstance(data, dict):
                    for key, value in data.items():
                        if isinstance(value, (dict, list)) and value:
                            click.echo(f"{prefix}{key}:")
                            print_yaml_like(value, indent + 1)
                        else:
                            click.echo(f"{prefix}{key}: {value}")
                elif isinstance(data, list):
                    for item in data:
                        click.echo(f"{prefix}- {item}")
            print_yaml_like(config_dict)
    elif output_format == "env":
        # Output as environment variables
        def flatten_dict(d: dict[str, Any], parent_key: str = "") -> list[str]:
            items: list[str] = []
            for k, v in d.items():
                new_key = f"{parent_key}_{k.upper()}" if parent_key else k.upper()
                if isinstance(v, dict):
                    items.extend(flatten_dict(v, new_key))
                elif isinstance(v, list):
                    items.append(f"NANOBOT_{new_key}={','.join(str(x) for x in v)}")
                else:
                    items.append(f"NANOBOT_{new_key}={v}")
            return items
        
        for line in flatten_dict(config_dict):
            click.echo(line)
    
    # Show config file location if found
    config_path = get_settings_path()
    if config_path:
        click.echo(f"\n# Configuration loaded from: {config_path}")
    else:
        click.echo("\n# No configuration file found, using defaults and environment variables")


@cli.command()
@click.pass_context
def version(ctx: click.Context) -> None:
    """Show version information."""
    version_str = get_version()
    click.echo(f"Nanobot version {version_str}")
    
    # Show Python version
    click.echo(f"Python {sys.version}")
    
    # Show key dependencies
    dependencies = []
    for pkg in ["fastapi", "uvicorn", "pydantic", "litellm", "click"]:
        try:
            mod = __import__(pkg)
            ver = getattr(mod, "__version__", "unknown")
            dependencies.append(f"{pkg} {ver}")
        except ImportError:
            dependencies.append(f"{pkg} not installed")
    
    click.echo(f"Dependencies: {', '.join(dependencies)}")


def main() -> None:
    """Entry point for the CLI."""
    cli()


if __name__ == "__main__":
    main()

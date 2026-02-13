"""CLI entry point for nanobot-oss-pub."""

import asyncio
import sys

import click

from nanobot import __version__


@click.group()
@click.version_option(version=__version__, prog_name="nanobot")
def cli() -> None:
    """nanobot-oss-pub: Autonomous AI agent framework."""
    pass


@cli.command()
@click.option("--config", "-c", type=click.Path(), help="Path to config file")
@click.option("--debug", is_flag=True, help="Enable debug mode")
def run(config: str | None, debug: bool) -> None:
    """Run the nanobot service."""
    from nanobot.main import main as run_main

    try:
        asyncio.run(run_main(config_path=config, debug=debug))
    except KeyboardInterrupt:
        click.echo("\nShutting down...")
        sys.exit(0)
    except Exception as e:
        click.echo(f"Error: {e}", err=True)
        sys.exit(1)


@cli.command()
def init() -> None:
    """Initialize database and configuration."""
    from nanobot.db.init import init_database

    click.echo("Initializing nanobot...")
    asyncio.run(init_database())
    click.echo("Done! Database initialized at data/nanobot.db")


@cli.command()
def status() -> None:
    """Check service status and configuration."""
    from nanobot.config import Settings

    try:
        settings = Settings()
        click.echo("Configuration loaded successfully!")
        click.echo(f"  Database: {settings.DATABASE_PATH}")
        click.echo(f"  Log level: {settings.LOG_LEVEL.value}")
        click.echo(f"  LLM Model: {settings.LLM_MODEL}")
        click.echo(f"  Telegram: {'enabled' if settings.TELEGRAM_BOT_TOKEN else 'disabled'}")
        click.echo(f"  Web interface: {'enabled' if settings.ENABLE_WEB else 'disabled'}")
    except Exception as e:
        click.echo(f"Configuration error: {e}", err=True)
        sys.exit(1)


def main() -> None:
    """Entry point for the CLI."""
    cli()


if __name__ == "__main__":
    main()

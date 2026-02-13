"""CLI status command — queries the running gateway's health endpoint."""
import json
import urllib.request
from rich.console import Console
from rich.table import Table
from rich.panel import Panel

console = Console()


def show_status(port: int = 18791):
    """Query the health server and display status."""
    try:
        # Health check
        health_url = f"http://localhost:{port}/health"
        with urllib.request.urlopen(health_url, timeout=3) as resp:
            health = json.loads(resp.read())

        # Full metrics
        metrics_url = f"http://localhost:{port}/metrics"
        with urllib.request.urlopen(metrics_url, timeout=3) as resp:
            metrics = json.loads(resp.read())

        _render_dashboard(health, metrics)

    except urllib.error.URLError:
        console.print("[red]❌ Cannot connect to nanobot gateway[/red]")
        console.print(f"   Is it running? Check: sudo systemctl status nanobot")
    except Exception as e:
        console.print(f"[red]Error: {e}[/red]")


def _render_dashboard(health: dict, metrics: dict):
    """Render a rich dashboard from metrics data."""
    agent = metrics.get("agent", {})
    bus = metrics.get("bus", {})
    subsystems = metrics.get("subsystems", {})
    system = metrics.get("system", {})

    # Header
    status_emoji = "✅" if health.get("status") == "healthy" else "❌"
    console.print(Panel(
        f"{status_emoji} nanobot | Up {metrics.get('uptime_human', '?')} | "
        f"PID {system.get('pid', '?')} | {system.get('memory_mb', '?')} MB",
        title="🐈 Nanobot Status",
        border_style="green" if health.get("status") == "healthy" else "red",
    ))

    # Agent metrics table
    table = Table(title="Agent Metrics", show_header=True)
    table.add_column("Metric", style="cyan")
    table.add_column("Value", style="white")
    table.add_row("Model", str(agent.get("model", "?")))
    table.add_row("Tasks Completed", str(agent.get("tasks_completed", 0)))
    table.add_row("Tasks Failed", str(agent.get("tasks_failed", 0)))
    table.add_row("Total Tokens", f"{agent.get('total_tokens', 0):,}")
    table.add_row("Tool Calls", str(agent.get("tool_calls", 0)))
    table.add_row("Human Yields", str(agent.get("human_yields", 0)))
    table.add_row("Queue (in/out)", f"{bus.get('inbound_queue', 0)} / {bus.get('outbound_queue', 0)}")
    console.print(table)

    # Subsystems table
    sub_table = Table(title="Subsystems", show_header=True)
    sub_table.add_column("Subsystem", style="cyan")
    sub_table.add_column("Status", style="white")
    for name, loaded in subsystems.items():
        sub_table.add_row(name, "✅" if loaded else "❌")
    console.print(sub_table)

    # Tools
    tools = agent.get("tool_names", [])
    console.print(f"\n📦 Tools ({len(tools)}): {', '.join(tools)}")

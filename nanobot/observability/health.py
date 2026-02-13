"""
Health check and metrics HTTP server.
Runs alongside the gateway on a separate port.
Endpoints:
    GET /health     — liveness check
    GET /metrics    — JSON metrics
    GET /status     — human-readable dashboard
"""
import asyncio
import json
import time
import platform
import os
from aiohttp import web
from loguru import logger


class HealthServer:
    """Lightweight HTTP server for observability."""

    def __init__(self, agent_loop, bus, channels=None, port=18791):
        self.agent = agent_loop
        self.bus = bus
        self.channels = channels
        self.port = port
        self._start_time = time.time()
        self._app = None
        self._runner = None

    def _uptime(self) -> str:
        seconds = int(time.time() - self._start_time)
        hours, remainder = divmod(seconds, 3600)
        minutes, secs = divmod(remainder, 60)
        return f"{hours}h {minutes}m {secs}s"

    def _collect_metrics(self) -> dict:
        """Collect all metrics from agent and bus."""
        a = self.agent
        metrics = {
            "uptime_seconds": round(time.time() - self._start_time, 1),
            "uptime_human": self._uptime(),
            "system": {
                "platform": platform.system(),
                "python": platform.python_version(),
                "pid": os.getpid(),
                "memory_mb": self._get_memory_mb(),
            },
            "agent": {
                "running": getattr(a, '_running', False),
                "processing": getattr(a, '_processing', False),
                "tasks_completed": getattr(a, '_tasks_completed', 0),
                "tasks_failed": getattr(a, '_tasks_failed', 0),
                "total_tokens": getattr(a, '_total_tokens', 0),
                "tool_calls": getattr(a, '_tool_calls', 0),
                "human_yields": getattr(a, '_human_yields', 0),
                "tools_registered": len(a.tools) if hasattr(a, 'tools') else 0,
                "tool_names": a.tools.tool_names if hasattr(a, 'tools') else [],
                "model": getattr(a, 'model', 'unknown'),
            },
            "bus": {
                "inbound_queue": getattr(self.bus, 'inbound_size', 0),
                "outbound_queue": getattr(self.bus, 'outbound_size', 0),
            },
            "subsystems": {
                "metacognition": getattr(a, '_meta', None) is not None,
                "shared_memory": getattr(a, '_shared_memory', None) is not None,
                "router": getattr(a, '_router', None) is not None,
                "yield_protocol": getattr(a, '_yield_protocol', None) is not None,
                "subagent_manager": getattr(a, '_subagent_manager', None) is not None,
                "brancher": getattr(a, '_brancher', None) is not None,
                "validator": getattr(a, '_validator', None) is not None,
            },
        }

        if self.channels:
            metrics["channels"] = {
                "enabled": getattr(self.channels, 'enabled_channels', []),
            }

        return metrics

    def _get_memory_mb(self) -> float:
        try:
            import resource
            usage = resource.getrusage(resource.RUSAGE_SELF)
            return round(usage.ru_maxrss / 1024, 1)
        except Exception:
            return 0.0

    # ── HTTP Handlers ───────────────────────────────────────

    async def handle_health(self, request):
        """GET /health — simple liveness check."""
        healthy = self.agent._running
        status = 200 if healthy else 503
        return web.json_response({
            "status": "healthy" if healthy else "unhealthy",
            "uptime": self._uptime(),
        }, status=status)

    async def handle_metrics(self, request):
        """GET /metrics — full JSON metrics."""
        return web.json_response(self._collect_metrics())

    async def handle_status(self, request):
        """GET /status — human-readable status page."""
        m = self._collect_metrics()
        lines = [
            "╔══════════════════════════════════════════╗",
            "║          🐈 NANOBOT STATUS               ║",
            "╚══════════════════════════════════════════╝",
            "",
            f"  Uptime:      {m['uptime_human']}",
            f"  PID:         {m['system']['pid']}",
            f"  Memory:      {m['system']['memory_mb']} MB",
            f"  Model:       {m['agent']['model']}",
            "",
            "── Agent ──────────────────────────────────",
            f"  Running:     {'✅' if m['agent']['running'] else '❌'}",
            f"  Processing:  {'🔄' if m['agent']['processing'] else '💤'}",
            f"  Completed:   {m['agent']['tasks_completed']}",
            f"  Failed:      {m['agent']['tasks_failed']}",
            f"  Tokens:      {m['agent']['total_tokens']:,}",
            f"  Tool calls:  {m['agent']['tool_calls']}",
            f"  Yields:      {m['agent']['human_yields']}",
            f"  Tools:       {', '.join(m['agent']['tool_names'])}",
            "",
            "── Queue ──────────────────────────────────",
            f"  Inbound:     {m['bus']['inbound_queue']}",
            f"  Outbound:    {m['bus']['outbound_queue']}",
            "",
            "── Subsystems ─────────────────────────────",
        ]
        for name, loaded in m["subsystems"].items():
            lines.append(f"  {name:20s} {'✅' if loaded else '❌'}")

        if "channels" in m:
            lines.append("")
            lines.append("── Channels ───────────────────────────────")
            lines.append(f"  Enabled:     {', '.join(m['channels']['enabled'])}")

        text = "\n".join(lines)
        return web.Response(text=text, content_type="text/plain")

    # ── Server Lifecycle ────────────────────────────────────

    async def start(self):
        """Start the health/metrics HTTP server."""
        self._app = web.Application()
        self._app.router.add_get("/health", self.handle_health)
        self._app.router.add_get("/metrics", self.handle_metrics)
        self._app.router.add_get("/status", self.handle_status)

        self._runner = web.AppRunner(self._app)
        await self._runner.setup()
        site = web.TCPSite(self._runner, "0.0.0.0", self.port)
        await site.start()
        logger.info(f"📊 Health server on http://0.0.0.0:{self.port}/health")

    async def stop(self):
        if self._runner:
            await self._runner.cleanup()

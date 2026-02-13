"""
Health check and metrics HTTP server.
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
                "running": getattr(a, "_running", False),
                "processing": getattr(a, "_processing", False),
                "tasks_completed": getattr(a, "_tasks_completed", 0),
                "tasks_failed": getattr(a, "_tasks_failed", 0),
                "total_tokens": getattr(a, "_total_tokens", 0),
                "tool_calls": getattr(a, "_tool_calls", 0),
                "human_yields": getattr(a, "_human_yields", 0),
                "tools_registered": len(a.tools) if hasattr(a, "tools") else 0,
                "tool_names": a.tools.tool_names if hasattr(a, "tools") else [],
                "model": getattr(a, "model", "unknown"),
            },
            "bus": {
                "inbound_queue": getattr(self.bus, "inbound_size", 0),
                "outbound_queue": getattr(self.bus, "outbound_size", 0),
                "active_sessions": getattr(self.bus, "active_session_count", 0),
                "session_lanes": getattr(self.bus, "session_lane_count", 0),
            },
            "subsystems": self.agent.subsystem_status if hasattr(self.agent, "subsystem_status") else {},
        }

        # Lane stats
        if hasattr(self.bus, "get_lane_stats"):
            metrics["lanes"] = self.bus.get_lane_stats()

        # Yield stats
        ym = getattr(a, "_yield_protocol", None)
        if ym:
            yield_mgr = ym.get("yield_manager")
            if yield_mgr and hasattr(yield_mgr, "stats"):
                metrics["yields"] = yield_mgr.stats

        # Metacognition budget
        meta = getattr(a, "_meta", None)
        if meta and hasattr(meta, "budget"):
            b = meta.budget
            metrics["metacognition"] = {
                "tokens_used": b.tokens_used,
                "token_limit": b.token_limit,
                "cost_spent": round(b.cost_spent, 4),
                "cost_limit": b.cost_limit_usd,
                "budget_remaining": round(b.budget_remaining_fraction, 2),
            }

        # Shared memory summary
        sm = getattr(a, "_shared_memory", None)
        if sm:
            metrics["shared_memory"] = {
                "entries": len(sm._entries),
                "conflicts_unresolved": len(sm.get_conflicts(unresolved_only=True)),
            }

        # Cache stats
        cache = getattr(a, "_cache", None)
        if cache and hasattr(cache, "stats"):
            metrics["cache"] = cache.stats

        # Subagent count
        sub = getattr(a, "_subagent_manager", None)
        if sub:
            metrics["subagents"] = {
                "running": sub.get_running_count(),
                "max": sub.MAX_CONCURRENT,
            }

        if self.channels:
            metrics["channels"] = {
                "enabled": getattr(self.channels, "enabled_channels", []),
            }

        return metrics

    def _get_memory_mb(self) -> float:
        try:
            import resource
            usage = resource.getrusage(resource.RUSAGE_SELF)
            return round(usage.ru_maxrss / 1024, 1)
        except Exception:
            return 0.0

    # -- HTTP Handlers --

    async def handle_health(self, request):
        """GET /health"""
        healthy = self.agent._running
        status = 200 if healthy else 503
        return web.json_response(
            {"status": "healthy" if healthy else "unhealthy", "uptime": self._uptime()},
            status=status,
        )

    async def handle_metrics(self, request):
        """GET /metrics"""
        return web.json_response(self._collect_metrics())

    async def handle_status(self, request):
        """GET /status"""
        m = self._collect_metrics()
        lines = [
            "============================================",
            "          NANOBOT STATUS                    ",
            "============================================",
            "",
            f"  Uptime:      {m['uptime_human']}",
            f"  PID:         {m['system']['pid']}",
            f"  Memory:      {m['system']['memory_mb']} MB",
            f"  Model:       {m['agent']['model']}",
            "",
            "-- Agent -----------------------------------",
            f"  Running:     {'YES' if m['agent']['running'] else 'NO'}",
            f"  Processing:  {'YES' if m['agent']['processing'] else 'NO'}",
            f"  Completed:   {m['agent']['tasks_completed']}",
            f"  Failed:      {m['agent']['tasks_failed']}",
            f"  Tokens:      {m['agent']['total_tokens']:,}",
            f"  Tool calls:  {m['agent']['tool_calls']}",
            f"  Yields:      {m['agent']['human_yields']}",
            f"  Tools:       {', '.join(m['agent']['tool_names'])}",
            "",
            "-- Queue -----------------------------------",
            f"  Inbound:     {m['bus']['inbound_queue']}",
            f"  Outbound:    {m['bus']['outbound_queue']}",
            f"  Active sess: {m['bus'].get('active_sessions', 0)}",
            f"  Sess lanes:  {m['bus'].get('session_lanes', 0)}",
        ]

        if "lanes" in m:
            lanes = m["lanes"]
            lines.append("")
            lines.append("-- Lanes -----------------------------------")
            lines.append(f"  System:      {lanes.get('system', {}).get('pending', 0)} pending")
            lines.append(f"  Background:  {lanes.get('background', {}).get('pending', 0)} pending")
            sess = lanes.get("sessions", {})
            lines.append(f"  Sessions:    {sess.get('total_lanes', 0)} lanes, {sess.get('active', 0)} active")
            lines.append(f"  Steers:      {lanes.get('steer_pending', 0)} pending")
            lines.append(f"  Interrupts:  {lanes.get('interrupt_pending', 0)} pending")
            if lanes.get("mode_counts"):
                lines.append(f"  Mode counts: {lanes['mode_counts']}")

        if "metacognition" in m:
            mc = m["metacognition"]
            lines.append("")
            lines.append("-- Metacognition ---------------------------")
            lines.append(f"  Tokens:      {mc['tokens_used']:,} / {mc['token_limit']:,}")
            lines.append(f"  Cost:        ${mc['cost_spent']:.4f} / ${mc['cost_limit']:.2f}")
            lines.append(f"  Budget left: {mc['budget_remaining']:.0%}")

        if "yields" in m:
            y = m["yields"]
            lines.append("")
            lines.append("-- Yields ----------------------------------")
            lines.append(f"  Pending:     {y.get('pending', 0)}")
            lines.append(f"  Resolved:    {y.get('resolved', 0)}")
            lines.append(f"  Blocking:    {y.get('blocking', 0)}")

        if "shared_memory" in m:
            sm = m["shared_memory"]
            lines.append("")
            lines.append("-- Shared Memory ---------------------------")
            lines.append(f"  Entries:     {sm.get('entries', 0)}")
            lines.append(f"  Conflicts:   {sm.get('conflicts_unresolved', 0)}")

        if "subagents" in m:
            sa = m["subagents"]
            lines.append("")
            lines.append("-- Subagents -------------------------------")
            lines.append(f"  Running:     {sa.get('running', 0)} / {sa.get('max', 8)}")

        lines.append("")
        lines.append("-- Subsystems ------------------------------")
        for name, loaded in m["subsystems"].items():
            lines.append(f"  {name:20s} {'YES' if loaded else 'NO'}")

        if "channels" in m:
            lines.append("")
            lines.append("-- Channels --------------------------------")
            lines.append(f"  Enabled:     {', '.join(m['channels']['enabled'])}")

        text = "\n".join(lines)
        return web.Response(text=text, content_type="text/plain")

    # -- Server Lifecycle --

    async def start(self):
        self._app = web.Application()
        self._app.router.add_get("/health", self.handle_health)
        self._app.router.add_get("/metrics", self.handle_metrics)
        self._app.router.add_get("/status", self.handle_status)
        self._runner = web.AppRunner(self._app)
        await self._runner.setup()
        site = web.TCPSite(self._runner, "0.0.0.0", self.port)
        await site.start()
        logger.info(f"Health server on http://0.0.0.0:{self.port}/health")

    async def stop(self):
        if self._runner:
            await self._runner.cleanup()

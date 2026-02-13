"""Daily cost tracking with Telegram alerts.

Tracks cumulative daily LLM API spend and alerts the user
via Telegram when thresholds are crossed.
"""

import json
from datetime import datetime, date
from pathlib import Path
from typing import Any, Callable, Awaitable

from loguru import logger


class CostTracker:
    """
    Tracks daily API costs and sends Telegram alerts at thresholds.

    Thresholds are one-shot per day — once \$10 alert fires,
    it won't fire again until \$20 is crossed.
    """

    DEFAULT_THRESHOLDS = [10, 20, 30, 50, 100, 500]

    def __init__(
        self,
        data_dir: Path,
        thresholds: list[float] | None = None,
        alert_callback: Callable[[str], Awaitable[None]] | None = None,
    ):
        self.data_dir = data_dir
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.thresholds = sorted(thresholds or self.DEFAULT_THRESHOLDS)
        self._alert_callback = alert_callback

        # Daily state
        self._today: str = ""
        self._daily_total: float = 0.0
        self._daily_calls: int = 0
        self._alerted_thresholds: set[float] = set()
        self._model_costs: dict[str, float] = {}

        # Load today's state
        self._load_today()

    def _state_file(self, day: str) -> Path:
        return self.data_dir / f"cost_{day}.json"

    def _load_today(self) -> None:
        """Load or reset daily state."""
        today = date.today().isoformat()
        if today != self._today:
            # New day — reset
            self._today = today
            self._daily_total = 0.0
            self._daily_calls = 0
            self._alerted_thresholds = set()
            self._model_costs = {}

        # Try loading persisted state
        state_file = self._state_file(today)
        if state_file.exists():
            try:
                data = json.loads(state_file.read_text())
                self._daily_total = data.get("total", 0.0)
                self._daily_calls = data.get("calls", 0)
                self._alerted_thresholds = set(data.get("alerted", []))
                self._model_costs = data.get("by_model", {})
            except Exception:
                pass

    def _save_today(self) -> None:
        """Persist daily state."""
        try:
            state_file = self._state_file(self._today)
            data = {
                "date": self._today,
                "total": round(self._daily_total, 4),
                "calls": self._daily_calls,
                "alerted": list(self._alerted_thresholds),
                "by_model": {k: round(v, 4) for k, v in self._model_costs.items()},
            }
            state_file.write_text(json.dumps(data, indent=2))
        except Exception as e:
            logger.warning(f"Failed to save cost state: {e}")

    async def record(
        self,
        cost: float,
        model: str = "unknown",
        input_tokens: int = 0,
        output_tokens: int = 0,
        source: str = "main",
    ) -> None:
        """Record a cost and check thresholds."""
        # Handle day rollover
        today = date.today().isoformat()
        if today != self._today:
            self._load_today()

        self._daily_total += cost
        self._daily_calls += 1
        self._model_costs[model] = self._model_costs.get(model, 0.0) + cost

        logger.debug(
            f"💰 Cost: ${cost:.4f} ({model}, {source}) — "
            f"daily total: ${self._daily_total:.2f} ({self._daily_calls} calls)"
        )

        # Check thresholds
        for threshold in self.thresholds:
            if threshold not in self._alerted_thresholds and self._daily_total >= threshold:
                self._alerted_thresholds.add(threshold)
                await self._send_alert(threshold)

        # Persist every 10 calls
        if self._daily_calls % 10 == 0:
            self._save_today()

    async def _send_alert(self, threshold: float) -> None:
        """Send a cost alert."""
        # Build breakdown
        breakdown = "\n".join(
            f"  • {model}: ${cost:.2f}"
            for model, cost in sorted(self._model_costs.items(), key=lambda x: -x[1])
        )

        msg = (
            f"⚠️ COST ALERT: Daily spend has exceeded ${threshold:.0f}\n\n"
            f"📊 Today's total: ${self._daily_total:.2f}\n"
            f"📞 API calls: {self._daily_calls}\n"
            f"📅 Date: {self._today}\n\n"
            f"By model:\n{breakdown}\n\n"
            f"Next alert at: ${self._next_threshold(threshold):.0f}"
            if self._next_threshold(threshold) else
            f"⚠️ COST ALERT: Daily spend has exceeded ${threshold:.0f}\n\n"
            f"📊 Today's total: ${self._daily_total:.2f}\n"
            f"📞 API calls: {self._daily_calls}\n"
            f"📅 Date: {self._today}\n\n"
            f"By model:\n{breakdown}\n\n"
            f"🚨 This is the highest threshold!"
        )

        logger.warning(f"💰 COST ALERT: ${threshold:.0f} threshold crossed — daily total: ${self._daily_total:.2f}")

        if self._alert_callback:
            try:
                await self._alert_callback(msg)
            except Exception as e:
                logger.error(f"Failed to send cost alert: {e}")

        self._save_today()

    def _next_threshold(self, current: float) -> float | None:
        """Get the next threshold above current."""
        for t in self.thresholds:
            if t > current:
                return t
        return None

    def set_alert_callback(self, callback: Callable[[str], Awaitable[None]]) -> None:
        """Set the alert callback (usually sends Telegram message)."""
        self._alert_callback = callback

    @property
    def daily_total(self) -> float:
        return self._daily_total

    @property
    def daily_calls(self) -> int:
        return self._daily_calls

    def get_summary(self) -> dict[str, Any]:
        """Get current cost summary."""
        self._load_today()
        return {
            "date": self._today,
            "total": round(self._daily_total, 4),
            "calls": self._daily_calls,
            "by_model": {k: round(v, 4) for k, v in self._model_costs.items()},
            "thresholds": self.thresholds,
            "alerted": sorted(self._alerted_thresholds),
            "next_alert": self._next_threshold(self._daily_total),
        }

    def force_save(self) -> None:
        """Force save current state."""
        self._save_today()

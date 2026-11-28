"""Inactivity watchdog and bounded auto-rejoin monitor."""

from __future__ import annotations

from dataclasses import dataclass
import time
from typing import Any


@dataclass(slots=True)
class WatchdogStatus:
    last_progress_ts: float
    consecutive_restarts: int
    is_stuck: bool
    idle_seconds: float


class WatchdogMonitor:
    """Monitors stage progress timestamps and caps consecutive auto-restarts."""

    def __init__(self, stuck_minutes: float = 15.0, max_restarts: int = 2) -> None:
        self.stuck_minutes = max(1.0, float(stuck_minutes))
        self.max_restarts = max(0, int(max_restarts))
        self.last_progress_ts = time.monotonic()
        self.consecutive_restarts = 0
        self._stuck_notified = False

    def mark_progress(self, now: float | None = None) -> None:
        self.last_progress_ts = time.monotonic() if now is None else float(now)
        self.consecutive_restarts = 0
        self._stuck_notified = False

    def check(self, now: float | None = None) -> WatchdogStatus:
        cur = time.monotonic() if now is None else float(now)
        idle_s = max(0.0, cur - self.last_progress_ts)
        is_stuck = idle_s >= self.stuck_minutes * 60.0
        return WatchdogStatus(
            last_progress_ts=self.last_progress_ts,
            consecutive_restarts=self.consecutive_restarts,
            is_stuck=is_stuck,
            idle_seconds=idle_s,
        )

    def should_notify_stuck(self, now: float | None = None) -> bool:
        st = self.check(now=now)
        if st.is_stuck and not self._stuck_notified:
            self._stuck_notified = True
            return True
        return False

    def can_restart(self) -> bool:
        return self.consecutive_restarts < self.max_restarts

    def register_restart(self, now: float | None = None) -> dict[str, Any]:
        if not self.can_restart():
            return {"allowed": False, "consecutive_restarts": self.consecutive_restarts}
        self.consecutive_restarts += 1
        self.last_progress_ts = time.monotonic() if now is None else float(now)
        self._stuck_notified = False
        return {"allowed": True, "consecutive_restarts": self.consecutive_restarts}

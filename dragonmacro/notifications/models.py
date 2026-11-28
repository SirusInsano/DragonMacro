"""Notification event model and persistent offline retry queue."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
import json
from pathlib import Path
import threading
import time
from typing import Any
import uuid

from dragonmacro.storage.config import atomic_write_json

MAX_QUEUE_EVENTS = 400


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@dataclass(slots=True)
class NotificationEvent:
    kind: str  # "win" | "loss" | "rare_drop" | "disconnect" | "stuck" | "stopped" | "summary" | "test"
    title: str
    message: str
    fields: list[tuple[str, str]] = field(default_factory=list)
    game_name: str = "Anime Adventures"
    account_label: str = ""
    map_name: str = ""
    result: str = ""
    duration: str = ""
    drops: list[str] = field(default_factory=list)
    screenshot_bytes: bytes | None = None
    screenshot_name: str = "screenshot.png"
    ping: bool = False
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:16])
    created_at: str = field(default_factory=_utc_now_iso)

    def render_footer(self, template: dict[str, Any] | None = None) -> str:
        raw = str((template or {}).get("footer") or f"DragonMacro • {self.game_name}")
        game = self.game_name or "DragonMacro"
        label = self.result or self.kind or ""
        rendered = (
            raw.replace("{game_name}", game)
            .replace("{game}", game)
            .replace("{event_label}", label)
            .strip()
        )
        return (rendered or f"DragonMacro • {game}")[:180]

    def to_plain_text(self, include_footer: str = "") -> str:
        lines = [f"🔔 {self.title}"]
        if self.message:
            lines.append(self.message)
        for k, v in self.fields:
            if k or v:
                lines.append(f"• {k}: {v}" if k else f"• {v}")
        if self.drops:
            lines.append("🎁 Drops: " + ", ".join(self.drops))
        if include_footer:
            lines.append(f"— {include_footer}")
        return "\n".join(lines).strip()

    def to_serializable(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "kind": self.kind,
            "title": self.title,
            "message": self.message,
            "fields": [[str(k), str(v)] for k, v in self.fields],
            "game_name": self.game_name,
            "account_label": self.account_label,
            "map_name": self.map_name,
            "result": self.result,
            "duration": self.duration,
            "drops": list(self.drops),
            "screenshot_name": self.screenshot_name,
            "ping": bool(self.ping),
            "created_at": self.created_at,
        }

    @classmethod
    def from_serializable(cls, data: dict[str, Any], screenshot_bytes: bytes | None = None) -> "NotificationEvent":
        return cls(
            id=str(data.get("id", uuid.uuid4().hex[:16])),
            kind=str(data.get("kind", "info")),
            title=str(data.get("title", "DragonMacro")),
            message=str(data.get("message", "")),
            fields=[(str(f[0]), str(f[1])) for f in data.get("fields", []) if isinstance(f, (list, tuple)) and len(f) >= 2],
            game_name=str(data.get("game_name", "")),
            account_label=str(data.get("account_label", "")),
            map_name=str(data.get("map_name", "")),
            result=str(data.get("result", "")),
            duration=str(data.get("duration", "")),
            drops=[str(d) for d in data.get("drops", [])],
            screenshot_bytes=screenshot_bytes,
            screenshot_name=str(data.get("screenshot_name", "screenshot.png")),
            ping=bool(data.get("ping", False)),
            created_at=str(data.get("created_at", _utc_now_iso())),
        )


@dataclass(slots=True)
class QueuedDelivery:
    delivery_id: str
    channel: str
    event: dict[str, Any]
    image_file: str = ""
    status: str = "pending"  # "pending" | "delivered" | "failed"
    attempts: int = 0
    next_retry_ts: float = 0.0
    last_error: str = ""
    created_at: str = field(default_factory=_utc_now_iso)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class EventQueue:
    """Persistent offline delivery queue per `(event, channel)` with exponential backoff."""

    def __init__(self, queue_file: Path, images_dir: Path) -> None:
        self.queue_file = Path(queue_file)
        self.images_dir = Path(images_dir)
        self.images_dir.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._items: list[QueuedDelivery] = []
        self.load()

    def load(self) -> None:
        with self._lock:
            self._items = []
            if not self.queue_file.exists():
                return
            try:
                raw = json.loads(self.queue_file.read_text(encoding="utf-8"))
                if isinstance(raw, list):
                    for item in raw[-MAX_QUEUE_EVENTS:]:
                        if not isinstance(item, dict):
                            continue
                        self._items.append(
                            QueuedDelivery(
                                delivery_id=str(item.get("delivery_id", uuid.uuid4().hex[:12])),
                                channel=str(item.get("channel", "")),
                                event=dict(item.get("event", {})),
                                image_file=str(item.get("image_file", "")),
                                status=str(item.get("status", "pending")),
                                attempts=int(item.get("attempts", 0)),
                                next_retry_ts=float(item.get("next_retry_ts", 0.0)),
                                last_error=str(item.get("last_error", "")),
                                created_at=str(item.get("created_at", _utc_now_iso())),
                            )
                        )
            except Exception:
                self._items = []

    def _save_locked(self) -> None:
        if len(self._items) > MAX_QUEUE_EVENTS:
            removed = self._items[:-MAX_QUEUE_EVENTS]
            self._items = self._items[-MAX_QUEUE_EVENTS:]
            for r in removed:
                self._cleanup_image_if_unused_locked(r.image_file)
        atomic_write_json(self.queue_file, [it.to_dict() for it in self._items])

    def _cleanup_image_if_unused_locked(self, image_file: str) -> None:
        if not image_file:
            return
        if any(it.image_file == image_file and it.status == "pending" for it in self._items):
            return
        p = self.images_dir / image_file
        if p.exists():
            try:
                p.unlink()
            except Exception:
                pass

    def enqueue(self, channel: str, event: NotificationEvent, error: str = "") -> QueuedDelivery:
        with self._lock:
            img_name = ""
            if event.screenshot_bytes:
                ext = Path(event.screenshot_name or "shot.png").suffix or ".png"
                img_name = f"{event.id}{ext}"
                img_path = self.images_dir / img_name
                if not img_path.exists():
                    img_path.write_bytes(event.screenshot_bytes)

            item = QueuedDelivery(
                delivery_id=uuid.uuid4().hex[:12],
                channel=channel,
                event=event.to_serializable(),
                image_file=img_name,
                status="pending",
                attempts=1 if error else 0,
                next_retry_ts=time.time() + (15.0 if error else 0.0),
                last_error=error[:240],
            )
            self._items.append(item)
            self._save_locked()
            return item

    def due_items(self, now: float | None = None) -> list[QueuedDelivery]:
        cur = time.time() if now is None else float(now)
        with self._lock:
            return [it for it in self._items if it.status == "pending" and it.next_retry_ts <= cur]

    def load_event_from_item(self, item: QueuedDelivery) -> NotificationEvent:
        img_bytes: bytes | None = None
        if item.image_file:
            p = self.images_dir / item.image_file
            if p.exists():
                img_bytes = p.read_bytes()
        return NotificationEvent.from_serializable(item.event, screenshot_bytes=img_bytes)

    def mark_delivered(self, delivery_id: str) -> None:
        with self._lock:
            for it in self._items:
                if it.delivery_id == delivery_id:
                    it.status = "delivered"
                    it.last_error = ""
                    self._cleanup_image_if_unused_locked(it.image_file)
                    break
            self._save_locked()

    def mark_failed(self, delivery_id: str, error: str) -> None:
        with self._lock:
            for it in self._items:
                if it.delivery_id == delivery_id:
                    it.attempts += 1
                    delay = min(300.0, 15.0 * (2 ** min(5, it.attempts - 1)))
                    it.next_retry_ts = time.time() + delay
                    it.last_error = str(error)[:240]
                    break
            self._save_locked()

    def stats(self) -> dict[str, Any]:
        with self._lock:
            pending = sum(1 for it in self._items if it.status == "pending")
            delivered = sum(1 for it in self._items if it.status == "delivered")
            recent = [
                {
                    "id": it.delivery_id,
                    "channel": it.channel,
                    "title": it.event.get("title", ""),
                    "status": it.status,
                    "attempts": it.attempts,
                    "last_error": it.last_error,
                    "created_at": it.created_at,
                }
                for it in self._items[-20:]
            ]
            return {
                "total": len(self._items),
                "pending": pending,
                "delivered": delivered,
                "recent": list(reversed(recent)),
            }

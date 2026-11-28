"""Data models for DragonHub community route & macro packs."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Any


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@dataclass(slots=True)
class MarketplaceItem:
    id: str
    title: str
    summary: str
    game_id: str
    game_name: str
    place_id: str
    category: str  # "route" | "build_order" | "placement" | "full_pack" | "macro"
    author: str
    version: str = "1.0.0"
    downloads: int = 0
    likes: int = 0
    tags: list[str] = field(default_factory=list)
    verified_safe: bool = True
    created_at: str = field(default_factory=utc_now_iso)
    source: str = "local"  # "builtin" | "local" | "remote"
    pack: dict[str, Any] = field(default_factory=dict)

    def to_summary_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "title": self.title,
            "summary": self.summary,
            "game_id": self.game_id,
            "game_name": self.game_name,
            "place_id": self.place_id,
            "category": self.category,
            "author": self.author,
            "version": self.version,
            "downloads": self.downloads,
            "likes": self.likes,
            "tags": list(self.tags),
            "verified_safe": self.verified_safe,
            "created_at": self.created_at,
            "source": self.source,
            "routes_count": len(self.pack.get("routes") or {}),
            "build_orders_count": len(self.pack.get("build_orders") or {}),
            "placements_count": len(self.pack.get("placement_profiles") or {}),
        }

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

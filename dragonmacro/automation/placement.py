"""Placement spot models, shape pattern generators, and per-game profile persistence."""

from __future__ import annotations

from dataclasses import asdict, dataclass
import json
import math
from pathlib import Path
from typing import Any

from dragonmacro.storage.config import atomic_write_json


@dataclass(slots=True)
class PlacementSpot:
    x: int
    y: int
    unit_slot: int = 1
    kind: str = "ground"  # "ground" | "hill"
    label: str = ""

    def clamped(self) -> "PlacementSpot":
        return PlacementSpot(
            x=max(12, min(788, int(self.x))),
            y=max(12, min(587, int(self.y))),
            unit_slot=max(1, min(6, int(self.unit_slot))),
            kind="hill" if self.kind == "hill" else "ground",
            label=str(self.label or ""),
        )

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def generate_pattern_points(
    shape: str,
    *,
    center_x: int = 400,
    center_y: int = 300,
    count: int = 6,
    radius_x: int = 90,
    radius_y: int = 70,
    spacing: int = 44,
    cols: int = 3,
    unit_slot: int = 1,
    kind: str = "ground",
) -> list[dict[str, Any]]:
    """Generate placement points in 800x599 client coordinates for common shapes."""
    count = max(1, min(24, int(count)))
    cols = max(1, min(8, int(cols)))
    spacing = max(12, min(180, int(spacing)))
    shape = (shape or "grid").strip().lower()
    pts: list[tuple[int, int]] = []

    if shape == "grid":
        rows = math.ceil(count / cols)
        start_x = center_x - ((cols - 1) * spacing) / 2.0
        start_y = center_y - ((rows - 1) * spacing) / 2.0
        for i in range(count):
            r = i // cols
            c = i % cols
            pts.append((int(round(start_x + c * spacing)), int(round(start_y + r * spacing))))
    elif shape == "circle":
        for i in range(count):
            ang = (2.0 * math.pi * i) / count - math.pi / 2.0
            pts.append((
                int(round(center_x + radius_x * math.cos(ang))),
                int(round(center_y + radius_y * math.sin(ang))),
            ))
    elif shape == "spiral":
        for i in range(count):
            t = i / max(1, count - 1)
            ang = i * 1.15
            rx = radius_x * (0.2 + 0.8 * t)
            ry = radius_y * (0.2 + 0.8 * t)
            pts.append((
                int(round(center_x + rx * math.cos(ang))),
                int(round(center_y + ry * math.sin(ang))),
            ))
    elif shape == "line":
        start_x = center_x - ((count - 1) * spacing) / 2.0
        for i in range(count):
            pts.append((int(round(start_x + i * spacing)), int(center_y)))
    elif shape == "diamond":
        anchors = [
            (0, -radius_y),
            (radius_x, 0),
            (0, radius_y),
            (-radius_x, 0),
        ]
        for i in range(count):
            ax, ay = anchors[i % 4]
            ring = 1.0 - (i // 4) * 0.35
            pts.append((int(round(center_x + ax * ring)), int(round(center_y + ay * ring))))
    else:
        raise ValueError(f"Formato de padrão não suportado: {shape}")

    spots = [
        PlacementSpot(x=px, y=py, unit_slot=unit_slot, kind=kind, label=f"{shape}#{i+1}").clamped().to_dict()
        for i, (px, py) in enumerate(pts)
    ]
    return spots


class PlacementStore:
    """Stores per-game placement profiles under `data/games/<game_id>/placements/`."""

    def __init__(self, games_dir: Path) -> None:
        self.games_dir = Path(games_dir)

    def _dir(self, game_id: str) -> Path:
        return self.games_dir / game_id / "placements"

    @staticmethod
    def _safe_name(name: str) -> str:
        clean = "".join(c for c in name.strip() if c not in '<>:"/\\|?*')
        return clean or "Padrão"

    def list_profiles(self, game_id: str) -> list[str]:
        pdir = self._dir(game_id)
        if not pdir.exists():
            return []
        return sorted(p.stem for p in pdir.glob("*.json"))

    def load_profile(self, game_id: str, profile_name: str) -> list[dict[str, Any]]:
        safe = self._safe_name(profile_name)
        path = self._dir(game_id) / f"{safe}.json"
        if not path.exists():
            return []
        raw = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(raw, dict):
            raw = raw.get("spots", [])
        if not isinstance(raw, list):
            return []
        out: list[dict[str, Any]] = []
        for item in raw:
            if not isinstance(item, dict):
                continue
            spot = PlacementSpot(
                x=int(item.get("x", 400)),
                y=int(item.get("y", 300)),
                unit_slot=int(item.get("unit_slot", 1)),
                kind=str(item.get("kind", "ground")),
                label=str(item.get("label", "")),
            ).clamped()
            out.append(spot.to_dict())
        return out

    def save_profile(self, game_id: str, profile_name: str, spots: list[dict[str, Any]]) -> list[dict[str, Any]]:
        safe = self._safe_name(profile_name)
        normalized: list[dict[str, Any]] = []
        for item in spots:
            if not isinstance(item, dict):
                continue
            normalized.append(
                PlacementSpot(
                    x=int(item.get("x", 400)),
                    y=int(item.get("y", 300)),
                    unit_slot=int(item.get("unit_slot", 1)),
                    kind=str(item.get("kind", "ground")),
                    label=str(item.get("label", "")),
                ).clamped().to_dict()
            )
        path = self._dir(game_id) / f"{safe}.json"
        atomic_write_json(path, {"profile": safe, "game_id": game_id, "spots": normalized})
        return normalized

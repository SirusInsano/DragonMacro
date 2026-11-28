"""Modular Roblox game registry (built-in Anime Adventures + unlimited user games)."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
import json
from pathlib import Path
import re
import threading
from typing import Any

from dragonmacro.games.anime_adventures import AA_MODES, AA_PLACE_ID
from dragonmacro.storage.config import atomic_write_json


@dataclass(slots=True)
class GameDefinition:
    game_id: str
    name: str
    place_id: str
    description: str = ""
    modes: list[dict[str, str]] = field(default_factory=list)
    is_builtin: bool = False

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _slugify(name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    return slug or "jogo-roblox"


class GameRegistry:
    """Stores installed Roblox games under `data/games/games.json`."""

    def __init__(self, games_dir: Path) -> None:
        self.games_dir = Path(games_dir)
        self.index_file = self.games_dir / "games.json"
        self._lock = threading.RLock()
        self._games: dict[str, GameDefinition] = {}
        self.load()

    def _ensure_builtins(self) -> None:
        if "anime-adventures" not in self._games:
            self._games["anime-adventures"] = GameDefinition(
                game_id="anime-adventures",
                name="Anime Adventures",
                place_id=AA_PLACE_ID,
                description="Suporte nativo completo: Dungeon, Story, Raid, Portais, Verão, Artefato, Relíquia, Castelo e Mahoraga.",
                modes=list(AA_MODES),
                is_builtin=True,
            )
            (self.games_dir / "anime-adventures").mkdir(parents=True, exist_ok=True)

    def load(self) -> None:
        with self._lock:
            self._games = {}
            if self.index_file.exists():
                try:
                    raw = json.loads(self.index_file.read_text(encoding="utf-8"))
                    if isinstance(raw, list):
                        for item in raw:
                            if not isinstance(item, dict) or not item.get("game_id"):
                                continue
                            gid = str(item["game_id"])
                            self._games[gid] = GameDefinition(
                                game_id=gid,
                                name=str(item.get("name", gid)),
                                place_id=str(item.get("place_id", "")),
                                description=str(item.get("description", "")),
                                modes=list(item.get("modes", [])),
                                is_builtin=bool(item.get("is_builtin", False)),
                            )
                except Exception:
                    self._games = {}
            self._ensure_builtins()

    def _save_locked(self) -> None:
        atomic_write_json(
            self.index_file,
            [g.to_dict() for g in self._games.values()],
        )

    def list_games(self) -> list[dict[str, Any]]:
        with self._lock:
            ordered = sorted(
                self._games.values(),
                key=lambda g: (0 if g.is_builtin else 1, g.name.lower()),
            )
            return [g.to_dict() for g in ordered]

    def get_game(self, game_id: str) -> GameDefinition | None:
        with self._lock:
            return self._games.get(game_id)

    def find_by_place_id(self, place_id: str) -> GameDefinition | None:
        pid = str(place_id).strip()
        with self._lock:
            for g in self._games.values():
                if g.place_id == pid:
                    return g
            return None

    def add_or_update_game(
        self,
        *,
        name: str,
        place_id: str,
        description: str = "",
        game_id: str | None = None,
        modes: list[dict[str, str]] | None = None,
    ) -> dict[str, Any]:
        clean_name = name.strip()
        clean_pid = re.sub(r"\D", "", str(place_id or ""))
        if not clean_name:
            raise ValueError("Nome do jogo é obrigatório.")
        if not clean_pid:
            raise ValueError("Place ID do jogo deve conter dígitos.")

        with self._lock:
            gid = (game_id or _slugify(clean_name)).strip()
            existing = self._games.get(gid)
            default_modes = modes or (
                existing.modes
                if existing and existing.modes
                else [{"id": "auto", "label": "Farm Automático"}, {"id": "custom", "label": "Rota + Build Order"}]
            )
            gdef = GameDefinition(
                game_id=gid,
                name=clean_name,
                place_id=clean_pid,
                description=description.strip(),
                modes=default_modes,
                is_builtin=existing.is_builtin if existing else False,
            )
            self._games[gid] = gdef
            for sub in ("routes", "placements", "build_orders"):
                (self.games_dir / gid / sub).mkdir(parents=True, exist_ok=True)
            self._save_locked()
            return gdef.to_dict()

    def ensure_game(self, *, game_id: str, name: str, place_id: str) -> GameDefinition:
        with self._lock:
            existing = self._games.get(game_id) or self.find_by_place_id(place_id)
            if existing:
                return existing
            self.add_or_update_game(game_id=game_id, name=name, place_id=place_id)
            created = self._games[game_id]
            return created

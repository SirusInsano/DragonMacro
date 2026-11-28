"""Local + remote DragonHub marketplace store, .dmacro import/export & share codes."""

from __future__ import annotations

import base64
import copy
import json
from pathlib import Path
import threading
from typing import Any
import uuid
import zlib

import httpx

from dragonmacro.automation.build_order import BuildOrderStore
from dragonmacro.automation.placement import PlacementStore
from dragonmacro.automation.recorder import RouteRepository
from dragonmacro.games.pack_format import sanitize_pack, validate_pack
from dragonmacro.games.registry import GameRegistry
from dragonmacro.marketplace.models import MarketplaceItem, utc_now_iso
from dragonmacro.storage.config import atomic_write_json

SHARE_CODE_PREFIX = "DRAGON-"


def _starter_items() -> list[MarketplaceItem]:
    """Curated safe packs bundled offline so Loja DragonHub works immediately."""
    aa_pack = {
        "schema_version": 1,
        "pack_id": "builtin-aa-dungeon-starter",
        "name": "AA Dungeon Pack Inicial (Planet Greenie + Build)",
        "game_id": "anime-adventures",
        "game_name": "Anime Adventures",
        "place_id": "8304191830",
        "category": "full_pack",
        "author": "Rede Dragon Oficial",
        "version": "1.0.0",
        "description": "Rota inicial de Planet Greenie + pontos de posicionamento em grade + Build Order básica para começar rápido.",
        "tags": ["anime-adventures", "dungeon", "iniciante"],
        "routes": {
            "Planet Greenie": {
                "steps": [
                    {"type": "key_down", "key": "a"},
                    {"type": "key_down", "key": "w"},
                    {"type": "wait", "ms": 2200},
                    {"type": "key_up", "key": "a"},
                    {"type": "key_up", "key": "w"},
                ]
            }
        },
        "placement_profiles": {
            "Dungeon Padrão": [
                {"x": 356, "y": 278, "unit_slot": 1, "kind": "ground", "label": "DPS 1"},
                {"x": 400, "y": 278, "unit_slot": 1, "kind": "ground", "label": "DPS 2"},
                {"x": 444, "y": 278, "unit_slot": 2, "kind": "ground", "label": "Suporte 1"},
                {"x": 400, "y": 234, "unit_slot": 3, "kind": "hill", "label": "Hill 1"},
            ]
        },
        "build_orders": {
            "Dungeon Padrão": [
                {"type": "place", "slot": 1, "spot_index": 1},
                {"type": "wait", "ms": 1500},
                {"type": "place", "slot": 1, "spot_index": 2},
                {"type": "upgrade", "slot": 1, "spot_index": 1, "mode": "steps", "value": 3},
                {"type": "place", "slot": 2, "spot_index": 3},
                {"type": "upgrade", "slot": 2, "spot_index": 3, "mode": "max"},
            ]
        },
    }

    aa_erwin_buff = {
        "schema_version": 1,
        "pack_id": "builtin-aa-buff-build",
        "name": "AA Build Order Erwin / Buff + DPS",
        "game_id": "anime-adventures",
        "game_name": "Anime Adventures",
        "place_id": "8304191830",
        "category": "build_order",
        "author": "Comunidade Rede Dragon",
        "version": "1.0.0",
        "description": "Ordem otimizada com farm inicial, posicionamento de DPS principal e ativação de buff.",
        "tags": ["anime-adventures", "buff", "build-order"],
        "build_orders": {
            "Farm + Buff": [
                {"type": "place", "slot": 6, "spot_index": 1},
                {"type": "wait", "ms": 2000},
                {"type": "place", "slot": 1, "spot_index": 2},
                {"type": "upgrade", "slot": 1, "spot_index": 2, "mode": "steps", "value": 4},
                {"type": "ability", "slot": 4, "spot_index": 3},
            ]
        },
    }

    generic_afk_pack = {
        "schema_version": 1,
        "pack_id": "builtin-generic-afk-farm",
        "name": "Genérico Roblox — Anti-AFK + Clique em Loop",
        "game_id": "roblox-generico",
        "game_name": "Roblox Genérico (Simulators / AFK)",
        "place_id": "2753915549",
        "category": "macro",
        "author": "Rede Dragon Oficial",
        "version": "1.0.0",
        "description": "Template seguro para qualquer jogo Roblox: movimentação curta anti-AFK + cliques periódicos no centro.",
        "tags": ["generico", "anti-afk", "multi-jogos"],
        "routes": {
            "Anti-AFK Base": {
                "steps": [
                    {"type": "key_down", "key": "w"},
                    {"type": "wait", "ms": 450},
                    {"type": "key_up", "key": "w"},
                    {"type": "wait", "ms": 600},
                    {"type": "key_down", "key": "s"},
                    {"type": "wait", "ms": 450},
                    {"type": "key_up", "key": "s"},
                    {"type": "click", "x": 400, "y": 300, "button": "left", "clicks": 1},
                ]
            }
        },
    }

    return [
        MarketplaceItem(
            id="builtin-aa-dungeon-starter",
            title=aa_pack["name"],
            summary=aa_pack["description"],
            game_id=aa_pack["game_id"],
            game_name=aa_pack["game_name"],
            place_id=aa_pack["place_id"],
            category=aa_pack["category"],
            author=aa_pack["author"],
            downloads=42,
            likes=18,
            tags=list(aa_pack["tags"]),
            source="builtin",
            pack=aa_pack,
        ),
        MarketplaceItem(
            id="builtin-aa-buff-build",
            title=aa_erwin_buff["name"],
            summary=aa_erwin_buff["description"],
            game_id=aa_erwin_buff["game_id"],
            game_name=aa_erwin_buff["game_name"],
            place_id=aa_erwin_buff["place_id"],
            category=aa_erwin_buff["category"],
            author=aa_erwin_buff["author"],
            downloads=29,
            likes=11,
            tags=list(aa_erwin_buff["tags"]),
            source="builtin",
            pack=aa_erwin_buff,
        ),
        MarketplaceItem(
            id="builtin-generic-afk-farm",
            title=generic_afk_pack["name"],
            summary=generic_afk_pack["description"],
            game_id=generic_afk_pack["game_id"],
            game_name=generic_afk_pack["game_name"],
            place_id=generic_afk_pack["place_id"],
            category=generic_afk_pack["category"],
            author=generic_afk_pack["author"],
            downloads=35,
            likes=14,
            tags=list(generic_afk_pack["tags"]),
            source="builtin",
            pack=generic_afk_pack,
        ),
    ]


class MarketplaceStore:
    """Manages local community catalog, remote DragonHub sync, share codes & pack installation."""

    def __init__(self, marketplace_dir: Path, games_dir: Path) -> None:
        self.marketplace_dir = Path(marketplace_dir)
        self.games_dir = Path(games_dir)
        self.catalog_file = self.marketplace_dir / "catalog.json"
        self._lock = threading.RLock()
        self._items: dict[str, MarketplaceItem] = {}
        self.load()

    def load(self) -> None:
        with self._lock:
            self._items = {it.id: it for it in _starter_items()}
            if not self.catalog_file.exists():
                return
            try:
                raw = json.loads(self.catalog_file.read_text(encoding="utf-8"))
                if not isinstance(raw, list):
                    return
                for item in raw:
                    if not isinstance(item, dict) or not item.get("id"):
                        continue
                    pack = item.get("pack") or {}
                    ok, _ = validate_pack(pack)
                    if not ok:
                        continue
                    it = MarketplaceItem(
                        id=str(item["id"]),
                        title=str(item.get("title", pack.get("name", "Pack"))),
                        summary=str(item.get("summary", pack.get("description", ""))),
                        game_id=str(item.get("game_id", pack.get("game_id", ""))),
                        game_name=str(item.get("game_name", pack.get("game_name", ""))),
                        place_id=str(item.get("place_id", pack.get("place_id", ""))),
                        category=str(item.get("category", pack.get("category", "route"))),
                        author=str(item.get("author", pack.get("author", "Anônimo"))),
                        version=str(item.get("version", pack.get("version", "1.0.0"))),
                        downloads=int(item.get("downloads", 0)),
                        likes=int(item.get("likes", 0)),
                        tags=[str(t) for t in item.get("tags", [])],
                        verified_safe=True,
                        created_at=str(item.get("created_at", utc_now_iso())),
                        source=str(item.get("source", "local")),
                        pack=pack,
                    )
                    self._items[it.id] = it
            except Exception:
                pass

    def _save_locked(self) -> None:
        atomic_write_json(
            self.catalog_file,
            [it.to_dict() for it in self._items.values()],
        )

    def _fetch_remote_items(self, remote_url: str) -> list[MarketplaceItem]:
        base = remote_url.strip().rstrip("/")
        if not base:
            return []
        try:
            with httpx.Client(timeout=6.0) as client:
                resp = client.get(f"{base}/api/v1/items")
            if resp.status_code != 200:
                return []
            body = resp.json()
            rows = body.get("items", []) if isinstance(body, dict) else []
            out: list[MarketplaceItem] = []
            for row in rows:
                pack = row.get("pack") or {}
                ok, _ = validate_pack(pack)
                if not ok:
                    continue
                out.append(
                    MarketplaceItem(
                        id=str(row["id"]),
                        title=str(row.get("title", pack.get("name", ""))),
                        summary=str(row.get("summary", pack.get("description", ""))),
                        game_id=str(row.get("game_id", pack.get("game_id", ""))),
                        game_name=str(row.get("game_name", pack.get("game_name", ""))),
                        place_id=str(row.get("place_id", pack.get("place_id", ""))),
                        category=str(row.get("category", pack.get("category", "route"))),
                        author=str(row.get("author", "Comunidade")),
                        version=str(row.get("version", "1.0.0")),
                        downloads=int(row.get("downloads", 0)),
                        likes=int(row.get("likes", 0)),
                        tags=[str(t) for t in row.get("tags", [])],
                        verified_safe=True,
                        created_at=str(row.get("created_at", utc_now_iso())),
                        source="remote",
                        pack=pack,
                    )
                )
            return out
        except Exception:
            return []

    def list_items(
        self,
        *,
        game_id: str | None = None,
        place_id: str | None = None,
        category: str | None = None,
        query: str = "",
        remote_url: str = "",
    ) -> list[dict[str, Any]]:
        merged: dict[str, MarketplaceItem]
        with self._lock:
            merged = dict(self._items)

        if remote_url:
            for r_item in self._fetch_remote_items(remote_url):
                merged[r_item.id] = r_item

        q = query.strip().lower()
        items = list(merged.values())
        filtered: list[MarketplaceItem] = []
        for it in items:
            if game_id and game_id != "all" and it.game_id != game_id:
                continue
            if place_id and it.place_id != place_id:
                continue
            if category and category != "all" and it.category != category:
                continue
            if q:
                hay = f"{it.title} {it.summary} {it.game_name} {it.place_id} {it.author} {' '.join(it.tags)}".lower()
                if q not in hay:
                    continue
            filtered.append(it)

        filtered.sort(key=lambda x: (x.downloads, x.created_at), reverse=True)
        return [it.to_summary_dict() for it in filtered]

    def get_item(self, item_id: str, remote_url: str = "") -> MarketplaceItem | None:
        with self._lock:
            if item_id in self._items:
                return copy.deepcopy(self._items[item_id])
        if remote_url:
            for it in self._fetch_remote_items(remote_url):
                if it.id == item_id:
                    return it
        return None

    def publish_item(
        self,
        pack_dict: dict[str, Any],
        *,
        remote_url: str = "",
    ) -> dict[str, Any]:
        clean = sanitize_pack(pack_dict)
        ok, errors = validate_pack(clean)
        if not ok:
            raise ValueError("Pack inválido: " + "; ".join(errors))

        item_id = str(clean.get("pack_id") or f"pack-{uuid.uuid4().hex[:10]}")
        clean["pack_id"] = item_id
        item = MarketplaceItem(
            id=item_id,
            title=str(clean["name"]).strip(),
            summary=str(clean.get("description", "")).strip(),
            game_id=str(clean["game_id"]).strip(),
            game_name=str(clean["game_name"]).strip(),
            place_id=str(clean["place_id"]).strip(),
            category=str(clean.get("category", "route")).strip(),
            author=str(clean.get("author", "SirusInsano")).strip() or "Comunidade",
            version=str(clean.get("version", "1.0.0")).strip(),
            downloads=0,
            likes=0,
            tags=[str(t).strip() for t in clean.get("tags", []) if str(t).strip()],
            verified_safe=True,
            source="local",
            pack=clean,
        )
        with self._lock:
            self._items[item.id] = item
            self._save_locked()

        remote_synced = False
        if remote_url:
            try:
                with httpx.Client(timeout=8.0) as client:
                    resp = client.post(
                        f"{remote_url.strip().rstrip('/')}/api/v1/items",
                        json={"pack": clean},
                    )
                remote_synced = resp.status_code in (200, 201)
            except Exception:
                remote_synced = False

        return {"ok": True, "item": item.to_summary_dict(), "remote_synced": remote_synced}

    def install_item(
        self,
        item_id: str,
        game_registry: GameRegistry,
        *,
        target_game_id: str | None = None,
        remote_url: str = "",
    ) -> dict[str, Any]:
        item = self.get_item(item_id, remote_url=remote_url)
        if not item:
            raise KeyError(f"Item não encontrado na loja: {item_id}")
        pack = item.pack
        ok, errs = validate_pack(pack)
        if not ok:
            raise ValueError("Pack rejeitado pela validação de segurança: " + "; ".join(errs))

        gid = target_game_id or item.game_id
        gdef = game_registry.ensure_game(
            game_id=gid,
            name=item.game_name or gid,
            place_id=item.place_id or "8304191830",
        )
        gid = gdef.game_id

        route_repo = RouteRepository(self.games_dir)
        placement_store = PlacementStore(self.games_dir)
        bo_store = BuildOrderStore(self.games_dir)

        installed_routes: list[str] = []
        for map_name, rdata in (pack.get("routes") or {}).items():
            steps = rdata.get("steps", []) if isinstance(rdata, dict) else rdata
            route_repo.save_route(gid, map_name, steps, source=f"DragonHub:{item.author}")
            installed_routes.append(map_name)

        installed_placements: list[str] = []
        for pname, spots in (pack.get("placement_profiles") or {}).items():
            placement_store.save_profile(gid, pname, spots)
            installed_placements.append(pname)

        installed_bos: list[str] = []
        for bname, bdata in (pack.get("build_orders") or {}).items():
            steps = bdata.get("steps", []) if isinstance(bdata, dict) else bdata
            bo_store.save_order(gid, bname, steps)
            installed_bos.append(bname)

        with self._lock:
            if item.id in self._items:
                self._items[item.id].downloads += 1
                self._save_locked()
            else:
                item.downloads += 1
                self._items[item.id] = item
                self._save_locked()

        if remote_url:
            try:
                with httpx.Client(timeout=4.0) as client:
                    client.post(f"{remote_url.strip().rstrip('/')}/api/v1/items/{item.id}/download")
            except Exception:
                pass

        return {
            "ok": True,
            "item_id": item.id,
            "game_id": gid,
            "game_name": gdef.name,
            "routes": installed_routes,
            "placements": installed_placements,
            "build_orders": installed_bos,
        }

    @staticmethod
    def export_share_code(pack_dict: dict[str, Any]) -> str:
        clean = sanitize_pack(pack_dict)
        ok, errs = validate_pack(clean)
        if not ok:
            raise ValueError("Pack inválido para compartilhar: " + "; ".join(errs))
        raw = json.dumps(clean, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        compressed = zlib.compress(raw, level=9)
        encoded = base64.urlsafe_b64encode(compressed).decode("ascii").rstrip("=")
        return SHARE_CODE_PREFIX + encoded

    @staticmethod
    def import_share_code(code: str) -> dict[str, Any]:
        raw_code = str(code or "").strip()
        if not raw_code.startswith(SHARE_CODE_PREFIX):
            raise ValueError("Código deve começar com 'DRAGON-'.")
        b64_part = raw_code[len(SHARE_CODE_PREFIX) :]
        pad = "=" * ((4 - len(b64_part) % 4) % 4)
        compressed = base64.urlsafe_b64decode((b64_part + pad).encode("ascii"))
        if len(compressed) > 128_000:
            raise ValueError("Código excede limite de segurança.")
        decompressed = zlib.decompress(compressed)
        data = json.loads(decompressed.decode("utf-8"))
        ok, errs = validate_pack(data)
        if not ok:
            raise ValueError("Código contém pack inválido: " + "; ".join(errs))
        return sanitize_pack(data)

    @staticmethod
    def export_dmacro_file(pack_dict: dict[str, Any], out_path: Path) -> Path:
        clean = sanitize_pack(pack_dict)
        ok, errs = validate_pack(clean)
        if not ok:
            raise ValueError("; ".join(errs))
        atomic_write_json(Path(out_path), clean)
        return Path(out_path)

    @staticmethod
    def import_dmacro_file(file_path: Path) -> dict[str, Any]:
        data = json.loads(Path(file_path).read_text(encoding="utf-8"))
        ok, errs = validate_pack(data)
        if not ok:
            raise ValueError("; ".join(errs))
        return sanitize_pack(data)

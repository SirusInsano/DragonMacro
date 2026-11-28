"""Anime Adventures built-in definitions and declarative asset importer from NITMAS ZIP."""

from __future__ import annotations

from datetime import datetime
import json
from pathlib import Path
import shutil
from typing import Any
from urllib.parse import urlparse
import zipfile

import httpx

from dragonmacro.storage.config import atomic_write_json

AA_PLACE_ID = "8304191830"

AA_MODES: list[dict[str, str]] = [
    {"id": "dungeon", "label": "Dungeon"},
    {"id": "story", "label": "História / Infinite"},
    {"id": "raid", "label": "Raid"},
    {"id": "portal", "label": "Portais"},
    {"id": "summer", "label": "Evento Verão (Cartas)"},
    {"id": "artifact", "label": "Artefato"},
    {"id": "relic", "label": "Relíquia"},
    {"id": "castle", "label": "Castelo Infinito"},
    {"id": "challenge", "label": "Desafio (Challenge)"},
    {"id": "party", "label": "Seguir Party"},
]

AA_MAPS: list[str] = [
    "Adventurer Town",
    "Air Craft",
    "Alien Spaceship",
    "Ant Kingdom",
    "Contracts",
    "Cursed Festival",
    "Dungeon Throne",
    "Fabled Kingdom",
    "Fiend City",
    "Future City",
    "Future City (Tyrant)",
    "Haunted Academy",
    "Hellish City",
    "Magic Hills",
    "Magic Town",
    "Mountain Temple",
    "Navy Bay",
    "Nightmare Train",
    "Planet Greenie",
    "Puppet Island",
    "Rain Village",
    "Ruined City",
    "Sacred Planet",
    "Sand Village",
    "Shibuya District",
    "Sky Island",
    "Snowy Kingdom",
    "Snowy Town",
    "Space Center",
    "Spirit Town",
    "Spirit World",
    "Storm Hideout",
    "Strange Town",
    "Virtual Dungeon",
]

AA_CURSES: list[tuple[str, str]] = [
    ("curse_of_flight", "Maldição de Voo"),
    ("curse_of_wind", "Maldição de Vento"),
    ("curse_of_money", "Maldição de Dinheiro"),
    ("curse_of_shielding", "Maldição de Escudo"),
    ("curse_of_health", "Maldição de Vida"),
    ("curse_of_regen", "Maldição de Regeneração"),
    ("curse_of_explosion", "Maldição Explosiva"),
    ("curse_of_shop", "Maldição da Loja"),
    ("curse_of_armor", "Maldição de Armadura"),
    ("curse_of_burst", "Maldição de Rajada"),
    ("curse_of_chaos", "Maldição do Caos"),
    ("curse_of_frenzy", "Maldição de Frenesi"),
    ("curse_of_vampirism", "Maldição Vampírica"),
]

AA_SHOP_ITEMS: list[tuple[str, str]] = [
    ("goldenmushroom", "Cogumelo Dourado"),
    ("sword", "Espada"),
    ("axe", "Machado"),
    ("dagger", "Adaga"),
    ("icedagger", "Adaga de Gelo"),
    ("magecoat", "Manto de Mago"),
    ("ninjabelt", "Cinto Ninja"),
    ("reaperscythe", "Foice Ceifadora"),
    ("goldenbranch", "Galho Dourado"),
    ("scimitar", "Cimitarra"),
    ("speedyboots", "Botas Velozes"),
    ("glacialaxe", "Machado Glacial"),
    ("sylvanthorn", "Espinho Silvano"),
    ("elfbow", "Arco Élfico"),
    ("magictomo", "Tomo Mágico"),
    ("stormbringer", "Portador da Tempestade"),
    ("philosopherstone", "Pedra Filosofal"),
]

AA_DROPS: list[tuple[str, str]] = [
    ("gems", "Gemas"),
    ("portal", "Portal"),
    ("relic", "Relíquia"),
    ("relic_shard", "Fragmento de Relíquia"),
    ("capsule", "Cápsula"),
    ("artifact", "Artefato"),
    ("star_remnant", "Estrela Remanescente"),
    ("snow_reaper", "Ceifador de Neve"),
    ("mahoraga", "Mahoraga / Unidade Secreta"),
]

_IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".gif"}


def anime_adventures_metadata(games_dir: Path | None = None) -> dict[str, Any]:
    maps = list(AA_MAPS)
    drops = list(AA_DROPS)
    if games_dir is not None:
        aa_dir = Path(games_dir) / "anime-adventures"
        routes_dir = aa_dir / "routes"
        if routes_dir.exists():
            existing_maps = set(maps)
            for rf in sorted(routes_dir.glob("*.json")):
                if rf.stem and rf.stem not in existing_maps:
                    maps.append(rf.stem)
                    existing_maps.add(rf.stem)
            maps.sort()
        drops_dir = aa_dir / "assets" / "drops"
        if drops_dir.exists():
            existing_drops = {d[0] for d in drops}
            for df in sorted(drops_dir.iterdir()):
                if df.is_file() and df.suffix.lower() in _IMAGE_EXTS:
                    did = df.stem.lower()
                    if did and did not in existing_drops:
                        drops.append((did, df.stem.replace("_", " ").replace("-", " ").title()))
                        existing_drops.add(did)

    return {
        "game_id": "anime-adventures",
        "name": "Anime Adventures",
        "place_id": AA_PLACE_ID,
        "modes": AA_MODES,
        "maps": maps,
        "curses": AA_CURSES,
        "shop_items": AA_SHOP_ITEMS,
        "drops": drops,
        "dungeon_rooms": ["chest", "boss", "shop", "empty", "shrine"],
        "adaptations": ["atk", "range", "cooldown", "boss", "def"],
        "cards": ["attackcard", "speedcard1", "speedcard2", "regencard1", "resistancecard1"],
    }


def _is_user_custom_route(route_file: Path) -> bool:
    if not route_file.exists():
        return False
    try:
        data = json.loads(route_file.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            return False
        src = str(data.get("source") or "").strip().lower()
        # Any route without source or recorded by user is protected from default overwrite
        return bool(src and "nitmas" not in src)
    except Exception:
        return False


def _load_existing_patterns(aa_dir: Path) -> dict[str, dict[str, str]]:
    pfile = aa_dir / "patterns.json"
    if not pfile.exists():
        return {}
    try:
        raw = json.loads(pfile.read_text(encoding="utf-8"))
        pats = raw.get("patterns", {}) if isinstance(raw, dict) else {}
        out: dict[str, dict[str, str]] = {}
        for k, v in pats.items():
            if isinstance(v, dict):
                out[str(k)] = {"name": str(v.get("name", k)), "text": str(v.get("text", ""))}
            else:
                out[str(k)] = {"name": str(k), "text": str(v)}
        return out
    except Exception:
        return {}


def inspect_nitmas_zip(zip_path: Path, games_dir: Path) -> dict[str, Any]:
    """Preview what a NITMAS / AA update ZIP would add, update, or preserve without modifying disk."""
    from dragonmacro.automation.recorder import compact_steps

    zip_file = Path(zip_path)
    if not zip_file.exists():
        raise FileNotFoundError(f"Arquivo ZIP não encontrado: {zip_file}")

    aa_dir = Path(games_dir) / "anime-adventures"
    routes_dir = aa_dir / "routes"
    drops_dir = aa_dir / "assets" / "drops"
    existing_pats = _load_existing_patterns(aa_dir)

    new_routes: list[str] = []
    updated_routes: list[str] = []
    protected_user_routes: list[str] = []
    new_patterns: list[str] = []
    updated_patterns: list[str] = []
    new_drops: list[str] = []
    total_routes = 0
    total_patterns = 0

    with zipfile.ZipFile(zip_file, "r") as zf:
        for info in zf.infolist():
            if info.is_dir():
                continue
            norm = info.filename.replace("\\", "/")
            parts = norm.split("/", 1)
            rel = parts[1] if len(parts) == 2 and parts[0].startswith("NITMAS") else norm

            if rel.startswith("assets/default_routes/") and rel.lower().endswith(".json"):
                total_routes += 1
                raw = json.loads(zf.read(info).decode("utf-8"))
                map_name = Path(rel).stem
                steps = compact_steps(raw.get("steps", []) if isinstance(raw, dict) else [])
                target = routes_dir / f"{map_name}.json"
                if not target.exists():
                    new_routes.append(map_name)
                elif _is_user_custom_route(target):
                    protected_user_routes.append(map_name)
                else:
                    try:
                        cur = json.loads(target.read_text(encoding="utf-8"))
                        if (cur.get("steps") if isinstance(cur, dict) else None) != steps:
                            updated_routes.append(map_name)
                    except Exception:
                        updated_routes.append(map_name)

            elif rel == "assets/patterns.json":
                pat_data = json.loads(zf.read(info).decode("utf-8"))
                pats = pat_data.get("patterns", {}) if isinstance(pat_data, dict) else {}
                total_patterns = len(pats)
                for k, v in pats.items():
                    key = str(k)
                    txt = str(v.get("text", "")) if isinstance(v, dict) else str(v)
                    if key not in existing_pats:
                        new_patterns.append(key)
                    elif existing_pats[key].get("text") != txt:
                        updated_patterns.append(key)

            elif rel.startswith("assets/drops/"):
                ext = Path(rel).suffix.lower()
                if ext in _IMAGE_EXTS:
                    fname = Path(rel).name
                    if not (drops_dir / fname).exists():
                        new_drops.append(fname)

    return {
        "ok": True,
        "zip_path": str(zip_file),
        "zip_name": zip_file.name,
        "new_routes": sorted(new_routes),
        "updated_routes": sorted(updated_routes),
        "protected_user_routes": sorted(protected_user_routes),
        "new_patterns_count": len(new_patterns),
        "updated_patterns_count": len(updated_patterns),
        "new_patterns_sample": sorted(new_patterns)[:15],
        "new_drops": sorted(new_drops),
        "total_routes_in_zip": total_routes,
        "total_patterns_in_zip": total_patterns,
    }


def import_assets_from_nitmas_zip(
    zip_path: Path,
    games_dir: Path,
    *,
    preserve_user_routes: bool = True,
    merge_patterns: bool = True,
) -> dict[str, Any]:
    """Safely extract ONLY declarative JSON routes, FindText patterns, and media images from NITMAS ZIP."""
    from dragonmacro.automation.recorder import compact_steps

    zip_file = Path(zip_path)
    if not zip_file.exists():
        raise FileNotFoundError(f"Arquivo NITMAS ZIP não encontrado: {zip_file}")

    aa_dir = Path(games_dir) / "anime-adventures"
    routes_dir = aa_dir / "routes"
    drops_dir = aa_dir / "assets" / "drops"
    loading_dir = aa_dir / "assets" / "loading_screens"
    for d in (routes_dir, drops_dir, loading_dir):
        d.mkdir(parents=True, exist_ok=True)

    existing_pats = _load_existing_patterns(aa_dir) if merge_patterns else {}

    routes_count = 0
    patterns_count = 0
    drops_count = 0
    loading_count = 0
    new_routes: list[str] = []
    updated_routes: list[str] = []
    preserved_user_routes: list[str] = []
    new_patterns_count = 0
    updated_patterns_count = 0
    new_drops: list[str] = []

    with zipfile.ZipFile(zip_file, "r") as zf:
        for info in zf.infolist():
            if info.is_dir():
                continue
            norm = info.filename.replace("\\", "/")
            parts = norm.split("/", 1)
            rel = parts[1] if len(parts) == 2 and parts[0].startswith("NITMAS") else norm

            if rel.startswith("assets/default_routes/") and rel.lower().endswith(".json"):
                raw = json.loads(zf.read(info).decode("utf-8"))
                map_name = Path(rel).stem
                target = routes_dir / f"{map_name}.json"
                if preserve_user_routes and _is_user_custom_route(target):
                    preserved_user_routes.append(map_name)
                    continue
                is_new = not target.exists()
                steps = compact_steps(raw.get("steps", []) if isinstance(raw, dict) else [])
                changed = is_new
                if not is_new:
                    try:
                        cur = json.loads(target.read_text(encoding="utf-8"))
                        changed = (cur.get("steps") if isinstance(cur, dict) else None) != steps
                    except Exception:
                        changed = True
                atomic_write_json(
                    target,
                    {
                        "map": map_name,
                        "game_id": "anime-adventures",
                        "source": raw.get("source", "NITMAS declarative route") if isinstance(raw, dict) else "NITMAS",
                        "steps": steps,
                    },
                )
                routes_count += 1
                if is_new:
                    new_routes.append(map_name)
                elif changed:
                    updated_routes.append(map_name)

            elif rel == "assets/patterns.json":
                pat_data = json.loads(zf.read(info).decode("utf-8"))
                pats = pat_data.get("patterns", {}) if isinstance(pat_data, dict) else {}
                incoming_pats = {
                    str(k): {
                        "name": str(v.get("name", k)) if isinstance(v, dict) else str(k),
                        "text": str(v.get("text", "")) if isinstance(v, dict) else str(v),
                    }
                    for k, v in pats.items()
                }
                for k, v in incoming_pats.items():
                    if k not in existing_pats:
                        new_patterns_count += 1
                    elif existing_pats[k].get("text") != v.get("text"):
                        updated_patterns_count += 1
                merged_pats = {**existing_pats, **incoming_pats} if merge_patterns else incoming_pats
                patterns_count = len(merged_pats)
                atomic_write_json(
                    aa_dir / "patterns.json",
                    {
                        "source": pat_data.get("source", "FeiYue FindText"),
                        "patterns": merged_pats,
                    },
                )

            elif rel.startswith("assets/drops/"):
                ext = Path(rel).suffix.lower()
                if ext in _IMAGE_EXTS:
                    out_file = drops_dir / Path(rel).name
                    if not out_file.exists():
                        new_drops.append(out_file.name)
                    with zf.open(info) as src, open(out_file, "wb") as dst:
                        shutil.copyfileobj(src, dst)
                    drops_count += 1

            elif rel.startswith("assets/images/loading_screens/"):
                ext = Path(rel).suffix.lower()
                if ext in _IMAGE_EXTS:
                    out_file = loading_dir / Path(rel).name
                    with zf.open(info) as src, open(out_file, "wb") as dst:
                        shutil.copyfileobj(src, dst)
                    loading_count += 1

    summary = {
        "ok": True,
        "game_id": "anime-adventures",
        "zip_name": zip_file.name,
        "updated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "routes_imported": routes_count,
        "patterns_imported": patterns_count,
        "drops_imported": drops_count,
        "loading_screens_imported": loading_count,
        "new_routes": sorted(new_routes),
        "updated_routes": sorted(updated_routes),
        "preserved_user_routes": sorted(preserved_user_routes),
        "new_patterns_count": new_patterns_count,
        "updated_patterns_count": updated_patterns_count,
        "new_drops": sorted(new_drops),
    }
    atomic_write_json(aa_dir / "last_update.json", summary)
    return summary


def download_and_import_nitmas_url(
    url: str,
    games_dir: Path,
    temp_dir: Path,
    *,
    preserve_user_routes: bool = True,
    merge_patterns: bool = True,
) -> dict[str, Any]:
    """Download an HTTPS update ZIP into `temp_dir` (on F:) and safely merge its declarative assets."""
    clean_url = str(url or "").strip()
    parsed = urlparse(clean_url)
    if parsed.scheme != "https" or not parsed.netloc:
        raise ValueError("Informe uma URL HTTPS válida para o pacote .ZIP.")

    tdir = Path(temp_dir)
    tdir.mkdir(parents=True, exist_ok=True)
    tmp_zip = tdir / f"aa_update_{int(datetime.now().timestamp())}.zip"
    try:
        with httpx.Client(follow_redirects=True, timeout=60.0) as client:
            resp = client.get(clean_url)
            resp.raise_for_status()
            tmp_zip.write_bytes(resp.content)
        res = import_assets_from_nitmas_zip(
            tmp_zip,
            games_dir,
            preserve_user_routes=preserve_user_routes,
            merge_patterns=merge_patterns,
        )
        res["source_url"] = clean_url
        return res
    finally:
        if tmp_zip.exists():
            try:
                tmp_zip.unlink()
            except Exception:
                pass


def get_aa_update_status(games_dir: Path, default_zip: Path | None = None) -> dict[str, Any]:
    """Return installed counts of AA routes/patterns/drops and last update metadata."""
    aa_dir = Path(games_dir) / "anime-adventures"
    routes_dir = aa_dir / "routes"
    drops_dir = aa_dir / "assets" / "drops"
    routes_count = len(list(routes_dir.glob("*.json"))) if routes_dir.exists() else 0
    user_routes = (
        [rf.stem for rf in sorted(routes_dir.glob("*.json")) if _is_user_custom_route(rf)]
        if routes_dir.exists()
        else []
    )
    pats = _load_existing_patterns(aa_dir)
    drops_count = (
        len([f for f in drops_dir.iterdir() if f.is_file() and f.suffix.lower() in _IMAGE_EXTS])
        if drops_dir.exists()
        else 0
    )
    last_update = None
    lu_file = aa_dir / "last_update.json"
    if lu_file.exists():
        try:
            last_update = json.loads(lu_file.read_text(encoding="utf-8"))
        except Exception:
            last_update = None
    def_zip = Path(default_zip) if default_zip else None
    installed_aa_version = "v0.43.0"
    if isinstance(last_update, dict) and last_update.get("aa_data_version"):
        installed_aa_version = str(last_update["aa_data_version"])
    elif def_zip and def_zip.exists():
        # Extract e.g. v0.43.0 from NITMAS-Free-v0.43.0.zip
        stem = def_zip.stem
        if "-v" in stem:
            installed_aa_version = "v" + stem.split("-v", 1)[1]
    return {
        "game_id": "anime-adventures",
        "aa_data_version": installed_aa_version,
        "routes_installed": routes_count,
        "user_routes": user_routes,
        "patterns_installed": len(pats),
        "drops_installed": drops_count,
        "last_update": last_update,
        "default_zip_exists": bool(def_zip and def_zip.exists()),
        "default_zip_name": def_zip.name if (def_zip and def_zip.exists()) else "",
    }


def _parse_version_tuple(ver: str) -> tuple[int, ...]:
    import re

    nums = [int(n) for n in re.findall(r"\d+", str(ver or ""))]
    return tuple(nums) if nums else (0,)


def is_newer_version(remote_ver: str, local_ver: str) -> bool:
    r_str = str(remote_ver or "").strip()
    l_str = str(local_ver or "").strip()
    if not r_str or r_str == l_str:
        return False
    r_tup = _parse_version_tuple(r_str)
    l_tup = _parse_version_tuple(l_str)
    if r_tup != l_tup:
        return r_tup > l_tup
    return r_str != l_str


def check_online_updates(
    *,
    games_dir: Path,
    temp_dir: Path,
    default_zip: Path | None = None,
    current_app_version: str = "1.0.0",
    manifest_url: str = "",
    aa_upstream_api_url: str = "",
    auto_update_aa_data: bool = False,
    preserve_user_routes: bool = True,
    mock_manifest: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """
    Check for both:
      1) DragonMacro own updates (app / APK version)
      2) Anime Adventures Macro data updates (NITMAS / routes / FindText patterns)
    Optionally auto-downloads and applies the AA data update while preserving user routes.
    """
    local_status = get_aa_update_status(games_dir, default_zip)
    local_aa_ver = str(local_status.get("aa_data_version") or "v0.43.0")

    manifest: dict[str, Any] = {}
    fetch_error = ""

    if isinstance(mock_manifest, dict):
        manifest = dict(mock_manifest)
    else:
        clean_manifest_url = str(manifest_url or "").strip()
        if clean_manifest_url:
            try:
                parsed = urlparse(clean_manifest_url)
                if parsed.scheme == "file" or Path(clean_manifest_url).exists():
                    p = Path(parsed.path if parsed.scheme == "file" else clean_manifest_url)
                    manifest = json.loads(p.read_text(encoding="utf-8"))
                elif parsed.scheme == "https":
                    with httpx.Client(follow_redirects=True, timeout=10.0) as client:
                        resp = client.get(clean_manifest_url)
                        if resp.status_code == 200:
                            manifest = resp.json()
            except Exception as exc:
                fetch_error = str(exc)

        clean_upstream_url = str(aa_upstream_api_url or "").strip()
        if clean_upstream_url and not manifest.get("aa_data_version"):
            try:
                parsed_up = urlparse(clean_upstream_url)
                if parsed_up.scheme == "https":
                    with httpx.Client(follow_redirects=True, timeout=10.0) as client:
                        resp = client.get(clean_upstream_url, headers={"Accept": "application/vnd.github+json"})
                        if resp.status_code == 200:
                            rel = resp.json()
                            tag = str(rel.get("tag_name") or rel.get("name") or "").strip()
                            if tag:
                                manifest["aa_data_version"] = tag
                                manifest["aa_changelog"] = str(rel.get("body") or "Nova release oficial do macro AA detectada.")[:400]
                                assets = rel.get("assets") or []
                                for a in assets:
                                    dl = str(a.get("browser_download_url") or "")
                                    if dl.lower().endswith(".zip"):
                                        manifest["aa_data_zip_url"] = dl
                                        break
            except Exception as exc:
                if not fetch_error:
                    fetch_error = str(exc)

    remote_app_ver = str(manifest.get("app_version") or current_app_version)
    remote_aa_ver = str(manifest.get("aa_data_version") or local_aa_ver)
    aa_zip_url = str(manifest.get("aa_data_zip_url") or "").strip()

    has_app_update = is_newer_version(remote_app_ver, current_app_version)
    has_aa_update = is_newer_version(remote_aa_ver, local_aa_ver)

    auto_applied = False
    auto_apply_result: dict[str, Any] | None = None

    if has_aa_update and auto_update_aa_data and aa_zip_url:
        try:
            parsed_zip = urlparse(aa_zip_url)
            if parsed_zip.scheme == "https":
                auto_apply_result = download_and_import_nitmas_url(
                    aa_zip_url,
                    games_dir,
                    temp_dir,
                    preserve_user_routes=preserve_user_routes,
                    merge_patterns=True,
                )
            elif Path(aa_zip_url).exists():
                auto_apply_result = import_assets_from_nitmas_zip(
                    Path(aa_zip_url),
                    games_dir,
                    preserve_user_routes=preserve_user_routes,
                    merge_patterns=True,
                )
            if auto_apply_result and auto_apply_result.get("ok"):
                auto_applied = True
                # Record the new aa_data_version in last_update.json
                aa_dir = Path(games_dir) / "anime-adventures"
                lu_file = aa_dir / "last_update.json"
                auto_apply_result["aa_data_version"] = remote_aa_ver
                atomic_write_json(lu_file, auto_apply_result)
                local_aa_ver = remote_aa_ver
        except Exception as exc:
            fetch_error = f"Falha ao auto-aplicar update do AA: {exc}"

    notifications: list[dict[str, str]] = []
    if has_aa_update:
        if auto_applied:
            notifications.append(
                {
                    "kind": "aa_data_auto_updated",
                    "version": remote_aa_ver,
                    "title": f"🔥 Macro do Anime Adventures atualizado sozinho ({remote_aa_ver})!",
                    "message": (
                        f"Novos mapas, rotas e padrões FindText da versão {remote_aa_ver} foram aplicados "
                        "automaticamente sem apagar suas rotas e configurações!"
                    ),
                }
            )
        else:
            notifications.append(
                {
                    "kind": "aa_data_available",
                    "version": remote_aa_ver,
                    "title": f"🔔 Saiu Update do Macro do Anime Adventures ({remote_aa_ver})!",
                    "message": str(
                        manifest.get("aa_changelog")
                        or f"Nova versão {remote_aa_ver} disponível para importar sem perder suas modificações."
                    ),
                }
            )

    if has_app_update:
        notifications.append(
            {
                "kind": "app_update_available",
                "version": remote_app_ver,
                "title": f"🐉 Nova versão do DragonMacro disponível (v{remote_app_ver})!",
                "message": str(
                    manifest.get("app_changelog")
                    or f"Uma nova atualização v{remote_app_ver} do DragonMacro (PC & Mobile APK) foi lançada."
                ),
            }
        )

    return {
        "ok": True,
        "checked_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "current_app_version": current_app_version,
        "remote_app_version": remote_app_ver,
        "has_app_update": has_app_update,
        "apk_download_url": str(manifest.get("apk_download_url") or ""),
        "pc_download_url": str(manifest.get("pc_download_url") or ""),
        "local_aa_version": local_aa_ver,
        "remote_aa_version": remote_aa_ver,
        "has_aa_update": has_aa_update,
        "aa_data_zip_url": aa_zip_url,
        "aa_changelog": str(manifest.get("aa_changelog") or ""),
        "app_changelog": str(manifest.get("app_changelog") or ""),
        "auto_applied": auto_applied,
        "auto_apply_result": auto_apply_result,
        "notifications": notifications,
        "fetch_error": fetch_error,
    }

from __future__ import annotations

import json
from pathlib import Path
import zipfile

from dragonmacro.games.anime_adventures import (
    anime_adventures_metadata,
    get_aa_update_status,
    import_assets_from_nitmas_zip,
    inspect_nitmas_zip,
)
from dragonmacro.paths import AppPaths
from dragonmacro.storage.config import atomic_write_json
from dragonmacro.ui.bridge import DragonBridge


def _make_synthetic_update_zip(zip_path: Path) -> Path:
    zip_path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(zip_path, "w") as zf:
        # Modified Planet Greenie (should be skipped when user custom route exists!)
        zf.writestr(
            "NITMAS-Free-v0.45.0/assets/default_routes/Planet Greenie.json",
            json.dumps({"source": "NITMAS", "steps": [{"type": "key_down", "key": "w", "ms": 999}]}),
        )
        # Updated default Magic Town
        zf.writestr(
            "NITMAS-Free-v0.45.0/assets/default_routes/Magic Town.json",
            json.dumps({"source": "NITMAS", "steps": [{"type": "key_down", "key": "d", "ms": 500}]}),
        )
        # Brand new event map
        zf.writestr(
            "NITMAS-Free-v0.45.0/assets/default_routes/Summer Island 2026.json",
            json.dumps({"source": "NITMAS", "steps": [{"type": "key_down", "key": "w", "ms": 400}]}),
        )
        # Patterns with 1 updated + 1 new pattern
        zf.writestr(
            "NITMAS-Free-v0.45.0/assets/patterns.json",
            json.dumps(
                {
                    "source": "FeiYue FindText",
                    "patterns": {
                        "existing_pat": {"name": "existing_pat", "text": "|<>*120$4.zzzz"},
                        "new_event_card": {"name": "new_event_card", "text": "|<>*130$4.0000"},
                    },
                }
            ),
        )
        # New drop icon
        zf.writestr("NITMAS-Free-v0.45.0/assets/drops/secret_egg.png", b"\x89PNG\r\n\x1a\nfake")
        # Forbidden binary that must NEVER be extracted
        zf.writestr("NITMAS-Free-v0.45.0/NITMAS.exe", b"MZ-forbidden-binary")
    return zip_path


def test_smart_aa_updater_preserves_user_routes_and_merges_patterns(tmp_path: Path):
    games_dir = tmp_path / "games"
    aa_dir = games_dir / "anime-adventures"
    routes_dir = aa_dir / "routes"
    routes_dir.mkdir(parents=True, exist_ok=True)

    # 1) Seed a user-recorded custom route and an older NITMAS default route
    user_steps = [{"type": "click", "x": 123, "y": 456, "button": "left"}]
    atomic_write_json(
        routes_dir / "Planet Greenie.json",
        {"map": "Planet Greenie", "game_id": "anime-adventures", "source": "user_recorded", "steps": user_steps},
    )
    atomic_write_json(
        routes_dir / "Magic Town.json",
        {"map": "Magic Town", "game_id": "anime-adventures", "source": "NITMAS declarative route", "steps": []},
    )
    # Seed existing patterns including a custom user pattern
    atomic_write_json(
        aa_dir / "patterns.json",
        {
            "source": "FeiYue FindText",
            "patterns": {
                "my_custom_pat": {"name": "my_custom_pat", "text": "|<>*100$4.aaaa"},
                "existing_pat": {"name": "existing_pat", "text": "|<>*120$4.0000"},
            },
        },
    )

    update_zip = _make_synthetic_update_zip(tmp_path / "NITMAS-Free-v0.45.0.zip")

    # 2) Inspect preview without modifying disk
    preview = inspect_nitmas_zip(update_zip, games_dir)
    assert preview["ok"] is True
    assert preview["new_routes"] == ["Summer Island 2026"]
    assert preview["updated_routes"] == ["Magic Town"]
    assert preview["protected_user_routes"] == ["Planet Greenie"]
    assert preview["new_patterns_count"] == 1
    assert preview["updated_patterns_count"] == 1
    assert preview["new_drops"] == ["secret_egg.png"]

    # 3) Apply smart merge update
    res = import_assets_from_nitmas_zip(
        update_zip,
        games_dir,
        preserve_user_routes=True,
        merge_patterns=True,
    )
    assert res["ok"] is True
    assert res["new_routes"] == ["Summer Island 2026"]
    assert res["updated_routes"] == ["Magic Town"]
    assert res["preserved_user_routes"] == ["Planet Greenie"]
    assert res["new_patterns_count"] == 1
    assert res["updated_patterns_count"] == 1
    assert res["new_drops"] == ["secret_egg.png"]

    # Verify user custom route was NOT overwritten
    pg_saved = json.loads((routes_dir / "Planet Greenie.json").read_text(encoding="utf-8"))
    assert pg_saved["source"] == "user_recorded"
    assert pg_saved["steps"] == user_steps

    # Verify custom pattern survived merge alongside new pattern
    pats_saved = json.loads((aa_dir / "patterns.json").read_text(encoding="utf-8"))["patterns"]
    assert "my_custom_pat" in pats_saved
    assert "new_event_card" in pats_saved
    assert pats_saved["existing_pat"]["text"] == "|<>*120$4.zzzz"

    # Verify no .exe was extracted
    assert not any(p.suffix.lower() == ".exe" for p in games_dir.rglob("*"))

    # Verify dynamic metadata picks up new map and new drop automatically
    meta = anime_adventures_metadata(games_dir)
    assert "Summer Island 2026" in meta["maps"]
    assert any(d[0] == "secret_egg" for d in meta["drops"])

    status = get_aa_update_status(games_dir, update_zip)
    assert status["routes_installed"] == 3
    assert status["user_routes"] == ["Planet Greenie"]
    assert status["patterns_installed"] == 3
    assert status["drops_installed"] == 1


def test_bridge_updater_and_discreet_mode_rpcs(tmp_path: Path):
    paths = AppPaths.for_root(AppPaths.default().root_dir, data_dir=tmp_path / "data")
    bridge = DragonBridge(paths=paths, dry_run_input=True)
    try:
        update_zip = _make_synthetic_update_zip(tmp_path / "update.zip")
        prev = bridge.dispatch("aa_inspect_zip", {"zip_path": str(update_zip)})
        assert "Summer Island 2026" in prev["new_routes"]

        imp = bridge.dispatch(
            "import_nitmas_assets",
            {"zip_path": str(update_zip), "preserve_user_routes": True, "merge_patterns": True},
        )
        assert imp["ok"] is True
        assert "Summer Island 2026" in imp["routes"]
        assert "Summer Island 2026" in imp["aa_meta"]["maps"]

        st = bridge.dispatch("aa_update_status")
        assert st["routes_installed"] >= 3

        # Toggle optional discreet mouse mode and verify live sync to PC input controller
        assert bridge.engine._pc_input.discreet_mode is False
        bridge.dispatch("set", {"key": "window.discreet_mode", "value": True})
        bridge.dispatch("set", {"key": "window.pause_on_user_mouse_s", "value": 3.5})
        assert bridge.engine._pc_input.discreet_mode is True
        assert bridge.engine._pc_input.pause_on_user_mouse_s == 3.5
    finally:
        bridge.shutdown()


def test_online_update_notification_and_optional_auto_update(tmp_path: Path):
    """Verify notification when AA update or DragonMacro update is released, plus optional auto-update."""
    paths = AppPaths.for_root(AppPaths.default().root_dir, data_dir=tmp_path / "data")
    bridge = DragonBridge(paths=paths, dry_run_input=True)
    try:
        # Create a custom user route that must NOT be overwritten by auto-update
        routes_dir = paths.games_dir / "anime-adventures" / "routes"
        routes_dir.mkdir(parents=True, exist_ok=True)
        user_route_file = routes_dir / "Planet Greenie.json"
        user_route_file.write_text(
            json.dumps(
                {
                    "map": "Planet Greenie",
                    "game_id": "anime-adventures",
                    "source": "user_recorded",
                    "steps": [{"action": "wait", "ms": 9999}],
                }
            ),
            encoding="utf-8",
        )

        update_zip = _make_synthetic_update_zip(tmp_path / "NITMAS-Free-v0.45.0.zip")
        mock_manifest = {
            "app_version": "1.1.0",
            "app_version_code": 110,
            "aa_data_version": "v0.45.0",
            "aa_data_revision": 450,
            "aa_data_zip_url": str(update_zip),
            "aa_changelog": "Novo Evento Verão 2026 e novas cartas do Anime Adventures!",
            "app_changelog": "Menu Popup Flutuante com Auto-Update.",
        }

        # 1) Notification-only mode (auto_update_aa_data=False): notifies user without modifying routes yet
        res_notify = bridge.dispatch(
            "aa_check_updates",
            {
                "auto_update_aa_data": False,
                "mock_manifest": mock_manifest,
            },
        )
        assert res_notify["has_aa_update"] is True
        assert res_notify["has_app_update"] is True
        assert res_notify["auto_applied"] is False
        kinds = [n["kind"] for n in res_notify["notifications"]]
        assert "aa_data_available" in kinds
        assert "app_update_available" in kinds
        assert not (routes_dir / "Summer Island 2026.json").exists()

        # 2) Auto-Update enabled (auto_update_aa_data=True): applies AA update automatically & preserves user route!
        res_auto = bridge.dispatch(
            "aa_check_updates",
            {
                "auto_update_aa_data": True,
                "preserve_user_routes": True,
                "mock_manifest": mock_manifest,
            },
        )
        assert res_auto["has_aa_update"] is True
        assert res_auto["auto_applied"] is True
        assert (routes_dir / "Summer Island 2026.json").exists()
        # User's custom Planet Greenie route was preserved!
        saved_user_route = json.loads(user_route_file.read_text(encoding="utf-8"))
        assert saved_user_route["steps"] == [{"action": "wait", "ms": 9999}]
        assert res_auto["status"]["aa_data_version"] == "v0.45.0"
    finally:
        bridge.shutdown()

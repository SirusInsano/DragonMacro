from __future__ import annotations

import os
from pathlib import Path
import subprocess

from dragonmacro.games.anime_adventures import import_assets_from_nitmas_zip
from dragonmacro.paths import AppPaths
from dragonmacro.ui.bridge import DragonBridge


def test_bridge_end_to_end_rpc(tmp_path: Path):
    paths = AppPaths.for_root(AppPaths.default().root_dir, data_dir=tmp_path / "data")
    bridge = DragonBridge(paths=paths, dry_run_input=True)
    try:
        init = bridge.dispatch("init")
        assert init["version"] == "1.0.0"
        assert len(init["games"]) >= 1
        assert len(init["marketplace"]) >= 3

        # Add account + verify list
        acc = bridge.dispatch("account_save", {"username": "ContaTeste", "alias": "Alt 1"})
        assert acc["username"] == "ContaTeste"
        assert len(bridge.dispatch("accounts_list")) == 1

        # Add custom game
        g = bridge.dispatch("game_add", {"name": "Anime Vanguards", "place_id": "16146832113"})
        assert g["place_id"] == "16146832113"

        # Generate pattern & save spots
        gen = bridge.dispatch("pattern_generate", {"shape": "circle", "count": 4})
        assert len(gen["spots"]) == 4
        bridge.dispatch("spots_save", {"game_id": g["game_id"], "profile": "Circulo", "spots": gen["spots"]})
        loaded_spots = bridge.dispatch("spots_load", {"game_id": g["game_id"], "profile": "Circulo"})
        assert len(loaded_spots["spots"]) == 4

        # Save build order & publish to marketplace
        bridge.dispatch(
            "bo_save",
            {
                "game_id": g["game_id"],
                "name": "Build Inicial",
                "steps": [{"type": "place", "slot": 1, "spot_index": 1}],
            },
        )
        pub = bridge.dispatch(
            "market_publish",
            {
                "game_id": g["game_id"],
                "title": "Starter Vanguards",
                "summary": "Build pronta",
                "build_order_names": ["Build Inicial"],
                "placement_names": ["Circulo"],
            },
        )
        assert pub["ok"] is True

        # Save secret via bridge
        sec = bridge.dispatch("save_secret", {"key": "telegram_bot_token", "value": "9999:secretXYZ"})
        assert sec["masked"] == "••••tXYZ"
    finally:
        bridge.shutdown()


def test_import_nitmas_declarative_assets_only(tmp_path: Path):
    real_zip = AppPaths.default().nitmas_zip
    if not real_zip.exists():
        return
    res = import_assets_from_nitmas_zip(real_zip, tmp_path / "games")
    assert res["routes_imported"] == 34
    assert res["patterns_imported"] == 254
    assert res["drops_imported"] > 0
    assert res["loading_screens_imported"] > 0

    # Ensure zero executables or python binaries were extracted
    extracted = list((tmp_path / "games").rglob("*"))
    assert not any(p.suffix.lower() in (".exe", ".dll", ".pyd", ".py") for p in extracted)


def test_static_ui_files_exist_and_js_syntax():
    static = AppPaths.default().static_dir
    js_files = ["api.js", "icons.js", "pages_play.js", "pages_setup.js", "pages_app.js", "app.js"]
    for name in ["index.html", "style.css", *js_files]:
        assert (static / name).exists()
    for jf in js_files:
        proc = subprocess.run(["node", "--check", str(static / jf)], capture_output=True, text=True)
        assert proc.returncode == 0, f"JS syntax error in {jf}: {proc.stderr}"

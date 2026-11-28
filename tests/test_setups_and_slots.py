from __future__ import annotations

import base64
import json
from pathlib import Path
import zlib

import pytest

from dragonmacro.automation.engine import MacroEngine, SessionStats
from dragonmacro.games.registry import GameRegistry
from dragonmacro.multi_roblox.windows import RobloxWindowManager
from dragonmacro.notifications.hub import NotificationHub
from dragonmacro.notifications.models import EventQueue
from dragonmacro.paths import AppPaths
from dragonmacro.security.dpapi import SecretStore
from dragonmacro.storage.config import ConfigStore, atomic_write_json
from dragonmacro.storage.setups import SETUP_CODE_PREFIX, SetupStore
from dragonmacro.ui.bridge import DragonBridge


def test_legacy_slots_normalized_on_config_load(tmp_path: Path):
    cfg_path = tmp_path / "settings.json"
    atomic_write_json(
        cfg_path,
        {
            "units": {
                "slots": [
                    {"slot": 1, "enabled": True, "name": "Goku", "max_placements": 4},
                    {"slot": 2, "enabled": False},
                ]
            }
        },
    )
    cfg = ConfigStore(cfg_path)
    slots = cfg.get("units.slots")
    assert len(slots) == 6
    assert slots[0]["name"] == "Goku"
    assert slots[0]["max_placements"] == 4
    assert slots[0]["place_order"] == 1
    assert slots[0]["upgrade_immediately"] is False
    assert slots[0]["target_priority"] == "first"
    assert slots[5]["slot"] == 6
    assert slots[5]["place_order"] == 6


def test_setup_store_save_load_export_import_and_sanitization(tmp_path: Path):
    cfg = ConfigStore(tmp_path / "settings.json")
    cfg.update_many(
        {
            "run.mode": "summer",
            "run.entry_mode": "find_match",
            "run.return_to_lobby": True,
            "units.auto_ability": True,
            "notifications.discord.webhook_secret": "SHOULD_NOT_EXPORT",
            "multi_roblox.last_private_server": "https://private.secret.example",
        }
    )
    slots = cfg.get("units.slots")
    slots[0]["max_placements"] = 5
    slots[0]["upgrade_immediately"] = True
    cfg.set("units.slots", slots)

    store = SetupStore(tmp_path / "setups")
    saved = store.save_setup("Verão Ultra", cfg)
    assert saved["name"] == "Verão Ultra"
    assert len(store.list_setups()) == 1

    code = store.export_setup_code(cfg, name="Verão Ultra")
    assert code.startswith(SETUP_CODE_PREFIX)
    raw = zlib.decompress(base64.urlsafe_b64decode(code[len(SETUP_CODE_PREFIX):]))
    decoded = json.loads(raw.decode("utf-8"))
    assert "notifications" not in decoded["payload"]
    assert "multi_roblox" not in decoded["payload"]
    assert "SHOULD_NOT_EXPORT" not in raw.decode("utf-8")

    # Mutate settings then restore via setup_load and setup_import_code
    cfg.update_many({"run.mode": "story", "run.entry_mode": "play_here", "units.auto_ability": False})
    store.load_setup("Verão Ultra", cfg)
    assert cfg.get("run.mode") == "summer"
    assert cfg.get("run.entry_mode") == "find_match"
    assert cfg.get("units.slots")[0]["max_placements"] == 5

    cfg.set("run.mode", "dungeon")
    imp = store.import_setup_code(code, cfg, save_as="Copia")
    assert imp["applied"] is True
    assert imp["name"] == "Copia"
    assert cfg.get("run.mode") == "summer"
    assert cfg.get("units.slots")[0]["upgrade_immediately"] is True
    assert store.delete_setup("Copia") is True

    with pytest.raises(ValueError):
        store.import_setup_code("INVALID:123", cfg)
    with pytest.raises(ValueError):
        store.import_setup_code(SETUP_CODE_PREFIX + "!!!bad!!!", cfg)


def test_session_stats_metrics_and_engine_slot_ordering(tmp_path: Path):
    st = SessionStats(wins=3, losses=1, runs=4, runtime_s=1800, gems_total=500).to_dict()
    assert st["win_rate"] == 75
    assert st["gems_per_hour"] == 1000

    st_early = SessionStats(wins=0, losses=0, runs=0, runtime_s=10, gems_total=100).to_dict()
    assert st_early["win_rate"] == 0
    assert st_early["gems_per_hour"] is None

    paths = AppPaths.for_root(tmp_path, data_dir=tmp_path / "data")
    paths.ensure_dirs()
    cfg = ConfigStore(paths.settings_file)
    sec = SecretStore(paths.secrets_file)
    hub = NotificationHub(cfg, sec, EventQueue(paths.queue_file, paths.queue_images_dir))
    engine = MacroEngine(
        config=cfg,
        games_dir=paths.games_dir,
        game_registry=GameRegistry(paths.games_dir),
        window_mgr=RobloxWindowManager(),
        notifications=hub,
    )
    slots = cfg.get("units.slots")
    slots[0].update({"enabled": True, "place_order": 3, "priority": 2, "upgrade_immediately": False})
    slots[1].update({"enabled": True, "place_order": 1, "priority": 4, "upgrade_immediately": True})
    slots[2].update({"enabled": True, "place_order": 2, "priority": 1, "upgrade_immediately": False})
    cfg.set("units.slots", slots)

    assert [s["slot"] for s in engine.ordered_unit_slots()] == [2, 3, 1]
    assert [s["slot"] for s in engine.upgrade_priority_slots()] == [2, 3, 1]


def test_bridge_setups_slots_and_queue_rpcs(tmp_path: Path):
    paths = AppPaths.for_root(tmp_path, data_dir=tmp_path / "data")
    bridge = DragonBridge(paths=paths, dry_run_input=True)
    try:
        updated = bridge.dispatch(
            "save_unit_slot",
            {
                "slot": 2,
                "data": {
                    "enabled": True,
                    "name": "Igris",
                    "max_placements": 4,
                    "place_order": 1,
                    "priority": 1,
                    "upgrade_immediately": True,
                    "target_upgrade": 10,
                },
            },
        )
        assert updated["name"] == "Igris"
        assert updated["place_order"] == 1
        assert updated["upgrade_immediately"] is True
        assert updated["target_upgrade"] == 10

        saved = bridge.dispatch("setup_save", {"name": "Meu Time"})
        assert any(s["name"] == "Meu Time" for s in saved["setups"])

        init_data = bridge.dispatch("init")
        assert any(s["name"] == "Meu Time" for s in init_data["setups"])

        exported = bridge.dispatch("setup_export_code", {"name": "Meu Time"})
        assert exported["code"].startswith(SETUP_CODE_PREFIX)

        q = bridge.dispatch(
            "queue_save",
            {
                "enabled": True,
                "items": [{"mode": "dungeon", "map_name": "Planet Greenie", "runs": 3}],
            },
        )
        assert q["enabled"] is True
        assert len(q["items"]) == 1
        assert q["items"][0]["runs"] == 3
    finally:
        bridge.shutdown()

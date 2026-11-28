from __future__ import annotations

from pathlib import Path

import pytest

from dragonmacro.automation.recorder import RouteRepository
from dragonmacro.games.pack_format import validate_pack
from dragonmacro.games.registry import GameRegistry
from dragonmacro.marketplace.server import MarketplaceHubServer
from dragonmacro.marketplace.store import MarketplaceStore


def _valid_pack() -> dict:
    return {
        "schema_version": 1,
        "name": "Rota Blox Fruits Sea 3",
        "game_id": "blox-fruits",
        "game_name": "Blox Fruits",
        "place_id": "2753915549",
        "category": "route",
        "author": "SirusInsano",
        "description": "Rota de farm segura",
        "tags": ["blox-fruits", "farm"],
        "routes": {
            "Ilha Principal": {
                "steps": [
                    {"type": "key_down", "key": "w"},
                    {"type": "wait", "ms": 800},
                    {"type": "key_up", "key": "w"},
                ]
            }
        },
        "build_orders": {
            "Auto Click": [
                {"type": "click", "x": 400, "y": 300},
                {"type": "wait", "ms": 500},
            ]
        },
    }


def test_pack_security_validation():
    ok, errs = validate_pack(_valid_pack())
    assert ok is True and errs == []

    # Reject secret keys
    bad1 = _valid_pack()
    bad1["game_settings"] = {"discord_webhook_url": "https://discord.com/api/webhooks/1/2"}
    ok1, _ = validate_pack(bad1)
    assert ok1 is False

    # Reject unknown top-level keys or executable payload
    bad2 = _valid_pack()
    bad2["description"] = "eval('os.system(1)')"
    ok2, _ = validate_pack(bad2)
    assert ok2 is False


def test_marketplace_publish_install_share_and_remote_hub(tmp_path: Path):
    games_dir = tmp_path / "games"
    mkt_dir = tmp_path / "marketplace"
    registry = GameRegistry(games_dir)
    store = MarketplaceStore(mkt_dir, games_dir)

    # Built-in packs available offline
    builtins = store.list_items()
    assert len(builtins) >= 3

    # Publish & install new pack
    pub = store.publish_item(_valid_pack())
    item_id = pub["item"]["id"]

    inst = store.install_item(item_id, registry)
    assert inst["ok"] is True
    assert "Ilha Principal" in inst["routes"]
    assert registry.find_by_place_id("2753915549") is not None
    assert RouteRepository(games_dir).load_route("blox-fruits", "Ilha Principal")["steps"][0]["key"] == "w"

    # Share code roundtrip
    code = store.export_share_code(_valid_pack())
    assert code.startswith("DRAGON-")
    decoded = store.import_share_code(code)
    assert decoded["name"] == "Rota Blox Fruits Sea 3"

    # .dmacro file export / import
    dmacro_file = store.export_dmacro_file(_valid_pack(), tmp_path / "pack.dmacro")
    loaded = store.import_dmacro_file(dmacro_file)
    assert loaded["place_id"] == "2753915549"

    # Remote DragonHub server integration
    hub = MarketplaceHubServer(tmp_path / "hub.sqlite", host="127.0.0.1", port=0)
    port = hub.start(background=True)
    remote_url = f"http://127.0.0.1:{port}"
    try:
        remote_pack = _valid_pack()
        remote_pack["pack_id"] = "remote-pack-1"
        remote_pack["name"] = "Pack Remoto Comunidade"
        pub_remote = store.publish_item(remote_pack, remote_url=remote_url)
        assert pub_remote["remote_synced"] is True

        # Fresh client store querying remote hub
        store2 = MarketplaceStore(tmp_path / "mkt2", tmp_path / "games2")
        listed = store2.list_items(remote_url=remote_url, query="Remoto")
        assert any(it["id"] == "remote-pack-1" for it in listed)

        res2 = store2.install_item("remote-pack-1", GameRegistry(tmp_path / "games2"), remote_url=remote_url)
        assert res2["ok"] is True
    finally:
        hub.stop()

from __future__ import annotations

import json
from pathlib import Path
import pytest

from dragonmacro.security.dpapi import SecretStore, mask_secret, protect_str, unprotect_str
from dragonmacro.storage.accounts import AccountStore
from dragonmacro.storage.config import ConfigStore


def test_dpapi_roundtrip():
    secret = "https://discord.com/api/webhooks/123456/token-áéíóú-🔐"
    blob = protect_str(secret)
    assert blob.startswith("dpapi:")
    assert secret not in blob
    assert unprotect_str(blob) == secret

    with pytest.raises(ValueError):
        unprotect_str("plaintext:123")


def test_secret_store_persistence_and_masking(tmp_path: Path):
    sfile = tmp_path / "secrets.json"
    store = SecretStore(sfile)
    store.set("telegram_bot_token", "123456:ABCDEF9876")
    store.set("discord_webhook_url", "https://discord.com/api/webhooks/1/abc")

    raw_text = sfile.read_text(encoding="utf-8")
    assert "ABCDEF9876" not in raw_text

    reloaded = SecretStore(sfile)
    assert reloaded.get("telegram_bot_token") == "123456:ABCDEF9876"
    assert reloaded.masked_summary(["telegram_bot_token"])["telegram_bot_token"] == mask_secret("123456:ABCDEF9876")

    reloaded.set("telegram_bot_token", "")
    assert not reloaded.has("telegram_bot_token")


def test_config_store_dotpath_and_public_export(tmp_path: Path):
    cfg = ConfigStore(tmp_path / "settings.json")
    assert cfg.get("active_game") == "anime-adventures"
    cfg.set("notifications.dragontalk.mode", "central_pairing")
    cfg.set("units.buff_gap_s", 22)

    cfg2 = ConfigStore(tmp_path / "settings.json")
    assert cfg2.get("notifications.dragontalk.mode") == "central_pairing"
    assert cfg2.get("units.buff_gap_s") == 22

    pub = cfg2.export_public_settings()
    assert "notifications" not in pub
    assert pub["active_game"] == "anime-adventures"


def test_account_store_never_writes_cookie_to_accounts_json(tmp_path: Path):
    secrets = SecretStore(tmp_path / "secrets.json")
    acc_file = tmp_path / "accounts.json"
    accounts = AccountStore(acc_file, secrets)

    fake_cookie = "_|WARNING:-DO-NOT-SHARE-THIS-SECRET-COOKIE-1234567890"
    rec = accounts.upsert_account(
        username="SirusInsano",
        alias="Principal",
        description="Conta main AA",
        last_place_id="8304191830",
        cookie=fake_cookie,
    )
    assert rec["has_cookie"] is True
    assert fake_cookie not in acc_file.read_text(encoding="utf-8")
    assert accounts.get_cookie(rec["id"]) == fake_cookie

    masked_list = accounts.list_accounts(hide_usernames=True)
    assert masked_list[0]["display_username"].startswith("Si*")

    assert accounts.delete_account(rec["id"]) is True
    assert accounts.get_cookie(rec["id"]) == ""

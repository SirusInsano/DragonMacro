"""Multi-Roblox account registry with DPAPI-protected optional cookies."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime, timezone
import json
import threading
import uuid
from pathlib import Path
from typing import Any

from dragonmacro.security.dpapi import SecretStore
from dragonmacro.storage.config import atomic_write_json


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@dataclass(slots=True)
class AccountRecord:
    """Public metadata for a Roblox account managed by DragonMacro."""

    id: str
    username: str
    user_id: str = ""
    alias: str = ""
    description: str = ""
    last_place_id: str = "8304191830"
    group: str = "Padrão"
    created_at: str = ""
    updated_at: str = ""
    has_cookie: bool = False

    def to_dict(self, hide_username: bool = False) -> dict[str, Any]:
        data = asdict(self)
        if hide_username and self.username:
            if len(self.username) <= 2:
                data["display_username"] = "**"
            else:
                data["display_username"] = self.username[:2] + "*" * max(3, len(self.username) - 2)
        else:
            data["display_username"] = self.username
        return data


class AccountStore:
    """Manages Multi-Roblox accounts while storing cookies exclusively in SecretStore."""

    def __init__(self, accounts_path: Path, secret_store: SecretStore) -> None:
        self.path = Path(accounts_path)
        self.secret_store = secret_store
        self._lock = threading.RLock()
        self._accounts: dict[str, AccountRecord] = {}
        self.load()

    @staticmethod
    def _cookie_key(account_id: str) -> str:
        return f"account_cookie_{account_id}"

    def load(self) -> None:
        with self._lock:
            self._accounts = {}
            if not self.path.exists():
                return
            try:
                raw = json.loads(self.path.read_text(encoding="utf-8"))
            except Exception:
                return
            if not isinstance(raw, list):
                return
            for item in raw:
                if not isinstance(item, dict) or not item.get("id"):
                    continue
                acc_id = str(item["id"])
                self._accounts[acc_id] = AccountRecord(
                    id=acc_id,
                    username=str(item.get("username", "")),
                    user_id=str(item.get("user_id", "")),
                    alias=str(item.get("alias", "")),
                    description=str(item.get("description", "")),
                    last_place_id=str(item.get("last_place_id", "8304191830")),
                    group=str(item.get("group", "Padrão")),
                    created_at=str(item.get("created_at", "")),
                    updated_at=str(item.get("updated_at", "")),
                    has_cookie=self.secret_store.has(self._cookie_key(acc_id)),
                )

    def _save_locked(self) -> None:
        payload = []
        for rec in self._accounts.values():
            # Explicitly exclude any raw cookie from accounts.json
            payload.append(
                {
                    "id": rec.id,
                    "username": rec.username,
                    "user_id": rec.user_id,
                    "alias": rec.alias,
                    "description": rec.description,
                    "last_place_id": rec.last_place_id,
                    "group": rec.group,
                    "created_at": rec.created_at,
                    "updated_at": rec.updated_at,
                    "has_cookie": self.secret_store.has(self._cookie_key(rec.id)),
                }
            )
        atomic_write_json(self.path, payload)

    def list_accounts(self, hide_usernames: bool = False) -> list[dict[str, Any]]:
        with self._lock:
            items = sorted(
                self._accounts.values(),
                key=lambda r: (r.group.lower(), (r.alias or r.username).lower()),
            )
            return [r.to_dict(hide_username=hide_usernames) for r in items]

    def get_account(self, account_id: str) -> AccountRecord | None:
        with self._lock:
            return self._accounts.get(account_id)

    def upsert_account(
        self,
        *,
        username: str,
        user_id: str = "",
        alias: str = "",
        description: str = "",
        last_place_id: str = "8304191830",
        group: str = "Padrão",
        cookie: str | None = None,
        account_id: str | None = None,
        match_existing_by_user: bool = False,
    ) -> dict[str, Any]:
        username = username.strip()
        if not username:
            raise ValueError("Nome de usuário é obrigatório")
        clean_uid = str(user_id or "").strip()
        with self._lock:
            now = _utc_now_iso()
            acc_id = account_id.strip() if account_id else ""
            existing = self._accounts.get(acc_id) if acc_id else None

            if not existing and match_existing_by_user:
                for cand in self._accounts.values():
                    if (clean_uid and cand.user_id and cand.user_id == clean_uid) or (
                        cand.username.lower() == username.lower()
                    ):
                        existing = cand
                        acc_id = cand.id
                        break

            if not acc_id:
                acc_id = uuid.uuid4().hex[:12]

            if cookie is not None:
                clean_cookie = cookie.strip()
                if clean_cookie:
                    self.secret_store.set(self._cookie_key(acc_id), clean_cookie)
                else:
                    self.secret_store.delete(self._cookie_key(acc_id))

            rec = AccountRecord(
                id=acc_id,
                username=username,
                user_id=clean_uid or (existing.user_id if existing else ""),
                alias=alias.strip() or (existing.alias if existing else ""),
                description=description.strip() or (existing.description if existing else ""),
                last_place_id=(last_place_id or (existing.last_place_id if existing else "8304191830")).strip(),
                group=(group or (existing.group if existing else "Padrão")).strip(),
                created_at=existing.created_at if existing and existing.created_at else now,
                updated_at=now,
                has_cookie=self.secret_store.has(self._cookie_key(acc_id)),
            )
            self._accounts[acc_id] = rec
            self._save_locked()
            return rec.to_dict()

    def get_cookie(self, account_id: str) -> str:
        return self.secret_store.get(self._cookie_key(account_id), "")

    def delete_account(self, account_id: str) -> bool:
        with self._lock:
            if account_id not in self._accounts:
                return False
            del self._accounts[account_id]
            self.secret_store.delete(self._cookie_key(account_id))
            self._save_locked()
            return True

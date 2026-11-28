"""Named setup preset repository and safe DSETUP1 share code import/export."""

from __future__ import annotations

import base64
import copy
from datetime import datetime, timezone
import json
from pathlib import Path
import re
from typing import Any
import zlib

from dragonmacro.storage.config import ConfigStore, atomic_write_json, normalize_unit_slots

SETUP_CODE_PREFIX = "DSETUP1:"
MAX_DECOMPRESSED_BYTES = 128_000

_SAFE_RUN_KEYS = (
    "mode",
    "entry_mode",
    "loop_enabled",
    "stop_after_defeat",
    "story_map",
    "story_act",
    "story_difficulty",
    "next_level",
    "raid_matchmaking",
    "restart_wave",
    "return_to_lobby",
    "queue_enabled",
    "queue_items",
)


def _slugify(name: str) -> str:
    clean = re.sub(r"[^a-zA-Z0-9_-]+", "-", (name or "").strip().lower()).strip("-_")
    if not clean:
        raise ValueError("Informe um nome válido para o setup.")
    return clean[:64]


class SetupStore:
    """Manages sanitized user setup presets and shareable setup codes without secrets."""

    def __init__(self, setups_dir: Path) -> None:
        self.setups_dir = Path(setups_dir)
        self.setups_dir.mkdir(parents=True, exist_ok=True)

    @staticmethod
    def extract_safe_payload(config: ConfigStore) -> dict[str, Any]:
        run_raw = config.get("run", {})
        safe_run = {k: copy.deepcopy(run_raw[k]) for k in _SAFE_RUN_KEYS if k in run_raw}
        units_raw = copy.deepcopy(config.get("units", {}))
        units_raw["slots"] = normalize_unit_slots(units_raw.get("slots"))
        aa_raw = copy.deepcopy(config.get("anime_adventures", {}))
        return {
            "active_game": str(config.get("active_game", "anime-adventures")),
            "run": safe_run,
            "units": units_raw,
            "anime_adventures": aa_raw,
        }

    @staticmethod
    def apply_safe_payload(payload: dict[str, Any], config: ConfigStore) -> None:
        if not isinstance(payload, dict):
            raise ValueError("Payload de setup inválido.")
        updates: dict[str, Any] = {}
        if isinstance(payload.get("active_game"), str) and payload["active_game"].strip():
            updates["active_game"] = payload["active_game"].strip()[:64]

        if isinstance(payload.get("run"), dict):
            cur_run = dict(config.get("run", {}))
            for k in _SAFE_RUN_KEYS:
                if k in payload["run"]:
                    cur_run[k] = copy.deepcopy(payload["run"][k])
            updates["run"] = cur_run

        if isinstance(payload.get("units"), dict):
            cur_units = dict(config.get("units", {}))
            for k, v in payload["units"].items():
                if k == "slots":
                    cur_units["slots"] = normalize_unit_slots(v)
                elif isinstance(k, str):
                    cur_units[k] = copy.deepcopy(v)
            cur_units["slots"] = normalize_unit_slots(cur_units.get("slots"))
            updates["units"] = cur_units

        if isinstance(payload.get("anime_adventures"), dict):
            cur_aa = dict(config.get("anime_adventures", {}))
            for k, v in payload["anime_adventures"].items():
                if isinstance(k, str):
                    cur_aa[k] = copy.deepcopy(v)
            updates["anime_adventures"] = cur_aa

        if updates:
            config.update_many(updates)

    def _path_for_slug(self, slug: str) -> Path:
        return self.setups_dir / f"{slug}.json"

    def _resolve_file(self, name_or_slug: str) -> Path:
        raw = str(name_or_slug or "").strip()
        if not raw:
            raise ValueError("Informe o setup desejado.")
        direct = self._path_for_slug(_slugify(raw))
        if direct.exists():
            return direct
        for f in self.setups_dir.glob("*.json"):
            try:
                obj = json.loads(f.read_text(encoding="utf-8"))
                if str(obj.get("name", "")).strip().lower() == raw.lower():
                    return f
            except Exception:
                continue
        raise FileNotFoundError(f"Setup não encontrado: {raw}")

    def list_setups(self) -> list[dict[str, Any]]:
        self.setups_dir.mkdir(parents=True, exist_ok=True)
        out: list[dict[str, Any]] = []
        for f in self.setups_dir.glob("*.json"):
            try:
                obj = json.loads(f.read_text(encoding="utf-8"))
                payload = obj.get("payload") or {}
                out.append(
                    {
                        "name": str(obj.get("name") or f.stem),
                        "slug": f.stem,
                        "game_id": str(payload.get("active_game") or "anime-adventures"),
                        "mode": str((payload.get("run") or {}).get("mode") or ""),
                        "updated_at": str(obj.get("updated_at") or ""),
                    }
                )
            except Exception:
                continue
        out.sort(key=lambda x: x["name"].lower())
        return out

    def save_setup(self, name: str, config: ConfigStore) -> dict[str, Any]:
        clean_name = str(name or "").strip()[:60]
        slug = _slugify(clean_name)
        payload = self.extract_safe_payload(config)
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        record = {
            "version": 1,
            "name": clean_name,
            "slug": slug,
            "updated_at": now,
            "payload": payload,
        }
        atomic_write_json(self._path_for_slug(slug), record)
        return {
            "name": clean_name,
            "slug": slug,
            "game_id": payload["active_game"],
            "mode": str(payload["run"].get("mode", "")),
            "updated_at": now,
        }

    def load_setup(self, name_or_slug: str, config: ConfigStore) -> dict[str, Any]:
        path = self._resolve_file(name_or_slug)
        obj = json.loads(path.read_text(encoding="utf-8"))
        payload = obj.get("payload")
        if not isinstance(payload, dict):
            raise ValueError("Arquivo de setup corrompido.")
        self.apply_safe_payload(payload, config)
        return {
            "name": str(obj.get("name") or path.stem),
            "slug": path.stem,
            "game_id": str(payload.get("active_game") or "anime-adventures"),
            "mode": str((payload.get("run") or {}).get("mode") or ""),
        }

    def delete_setup(self, name_or_slug: str) -> bool:
        try:
            path = self._resolve_file(name_or_slug)
        except FileNotFoundError:
            return False
        path.unlink(missing_ok=True)
        return True

    def export_setup_code(self, config: ConfigStore, name: str = "") -> str:
        envelope = {
            "v": 1,
            "name": str(name or "").strip()[:60],
            "payload": self.extract_safe_payload(config),
        }
        raw = json.dumps(envelope, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        compressed = zlib.compress(raw, level=9)
        encoded = base64.urlsafe_b64encode(compressed).decode("ascii")
        return SETUP_CODE_PREFIX + encoded

    def import_setup_code(self, code: str, config: ConfigStore, save_as: str = "") -> dict[str, Any]:
        clean = str(code or "").strip()
        if not clean.startswith(SETUP_CODE_PREFIX):
            raise ValueError("Código de setup inválido (deve começar com DSETUP1:).")
        b64_part = clean[len(SETUP_CODE_PREFIX):].strip()
        try:
            compressed = base64.urlsafe_b64decode(b64_part.encode("ascii"))
            decomp = zlib.decompressobj()
            raw = decomp.decompress(compressed, MAX_DECOMPRESSED_BYTES + 1)
            if len(raw) > MAX_DECOMPRESSED_BYTES or not decomp.eof:
                raise ValueError("Código de setup excede o limite de segurança.")
            envelope = json.loads(raw.decode("utf-8"))
        except ValueError:
            raise
        except Exception as exc:
            raise ValueError(f"Código de setup inválido ou corrompido: {exc}") from exc

        if not isinstance(envelope, dict) or envelope.get("v") != 1 or not isinstance(envelope.get("payload"), dict):
            raise ValueError("Formato de código de setup não reconhecido.")

        payload = envelope["payload"]
        self.apply_safe_payload(payload, config)
        target_name = str(save_as or "").strip()
        if target_name:
            self.save_setup(target_name, config)
        resolved_name = target_name or str(envelope.get("name") or "Importado").strip() or "Importado"
        return {
            "applied": True,
            "name": resolved_name,
            "payload_keys": sorted(payload.keys()),
        }

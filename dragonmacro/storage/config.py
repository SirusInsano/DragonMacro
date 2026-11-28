"""Thread-safe configuration store with dot-path access and defaults."""

from __future__ import annotations

import copy
import json
import os
import threading
from pathlib import Path
from typing import Any


def atomic_write_json(path: Path, data: Any) -> None:
    """Write JSON atomically via temp file replacement."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, path)


def _default_unit_slot(index: int) -> dict[str, Any]:
    return {
        "slot": index,
        "enabled": index == 1,
        "name": f"Unidade {index}",
        "priority": index,
        "place_order": index,
        "max_placements": 3 if index <= 3 else 1,
        "target_upgrade": 99,
        "upgrade_immediately": False,
        "auto_ability": False,
        "target_priority": "first",
        "sell_at_wave": 0,
        "is_hill": False,
        "is_farm": False,
        "is_buff": False,
    }


def normalize_unit_slots(raw_slots: Any) -> list[dict[str, Any]]:
    """Return exactly 6 normalized unit slot dicts preserving existing saved values."""
    src = list(raw_slots) if isinstance(raw_slots, list) else []
    out: list[dict[str, Any]] = []
    for idx in range(1, 7):
        base = _default_unit_slot(idx)
        item = src[idx - 1] if idx - 1 < len(src) and isinstance(src[idx - 1], dict) else {}
        merged = {**base, **copy.deepcopy(item), "slot": idx}
        out.append(merged)
    return out


def default_settings() -> dict[str, Any]:
    """Return a fresh copy of DragonMacro default configuration."""
    return {
        "ui": {
            "theme": "dragon_violet",
            "language": "pt-BR",
            "last_tab": "Inicio",
            "show_advanced": False,
            "debug_log": False,
            "safe_rendering": False,
            "background": {
                "file": "",
                "dim": 55,
                "blur": 0,
                "card_opacity": 86,
            },
        },
        "hotkeys": {
            "fit_window": "F1",
            "start": "F2",
            "stop": "F3",
            "pause": "F4",
        },
        "window": {
            "auto_resize": True,
            "auto_position": True,
            "dock_enabled": True,
            "require_foreground": True,
            "discreet_mode": False,
            "restore_cursor": True,
            "pause_on_user_mouse_s": 2.0,
            "english_keyboard": False,
            "mouse_move_ms": 40,
            "click_scale": 1.0,
        },
        "multi_roblox": {
            "enabled": False,
            "hide_usernames": False,
            "default_place_id": "8304191830",
            "last_private_server": "",
            "tile_columns": 2,
            "launch_delay_s": 4,
        },
        "emulator": {
            "enabled": False,
            "instance_index": 0,
            "width": 800,
            "height": 600,
            "dpi": 160,
            "auto_landscape": True,
            "auto_launch_roblox": True,
        },
        "active_game": "anime-adventures",
        "run": {
            "mode": "dungeon",
            "backend": "pc",  # "pc" | "emulator"
            "entry_mode": "play_here",  # "play_here" | "find_match"
            "loop_enabled": True,
            "stop_after_defeat": False,
            "story_map": "Planet Greenie",
            "story_act": "Act 1",
            "story_difficulty": "Normal",
            "next_level": False,
            "raid_matchmaking": True,
            "restart_wave": 0,
            "return_to_lobby": False,
            "queue_enabled": False,
            "queue_items": [],
        },
        "units": {
            "slots": [_default_unit_slot(i) for i in range(1, 7)],
            "upgrade_evenly": True,
            "priority_upgrade": True,
            "one_at_a_time": False,
            "recheck_placements": False,
            "auto_ability": False,
            "buff_gap_s": 16,
            "buff_wear_s": 0,
            "use_custom_placement": False,
            "fallback_pattern": "grid",
            "money_wait_ms": 800,
        },
        "anime_adventures": {
            "dungeon": {
                "route_priority": ["chest", "boss", "shop", "empty", "shrine"],
                "avoid_curses": ["curse_of_explosion", "curse_of_money"],
                "deny_shrines": True,
                "buy_shop_items": True,
                "shop_priority": ["goldenmushroom", "sword", "axe", "magecoat"],
                "save_chests_for_boss": False,
                "stop_after_losses": 0,
            },
            "adaptations": {
                "enabled": False,
                "replace_shadow": False,
                "wheel": ["atk", "range", "cooldown", "boss"],
            },
            "cards": {
                "enabled": False,
                "priority": ["attackcard", "speedcard1", "regencard1", "resistancecard1"],
            },
            "party": {
                "follow": False,
            },
            "portal": {
                "kind": "Summer",
                "tiers": [1, 2, 3, 4],
            },
            "castle": {
                "difficulty": "Normal",
                "stop_after_defeat": False,
            },
            "challenge": {
                "enabled": False,
                "every_min": 30,
            },
            "drops": {
                "alerts": ["gems", "portal", "relic", "capsule", "star_remnant"],
            },
        },
        "watchdog": {
            "enabled": True,
            "minutes": 15,
            "restart_on_stuck": False,
            "rejoin_enabled": True,
            "max_restarts": 2,
        },
        "notifications": {
            "enabled": True,
            "attach_screenshot": True,
            "summary_min": 0,
            "activity_logs": False,
            "events": ["win", "loss", "rare_drop", "disconnect", "stuck", "stopped"],
            "ping_events": ["rare_drop", "disconnect", "stuck"],
            "template": {
                "title": "DragonMacro • {event_label}",
                "footer": "Rede Dragon • {game_name}",
                "username": "DragonMacro",
                "avatar_url": "",
                "color": "#8b5cf6",
            },
            "dragontalk": {
                "enabled": True,
                "mode": "central_pairing",  # "central_pairing" | "webhook" | "direct_api"
                "base_url": "https://omniroute-f780c9fa.tail6b7e5a.ts.net:8443",
                "central_url": "https://omniroute-f780c9fa.tail6b7e5a.ts.net:8443/nitmas",
                "bot_username": "Dragon_Alertas",
                "command_prefix": "Dragon",
                "server_name": "Dragon | Alertas",
                "channel_name": "general",
                "delivery_target": "channel",  # "channel" | "dm"
                "dm_conversation_id": "",
                "paired_status": "not_paired",
                "pairing_code": "",
                "device_id": "",
            },
            "discord": {
                "enabled": False,
                "ping_user": False,
            },
            "telegram": {
                "enabled": False,
                "chat_id": "",
                "parse_mode": "HTML",
            },
            "whatsapp": {
                "enabled": False,
                "provider": "callmebot",  # "callmebot" | "evolution" | "meta_cloud" | "central_webhook"
                "phone": "",
                "evolution_base_url": "",
                "evolution_instance": "",
                "meta_phone_number_id": "",
                "central_url": "",
            },
        },
        "marketplace": {
            "remote_url": "",
            "author_name": "SirusInsano",
            "auto_verify_safe": True,
        },
        "updater": {
            "check_on_startup": True,
            "notify_aa_updates": True,
            "notify_via_hooks": True,
            "auto_update_aa_data": False,
            "auto_update_app": False,
            "preserve_user_routes": True,
            "manifest_url": "https://raw.githubusercontent.com/SirusInsano/DragonMacro/main/dist/update_manifest.json",
            "aa_upstream_api_url": "https://api.github.com/repos/nitmas/Anime-Adventures-Macro/releases/latest",
            "last_notified_aa_version": "",
            "last_notified_app_version": "",
        },
    }


def _deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    out = copy.deepcopy(base)
    for k, v in override.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _deep_merge(out[k], v)
        else:
            out[k] = copy.deepcopy(v)
    return out


class ConfigStore:
    """Thread-safe configuration store persisted atomically as JSON."""

    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self._lock = threading.RLock()
        self._data: dict[str, Any] = default_settings()
        self.load()

    def load(self) -> None:
        with self._lock:
            defaults = default_settings()
            if not self.path.exists():
                self._data = defaults
                return
            try:
                loaded = json.loads(self.path.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    self._data = _deep_merge(defaults, loaded)
                else:
                    self._data = defaults
            except Exception:
                self._data = defaults
            self._data.setdefault("units", {})
            self._data["units"]["slots"] = normalize_unit_slots(self._data["units"].get("slots"))

    def save(self) -> None:
        with self._lock:
            atomic_write_json(self.path, self._data)

    def all(self) -> dict[str, Any]:
        with self._lock:
            return copy.deepcopy(self._data)

    def get(self, key: str, default: Any = None) -> Any:
        with self._lock:
            cur: Any = self._data
            for part in key.split("."):
                if not isinstance(cur, dict) or part not in cur:
                    return copy.deepcopy(default)
                cur = cur[part]
            return copy.deepcopy(cur)

    def set(self, key: str, value: Any, persist: bool = True) -> Any:
        parts = [p for p in key.split(".") if p]
        if not parts:
            raise ValueError("Configuration key cannot be empty")
        with self._lock:
            cur: dict[str, Any] = self._data
            for part in parts[:-1]:
                nxt = cur.get(part)
                if not isinstance(nxt, dict):
                    nxt = {}
                    cur[part] = nxt
                cur = nxt
            cur[parts[-1]] = copy.deepcopy(value)
            if persist:
                atomic_write_json(self.path, self._data)
            return copy.deepcopy(value)

    def update_many(self, updates: dict[str, Any], persist: bool = True) -> dict[str, Any]:
        with self._lock:
            results: dict[str, Any] = {}
            for k, v in updates.items():
                results[k] = self.set(k, v, persist=False)
            if persist:
                atomic_write_json(self.path, self._data)
            return results

    def reset(self) -> dict[str, Any]:
        with self._lock:
            self._data = default_settings()
            atomic_write_json(self.path, self._data)
            return copy.deepcopy(self._data)

    def export_public_settings(self) -> dict[str, Any]:
        """Return gameplay/automation settings safe to share without personal/channel details."""
        with self._lock:
            return {
                "active_game": copy.deepcopy(self._data.get("active_game")),
                "run": copy.deepcopy(self._data.get("run")),
                "units": copy.deepcopy(self._data.get("units")),
                "anime_adventures": copy.deepcopy(self._data.get("anime_adventures")),
                "window": {
                    "auto_resize": self._data.get("window", {}).get("auto_resize", True),
                    "mouse_move_ms": self._data.get("window", {}).get("mouse_move_ms", 40),
                },
            }

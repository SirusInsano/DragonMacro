"""QWebChannel RPC bridge connecting the HTML/JS interface with DragonMacro Python backend."""

from __future__ import annotations

import base64
import json
import os
from pathlib import Path
import shutil
import threading
import time
from typing import Any, Callable
from urllib.parse import urlparse
import webbrowser

from PySide6.QtCore import QObject, Signal, Slot

from dragonmacro import __version__
from dragonmacro.automation.build_order import describe_build_action
from dragonmacro.automation.engine import MacroEngine
from dragonmacro.automation.placement import generate_pattern_points
from dragonmacro.automation.recorder import compact_steps, play_route
from dragonmacro.games.anime_adventures import (
    anime_adventures_metadata,
    check_online_updates,
    download_and_import_nitmas_url,
    get_aa_update_status,
    import_assets_from_nitmas_zip,
    inspect_nitmas_zip,
)
from dragonmacro.games.pack_format import sanitize_pack
from dragonmacro.games.registry import GameRegistry
from dragonmacro.marketplace.store import MarketplaceStore
from dragonmacro.multi_roblox.launcher import (
    detect_roblox_executables,
    launch_instance,
)
from dragonmacro.multi_roblox.mutex import MultiRobloxMutex
from dragonmacro.multi_roblox.windows import RobloxWindowManager
from dragonmacro.notifications.helpers import (
    discover_dragontalk_targets,
    extract_callmebot_apikey,
    extract_discord_user_id,
    extract_discord_webhook,
    extract_https_url,
    extract_telegram_token,
    fetch_telegram_bot_info,
)
from dragonmacro.notifications.hub import NotificationHub
from dragonmacro.notifications.models import EventQueue
from dragonmacro.paths import AppPaths
from dragonmacro.security.dpapi import SecretStore
from dragonmacro.storage.accounts import AccountStore
from dragonmacro.storage.config import ConfigStore, _default_unit_slot, normalize_unit_slots
from dragonmacro.storage.setups import SetupStore
from dragonmacro.vision.capture import ScreenCapture, encode_screenshot
from dragonmacro.vision.findtext import find_pattern, render_pattern_preview_png
from dragonmacro.vision.ocr import OcrEngine

SECRET_KEYS = [
    "dragontalk_webhook_url",
    "dragontalk_device_token",
    "dragontalk_username",
    "dragontalk_password",
    "discord_webhook_url",
    "discord_user_id",
    "telegram_bot_token",
    "whatsapp_api_key",
]


class DragonBridge(QObject):
    """Exposes typed JSON RPC methods and real-time event signals to the WebUI."""

    eventEmitted = Signal(str, str)

    def __init__(
        self,
        paths: AppPaths | None = None,
        *,
        dry_run_input: bool = False,
        on_dock_rect: Callable[[int, int, int, int], None] | None = None,
        on_dock_toggle: Callable[[bool], None] | None = None,
        on_dock_refresh: Callable[[], None] | None = None,
        on_fit_window: Callable[[], dict[str, Any]] | None = None,
        on_overlay_change: Callable[[bool, list[dict[str, Any]]], bool] | None = None,
        on_window_action: Callable[[str], None] | None = None,
        on_covered: Callable[[bool], None] | None = None,
        on_open_login_browser: Callable[[], dict[str, Any]] | None = None,
        on_open_account_browser: Callable[[str, str, str], dict[str, Any]] | None = None,
        on_open_dragontalk_connect: Callable[[dict[str, Any]], dict[str, Any]] | None = None,
        on_hotkeys_changed: Callable[[], None] | None = None,
        on_popup_action: Callable[[str, dict[str, Any]], dict[str, Any]] | None = None,
    ) -> None:
        super().__init__()
        self.paths = paths or AppPaths.default()
        self.paths.ensure_dirs()

        self.config = ConfigStore(self.paths.settings_file)
        self.secrets = SecretStore(self.paths.secrets_file)
        self.accounts = AccountStore(self.paths.accounts_file, self.secrets)
        self.setups = SetupStore(self.paths.setups_dir)
        self.mutex = MultiRobloxMutex()
        self.windows = RobloxWindowManager()
        self.games = GameRegistry(self.paths.games_dir)
        self.marketplace = MarketplaceStore(self.paths.marketplace_dir, self.paths.games_dir)
        self.queue = EventQueue(self.paths.queue_file, self.paths.queue_images_dir)
        self.notifications = NotificationHub(self.config, self.secrets, self.queue)
        self.capture = ScreenCapture()
        self.ocr = OcrEngine()

        from dragonmacro.automation.input_win32 import Win32InputController
        from dragonmacro.emulator.backend import EmulatorBackend

        self.emulator = EmulatorBackend(
            dry_run=dry_run_input,
            width=int(self.config.get("emulator.width", 800) or 800),
            height=int(self.config.get("emulator.height", 600) or 600),
            dpi=int(self.config.get("emulator.dpi", 160) or 160),
            auto_launch_roblox=bool(self.config.get("emulator.auto_launch_roblox", True)),
        )

        self.engine = MacroEngine(
            config=self.config,
            games_dir=self.paths.games_dir,
            game_registry=self.games,
            window_mgr=self.windows,
            notifications=self.notifications,
            capture=self.capture,
            ocr=self.ocr,
            input_ctrl=Win32InputController(dry_run=dry_run_input),
            emulator=self.emulator,
            on_event=self._emit_event,
        )

        self._on_dock_rect = on_dock_rect
        self._on_dock_toggle = on_dock_toggle
        self._on_dock_refresh = on_dock_refresh
        self._on_fit_window = on_fit_window
        self._on_overlay_change = on_overlay_change
        self._on_window_action = on_window_action
        self._on_covered = on_covered
        self._on_open_login_browser = on_open_login_browser
        self._on_open_account_browser = on_open_account_browser
        self._on_open_dragontalk_connect = on_open_dragontalk_connect
        self._on_hotkeys_changed = on_hotkeys_changed
        self._on_popup_action = on_popup_action
        self._headless_popup_state: dict[str, Any] = {
            "visible": False,
            "minimized_bubble": False,
        }
        self._route_play_stop = threading.Event()
        self._dock_state: dict[str, Any] = {
            "state": "waiting",
            "wanted": bool(self.config.get("window.dock_enabled", True)),
            "text": "Aguardando Roblox",
            "info": "Abra o Roblox em modo janela para acoplar.",
        }

        if self.config.get("multi_roblox.enabled", False):
            self.mutex.acquire()

    def _emit_event(self, kind: str, payload: Any) -> None:
        try:
            self.eventEmitted.emit(kind, json.dumps(payload, ensure_ascii=False))
        except Exception:
            pass

    def update_dock_state(self, state: dict[str, Any]) -> None:
        new_state = dict(state)
        if new_state == self._dock_state:
            return
        self._dock_state = new_state
        self._emit_event("dock", self._dock_state)

    def complete_browser_login(self, info: dict[str, Any]) -> dict[str, Any]:
        """Save an account captured by the embedded Roblox login browser and notify UI."""
        username = str(info.get("username", "")).strip()
        cookie = str(info.get("cookie", "")).strip()
        if not username or not cookie:
            raise ValueError("Dados de login Roblox incompletos.")
        display_name = str(info.get("display_name") or "").strip()
        alias = display_name if display_name and display_name.lower() != username.lower() else ""
        default_place = str(self.config.get("multi_roblox.default_place_id", "8304191830"))
        saved = self.accounts.upsert_account(
            username=username,
            user_id=str(info.get("user_id", "")),
            alias=alias,
            last_place_id=default_place,
            cookie=cookie,
            match_existing_by_user=True,
        )
        self.engine.log("ok", f"Conta Roblox '{username}' conectada e salva com DPAPI.")
        self._emit_event(
            "accounts_updated",
            {
                "account": saved,
                "accounts": self.dispatch("accounts_list"),
            },
        )
        return saved

    def complete_dragontalk_pairing(self, info: dict[str, Any]) -> dict[str, Any]:
        """Persist confirmed Central pairing status and notify the WebUI live."""
        paired = bool(info.get("paired", True))
        status = "linked" if paired else (str(info.get("status") or "waiting").strip() or "waiting")
        self.config.set("notifications.dragontalk.paired_status", status)
        dev_id = str(info.get("deviceId") or info.get("device_id") or "").strip()
        if dev_id:
            self.config.set("notifications.dragontalk.device_id", dev_id)
        payload = {"status": status, "paired": paired, **info}
        self._emit_event("dragontalk_paired", payload)
        return payload

    def shutdown(self) -> None:
        try:
            self._route_play_stop.set()
            if self.engine.recorder.is_recording:
                self.engine.recorder.stop()
            self.engine.stop("Encerrando aplicativo")
            self.notifications.stop_retry_worker()
            self.mutex.release()
        except Exception:
            pass

    # ------------------------------------------------------------------
    # Qt Slots called from JS
    # ------------------------------------------------------------------
    @Slot(int, int, int, int)
    def dockRect(self, x: int, y: int, w: int, h: int) -> None:  # noqa: N802
        if self._on_dock_rect:
            self._on_dock_rect(int(x), int(y), int(w), int(h))

    @Slot(bool)
    def setCovered(self, covered: bool) -> None:  # noqa: N802
        if self._on_covered:
            self._on_covered(bool(covered))

    @Slot(str)
    def windowAction(self, action: str) -> None:  # noqa: N802
        if self._on_window_action:
            self._on_window_action(str(action))

    @Slot(str, str, result=str)
    def call(self, name: str, args_json: str = "{}") -> str:
        try:
            args = json.loads(args_json) if args_json else {}
            if not isinstance(args, dict):
                args = {}
            data = self.dispatch(name, args)
            return json.dumps({"ok": True, "data": data}, ensure_ascii=False)
        except Exception as exc:
            return json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False)

    # ------------------------------------------------------------------
    # Pure Python RPC Dispatcher (directly testable without QtWebEngine!)
    # ------------------------------------------------------------------
    def dispatch(self, name: str, args: dict[str, Any] | None = None) -> Any:
        args = args or {}

        # --- Shell / Settings / Secrets ---
        if name == "init":
            return self._handle_init()
        if name == "settings":
            return self.config.all()
        if name == "set":
            key = str(args.get("key", ""))
            val = args.get("value")
            saved = self.config.set(key, val)
            if (key == "hotkeys" or key.startswith("hotkeys.")) and self._on_hotkeys_changed:
                self._on_hotkeys_changed()
            if key == "window" or key.startswith("window."):
                self.engine._sync_input_settings()
            return {"key": key, "value": saved}
        if name == "save_secret":
            key = str(args.get("key", "")).strip()
            val = str(args.get("value", "")).strip()
            self.secrets.set(key, val)
            return {"key": key, "masked": self.secrets.masked_summary([key]).get(key, "")}
        if name == "copy_text":
            return self._handle_copy(str(args.get("text", "")))
        if name == "open_folder":
            target = str(args.get("target", "data"))
            folder = {
                "data": self.paths.data_dir,
                "games": self.paths.games_dir,
                "screenshots": self.paths.screenshots_dir,
                "logs": self.paths.logs_dir,
                "marketplace": self.paths.marketplace_dir,
            }.get(target, self.paths.data_dir)
            folder.mkdir(parents=True, exist_ok=True)
            if os.name == "nt" and not args.get("dry_run"):
                os.startfile(str(folder))  # noqa: S606
            return {"path": str(folder)}
        if name == "pick_background":
            return self._handle_pick_background(str(args.get("file_path", "")))
        if name == "clear_background":
            self.config.set("ui.background.file", "")
            return self._background_info()

        # --- Multi-Roblox ---
        if name == "multi_status":
            return {
                "mutex": self.mutex.status().to_dict(),
                "enabled": bool(self.config.get("multi_roblox.enabled", False)),
                "roblox": detect_roblox_executables(),
                "instances": [i.to_dict() for i in self.windows.list_instances(own_pid=os.getpid())],
            }
        if name == "multi_toggle":
            want = bool(args.get("enabled", not self.mutex.is_owned))
            if want:
                st = self.mutex.acquire()
                self.config.set("multi_roblox.enabled", st.owned)
            else:
                st = self.mutex.release()
                self.config.set("multi_roblox.enabled", False)
            return st.to_dict()
        if name == "accounts_list":
            hide = bool(self.config.get("multi_roblox.hide_usernames", False))
            return self.accounts.list_accounts(hide_usernames=hide)
        if name == "account_save":
            return self.accounts.upsert_account(
                account_id=args.get("id"),
                username=str(args.get("username", "")),
                alias=str(args.get("alias", "")),
                description=str(args.get("description", "")),
                last_place_id=str(args.get("last_place_id", "8304191830")),
                group=str(args.get("group", "Padrão")),
                cookie=args.get("cookie"),
            )
        if name == "account_delete":
            return {"deleted": self.accounts.delete_account(str(args.get("id", "")))}
        if name == "account_login_browser":
            if not self._on_open_login_browser:
                raise RuntimeError("Navegador de login não disponível neste modo.")
            return self._on_open_login_browser()
        if name == "account_open_browser":
            if not self._on_open_account_browser:
                raise RuntimeError("Navegador isolado não disponível neste modo.")
            aid = str(args.get("id", ""))
            rec = self.accounts.get_account(aid)
            if not rec:
                raise KeyError("Conta não encontrada.")
            cookie = self.accounts.get_cookie(aid)
            if not cookie:
                raise RuntimeError("Esta conta não possui sessão/cookie salvo. Entre pelo navegador em 'Adicionar Conta'.")
            place_id = str(args.get("place_id") or rec.last_place_id or "")
            return self._on_open_account_browser(rec.username, cookie, place_id)
        if name == "launch_roblox":
            place_id = str(args.get("place_id") or self.config.get("multi_roblox.default_place_id", "8304191830"))
            priv = str(args.get("private_server_link") or self.config.get("multi_roblox.last_private_server", ""))
            follow = str(args.get("follow_user_id", ""))
            alias = str(args.get("account_alias", ""))
            account_id = str(args.get("account_id", "")).strip()
            cookie = self.accounts.get_cookie(account_id) if account_id else ""
            dry_run = bool(args.get("dry_run", False))
            return launch_instance(
                place_id=place_id,
                private_server_link=priv,
                follow_user_id=follow,
                account_alias=alias,
                cookie=cookie,
                dry_run=dry_run,
            )
        if name == "launch_multi":
            ids = list(args.get("account_ids") or [])
            place_id = str(args.get("place_id") or self.config.get("multi_roblox.default_place_id", "8304191830"))
            priv = str(args.get("private_server_link") or self.config.get("multi_roblox.last_private_server", ""))
            dry_run = bool(args.get("dry_run", False))
            if not self.mutex.is_owned and not dry_run:
                st = self.mutex.acquire()
                if not st.owned:
                    raise RuntimeError(st.message)
                self.config.set("multi_roblox.enabled", True)
            launched = []
            for aid in ids:
                aid_str = str(aid)
                rec = self.accounts.get_account(aid_str)
                alias = (rec.alias or rec.username) if rec else aid_str
                cookie = self.accounts.get_cookie(aid_str) if rec else ""
                launched.append(
                    launch_instance(
                        place_id=rec.last_place_id if rec and rec.last_place_id else place_id,
                        private_server_link=priv,
                        account_alias=alias,
                        cookie=cookie,
                        dry_run=dry_run,
                    )
                )
            return {"launched": launched, "count": len(launched)}
        if name == "instances_refresh":
            instances = [i.to_dict() for i in self.windows.list_instances(own_pid=os.getpid())]
            self._emit_event("instances", instances)
            if self._on_dock_refresh:
                self._on_dock_refresh()
            return instances
        if name == "dock_instance":
            hwnd = int(args.get("hwnd", 0))
            self.windows.set_docked_hwnd(hwnd)
            self.engine.set_active_hwnd(hwnd)
            self.config.set("window.dock_enabled", True)
            if self._on_dock_toggle:
                self._on_dock_toggle(True)
            elif self._on_dock_refresh:
                self._on_dock_refresh()
            instances = [i.to_dict() for i in self.windows.list_instances(own_pid=os.getpid())]
            self._emit_event("instances", instances)
            return {
                "docked_hwnd": hwnd,
                "dock_enabled": True,
                "dock": dict(self._dock_state),
                "instances": instances,
            }
        if name == "set_docking":
            on = bool(args.get("on", True))
            self.config.set("window.dock_enabled", on)
            if not on:
                self.windows.set_docked_hwnd(None)
            if self._on_dock_toggle:
                self._on_dock_toggle(on)
            return {"dock_enabled": on, "dock": dict(self._dock_state)}
        if name == "fit_window":
            if self._on_fit_window:
                return self._on_fit_window()
            hwnd = self.engine.get_active_hwnd()
            res = self.windows.fit_client_size(hwnd) if hwnd else None
            return {"resized": res is not None, "rect": res}
        if name == "tile_windows":
            cols = int(args.get("cols") or self.config.get("multi_roblox.tile_columns", 2))
            count = self.windows.tile_windows(cols=cols)
            return {"tiled": count}
        if name == "focus_instance":
            hwnd = int(args.get("hwnd", 0))
            self.engine.set_active_hwnd(hwnd)
            return {"focused": self.windows.focus_window(hwnd)}
        if name == "bind_instance_account":
            hwnd = int(args.get("hwnd", 0))
            label = str(args.get("label", ""))
            self.windows.bind_account_label(hwnd, label)
            return {"hwnd": hwnd, "label": label}

        # --- Games & Macro ---
        if name == "games_list":
            return {
                "active_game": self.config.get("active_game", "anime-adventures"),
                "games": self.games.list_games(),
                "aa_meta": anime_adventures_metadata(self.paths.games_dir),
            }
        if name == "game_add":
            g = self.games.add_or_update_game(
                name=str(args.get("name", "")),
                place_id=str(args.get("place_id", "")),
                description=str(args.get("description", "")),
            )
            self.config.set("active_game", g["game_id"])
            return g
        if name == "game_select":
            gid = str(args.get("game_id", "anime-adventures"))
            if not self.games.get_game(gid):
                raise KeyError(f"Jogo não encontrado: {gid}")
            self.config.set("active_game", gid)
            return {"active_game": gid}
        if name == "aa_update_status":
            return get_aa_update_status(self.paths.games_dir, self.paths.nitmas_zip)
        if name == "aa_check_updates":
            upd_cfg = self.config.get("updater", {}) or {}
            auto_aa = bool(
                args["auto_update_aa_data"]
                if "auto_update_aa_data" in args
                else upd_cfg.get("auto_update_aa_data", False)
            )
            preserve = bool(
                args["preserve_user_routes"]
                if "preserve_user_routes" in args
                else upd_cfg.get("preserve_user_routes", True)
            )
            manifest_url = str(args.get("manifest_url") or upd_cfg.get("manifest_url") or "")
            upstream_url = str(args.get("aa_upstream_api_url") or upd_cfg.get("aa_upstream_api_url") or "")
            mock_manifest = args.get("mock_manifest") if isinstance(args.get("mock_manifest"), dict) else None

            res = check_online_updates(
                games_dir=self.paths.games_dir,
                temp_dir=self.paths.data_dir / "temp",
                default_zip=self.paths.nitmas_zip,
                current_app_version=__version__,
                manifest_url=manifest_url,
                aa_upstream_api_url=upstream_url,
                auto_update_aa_data=auto_aa,
                preserve_user_routes=preserve,
                mock_manifest=mock_manifest,
            )
            if res.get("auto_applied"):
                res["aa_meta"] = anime_adventures_metadata(self.paths.games_dir)
                res["routes"] = self.engine.routes.list_routes("anime-adventures")
            res["status"] = get_aa_update_status(self.paths.games_dir, self.paths.nitmas_zip)

            notify_ui = bool(upd_cfg.get("notify_aa_updates", True))
            if notify_ui and res.get("notifications"):
                for n in res["notifications"]:
                    self._emit_event("toast", {"text": f"{n['title']} — {n['message']}", "kind": "ok"})
                    self._emit_event("update_notification", n)

                if bool(upd_cfg.get("notify_via_hooks", True)):
                    remote_aa = str(res.get("remote_aa_version") or "")
                    last_notified = str(upd_cfg.get("last_notified_aa_version") or "")
                    if res.get("has_aa_update") and (remote_aa != last_notified or args.get("force_notify")):
                        self.config.set("updater.last_notified_aa_version", remote_aa)
                        try:
                            n0 = res["notifications"][0]
                            self.notifications.emit(
                                event_type="rare_drop",
                                game_name="Anime Adventures (Update)",
                                mode="Atualizador Inteligente",
                                message=f"{n0['title']}\n{n0['message']}",
                                stats=self.engine.snapshot().get("stats", {}),
                            )
                        except Exception:
                            pass
            return res
        if name == "aa_inspect_zip":
            raw_path = str(args.get("zip_path") or "").strip()
            if not raw_path and args.get("pick_file"):
                from PySide6.QtWidgets import QFileDialog

                chosen, _ = QFileDialog.getOpenFileName(
                    None,
                    "Escolher pacote de update (.ZIP)",
                    str(self.paths.root_dir),
                    "Pacotes ZIP (*.zip)",
                )
                if not chosen:
                    return {"canceled": True}
                raw_path = chosen
            zip_path = Path(raw_path) if raw_path else self.paths.nitmas_zip
            return inspect_nitmas_zip(zip_path, self.paths.games_dir)
        if name == "import_nitmas_assets":
            raw_path = str(args.get("zip_path") or "").strip()
            if not raw_path and args.get("pick_file"):
                from PySide6.QtWidgets import QFileDialog

                chosen, _ = QFileDialog.getOpenFileName(
                    None,
                    "Escolher pacote de update (.ZIP) para atualizar dados",
                    str(self.paths.root_dir),
                    "Pacotes ZIP (*.zip)",
                )
                if not chosen:
                    return {"canceled": True}
                raw_path = chosen
            zip_path = Path(raw_path) if raw_path else self.paths.nitmas_zip
            res = import_assets_from_nitmas_zip(
                zip_path,
                self.paths.games_dir,
                preserve_user_routes=bool(args.get("preserve_user_routes", True)),
                merge_patterns=bool(args.get("merge_patterns", True)),
            )
            return {
                **res,
                "aa_meta": anime_adventures_metadata(self.paths.games_dir),
                "routes": self.engine.routes.list_routes("anime-adventures"),
                "status": get_aa_update_status(self.paths.games_dir, self.paths.nitmas_zip),
            }
        if name == "aa_update_from_url":
            url = str(args.get("url") or "").strip()
            res = download_and_import_nitmas_url(
                url,
                self.paths.games_dir,
                self.paths.data_dir / "temp",
                preserve_user_routes=bool(args.get("preserve_user_routes", True)),
                merge_patterns=bool(args.get("merge_patterns", True)),
            )
            return {
                **res,
                "aa_meta": anime_adventures_metadata(self.paths.games_dir),
                "routes": self.engine.routes.list_routes("anime-adventures"),
                "status": get_aa_update_status(self.paths.games_dir, self.paths.nitmas_zip),
            }
        if name == "macro_start":
            hwnd = args.get("hwnd")
            return self.engine.start(int(hwnd) if hwnd else None)
        if name == "macro_pause":
            return self.engine.toggle_pause()
        if name == "macro_pause_only":
            return self.engine.pause("Macro pausado ao minimizar menu — livre para jogar manualmente.")
        if name == "macro_resume_only":
            return self.engine.resume()
        if name == "macro_stop":
            return self.engine.stop()
        if name in ("popup_open", "popup_minimize_pause", "popup_expand", "popup_close", "popup_status"):
            if self._on_popup_action:
                return self._on_popup_action(name, args)
            if name == "popup_open":
                self._headless_popup_state["visible"] = True
                self._headless_popup_state["minimized_bubble"] = bool(args.get("start_minimized_bubble", False))
            elif name == "popup_minimize_pause":
                self.engine.pause("Macro pausado ao minimizar menu — livre para jogar manualmente.")
                self._headless_popup_state["visible"] = True
                self._headless_popup_state["minimized_bubble"] = True
            elif name == "popup_expand":
                self._headless_popup_state["visible"] = True
                self._headless_popup_state["minimized_bubble"] = False
            elif name == "popup_close":
                if args.get("stop_macro", True):
                    self.engine.stop("Menu popup fechado pelo usuário")
                self._headless_popup_state["visible"] = False
                self._headless_popup_state["minimized_bubble"] = False
            return {**self._headless_popup_state, "state": self.engine.snapshot()}
        if name == "reset_stats":
            return self.engine.reset_stats()
        if name == "save_unit_slot":
            idx = int(args.get("slot", 1))
            if not (1 <= idx <= 6):
                raise ValueError("Slot deve estar entre 1 e 6.")
            slots = normalize_unit_slots(self.config.get("units.slots", []))
            updated = {**_default_unit_slot(idx), **slots[idx - 1], **dict(args.get("data") or {}), "slot": idx}
            updated["max_placements"] = max(1, min(10, int(updated.get("max_placements") or 1)))
            updated["place_order"] = max(1, min(6, int(updated.get("place_order") or idx)))
            updated["priority"] = max(1, min(6, int(updated.get("priority") or idx)))
            updated["target_upgrade"] = max(0, min(99, int(updated.get("target_upgrade") if updated.get("target_upgrade") is not None else 99)))
            updated["sell_at_wave"] = max(0, min(999, int(updated.get("sell_at_wave") or 0)))
            slots[idx - 1] = updated
            self.config.set("units.slots", slots)
            return slots[idx - 1]
        if name == "setups_list":
            return self.setups.list_setups()
        if name == "setup_save":
            saved = self.setups.save_setup(str(args.get("name", "")), self.config)
            return {"saved": saved, "setups": self.setups.list_setups()}
        if name == "setup_load":
            loaded = self.setups.load_setup(str(args.get("name", "")), self.config)
            return {"loaded": loaded, "settings": self.config.all()}
        if name == "setup_delete":
            deleted = self.setups.delete_setup(str(args.get("name", "")))
            return {"deleted": deleted, "setups": self.setups.list_setups()}
        if name == "setup_export_code":
            code = self.setups.export_setup_code(self.config, name=str(args.get("name", "")))
            self._handle_copy(code)
            return {"code": code}
        if name == "setup_import_code":
            res = self.setups.import_setup_code(
                str(args.get("code", "")),
                self.config,
                save_as=str(args.get("save_as", "")),
            )
            return {**res, "settings": self.config.all(), "setups": self.setups.list_setups()}
        if name == "queue_save":
            enabled = bool(args.get("enabled", False))
            items_in = list(args.get("items") or [])
            clean_items: list[dict[str, Any]] = []
            for it in items_in[:24]:
                if not isinstance(it, dict):
                    continue
                clean_items.append(
                    {
                        "label": str(it.get("label") or it.get("setup") or it.get("mode") or "Etapa")[:48],
                        "setup": str(it.get("setup") or "")[:64],
                        "mode": str(it.get("mode") or self.config.get("run.mode", "dungeon"))[:32],
                        "map_name": str(it.get("map_name") or self.config.get("run.story_map", "Planet Greenie"))[:64],
                        "runs": max(1, min(999, int(it.get("runs") or 1))),
                        "completed": max(0, int(it.get("completed") or 0)),
                    }
                )
            self.config.update_many({"run.queue_enabled": enabled, "run.queue_items": clean_items})
            return {"enabled": enabled, "items": clean_items}

        # --- Routes / Placement / Build Orders ---
        if name == "routes_list":
            gid = str(args.get("game_id") or self.config.get("active_game", "anime-adventures"))
            return self.engine.routes.list_routes(gid)
        if name == "route_load":
            gid = str(args.get("game_id") or self.config.get("active_game", "anime-adventures"))
            map_name = str(args.get("map_name", "Planet Greenie"))
            return self.engine.routes.load_route(gid, map_name)
        if name == "route_save":
            gid = str(args.get("game_id") or self.config.get("active_game", "anime-adventures"))
            map_name = str(args.get("map_name", "Planet Greenie"))
            steps = list(args.get("steps") or [])
            return self.engine.routes.save_route(gid, map_name, steps)
        if name == "route_delete":
            gid = str(args.get("game_id") or self.config.get("active_game", "anime-adventures"))
            map_name = str(args.get("map_name", ""))
            return {"deleted": self.engine.routes.delete_route(gid, map_name)}
        if name == "route_compact":
            return {"steps": compact_steps(list(args.get("steps") or []))}
        if name == "route_record_start":
            hwnd = self.engine.get_active_hwnd()
            rec_clicks = bool(args.get("record_clicks", True))
            self.engine.recorder.start(
                hwnd=hwnd,
                record_clicks=rec_clicks,
                stop_hotkey="g",
                on_finish=lambda steps: self._emit_event("route_recorded", {"steps": steps}),
            )
            return {"recording": True, "stop_hotkey": "G"}
        if name == "route_record_stop":
            steps = self.engine.recorder.stop()
            return {"recording": False, "steps": steps}
        if name == "route_play":
            steps = list(args.get("steps") or [])
            hwnd = self.engine.get_active_hwnd()
            self._route_play_stop.clear()
            threading.Thread(
                target=play_route,
                args=(steps, self.engine.input, hwnd),
                kwargs={"stop_event": self._route_play_stop},
                daemon=True,
            ).start()
            return {"playing": True}
        if name == "route_stop":
            self._route_play_stop.set()
            return {"playing": False}

        if name == "spots_load":
            gid = str(args.get("game_id") or self.config.get("active_game", "anime-adventures"))
            profile = str(args.get("profile", "Padrão"))
            return {
                "profile": profile,
                "profiles": self.engine.placements.list_profiles(gid),
                "spots": self.engine.placements.load_profile(gid, profile),
            }
        if name == "spots_save":
            gid = str(args.get("game_id") or self.config.get("active_game", "anime-adventures"))
            profile = str(args.get("profile", "Padrão"))
            spots = list(args.get("spots") or [])
            saved = self.engine.placements.save_profile(gid, profile, spots)
            return {"profile": profile, "spots": saved}
        if name == "pattern_generate":
            pts = generate_pattern_points(
                str(args.get("shape", "grid")),
                center_x=int(args.get("center_x", 400)),
                center_y=int(args.get("center_y", 300)),
                count=int(args.get("count", 6)),
                radius_x=int(args.get("radius_x", 90)),
                radius_y=int(args.get("radius_y", 70)),
                spacing=int(args.get("spacing", 44)),
                cols=int(args.get("cols", 3)),
                unit_slot=int(args.get("unit_slot", 1)),
                kind=str(args.get("kind", "ground")),
            )
            return {"spots": pts}
        if name == "overlay_toggle":
            visible = bool(args.get("visible", False))
            spots = list(args.get("spots") or [])
            shown = self._on_overlay_change(visible, spots) if self._on_overlay_change else False
            return {"visible": shown}

        if name == "bo_list":
            gid = str(args.get("game_id") or self.config.get("active_game", "anime-adventures"))
            return self.engine.build_orders.list_orders(gid)
        if name == "bo_load":
            gid = str(args.get("game_id") or self.config.get("active_game", "anime-adventures"))
            bo_name = str(args.get("name", "Padrão"))
            steps = self.engine.build_orders.load_order(gid, bo_name)
            return {
                "name": bo_name,
                "orders": self.engine.build_orders.list_orders(gid),
                "steps": steps,
                "descriptions": [describe_build_action(s) for s in steps],
            }
        if name == "bo_save":
            gid = str(args.get("game_id") or self.config.get("active_game", "anime-adventures"))
            bo_name = str(args.get("name", "Padrão"))
            steps = list(args.get("steps") or [])
            saved = self.engine.build_orders.save_order(gid, bo_name, steps)
            return {"name": bo_name, "steps": saved}
        if name == "bo_delete":
            gid = str(args.get("game_id") or self.config.get("active_game", "anime-adventures"))
            bo_name = str(args.get("name", ""))
            return {"deleted": self.engine.build_orders.delete_order(gid, bo_name)}

        # --- Marketplace (Loja DragonHub) ---
        if name == "market_list":
            remote_url = str(self.config.get("marketplace.remote_url", ""))
            return self.marketplace.list_items(
                game_id=args.get("game_id"),
                place_id=args.get("place_id"),
                category=args.get("category"),
                query=str(args.get("query", "")),
                remote_url=remote_url,
            )
        if name == "market_publish":
            gid = str(args.get("game_id") or self.config.get("active_game", "anime-adventures"))
            gdef = self.games.get_game(gid)
            if not gdef:
                raise KeyError(f"Jogo não encontrado: {gid}")
            routes = {}
            for rname in args.get("route_names") or []:
                rdata = self.engine.routes.load_route(gid, str(rname))
                routes[str(rname)] = {"steps": rdata.get("steps", [])}
            placements = {}
            for pname in args.get("placement_names") or []:
                placements[str(pname)] = self.engine.placements.load_profile(gid, str(pname))
            build_orders = {}
            for bname in args.get("build_order_names") or []:
                build_orders[str(bname)] = self.engine.build_orders.load_order(gid, str(bname))

            pack = sanitize_pack(
                {
                    "schema_version": 1,
                    "name": str(args.get("title", "")),
                    "description": str(args.get("summary", "")),
                    "game_id": gdef.game_id,
                    "game_name": gdef.name,
                    "place_id": gdef.place_id,
                    "category": str(args.get("category", "route")),
                    "author": str(args.get("author") or self.config.get("marketplace.author_name", "Comunidade")),
                    "tags": [t.strip() for t in str(args.get("tags", "")).split(",") if t.strip()],
                    "routes": routes,
                    "placement_profiles": placements,
                    "build_orders": build_orders,
                }
            )
            remote_url = str(self.config.get("marketplace.remote_url", ""))
            return self.marketplace.publish_item(pack, remote_url=remote_url)
        if name == "market_install":
            remote_url = str(self.config.get("marketplace.remote_url", ""))
            return self.marketplace.install_item(
                str(args.get("item_id", "")),
                self.games,
                target_game_id=args.get("target_game_id"),
                remote_url=remote_url,
            )
        if name == "market_share_code":
            item = self.marketplace.get_item(str(args.get("item_id", "")))
            if not item:
                raise KeyError("Pack não encontrado para gerar código.")
            return {"code": self.marketplace.export_share_code(item.pack)}
        if name == "market_import_code":
            pack = self.marketplace.import_share_code(str(args.get("code", "")))
            return self.marketplace.publish_item(pack)
        if name == "market_export_file":
            item = self.marketplace.get_item(str(args.get("item_id", "")))
            if not item:
                raise KeyError("Pack não encontrado.")
            out_path = self.paths.marketplace_dir / f"{item.id}.dmacro"
            saved = self.marketplace.export_dmacro_file(item.pack, out_path)
            return {"path": str(saved)}
        if name == "market_import_file":
            fpath = Path(str(args.get("file_path", "")))
            pack = self.marketplace.import_dmacro_file(fpath)
            return self.marketplace.publish_item(pack)

        # --- Notifications ---
        if name == "notify_status":
            return self.notifications.get_status()
        if name == "notify_test":
            ch = args.get("channel")
            shot: bytes | None = None
            hwnd = self.engine.get_active_hwnd()
            if hwnd and self.config.get("notifications.attach_screenshot", True):
                try:
                    img = self.engine.capture.capture_window(hwnd)
                    if img is not None:
                        shot, _ = encode_screenshot(img)
                except Exception:
                    shot = None
            return self.notifications.send_test(channel_name=ch, screenshot_bytes=shot)
        if name == "notify_retry_queue":
            return self.notifications.retry_due(force_all=bool(args.get("force_all", True)))
        if name == "dragontalk_pair_start":
            central_url = str(args.get("central_url") or self.config.get("notifications.dragontalk.central_url", ""))
            bot_username = str(args.get("bot_username") or self.config.get("notifications.dragontalk.bot_username", "Dragon_Alertas"))
            command_prefix = str(args.get("command_prefix") or self.config.get("notifications.dragontalk.command_prefix", "Dragon"))
            existing_tok = self.secrets.get("dragontalk_device_token", "")
            tok = self.notifications.dragontalk.ensure_device_token(existing_tok)
            res = self.notifications.dragontalk.pair_start(
                central_url=central_url,
                device_token=tok,
                device_label=str(args.get("device_label", "")),
                command_prefix=command_prefix,
                bot_username=bot_username,
            )
            self.secrets.set("dragontalk_device_token", res["device_token"])
            self.config.set("notifications.dragontalk.pairing_code", res["code"])
            self.config.set("notifications.dragontalk.paired_status", "waiting")
            if args.get("copy") and res.get("command"):
                self._handle_copy(res["command"])
            return res
        if name == "dragontalk_pair_status":
            central_url = str(args.get("central_url") or self.config.get("notifications.dragontalk.central_url", ""))
            tok = self.secrets.get("dragontalk_device_token", "")
            res = self.notifications.dragontalk.pair_status(central_url=central_url, device_token=tok)
            if res.get("paired"):
                self.config.set("notifications.dragontalk.paired_status", "linked")
            elif res.get("status"):
                self.config.set("notifications.dragontalk.paired_status", res["status"])
            return res
        if name == "dragontalk_pair_revoke":
            central_url = str(args.get("central_url") or self.config.get("notifications.dragontalk.central_url", ""))
            tok = self.secrets.get("dragontalk_device_token", "")
            res = self.notifications.dragontalk.pair_revoke(central_url=central_url, device_token=tok)
            self.secrets.delete("dragontalk_device_token")
            self.config.set("notifications.dragontalk.pairing_code", "")
            self.config.set("notifications.dragontalk.paired_status", "not_paired")
            return res
        if name == "dragontalk_connect_wizard":
            self.config.set("notifications.dragontalk.enabled", True)
            self.config.set("notifications.dragontalk.mode", "central_pairing")
            res = self.dispatch("dragontalk_pair_start", {**args, "copy": True})
            base_url = str(args.get("base_url") or self.config.get("notifications.dragontalk.base_url", ""))
            central_url = str(args.get("central_url") or self.config.get("notifications.dragontalk.central_url", ""))
            bot_username = str(res.get("bot_username") or self.config.get("notifications.dragontalk.bot_username", "Dragon_Alertas"))
            payload = {
                "base_url": base_url,
                "central_url": central_url,
                "device_token": res["device_token"],
                "bot_username": bot_username,
                "code": res.get("code", ""),
                "command": res.get("command", ""),
                "dm_url": res.get("dm_url", ""),
            }
            opened_window = False
            if not args.get("dry_run"):
                if self._on_open_dragontalk_connect:
                    self._on_open_dragontalk_connect(payload)
                    opened_window = True
                else:
                    target = payload["dm_url"] or base_url
                    if target:
                        webbrowser.open(target)
            return {**res, "opened_window": opened_window}
        if name == "dragontalk_open_dm_window":
            base_url = str(args.get("base_url") or self.config.get("notifications.dragontalk.base_url", ""))
            central_url = str(args.get("central_url") or self.config.get("notifications.dragontalk.central_url", ""))
            bot_username = str(args.get("bot_username") or self.config.get("notifications.dragontalk.bot_username", "Dragon_Alertas"))
            prefix = str(args.get("command_prefix") or self.config.get("notifications.dragontalk.command_prefix", "Dragon")).strip() or "Dragon"
            code = str(args.get("code") or self.config.get("notifications.dragontalk.pairing_code", "")).strip()
            cmd = f"{prefix} {code}" if code else ""
            tok = self.secrets.get("dragontalk_device_token", "")
            payload = {
                "base_url": base_url,
                "central_url": central_url,
                "device_token": tok,
                "bot_username": bot_username,
                "code": code,
                "command": cmd,
                "dm_url": str(args.get("dm_url", "")),
            }
            if not args.get("dry_run"):
                if self._on_open_dragontalk_connect:
                    self._on_open_dragontalk_connect(payload)
                    return {"opened_window": True, **payload}
                if base_url:
                    webbrowser.open(base_url)
            return {"opened_window": False, **payload}
        if name == "telegram_detect_chat_id":
            tok = str(args.get("bot_token") or self.secrets.get("telegram_bot_token", ""))
            if args.get("bot_token"):
                self.secrets.set("telegram_bot_token", tok)
            res = self.notifications.telegram.detect_chat_id(tok)
            if res.get("chat_id"):
                self.config.set("notifications.telegram.chat_id", res["chat_id"])
            return res
        if name == "telegram_bot_info":
            tok = str(args.get("bot_token") or self.secrets.get("telegram_bot_token", ""))
            info = fetch_telegram_bot_info(tok)
            if info.get("username"):
                self.config.set("notifications.telegram.bot_username", info["username"])
            return info
        if name == "dragontalk_discover":
            base_url = str(args.get("base_url") or self.config.get("notifications.dragontalk.base_url", ""))
            uname = str(args.get("username") or self.secrets.get("dragontalk_username", ""))
            pwd = str(args.get("password") or self.secrets.get("dragontalk_password", ""))
            return discover_dragontalk_targets(base_url=base_url, username=uname, password=pwd)
        if name == "open_external_url":
            url = str(args.get("url", "")).strip()
            parsed = urlparse(url)
            if parsed.scheme != "https" or not parsed.netloc:
                raise ValueError("Apenas URLs HTTPS válidas podem ser abertas.")
            if not args.get("dry_run"):
                webbrowser.open(url)
            return {"opened": True, "url": url}
        if name == "clipboard_extract":
            kind = str(args.get("kind", "")).strip().lower()
            raw_text = args.get("text")
            if raw_text is None:
                from PySide6.QtWidgets import QApplication

                cb = QApplication.clipboard()
                raw_text = cb.text() if cb else ""
            raw_text = str(raw_text or "")
            mapping = {
                "discord_webhook": (extract_discord_webhook, "discord_webhook_url", "notifications.discord.enabled"),
                "discord_user_id": (extract_discord_user_id, "discord_user_id", None),
                "telegram_token": (extract_telegram_token, "telegram_bot_token", "notifications.telegram.enabled"),
                "callmebot_key": (extract_callmebot_apikey, "whatsapp_api_key", "notifications.whatsapp.enabled"),
                "dragontalk_webhook": (extract_https_url, "dragontalk_webhook_url", "notifications.dragontalk.enabled"),
            }
            if kind not in mapping:
                raise ValueError(f"Tipo de extração desconhecido: {kind}")
            extractor, secret_key, enable_cfg = mapping[kind]
            extracted = extractor(raw_text)
            if args.get("save", True):
                self.secrets.set(secret_key, extracted)
                if enable_cfg:
                    self.config.set(enable_cfg, True)
            out: dict[str, Any] = {
                "ok": True,
                "kind": kind,
                "secret_key": secret_key,
                "masked": self.secrets.masked_summary([secret_key]).get(secret_key, ""),
            }
            if kind == "telegram_token":
                try:
                    info = fetch_telegram_bot_info(extracted)
                    if info.get("username"):
                        self.config.set("notifications.telegram.bot_username", info["username"])
                    out.update(info)
                except Exception:
                    pass
            return out

        # --- Emulator (MuMu + ADB) ---
        if name == "emu_status":
            return self.engine.emulator.status() if self.engine.emulator else {
                "available": False,
                "connected": False,
                "instances": [],
                "last_error": "Backend do emulador não inicializado.",
            }
        if name == "emu_instances":
            if not self.engine.emulator:
                return {"instances": []}
            return {"instances": self.engine.emulator.instances()}
        if name == "emu_connect":
            if not self.engine.emulator:
                raise RuntimeError("Backend do emulador não inicializado.")
            idx = int(args.get("index", self.config.get("emulator.instance_index", 0)) or 0)
            if self.engine._running:
                raise RuntimeError("Pare o macro antes de conectar o emulador.")
            self.config.set("emulator.instance_index", idx)
            self.config.set("emulator.enabled", True)
            status = self.engine.emulator.connect(
                idx,
                force=bool(args.get("force", False)),
                landscape=bool(self.config.get("emulator.auto_landscape", True)),
            )
            if status.get("connected"):
                self.engine.set_backend_mode("emulator")
                self.config.set("run.backend", "emulator")
            return {**status, "state": self.engine.snapshot()}
        if name == "emu_disconnect":
            if not self.engine.emulator:
                return {"connected": False}
            if self.engine._running:
                raise RuntimeError("Pare o macro antes de desconectar o emulador.")
            status = self.engine.emulator.disconnect()
            if self.engine.backend_mode == "emulator":
                self.engine.set_backend_mode("pc")
                self.config.set("run.backend", "pc")
            self.config.set("emulator.enabled", False)
            return {**status, "state": self.engine.snapshot()}
        if name == "emu_launch_roblox":
            if not self.engine.emulator:
                raise RuntimeError("Backend do emulador não inicializado.")
            ok = self.engine.emulator.launch_roblox(int(args["index"]) if args.get("index") is not None else None)
            return {"launched": ok, "status": self.engine.emulator.status()}
        if name == "emu_close_roblox":
            if not self.engine.emulator:
                raise RuntimeError("Backend do emulador não inicializado.")
            ok = self.engine.emulator.close_roblox(int(args["index"]) if args.get("index") is not None else None)
            return {"closed": ok}
        if name == "emu_screenshot":
            if not self.engine.emulator:
                raise RuntimeError("Backend do emulador não inicializado.")
            return self.engine.emulator.screenshot(quality=int(args.get("quality", 82)))
        if name == "emu_tap":
            if not self.engine.emulator:
                raise RuntimeError("Backend do emulador não inicializado.")
            self.engine.emulator.tap(
                int(args.get("x", 0)),
                int(args.get("y", 0)),
                hold_ms=int(args.get("hold_ms", 60)),
            )
            return {"ok": True}
        if name == "emu_landscape":
            if not self.engine.emulator:
                raise RuntimeError("Backend do emulador não inicializado.")
            res = self.engine.emulator.ensure_landscape(
                width=int(args["width"]) if args.get("width") else None,
                height=int(args["height"]) if args.get("height") else None,
            )
            return res.to_dict()
        if name == "backend_set":
            mode = str(args.get("mode", "pc")).strip().lower()
            if mode == "emulator" and self.engine.emulator and not self.engine.emulator.connected:
                raise RuntimeError("Conecte o emulador antes de ativar esse modo.")
            snap = self.engine.set_backend_mode(mode)
            self.config.set("run.backend", mode)
            return snap
        if name == "backend_status":
            return {
                "mode": self.engine.backend_mode,
                "state": self.engine.snapshot(),
                "emulator": self.engine.emulator.status() if self.engine.emulator else None,
            }
        if name == "apk_info":
            dist_apk = self.paths.root_dir / "dist" / "DragonMacro.apk"
            proj_apk = self.paths.root_dir / "android-apk" / "DragonMacro.apk"
            target = dist_apk if dist_apk.exists() else proj_apk
            return {
                "exists": target.exists(),
                "path": str(target),
                "size_bytes": target.stat().st_size if target.exists() else 0,
                "package": "com.rededragon.dragonmacro",
            }
        if name == "apk_open_folder":
            dist_dir = self.paths.root_dir / "dist"
            dist_dir.mkdir(parents=True, exist_ok=True)
            if os.name == "nt" and not args.get("dry_run"):
                os.startfile(str(dist_dir))  # noqa: S606
            return {"path": str(dist_dir)}

        # --- Diagnostics ---
        if name == "diag_capture":
            hwnd = self.engine.get_active_hwnd()
            if not hwnd:
                raise RuntimeError("Nenhuma janela do Roblox encontrada.")
            img = self.engine.capture.capture_window(hwnd)
            if img is None:
                raise RuntimeError("Falha ao capturar janela do Roblox.")
            raw, fname = encode_screenshot(img)
            out_file = self.paths.screenshots_dir / f"diag_{int(time.time())}_{fname}"
            out_file.write_bytes(raw)
            mime = "image/jpeg" if fname.endswith(".jpg") else "image/png"
            b64 = base64.b64encode(raw).decode("ascii")
            return {
                "path": str(out_file),
                "width": int(img.shape[1]),
                "height": int(img.shape[0]),
                "data_url": f"data:{mime};base64,{b64}",
            }
        if name == "diag_ocr_test":
            hwnd = self.engine.get_active_hwnd()
            region = args.get("region")
            if not hwnd:
                return {"status": self.ocr.status(), "text": "", "boxes": []}
            img = self.engine.capture.capture_window(hwnd)
            if img is None:
                return {"status": self.ocr.status(), "text": "", "boxes": []}
            boxes = self.ocr.read_text(img, region=region)
            return {
                "status": self.ocr.status(),
                "text": " ".join(b.text for b in boxes),
                "boxes": [b.to_dict() for b in boxes],
            }
        if name == "diag_pattern_preview":
            gid = str(args.get("game_id") or self.config.get("active_game", "anime-adventures"))
            pname = str(args.get("pattern_name", ""))
            pats = self.engine._load_game_patterns(gid)
            if not pats:
                return {"available": [], "image": ""}
            if not pname or pname not in pats:
                pname = sorted(pats.keys())[0]
            png = render_pattern_preview_png(pats[pname])
            return {
                "available": sorted(pats.keys()),
                "pattern_name": pname,
                "text": pats[pname][:120],
                "image": "data:image/png;base64," + base64.b64encode(png).decode("ascii"),
            }
        if name == "diag_findtext_test":
            gid = str(args.get("game_id") or self.config.get("active_game", "anime-adventures"))
            pname = str(args.get("pattern_name", ""))
            pats = self.engine._load_game_patterns(gid)
            if pname not in pats:
                raise KeyError("Padrão FindText não encontrado.")
            hwnd = self.engine.get_active_hwnd()
            if not hwnd:
                raise RuntimeError("Nenhuma janela do Roblox aberta.")
            img = self.engine.capture.capture_window(hwnd)
            if img is None:
                raise RuntimeError("Não foi possível capturar a janela.")
            hits = find_pattern(img, pats[pname])
            return {"matches": [h.to_dict() for h in hits]}
        if name == "diag_cursor_read":
            if os.name != "nt":
                return {"x": 0, "y": 0}
            import ctypes
            from ctypes import wintypes

            pt = wintypes.POINT()
            ctypes.WinDLL("user32").GetCursorPos(ctypes.byref(pt))
            hwnd = self.engine.get_active_hwnd()
            cx, cy = pt.x, pt.y
            if hwnd:
                crect = self.windows.get_client_rect_screen(hwnd)
                if crect:
                    cx = pt.x - crect[0]
                    cy = pt.y - crect[1]
            return {"screen_x": pt.x, "screen_y": pt.y, "client_x": cx, "client_y": cy}

        raise ValueError(f"Comando desconhecido: {name}")

    def _handle_init(self) -> dict[str, Any]:
        gid = str(self.config.get("active_game", "anime-adventures"))
        return {
            "version": __version__,
            "settings": self.config.all(),
            "secrets": self.secrets.masked_summary(SECRET_KEYS),
            "background": self._background_info(),
            "state": self.engine.snapshot(),
            "dock": self._dock_state,
            "multi": self.dispatch("multi_status"),
            "accounts": self.dispatch("accounts_list"),
            "games": self.games.list_games(),
            "aa_meta": anime_adventures_metadata(self.paths.games_dir),
            "routes": self.engine.routes.list_routes(gid),
            "placements": self.engine.placements.list_profiles(gid),
            "build_orders": self.engine.build_orders.list_orders(gid),
            "setups": self.setups.list_setups(),
            "marketplace": self.dispatch("market_list", {"game_id": "all"}),
            "notifications": self.notifications.get_status(),
            "ocr": self.ocr.status(),
            "emulator": self.emulator.status() if self.emulator else None,
            "backend": self.engine.backend_mode,
        }

    def _background_info(self) -> dict[str, Any]:
        rel = str(self.config.get("ui.background.file", "")).strip()
        bg_cfg = self.config.get("ui.background", {})
        url = ""
        missing = False
        if rel:
            p = self.paths.backgrounds_dir / rel
            if p.exists():
                url = p.as_uri()
            else:
                missing = True
        return {
            "name": rel,
            "url": url,
            "missing": missing,
            "dim": bg_cfg.get("dim", 55),
            "blur": bg_cfg.get("blur", 0),
            "panel": bg_cfg.get("card_opacity", 86),
        }

    def _handle_pick_background(self, file_path: str = "") -> dict[str, Any] | None:
        src_path = Path(file_path) if file_path else None
        if src_path is None:
            from PySide6.QtWidgets import QFileDialog

            chosen, _ = QFileDialog.getOpenFileName(
                None,
                "Escolher imagem ou GIF de fundo",
                str(self.paths.root_dir),
                "Imagens (*.png *.jpg *.jpeg *.webp *.gif)",
            )
            if not chosen:
                return None
            src_path = Path(chosen)
        if not src_path.exists():
            raise FileNotFoundError("Arquivo de imagem não encontrado.")
        dest = self.paths.backgrounds_dir / src_path.name
        if src_path.resolve() != dest.resolve():
            shutil.copy2(src_path, dest)
        self.config.set("ui.background.file", dest.name)
        return self._background_info()

    @staticmethod
    def _handle_copy(text: str) -> dict[str, Any]:
        try:
            from PySide6.QtWidgets import QApplication

            cb = QApplication.clipboard()
            if cb:
                cb.setText(text)
        except Exception:
            pass
        return {"copied": True}

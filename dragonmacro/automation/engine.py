"""Core MacroEngine managing multi-instance state machine, vision loop, routes, build orders, and notifications."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime
import json
import os
from pathlib import Path
import threading
import time
from typing import Any, Callable

from dragonmacro.automation.build_order import BuildOrderStore, execute_build_order
from dragonmacro.automation.input_win32 import Win32InputController
from dragonmacro.automation.placement import PlacementStore
from dragonmacro.automation.recorder import RouteRecorder, RouteRepository, play_route
from dragonmacro.automation.watchdog import WatchdogMonitor
from dragonmacro.emulator.backend import EMULATOR_HWND, EmulatorBackend
from dragonmacro.games.registry import GameRegistry
from dragonmacro.multi_roblox.launcher import launch_instance
from dragonmacro.multi_roblox.windows import RobloxWindowManager
from dragonmacro.notifications.hub import NotificationHub
from dragonmacro.notifications.models import NotificationEvent
from dragonmacro.storage.config import ConfigStore
from dragonmacro.vision.capture import ScreenCapture, encode_screenshot
from dragonmacro.vision.findtext import find_pattern
from dragonmacro.vision.ocr import OcrEngine


@dataclass(slots=True)
class SessionStats:
    wins: int = 0
    losses: int = 0
    runs: int = 0
    runtime_s: int = 0
    gems_total: int = 0
    last_result: str = ""
    drops: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        decided = self.wins + self.losses
        data["win_rate"] = round((self.wins / decided) * 100) if decided > 0 else 0
        if self.gems_total > 0 and self.runtime_s >= 30:
            data["gems_per_hour"] = round(self.gems_total / (self.runtime_s / 3600.0))
        else:
            data["gems_per_hour"] = None
        return data


class MacroEngine:
    """Thread-safe macro engine coordinating input, vision, routes, build orders, watchdog & notifications."""

    def __init__(
        self,
        *,
        config: ConfigStore,
        games_dir: Path,
        game_registry: GameRegistry,
        window_mgr: RobloxWindowManager,
        notifications: NotificationHub,
        capture: ScreenCapture | None = None,
        ocr: OcrEngine | None = None,
        input_ctrl: Win32InputController | None = None,
        emulator: EmulatorBackend | None = None,
        on_event: Callable[[str, Any], None] | None = None,
    ) -> None:
        self.config = config
        self.games_dir = Path(games_dir)
        self.games = game_registry
        self.windows = window_mgr
        self.notifications = notifications
        self.capture = capture or ScreenCapture()
        self.ocr = ocr or OcrEngine()
        self._pc_capture = self.capture
        self._pc_input = input_ctrl or Win32InputController(
            dry_run=False,
            require_foreground=bool(config.get("window.require_foreground", True)),
        )
        self.input = self._pc_input
        self._sync_input_settings()
        self.emulator = emulator
        self._backend_mode = "pc"
        self._emu_unlock_warned = False
        self.routes = RouteRepository(self.games_dir)
        self.placements = PlacementStore(self.games_dir)
        self.build_orders = BuildOrderStore(self.games_dir)
        self.recorder = RouteRecorder()
        self.on_event = on_event

        self._lock = threading.RLock()
        self._stop_event = threading.Event()
        self._pause_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._running = False
        self._paused = False
        self._active_hwnd: int | None = None
        self._state = "idle"
        self._action_text = "Aguardando"
        self._started_ts = 0.0
        self._last_summary_ts = 0.0
        self.stats = SessionStats()
        self._logs: list[dict[str, str]] = []
        self._watchdog = WatchdogMonitor(
            stuck_minutes=float(config.get("watchdog.minutes", 15)),
            max_restarts=int(config.get("watchdog.max_restarts", 2)),
        )

    def _emit(self, kind: str, payload: Any) -> None:
        if self.on_event:
            try:
                self.on_event(kind, payload)
            except Exception:
                pass

    def log(self, level: str, message: str) -> None:
        ts = datetime.now().strftime("%H:%M:%S")
        entry = {"ts": ts, "level": level, "message": message}
        with self._lock:
            self._logs.append(entry)
            if len(self._logs) > 250:
                self._logs = self._logs[-250:]
        self._emit("log", entry)

    def set_active_hwnd(self, hwnd: int | None) -> None:
        with self._lock:
            self._active_hwnd = int(hwnd) if hwnd else None

    # ------------------------------------------------------------------
    # Backend switching: native PC windows vs Android emulator over ADB
    # ------------------------------------------------------------------
    @property
    def backend_mode(self) -> str:
        """`"pc"` for native Roblox windows, `"emulator"` for the ADB backend."""
        return self._backend_mode

    def set_backend_mode(self, mode: str) -> dict[str, Any]:
        """Swap capture/input collaborators between the PC and emulator backends."""
        clean = str(mode).strip().lower()
        if clean not in ("pc", "emulator"):
            raise ValueError("Modo inválido: use 'pc' ou 'emulator'.")
        with self._lock:
            if self._running:
                raise RuntimeError("Pare o macro antes de trocar o modo de execução.")
            if clean == "emulator":
                if self.emulator is None:
                    raise RuntimeError("Backend do emulador não inicializado.")
                self.capture = self.emulator.capture
                self.input = self.emulator.input
                self._active_hwnd = EMULATOR_HWND
            else:
                self.capture = self._pc_capture
                self.input = self._pc_input
                self._active_hwnd = None
            self._backend_mode = clean
            self.config.set("run.backend", clean)
        self.log("ok", "Backend: " + ("Emulador (ADB)" if clean == "emulator" else "Roblox PC"))
        return self.snapshot()

    def _window_alive(self, hwnd: int | None) -> bool:
        """True when the current target still exists for the active backend."""
        if self._backend_mode == "emulator":
            return bool(self.emulator and self.emulator.is_alive())
        return bool(hwnd) and self.windows.is_valid_window(int(hwnd))

    def get_active_hwnd(self) -> int | None:
        with self._lock:
            if self._backend_mode == "emulator":
                return EMULATOR_HWND if (self.emulator and self.emulator.connected) else None
            if self._active_hwnd and self.windows.is_valid_window(self._active_hwnd):
                return self._active_hwnd
            docked = self.windows.get_docked_hwnd()
            if docked and self.windows.is_valid_window(docked):
                self._active_hwnd = docked
                return self._active_hwnd
            instances = self.windows.list_instances(own_pid=os.getpid())
            if instances:
                self._active_hwnd = instances[0].hwnd
                return self._active_hwnd
            return None

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            if self._running and self._started_ts > 0:
                self.stats.runtime_s = int(max(0, time.monotonic() - self._started_ts))
            return {
                "running": self._running,
                "paused": self._paused,
                "state": self._state,
                "action": self._action_text,
                "backend": self._backend_mode,
                "active_hwnd": self._active_hwnd,
                "active_game": self.config.get("active_game", "anime-adventures"),
                "stats": self.stats.to_dict(),
                "logs": list(self._logs[-60:]),
                "recording": self.recorder.is_recording,
            }

    def reset_stats(self) -> dict[str, Any]:
        with self._lock:
            self.stats = SessionStats()
            if self._running:
                self._started_ts = time.monotonic()
            snap = self.snapshot()
        self._emit("stats", snap["stats"])
        return snap

    def _set_action(self, state: str, text: str) -> None:
        with self._lock:
            self._state = state
            self._action_text = text
        if self._backend_mode == "pc" and self._active_hwnd:
            self.windows.set_macro_state(self._active_hwnd, state)
        self._emit("tick", self.snapshot())

    def _sync_input_settings(self) -> None:
        if hasattr(self._pc_input, "require_foreground"):
            self._pc_input.require_foreground = bool(self.config.get("window.require_foreground", True))
        if hasattr(self._pc_input, "discreet_mode"):
            self._pc_input.discreet_mode = bool(self.config.get("window.discreet_mode", False))
        if hasattr(self._pc_input, "restore_cursor"):
            self._pc_input.restore_cursor = bool(self.config.get("window.restore_cursor", True))
        if hasattr(self._pc_input, "pause_on_user_mouse_s"):
            self._pc_input.pause_on_user_mouse_s = float(self.config.get("window.pause_on_user_mouse_s", 2.0) or 0.0)

    def start(self, hwnd: int | None = None) -> dict[str, Any]:
        with self._lock:
            if self._running:
                return self.snapshot()
            if self._backend_mode == "emulator":
                if not (self.emulator and self.emulator.connected):
                    raise RuntimeError(
                        "Emulador não conectado. Conecte a instância do MuMu antes de iniciar."
                    )
                target_hwnd = EMULATOR_HWND
            else:
                target_hwnd = hwnd or self.get_active_hwnd()
                if not target_hwnd:
                    raise RuntimeError(
                        "Nenhuma janela do Roblox encontrada. Abra o Roblox antes de iniciar."
                    )
            self._active_hwnd = int(target_hwnd)
            self._stop_event.clear()
            self._pause_event.clear()
            self._running = True
            self._paused = False
            self._started_ts = time.monotonic()
            self._last_summary_ts = time.monotonic()
            self._watchdog.stuck_minutes = float(self.config.get("watchdog.minutes", 15))
            self._watchdog.mark_progress()
            if self._backend_mode == "pc":
                self._sync_input_settings()

        if self._backend_mode == "emulator":
            self.log("ok", "Macro iniciado no emulador (backend ADB).")
        else:
            self.log("ok", f"Macro iniciado na janela HWND {target_hwnd}.")
        self._set_action("lobby", "Analisando janela do jogo")
        self._thread = threading.Thread(
            target=self._run_loop,
            name="DragonMacroLoop",
            daemon=True,
        )
        self._thread.start()
        return self.snapshot()

    def pause(self, reason: str = "Macro pausado — livre para jogar manualmente.") -> dict[str, Any]:
        """Explicitly pause the macro and release any held inputs so the player can play freely."""
        with self._lock:
            if self._running and not self._paused:
                self._paused = True
                self._pause_event.set()
                if hasattr(self.input, "release_all"):
                    try:
                        self.input.release_all()
                    except Exception:
                        pass
                self._state = "paused"
                self._action_text = "Pausado (Livre p/ jogar)"
                self.log("warn", reason)
            snap = self.snapshot()
        self._emit("tick", snap)
        return snap

    def resume(self) -> dict[str, Any]:
        """Explicitly resume a paused macro."""
        with self._lock:
            if self._running and self._paused:
                self._paused = False
                self._pause_event.clear()
                self._state = "running"
                self._action_text = "Retomando execução"
                self.log("ok", "Macro retomado.")
            snap = self.snapshot()
        self._emit("tick", snap)
        return snap

    def toggle_pause(self) -> dict[str, Any]:
        with self._lock:
            if not self._running:
                return self.snapshot()
            is_paused = self._paused
        if not is_paused:
            return self.pause("Macro pausado pelo usuário.")
        return self.resume()

    def stop(self, reason: str = "Parado pelo usuário") -> dict[str, Any]:
        with self._lock:
            was_running = self._running
            self._stop_event.set()
            self._pause_event.clear()
            self._running = False
            self._paused = False
            if self._active_hwnd:
                self.windows.set_macro_state(self._active_hwnd, "idle")
            self._state = "idle"
            self._action_text = reason
            snap = self.snapshot()
        if was_running:
            self.log("info", f"Macro finalizado: {reason}")
            self._notify_event("stopped", "Macro Finalizado", reason, capture_hwnd=self._active_hwnd)
        self._emit("tick", snap)
        return snap

    def _load_game_patterns(self, game_id: str) -> dict[str, str]:
        pfile = self.games_dir / game_id / "patterns.json"
        if not pfile.exists():
            return {}
        try:
            raw = json.loads(pfile.read_text(encoding="utf-8"))
            pats = raw.get("patterns", {}) if isinstance(raw, dict) else {}
            out: dict[str, str] = {}
            for k, v in pats.items():
                txt = v.get("text", "") if isinstance(v, dict) else str(v)
                if txt.startswith("|<"):
                    out[str(k)] = txt
            return out
        except Exception:
            return {}

    def _notify_event(
        self,
        kind: str,
        title: str,
        message: str,
        *,
        capture_hwnd: int | None = None,
        drops: list[str] | None = None,
    ) -> None:
        game_id = str(self.config.get("active_game", "anime-adventures"))
        gdef = self.games.get_game(game_id)
        game_name = gdef.name if gdef else game_id
        shot_bytes: bytes | None = None
        shot_name = "screenshot.png"
        if capture_hwnd and self.config.get("notifications.attach_screenshot", True):
            try:
                img = self.capture.capture_window(capture_hwnd)
                if img is not None:
                    shot_bytes, shot_name = encode_screenshot(img)
            except Exception:
                shot_bytes = None

        acc_label = ""
        if capture_hwnd:
            for inst in self.windows.list_instances():
                if inst.hwnd == capture_hwnd:
                    acc_label = inst.account_label
                    break

        evt = NotificationEvent(
            kind=kind,
            title=title,
            message=message,
            fields=[
                ("Jogo", game_name),
                ("Modo", str(self.config.get("run.mode", "dungeon"))),
                ("Conta", acc_label or "Padrão"),
                ("Vitórias / Derrotas", f"{self.stats.wins} / {self.stats.losses}"),
                ("Partidas", str(self.stats.runs)),
            ],
            game_name=game_name,
            account_label=acc_label,
            drops=drops or [],
            screenshot_bytes=shot_bytes,
            screenshot_name=shot_name,
        )
        self.notifications.emit_async(evt, stats=self.stats.to_dict())

    def ordered_unit_slots(self) -> list[dict[str, Any]]:
        """Return enabled unit slots sorted by placement order."""
        slots = [s for s in list(self.config.get("units.slots", [])) if isinstance(s, dict) and s.get("enabled")]
        slots.sort(key=lambda s: (int(s.get("place_order", s.get("slot", 99))), int(s.get("slot", 99))))
        return slots

    def upgrade_priority_slots(self) -> list[dict[str, Any]]:
        """Return enabled unit slots sorted by immediate upgrade flag and priority."""
        slots = [s for s in list(self.config.get("units.slots", [])) if isinstance(s, dict) and s.get("enabled")]
        if self.config.get("units.priority_upgrade", True):
            slots.sort(
                key=lambda s: (
                    0 if s.get("upgrade_immediately") else 1,
                    int(s.get("priority", s.get("slot", 99))),
                    int(s.get("slot", 99)),
                )
            )
        return slots

    def _advance_queue_after_run(self) -> None:
        if not self.config.get("run.queue_enabled", False):
            return
        items = list(self.config.get("run.queue_items", []) or [])
        if not items:
            return
        idx = next((i for i, it in enumerate(items) if isinstance(it, dict) and int(it.get("completed", 0)) < max(1, int(it.get("runs", 1)))), -1)
        if idx < 0:
            return
        items[idx] = dict(items[idx])
        items[idx]["completed"] = int(items[idx].get("completed", 0)) + 1
        target_runs = max(1, int(items[idx].get("runs", 1)))
        if items[idx]["completed"] >= target_runs:
            nxt_idx = idx + 1
            if nxt_idx < len(items):
                nxt = items[nxt_idx]
                if nxt.get("mode"):
                    self.config.set("run.mode", str(nxt["mode"]), persist=False)
                if nxt.get("map_name"):
                    self.config.set("run.story_map", str(nxt["map_name"]), persist=False)
                self.log("info", f"Fila avançou para etapa {nxt_idx + 1}: {nxt.get('mode', '')} / {nxt.get('map_name', '')}.")
            else:
                self.log("ok", "Fila de execução concluída.")
        self.config.set("run.queue_items", items)

    def record_stage_result(self, *, win: bool, map_name: str = "", drops: list[str] | None = None) -> None:
        with self._lock:
            self.stats.runs += 1
            if win:
                self.stats.wins += 1
                self.stats.last_result = f"Vitória em {map_name or 'fase'}"
            else:
                self.stats.losses += 1
                self.stats.last_result = f"Derrota em {map_name or 'fase'}"
            if drops:
                self.stats.drops.extend(drops)
            self._watchdog.mark_progress()
        kind = "win" if win else "loss"
        label = "Vitória" if win else "Derrota"
        self.log("ok" if win else "warn", f"{label} registrada ({map_name or 'fase'}).")
        self._advance_queue_after_run()
        self._notify_event(
            kind,
            f"DragonMacro • {label}",
            self.stats.last_result,
            capture_hwnd=self._active_hwnd,
            drops=drops,
        )
        if drops:
            self._notify_event(
                "rare_drop",
                "DragonMacro • Drop Raro!",
                "Itens detectados: " + ", ".join(drops),
                capture_hwnd=self._active_hwnd,
                drops=drops,
            )

    def _rejoin(self) -> None:
        """Relaunch Roblox through whichever backend is active."""
        if self._backend_mode == "emulator":
            if self.emulator is not None:
                try:
                    self.emulator.close_roblox()
                except Exception:
                    pass
                self.emulator.launch_roblox()
                try:
                    self.emulator.active.wait_for_roblox(timeout_s=45.0)  # type: ignore[union-attr]
                except Exception:
                    pass
            return
        gdef = self.games.get_game(str(self.config.get("active_game", "anime-adventures")))
        launch_instance(
            place_id=gdef.place_id if gdef else "8304191830",
            private_server_link=str(self.config.get("multi_roblox.last_private_server", "")),
            dry_run=self.input.dry_run,
        )

    def _run_loop(self) -> None:
        from dragonmacro.games.aa_automation import AnimeAdventuresController

        game_id = str(self.config.get("active_game", "anime-adventures"))
        patterns = self._load_game_patterns(game_id)
        aa_ctrl = AnimeAdventuresController() if game_id == "anime-adventures" else None
        capture_warned = False
        route_executed = False
        bo_executed = False

        try:
            while not self._stop_event.is_set():
                while self._pause_event.is_set():
                    if self._stop_event.is_set():
                        return
                    time.sleep(0.15)

                hwnd = self._active_hwnd
                if not self._window_alive(hwnd):
                    target = "Emulador" if self._backend_mode == "emulator" else "Janela do Roblox"
                    self.log("err", f"{target} desconectado ou perdido.")
                    self._notify_event("disconnect", "Roblox Desconectado", f"{target} não foi mais localizado.")
                    break

                # An emulator can stay "connected" while showing a secure keyguard or a
                # blank framebuffer; capturing that would feed black frames to the vision
                # stack and the macro would silently idle. Surface it and try to unlock.
                if self._backend_mode == "emulator" and self.emulator is not None:
                    try:
                        lock = self.emulator.lock_state()
                    except Exception:
                        lock = {}
                    if lock.get("secure"):
                        if not self._emu_unlock_warned:
                            self.log(
                                "warn",
                                f"Emulador bloqueado ({lock.get('reason') or 'tela preta'}). "
                                "Tentando desbloquear...",
                            )
                            self._emu_unlock_warned = True
                        if not self.emulator.ensure_unlocked():
                            self.log(
                                "err",
                                "Não foi possível desbloquear o emulador. "
                                "Desbloqueie a instância no MuMu (PIN/pattern) e inicie de novo.",
                            )
                            self._notify_event(
                                "disconnect",
                                "Emulador Bloqueado",
                                "O emulador está bloqueado por PIN/pattern. Desbloqueie no MuMu para o macro continuar.",
                            )
                            break
                        self.log("ok", "Emulador desbloqueado, retomando.")
                        self._emu_unlock_warned = False
                        time.sleep(0.8)
                        continue
                    elif self._emu_unlock_warned:
                        self._emu_unlock_warned = False

                # Periodic check-in summary
                summary_min = int(self.config.get("notifications.summary_min", 0) or 0)
                if summary_min > 0 and (time.monotonic() - self._last_summary_ts) >= summary_min * 60:
                    self._last_summary_ts = time.monotonic()
                    self._notify_event(
                        "summary",
                        "DragonMacro • Resumo Periódico",
                        f"Tempo ativo: {self.stats.runtime_s}s",
                        capture_hwnd=hwnd,
                    )

                # Watchdog check
                if self.config.get("watchdog.enabled", True) and self._watchdog.should_notify_stuck():
                    self.log("warn", "Watchdog: nenhuma fase concluída dentro do limite.")
                    self._notify_event(
                        "stuck",
                        "DragonMacro • Watchdog (Macro Travado)",
                        "Nenhuma atividade de fase detectada dentro do tempo configurado.",
                        capture_hwnd=hwnd,
                    )
                    if self.config.get("watchdog.restart_on_stuck", False):
                        reg = self._watchdog.register_restart()
                        if reg["allowed"]:
                            self.log("warn", f"Tentando Auto-Rejoin ({reg['consecutive_restarts']})...")
                            self._rejoin()
                            time.sleep(2.0)

                frame = self.capture.capture_window(hwnd)
                if aa_ctrl is not None:
                    if frame is None:
                        if not capture_warned:
                            capture_warned = True
                            self.log("warn", "Aguardando captura válida da janela do Roblox...")
                        self._set_action("lobby", "Aguardando imagem do Roblox")
                        if not self.input.sleep_ms(800, self._stop_event, self._pause_event):
                            break
                        continue
                    capture_warned = False
                    outcome = aa_ctrl.step(self, hwnd, frame, patterns)
                    if outcome == "stop":
                        break
                    continue

                if frame is not None and patterns:
                    if "disconnect" in patterns and find_pattern(frame, patterns["disconnect"], err1=0.1, err0=0.1):
                        self.log("err", "Desconexão detectada na tela do Roblox.")
                        self._notify_event(
                            "disconnect",
                            "DragonMacro • Desconectado",
                            "Tela de desconexão detectada no Roblox.",
                            capture_hwnd=hwnd,
                        )
                        if self.config.get("watchdog.rejoin_enabled", True):
                            self._rejoin()
                        if not self.input.sleep_ms(6000, self._stop_event, self._pause_event):
                            break
                        continue

                    win_hit = ("victorytext" in patterns and find_pattern(frame, patterns["victorytext"], err1=0.1, err0=0.1)) or (
                        "victorytext2" in patterns and find_pattern(frame, patterns["victorytext2"], err1=0.1, err0=0.1)
                    )
                    loss_hit = ("defeattext" in patterns and find_pattern(frame, patterns["defeattext"], err1=0.1, err0=0.1)) or (
                        "defeattext2" in patterns and find_pattern(frame, patterns["defeattext2"], err1=0.1, err0=0.1)
                    )
                    if win_hit or loss_hit:
                        map_name = str(self.config.get("run.story_map", "Mapa"))
                        self.record_stage_result(win=bool(win_hit), map_name=map_name)
                        route_executed = False
                        bo_executed = False
                        if not win_hit and self.config.get("run.stop_after_defeat", False):
                            break
                        if "replay" in patterns:
                            m_rep = find_pattern(frame, patterns["replay"], err1=0.1, err0=0.1)
                            if m_rep:
                                self.input.click_client(hwnd, m_rep[0].center_x, m_rep[0].center_y)
                        if not self.input.sleep_ms(2500, self._stop_event, self._pause_event):
                            break
                        continue

                # Execute selected route once per stage cycle if configured
                if not route_executed:
                    map_name = str(self.config.get("run.story_map", "Planet Greenie"))
                    route_data = self.routes.load_route(game_id, map_name)
                    rsteps = route_data.get("steps") or []
                    if rsteps:
                        self._set_action("movement", f"Executando rota: {map_name}")
                        play_route(rsteps, self.input, hwnd, stop_event=self._stop_event, pause_event=self._pause_event)
                    route_executed = True

                # Execute Build Order / Placement once per cycle if configured
                if not bo_executed:
                    bo_names = self.build_orders.list_orders(game_id)
                    if bo_names:
                        bo_name = bo_names[0]
                        bo_steps = self.build_orders.load_order(game_id, bo_name)
                        prof_names = self.placements.list_profiles(game_id)
                        spots = self.placements.load_profile(game_id, prof_names[0]) if prof_names else []
                        if bo_steps:
                            self._set_action("placing", f"Executando Build Order: {bo_name}")
                            execute_build_order(
                                bo_steps,
                                spots=spots,
                                input_ctrl=self.input,
                                hwnd=hwnd,
                                stop_event=self._stop_event,
                                pause_event=self._pause_event,
                            )
                    bo_executed = True

                self._set_action("running", "Monitorando partida e eventos")
                if not self.input.sleep_ms(1200, self._stop_event, self._pause_event):
                    break
        finally:
            with self._lock:
                self._running = False
                self._paused = False
                if self._state != "idle":
                    self._state = "idle"
                    self._action_text = "Pronto"
            self._emit("tick", self.snapshot())

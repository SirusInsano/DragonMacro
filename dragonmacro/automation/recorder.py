"""Route & click recorder, compactor, validator, playback engine, and per-game repository."""

from __future__ import annotations

import json
from pathlib import Path
import threading
import time
from typing import Any, Callable

from dragonmacro.automation.input_win32 import Win32InputController
from dragonmacro.multi_roblox.windows import RobloxWindowManager
from dragonmacro.storage.config import atomic_write_json

ALLOWED_STEP_TYPES = {
    "key_down",
    "key_up",
    "tap",
    "wait",
    "click",
    "mouse_move",
    "scroll",
}


def validate_step(step: dict[str, Any]) -> tuple[bool, str]:
    if not isinstance(step, dict):
        return False, "Passo inválido (esperado objeto JSON)."
    stype = str(step.get("type", "")).strip()
    if stype not in ALLOWED_STEP_TYPES:
        return False, f"Tipo de passo desconhecido: {stype}"
    if stype in ("key_down", "key_up", "tap"):
        key = str(step.get("key", "")).strip()
        if not key or len(key) > 20:
            return False, f"Tecla inválida para {stype}."
    elif stype == "wait":
        ms = step.get("ms")
        if not isinstance(ms, (int, float)) or ms < 0 or ms > 300_000:
            return False, "Tempo de espera (ms) deve ficar entre 0 e 300000."
    elif stype in ("click", "mouse_move", "scroll"):
        x, y = step.get("x"), step.get("y")
        if not isinstance(x, (int, float)) or not isinstance(y, (int, float)):
            return False, f"Coordenadas x/y inválidas em {stype}."
    return True, ""


def compact_steps(steps: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Normalize coordinates, drop zero waits, and merge consecutive waits."""
    cleaned: list[dict[str, Any]] = []
    for raw in steps:
        if not isinstance(raw, dict):
            continue
        ok, _err = validate_step(raw)
        if not ok:
            continue
        item = dict(raw)
        stype = item["type"]
        if stype == "wait":
            ms = int(round(float(item["ms"])))
            if ms <= 0:
                continue
            if cleaned and cleaned[-1]["type"] == "wait":
                cleaned[-1]["ms"] = min(300_000, int(cleaned[-1]["ms"]) + ms)
                continue
            item["ms"] = ms
        elif stype in ("click", "mouse_move", "scroll"):
            item["x"] = max(0, min(800, int(round(float(item["x"])))))
            item["y"] = max(0, min(599, int(round(float(item["y"])))))
        cleaned.append(item)
    return cleaned


def play_route(
    steps: list[dict[str, Any]],
    input_ctrl: Win32InputController,
    hwnd: int | None = None,
    *,
    stop_event: threading.Event | None = None,
    pause_event: threading.Event | None = None,
) -> bool:
    """Replay a declarative route; releases held keys cleanly even if stopped."""
    held_keys: set[str] = set()
    try:
        for step in steps:
            if stop_event and stop_event.is_set():
                return False
            while pause_event and pause_event.is_set():
                if stop_event and stop_event.is_set():
                    return False
                time.sleep(0.05)

            stype = step.get("type")
            if stype == "key_down":
                key = str(step["key"])
                held_keys.add(key)
                input_ctrl.key_down(key, hwnd=hwnd)
            elif stype == "key_up":
                key = str(step["key"])
                held_keys.discard(key)
                input_ctrl.key_up(key, hwnd=hwnd)
            elif stype == "tap":
                key = str(step["key"])
                hold_ms = int(step.get("ms", 45))
                input_ctrl.tap_key(key, hold_ms=hold_ms, hwnd=hwnd)
            elif stype == "wait":
                ms = int(step.get("ms", 0))
                if not input_ctrl.dry_run:
                    if not input_ctrl.sleep_ms(ms, stop_event=stop_event, pause_event=pause_event):
                        return False
                else:
                    input_ctrl._record("wait", ms=ms)
            elif stype == "mouse_move":
                input_ctrl.move_to_client(hwnd, int(step["x"]), int(step["y"]))
            elif stype == "click":
                input_ctrl.click_client(
                    hwnd,
                    int(step["x"]),
                    int(step["y"]),
                    button=str(step.get("button", "left")),
                    clicks=int(step.get("clicks", 1)),
                )
            elif stype == "scroll":
                input_ctrl.scroll_client(
                    hwnd,
                    int(step["x"]),
                    int(step["y"]),
                    delta=int(step.get("delta", 0)),
                )
        return True
    finally:
        for k in list(held_keys):
            try:
                input_ctrl.key_up(k, hwnd=hwnd)
            except Exception:
                pass


class RouteRecorder:
    """Live keyboard + optional mouse recorder relative to a Roblox window."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._recording = False
        self._steps: list[dict[str, Any]] = []
        self._held: set[str] = set()
        self._last_ts: float = 0.0
        self._hwnd: int | None = None
        self._record_clicks: bool = False
        self._kb_listener: Any = None
        self._ms_listener: Any = None
        self._on_finish: Callable[[list[dict[str, Any]]], None] | None = None

    @property
    def is_recording(self) -> bool:
        with self._lock:
            return self._recording

    def start(
        self,
        hwnd: int | None = None,
        *,
        record_clicks: bool = False,
        stop_hotkey: str = "g",
        on_finish: Callable[[list[dict[str, Any]]], None] | None = None,
    ) -> None:
        from pynput import keyboard, mouse

        with self._lock:
            if self._recording:
                raise RuntimeError("Já existe uma gravação em andamento.")
            self._recording = True
            self._steps = []
            self._held = set()
            self._last_ts = time.monotonic()
            self._hwnd = hwnd
            self._record_clicks = record_clicks
            self._on_finish = on_finish

        stop_lower = stop_hotkey.lower()

        def add_wait() -> None:
            now = time.monotonic()
            delta_ms = int(round((now - self._last_ts) * 1000))
            self._last_ts = now
            if delta_ms >= 15:
                self._steps.append({"type": "wait", "ms": delta_ms})

        def key_name(key_obj: Any) -> str:
            if hasattr(key_obj, "char") and key_obj.char:
                return str(key_obj.char).lower()
            name = getattr(key_obj, "name", None)
            return str(name).lower() if name else ""

        def on_press(key_obj: Any) -> bool | None:
            k = key_name(key_obj)
            if not k:
                return None
            if k == stop_lower or k == "esc":
                self.stop()
                return False
            with self._lock:
                if not self._recording or k in self._held:
                    return None
                add_wait()
                self._held.add(k)
                self._steps.append({"type": "key_down", "key": k})
            return None

        def on_release(key_obj: Any) -> None:
            k = key_name(key_obj)
            if not k:
                return
            with self._lock:
                if not self._recording or k not in self._held:
                    return
                add_wait()
                self._held.discard(k)
                self._steps.append({"type": "key_up", "key": k})

        def on_click(x: int, y: int, button: Any, pressed: bool) -> None:
            if not pressed or not self._record_clicks:
                return
            cx, cy = int(x), int(y)
            if self._hwnd:
                crect = RobloxWindowManager.get_client_rect_screen(self._hwnd)
                if crect:
                    if not (
                        crect[0] <= x <= crect[0] + crect[2]
                        and crect[1] <= y <= crect[1] + crect[3]
                    ):
                        return
                    cx = int(x - crect[0])
                    cy = int(y - crect[1])
            btn = getattr(button, "name", "left")
            with self._lock:
                if not self._recording:
                    return
                add_wait()
                self._steps.append({"type": "click", "x": cx, "y": cy, "button": btn, "clicks": 1})

        self._kb_listener = keyboard.Listener(on_press=on_press, on_release=on_release)
        self._kb_listener.start()
        if record_clicks:
            self._ms_listener = mouse.Listener(on_click=on_click)
            self._ms_listener.start()

    def stop(self) -> list[dict[str, Any]]:
        with self._lock:
            was = self._recording
            self._recording = False
            kb = self._kb_listener
            ms = self._ms_listener
            self._kb_listener = None
            self._ms_listener = None
            for k in list(self._held):
                self._steps.append({"type": "key_up", "key": k})
            self._held.clear()
            result = compact_steps(self._steps)
            cb = self._on_finish
            self._on_finish = None

        if kb:
            try:
                kb.stop()
            except Exception:
                pass
        if ms:
            try:
                ms.stop()
            except Exception:
                pass
        if was and cb:
            try:
                cb(result)
            except Exception:
                pass
        return result


class RouteRepository:
    """Stores per-game declarative movement routes under `data/games/<game_id>/routes/`."""

    def __init__(self, games_dir: Path) -> None:
        self.games_dir = Path(games_dir)

    def _routes_dir(self, game_id: str) -> Path:
        return self.games_dir / game_id / "routes"

    @staticmethod
    def _safe_name(name: str) -> str:
        clean = "".join(c for c in name.strip() if c not in '<>:"/\\|?*')
        if not clean:
            raise ValueError("Nome de rota inválido.")
        return clean

    def list_routes(self, game_id: str) -> list[str]:
        rdir = self._routes_dir(game_id)
        if not rdir.exists():
            return []
        return sorted(p.stem for p in rdir.glob("*.json"))

    def load_route(self, game_id: str, map_name: str) -> dict[str, Any]:
        safe = self._safe_name(map_name)
        path = self._routes_dir(game_id) / f"{safe}.json"
        if not path.exists():
            return {"map": safe, "game_id": game_id, "steps": [], "notes": []}
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            return {"map": safe, "game_id": game_id, "steps": [], "notes": []}
        data.setdefault("map", safe)
        data.setdefault("steps", [])
        return data

    def save_route(self, game_id: str, map_name: str, steps: list[dict[str, Any]], source: str = "DragonMacro") -> dict[str, Any]:
        safe = self._safe_name(map_name)
        compacted = compact_steps(steps)
        payload = {
            "map": safe,
            "game_id": game_id,
            "source": source,
            "steps": compacted,
        }
        path = self._routes_dir(game_id) / f"{safe}.json"
        atomic_write_json(path, payload)
        return payload

    def delete_route(self, game_id: str, map_name: str) -> bool:
        safe = self._safe_name(map_name)
        path = self._routes_dir(game_id) / f"{safe}.json"
        if path.exists():
            path.unlink()
            return True
        return False

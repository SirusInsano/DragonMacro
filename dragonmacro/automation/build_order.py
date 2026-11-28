"""Declarative Build Order schema, PT-BR describer, validator, executor, and store."""

from __future__ import annotations

import json
from pathlib import Path
import threading
from typing import Any

from dragonmacro.automation.input_win32 import Win32InputController
from dragonmacro.storage.config import atomic_write_json

BUILD_ACTION_TYPES = (
    "place",
    "upgrade",
    "upgrade_all",
    "sell",
    "ability",
    "wait",
    "wait_wave",
    "key",
    "click",
)


def validate_build_action(action: dict[str, Any]) -> tuple[bool, str]:
    if not isinstance(action, dict):
        return False, "Ação inválida."
    atype = str(action.get("type", "")).strip()
    if atype not in BUILD_ACTION_TYPES:
        return False, f"Tipo de ação não suportado: {atype}"

    if atype in ("place", "upgrade", "upgrade_all", "sell", "ability"):
        slot = action.get("slot", 1)
        if not isinstance(slot, int) or not (1 <= slot <= 6):
            return False, f"Slot deve ser um inteiro de 1 a 6 (em {atype})."
    if atype == "wait":
        ms = action.get("ms", 0)
        if not isinstance(ms, (int, float)) or ms < 0 or ms > 300_000:
            return False, "Tempo de espera inválido (0-300000 ms)."
    if atype == "wait_wave":
        wave = action.get("wave", 1)
        if not isinstance(wave, int) or not (1 <= wave <= 500):
            return False, "Wave inválida."
    if atype == "key":
        key = str(action.get("key", "")).strip()
        if not key or len(key) > 20:
            return False, "Tecla inválida."
    if atype == "click":
        x, y = action.get("x"), action.get("y")
        if not isinstance(x, (int, float)) or not isinstance(y, (int, float)):
            return False, "Coordenadas x/y inválidas para click."
    return True, ""


def validate_build_order(steps: list[dict[str, Any]]) -> tuple[bool, list[str]]:
    if not isinstance(steps, list):
        return False, ["Build order deve ser uma lista."]
    errors: list[str] = []
    for idx, step in enumerate(steps):
        ok, msg = validate_build_action(step)
        if not ok:
            errors.append(f"Passo {idx + 1}: {msg}")
    return len(errors) == 0, errors


def describe_build_action(action: dict[str, Any]) -> str:
    atype = str(action.get("type", ""))
    slot = action.get("slot", 1)
    if atype == "place":
        spot = action.get("spot_index", 1)
        return f"Colocar Unidade #{slot} no ponto {spot}"
    if atype == "upgrade":
        mode = action.get("mode", "steps")
        val = action.get("value", 1)
        return f"Melhorar Unidade #{slot} ({'Máximo' if mode == 'max' else f'+{val}x'})"
    if atype == "upgrade_all":
        return f"Melhorar todas do Slot #{slot}"
    if atype == "sell":
        return f"Vender Unidade #{slot}"
    if atype == "ability":
        return f"Ativar Habilidade da Unidade #{slot}"
    if atype == "wait":
        return f"Aguardar {int(action.get('ms', 0))} ms"
    if atype == "wait_wave":
        return f"Aguardar até Wave {int(action.get('wave', 1))}"
    if atype == "key":
        return f"Pressionar tecla [{action.get('key', '')}]"
    if atype == "click":
        return f"Clicar em ({action.get('x', 0)}, {action.get('y', 0)})"
    return atype


def execute_build_order(
    steps: list[dict[str, Any]],
    *,
    spots: list[dict[str, Any]],
    input_ctrl: Win32InputController,
    hwnd: int | None = None,
    stop_event: threading.Event | None = None,
    pause_event: threading.Event | None = None,
) -> bool:
    """Execute a validated Build Order step-by-step (supports dry_run via input_ctrl)."""
    for step in steps:
        if stop_event and stop_event.is_set():
            return False
        atype = step.get("type")
        if atype == "place":
            slot = int(step.get("slot", 1))
            spot_idx = max(0, int(step.get("spot_index", 1)) - 1)
            if spot_idx < len(spots):
                sx = int(spots[spot_idx].get("x", 400))
                sy = int(spots[spot_idx].get("y", 300))
            else:
                sx, sy = 400, 300
            input_ctrl.tap_key(str(slot), hwnd=hwnd)
            input_ctrl.click_client(hwnd, sx, sy, button="left", clicks=1)
        elif atype in ("upgrade", "upgrade_all"):
            slot = int(step.get("slot", 1))
            count = 1 if step.get("mode") == "max" else max(1, int(step.get("value", 1)))
            spot_idx = max(0, int(step.get("spot_index", 1)) - 1)
            if spot_idx < len(spots):
                sx = int(spots[spot_idx].get("x", 400))
                sy = int(spots[spot_idx].get("y", 300))
                input_ctrl.click_client(hwnd, sx, sy, button="left", clicks=1)
            for _ in range(count):
                if stop_event and stop_event.is_set():
                    return False
                input_ctrl.tap_key("t", hwnd=hwnd)
        elif atype == "sell":
            spot_idx = max(0, int(step.get("spot_index", 1)) - 1)
            if spot_idx < len(spots):
                input_ctrl.click_client(hwnd, int(spots[spot_idx]["x"]), int(spots[spot_idx]["y"]))
            input_ctrl.tap_key("x", hwnd=hwnd)
        elif atype == "ability":
            spot_idx = max(0, int(step.get("spot_index", 1)) - 1)
            if spot_idx < len(spots):
                input_ctrl.click_client(hwnd, int(spots[spot_idx]["x"]), int(spots[spot_idx]["y"]))
            input_ctrl.tap_key("e", hwnd=hwnd)
        elif atype == "wait":
            ms = int(step.get("ms", 0))
            if not input_ctrl.dry_run:
                if not input_ctrl.sleep_ms(ms, stop_event=stop_event, pause_event=pause_event):
                    return False
            else:
                input_ctrl._record("wait", ms=ms)
        elif atype == "wait_wave":
            input_ctrl._record("wait_wave", wave=int(step.get("wave", 1)))
        elif atype == "key":
            input_ctrl.tap_key(str(step["key"]), hwnd=hwnd)
        elif atype == "click":
            input_ctrl.click_client(hwnd, int(step["x"]), int(step["y"]))
    return True


class BuildOrderStore:
    """Stores per-game declarative Build Orders under `data/games/<game_id>/build_orders/`."""

    def __init__(self, games_dir: Path) -> None:
        self.games_dir = Path(games_dir)

    def _dir(self, game_id: str) -> Path:
        return self.games_dir / game_id / "build_orders"

    @staticmethod
    def _safe_name(name: str) -> str:
        clean = "".join(c for c in name.strip() if c not in '<>:"/\\|?*')
        return clean or "Padrão"

    def list_orders(self, game_id: str) -> list[str]:
        bdir = self._dir(game_id)
        if not bdir.exists():
            return []
        return sorted(p.stem for p in bdir.glob("*.json"))

    def load_order(self, game_id: str, name: str) -> list[dict[str, Any]]:
        safe = self._safe_name(name)
        path = self._dir(game_id) / f"{safe}.json"
        if not path.exists():
            return []
        raw = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(raw, dict):
            raw = raw.get("steps", [])
        return raw if isinstance(raw, list) else []

    def save_order(self, game_id: str, name: str, steps: list[dict[str, Any]]) -> list[dict[str, Any]]:
        ok, errs = validate_build_order(steps)
        if not ok:
            raise ValueError("; ".join(errs))
        safe = self._safe_name(name)
        path = self._dir(game_id) / f"{safe}.json"
        atomic_write_json(path, {"name": safe, "game_id": game_id, "steps": steps})
        return steps

    def delete_order(self, game_id: str, name: str) -> bool:
        safe = self._safe_name(name)
        path = self._dir(game_id) / f"{safe}.json"
        if path.exists():
            path.unlink()
            return True
        return False

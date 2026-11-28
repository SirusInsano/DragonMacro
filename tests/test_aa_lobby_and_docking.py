from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock

import cv2
import numpy as np

from dragonmacro.automation.engine import MacroEngine
from dragonmacro.automation.input_win32 import Win32InputController
from dragonmacro.games.aa_automation import (
    AnimeAdventuresController,
    analyze_aa_frame,
    find_red_close_button,
)
from dragonmacro.games.registry import GameRegistry
import dragonmacro.multi_roblox.windows as win_mod
from dragonmacro.multi_roblox.windows import RobloxInstanceInfo, RobloxWindowManager
from dragonmacro.notifications.hub import NotificationHub
from dragonmacro.notifications.models import EventQueue
from dragonmacro.paths import AppPaths
from dragonmacro.security.dpapi import SecretStore
from dragonmacro.storage.config import ConfigStore
from dragonmacro.ui.bridge import DragonBridge
from dragonmacro.vision.findtext import _compiled_kernels, encode_pattern_from_mask, find_pattern
from dragonmacro.vision.ocr import OcrBox


class _StubOcr:
    def __init__(self, boxes_by_step: list[list[OcrBox]] | None = None) -> None:
        self.boxes_by_step = list(boxes_by_step or [])
        self.current: list[OcrBox] = []

    def next(self) -> list[OcrBox]:
        if self.boxes_by_step:
            self.current = self.boxes_by_step.pop(0)
        return self.current

    def read_text(self, image_bgr, region=None, min_confidence=0.4):
        return self.next() if self.boxes_by_step else self.current


def _blank_frame(w: int = 800, h: int = 599) -> np.ndarray:
    return np.zeros((h, w, 3), dtype=np.uint8)


def _popup_frame() -> np.ndarray:
    img = _blank_frame()
    # BGR red close X square around (747..775, 204..224) -> center ~(760, 213)
    img[204:224, 747:775] = (30, 30, 225)
    return img


def _lobby_boxes() -> list[OcrBox]:
    return [
        OcrBox("Units", 0.99, 18, 247, 35, 15),
        OcrBox("Play", 0.96, 71, 298, 34, 21),
        OcrBox("Dungeon", 0.95, 15, 411, 42, 14),
        OcrBox("Items", 0.92, 14, 300, 41, 17),
        OcrBox("Areas", 0.94, 760, 483, 38, 14),
    ]


def _make_engine(tmp_path: Path, ocr: _StubOcr) -> MacroEngine:
    paths = AppPaths.for_root(AppPaths.default().root_dir, data_dir=tmp_path / "data")
    paths.ensure_dirs()
    cfg = ConfigStore(paths.settings_file)
    sec = SecretStore(paths.secrets_file)
    queue = EventQueue(paths.queue_file, paths.queue_images_dir)
    hub = NotificationHub(cfg, sec, queue)
    reg = GameRegistry(paths.games_dir)
    mgr = RobloxWindowManager()
    ctrl = Win32InputController(dry_run=True, require_foreground=False)
    return MacroEngine(
        config=cfg,
        games_dir=paths.games_dir,
        game_registry=reg,
        window_mgr=mgr,
        notifications=hub,
        ocr=ocr,
        input_ctrl=ctrl,
    )


def test_find_red_close_button_and_frame_states():
    frame = _popup_frame()
    red_pt = find_red_close_button(frame)
    assert red_pt is not None
    assert abs(red_pt[0] - 760) <= 3
    assert abs(red_pt[1] - 213) <= 3

    popup_ocr = _StubOcr(
        [
            [
                *_lobby_boxes(),
                OcrBox("Don'tMissOut!", 0.98, 618, 216, 146, 21),
                OcrBox("Accept", 0.99, 655, 291, 74, 29),
            ]
        ]
    )
    a_popup = analyze_aa_frame(frame, {}, popup_ocr)
    assert a_popup.state == "lobby_popup"
    assert a_popup.popup_close_pt is not None
    assert abs(a_popup.popup_close_pt[0] - 760) <= 3

    a_lobby = analyze_aa_frame(_blank_frame(), {}, _StubOcr([_lobby_boxes()]))
    assert a_lobby.state == "lobby"
    assert abs(a_lobby.lobby_buttons["areas"][0] - 779) <= 4
    assert a_lobby.lobby_buttons["areas"][1] < 483

    menu_ocr = _StubOcr(
        [
            [
                *_lobby_boxes(),
                OcrBox("Play", 0.98, 220, 140, 50, 20),
                OcrBox("Raids", 0.98, 320, 140, 50, 20),
                OcrBox("Summer Event", 0.98, 420, 140, 100, 20),
                OcrBox("Infinity Castle", 0.98, 220, 240, 100, 20),
            ]
        ]
    )
    assert analyze_aa_frame(_blank_frame(), {}, menu_ocr).state == "lobby_menu"

    jm_ocr = _StubOcr([[*_lobby_boxes(), OcrBox("Join Matchmaking", 0.97, 320, 320, 140, 24)]])
    a_jm = analyze_aa_frame(_blank_frame(), {}, jm_ocr)
    assert a_jm.state == "lobby_menu"
    assert "join_matchmaking" in a_jm.matches

    stage_ocr = _StubOcr([[OcrBox("Vote Start", 0.98, 360, 75, 90, 22), OcrBox("Wave 1", 0.98, 370, 20, 60, 18)]])
    a_stage = analyze_aa_frame(_blank_frame(), {}, stage_ocr)
    assert a_stage.state == "in_stage"
    assert "vote_start" in a_stage.matches


def test_summer_mode_lobby_teleport_before_route_execution(tmp_path: Path):
    ocr = _StubOcr(
        [
            # Tick 1: Popup in lobby
            [*_lobby_boxes(), OcrBox("Don'tMissOut!", 0.98, 618, 216, 146, 21)],
            # Tick 2: Clean lobby -> must click Areas (never walk Planet Greenie route!)
            _lobby_boxes(),
            # Tick 3: Areas teleport menu -> must click Summer Event
            [
                *_lobby_boxes(),
                OcrBox("Play", 0.98, 220, 140, 50, 20),
                OcrBox("Raids", 0.98, 320, 140, 50, 20),
                OcrBox("Summer Event", 0.98, 420, 140, 110, 22),
            ],
            # Tick 4: Summer matchmaking modal -> must click Join Matchmaking
            [
                *_lobby_boxes(),
                OcrBox("Summer Event", 0.98, 340, 120, 110, 22),
                OcrBox("Join Matchmaking", 0.97, 330, 330, 140, 24),
            ],
            # Tick 5: Finding match -> waits cleanly
            [OcrBox("Finding Match...", 0.97, 330, 280, 140, 24)],
            # Tick 6: Inside stage -> clicks Vote Start & runs route!
            [OcrBox("Vote Start", 0.98, 360, 75, 90, 22), OcrBox("Wave 1", 0.98, 370, 20, 60, 18)],
        ]
    )
    engine = _make_engine(tmp_path, ocr)
    engine.config.set("run.mode", "summer", persist=False)
    engine.config.set("run.entry_mode", "find_match", persist=False)
    engine.config.set("run.story_map", "Planet Greenie", persist=False)
    engine.routes.save_route(
        "anime-adventures",
        "Planet Greenie",
        [{"type": "key_down", "key": "a", "ms": 200}, {"type": "key_up", "key": "a"}],
    )
    ctrl = AnimeAdventuresController()
    hwnd = 999

    assert ctrl.step(engine, hwnd, _popup_frame(), {}) == "popup_closed"
    assert abs(engine.input.action_log[-1]["x"] - 760) <= 3

    assert ctrl.step(engine, hwnd, _blank_frame(), {}) == "clicked_areas"
    assert abs(engine.input.action_log[-1]["x"] - 779) <= 5
    assert not any(a.get("op") == "key_down" for a in engine.input.action_log)

    assert ctrl.step(engine, hwnd, _blank_frame(), {}) == "clicked_area"
    assert engine.input.action_log[-1]["x"] == 475 and engine.input.action_log[-1]["y"] == 151
    assert not any(a.get("op") == "key_down" for a in engine.input.action_log)

    assert ctrl.step(engine, hwnd, _blank_frame(), {}) == "clicked_matchmaking"
    assert engine.input.action_log[-1]["x"] == 400 and engine.input.action_log[-1]["y"] == 342
    assert not any(a.get("op") == "key_down" for a in engine.input.action_log)

    assert ctrl.step(engine, hwnd, _blank_frame(), {}) == "matching"
    assert not any(a.get("op") == "key_down" for a in engine.input.action_log)

    assert ctrl.step(engine, hwnd, _blank_frame(), {}) == "in_stage"
    assert ctrl.route_executed is True
    assert any(a.get("op") == "key_down" and a.get("key") == "a" for a in engine.input.action_log)


def test_dungeon_and_story_lobby_entry_clicks(tmp_path: Path):
    ocr = _StubOcr(
        [
            _lobby_boxes(),
            [*_lobby_boxes(), OcrBox("Enter Dungeon", 0.98, 340, 340, 120, 24)],
            _lobby_boxes(),
        ]
    )
    engine = _make_engine(tmp_path, ocr)
    ctrl = AnimeAdventuresController()
    hwnd = 123

    engine.config.set("run.mode", "dungeon", persist=False)
    assert ctrl.step(engine, hwnd, _blank_frame(), {}) == "clicked_dungeon"
    assert abs(engine.input.action_log[-1]["x"] - 36) <= 5

    assert ctrl.step(engine, hwnd, _blank_frame(), {}) == "clicked_enter"
    assert engine.input.action_log[-1]["x"] == 400

    ctrl.reset_run()
    engine.config.set("run.mode", "story", persist=False)
    assert ctrl.step(engine, hwnd, _blank_frame(), {}) == "clicked_play"
    assert abs(engine.input.action_log[-1]["x"] - 88) <= 5


def test_bridge_dock_instance_and_set_docking_state(tmp_path: Path):
    paths = AppPaths.for_root(AppPaths.default().root_dir, data_dir=tmp_path / "data")
    toggle_calls: list[bool] = []
    bridge = DragonBridge(
        paths=paths,
        dry_run_input=True,
        on_dock_toggle=lambda on: toggle_calls.append(bool(on)),
    )
    try:
        bridge.windows.list_instances = MagicMock(  # type: ignore[method-assign]
            return_value=[
                RobloxInstanceInfo(
                    hwnd=4242,
                    pid=777,
                    title="Roblox",
                    exe_name="RobloxPlayerBeta.exe",
                    x=10,
                    y=20,
                    width=816,
                    height=638,
                    client_w=800,
                    client_h=599,
                )
            ]
        )
        res_off = bridge.dispatch("set_docking", {"on": False})
        assert res_off["dock_enabled"] is False
        assert bridge.config.get("window.dock_enabled") is False
        assert toggle_calls[-1] is False

        res_dock = bridge.dispatch("dock_instance", {"hwnd": 4242})
        assert res_dock["docked_hwnd"] == 4242
        assert res_dock["dock_enabled"] is True
        assert bridge.config.get("window.dock_enabled") is True
        assert toggle_calls[-1] is True
    finally:
        bridge.shutdown()


def test_position_over_rect_aligns_outer_top_and_raises(monkeypatch):
    mgr = RobloxWindowManager()
    monkeypatch.setattr(win_mod.sys, "platform", "win32")
    monkeypatch.setattr(mgr, "is_valid_window", lambda hwnd: True)
    monkeypatch.setattr(mgr, "get_window_chrome_size", lambda hwnd: (8, 31))

    fake_user32 = MagicMock()
    fake_user32.IsIconic.return_value = 0

    def fill_wrect(h, ref):
        r = ref._obj
        r.left, r.top, r.right, r.bottom = 100, 100, 916, 738
        return 1

    def fill_crect(h, ref):
        r = ref._obj
        r.left, r.top, r.right, r.bottom = 0, 0, 800, 599
        return 1

    fake_user32.GetWindowRect.side_effect = fill_wrect
    fake_user32.GetClientRect.side_effect = fill_crect
    monkeypatch.setattr(win_mod, "_win32", lambda: (fake_user32, MagicMock()))

    ok = mgr.position_over_rect(555, 82, 50, 800, 599, align_top_outer=True, raise_window=True)
    assert ok is True
    args = fake_user32.SetWindowPos.call_args[0]
    # args: (hwnd, insert_after, x, y, outer_w, outer_h, flags)
    assert args[2] == 82 - 8
    assert args[3] == 50  # outer top aligns to dock.top (NOT 50 - 31!)
    assert (args[6] & win_mod._SWP_NOZORDER) == 0
    assert (args[6] & win_mod._SWP_NOACTIVATE) != 0


def test_daily_rewards_banner_never_triggers_popup_loop():
    boxes = [
        *_lobby_boxes(),
        OcrBox("Time Until Daily Rewards: 11h 11m", 0.96, 610, 45, 170, 14),
        OcrBox("2x Dungeon Chest Rewards", 0.98, 210, 16, 180, 17),
    ]
    res = analyze_aa_frame(_blank_frame(), {}, _StubOcr([boxes]))
    assert res.state == "lobby"
    assert res.popup_close_pt is None


def test_popup_anti_loop_guard_breaks_out_after_two_attempts(tmp_path: Path):
    stuck_boxes = [*_lobby_boxes(), OcrBox("Don'tMissOut!", 0.98, 618, 216, 146, 21)]
    ocr = _StubOcr([stuck_boxes, stuck_boxes, stuck_boxes])
    engine = _make_engine(tmp_path, ocr)
    engine.config.set("run.mode", "summer", persist=False)
    ctrl = AnimeAdventuresController()
    hwnd = 777

    assert ctrl.step(engine, hwnd, _popup_frame(), {}) == "popup_closed"
    assert ctrl.step(engine, hwnd, _popup_frame(), {}) == "popup_closed"
    # 3rd consecutive popup attempt bypasses popup and clicks Areas instead of looping forever
    assert ctrl.step(engine, hwnd, _popup_frame(), {}) == "clicked_areas"
    assert abs(engine.input.action_log[-1]["x"] - 779) <= 5


def test_in_stage_monitoring_throttles_ocr_and_gray_findtext_cache(tmp_path: Path):
    mask = np.zeros((10, 10), dtype=np.bool_)
    mask[2:8, 2:8] = True
    pat = encode_pattern_from_mask(mask, tag="yen_test", threshold=120)

    img = _blank_frame(120, 80)
    img[32:38, 52:58] = 240
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    hits_bgr = find_pattern(img, pat, err1=0.05, err0=0.05)
    hits_gray = find_pattern(img, pat, err1=0.05, err0=0.05, gray_image=gray)
    assert len(hits_bgr) == 1 and len(hits_gray) == 1
    assert (hits_gray[0].x, hits_gray[0].y) == (hits_bgr[0].x, hits_bgr[0].y)
    assert _compiled_kernels.cache_info().hits >= 1

    # Stage throttling: after route & BO execute, immediate monitoring tick must skip OCR when FindText sees stage
    stage_mask = np.zeros((8, 12), dtype=np.bool_)
    stage_mask[2:6, 2:10] = True
    yen_pat = encode_pattern_from_mask(stage_mask, tag="yen", threshold=120)
    stage_img = _blank_frame()
    stage_img[442:446, 302:310] = 240  # inside yen ROI (200, 380, 400, 160)

    call_count = {"n": 0}

    class _CountingOcr:
        def read_text(self, image_bgr, region=None, min_confidence=0.4):
            call_count["n"] += 1
            return [OcrBox("Wave 1", 0.98, 370, 20, 60, 18)]

    engine = _make_engine(tmp_path, _CountingOcr())
    ctrl = AnimeAdventuresController()
    assert ctrl.step(engine, 111, stage_img, {"yen": yen_pat}) == "in_stage"
    assert call_count["n"] == 0  # Zero-OCR Fast Path matched yen directly!

    # Also verify steady-state allow_ocr throttle when forced into stage via OCR first
    ctrl2 = AnimeAdventuresController()
    ocr_only_cnt = {"n": 0}

    class _OcrStageThenCount:
        def read_text(self, image_bgr, region=None, min_confidence=0.4):
            ocr_only_cnt["n"] += 1
            return [OcrBox("Vote Start", 0.98, 360, 75, 90, 22)]

    engine2 = _make_engine(tmp_path, _OcrStageThenCount())
    assert ctrl2.step(engine2, 222, _blank_frame(), {}) == "in_stage"
    assert ocr_only_cnt["n"] == 1
    assert ctrl2.route_executed and ctrl2.bo_executed
    # Next immediate tick within 4.5s sees in_stage_confirmed + route/bo done -> skips OCR
    ctrl2.step(engine2, 222, stage_img, {"yen": yen_pat})
    assert ocr_only_cnt["n"] == 1


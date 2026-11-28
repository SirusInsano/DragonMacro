from __future__ import annotations

import threading

from dragonmacro.automation.build_order import (
    describe_build_action,
    execute_build_order,
    validate_build_order,
)
from dragonmacro.automation.input_win32 import Win32InputController
from dragonmacro.automation.placement import generate_pattern_points
from dragonmacro.automation.recorder import compact_steps, play_route
from dragonmacro.automation.watchdog import WatchdogMonitor


def test_compact_steps_and_dry_run_playback():
    raw = [
        {"type": "key_down", "key": "w"},
        {"type": "wait", "ms": 0},
        {"type": "wait", "ms": 300},
        {"type": "wait", "ms": 450},
        {"type": "key_up", "key": "w"},
        {"type": "click", "x": 999, "y": -10, "button": "left"},
    ]
    comp = compact_steps(raw)
    assert comp == [
        {"type": "key_down", "key": "w"},
        {"type": "wait", "ms": 750},
        {"type": "key_up", "key": "w"},
        {"type": "click", "x": 800, "y": 0, "button": "left"},
    ]

    ctrl = Win32InputController(dry_run=True)
    ok = play_route(comp, ctrl)
    assert ok is True
    assert [e["op"] for e in ctrl.action_log] == ["key_down", "wait", "key_up", "click"]

    # Ensure held key is released automatically if stopped mid-route
    ctrl2 = Win32InputController(dry_run=True)
    stop_ev = threading.Event()
    stop_ev.set()
    ok2 = play_route([{"type": "key_down", "key": "a"}], ctrl2, stop_event=stop_ev)
    assert ok2 is False


def test_generate_pattern_points_all_shapes():
    for shape in ("grid", "circle", "spiral", "line", "diamond"):
        pts = generate_pattern_points(shape, center_x=400, center_y=300, count=6)
        assert len(pts) == 6
        for pt in pts:
            assert 12 <= pt["x"] <= 788
            assert 12 <= pt["y"] <= 587


def test_build_order_validate_describe_and_execute():
    steps = [
        {"type": "place", "slot": 1, "spot_index": 1},
        {"type": "wait", "ms": 500},
        {"type": "upgrade", "slot": 1, "spot_index": 1, "mode": "steps", "value": 2},
        {"type": "ability", "slot": 4, "spot_index": 1},
    ]
    ok, errs = validate_build_order(steps)
    assert ok is True and errs == []
    assert "Unidade #1" in describe_build_action(steps[0])

    bad_ok, bad_errs = validate_build_order([{"type": "place", "slot": 9}])
    assert bad_ok is False and len(bad_errs) == 1

    ctrl = Win32InputController(dry_run=True)
    spots = [{"x": 320, "y": 240, "unit_slot": 1, "kind": "ground"}]
    assert execute_build_order(steps, spots=spots, input_ctrl=ctrl) is True
    assert len(ctrl.action_log) >= 6


def test_watchdog_stuck_and_restart_cap():
    wd = WatchdogMonitor(stuck_minutes=5.0, max_restarts=2)
    wd.mark_progress(now=100.0)
    assert wd.should_notify_stuck(now=200.0) is False
    assert wd.should_notify_stuck(now=401.0) is True
    # Only notifies once per stuck episode
    assert wd.should_notify_stuck(now=450.0) is False

    assert wd.register_restart(now=450.0)["allowed"] is True
    assert wd.register_restart(now=500.0)["allowed"] is True
    assert wd.register_restart(now=550.0)["allowed"] is False

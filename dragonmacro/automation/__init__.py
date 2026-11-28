"""Automation subsystem: Win32 input sender, route recorder, placement patterns, build orders, watchdog, engine."""

from .build_order import (
    BUILD_ACTION_TYPES,
    BuildOrderStore,
    describe_build_action,
    execute_build_order,
    validate_build_action,
    validate_build_order,
)
from .engine import MacroEngine, SessionStats
from .input_win32 import Win32InputController
from .placement import PlacementSpot, PlacementStore, generate_pattern_points
from .recorder import RouteRecorder, RouteRepository, compact_steps, play_route, validate_step
from .watchdog import WatchdogMonitor, WatchdogStatus

__all__ = [
    "BUILD_ACTION_TYPES",
    "BuildOrderStore",
    "MacroEngine",
    "PlacementSpot",
    "PlacementStore",
    "RouteRecorder",
    "RouteRepository",
    "SessionStats",
    "WatchdogMonitor",
    "WatchdogStatus",
    "Win32InputController",
    "compact_steps",
    "describe_build_action",
    "execute_build_order",
    "generate_pattern_points",
    "play_route",
    "validate_build_action",
    "validate_build_order",
    "validate_step",
]

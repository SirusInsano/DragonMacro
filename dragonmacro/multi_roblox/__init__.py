"""Multi-Roblox management: mutex singleton control, instance launcher, and window layout."""

from .launcher import (
    ParsedRobloxTarget,
    build_roblox_uri,
    detect_roblox_executables,
    launch_instance,
    parse_private_server_or_place,
)
from .mutex import MultiRobloxMutex, MutexStatus, probe_external_mutex
from .roblox_auth import (
    build_authenticated_player_uri,
    fetch_auth_ticket,
    fetch_authenticated_user,
)
from .windows import RobloxInstanceInfo, RobloxWindowManager, compute_tile_layout

__all__ = [
    "MultiRobloxMutex",
    "MutexStatus",
    "ParsedRobloxTarget",
    "RobloxInstanceInfo",
    "RobloxWindowManager",
    "build_authenticated_player_uri",
    "build_roblox_uri",
    "compute_tile_layout",
    "detect_roblox_executables",
    "fetch_auth_ticket",
    "fetch_authenticated_user",
    "launch_instance",
    "parse_private_server_or_place",
    "probe_external_mutex",
]

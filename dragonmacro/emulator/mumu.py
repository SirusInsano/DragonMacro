"""MuMu Player instance discovery and lifecycle control via MuMuManager.exe CLI."""

from __future__ import annotations

import json
import os
import re
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

MUMU_MANAGER_CANDIDATES = (
    r"F:\Program Files\Netease\MuMuPlayer\nx_main\MuMuManager.exe",
    r"C:\Program Files\Netease\MuMuPlayer\nx_main\MuMuManager.exe",
    r"F:\Program Files\Netease\MuMuPlayerGlobal\nx_main\MuMuManager.exe",
    r"C:\Program Files\Netease\MuMuPlayerGlobal\nx_main\MuMuManager.exe",
    r"F:\MuMuPlayerGlobal\nx_main\MuMuManager.exe",
    r"C:\Program Files\Netease\MuMu Player 12\nx_main\MuMuManager.exe",
)

ROBLOX_ANDROID_PACKAGE = "com.roblox.client"


def find_mumu_manager() -> str | None:
    """Locate MuMuManager.exe from an env override or known install locations."""
    env = os.environ.get("DRAGONMACRO_MUMU_MANAGER", "").strip()
    if env and Path(env).is_file():
        return env
    for cand in MUMU_MANAGER_CANDIDATES:
        if Path(cand).is_file():
            return cand
    for base in ("F:\\", "C:\\", r"F:\Program Files\Netease", r"C:\Program Files\Netease", r"C:\Program Files"):
        root = Path(base)
        if not root.is_dir():
            continue
        try:
            for exe in root.glob("**/nx_main/MuMuManager.exe"):
                return str(exe)
        except OSError:
            continue
    return None


def find_mumu_install_dir() -> Path | None:
    """Return the MuMuPlayer install root (parent of nx_main) when present."""
    mgr = find_mumu_manager()
    if not mgr:
        return None
    return Path(mgr).resolve().parent.parent


@dataclass(slots=True)
class MumuInstance:
    """One MuMu Android player as reported by `MuMuManager info`."""

    index: int
    name: str = ""
    adb_host: str = "127.0.0.1"
    adb_port: int = 0
    android_version: str = ""
    running: bool = False
    process_started: bool = False
    android_started: bool = False
    player_state: str = ""
    pid: int = 0
    main_wnd: str = ""
    disk_size_bytes: int = 0
    hyperv: bool = False
    raw: dict[str, Any] = field(default_factory=dict)

    @property
    def serial(self) -> str:
        """ADB serial string for this instance (`host:port`)."""
        return f"{self.adb_host}:{self.adb_port}" if self.adb_port else ""

    @property
    def display_name(self) -> str:
        return self.name or f"MuMu #{self.index}"

    def to_dict(self) -> dict[str, Any]:
        return {
            "index": self.index,
            "name": self.display_name,
            "serial": self.serial,
            "adb_port": self.adb_port,
            "android_version": self.android_version,
            "running": self.running,
            "player_state": self.player_state,
            "pid": self.pid,
            "main_wnd": self.main_wnd,
            "disk_mb": round(self.disk_size_bytes / (1024 * 1024)) if self.disk_size_bytes else 0,
            "hyperv": self.hyperv,
        }


def _parse_bool(val: Any) -> bool:
    if isinstance(val, bool):
        return val
    if isinstance(val, (int, float)):
        return bool(val)
    return str(val).strip().lower() in ("1", "true", "yes", "on")


def parse_instance_payload(payload: Any) -> list[MumuInstance]:
    """Normalize the JSON emitted by `MuMuManager info -v all` into instances."""
    if isinstance(payload, str):
        try:
            payload = json.loads(payload)
        except json.JSONDecodeError:
            return []
    if not isinstance(payload, dict):
        return []

    out: list[MumuInstance] = []
    for key, data in payload.items():
        if not isinstance(data, dict):
            continue
        try:
            index = int(data.get("index", key))
        except (TypeError, ValueError):
            continue
        try:
            port = int(data.get("adb_port") or 0)
        except (TypeError, ValueError):
            port = 0
        state = str(data.get("player_state", ""))
        process_started = _parse_bool(data.get("is_process_started", False))
        android_started = _parse_bool(data.get("is_android_started", False))
        out.append(
            MumuInstance(
                index=index,
                name=str(data.get("name", "") or ""),
                adb_host=str(data.get("adb_host_ip", "127.0.0.1") or "127.0.0.1"),
                adb_port=port,
                android_version=str(data.get("android_version", "") or ""),
                running=android_started or state == "start_finished",
                process_started=process_started,
                android_started=android_started,
                player_state=state,
                pid=int(data.get("pid") or 0),
                main_wnd=str(data.get("main_wnd", "") or ""),
                disk_size_bytes=int(data.get("disk_size_bytes") or 0),
                hyperv=_parse_bool(data.get("hyperv_enabled", False)),
                raw=data,
            )
        )
    out.sort(key=lambda i: i.index)
    return out


class MumuManager:
    """Drives MuMuPlayer instances through its official CLI (info/create/clone/control/sort)."""

    def __init__(self, manager_path: str | None = None, dry_run: bool = False) -> None:
        self.manager_path = manager_path or find_mumu_manager() or ""
        self.dry_run = dry_run
        self._flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0

    @property
    def available(self) -> bool:
        return bool(self.manager_path) and Path(self.manager_path).is_file()

    def _call(self, args: list[str], timeout: float = 30.0) -> str:
        if self.dry_run or not self.available:
            return ""
        try:
            res = subprocess.run(
                [self.manager_path, *args],
                capture_output=True,
                timeout=timeout,
                creationflags=self._flags,
            )
        except subprocess.TimeoutExpired:
            return ""
        text = res.stdout.decode("utf-8", "replace")
        if not text.strip():
            text = res.stderr.decode("utf-8", "replace")
        return text

    # -------------------------------------------------------------------- query
    def version(self) -> str:
        return self._call(["version"], timeout=15.0).strip()

    def list_instances(self) -> list[MumuInstance]:
        raw = self._call(["info", "-v", "all"], timeout=30.0)
        if not raw.strip():
            return []
        # CLI may prepend log noise before the JSON object
        start = raw.find("{")
        if start > 0:
            raw = raw[start:]
        try:
            return parse_instance_payload(raw)
        except Exception:
            return []

    def get_instance(self, index: int) -> MumuInstance | None:
        for inst in self.list_instances():
            if inst.index == index:
                return inst
        return None

    # ----------------------------------------------------------------- lifecycle
    def launch(self, index: int, package: str = "") -> bool:
        args = ["control", "-v", str(index), "launch"]
        if package:
            args += ["-pkg", package]
        self._call(args, timeout=60.0)
        return True

    def shutdown(self, index: int) -> bool:
        self._call(["control", "-v", str(index), "shutdown"], timeout=60.0)
        return True

    def restart(self, index: int) -> bool:
        self._call(["control", "-v", str(index), "restart"], timeout=90.0)
        return True

    def launch_app(self, index: int, package: str = ROBLOX_ANDROID_PACKAGE) -> bool:
        self._call(["control", "-v", str(index), "app", "launch", "-pkg", package], timeout=60.0)
        return True

    def close_app(self, index: int, package: str = ROBLOX_ANDROID_PACKAGE) -> bool:
        self._call(["control", "-v", str(index), "app", "close", "-pkg", package], timeout=45.0)
        return True

    def is_app_installed(self, index: int, package: str = ROBLOX_ANDROID_PACKAGE) -> bool:
        out = self._call(["control", "-v", str(index), "app", "info", "-pkg", package], timeout=45.0)
        return bool(out.strip()) and "not" not in out.lower()[:40]

    def create(self, number: int = 1, version: str = "auto", mini: bool = True) -> bool:
        args = ["create", "-n", str(number), "-ver", version]
        if mini:
            args.append("-mini")
        self._call(args, timeout=180.0)
        return True

    def clone(self, index: int, number: int = 1) -> bool:
        self._call(["clone", "-v", str(index), "-n", str(number)], timeout=180.0)
        return True

    def delete(self, index: int) -> bool:
        self._call(["delete", "-v", str(index)], timeout=120.0)
        return True

    def rename(self, index: int, name: str) -> bool:
        self._call(["rename", "-v", str(index), "-n", name], timeout=30.0)
        return True

    def layout_window(self, index: int, x: int, y: int, w: int, h: int) -> bool:
        self._call(
            [
                "control", "-v", str(index), "layout_window",
                "-px", str(int(x)), "-py", str(int(y)),
                "-sw", str(int(w)), "-sh", str(int(h)),
            ],
            timeout=30.0,
        )
        return True

    def show_window(self, index: int) -> bool:
        self._call(["control", "-v", str(index), "show_window"], timeout=30.0)
        return True

    def hide_window(self, index: int) -> bool:
        self._call(["control", "-v", str(index), "hide_window"], timeout=30.0)
        return True

    def sort_windows(self) -> bool:
        self._call(["sort"], timeout=45.0)
        return True

    # ------------------------------------------------------------------- adb glue
    def connect_adb(self, index: int) -> str:
        """Ask MuMuManager to attach adb for one instance and return its serial."""
        out = self._call(["adb", "-v", str(index), "-c", "connect"], timeout=45.0)
        match = re.search(r"(\d{1,3}(?:\.\d{1,3}){3}:\d{2,5})", out)
        if match:
            return match.group(1)
        inst = self.get_instance(index)
        return inst.serial if inst else ""

    def adb_ports(self) -> dict[int, int]:
        return {i.index: i.adb_port for i in self.list_instances() if i.adb_port}

    def available_ports(self) -> list[int]:
        """Ports already in use by running instances (used to allocate new ones)."""
        return sorted(self.adb_ports().values())

    def next_free_port(self, base: int = 16384) -> int:
        used = set(self.available_ports())
        port = base
        while port in used:
            port += 1
        return port

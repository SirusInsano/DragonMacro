"""Emulator backend: unifies MuMu instance discovery, ADB capture and ADB input into one handle."""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass
from typing import Any

from dragonmacro.emulator.adb import AdbClient, AdbError, find_adb
from dragonmacro.emulator.input_adb import AdbInputController
from dragonmacro.emulator.mumu import (
    ROBLOX_ANDROID_PACKAGE,
    MumuInstance,
    MumuManager,
    find_mumu_install_dir,
    find_mumu_manager,
    parse_instance_payload,
)
from dragonmacro.emulator.screen import AdbScreenCapture, decode_raw_screencap

__all__ = [
    "AdbClient",
    "AdbError",
    "AdbInputController",
    "AdbScreenCapture",
    "EmulatorSession",
    "MumuInstance",
    "MumuManager",
    "ROBLOX_ANDROID_PACKAGE",
    "decode_raw_screencap",
    "find_adb",
    "find_mumu_install_dir",
    "find_mumu_manager",
    "parse_instance_payload",
]


@dataclass(slots=True)
class EmulatorStatus:
    """Snapshot of the emulator backend for the UI."""

    available: bool = False
    manager_path: str = ""
    adb_path: str = ""
    instances: int = 0
    running: int = 0
    connected_index: int = -1
    serial: str = ""
    android: str = ""
    model: str = ""
    screen: str = ""
    roblox_foreground: bool = False
    foreground_package: str = ""
    last_error: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "available": self.available,
            "manager_path": self.manager_path,
            "adb_path": self.adb_path,
            "instances": self.instances,
            "running": self.running,
            "connected_index": self.connected_index,
            "serial": self.serial,
            "android": self.android,
            "model": self.model,
            "screen": self.screen,
            "roblox_foreground": self.roblox_foreground,
            "foreground_package": self.foreground_package,
            "last_error": self.last_error,
        }


class EmulatorSession:
    """Owns the ADB connection for one MuMu instance and exposes capture + input for MacroEngine."""

    def __init__(
        self,
        index: int = 0,
        *,
        manager: MumuManager | None = None,
        dry_run: bool = False,
        serial: str | None = None,
        adb_path: str | None = None,
    ) -> None:
        self.index = int(index)
        self.dry_run = dry_run
        self.manager = manager or MumuManager(dry_run=dry_run)
        self._lock = threading.RLock()
        self._serial = serial or ""
        self._client: AdbClient | None = None
        self._capture: AdbScreenCapture | None = None
        self._input: AdbInputController | None = None
        self._info: dict[str, Any] = {}
        self._adb_path = adb_path or find_adb() or "adb"
        self.last_error = ""
        self._connected = False

    # ------------------------------------------------------------------ lifecycle
    @property
    def connected(self) -> bool:
        return self._connected and self._client is not None

    def resolve_serial(self, refresh: bool = False) -> str:
        """Find the adb host:port for this instance, asking MuMuManager when needed.

        MuMu assigns a new adb port whenever an instance is recreated or the port is
        taken, so a cached serial goes stale across restarts. Callers that are
        reconnecting must pass ``refresh=True`` to re-read the port from the manager.
        """
        if self._serial and not refresh:
            return self._serial
        inst = self.manager.get_instance(self.index)
        if inst and inst.adb_port:
            self._serial = inst.serial
            return self._serial
        # Instance not running yet: no adb_port is reported until the VM boots, so ask
        # the manager to bring it up before giving up on the port.
        serial = self.manager.connect_adb(self.index)
        if serial:
            self._serial = serial
        return self._serial

    def connect(self, force: bool = False) -> bool:
        """Attach ADB to the instance, probe the device and build the capture/input pair."""
        with self._lock:
            if self._connected and not force:
                return True
            # A forced reconnect means the VM may have restarted on a new port.
            serial = self.resolve_serial(refresh=force)
            if not serial:
                self.last_error = (
                    f"Instância {self.index} não expôs porta ADB. "
                    "Inicie o emulador antes de conectar."
                )
                return False
            if self._client is not None:
                self._client.close()
            self._client = AdbClient(serial, adb_path=self._adb_path, dry_run=self.dry_run)
            if not self._client.connect():
                # The cached port may be dead (instance restarted on a new one): re-read
                # it from the manager once before declaring failure.
                fresh = self.resolve_serial(refresh=True)
                if fresh and fresh != serial:
                    self._client.close()
                    serial = fresh
                    self._client = AdbClient(serial, adb_path=self._adb_path, dry_run=self.dry_run)
                if not self._client.connect():
                    self.last_error = f"adb não respondeu em {serial}."
                    self._connected = False
                    return False

            info = self._client.device_info()
            if not info.get("width"):
                self.last_error = "Não foi possível ler o tamanho da tela do emulador."
                self._connected = False
                return False

            self._info = info
            self._capture = AdbScreenCapture(self._client)
            self._input = AdbInputController(self._client, dry_run=self.dry_run)
            self._connected = True
            self.last_error = ""
            return True

    def disconnect(self) -> None:
        with self._lock:
            if self._input is not None:
                try:
                    self._input.release_all()
                except Exception:
                    pass
            if self._client is not None:
                self._client.close()
            self._client = None
            self._capture = None
            self._input = None
            self._connected = False

    # ------------------------------------------------------------------- accessors
    @property
    def capture(self) -> AdbScreenCapture:
        if self._capture is None:
            raise RuntimeError("Sessão do emulador não conectada. Chame connect() primeiro.")
        return self._capture

    @property
    def input(self) -> AdbInputController:
        if self._input is None:
            raise RuntimeError("Sessão do emulador não conectada. Chame connect() primeiro.")
        return self._input

    @property
    def client(self) -> AdbClient | None:
        return self._client

    @property
    def device(self) -> dict[str, Any]:
        return dict(self._info)

    def screen_size(self) -> tuple[int, int]:
        return int(self._info.get("width", 0)), int(self._info.get("height", 0))

    # ------------------------------------------------------------------ convenience
    def launch_roblox(self) -> bool:
        return self.manager.launch_app(self.index, ROBLOX_ANDROID_PACKAGE)

    def close_roblox(self) -> bool:
        return self.manager.close_app(self.index, ROBLOX_ANDROID_PACKAGE)

    def roblox_installed(self) -> bool:
        return self.manager.is_app_installed(self.index, ROBLOX_ANDROID_PACKAGE)

    def foreground_package(self) -> str:
        if not self.connected:
            return ""
        return self._client.foreground_package() if self._client else ""

    def wait_for_roblox(self, timeout_s: float = 60.0, poll_s: float = 1.0) -> bool:
        """Block until com.roblox.client is the focused app (or timeout)."""
        if self.dry_run:
            return True
        deadline = time.monotonic() + max(1.0, timeout_s)
        while time.monotonic() < deadline:
            if self.foreground_package() == ROBLOX_ANDROID_PACKAGE:
                return True
            time.sleep(max(0.2, poll_s))
        return False

    @property
    def serial(self) -> str:
        """ADB serial currently used by this session."""
        return self._serial

    def status(self) -> EmulatorStatus:
        inst = self.manager.get_instance(self.index)
        instances = self.manager.list_instances()
        fg = self.foreground_package() if self.connected else ""
        width, height = self.screen_size()
        return EmulatorStatus(
            available=self.manager.available,
            manager_path=self.manager.manager_path,
            adb_path=self._adb_path,
            instances=len(instances),
            running=sum(1 for i in instances if i.running),
            connected_index=self.index if self.connected else -1,
            serial=self._serial,
            android=str(self._info.get("android", "")),
            model=str(self._info.get("model", "")),
            screen=f"{width}x{height}" if width else "",
            roblox_foreground=fg == ROBLOX_ANDROID_PACKAGE,
            foreground_package=fg,
            last_error=self.last_error,
        )

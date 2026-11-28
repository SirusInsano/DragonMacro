"""Persistent ADB client: one long-lived shell per device to avoid ~36ms process spawn per command."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import threading
import time
from pathlib import Path
from typing import Any

_MARKER = "__DMX_END__"

# MuMu ships adb inside its own tree; prefer that binary so the server version matches the emulator.
_MUMU_ADB_CANDIDATES = (
    r"F:\Program Files\Netease\MuMuPlayer\nx_main\adb.exe",
    r"C:\Program Files\Netease\MuMuPlayer\nx_main\adb.exe",
    r"F:\Program Files\Netease\MuMuPlayer\nx_device\15.0\shell\adb.exe",
    r"F:\Program Files\Netease\MuMuPlayer\nx_device\12.0\shell\adb.exe",
    r"F:\LDPlayer\LDPlayer14\adb.exe",
)

_ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")


def find_adb() -> str | None:
    """Locate a usable adb.exe, preferring the one bundled with an installed emulator."""
    env = os.environ.get("DRAGONMACRO_ADB", "").strip()
    if env and Path(env).is_file():
        return env
    for cand in _MUMU_ADB_CANDIDATES:
        if Path(cand).is_file():
            return cand
    found = shutil.which("adb")
    return found or None


def clean_output(raw: bytes) -> str:
    """Decode adb shell output, stripping CR and ANSI escapes."""
    text = raw.decode("utf-8", "replace")
    text = _ANSI.sub("", text)
    return text.replace("\r\n", "\n").replace("\r", "")


class AdbError(RuntimeError):
    """Raised when an adb command fails or the device is unreachable."""


class AdbClient:
    """Thread-safe ADB wrapper keeping a persistent shell open for low-latency input bursts."""

    def __init__(self, serial: str, adb_path: str | None = None, dry_run: bool = False) -> None:
        self.serial = str(serial)
        self.adb_path = adb_path or find_adb() or "adb"
        self.dry_run = dry_run
        self._proc: subprocess.Popen[bytes] | None = None
        self._lock = threading.RLock()
        self._dead = False
        self.command_log: list[dict[str, Any]] = []
        self._log_lock = threading.Lock()

    # ------------------------------------------------------------------ process
    def _spawn(self) -> subprocess.Popen[bytes]:
        flags = 0
        if os.name == "nt":
            flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        return subprocess.Popen(
            [self.adb_path, "-s", self.serial, "shell"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            bufsize=0,
            creationflags=flags,
        )

    def _ensure_proc(self) -> subprocess.Popen[bytes]:
        if self._proc is not None and self._proc.poll() is None and not self._dead:
            return self._proc
        self._proc = self._spawn()
        self._dead = False
        return self._proc

    def close(self) -> None:
        with self._lock:
            proc, self._proc = self._proc, None
            self._dead = True
            if proc is not None:
                try:
                    if proc.stdin:
                        proc.stdin.close()
                except Exception:
                    pass
                try:
                    proc.kill()
                except Exception:
                    pass

    def _record(self, cmd: str) -> None:
        with self._log_lock:
            self.command_log.append({"cmd": cmd, "ts": time.monotonic()})
            if len(self.command_log) > 400:
                self.command_log = self.command_log[-400:]

    # -------------------------------------------------------------------- shell
    def shell(self, cmd: str, timeout: float = 8.0) -> str:
        """Run one shell command on the persistent channel and return its stdout."""
        self._record(cmd)
        if self.dry_run:
            return ""

        with self._lock:
            for attempt in (0, 1):
                try:
                    proc = self._ensure_proc()
                    assert proc.stdin is not None and proc.stdout is not None
                    payload = cmd.encode("utf-8") + b"; echo " + _MARKER.encode() + b"\n"
                    proc.stdin.write(payload)
                    proc.stdin.flush()
                    buf = bytearray()
                    deadline = time.monotonic() + timeout
                    marker = _MARKER.encode()
                    while time.monotonic() < deadline:
                        chunk = proc.stdout.read(1)
                        if not chunk:
                            raise AdbError("canal adb shell fechou")
                        buf += chunk
                        if buf.endswith(marker):
                            body = bytes(buf[: -len(marker)])
                            # strip the trailing newline that precedes the marker echo
                            return clean_output(body).rstrip("\n")
                    raise AdbError(f"timeout em: {cmd[:60]}")
                except (AdbError, OSError, AssertionError):
                    self._dead = True
                    self.close()
                    if attempt == 1:
                        raise AdbError(f"adb shell falhou para: {cmd[:60]}")
            return ""

    def exec_out(self, args: list[str], timeout: float = 15.0) -> bytes:
        """Run `adb exec-out ...` and capture raw binary stdout (used for screencap)."""
        self._record("exec-out " + " ".join(args))
        if self.dry_run:
            return b""
        flags = 0
        if os.name == "nt":
            flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        try:
            res = subprocess.run(
                [self.adb_path, "-s", self.serial, "exec-out", *args],
                capture_output=True,
                timeout=timeout,
                creationflags=flags,
            )
        except subprocess.TimeoutExpired as exc:
            raise AdbError(f"exec-out timeout: {' '.join(args)}") from exc
        if res.returncode != 0 and not res.stdout:
            raise AdbError(clean_output(res.stderr).strip() or "exec-out falhou")
        return res.stdout

    def run(self, args: list[str], timeout: float = 20.0) -> str:
        """Run a plain `adb <args>` (non-shell) command."""
        self._record(" ".join(args))
        if self.dry_run:
            return ""
        flags = 0
        if os.name == "nt":
            flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        res = subprocess.run(
            [self.adb_path, "-s", self.serial, *args],
            capture_output=True,
            timeout=timeout,
            creationflags=flags,
        )
        return clean_output(res.stdout + res.stderr)

    # ----------------------------------------------------------------- liveness
    def is_online(self) -> bool:
        if self.dry_run:
            return True
        try:
            out = self.shell("echo ok", timeout=4.0)
            return out.strip().endswith("ok")
        except AdbError:
            return False

    def connect(self) -> bool:
        if self.dry_run:
            return True
        try:
            self.run(["connect", self.serial], timeout=10.0)
        except Exception:
            return False
        return self.is_online()

    def device_info(self) -> dict[str, Any]:
        """Read screen size, density, android release and model in one round trip.

        `wm size` prints `Physical size:` then `Override size:`. The override is what the
        compositor actually uses, so it must win regardless of print order.
        """
        raw = self.shell(
            "wm size; wm density; getprop ro.build.version.release; getprop ro.product.model",
            timeout=8.0,
        )
        info: dict[str, Any] = {
            "width": 0,
            "height": 0,
            "density": 0,
            "android": "",
            "model": "",
        }
        physical: tuple[int, int] | None = None
        override: tuple[int, int] | None = None
        for line in raw.splitlines():
            low = line.lower()
            if "physical size:" in low or "override size:" in low:
                dims = line.split(":", 1)[-1].strip().lower().split("x")
                if len(dims) == 2 and dims[0].isdigit() and dims[1].isdigit():
                    pair = (int(dims[0]), int(dims[1]))
                    if "override size:" in low:
                        override = pair
                    else:
                        physical = pair
            elif "physical density:" in low or "override density:" in low:
                val = line.split(":", 1)[-1].strip()
                if val.isdigit():
                    info["density"] = int(val)
            elif line.strip() and not info["android"] and re.fullmatch(r"\d+(\.\d+)?", line.strip()):
                info["android"] = line.strip()
            elif line.strip() and not info["model"] and not line.strip().isdigit():
                info["model"] = line.strip()
        chosen = override or physical
        if chosen:
            info["width"], info["height"] = chosen
        return info

    def foreground_package(self) -> str:
        """Return the currently focused app package name, or empty string.

        `mCurrentFocus` reports system overlays (NotificationShade, StatusBar) as if they
        were apps, so `mFocusedApp` is preferred; `dumpsys activity` segfaults on some
        Android 15 MuMu builds and is therefore never used.
        """
        raw = self.shell(
            "dumpsys window | grep -m1 mFocusedApp; dumpsys window | grep -m1 mCurrentFocus",
            timeout=8.0,
        )
        for line in raw.splitlines():
            if "mFocusedApp" in line:
                match = re.search(r"u0\s+([A-Za-z0-9_.]+)/", line)
                if match:
                    return match.group(1)
        for line in raw.splitlines():
            if "mCurrentFocus" in line:
                match = re.search(r"u0\s+([A-Za-z0-9_.]+)/", line)
                if match:
                    pkg = match.group(1)
                    if not pkg.startswith(("android", "com.android.systemui")):
                        return pkg
        return ""

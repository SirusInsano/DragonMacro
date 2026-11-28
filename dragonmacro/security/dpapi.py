"""Windows DPAPI encryption helpers and encrypted SecretStore."""

from __future__ import annotations

import base64
import ctypes
from ctypes import wintypes
import json
import os
import sys
import threading
from pathlib import Path

_ENTROPY_BYTES = b"DragonMacro-DPAPI-v1"
_CRYPTPROTECT_UI_FORBIDDEN = 0x01


class _DATA_BLOB(ctypes.Structure):
    _fields_ = [
        ("cbData", wintypes.DWORD),
        ("pbData", ctypes.POINTER(ctypes.c_ubyte)),
    ]


def _make_blob(data: bytes) -> tuple[_DATA_BLOB, ctypes.Array[ctypes.c_ubyte]]:
    if not data:
        buf = (ctypes.c_ubyte * 1)()
        return _DATA_BLOB(0, buf), buf
    buf = (ctypes.c_ubyte * len(data)).from_buffer_copy(data)
    return _DATA_BLOB(len(data), buf), buf


def protect_str(plaintext: str) -> str:
    """Encrypt a UTF-8 string with Windows DPAPI and return a prefixed base64 blob."""
    if not isinstance(plaintext, str):
        raise TypeError("Secret value must be a string")
    raw = plaintext.encode("utf-8")
    if sys.platform != "win32":
        raise RuntimeError("DPAPI requires Windows")

    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32
    in_blob, _in_buf = _make_blob(raw)
    entropy_blob, _ent_buf = _make_blob(_ENTROPY_BYTES)
    out_blob = _DATA_BLOB()

    ok = crypt32.CryptProtectData(
        ctypes.byref(in_blob),
        "DragonMacroSecret",
        ctypes.byref(entropy_blob),
        None,
        None,
        _CRYPTPROTECT_UI_FORBIDDEN,
        ctypes.byref(out_blob),
    )
    if not ok:
        err = ctypes.get_last_error() or kernel32.GetLastError()
        raise OSError(f"CryptProtectData failed (win32={err})")

    try:
        encrypted = ctypes.string_at(out_blob.pbData, out_blob.cbData)
    finally:
        kernel32.LocalFree(out_blob.pbData)

    return "dpapi:" + base64.b64encode(encrypted).decode("ascii")


def unprotect_str(b64_blob: str) -> str:
    """Decrypt a DPAPI-protected string produced by `protect_str`."""
    if not isinstance(b64_blob, str) or not b64_blob:
        return ""
    if not b64_blob.startswith("dpapi:"):
        raise ValueError("Unsupported encrypted secret prefix")
    if sys.platform != "win32":
        raise RuntimeError("DPAPI requires Windows")

    raw = base64.b64decode(b64_blob[6:].encode("ascii"), validate=True)
    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32
    in_blob, _in_buf = _make_blob(raw)
    entropy_blob, _ent_buf = _make_blob(_ENTROPY_BYTES)
    out_blob = _DATA_BLOB()

    ok = crypt32.CryptUnprotectData(
        ctypes.byref(in_blob),
        None,
        ctypes.byref(entropy_blob),
        None,
        None,
        _CRYPTPROTECT_UI_FORBIDDEN,
        ctypes.byref(out_blob),
    )
    if not ok:
        err = ctypes.get_last_error() or kernel32.GetLastError()
        raise ValueError(f"CryptUnprotectData failed (win32={err})")

    try:
        decrypted = ctypes.string_at(out_blob.pbData, out_blob.cbData)
    finally:
        kernel32.LocalFree(out_blob.pbData)

    return decrypted.decode("utf-8")


def mask_secret(value: str) -> str:
    """Return a masked preview suitable for UI placeholders."""
    if not value:
        return ""
    if len(value) <= 4:
        return "••••"
    return "••••" + value[-4:]


class SecretStore:
    """Thread-safe DPAPI-backed key/value secret store."""

    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self._lock = threading.RLock()
        self._blobs: dict[str, str] = {}
        self.load()

    def load(self) -> None:
        with self._lock:
            if not self.path.exists():
                self._blobs = {}
                return
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                self._blobs = {
                    str(k): str(v)
                    for k, v in raw.items()
                    if isinstance(k, str) and isinstance(v, str)
                }
            else:
                self._blobs = {}

    def _save_locked(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".json.tmp")
        tmp.write_text(
            json.dumps(self._blobs, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        os.replace(tmp, self.path)

    def get(self, key: str, default: str = "") -> str:
        with self._lock:
            blob = self._blobs.get(key)
            if not blob:
                return default
            return unprotect_str(blob)

    def set(self, key: str, value: str) -> None:
        key = str(key).strip()
        if not key:
            raise ValueError("Secret key cannot be empty")
        with self._lock:
            if not value:
                if key in self._blobs:
                    del self._blobs[key]
                    self._save_locked()
                return
            self._blobs[key] = protect_str(value)
            self._save_locked()

    def delete(self, key: str) -> bool:
        with self._lock:
            if key in self._blobs:
                del self._blobs[key]
                self._save_locked()
                return True
            return False

    def has(self, key: str) -> bool:
        with self._lock:
            return bool(self._blobs.get(key))

    def keys(self) -> list[str]:
        with self._lock:
            return sorted(self._blobs.keys())

    def masked_summary(self, keys: list[str] | None = None) -> dict[str, str]:
        with self._lock:
            target_keys = keys if keys is not None else list(self._blobs.keys())
            summary: dict[str, str] = {}
            for k in target_keys:
                if k not in self._blobs:
                    summary[k] = ""
                    continue
                try:
                    summary[k] = mask_secret(unprotect_str(self._blobs[k]))
                except Exception:
                    summary[k] = "••••(erro)"
            return summary

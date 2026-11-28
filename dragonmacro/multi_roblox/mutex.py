"""Safe Win32 ROBLOX_singletonMutex manager with single-acquisition semantics."""

from __future__ import annotations

from dataclasses import asdict, dataclass
import ctypes
from ctypes import wintypes
import sys
import threading

_WAIT_OBJECT_0 = 0x00000000
_WAIT_ABANDONED = 0x00000080
_WAIT_TIMEOUT = 0x00000102
_SYNCHRONIZE = 0x00100000
_ERROR_FILE_NOT_FOUND = 2


@dataclass(slots=True)
class MutexStatus:
    name: str
    owned: bool
    state: str  # "INACTIVE" | "OWNED" | "CONFLICT" | "ERROR"
    message: str

    def to_dict(self) -> dict[str, object]:
        return asdict(self)


def _kernel32():
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateMutexW.argtypes = [wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR]
    k32.CreateMutexW.restype = wintypes.HANDLE
    k32.OpenMutexW.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR]
    k32.OpenMutexW.restype = wintypes.HANDLE
    k32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    k32.WaitForSingleObject.restype = wintypes.DWORD
    k32.ReleaseMutex.argtypes = [wintypes.HANDLE]
    k32.ReleaseMutex.restype = wintypes.BOOL
    k32.CloseHandle.argtypes = [wintypes.HANDLE]
    k32.CloseHandle.restype = wintypes.BOOL
    return k32


def probe_external_mutex(mutex_name: str = "ROBLOX_singletonMutex") -> str:
    """Inspect whether a named mutex exists and is currently locked without keeping ownership."""
    if sys.platform != "win32":
        return "ABSENT"
    k32 = _kernel32()
    handle = k32.OpenMutexW(_SYNCHRONIZE, False, mutex_name)
    if not handle:
        err = ctypes.get_last_error()
        return "ABSENT" if err == _ERROR_FILE_NOT_FOUND else "EXISTS_LOCKED"
    try:
        wait_rc = k32.WaitForSingleObject(handle, 0)
        if wait_rc in (_WAIT_OBJECT_0, _WAIT_ABANDONED):
            k32.ReleaseMutex(handle)
            return "EXISTS_AVAILABLE"
        return "EXISTS_LOCKED"
    finally:
        k32.CloseHandle(handle)


class MultiRobloxMutex:
    """Acquires and releases `ROBLOX_singletonMutex` cleanly without leaking unowned handles."""

    def __init__(self, mutex_name: str = "ROBLOX_singletonMutex") -> None:
        self.mutex_name = mutex_name
        self._lock = threading.RLock()
        self._handle: int | None = None
        self._owned: bool = False

    @property
    def is_owned(self) -> bool:
        with self._lock:
            return bool(self._owned and self._handle)

    def acquire(self) -> MutexStatus:
        if sys.platform != "win32":
            return MutexStatus(
                name=self.mutex_name,
                owned=False,
                state="ERROR",
                message="Multi-Roblox via mutex requer Windows.",
            )
        with self._lock:
            if self._owned and self._handle:
                return MutexStatus(
                    name=self.mutex_name,
                    owned=True,
                    state="OWNED",
                    message="Multi-Roblox ativo (mutex sob controle do DragonMacro).",
                )

            k32 = _kernel32()
            # Create initially unowned, then perform exactly one non-blocking WaitForSingleObject.
            handle = k32.CreateMutexW(None, False, self.mutex_name)
            if not handle:
                err = ctypes.get_last_error()
                return MutexStatus(
                    name=self.mutex_name,
                    owned=False,
                    state="ERROR",
                    message=f"Falha ao criar mutex {self.mutex_name} (win32={err}).",
                )

            try:
                wait_rc = k32.WaitForSingleObject(handle, 0)
            except Exception as exc:
                k32.CloseHandle(handle)
                return MutexStatus(
                    name=self.mutex_name,
                    owned=False,
                    state="ERROR",
                    message=f"Erro ao aguardar mutex: {exc}",
                )

            if wait_rc in (_WAIT_OBJECT_0, _WAIT_ABANDONED):
                self._handle = int(handle)
                self._owned = True
                return MutexStatus(
                    name=self.mutex_name,
                    owned=True,
                    state="OWNED",
                    message="Multi-Roblox ativo: você pode abrir múltiplas instâncias Roblox agora.",
                )

            # Another process holds the mutex — close handle immediately so we do not hold a stale handle.
            k32.CloseHandle(handle)
            self._handle = None
            self._owned = False
            return MutexStatus(
                name=self.mutex_name,
                owned=False,
                state="CONFLICT",
                message=(
                    "Outro processo ou instância Roblox já está segurando o bloqueio "
                    f"'{self.mutex_name}'. Feche todas as janelas Roblox abertas antes de ativar."
                ),
            )

    def release(self) -> MutexStatus:
        with self._lock:
            if not self._handle:
                self._owned = False
                return MutexStatus(
                    name=self.mutex_name,
                    owned=False,
                    state="INACTIVE",
                    message="Multi-Roblox desativado.",
                )
            k32 = _kernel32()
            try:
                if self._owned:
                    k32.ReleaseMutex(self._handle)
            finally:
                k32.CloseHandle(self._handle)
                self._handle = None
                self._owned = False
            return MutexStatus(
                name=self.mutex_name,
                owned=False,
                state="INACTIVE",
                message="Multi-Roblox desativado e bloqueio liberado.",
            )

    def status(self) -> MutexStatus:
        with self._lock:
            if self._owned and self._handle:
                return MutexStatus(
                    name=self.mutex_name,
                    owned=True,
                    state="OWNED",
                    message="Multi-Roblox ativo (mutex sob controle do DragonMacro).",
                )
            ext = probe_external_mutex(self.mutex_name)
            if ext == "EXISTS_LOCKED":
                return MutexStatus(
                    name=self.mutex_name,
                    owned=False,
                    state="CONFLICT",
                    message=f"Bloqueio '{self.mutex_name}' ocupado por outro processo.",
                )
            return MutexStatus(
                name=self.mutex_name,
                owned=False,
                state="INACTIVE",
                message="Multi-Roblox desativado.",
            )

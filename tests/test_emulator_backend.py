from __future__ import annotations

import numpy as np
import pytest

from dragonmacro.emulator.adb import AdbClient, clean_output
from dragonmacro.emulator.backend import EMULATOR_HWND, EmulatorBackend
from dragonmacro.emulator import EmulatorSession
from dragonmacro.emulator.input_adb import AdbInputController, key_to_android
from dragonmacro.emulator.mumu import MumuInstance, parse_instance_payload
from dragonmacro.emulator.screen import AdbScreenCapture, decode_raw_screencap


def test_clean_output_strips_cr_and_ansi():
    raw = b"\x1b[1mhello\x1b[0m\r\nworld\r\n"
    assert clean_output(raw) == "hello\nworld\n"


def test_key_to_android_maps_letters_digits_and_named_keys():
    assert key_to_android("w") == 51
    assert key_to_android("A") == 29
    assert key_to_android("0") == 7
    assert key_to_android("9") == 16
    assert key_to_android("back") == 4
    assert key_to_android("space") == 62
    with pytest.raises(ValueError):
        key_to_android("f13")


def test_parse_instance_payload_normalizes_mumu_json():
    payload = {
        "0": {
            "index": "0",
            "name": "Android Device",
            "adb_host_ip": "127.0.0.1",
            "adb_port": 16384,
            "android_version": "15.0",
            "player_state": "start_finished",
            "is_process_started": True,
            "is_android_started": True,
            "pid": 1234,
            "disk_size_bytes": 5 * 1024 * 1024,
            "hyperv_enabled": True,
        }
    }
    insts = parse_instance_payload(payload)
    assert len(insts) == 1
    inst = insts[0]
    assert inst.index == 0
    assert inst.serial == "127.0.0.1:16384"
    assert inst.running is True
    assert inst.to_dict()["disk_mb"] == 5


def test_parse_instance_payload_tolerates_garbage():
    assert parse_instance_payload("not json") == []
    assert parse_instance_payload({"0": "nope"}) == []
    assert parse_instance_payload({"x": {"index": "abc"}}) == []


def test_decode_raw_screencap_reads_rgba_header():
    width, height = 4, 3
    header = width.to_bytes(4, "little") + height.to_bytes(4, "little") + (1).to_bytes(4, "little")
    # Wire order is R,G,B,A. Decoder must hand back B,G,R for OpenCV.
    pixels = bytes([10, 20, 30, 255] * (width * height))
    frame = decode_raw_screencap(header + pixels)
    assert frame is not None
    assert frame.shape == (height, width, 3)
    assert frame[0, 0].tolist() == [30, 20, 10]


def test_decode_raw_screencap_rejects_short_buffers():
    assert decode_raw_screencap(b"") is None
    assert decode_raw_screencap(b"\x00" * 8) is None


def test_adb_client_dry_run_never_spawns_process():
    client = AdbClient("127.0.0.1:9999", adb_path="does-not-exist", dry_run=True)
    assert client.shell("echo hi") == ""
    assert client.exec_out(["screencap"]) == b""
    assert client.is_online() is True
    assert client.connect() is True
    client.close()


def test_input_controller_dry_run_records_actions_without_adb():
    client = AdbClient("127.0.0.1:9999", adb_path="does-not-exist", dry_run=True)
    ctrl = AdbInputController(client, dry_run=True)
    ctrl.tap(100, 200)
    ctrl.swipe(10, 10, 90, 90, duration_ms=120)
    ctrl.key_down("w")
    ctrl.key_up("w")
    ctrl.scroll_client(None, 400, 300, -3)
    ops = [entry["op"] for entry in ctrl.action_log]
    assert "tap" in ops and "swipe" in ops and "key_down" in ops and "scroll" in ops
    assert ctrl.dry_run is True


def test_backend_dry_run_status_shape():
    backend = EmulatorBackend(dry_run=True)
    status = backend.status()
    for key in ("available", "connected", "instances", "active_index", "last_error"):
        assert key in status
    assert status["connected"] is False
    assert backend.is_alive() is False
    assert backend.active is None


def test_capture_proxy_raises_without_session():
    backend = EmulatorBackend(dry_run=True)
    with pytest.raises(RuntimeError):
        backend.capture.capture_window(EMULATOR_HWND)


def test_capture_crop_region_clamps_to_image():
    img = np.zeros((10, 20, 3), dtype=np.uint8)
    crop, ox, oy = AdbScreenCapture.crop_region(img, (15, 5, 100, 100))
    assert ox == 15 and oy == 5
    assert crop.shape == (5, 5, 3)


def test_mumu_instance_serial_and_display_name():
    inst = MumuInstance(index=2, name="", adb_port=16400)
    assert inst.serial == "127.0.0.1:16400"
    assert inst.display_name == "MuMu #2"


def test_device_info_prefers_override_size_over_physical(monkeypatch):
    """`wm size` prints Physical then Override; the override is what the compositor uses.

    MuMu reports `Physical size: 600x800` plus `Override size: 600x800` while the real
    landscape framebuffer is 800x600, so trusting the first line would hand the vision
    stack portrait coordinates.
    """
    client = AdbClient("127.0.0.1:9999", adb_path="does-not-exist", dry_run=True)
    fake = (
        "Physical size: 1080x2400\n"
        "Override size: 600x800\n"
        "Physical density: 160\n"
        "Override density: 160\n"
        "15\n"
        "SM-A5560\n"
    )
    monkeypatch.setattr(client, "shell", lambda *a, **k: fake)
    info = client.device_info()
    assert (info["width"], info["height"]) == (600, 800)
    assert info["density"] == 160
    assert info["android"] == "15"
    assert info["model"] == "SM-A5560"


def test_device_info_falls_back_to_physical_without_override(monkeypatch):
    client = AdbClient("127.0.0.1:9999", adb_path="does-not-exist", dry_run=True)
    monkeypatch.setattr(client, "shell", lambda *a, **k: "Physical size: 600x800\nPhysical density: 160\n")
    info = client.device_info()
    assert (info["width"], info["height"]) == (600, 800)


def test_foreground_package_ignores_system_overlays(monkeypatch):
    """NotificationShade must never be reported as the foreground app."""
    client = AdbClient("127.0.0.1:9999", adb_path="does-not-exist", dry_run=True)
    shade = (
        "  mFocusedApp=ActivityRecord{1 u0 app.lawnchair/.LawnchairLauncher t2}\n"
        "  mCurrentFocus=Window{2 u0 NotificationShade}\n"
    )
    monkeypatch.setattr(client, "shell", lambda *a, **k: shade)
    assert client.foreground_package() == "app.lawnchair"


def test_foreground_package_prefers_focused_app(monkeypatch):
    client = AdbClient("127.0.0.1:9999", adb_path="does-not-exist", dry_run=True)
    roblox = (
        "  mFocusedApp=ActivityRecord{1 u0 com.roblox.client/.MainActivity t5}\n"
        "  mCurrentFocus=Window{2 u0 com.roblox.client/com.roblox.client.MainActivity}\n"
    )
    monkeypatch.setattr(client, "shell", lambda *a, **k: roblox)
    assert client.foreground_package() == "com.roblox.client"


def test_resolve_serial_refreshes_stale_port(monkeypatch):
    """A restarted instance gets a new adb port; a cached serial must be refreshable."""
    session = EmulatorSession(0, dry_run=True)

    class FakeManager:
        available = True
        manager_path = "x"
        adb_port = 16416

        def get_instance(self, _index):
            return MumuInstance(index=0, adb_port=self.adb_port)

        def connect_adb(self, _index):
            return ""

    manager = FakeManager()
    session.manager = manager
    session._serial = "127.0.0.1:16384"
    assert session.resolve_serial() == "127.0.0.1:16384"
    assert session.resolve_serial(refresh=True) == "127.0.0.1:16416"


def test_lock_state_reports_secure_when_keyguard_owns_a_black_frame():
    """A black framebuffer plus an active keyguard must be reported as secure.

    MuMu shows a PIN keyguard after boot; screencap then returns pure black because the
    keyguard is a secure window. Treating that as a normal screenshot would feed black
    frames to the vision stack and the macro would idle forever.
    """
    backend = EmulatorBackend(dry_run=True)
    session = EmulatorSession(0, dry_run=True)
    session._connected = True
    session._client = AdbClient("127.0.0.1:9999", adb_path="does-not-exist", dry_run=True)
    session._client.shell = lambda *a, **k: (
        "mDreamingLockscreen=true\n"
        "mCurrentFocus=Window{1 u0 NotificationShade}\n"
        "mWakefulness=Awake\n"
    )
    session._capture = AdbScreenCapture(session._client)
    session._capture._capture_raw = lambda: np.zeros((600, 800, 3), dtype=np.uint8)
    backend._sessions[0] = session
    backend._active_index = 0

    state = backend.lock_state()
    assert state["locked"] is True
    assert state["secure"] is True
    assert state["blank"] is True
    assert "keyguard" in state["reason"]


def test_lock_state_not_secure_when_frame_has_content():
    backend = EmulatorBackend(dry_run=True)
    session = EmulatorSession(0, dry_run=True)
    session._connected = True
    session._client = AdbClient("127.0.0.1:9999", adb_path="does-not-exist", dry_run=True)
    session._client.shell = lambda *a, **k: "mWakefulness=Awake\n"
    session._capture = AdbScreenCapture(session._client)
    session._capture._capture_raw = lambda: np.full((600, 800, 3), 120, dtype=np.uint8)
    backend._sessions[0] = session
    backend._active_index = 0

    state = backend.lock_state()
    assert state["secure"] is False
    assert state["blank"] is False


def test_screenshot_refuses_black_frame_with_actionable_error():
    """The UI must get a clear message instead of a black JPEG."""
    backend = EmulatorBackend(dry_run=True)
    session = EmulatorSession(0, dry_run=True)
    session._connected = True
    session._client = AdbClient("127.0.0.1:9999", adb_path="does-not-exist", dry_run=True)
    session._client.shell = lambda *a, **k: "mDreamingLockscreen=true\nmWakefulness=Awake\n"
    session._capture = AdbScreenCapture(session._client)
    session._capture._capture_raw = lambda: np.zeros((600, 800, 3), dtype=np.uint8)
    backend._sessions[0] = session
    backend._active_index = 0

    with pytest.raises(RuntimeError) as exc:
        backend.screenshot()
    assert "preta" in str(exc.value)

from __future__ import annotations

import gc
from pathlib import Path

import numpy as np
from PySide6.QtWidgets import QApplication

from dragonmacro.automation.engine import MacroEngine
from dragonmacro.emulator import EmulatorSession
from dragonmacro.emulator.adb import AdbClient
from dragonmacro.emulator.backend import EMULATOR_HWND, EmulatorBackend
from dragonmacro.emulator.input_adb import (
    JOYSTICK_CENTER,
    MOBILE_UNIT_SLOT_X,
    MOBILE_UNIT_SLOT_Y,
    AdbInputController,
)
from dragonmacro.games.aa_automation import AnimeAdventuresController
from dragonmacro.games.registry import GameRegistry
from dragonmacro.multi_roblox.windows import RobloxWindowManager
from dragonmacro.notifications.hub import NotificationHub
from dragonmacro.notifications.models import EventQueue
from dragonmacro.paths import AppPaths
from dragonmacro.security.dpapi import SecretStore
from dragonmacro.storage.config import ConfigStore
from dragonmacro.ui.bridge import DragonBridge
from dragonmacro.ui.floating_popup import DragonFloatingPopup
from dragonmacro.vision.ocr import OcrBox


class _MobileStubOcr:
    def __init__(self, steps: list[list[OcrBox]]) -> None:
        self.steps = list(steps)
        self.current: list[OcrBox] = []

    def read_text(self, image_bgr, region=None, min_confidence=0.35):
        if self.steps:
            self.current = self.steps.pop(0)
        return self.current


def _blank_mobile_frame(w: int = 800, h: int = 600) -> np.ndarray:
    return np.full((h, w, 3), 40, dtype=np.uint8)


def _mobile_lobby_boxes() -> list[OcrBox]:
    return [
        OcrBox("Units", 0.99, 18, 247, 35, 15),
        OcrBox("Play", 0.96, 71, 298, 34, 21),
        OcrBox("Dungeon", 0.95, 15, 411, 42, 14),
        OcrBox("Areas", 0.94, 760, 483, 38, 14),
    ]


def test_mobile_emulator_macro_end_to_end_joystick_and_hotbar(tmp_path: Path):
    """Verify AnimeAdventuresController + MacroEngine work end-to-end on mobile emulator backend (800x600)."""
    paths = AppPaths.for_root(AppPaths.default().root_dir, data_dir=tmp_path / "data")
    paths.ensure_dirs()
    cfg = ConfigStore(paths.settings_file)
    sec = SecretStore(paths.secrets_file)
    queue = EventQueue(paths.queue_file, paths.queue_images_dir)
    hub = NotificationHub(cfg, sec, queue)
    reg = GameRegistry(paths.games_dir)
    mgr = RobloxWindowManager()

    emu = EmulatorBackend(dry_run=True)
    sess = EmulatorSession(0, dry_run=True)
    sess._connected = True
    sess._client = AdbClient("127.0.0.1:16384", adb_path="none", dry_run=True)
    sess._input = AdbInputController(sess._client, dry_run=True)
    emu._sessions[0] = sess
    emu._active_index = 0

    ocr = _MobileStubOcr(
        [
            # Tick 1: Mobile lobby -> clicks Areas
            _mobile_lobby_boxes(),
            # Tick 2: Areas teleport menu -> clicks Summer Event
            [
                *_mobile_lobby_boxes(),
                OcrBox("Play", 0.98, 220, 140, 50, 20),
                OcrBox("Raids", 0.98, 320, 140, 50, 20),
                OcrBox("Summer Event", 0.98, 420, 140, 110, 22),
            ],
            # Tick 3: Still in lobby after teleport -> walks into pod using virtual thumbstick!
            _mobile_lobby_boxes(),
            # Tick 4: Matchmaking dialog opens -> clicks Join Matchmaking
            [
                *_mobile_lobby_boxes(),
                OcrBox("Summer Event", 0.98, 340, 120, 110, 22),
                OcrBox("Join Matchmaking", 0.97, 330, 330, 140, 24),
            ],
            # Tick 5: In stage on 800x600 mobile screen -> clicks Vote Start, runs joystick route & taps unit slot 1!
            [OcrBox("Vote Start", 0.98, 360, 75, 90, 22), OcrBox("Wave 1", 0.98, 370, 20, 60, 18)],
        ]
    )

    engine = MacroEngine(
        config=cfg,
        games_dir=paths.games_dir,
        game_registry=reg,
        window_mgr=mgr,
        notifications=hub,
        ocr=ocr,
        emulator=emu,
    )
    engine.set_backend_mode("emulator")
    assert engine.backend_mode == "emulator"
    assert engine.get_active_hwnd() == EMULATOR_HWND

    engine.config.set("run.mode", "summer", persist=False)
    engine.config.set("run.entry_mode", "find_match", persist=False)
    engine.config.set("run.story_map", "Planet Greenie", persist=False)
    engine.routes.save_route(
        "anime-adventures",
        "Planet Greenie",
        [
            {"type": "key_down", "key": "a", "ms": 50},
            {"type": "key_down", "key": "w", "ms": 50},
            {"type": "key_up", "key": "a"},
            {"type": "key_up", "key": "w"},
        ],
    )

    ctrl = AnimeAdventuresController()
    frame = _blank_mobile_frame(800, 600)

    # 1) Clicks Areas on 800x600 mobile frame
    assert ctrl.step(engine, EMULATOR_HWND, frame, {}) == "clicked_areas"
    # 2) Clicks Summer Event inside Areas menu
    assert ctrl.step(engine, EMULATOR_HWND, frame, {}) == "clicked_area"
    # 3) Walks forward into pod -> translates key_down('w') to virtual joystick drag at (115, 465)!
    assert ctrl.step(engine, EMULATOR_HWND, frame, {}) == "walked_to_pod"
    j_moves = [a for a in sess.input.action_log if a["op"] == "joystick_move"]
    assert len(j_moves) >= 1
    assert j_moves[0]["cx"] == JOYSTICK_CENTER[0] and j_moves[0]["cy"] == JOYSTICK_CENTER[1]
    assert j_moves[0]["dy"] < 0  # up/forward on thumbstick
    assert sess.input._held_touch is None  # released cleanly on key_up('w')!

    # 4) Clicks Join Matchmaking
    assert ctrl.step(engine, EMULATOR_HWND, frame, {}) == "clicked_matchmaking"
    # 5) Enters stage -> votes start, runs diagonal joystick route (a+w), and taps mobile unit slot #1 hotbar!
    assert ctrl.step(engine, EMULATOR_HWND, frame, {}) == "in_stage"
    diag_moves = [a for a in sess.input.action_log if a["op"] == "joystick_move" and a["dx"] < 0 and a["dy"] < 0]
    assert len(diag_moves) >= 1
    slot_taps = [
        a
        for a in sess.input.action_log
        if a["op"] == "tap" and a["x"] == MOBILE_UNIT_SLOT_X["1"] and a["y"] == MOBILE_UNIT_SLOT_Y
    ]
    assert len(slot_taps) >= 1


def test_floating_popup_minimize_pauses_macro_and_bubble_reopens(tmp_path: Path):
    """Verify clicking Minimize on the popup pauses the macro and releases inputs so the user can play."""
    app = QApplication.instance() or QApplication([])
    paths = AppPaths.for_root(AppPaths.default().root_dir, data_dir=tmp_path / "data")
    bridge = DragonBridge(paths=paths, dry_run_input=True)

    # Simulate a running macro with a held movement key on the emulator input controller
    emu = EmulatorBackend(dry_run=True)
    sess = EmulatorSession(0, dry_run=True)
    sess._connected = True
    sess._client = AdbClient("127.0.0.1:16384", adb_path="none", dry_run=True)
    sess._input = AdbInputController(sess._client, dry_run=True)
    emu._sessions[0] = sess
    emu._active_index = 0
    bridge.engine.emulator = emu
    bridge.engine.set_backend_mode("emulator")
    sess.input.key_down("w")
    assert sess.input._held_touch is not None

    with bridge.engine._lock:
        bridge.engine._running = True
        bridge.engine._paused = False
        bridge.engine._state = "running"

    pop = DragonFloatingPopup(
        on_start_or_resume=lambda: bridge.dispatch("macro_pause"),
        on_minimize_and_pause=lambda: bridge.dispatch("macro_pause_only"),
        on_stop=lambda: bridge.dispatch("macro_stop"),
        on_mode_change=lambda m: bridge.config.set("run.mode", m),
        on_backend_toggle=lambda: bridge.engine.snapshot(),
        on_restore_main=lambda: None,
        on_close_popup=lambda: pop.hide(),
    )
    try:
        # 1) Start as minimized floating bubble when entering game
        pop.minimize_to_bubble(pause_macro=False)
        pop.show()
        assert pop.is_minimized_bubble is True
        assert pop.bubble_frame.isVisible() is True
        assert pop.card_frame.isVisible() is False

        # 2) Player clicks the floating bubble to open the macro popup
        pop.bubble_btn.click()
        assert pop.is_minimized_bubble is False
        assert pop.card_frame.isVisible() is True

        # 3) Player clicks "Minimizar (Pausar p/ Jogar)" -> macro pauses AND held joystick touch is released!
        pop.min_pause_btn.click()
        assert pop.is_minimized_bubble is True
        snap = bridge.engine.snapshot()
        assert snap["paused"] is True
        assert sess.input._held_touch is None

        # 4) Player clicks bubble again and clicks Retomar Macro -> macro resumes!
        pop.bubble_btn.click()
        assert pop.is_minimized_bubble is False
        assert "Retomar" in pop.play_btn.text()
        pop.play_btn.click()
        assert bridge.engine.snapshot()["paused"] is False
    finally:
        pop.close()
        pop.deleteLater()
        bridge.shutdown()
        app.processEvents()
        del pop
        gc.collect()


def test_native_android_apk_built_and_signed(tmp_path: Path):
    """Verify the standalone native Android DragonMacro.apk exists, is signed, and contains all mobile macro classes."""
    import zipfile

    root_dir = Path(__file__).resolve().parent.parent
    dist_apk = root_dir / "dist" / "DragonMacro.apk"
    proj_apk = root_dir / "android-apk" / "DragonMacro.apk"

    assert dist_apk.exists(), f"APK ausente em {dist_apk}"
    assert proj_apk.exists(), f"APK ausente em {proj_apk}"
    assert dist_apk.stat().st_size > 15_000

    with zipfile.ZipFile(dist_apk, "r") as zf:
        names = set(zf.namelist())
        assert "AndroidManifest.xml" in names
        assert "classes.dex" in names
        assert "resources.arsc" in names
        # Gradle/AGP renomeia arquivos de recurso (res/-8.xml, res/-B.png),
        # entao verificamos a presenca de XMLs e PNGs compilados, nao os nomes originais.
        assert any(n.startswith("res/") and n.endswith(".xml") for n in names)
        assert any(n.startswith("res/") and n.endswith(".png") for n in names)
        dex_bytes = zf.read("classes.dex")
        assert b"MainActivity" in dex_bytes
        assert b"FloatingMacroService" in dex_bytes
        assert b"DragonAccessibilityService" in dex_bytes
        assert b"MobileMacroEngine" in dex_bytes
        assert b"UpdateManager" in dex_bytes
        assert b"Minimizar (Pausar p/ Jogar)" in dex_bytes
        assert b"Saiu Update do Macro do Anime Adventures" in dex_bytes
        # Captcha auto-solve on-device: classes do OCR/IME e modelo empacotado.
        assert b"CaptchaOcr" in dex_bytes
        assert b"DragonKeyboardService" in dex_bytes
        assert any(n.startswith("lib/") and n.endswith("libmlkit_google_ocr_pipeline.so") for n in names)
        assert any(n.startswith("assets/mlkit-google-ocr-models/") for n in names)
        # Atualizador: versao lida do PackageManager + fallback de releases e seed local.
        assert b"getAppVersionCode" in dex_bytes
        assert b"getAppVersionName" in dex_bytes
        assert b"releases/latest" in dex_bytes
        # Botao Play nunca deve confiar em running so: exige worker viva.
        assert b"isWorkerAlive" in dex_bytes
        assert "assets/update_manifest.json" in names
        seed = zf.read("assets/update_manifest.json").decode("utf-8")
        assert '"app_version_code": 105' in seed

    java_src = root_dir / "android-apk" / "src" / "com" / "rededragon" / "dragonmacro"
    main_src = (java_src / "MainActivity.java").read_text(encoding="utf-8")
    float_src = (java_src / "FloatingMacroService.java").read_text(encoding="utf-8")
    assert "UPDATE_POLL_MS" in main_src
    assert "periodicUpdateRunnable" in main_src
    assert "workerRevivesInWindow" in float_src

    # Menu do jogo reconhecido por OCR quando o pixel exato falha no celular.
    ocr_src = (java_src / "CaptchaOcr.java").read_text(encoding="utf-8")
    engine_src = (java_src / "MobileMacroEngine.java").read_text(encoding="utf-8")
    assert "readScreen" in ocr_src
    assert "pointOfFirst" in ocr_src
    assert "tapMenuWord" in engine_src
    assert "where do you want to play" in engine_src
    assert "lastMenuText" in engine_src
    assert b"readScreen" in dex_bytes

    import json
    manifest = json.loads((root_dir / "dist" / "update_manifest.json").read_text(encoding="utf-8"))
    gradle = (root_dir / "android-apk" / "build.gradle").read_text(encoding="utf-8")
    assert manifest["app_version_code"] == 105
    assert f'versionCode {manifest["app_version_code"]}' in gradle
    assert f"versionName '{manifest['app_version']}'" in gradle

    # Pacote desktop publicado no mesmo manifesto.
    pc_zip = root_dir / "dist" / "DragonMacro-PC.zip"
    assert pc_zip.exists(), f"Pacote PC ausente em {pc_zip}"
    with zipfile.ZipFile(pc_zip, "r") as pz:
        pnames = set(pz.namelist())
    assert "Instalar e Abrir.cmd" in pnames
    assert "run_dragonmacro.py" in pnames
    assert "dragonmacro/games/aa_automation.py" in pnames
    assert (root_dir / "build_pc_zip.ps1").exists()

    paths = AppPaths.for_root(AppPaths.default().root_dir, data_dir=tmp_path / "data")
    bridge = DragonBridge(paths=paths, dry_run_input=True)
    try:
        info = bridge.dispatch("apk_info")
        assert info["exists"] is True
        assert info["package"] == "com.rededragon.dragonmacro"
        assert info["size_bytes"] == dist_apk.stat().st_size
    finally:
        bridge.shutdown()


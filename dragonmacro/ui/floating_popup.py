"""In-game floating popup mini-menu (Mod-Menu style bubble + compact popup card).

When minimized to the floating bubble, the macro automatically pauses and releases inputs
so the player can play normally. Clicking the bubble opens the simple macro popup.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable

from PySide6.QtCore import QPoint, QSize, Qt
from PySide6.QtGui import QIcon, QPixmap
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from dragonmacro.games.anime_adventures import AA_MODES

_POPUP_QSS = """
QFrame#bubbleFrame {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 rgba(22, 18, 40, 242), stop:1 rgba(12, 10, 24, 242));
    border: 1.5px solid rgba(139, 92, 246, 200);
    border-radius: 22px;
}
QFrame#cardFrame {
    background: rgba(15, 12, 29, 245);
    border: 1.5px solid rgba(139, 92, 246, 185);
    border-radius: 16px;
}
QLabel {
    color: #f1effa;
    font-family: "Segoe UI", sans-serif;
}
QLabel#titleLbl {
    font-size: 13px;
    font-weight: 700;
    color: #f1effa;
}
QLabel#subLbl {
    font-size: 11px;
    color: #a19cb8;
}
QLabel#statusBadge {
    font-size: 10.5px;
    font-weight: 700;
    padding: 3px 8px;
    border-radius: 9px;
    background: rgba(255, 255, 255, 22);
    color: #e2e8f0;
}
QComboBox {
    background: rgba(8, 7, 16, 230);
    border: 1px solid rgba(255, 255, 255, 38);
    border-radius: 8px;
    padding: 5px 9px;
    color: #f1effa;
    font-size: 12px;
}
QComboBox QAbstractItemView {
    background: #141026;
    color: #f1effa;
    selection-background-color: #6d28d9;
}
QPushButton {
    background: rgba(255, 255, 255, 18);
    border: 1px solid rgba(255, 255, 255, 32);
    border-radius: 9px;
    padding: 7px 11px;
    color: #f1effa;
    font-size: 12px;
    font-weight: 600;
}
QPushButton:hover {
    background: rgba(255, 255, 255, 34);
}
QPushButton#playBtn {
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #10b981, stop:1 #059669);
    border: 1px solid rgba(52, 211, 153, 160);
    color: #ffffff;
    font-size: 12.5px;
    font-weight: 700;
    padding: 8px 12px;
}
QPushButton#playBtn:hover {
    background: #34d399;
}
QPushButton#minPauseBtn {
    background: rgba(251, 191, 36, 38);
    border: 1px solid rgba(251, 191, 36, 135);
    color: #fde68a;
    font-size: 12px;
    font-weight: 700;
    padding: 5px 10px;
    min-height: 20px;
}
QPushButton#minPauseBtn:hover {
    background: rgba(251, 191, 36, 68);
}
QPushButton#stopBtn {
    background: rgba(248, 113, 113, 38);
    border: 1px solid rgba(248, 113, 113, 120);
    color: #fecaca;
}
QPushButton#stopBtn:hover {
    background: rgba(248, 113, 113, 72);
}
QPushButton#bubbleBtn {
    background: transparent;
    border: none;
    color: #f1effa;
    font-size: 12px;
    font-weight: 700;
    padding: 4px 10px;
}
"""


class DragonFloatingPopup(QWidget):
    """Always-on-top floating in-game macro popup with 1-click minimize-to-pause bubble."""

    def __init__(
        self,
        *,
        on_start_or_resume: Callable[[], dict[str, Any]],
        on_minimize_and_pause: Callable[[], dict[str, Any]],
        on_stop: Callable[[], dict[str, Any]],
        on_mode_change: Callable[[str], None],
        on_backend_toggle: Callable[[], dict[str, Any]],
        on_restore_main: Callable[[], None],
        on_close_popup: Callable[[], None],
        icon: QIcon | None = None,
    ) -> None:
        super().__init__(None)
        self._on_start_or_resume = on_start_or_resume
        self._on_minimize_and_pause = on_minimize_and_pause
        self._on_stop = on_stop
        self._on_mode_change = on_mode_change
        self._on_backend_toggle = on_backend_toggle
        self._on_restore_main = on_restore_main
        self._on_close_popup = on_close_popup

        self.setWindowTitle("DragonMacro • Popup")
        if icon is not None:
            self.setWindowIcon(icon)
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setStyleSheet(_POPUP_QSS)

        self._minimized_bubble: bool = False
        self._drag_offset: QPoint | None = None
        self._updating_ui: bool = False

        root = QVBoxLayout(self)
        root.setContentsMargins(4, 4, 4, 4)
        root.setSpacing(0)

        assets_dir = Path(__file__).resolve().parent / "static" / "assets"
        logo_file = assets_dir / "dragon_logo.png"
        cover_file = assets_dir / "dragon_cover.png"

        # --- State 1: Minimized Floating Bubble (when player is playing manually) ---
        self.bubble_frame = QFrame(self)
        self.bubble_frame.setObjectName("bubbleFrame")
        b_layout = QHBoxLayout(self.bubble_frame)
        b_layout.setContentsMargins(10, 6, 10, 6)
        b_layout.setSpacing(6)

        self.bubble_btn = QPushButton("Dragon • Abrir Macro", self.bubble_frame)
        self.bubble_btn.setObjectName("bubbleBtn")
        if logo_file.exists():
            self.bubble_btn.setIcon(QIcon(str(logo_file)))
            self.bubble_btn.setIconSize(QSize(22, 22))
        self.bubble_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.bubble_btn.clicked.connect(self.expand_popup)
        b_layout.addWidget(self.bubble_btn)
        root.addWidget(self.bubble_frame)

        # --- State 2: Expanded Simple Popup Menu ---
        self.card_frame = QFrame(self)
        self.card_frame.setObjectName("cardFrame")
        c_layout = QVBoxLayout(self.card_frame)
        c_layout.setContentsMargins(14, 12, 14, 12)
        c_layout.setSpacing(8)

        if cover_file.exists():
            self.cover_lbl = QLabel(self.card_frame)
            raw_cov = QPixmap(str(cover_file))
            scaled = raw_cov.scaled(
                278, 77, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation
            )
            self.cover_lbl.setPixmap(scaled)
            self.cover_lbl.setFixedSize(278, 77)
            c_layout.addWidget(self.cover_lbl)

        head_row = QHBoxLayout()
        head_row.setSpacing(6)
        if logo_file.exists():
            self.logo_lbl = QLabel(self.card_frame)
            self.logo_lbl.setPixmap(
                QPixmap(str(logo_file)).scaled(
                    22, 22, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation
                )
            )
            head_row.addWidget(self.logo_lbl)
        self.title_lbl = QLabel("DragonMacro", self.card_frame)
        self.title_lbl.setObjectName("titleLbl")
        self.status_badge = QLabel("PRONTO", self.card_frame)
        self.status_badge.setObjectName("statusBadge")
        head_row.addWidget(self.title_lbl)
        head_row.addStretch(1)
        head_row.addWidget(self.status_badge)
        c_layout.addLayout(head_row)

        self.action_lbl = QLabel("Aguardando comando no jogo", self.card_frame)
        self.action_lbl.setObjectName("subLbl")
        c_layout.addWidget(self.action_lbl)

        # Mode & Backend row
        mode_row = QHBoxLayout()
        mode_row.setSpacing(6)
        self.mode_combo = QComboBox(self.card_frame)
        for m in AA_MODES:
            self.mode_combo.addItem(m["label"], m["id"])
        self.mode_combo.currentIndexChanged.connect(self._handle_mode_combo)
        self.backend_btn = QPushButton("Alvo: PC", self.card_frame)
        self.backend_btn.setToolTip("Alternar entre Roblox PC e Mobile/Emulador (ADB)")
        self.backend_btn.clicked.connect(self._handle_backend_btn)
        mode_row.addWidget(self.mode_combo, stretch=1)
        mode_row.addWidget(self.backend_btn)
        c_layout.addLayout(mode_row)

        # Scoreboard strip
        self.score_lbl = QLabel("Vitórias: 0   •   Derrotas: 0   •   Partidas: 0", self.card_frame)
        self.score_lbl.setObjectName("subLbl")
        c_layout.addWidget(self.score_lbl)

        # Primary Start / Resume button
        self.play_btn = QPushButton("▶ Iniciar Macro", self.card_frame)
        self.play_btn.setObjectName("playBtn")
        self.play_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.play_btn.clicked.connect(self._handle_play_click)
        c_layout.addWidget(self.play_btn)

        # Minimize & Auto-Pause button (so player can play normally!)
        self.min_pause_btn = QPushButton("— Minimizar (Pausar p/ Jogar)", self.card_frame)
        self.min_pause_btn.setObjectName("minPauseBtn")
        self.min_pause_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.min_pause_btn.clicked.connect(lambda: self.minimize_to_bubble(pause_macro=True))
        c_layout.addWidget(self.min_pause_btn)

        # Bottom controls: Stop, Full Panel, Close
        bot_row = QHBoxLayout()
        bot_row.setSpacing(6)
        self.stop_btn = QPushButton("⏹ Parar", self.card_frame)
        self.stop_btn.setObjectName("stopBtn")
        self.stop_btn.clicked.connect(self._handle_stop_click)

        self.full_btn = QPushButton("↗ Painel", self.card_frame)
        self.full_btn.setToolTip("Voltar para a janela completa do DragonMacro")
        self.full_btn.clicked.connect(self._on_restore_main)

        self.close_btn = QPushButton("✕ Fechar", self.card_frame)
        self.close_btn.setToolTip("Parar macro e fechar menu popup")
        self.close_btn.clicked.connect(self._handle_close_click)

        bot_row.addWidget(self.stop_btn)
        bot_row.addWidget(self.full_btn)
        bot_row.addWidget(self.close_btn)
        c_layout.addLayout(bot_row)

        root.addWidget(self.card_frame)
        self._apply_view_mode()

    @property
    def is_minimized_bubble(self) -> bool:
        return self._minimized_bubble

    def _apply_view_mode(self) -> None:
        if self._minimized_bubble:
            self.card_frame.hide()
            self.bubble_frame.show()
            self.setFixedSize(215, 50)
        else:
            self.bubble_frame.hide()
            self.card_frame.show()
            self.setFixedSize(315, 372)

    def minimize_to_bubble(self, *, pause_macro: bool = True) -> dict[str, Any]:
        """Collapse popup to small floating button and pause macro so user can play freely."""
        snap: dict[str, Any] = {}
        if pause_macro:
            snap = self._on_minimize_and_pause() or {}
        self._minimized_bubble = True
        self._apply_view_mode()
        if snap:
            self.sync_state(snap)
        return self.status()

    def expand_popup(self) -> dict[str, Any]:
        """Expand the floating bubble back into the full simple popup card."""
        self._minimized_bubble = False
        self._apply_view_mode()
        self.show()
        self.raise_()
        return self.status()

    def _handle_play_click(self) -> None:
        snap = self._on_start_or_resume()
        if isinstance(snap, dict):
            self.sync_state(snap)

    def _handle_stop_click(self) -> None:
        snap = self._on_stop()
        if isinstance(snap, dict):
            self.sync_state(snap)

    def _handle_close_click(self) -> None:
        self._on_close_popup()

    def _handle_mode_combo(self, idx: int) -> None:
        if self._updating_ui or idx < 0:
            return
        mode_id = str(self.mode_combo.itemData(idx) or "dungeon")
        self._on_mode_change(mode_id)

    def _handle_backend_btn(self) -> None:
        snap = self._on_backend_toggle()
        if isinstance(snap, dict):
            self.sync_state(snap)

    def sync_state(self, snap: dict[str, Any], current_mode: str | None = None) -> None:
        running = bool(snap.get("running"))
        paused = bool(snap.get("paused"))
        backend = str(snap.get("backend") or "pc")
        action = str(snap.get("action") or "Pronto")
        stats = snap.get("stats") or {}

        if running and not paused:
            self.status_badge.setText("RODANDO")
            self.status_badge.setStyleSheet("background:rgba(16,185,129,55);color:#6ee7b7;font-weight:700;padding:3px 8px;border-radius:9px;")
            self.play_btn.setText("⏸ Pausar Macro")
            self.bubble_btn.setText("🐉 Dragon • Rodando (Abrir)")
        elif running and paused:
            self.status_badge.setText("PAUSADO (LIVRE)")
            self.status_badge.setStyleSheet("background:rgba(251,191,36,55);color:#fde68a;font-weight:700;padding:3px 8px;border-radius:9px;")
            self.play_btn.setText("▶ Retomar Macro")
            self.bubble_btn.setText("🐉 Dragon • Pausado (Abrir)")
        else:
            self.status_badge.setText("PRONTO")
            self.status_badge.setStyleSheet("background:rgba(255,255,255,22);color:#e2e8f0;font-weight:700;padding:3px 8px;border-radius:9px;")
            self.play_btn.setText("▶ Iniciar Macro")
            self.bubble_btn.setText("🐉 Dragon • Abrir Macro")

        self.action_lbl.setText(action)
        self.backend_btn.setText("Alvo: Mobile" if backend == "emulator" else "Alvo: PC")
        self.score_lbl.setText(
            f"Vitórias: {stats.get('wins', 0)}   •   Derrotas: {stats.get('losses', 0)}   •   Partidas: {stats.get('runs', 0)}"
        )

        if current_mode:
            self._updating_ui = True
            try:
                for i in range(self.mode_combo.count()):
                    if self.mode_combo.itemData(i) == current_mode:
                        self.mode_combo.setCurrentIndex(i)
                        break
            finally:
                self._updating_ui = False

    def status(self) -> dict[str, Any]:
        return {
            "visible": self.isVisible(),
            "minimized_bubble": self._minimized_bubble,
            "width": self.width(),
            "height": self.height(),
        }

    # --- Allow dragging the floating popup or bubble anywhere on screen ---
    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_offset = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        if self._drag_offset is not None and (event.buttons() & Qt.MouseButton.LeftButton):
            self.move(event.globalPosition().toPoint() - self._drag_offset)
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        self._drag_offset = None
        super().mouseReleaseEvent(event)

"""Transparent click-through overlay rendered over Roblox client area to preview placement spots."""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import QWidget

from dragonmacro.multi_roblox.windows import RobloxWindowManager


class PlacementOverlay(QWidget):
    """Frameless click-through window showing numbered unit placement circles over Roblox."""

    def __init__(self) -> None:
        super().__init__(None)
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowTransparentForInput
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self._spots: list[dict[str, Any]] = []
        self._target_hwnd: int | None = None

    def set_spots(self, spots: list[dict[str, Any]]) -> None:
        self._spots = list(spots or [])
        self.update()

    def sync_to_roblox(self, hwnd: int | None, visible: bool) -> bool:
        self._target_hwnd = hwnd
        if not visible or not hwnd or not RobloxWindowManager.is_valid_window(hwnd):
            self.hide()
            return False
        crect = RobloxWindowManager.get_client_rect_screen(hwnd)
        if not crect:
            self.hide()
            return False
        cx, cy, cw, ch = crect
        if cw <= 0 or ch <= 0:
            self.hide()
            return False
        self.setGeometry(cx, cy, cw, ch)
        if not self.isVisible():
            self.show()
        self.raise_()
        self.update()
        return True

    def paintEvent(self, event) -> None:  # noqa: N802
        if not self._spots:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        font = QFont("Segoe UI", 9, QFont.Weight.Bold)
        painter.setFont(font)

        sx = self.width() / 800.0
        sy = self.height() / 599.0

        for idx, spot in enumerate(self._spots, start=1):
            px = int(round(float(spot.get("x", 400)) * sx))
            py = int(round(float(spot.get("y", 300)) * sy))
            kind = str(spot.get("kind", "ground"))
            slot = int(spot.get("unit_slot", 1))

            color = QColor("#fbbf24") if kind == "hill" else QColor("#a78bfa")
            fill = QColor(color.red(), color.green(), color.blue(), 65)
            painter.setPen(QPen(color, 2))
            painter.setBrush(fill)
            painter.drawEllipse(px - 14, py - 14, 28, 28)

            painter.setPen(QColor("#ffffff"))
            painter.drawText(px - 16, py - 14, 32, 28, Qt.AlignmentFlag.AlignCenter, f"{idx}·U{slot}")

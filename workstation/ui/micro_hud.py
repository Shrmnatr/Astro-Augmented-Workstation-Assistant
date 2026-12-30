# -*- coding: utf-8 -*-
"""
workstation/ui/micro_hud.py
Sleek, frameless, translucent always-on-top Micro HUD pill for full-screen
control (drag anywhere, snap to corners, live hand state Blue/Orange,
last command readout, compact preview toggle, and 1-click expand).
"""

from typing import Optional

from PySide6.QtCore import QPoint, Qt, Signal
from PySide6.QtGui import QColor, QImage, QPainter, QPainterPath, QPixmap
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from workstation.ui.theme import PALETTE


class MicroHUD(QWidget):
    """Floating translucent full-screen control pill."""

    expand_requested = Signal()
    hand_toggle_requested = Signal()
    voice_toggle_requested = Signal()
    astro_requested = Signal()

    def __init__(self, parent: Optional[QWidget] = None, opacity: float = 0.90):
        super().__init__(parent)
        self.setWindowTitle("Augmented Workstation — Micro HUD")
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self._opacity = max(0.45, min(1.0, opacity))
        self.setWindowOpacity(self._opacity)
        self._drag_pos: Optional[QPoint] = None
        self._hand_active = False
        self._show_preview = False

        self._build_ui()
        self.resize(340, 84)

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(10, 8, 10, 8)
        root.setSpacing(6)

        row = QHBoxLayout()
        row.setSpacing(8)

        self.dot_lbl = QLabel("●")
        self.dot_lbl.setStyleSheet(f"color: {PALETTE['warn']}; font-size: 14px; font-weight: bold;")
        row.addWidget(self.dot_lbl)

        text_col = QVBoxLayout()
        text_col.setSpacing(0)
        self.title_lbl = QLabel("Hand Mouse • Paused")
        self.title_lbl.setStyleSheet("font-size: 12px; font-weight: 700; color: #F2F5F9;")
        self.sub_lbl = QLabel("Ready • Drag to move")
        self.sub_lbl.setStyleSheet("font-size: 10px; color: #8B95A7;")
        text_col.addWidget(self.title_lbl)
        text_col.addWidget(self.sub_lbl)
        row.addLayout(text_col, 1)

        self.hand_btn = self._icon_btn("🖐", "Toggle Hand Mouse")
        self.hand_btn.clicked.connect(self.hand_toggle_requested.emit)
        row.addWidget(self.hand_btn)

        self.voice_btn = self._icon_btn("🎙", "Toggle Voice Commands")
        self.voice_btn.clicked.connect(self.voice_toggle_requested.emit)
        row.addWidget(self.voice_btn)

        self.cam_btn = self._icon_btn("👁", "Toggle Mini Camera Preview")
        self.cam_btn.clicked.connect(self._toggle_preview)
        row.addWidget(self.cam_btn)

        self.astro_btn = self._icon_btn("💬", "Summon Astro Assistant")
        self.astro_btn.clicked.connect(self.astro_requested.emit)
        row.addWidget(self.astro_btn)

        self.expand_btn = self._icon_btn("⤢", "Return to Full Workstation")
        self.expand_btn.setStyleSheet(
            f"QPushButton {{ background: {PALETTE['accent']}; border: none; border-radius: 7px; color: #FFFFFF; padding: 5px 8px; }}"
            f"QPushButton:hover {{ background: {PALETTE['accent_hover']}; }}"
        )
        self.expand_btn.clicked.connect(self.expand_requested.emit)
        row.addWidget(self.expand_btn)

        root.addLayout(row)

        self.preview_lbl = QLabel()
        self.preview_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview_lbl.setFixedHeight(140)
        self.preview_lbl.setStyleSheet("background: #0A0C10; border-radius: 8px;")
        self.preview_lbl.setVisible(False)
        root.addWidget(self.preview_lbl)

    def _icon_btn(self, text: str, tooltip: str) -> QPushButton:
        b = QPushButton(text)
        b.setToolTip(tooltip)
        b.setFixedSize(30, 30)
        b.setCursor(Qt.CursorShape.PointingHandCursor)
        b.setStyleSheet(
            f"QPushButton {{ background: rgba(28,34,48,220); border: 1px solid {PALETTE['border']}; border-radius: 7px; font-size: 13px; padding: 0; }}"
            f"QPushButton:hover {{ border-color: {PALETTE['accent']}; background: rgba(77,141,255,40); }}"
        )
        return b

    def _toggle_preview(self):
        self._show_preview = not self._show_preview
        self.preview_lbl.setVisible(self._show_preview)
        self.resize(340, 232 if self._show_preview else 84)

    def update_state(self, hand_active: bool, status_text: str, sub_text: str = "") -> None:
        self._hand_active = hand_active
        color = PALETTE["accent"] if hand_active else PALETTE["warn"]
        self.dot_lbl.setStyleSheet(f"color: {color}; font-size: 14px; font-weight: bold;")
        self.title_lbl.setText(status_text)
        if sub_text:
            self.sub_lbl.setText(sub_text[:48])
        self.update()

    def update_preview_rgb(self, qimg: QImage) -> None:
        if not self._show_preview or not self.isVisible():
            return
        pix = QPixmap.fromImage(qimg).scaled(
            self.preview_lbl.width(),
            self.preview_lbl.height(),
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.FastTransformation,
        )
        self.preview_lbl.setPixmap(pix)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        path = QPainterPath()
        path.addRoundedRect(1, 1, self.width() - 2, self.height() - 2, 14, 14)
        p.fillPath(path, QColor(16, 19, 25, 236))
        border_col = QColor(PALETTE["accent"] if self._hand_active else PALETTE["border_hover"])
        p.setPen(border_col)
        p.drawPath(path)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_pos = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            event.accept()

    def mouseMoveEvent(self, event):
        if self._drag_pos is not None and event.buttons() & Qt.MouseButton.LeftButton:
            self.move(event.globalPosition().toPoint() - self._drag_pos)
            event.accept()

    def mouseReleaseEvent(self, event):
        self._drag_pos = None

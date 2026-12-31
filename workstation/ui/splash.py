# -*- coding: utf-8 -*-
"""
workstation/ui/splash.py
Compact, modern splash screen for Astraxis Studio (Augmented Workstation).
Uses the new Astraxis Studio logo emblem — separate from Astro AI.
"""

import os
from PySide6.QtCore import Qt
from PySide6.QtGui import QIcon, QPixmap
from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
)

from workstation import APP_NAME, APP_PUBLISHER, APP_SUBTITLE, __version__
from workstation.ui.animated_logo import AnimatedCircuitLogo


def _root_dir() -> str:
    return os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


class SplashDialog(QDialog):
    """Centered compact splash card for Astraxis Studio."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle(f"{APP_NAME} — {APP_SUBTITLE}")
        self.setFixedSize(460, 420)
        self.setWindowFlags(Qt.WindowType.Dialog | Qt.WindowType.WindowTitleHint | Qt.WindowType.WindowCloseButtonHint)

        ico = os.path.join(_root_dir(), "assets", "astraxis-studio.ico")
        if not os.path.exists(ico):
            ico = os.path.join(_root_dir(), "assets", "astraxis.ico")
        if os.path.exists(ico):
            self.setWindowIcon(QIcon(ico))

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)

        card = QFrame()
        card.setStyleSheet(
            "QFrame { background-color: #15171B; border: 1px solid #2B2F36; }"
        )
        cl = QVBoxLayout(card)
        cl.setContentsMargins(36, 30, 36, 26)
        cl.setSpacing(10)
        cl.setAlignment(Qt.AlignmentFlag.AlignCenter)

        logo_path = os.path.join(_root_dir(), "assets", "astraxis-studio-logo.png")
        if os.path.exists(logo_path):
            self.logo_widget = AnimatedCircuitLogo(logo_path, size=188, fps_ms=42, parent=card)
            cl.addWidget(self.logo_widget, alignment=Qt.AlignmentFlag.AlignCenter)
        else:
            self.logo_widget = QLabel()
            self.logo_widget.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self.logo_widget.setStyleSheet("border: none;")
            cl.addWidget(self.logo_widget)

        title = QLabel(APP_NAME.upper())
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        title.setStyleSheet("font-size: 22px; font-weight: 800; color: #FFFFFF; letter-spacing: 2px; border: none;")
        cl.addWidget(title)

        sub = QLabel(APP_SUBTITLE)
        sub.setAlignment(Qt.AlignmentFlag.AlignCenter)
        sub.setStyleSheet("font-size: 13px; font-weight: 600; color: #4D8DFF; border: none;")
        cl.addWidget(sub)

        meta = QLabel(f"by {APP_PUBLISHER}  •  v{__version__}")
        meta.setAlignment(Qt.AlignmentFlag.AlignCenter)
        meta.setStyleSheet("font-family: Consolas; font-size: 10px; color: #9AA1AB; border: none;")
        cl.addWidget(meta)

        cl.addSpacing(10)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(10)
        exit_btn = QPushButton("Exit")
        exit_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        exit_btn.clicked.connect(self.reject)
        btn_row.addWidget(exit_btn)

        launch_btn = QPushButton("Launch Studio")
        launch_btn.setObjectName("PrimaryBtn")
        launch_btn.setDefault(True)
        launch_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        launch_btn.setStyleSheet(
            "QPushButton { background-color: #4D8DFF; border: none; border-radius: 5px; color: #FFFFFF; font-size: 12px; font-weight: 700; padding: 10px 22px; }"
            "QPushButton:hover { background-color: #2563EB; }"
        )
        launch_btn.clicked.connect(self.accept)
        btn_row.addWidget(launch_btn, 1)
        cl.addLayout(btn_row)

        outer.addWidget(card)

# -*- coding: utf-8 -*-
"""
workstation/main.py
Entry point for Astraxis Augmented Workstation v2 (PySide6).
"""

import os
import sys

# Ensure project root is importable when launched from any directory
ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from workstation import APP_NAME, APP_PUBLISHER
from workstation.ui.main_window import MainWindow
from workstation.ui.splash import SplashDialog
from workstation.ui.theme import STYLESHEET


def main():
    QApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setOrganizationName(APP_PUBLISHER)
    app.setStyleSheet(STYLESHEET)

    if "--no-splash" not in sys.argv:
        splash = SplashDialog()
        if not splash.exec():
            sys.exit(0)

    win = MainWindow(start_hardware=("--no-hw" not in sys.argv))
    win.showMaximized()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()

# -*- coding: utf-8 -*-
"""
workstation/ui/theme.py
Authentic Astraxis Labs carbon-dark studio palette (matching the original
Augmented Workstation aesthetic: #0B0C0E bg, #15171B panels, #1A1D23 controls,
#2B2F36 crisp borders, #4D8DFF Datum Blue accent, Consolas telemetry accents).
"""

PALETTE = {
    "bg": "#0B0C0E",
    "surface": "#15171B",
    "surface_alt": "#1A1D23",
    "border": "#2B2F36",
    "border_hover": "#3D444E",
    "text": "#ECEEF0",
    "text_bright": "#FFFFFF",
    "text_muted": "#9AA1AB",
    "accent": "#4D8DFF",
    "accent_hover": "#2563EB",
    "ok": "#34D399",
    "warn": "#FF7A2F",
}

STYLESHEET = f"""
* {{
    font-family: "Segoe UI", sans-serif;
    font-size: 12px;
    color: {PALETTE["text"]};
}}

QMainWindow, QDialog {{
    background-color: {PALETTE["bg"]};
}}

QWidget#TopBar {{
    background-color: {PALETTE["surface"]};
    border-bottom: 1px solid {PALETTE["border"]};
}}

QFrame#Panel {{
    background-color: {PALETTE["surface"]};
    border: 1px solid {PALETTE["border"]};
    border-radius: 6px;
}}

QFrame#Card {{
    background-color: {PALETTE["surface_alt"]};
    border: 1px solid {PALETTE["border"]};
    border-radius: 6px;
}}

QLabel#SectionTitle {{
    font-family: "Consolas", "Segoe UI", monospace;
    font-size: 10px;
    font-weight: 700;
    color: {PALETTE["accent"]};
    letter-spacing: 0.8px;
}}

QLabel#Muted {{
    font-size: 11px;
    color: {PALETTE["text_muted"]};
}}

QLabel#Telemetry {{
    font-family: "Consolas", monospace;
    font-size: 11px;
    color: {PALETTE["text_muted"]};
}}

QTabWidget::pane {{
    border: none;
    background-color: {PALETTE["surface"]};
}}

QTabBar::tab {{
    background-color: {PALETTE["surface_alt"]};
    color: #B8C4D8;
    padding: 8px 11px;
    margin-right: 2px;
    border: 1px solid {PALETTE["border"]};
    border-bottom: none;
    border-top-left-radius: 4px;
    border-top-right-radius: 4px;
    font-size: 11px;
    font-weight: 700;
}}

QTabBar::tab:selected {{
    background-color: {PALETTE["accent"]};
    color: #FFFFFF;
    border-color: {PALETTE["accent"]};
}}

QTabBar::tab:hover:!selected {{
    background-color: #232830;
    color: #FFFFFF;
}}

QPushButton {{
    background-color: {PALETTE["surface_alt"]};
    border: 1px solid {PALETTE["border"]};
    border-radius: 4px;
    padding: 6px 10px;
    font-size: 11px;
    font-weight: 700;
    color: {PALETTE["text"]};
}}

QPushButton:hover {{
    background-color: #242933;
    border-color: {PALETTE["border_hover"]};
}}

QPushButton#PrimaryBtn {{
    background-color: {PALETTE["accent"]};
    border: 1px solid {PALETTE["accent"]};
    color: #FFFFFF;
}}

QPushButton#PrimaryBtn:hover {{
    background-color: {PALETTE["accent_hover"]};
}}

QPushButton#PresetBtn {{
    background-color: {PALETTE["surface_alt"]};
    border: 1px solid {PALETTE["border"]};
    padding: 5px 9px;
    font-size: 11px;
}}

QPushButton#PresetBtn[active="true"] {{
    background-color: {PALETTE["accent"]};
    border-color: {PALETTE["accent"]};
    color: #FFFFFF;
}}

QComboBox, QLineEdit, QSpinBox {{
    background-color: {PALETTE["bg"]};
    border: 1px solid {PALETTE["border"]};
    border-radius: 4px;
    padding: 5px 8px;
    color: {PALETTE["text_bright"]};
}}

QComboBox:hover, QLineEdit:hover, QSpinBox:hover {{
    border-color: {PALETTE["accent"]};
}}

QComboBox QAbstractItemView {{
    background-color: {PALETTE["surface"]};
    border: 1px solid {PALETTE["border"]};
    selection-background-color: {PALETTE["accent"]};
    selection-color: #FFFFFF;
}}

QCheckBox {{
    spacing: 7px;
    color: {PALETTE["text"]};
    font-size: 11px;
}}

QCheckBox::indicator {{
    width: 15px;
    height: 15px;
    border-radius: 3px;
    border: 1px solid {PALETTE["border_hover"]};
    background-color: {PALETTE["bg"]};
}}

QCheckBox::indicator:checked {{
    background-color: {PALETTE["accent"]};
    border-color: {PALETTE["accent"]};
}}

QSlider::groove:horizontal {{
    height: 4px;
    background: {PALETTE["surface_alt"]};
    border-radius: 2px;
}}

QSlider::sub-page:horizontal {{
    background: {PALETTE["accent"]};
    border-radius: 2px;
}}

QSlider::handle:horizontal {{
    background: #FFFFFF;
    border: 1px solid {PALETTE["accent"]};
    width: 12px;
    height: 12px;
    margin: -5px 0;
    border-radius: 6px;
}}

QScrollArea {{
    border: none;
    background: transparent;
}}

QScrollBar:vertical {{
    background: transparent;
    width: 7px;
}}

QScrollBar::handle:vertical {{
    background: {PALETTE["border"]};
    border-radius: 3px;
    min-height: 24px;
}}

QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
    height: 0px;
}}

QSplitter::handle {{
    background-color: {PALETTE["bg"]};
    width: 6px;
}}

QProgressBar {{
    background-color: {PALETTE["bg"]};
    border: 1px solid {PALETTE["border"]};
    border-radius: 3px;
    height: 8px;
}}

QProgressBar::chunk {{
    background-color: {PALETTE["ok"]};
    border-radius: 2px;
}}
"""

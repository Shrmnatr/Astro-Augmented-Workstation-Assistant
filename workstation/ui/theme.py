# -*- coding: utf-8 -*-
"""
workstation/ui/theme.py
Commercial-grade dark studio Qt stylesheet for Augmented Workstation v2.
Clean spacing, rounded surfaces, accessible contrast, and crisp sliders.
"""

PALETTE = {
    "bg": "#0A0C10",
    "sidebar": "#101319",
    "surface": "#151922",
    "surface_alt": "#1C2230",
    "border": "#262E3F",
    "border_hover": "#3A4761",
    "text": "#F2F5F9",
    "text_muted": "#8B95A7",
    "accent": "#4D8DFF",
    "accent_hover": "#669EFF",
    "accent_dim": "rgba(77, 141, 255, 0.16)",
    "ok": "#34D399",
    "ok_dim": "rgba(52, 211, 153, 0.15)",
    "warn": "#FF8C42",
    "warn_dim": "rgba(255, 140, 66, 0.15)",
    "danger": "#F87171",
}

STYLESHEET = f"""
* {{
    font-family: "Segoe UI", "Inter", sans-serif;
    font-size: 13px;
    color: {PALETTE["text"]};
}}

QMainWindow, QDialog {{
    background-color: {PALETTE["bg"]};
}}

QWidget#Sidebar {{
    background-color: {PALETTE["sidebar"]};
    border-right: 1px solid {PALETTE["border"]};
}}

QWidget#TopBar {{
    background-color: {PALETTE["sidebar"]};
    border-bottom: 1px solid {PALETTE["border"]};
}}

QFrame#Card {{
    background-color: {PALETTE["surface"]};
    border: 1px solid {PALETTE["border"]};
    border-radius: 12px;
}}

QFrame#Card:hover {{
    border-color: {PALETTE["border_hover"]};
}}

QFrame#ProfileCard {{
    background-color: {PALETTE["surface_alt"]};
    border: 1px solid {PALETTE["border"]};
    border-radius: 10px;
}}

QFrame#ProfileCard[active="true"] {{
    background-color: {PALETTE["accent_dim"]};
    border: 1px solid {PALETTE["accent"]};
}}

QFrame#ProfileCard:hover {{
    border-color: {PALETTE["accent"]};
}}

QLabel#PageTitle {{
    font-size: 20px;
    font-weight: 700;
    color: {PALETTE["text"]};
}}

QLabel#SectionTitle {{
    font-size: 11px;
    font-weight: 700;
    color: {PALETTE["text_muted"]};
    letter-spacing: 1px;
}}

QLabel#Muted {{
    font-size: 12px;
    color: {PALETTE["text_muted"]};
}}

QLabel#Badge {{
    background-color: {PALETTE["surface_alt"]};
    border: 1px solid {PALETTE["border"]};
    border-radius: 999px;
    padding: 4px 10px;
    font-size: 11px;
    font-weight: 600;
    color: {PALETTE["text_muted"]};
}}

QLabel#BadgeOk {{
    background-color: {PALETTE["ok_dim"]};
    border: 1px solid {PALETTE["ok"]};
    border-radius: 999px;
    padding: 4px 10px;
    font-size: 11px;
    font-weight: 600;
    color: {PALETTE["ok"]};
}}

QLabel#BadgeWarn {{
    background-color: {PALETTE["warn_dim"]};
    border: 1px solid {PALETTE["warn"]};
    border-radius: 999px;
    padding: 4px 10px;
    font-size: 11px;
    font-weight: 600;
    color: {PALETTE["warn"]};
}}

QPushButton#NavBtn {{
    background-color: transparent;
    border: none;
    border-radius: 8px;
    padding: 10px 14px;
    text-align: left;
    font-size: 13px;
    font-weight: 600;
    color: {PALETTE["text_muted"]};
}}

QPushButton#NavBtn:hover {{
    background-color: {PALETTE["surface"]};
    color: {PALETTE["text"]};
}}

QPushButton#NavBtn:checked {{
    background-color: {PALETTE["accent_dim"]};
    color: {PALETTE["accent"]};
    border-left: 3px solid {PALETTE["accent"]};
}}

QPushButton {{
    background-color: {PALETTE["surface_alt"]};
    border: 1px solid {PALETTE["border"]};
    border-radius: 8px;
    padding: 8px 14px;
    font-weight: 600;
    color: {PALETTE["text"]};
}}

QPushButton:hover {{
    background-color: #242C3D;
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

QPushButton#SuccessBtn {{
    background-color: {PALETTE["ok_dim"]};
    border: 1px solid {PALETTE["ok"]};
    color: {PALETTE["ok"]};
}}

QPushButton#WarnBtn {{
    background-color: {PALETTE["warn_dim"]};
    border: 1px solid {PALETTE["warn"]};
    color: {PALETTE["warn"]};
}}

QComboBox, QLineEdit, QSpinBox {{
    background-color: {PALETTE["bg"]};
    border: 1px solid {PALETTE["border"]};
    border-radius: 8px;
    padding: 7px 10px;
    color: {PALETTE["text"]};
}}

QComboBox:hover, QLineEdit:hover, QSpinBox:hover {{
    border-color: {PALETTE["border_hover"]};
}}

QComboBox::drop-down {{
    border: none;
    width: 24px;
}}

QComboBox QAbstractItemView {{
    background-color: {PALETTE["surface"]};
    border: 1px solid {PALETTE["border"]};
    selection-background-color: {PALETTE["accent_dim"]};
    selection-color: {PALETTE["text"]};
}}

QCheckBox {{
    spacing: 8px;
    color: {PALETTE["text"]};
}}

QCheckBox::indicator {{
    width: 18px;
    height: 18px;
    border-radius: 5px;
    border: 1px solid {PALETTE["border_hover"]};
    background-color: {PALETTE["bg"]};
}}

QCheckBox::indicator:checked {{
    background-color: {PALETTE["accent"]};
    border-color: {PALETTE["accent"]};
}}

QSlider::groove:horizontal {{
    height: 5px;
    background: {PALETTE["surface_alt"]};
    border-radius: 3px;
}}

QSlider::sub-page:horizontal {{
    background: {PALETTE["accent"]};
    border-radius: 3px;
}}

QSlider::handle:horizontal {{
    background: #FFFFFF;
    border: 2px solid {PALETTE["accent"]};
    width: 14px;
    height: 14px;
    margin: -6px 0;
    border-radius: 8px;
}}

QScrollArea {{
    border: none;
    background: transparent;
}}

QScrollBar:vertical {{
    background: transparent;
    width: 8px;
    margin: 2px;
}}

QScrollBar::handle:vertical {{
    background: {PALETTE["border"]};
    border-radius: 4px;
    min-height: 24px;
}}

QScrollBar::handle:vertical:hover {{
    background: {PALETTE["border_hover"]};
}}

QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
    height: 0px;
}}

QProgressBar {{
    background-color: {PALETTE["bg"]};
    border: 1px solid {PALETTE["border"]};
    border-radius: 4px;
    height: 8px;
    text-align: center;
}}

QProgressBar::chunk {{
    background-color: {PALETTE["ok"]};
    border-radius: 3px;
}}
"""

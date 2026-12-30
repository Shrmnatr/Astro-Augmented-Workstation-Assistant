# -*- coding: utf-8 -*-
"""
workstation/ui/main_window.py
Sleek, commercial-grade PySide6 main shell for Augmented Workstation v2.
Clean left sidebar navigation, big live camera preview, one-click profiles,
collapsible advanced ISP controls, Hand Mouse & Voice controls, Pro 3D/Mocap
tools, and decoupled Astro AI bridge settings.
"""

import os
import threading
import time
from typing import Any, Dict, List, Optional

import cv2
import numpy as np
from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QIcon, QImage, QPixmap
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSlider,
    QSpinBox,
    QStackedWidget,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from workstation import APP_NAME, APP_PUBLISHER, __version__
from workstation.core.astro_client import AstroClient
from workstation.core.audio_engine import AudioEngine, list_microphones
from workstation.core.camera_manager import CameraManager, CameraSource, discover_camera_sources
from workstation.core.profiles import BUILTIN_PROFILES, DATA_DIR, load_settings, save_settings
from workstation.ui.micro_hud import MicroHUD
from workstation.ui.onboarding import OnboardingDialog


def _root_dir() -> str:
    return os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


class MainWindow(QMainWindow):
    """Augmented Workstation v2 — modern modular PySide6 window."""

    sources_discovered = Signal(list)
    voice_event = Signal(str, str)
    astro_reply_ready = Signal(str, list, str)

    def __init__(self, start_hardware: bool = True):
        super().__init__()
        self.setWindowTitle(f"{APP_NAME} — {APP_PUBLISHER}")
        self.resize(1340, 820)
        self.setMinimumSize(980, 620)

        ico_path = os.path.join(_root_dir(), "assets", "astraxis.ico")
        if os.path.exists(ico_path):
            self.setWindowIcon(QIcon(ico_path))

        self.cfg: Dict[str, Any] = load_settings()
        self.cam_mgr = CameraManager()
        self.audio_mgr = AudioEngine(on_pcm16=self._on_audio_pcm16)
        self.astro = AstroClient(self.cfg.get("astro_service_url", "http://127.0.0.1:8765"))
        self.astro.enabled = bool(self.cfg.get("astro_enabled", True))

        self.camera_sources: List[CameraSource] = []
        self.mics: List[tuple] = []
        self.hm_engine = None
        self.voice_engine = None
        self._last_command_text = "Ready"
        self._profile_cards: Dict[str, QFrame] = {}

        self.micro_hud = MicroHUD(opacity=float(self.cfg.get("hud_opacity", 0.90)))
        self.micro_hud.expand_requested.connect(self._exit_micro_hud)
        self.micro_hud.hand_toggle_requested.connect(self._toggle_hand_mouse)
        self.micro_hud.voice_toggle_requested.connect(self._toggle_voice_commands)
        self.micro_hud.astro_requested.connect(self._open_astro_tab)

        self.sources_discovered.connect(self._on_sources_discovered)
        self.voice_event.connect(self._on_voice_event)
        self.astro_reply_ready.connect(self._on_astro_reply)

        self._build_ui()

        self._frame_timer = QTimer(self)
        self._frame_timer.setInterval(33)
        self._frame_timer.timeout.connect(self._tick_frame)

        self._meter_timer = QTimer(self)
        self._meter_timer.setInterval(80)
        self._meter_timer.timeout.connect(self._tick_meter)

        if start_hardware:
            self._frame_timer.start()
            self._meter_timer.start()
            QTimer.singleShot(150, self._init_hardware_async)
            if not self.cfg.get("onboarding_completed", False):
                QTimer.singleShot(550, self._show_onboarding)

    # ------------------------------------------------------------------ UI Build
    def _build_ui(self):
        central = QWidget()
        self.setCentralWidget(central)
        outer = QHBoxLayout(central)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        # ---- Left Sidebar ----
        sidebar = QWidget()
        sidebar.setObjectName("Sidebar")
        sidebar.setFixedWidth(220)
        sb = QVBoxLayout(sidebar)
        sb.setContentsMargins(14, 18, 14, 16)
        sb.setSpacing(6)

        brand = QLabel("AUGMENTED")
        brand.setStyleSheet("font-size: 16px; font-weight: 800; color: #FFFFFF; letter-spacing: 1.5px;")
        sub = QLabel(f"WORKSTATION  •  v{__version__}")
        sub.setStyleSheet("font-size: 10px; font-weight: 700; color: #4D8DFF; letter-spacing: 1px;")
        sb.addWidget(brand)
        sb.addWidget(sub)
        sb.addSpacing(14)

        self.nav_group = QButtonGroup(self)
        self.nav_group.setExclusive(True)
        nav_items = [
            ("Dashboard", 0),
            ("Camera && Mic", 1),
            ("Hand && Voice", 2),
            ("Pro Tools (3D)", 3),
            ("Settings && Astro", 4),
        ]
        self.nav_btns: List[QPushButton] = []
        for label, idx in nav_items:
            b = QPushButton(label)
            b.setObjectName("NavBtn")
            b.setCheckable(True)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(lambda _c=False, i=idx: self.pages.setCurrentIndex(i))
            self.nav_group.addButton(b, idx)
            self.nav_btns.append(b)
            sb.addWidget(b)
        self.nav_btns[0].setChecked(True)

        sb.addStretch()

        self.hud_sidebar_btn = QPushButton("Enter Micro HUD")
        self.hud_sidebar_btn.setObjectName("PrimaryBtn")
        self.hud_sidebar_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.hud_sidebar_btn.clicked.connect(self._enter_micro_hud)
        sb.addWidget(self.hud_sidebar_btn)

        wizard_btn = QPushButton("Setup Wizard")
        wizard_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        wizard_btn.clicked.connect(self._show_onboarding)
        sb.addWidget(wizard_btn)

        outer.addWidget(sidebar)

        # ---- Right Main Column (Top Bar + Stacked Pages) ----
        right = QWidget()
        rl = QVBoxLayout(right)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.setSpacing(0)

        topbar = QWidget()
        topbar.setObjectName("TopBar")
        topbar.setFixedHeight(56)
        tb = QHBoxLayout(topbar)
        tb.setContentsMargins(20, 0, 20, 0)
        tb.setSpacing(10)

        self.cam_badge = QLabel("Camera: Starting...")
        self.cam_badge.setObjectName("Badge")
        tb.addWidget(self.cam_badge)

        self.hand_badge = QLabel("Hand Mouse: Off")
        self.hand_badge.setObjectName("Badge")
        tb.addWidget(self.hand_badge)

        self.voice_badge = QLabel("Voice: Off")
        self.voice_badge.setObjectName("Badge")
        tb.addWidget(self.voice_badge)

        tb.addStretch()

        self.quick_hand_btn = QPushButton("Toggle Hand Mouse")
        self.quick_hand_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.quick_hand_btn.clicked.connect(self._toggle_hand_mouse)
        tb.addWidget(self.quick_hand_btn)

        top_hud_btn = QPushButton("Micro HUD")
        top_hud_btn.setObjectName("PrimaryBtn")
        top_hud_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        top_hud_btn.clicked.connect(self._enter_micro_hud)
        tb.addWidget(top_hud_btn)

        rl.addWidget(topbar)

        self.pages = QStackedWidget()
        self.pages.addWidget(self._build_dashboard_page())
        self.pages.addWidget(self._build_camera_page())
        self.pages.addWidget(self._build_control_page())
        self.pages.addWidget(self._build_pro_page())
        self.pages.addWidget(self._build_settings_page())
        rl.addWidget(self.pages, 1)

        outer.addWidget(right, 1)
        self._refresh_badges()

    def _wrap_scroll(self, widget: QWidget) -> QScrollArea:
        sa = QScrollArea()
        sa.setWidgetResizable(True)
        sa.setWidget(widget)
        return sa

    def _make_card(self, title: str = "") -> tuple[QFrame, QVBoxLayout]:
        card = QFrame()
        card.setObjectName("Card")
        cl = QVBoxLayout(card)
        cl.setContentsMargins(18, 16, 18, 16)
        cl.setSpacing(10)
        if title:
            lbl = QLabel(title.upper())
            lbl.setObjectName("SectionTitle")
            cl.addWidget(lbl)
        return card, cl

    def _build_dashboard_page(self) -> QWidget:
        page = QWidget()
        pl = QHBoxLayout(page)
        pl.setContentsMargins(20, 18, 20, 18)
        pl.setSpacing(16)

        # Left: Big Live Preview
        pv_card, pv_l = self._make_card("Live Preview")
        self.preview_lbl = QLabel("Connecting to camera...")
        self.preview_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview_lbl.setMinimumSize(480, 320)
        self.preview_lbl.setStyleSheet("background: #080A0D; border-radius: 10px; color: #8B95A7;")
        pv_l.addWidget(self.preview_lbl, 1)

        self.last_cmd_lbl = QLabel("Status: Ready")
        self.last_cmd_lbl.setObjectName("Muted")
        pv_l.addWidget(self.last_cmd_lbl)
        pl.addWidget(pv_card, 3)

        # Right: One-Click Profiles
        right_col = QVBoxLayout()
        right_col.setSpacing(12)

        prof_card, prof_l = self._make_card("One-Click Profiles")
        for key, info in BUILTIN_PROFILES.items():
            pc = QFrame()
            pc.setObjectName("ProfileCard")
            pc.setProperty("active", key == self.cfg.get("active_profile"))
            pc.setCursor(Qt.CursorShape.PointingHandCursor)
            pcl = QVBoxLayout(pc)
            pcl.setContentsMargins(12, 10, 12, 10)
            pcl.setSpacing(3)
            t = QLabel(info["label"])
            t.setStyleSheet("font-size: 13px; font-weight: 700; color: #FFFFFF;")
            d = QLabel(info["description"])
            d.setObjectName("Muted")
            d.setWordWrap(True)
            pcl.addWidget(t)
            pcl.addWidget(d)
            pc.mousePressEvent = lambda _e, k=key: self.apply_profile(k)
            self._profile_cards[key] = pc
            prof_l.addWidget(pc)
        right_col.addWidget(prof_card)

        hw_card, hw_l = self._make_card("Quick Status")
        self.hw_summary_lbl = QLabel("Scanning cameras & microphones...")
        self.hw_summary_lbl.setObjectName("Muted")
        self.hw_summary_lbl.setWordWrap(True)
        hw_l.addWidget(self.hw_summary_lbl)

        self.astro_status_lbl = QLabel(f"Astro AI: {self.astro.status_label()}")
        self.astro_status_lbl.setObjectName("Muted")
        hw_l.addWidget(self.astro_status_lbl)
        right_col.addWidget(hw_card)
        right_col.addStretch()

        pl.addLayout(right_col, 2)
        return page

    def _build_camera_page(self) -> QWidget:
        inner = QWidget()
        l = QVBoxLayout(inner)
        l.setContentsMargins(20, 18, 20, 18)
        l.setSpacing(14)
        title = QLabel("Camera & Microphone")
        title.setObjectName("PageTitle")
        l.addWidget(title)

        cam_card, cl = self._make_card("Camera Source & Mode")
        row = QHBoxLayout()
        self.cam_combo = QComboBox()
        self.cam_combo.currentIndexChanged.connect(self._on_cam_selected)
        row.addWidget(self.cam_combo, 1)
        rescan_btn = QPushButton("Rescan Devices")
        rescan_btn.clicked.connect(self._rescan_devices_async)
        row.addWidget(rescan_btn)
        cl.addLayout(row)

        mode_row = QHBoxLayout()
        mode_row.addWidget(QLabel("View Mode:"))
        self.mode_combo = QComboBox()
        self.mode_combo.addItem("Clean RGB", "clean")
        self.mode_combo.addItem("Portrait Bokeh (Soft Blur)", "bokeh")
        self.mode_combo.addItem("Depth Heatmap (Kinect / RealSense)", "depth")
        cur_m = self.cfg.get("camera_mode", "clean")
        for i in range(self.mode_combo.count()):
            if self.mode_combo.itemData(i) == cur_m:
                self.mode_combo.setCurrentIndex(i)
        self.mode_combo.currentIndexChanged.connect(self._on_mode_changed)
        mode_row.addWidget(self.mode_combo, 1)

        self.flip_h_chk = QCheckBox("Mirror (Horizontal)")
        self.flip_h_chk.setChecked(bool(self.cfg.get("flip_horizontal", True)))
        self.flip_h_chk.toggled.connect(lambda v: self._set_cfg("flip_horizontal", v))
        mode_row.addWidget(self.flip_h_chk)

        self.flip_v_chk = QCheckBox("Upside-Down (180°)")
        self.flip_v_chk.setChecked(bool(self.cfg.get("flip_vertical", False)))
        self.flip_v_chk.toggled.connect(lambda v: self._set_cfg("flip_vertical", v))
        mode_row.addWidget(self.flip_v_chk)
        cl.addLayout(mode_row)
        l.addWidget(cam_card)

        # Collapsible Advanced ISP Drawer
        adv_toggle = QPushButton("▸ Advanced Image Tuning (Brightness, Contrast, Saturation, Bokeh)")
        adv_toggle.setCheckable(True)
        adv_card, al = self._make_card("Image Tuning")
        adv_card.setVisible(False)
        adv_toggle.toggled.connect(lambda on: (adv_card.setVisible(on), adv_toggle.setText(("▾ " if on else "▸ ") + "Advanced Image Tuning (Brightness, Contrast, Saturation, Bokeh)")))
        l.addWidget(adv_toggle)

        self._add_slider(al, "Brightness", -40, 40, int(self.cfg.get("brightness", 2)), lambda v: self._set_cfg("brightness", v))
        self._add_slider(al, "Contrast (%)", 50, 180, int(float(self.cfg.get("contrast", 1.0)) * 100), lambda v: self._set_cfg("contrast", v / 100.0))
        self._add_slider(al, "Saturation (%)", 0, 200, int(float(self.cfg.get("saturation", 1.05)) * 100), lambda v: self._set_cfg("saturation", v / 100.0))
        self._add_slider(al, "Warmth", -30, 30, int(self.cfg.get("warmth", 0)), lambda v: self._set_cfg("warmth", v))
        self._add_slider(al, "Bokeh Blur", 5, 45, int(self.cfg.get("bokeh_blur", 21)), lambda v: self._set_cfg("bokeh_blur", v))
        l.addWidget(adv_card)

        mic_card, ml = self._make_card("Microphone Input & DSP")
        mrow = QHBoxLayout()
        self.mic_combo = QComboBox()
        self.mic_combo.currentIndexChanged.connect(self._on_mic_selected)
        mrow.addWidget(self.mic_combo, 1)
        ml.addLayout(mrow)

        self.mic_meter = QProgressBar()
        self.mic_meter.setRange(0, 60)
        self.mic_meter.setValue(0)
        self.mic_meter.setTextVisible(False)
        ml.addWidget(self.mic_meter)

        self._add_slider(ml, "Mic Gain (dB)", -10, 20, int(self.cfg.get("mic_gain_db", 4)), lambda v: self._set_mic_gain(v))
        self._add_slider(ml, "Noise Gate (dB)", -60, -15, int(self.cfg.get("noise_gate_db", -46)), lambda v: self._set_noise_gate(v))
        hp_chk = QCheckBox("80 Hz High-Pass Filter (cuts fan / AC hum)")
        hp_chk.setChecked(bool(self.cfg.get("highpass_80hz", True)))
        hp_chk.toggled.connect(self._set_highpass)
        ml.addWidget(hp_chk)
        l.addWidget(mic_card)
        l.addStretch()
        return self._wrap_scroll(inner)

    def _build_control_page(self) -> QWidget:
        inner = QWidget()
        l = QVBoxLayout(inner)
        l.setContentsMargins(20, 18, 20, 18)
        l.setSpacing(14)
        title = QLabel("Hand Gestures & Voice Control")
        title.setObjectName("PageTitle")
        l.addWidget(title)

        hm_card, hl = self._make_card("Hand Mouse Control")
        self.hm_chk = QCheckBox("Enable Touchless Hand Mouse")
        self.hm_chk.setChecked(bool(self.cfg.get("hand_mouse_enabled", True)))
        self.hm_chk.toggled.connect(self._set_hand_mouse)
        hl.addWidget(self.hm_chk)

        hrow = QHBoxLayout()
        hrow.addWidget(QLabel("Dominant Hand:"))
        self.hand_combo = QComboBox()
        self.hand_combo.addItems(["right", "left"])
        self.hand_combo.setCurrentText(str(self.cfg.get("hand_mouse_hand", "right")))
        self.hand_combo.currentTextChanged.connect(lambda v: self._set_cfg("hand_mouse_hand", v))
        hrow.addWidget(self.hand_combo)

        self.lock_box_chk = QCheckBox("Lock Control Box")
        self.lock_box_chk.setChecked(bool(self.cfg.get("hand_mouse_box_locked", False)))
        self.lock_box_chk.toggled.connect(lambda v: self._set_cfg("hand_mouse_box_locked", v))
        hrow.addWidget(self.lock_box_chk)
        hrow.addStretch()
        hl.addLayout(hrow)

        cheat = QLabel(
            "Gestures:  Index finger moves cursor  •  Thumb+Index pinch = Left Click  •  "
            "Thumb+Middle pinch = Right Click  •  Both fists (1s) = Pause / Resume"
        )
        cheat.setObjectName("Muted")
        cheat.setWordWrap(True)
        hl.addWidget(cheat)
        l.addWidget(hm_card)

        v_card, vl = self._make_card("Offline Voice Commands")
        self.voice_chk = QCheckBox("Enable Offline Voice Commands (Vosk — 100% local)")
        self.voice_chk.setChecked(bool(self.cfg.get("voice_enabled", True)))
        self.voice_chk.toggled.connect(self._set_voice_enabled)
        vl.addWidget(self.voice_chk)

        wrow = QHBoxLayout()
        self.wake_chk = QCheckBox("Require Wake Word:")
        self.wake_chk.setChecked(bool(self.cfg.get("voice_require_wake", True)))
        self.wake_chk.toggled.connect(self._update_wake_cfg)
        wrow.addWidget(self.wake_chk)

        self.wake_combo = QComboBox()
        self.wake_combo.addItems(["astro", "computer", "jarvis", "friday"])
        self.wake_combo.setCurrentText(str(self.cfg.get("voice_wake_word", "astro")))
        self.wake_combo.currentTextChanged.connect(lambda _v: self._update_wake_cfg())
        wrow.addWidget(self.wake_combo)
        wrow.addStretch()
        vl.addLayout(wrow)

        self.voice_heard_lbl = QLabel("Last heard: —")
        self.voice_heard_lbl.setObjectName("Muted")
        vl.addWidget(self.voice_heard_lbl)
        l.addWidget(v_card)
        l.addStretch()
        return self._wrap_scroll(inner)

    def _build_pro_page(self) -> QWidget:
        inner = QWidget()
        l = QVBoxLayout(inner)
        l.setContentsMargins(20, 18, 20, 18)
        l.setSpacing(14)
        title = QLabel("Pro Tools — 3D Scanning & Mocap")
        title.setObjectName("PageTitle")
        l.addWidget(title)

        self.depth_status_card, dl = self._make_card("Depth Hardware Status")
        self.depth_status_lbl = QLabel("Requires Xbox One Kinect v2 or Intel RealSense depth camera. Standard webcams stay in Core mode.")
        self.depth_status_lbl.setObjectName("Muted")
        self.depth_status_lbl.setWordWrap(True)
        dl.addWidget(self.depth_status_lbl)
        l.addWidget(self.depth_status_card)

        scan_card, sl = self._make_card("3D TSDF Scan (Pro Pack)")
        sgrid = QGridLayout()
        sgrid.addWidget(QLabel("Frames:"), 0, 0)
        self.scan_frames_spin = QSpinBox()
        self.scan_frames_spin.setRange(1, 120)
        self.scan_frames_spin.setValue(int(self.cfg.get("scan_frames", 20)))
        self.scan_frames_spin.valueChanged.connect(lambda v: self._set_cfg("scan_frames", v))
        sgrid.addWidget(self.scan_frames_spin, 0, 1)

        sgrid.addWidget(QLabel("Min Depth (mm):"), 1, 0)
        self.scan_min_spin = QSpinBox()
        self.scan_min_spin.setRange(200, 3000)
        self.scan_min_spin.setValue(int(self.cfg.get("scan_min_depth_mm", 450)))
        sgrid.addWidget(self.scan_min_spin, 1, 1)

        sgrid.addWidget(QLabel("Max Depth (mm):"), 2, 0)
        self.scan_max_spin = QSpinBox()
        self.scan_max_spin.setRange(500, 8000)
        self.scan_max_spin.setValue(int(self.cfg.get("scan_max_depth_mm", 4000)))
        sgrid.addWidget(self.scan_max_spin, 2, 1)
        sl.addLayout(sgrid)

        scans_btn = QPushButton("Open Scans Folder")
        scans_btn.clicked.connect(lambda: os.startfile(os.path.join(DATA_DIR, "scans")) if os.path.isdir(os.path.join(DATA_DIR, "scans")) else None)
        sl.addWidget(scans_btn)
        l.addWidget(scan_card)

        osc_card, ol = self._make_card("Skeleton & OSC Streaming")
        self.osc_chk = QCheckBox("Enable OSC UDP Stream")
        self.osc_chk.setChecked(bool(self.cfg.get("osc_enabled", False)))
        self.osc_chk.toggled.connect(lambda v: self._set_cfg("osc_enabled", v))
        ol.addWidget(self.osc_chk)
        orow = QHBoxLayout()
        orow.addWidget(QLabel("Target:"))
        self.osc_ip_edit = QLineEdit(str(self.cfg.get("osc_ip", "127.0.0.1")))
        orow.addWidget(self.osc_ip_edit)
        self.osc_port_spin = QSpinBox()
        self.osc_port_spin.setRange(1024, 65535)
        self.osc_port_spin.setValue(int(self.cfg.get("osc_port", 9000)))
        orow.addWidget(self.osc_port_spin)
        ol.addLayout(orow)
        l.addWidget(osc_card)
        l.addStretch()
        return self._wrap_scroll(inner)

    def _build_settings_page(self) -> QWidget:
        inner = QWidget()
        l = QVBoxLayout(inner)
        l.setContentsMargins(20, 18, 20, 18)
        l.setSpacing(14)
        title = QLabel("Settings & Astro AI Bridge")
        title.setObjectName("PageTitle")
        l.addWidget(title)

        bridge_card, bl = self._make_card("Astro AI Service Connection")
        desc = QLabel(
            "Astro runs as a separate, standalone AI system so all your apps share one microphone, "
            "one ElevenLabs voice, and one conversation memory."
        )
        desc.setObjectName("Muted")
        desc.setWordWrap(True)
        bl.addWidget(desc)

        brow = QHBoxLayout()
        brow.addWidget(QLabel("Service URL:"))
        self.astro_url_edit = QLineEdit(self.cfg.get("astro_service_url", "http://127.0.0.1:8765"))
        brow.addWidget(self.astro_url_edit, 1)
        test_btn = QPushButton("Test Connection")
        test_btn.setObjectName("PrimaryBtn")
        test_btn.clicked.connect(self._test_astro_connection)
        brow.addWidget(test_btn)
        bl.addLayout(brow)

        self.astro_conn_lbl = QLabel(f"Status: {self.astro.status_label()}")
        self.astro_conn_lbl.setObjectName("Muted")
        bl.addWidget(self.astro_conn_lbl)
        l.addWidget(bridge_card)

        chat_card, chl = self._make_card("Quick Ask Astro")
        self.chat_log = QTextEdit()
        self.chat_log.setReadOnly(True)
        self.chat_log.setMinimumHeight(170)
        self.chat_log.setStyleSheet("background: #0A0C10; border: 1px solid #262E3F; border-radius: 8px; padding: 8px;")
        chl.addWidget(self.chat_log)

        crow = QHBoxLayout()
        self.chat_input = QLineEdit()
        self.chat_input.setPlaceholderText("Ask Astro anything...")
        self.chat_input.returnPressed.connect(self._send_astro_chat)
        crow.addWidget(self.chat_input, 1)
        send_btn = QPushButton("Send")
        send_btn.setObjectName("PrimaryBtn")
        send_btn.clicked.connect(self._send_astro_chat)
        crow.addWidget(send_btn)
        chl.addLayout(crow)
        l.addWidget(chat_card)

        priv_card, pvl = self._make_card("Data & Privacy")
        pl = QLabel(
            f"Settings folder: {DATA_DIR}\n"
            "Camera frames and microphone audio stay 100% local on your PC."
        )
        pl.setObjectName("Muted")
        pl.setWordWrap(True)
        pvl.addWidget(pl)
        l.addWidget(priv_card)
        l.addStretch()
        return self._wrap_scroll(inner)

    def _add_slider(self, layout: QVBoxLayout, label: str, lo: int, hi: int, val: int, on_change):
        row = QHBoxLayout()
        lbl = QLabel(label)
        lbl.setFixedWidth(130)
        row.addWidget(lbl)
        sl = QSlider(Qt.Orientation.Horizontal)
        sl.setRange(lo, hi)
        sl.setValue(val)
        v_lbl = QLabel(str(val))
        v_lbl.setFixedWidth(40)
        v_lbl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        sl.valueChanged.connect(lambda v: (v_lbl.setText(str(v)), on_change(v)))
        row.addWidget(sl, 1)
        row.addWidget(v_lbl)
        layout.addLayout(row)

    # ------------------------------------------------------------------ Hardware
    def _init_hardware_async(self):
        self._rescan_devices_async()
        threading.Thread(target=self._init_engines_bg, daemon=True).start()

    def _rescan_devices_async(self):
        def _w():
            cams = discover_camera_sources()
            mics = list_microphones()
            self.sources_discovered.emit([cams, mics])

        threading.Thread(target=_w, daemon=True).start()

    def _on_sources_discovered(self, payload: list):
        cams, mics = payload
        self.camera_sources = cams
        self.mics = mics

        self.cam_combo.blockSignals(True)
        self.cam_combo.clear()
        for c in cams:
            self.cam_combo.addItem(c.label, c.id)
        self.cam_combo.blockSignals(False)

        self.mic_combo.blockSignals(True)
        self.mic_combo.clear()
        self.mic_combo.addItem("System Default Microphone", None)
        for idx, name in mics:
            self.mic_combo.addItem(name, idx)
        self.mic_combo.blockSignals(False)

        if cams:
            target = cams[0]
            self.cam_mgr.open_source(target)
            has_depth = any(c.has_depth for c in cams)
            self.hw_summary_lbl.setText(
                f"Cameras found: {len(cams)} ({'Depth ready' if has_depth else 'Standard webcam'})\n"
                f"Microphones found: {len(mics)}"
            )
            if has_depth:
                self.depth_status_lbl.setText("Depth camera detected! 3D Scanning and Skeleton tracking are ready.")
        else:
            self.hw_summary_lbl.setText("No camera detected. Plug in a USB webcam and click Rescan Devices.")

        self.audio_mgr.gain_db = float(self.cfg.get("mic_gain_db", 4.0))
        self.audio_mgr.noise_gate_db = float(self.cfg.get("noise_gate_db", -46.0))
        self.audio_mgr.highpass_80hz = bool(self.cfg.get("highpass_80hz", True))
        self.audio_mgr.start(None)
        self._refresh_badges()

    def _init_engines_bg(self):
        try:
            from hand_mouse_engine import HandMouseEngine

            eng = HandMouseEngine(
                on_status=lambda s: None,
                on_command=lambda cmd: None,
            )
            eng.set_active(bool(self.cfg.get("hand_mouse_enabled", True)))
            self.hm_engine = eng
        except Exception:
            self.hm_engine = None

        try:
            from voice_command_engine import KinectVoiceCommandEngine

            model_dir = os.path.join(_root_dir(), "models", "vosk-model-small-en-us-0.15")
            ve = KinectVoiceCommandEngine(
                model_dir=model_dir,
                on_command=lambda act, phr: self.voice_event.emit(act, phr),
            )
            ve.enabled = bool(self.cfg.get("voice_enabled", True))
            ve.set_wake_word_config(
                bool(self.cfg.get("voice_require_wake", True)),
                str(self.cfg.get("voice_wake_word", "astro")),
                "",
                reload_grammar=False,
            )
            self.voice_engine = ve
        except Exception:
            self.voice_engine = None

    def _on_audio_pcm16(self, pcm16: np.ndarray):
        if self.voice_engine is not None:
            self.voice_engine.feed_pcm16(pcm16)

    # ------------------------------------------------------------------ Timers
    def _tick_frame(self):
        bgr, depth, _body = self.cam_mgr.read_frame()
        if bgr is None:
            return
        proc = CameraManager.apply_processing(bgr, self.cfg, depth_mm=depth)

        if self.hm_engine is not None and self.cfg.get("hand_mouse_enabled", True):
            try:
                _status, _vis = self.hm_engine.process_frame(proc, draw_hud=True)
                if isinstance(_vis, np.ndarray):
                    proc = _vis
                if isinstance(_status, str) and _status:
                    self._last_command_text = _status
            except Exception:
                pass

        rgb = cv2.cvtColor(proc, cv2.COLOR_BGR2RGB)
        h, w, ch = rgb.shape
        qimg = QImage(rgb.data, w, h, ch * w, QImage.Format.Format_RGB888).copy()

        if self.pages.currentIndex() == 0:
            pix = QPixmap.fromImage(qimg).scaled(
                self.preview_lbl.size(),
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.FastTransformation,
            )
            self.preview_lbl.setPixmap(pix)
            self.last_cmd_lbl.setText(f"{self.cam_mgr.status_text}  •  {self.cam_mgr.fps:.1f} FPS  •  {self._last_command_text}")

        if self.micro_hud.isVisible():
            self.micro_hud.update_preview_rgb(qimg)
            ha = bool(self.cfg.get("hand_mouse_enabled", True))
            self.micro_hud.update_state(ha, f"Hand Mouse • {'Active' if ha else 'Paused'}", self._last_command_text)

    def _tick_meter(self):
        val = int(max(0.0, min(60.0, self.audio_mgr.level_db + 60.0)))
        self.mic_meter.setValue(val)
        self._refresh_badges()

    def _refresh_badges(self):
        if self.cam_mgr.is_connected:
            self.cam_badge.setText(f"Camera: Live ({self.cam_mgr.fps:.0f} FPS)")
            self.cam_badge.setObjectName("BadgeOk")
        else:
            self.cam_badge.setText("Camera: Waiting")
            self.cam_badge.setObjectName("Badge")

        if self.cfg.get("hand_mouse_enabled", True):
            self.hand_badge.setText("Hand Mouse: Active")
            self.hand_badge.setObjectName("BadgeOk")
        else:
            self.hand_badge.setText("Hand Mouse: Paused")
            self.hand_badge.setObjectName("BadgeWarn")

        if self.cfg.get("voice_enabled", True):
            self.voice_badge.setText(f"Voice: '{self.cfg.get('voice_wake_word','astro')}'")
            self.voice_badge.setObjectName("BadgeOk")
        else:
            self.voice_badge.setText("Voice: Off")
            self.voice_badge.setObjectName("Badge")

        for w in (self.cam_badge, self.hand_badge, self.voice_badge):
            w.style().unpolish(w)
            w.style().polish(w)

    # ------------------------------------------------------------------ Actions
    def apply_profile(self, key: str):
        info = BUILTIN_PROFILES.get(key)
        if not info:
            return
        self.cfg["active_profile"] = key
        for field in ("camera_mode", "brightness", "contrast", "saturation", "bokeh_blur", "warmth", "show_skeleton"):
            if field in info:
                self.cfg[field] = info[field]
        self._set_hand_mouse(bool(info.get("hand_mouse", False)))
        self._set_voice_enabled(bool(info.get("voice_commands", True)))
        save_settings(self.cfg)

        for k, pc in self._profile_cards.items():
            pc.setProperty("active", k == key)
            pc.style().unpolish(pc)
            pc.style().polish(pc)

        self.astro.play_sfx("click")
        if info.get("micro_hud", False):
            self._enter_micro_hud()

    def _set_cfg(self, key: str, value: Any):
        self.cfg[key] = value
        save_settings(self.cfg)

    def _on_cam_selected(self, idx: int):
        if 0 <= idx < len(self.camera_sources):
            src = self.camera_sources[idx]
            ok, msg = self.cam_mgr.open_source(src)
            self.last_cmd_lbl.setText(msg)

    def _on_mode_changed(self, idx: int):
        mode = self.mode_combo.itemData(idx)
        if mode:
            self._set_cfg("camera_mode", mode)

    def _on_mic_selected(self, idx: int):
        dev = self.mic_combo.itemData(idx)
        self.audio_mgr.start(dev)

    def _set_mic_gain(self, v: int):
        self.audio_mgr.gain_db = float(v)
        self._set_cfg("mic_gain_db", float(v))

    def _set_noise_gate(self, v: int):
        self.audio_mgr.noise_gate_db = float(v)
        self._set_cfg("noise_gate_db", float(v))

    def _set_highpass(self, on: bool):
        self.audio_mgr.highpass_80hz = bool(on)
        self._set_cfg("highpass_80hz", bool(on))

    def _set_hand_mouse(self, on: bool):
        self.cfg["hand_mouse_enabled"] = bool(on)
        save_settings(self.cfg)
        if hasattr(self, "hm_chk"):
            self.hm_chk.blockSignals(True)
            self.hm_chk.setChecked(bool(on))
            self.hm_chk.blockSignals(False)
        if self.hm_engine is not None:
            self.hm_engine.set_active(bool(on))
        self._refresh_badges()

    def _toggle_hand_mouse(self):
        self._set_hand_mouse(not self.cfg.get("hand_mouse_enabled", True))
        self.astro.play_sfx("click")

    def _set_voice_enabled(self, on: bool):
        self.cfg["voice_enabled"] = bool(on)
        save_settings(self.cfg)
        if hasattr(self, "voice_chk"):
            self.voice_chk.blockSignals(True)
            self.voice_chk.setChecked(bool(on))
            self.voice_chk.blockSignals(False)
        if self.voice_engine is not None:
            self.voice_engine.enabled = bool(on)
        self._refresh_badges()

    def _toggle_voice_commands(self):
        self._set_voice_enabled(not self.cfg.get("voice_enabled", True))

    def _update_wake_cfg(self):
        req = self.wake_chk.isChecked()
        ww = self.wake_combo.currentText()
        self._set_cfg("voice_require_wake", req)
        self._set_cfg("voice_wake_word", ww)
        if self.voice_engine is not None:
            self.voice_engine.set_wake_word_config(req, ww, "", reload_grammar=True)
        self._refresh_badges()

    def _on_voice_event(self, action_id: str, phrase: str):
        self._last_command_text = f"Voice: {phrase}"
        self.voice_heard_lbl.setText(f"Last heard: {phrase}")
        if action_id == "hm_on":
            self._set_hand_mouse(True)
            self.astro.speak("Hand mouse on")
        elif action_id == "hm_off":
            self._set_hand_mouse(False)
            self.astro.speak("Hand mouse off")
        elif action_id.startswith("app_launched:"):
            self.astro.play_sfx("open")
            self.astro.speak(f"Opening {action_id.split(':', 1)[1]}")
        elif action_id.startswith("app_closed:"):
            self.astro.play_sfx("close")
        elif action_id.startswith("assistant_query:"):
            q = action_id.split(":", 1)[1]
            self.astro.ask_async(q, lambda r, a, e: self.astro_reply_ready.emit(r, a, e or ""))

    def _enter_micro_hud(self):
        self.hide()
        self.micro_hud.show()
        self.micro_hud.raise_()

    def _exit_micro_hud(self):
        self.micro_hud.hide()
        self.showMaximized()
        self.raise_()

    def _open_astro_tab(self):
        self._exit_micro_hud()
        self.nav_btns[4].setChecked(True)
        self.pages.setCurrentIndex(4)

    def _test_astro_connection(self):
        url = self.astro_url_edit.text().strip() or "http://127.0.0.1:8765"
        self.astro.base_url = url
        self._set_cfg("astro_service_url", url)
        self.astro.check_service(timeout=1.0)
        st = self.astro.status_label()
        self.astro_conn_lbl.setText(f"Status: {st}")
        self.astro_status_lbl.setText(f"Astro AI: {st}")

    def _send_astro_chat(self):
        q = self.chat_input.text().strip()
        if not q:
            return
        self.chat_input.clear()
        self.chat_log.append(f"<b>You:</b> {q}")
        self.astro.ask_async(q, lambda r, a, e: self.astro_reply_ready.emit(r, a, e or ""))

    def _on_astro_reply(self, reply: str, actions: list, err: str):
        if err:
            self.chat_log.append(f"<span style='color:#FF8C42;'><b>Astro:</b> {err}</span>")
            return
        self.chat_log.append(f"<span style='color:#34D399;'><b>Astro:</b></span> {reply}")
        if reply:
            self.astro.speak(reply)

    def _show_onboarding(self):
        cam_labels = [c.label for c in self.camera_sources]
        mic_labels = [name for _i, name in self.mics]
        dlg = OnboardingDialog(cam_labels, mic_labels, self.cfg, parent=self)
        if dlg.exec():
            self.cfg.update(dlg.cfg)
            save_settings(self.cfg)
            self.astro.base_url = self.cfg.get("astro_service_url", "http://127.0.0.1:8765")
            self.apply_profile(self.cfg.get("active_profile", "desk_gesture"))

    def closeEvent(self, event):
        self._frame_timer.stop()
        self._meter_timer.stop()
        self.micro_hud.close()
        self.cam_mgr.close()
        self.audio_mgr.stop()
        if self.hm_engine is not None:
            try:
                self.hm_engine.close()
            except Exception:
                pass
        if self.voice_engine is not None:
            try:
                self.voice_engine.stop()
            except Exception:
                pass
        save_settings(self.cfg)
        event.accept()

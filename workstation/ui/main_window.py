# -*- coding: utf-8 -*-
"""
workstation/ui/main_window.py
Augmented Workstation v2 — keeping the classic Astraxis Labs carbon-dark
studio layout the user loves (Top Header Bar + Big Live Camera Feed on the
Left + Compact Tabbed Controls on the Right) with cleaner modular Qt 6 code,
smooth HiDPI scaling, one-click presets, collapsible Advanced ISP controls,
and the frameless translucent Micro HUD.
"""

from datetime import datetime
import os
import sys
import threading
from typing import Any, Dict, List

import cv2
import numpy as np
from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QAction, QIcon, QImage, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMenu,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSlider,
    QSpinBox,
    QSplitter,
    QSystemTrayIcon,
    QTabWidget,
    QTextBrowser,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from workstation import APP_NAME, APP_PUBLISHER, __version__
from workstation.core.astro_client import AstroClient
from workstation.core.audio_engine import AudioEngine, list_microphones
from workstation.core.camera_manager import CameraManager, CameraSource, discover_camera_sources
from workstation.core.hotkeys import GlobalHotkeyListener
from workstation.core.profiles import BUILTIN_PROFILES, DATA_DIR, load_settings, save_settings
from workstation.ui.custom_command_dialog import CustomCommandDialog, ManageCommandsDialog
from workstation.ui.micro_hud import MicroHUD
from workstation.ui.onboarding import OnboardingDialog
from workstation.ui.video_canvas import VideoCanvas


def _root_dir() -> str:
    return os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


class MainWindow(QMainWindow):
    """Classic Astraxis studio layout upgraded to modular PySide6."""

    sources_discovered = Signal(list)
    voice_event = Signal(str, str)
    voice_partial = Signal(str)
    astro_reply_ready = Signal(str, list, str)
    hotkey_micro = Signal()
    hotkey_voice = Signal()

    def __init__(self, start_hardware: bool = True):
        super().__init__()
        self.setWindowTitle(f"{APP_NAME} — {APP_PUBLISHER}")
        self.resize(1360, 820)
        self.setMinimumSize(780, 500)

        ico_path = os.path.join(_root_dir(), "assets", "astraxis-studio.ico")
        if not os.path.exists(ico_path):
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
        self._last_frame_bgr = None
        self._vcam = None
        self._vcam_enabled = False
        self._video_writer = None
        self._recording_video = False
        self._force_quit = False
        self._preset_btns: Dict[str, QPushButton] = {}
        self._controls_visible = True

        self.micro_hud = MicroHUD(opacity=float(self.cfg.get("hud_opacity", 0.90)))
        self.micro_hud.expand_requested.connect(self._exit_micro_hud)
        self.micro_hud.hand_toggle_requested.connect(self._toggle_hand_mouse)
        self.micro_hud.voice_toggle_requested.connect(self._toggle_voice_commands)
        self.micro_hud.astro_requested.connect(self._open_astro_tab)

        self.sources_discovered.connect(self._on_sources_discovered)
        self.voice_event.connect(self._on_voice_event)
        self.voice_partial.connect(self._on_voice_partial)
        self.astro_reply_ready.connect(self._on_astro_reply)
        self.hotkey_micro.connect(self._toggle_micro_hud)
        self.hotkey_voice.connect(self._toggle_voice_commands)

        self.hotkeys = GlobalHotkeyListener(
            on_micro_hud=self.hotkey_micro.emit,
            on_voice_toggle=self.hotkey_voice.emit,
        )

        self._build_toast()
        self._build_ui()
        self._build_tray()

        self._frame_timer = QTimer(self)
        self._frame_timer.setInterval(33)
        self._frame_timer.timeout.connect(self._tick_frame)

        self._meter_timer = QTimer(self)
        self._meter_timer.setInterval(80)
        self._meter_timer.timeout.connect(self._tick_meter)

        if start_hardware:
            self._frame_timer.start()
            self._meter_timer.start()
            self.hotkeys.start()
            QTimer.singleShot(150, self._init_hardware_async)

    # ------------------------------------------------------------------ UI Build
    def _build_ui(self):
        central = QWidget()
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # ---- Top Header Bar (Classic Astraxis Studio look) ----
        topbar = QWidget()
        topbar.setObjectName("TopBar")
        topbar.setFixedHeight(48)
        tb = QHBoxLayout(topbar)
        tb.setContentsMargins(14, 0, 14, 0)
        tb.setSpacing(8)

        logo_path = os.path.join(_root_dir(), "assets", "astraxis-primary.png")
        if os.path.exists(logo_path):
            logo_lbl = QLabel()
            pix = QPixmap(logo_path).scaledToHeight(24, Qt.TransformationMode.SmoothTransformation)
            logo_lbl.setPixmap(pix)
            tb.addWidget(logo_lbl)

        title_lbl = QLabel(f"ASTRAXIS STUDIO  •  AUGMENTED WORKSTATION  •  v{__version__}")
        title_lbl.setStyleSheet("font-size: 11px; font-weight: 800; color: #4D8DFF; letter-spacing: 0.8px;")
        tb.addWidget(title_lbl)

        tb.addSpacing(8)
        for p_lbl, p_key in (
            ("Video Call", "video_call"),
            ("Gesture", "desk_gesture"),
            ("3D Scan", "studio_3d"),
        ):
            pb = QPushButton(p_lbl)
            pb.setObjectName("PresetBtn")
            pb.setProperty("active", p_key == self.cfg.get("active_profile"))
            pb.setCursor(Qt.CursorShape.PointingHandCursor)
            pb.clicked.connect(lambda _c=False, k=p_key: self.apply_profile(k))
            self._preset_btns[p_key] = pb
            tb.addWidget(pb)

        tb.addStretch()

        self.wizard_btn = QPushButton("Setup")
        self.wizard_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.wizard_btn.clicked.connect(self._show_onboarding)
        tb.addWidget(self.wizard_btn)

        self.micro_btn = QPushButton("Micro HUD")
        self.micro_btn.setObjectName("PrimaryBtn")
        self.micro_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.micro_btn.clicked.connect(self._enter_micro_hud)
        tb.addWidget(self.micro_btn)

        self.toggle_btn = QPushButton("Hide Controls")
        self.toggle_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.toggle_btn.clicked.connect(self._toggle_controls)
        tb.addWidget(self.toggle_btn)

        root.addWidget(topbar)

        # ---- Main Split Body: Big Live Feed LEFT, Tabbed Controls RIGHT ----
        self.splitter = QSplitter(Qt.Orientation.Horizontal)
        self.splitter.setChildrenCollapsible(False)

        # LEFT: Live Camera Feed + Bottom Telemetry Bar
        left = QWidget()
        ll = QVBoxLayout(left)
        ll.setContentsMargins(10, 8, 4, 8)
        ll.setSpacing(6)

        self.preview_lbl = VideoCanvas("Connecting to camera...")
        self.preview_lbl.setMinimumSize(460, 320)
        self.preview_lbl.box = list(self.cfg.get("hand_mouse_box", [0.50, 0.50, 0.55, 0.52]))
        self.preview_lbl.box_locked = bool(self.cfg.get("hand_mouse_box_locked", False))
        self.preview_lbl.box_changed.connect(self._on_canvas_box_changed)
        self.preview_lbl.setStyleSheet(
            "background-color: #07080A; border: 1px solid #2B2F36; border-radius: 6px; color: #9AA1AB;"
        )
        ll.addWidget(self.preview_lbl, 1)

        status_row = QHBoxLayout()
        self.status_lbl = QLabel("Ready • Waiting for camera")
        self.status_lbl.setObjectName("Telemetry")
        status_row.addWidget(self.status_lbl, 1)

        self.hand_pill = QLabel("HAND: ON")
        self.hand_pill.setStyleSheet("font-family: Consolas; font-size: 10px; font-weight: 700; color: #34D399;")
        status_row.addWidget(self.hand_pill)

        self.voice_pill = QLabel("VOICE: ON")
        self.voice_pill.setStyleSheet("font-family: Consolas; font-size: 10px; font-weight: 700; color: #4D8DFF;")
        status_row.addWidget(self.voice_pill)
        ll.addLayout(status_row)

        # RIGHT: Compact Tabbed Controls (matching original studio feel)
        self.right_panel = QFrame()
        self.right_panel.setObjectName("Panel")
        self.right_panel.setFixedWidth(430)
        rl = QVBoxLayout(self.right_panel)
        rl.setContentsMargins(6, 6, 6, 6)
        rl.setSpacing(0)

        self.tabs = QTabWidget()
        self.tabs.addTab(self._build_camera_tab(), "Camera")
        self.tabs.addTab(self._build_hand_tab(), "Hand Mouse")
        self.tabs.addTab(self._build_mic_tab(), "Mic")
        self.tabs.addTab(self._build_voice_tab(), "Voice")
        self.tabs.addTab(self._build_pro_tab(), "3D / Mocap")
        self.tabs.addTab(self._build_astro_tab(), "Astro")
        rl.addWidget(self.tabs)

        self.splitter.addWidget(left)
        self.splitter.addWidget(self.right_panel)
        self.splitter.setStretchFactor(0, 1)
        self.splitter.setStretchFactor(1, 0)
        root.addWidget(self.splitter, 1)
        self._refresh_pills()

    def _wrap_scroll(self, widget: QWidget) -> QScrollArea:
        sa = QScrollArea()
        sa.setWidgetResizable(True)
        sa.setWidget(widget)
        return sa

    def _section(self, layout: QVBoxLayout, title: str) -> QVBoxLayout:
        card = QFrame()
        card.setObjectName("Card")
        cl = QVBoxLayout(card)
        cl.setContentsMargins(10, 8, 10, 8)
        cl.setSpacing(6)
        lbl = QLabel(title.upper())
        lbl.setObjectName("SectionTitle")
        cl.addWidget(lbl)
        layout.addWidget(card)
        return cl

    def _add_slider(self, layout: QVBoxLayout, label: str, lo: int, hi: int, val: int, on_change):
        row = QHBoxLayout()
        lbl = QLabel(label)
        lbl.setFixedWidth(105)
        lbl.setObjectName("Muted")
        row.addWidget(lbl)
        sl = QSlider(Qt.Orientation.Horizontal)
        sl.setRange(lo, hi)
        sl.setValue(val)
        v_lbl = QLabel(str(val))
        v_lbl.setFixedWidth(34)
        v_lbl.setObjectName("Telemetry")
        v_lbl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        sl.valueChanged.connect(lambda v: (v_lbl.setText(str(v)), on_change(v)))
        row.addWidget(sl, 1)
        row.addWidget(v_lbl)
        layout.addLayout(row)

    # ------------------------------------------------------------------ Tabs
    def _build_camera_tab(self) -> QWidget:
        inner = QWidget()
        l = QVBoxLayout(inner)
        l.setContentsMargins(6, 8, 6, 8)
        l.setSpacing(8)

        s1 = self._section(l, "Camera Source")
        row = QHBoxLayout()
        self.cam_combo = QComboBox()
        self.cam_combo.currentIndexChanged.connect(self._on_cam_selected)
        row.addWidget(self.cam_combo, 1)
        rescan = QPushButton("Scan")
        rescan.clicked.connect(self._rescan_devices_async)
        row.addWidget(rescan)
        s1.addLayout(row)

        self.mode_combo = QComboBox()
        self.mode_combo.addItem("Clean RGB Webcam", "clean")
        self.mode_combo.addItem("Portrait Bokeh (Soft Depth Blur)", "bokeh")
        self.mode_combo.addItem("Green Screen (ToF Depth Key)", "green_screen")
        self.mode_combo.addItem("Dark Studio Backdrop (ToF Depth Key)", "dark_studio")
        self.mode_combo.addItem("Thermal Depth Heatmap", "depth")
        cur_m = self.cfg.get("camera_mode", "clean")
        for i in range(self.mode_combo.count()):
            if self.mode_combo.itemData(i) == cur_m:
                self.mode_combo.setCurrentIndex(i)
        self.mode_combo.currentIndexChanged.connect(self._on_mode_changed)
        s1.addWidget(self.mode_combo)

        frow = QHBoxLayout()
        fh = QCheckBox("Mirror")
        fh.setChecked(bool(self.cfg.get("flip_horizontal", True)))
        fh.toggled.connect(lambda v: self._set_cfg("flip_horizontal", v))
        fv = QCheckBox("Upside-Down (180°)")
        fv.setChecked(bool(self.cfg.get("flip_vertical", False)))
        fv.toggled.connect(lambda v: self._set_cfg("flip_vertical", v))
        frow.addWidget(fh)
        frow.addWidget(fv)
        s1.addLayout(frow)

        s2 = self._section(l, "ePTZ Framing & ISP Tuning")
        self._add_slider(s2, "Zoom %", 100, 300, int(float(self.cfg.get("zoom", 1.0)) * 100), lambda v: self._set_cfg("zoom", v / 100.0))
        self._add_slider(s2, "Pan X", -100, 100, int(float(self.cfg.get("pan_x", 0.0)) * 100), lambda v: self._set_cfg("pan_x", v / 100.0))
        self._add_slider(s2, "Tilt Y", -100, 100, int(float(self.cfg.get("tilt_y", 0.0)) * 100), lambda v: self._set_cfg("tilt_y", v / 100.0))
        self._add_slider(s2, "Brightness", -40, 40, int(self.cfg.get("brightness", 2)), lambda v: self._set_cfg("brightness", v))
        self._add_slider(s2, "Contrast %", 50, 180, int(float(self.cfg.get("contrast", 1.0)) * 100), lambda v: self._set_cfg("contrast", v / 100.0))
        self._add_slider(s2, "Gamma %", 50, 200, int(float(self.cfg.get("gamma", 1.0)) * 100), lambda v: self._set_cfg("gamma", v / 100.0))
        self._add_slider(s2, "Sharpness", 0, 150, int(self.cfg.get("sharpness", 0)), lambda v: self._set_cfg("sharpness", v))
        self._add_slider(s2, "Saturation %", 0, 200, int(float(self.cfg.get("saturation", 1.05)) * 100), lambda v: self._set_cfg("saturation", v / 100.0))
        self._add_slider(s2, "Warmth", -30, 30, int(self.cfg.get("warmth", 0)), lambda v: self._set_cfg("warmth", v))
        self._add_slider(s2, "Bokeh Blur", 5, 45, int(self.cfg.get("bokeh_blur", 21)), lambda v: self._set_cfg("bokeh_blur", v))
        self._add_slider(s2, "Depth Cutoff mm", 500, 4500, int(self.cfg.get("depth_cutoff_mm", 1800)), lambda v: self._set_cfg("depth_cutoff_mm", v))

        s3 = self._section(l, "Capture & Virtual Webcam")
        cap_row = QHBoxLayout()
        snap_btn = QPushButton("Snapshot")
        snap_btn.setObjectName("PrimaryBtn")
        snap_btn.clicked.connect(self._take_snapshot)
        cap_row.addWidget(snap_btn)
        self.rec_btn = QPushButton("Record MP4")
        self.rec_btn.setCheckable(True)
        self.rec_btn.toggled.connect(self._toggle_video_record)
        cap_row.addWidget(self.rec_btn)
        open_snaps_btn = QPushButton("Folder")
        open_snaps_btn.clicked.connect(self._open_snapshots_folder)
        cap_row.addWidget(open_snaps_btn)
        s3.addLayout(cap_row)

        self.vcam_chk = QCheckBox("Enable Virtual Webcam Output (Zoom / Teams / OBS)")
        self.vcam_chk.toggled.connect(self._toggle_vcam)
        s3.addWidget(self.vcam_chk)

        l.addStretch()
        return self._wrap_scroll(inner)

    def _build_toast(self):
        """Compact always-on-top screen toast confirming heard/executed commands."""
        self.toast = QFrame(None)
        self.toast.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowTransparentForInput
        )
        self.toast.setStyleSheet(
            "QFrame { background-color: rgba(21, 25, 34, 240); border: 1px solid #4D8DFF; border-radius: 8px; }"
        )
        tl = QVBoxLayout(self.toast)
        tl.setContentsMargins(14, 8, 14, 8)
        tl.setSpacing(2)
        self.toast_title = QLabel("COMMAND EXECUTED")
        self.toast_title.setStyleSheet("font-family: Consolas; font-size: 10px; font-weight: 700; color: #34D399; border: none;")
        self.toast_body = QLabel("")
        self.toast_body.setStyleSheet("font-size: 12px; font-weight: 600; color: #FFFFFF; border: none;")
        tl.addWidget(self.toast_title)
        tl.addWidget(self.toast_body)

        self._toast_timer = QTimer(self)
        self._toast_timer.setSingleShot(True)
        self._toast_timer.timeout.connect(self.toast.hide)

    def _show_toast(self, title: str, detail: str, color: str = "#34D399", duration_ms: int = 2400):
        self.toast_title.setText(title.upper())
        self.toast_title.setStyleSheet(f"font-family: Consolas; font-size: 10px; font-weight: 700; color: {color}; border: none;")
        self.toast.setStyleSheet(
            f"QFrame {{ background-color: rgba(21, 25, 34, 240); border: 1px solid {color}; border-radius: 8px; }}"
        )
        self.toast_body.setText(detail)
        self.toast.adjustSize()
        screen = QApplication.primaryScreen()
        if screen is not None:
            geo = screen.availableGeometry()
            x = geo.center().x() - self.toast.width() // 2
            y = geo.top() + 26
            self.toast.move(x, y)
        self.toast.show()
        self.toast.raise_()
        self._toast_timer.start(duration_ms)

    def _build_hand_tab(self) -> QWidget:
        inner = QWidget()
        l = QVBoxLayout(inner)
        l.setContentsMargins(6, 8, 6, 8)
        l.setSpacing(8)

        s1 = self._section(l, "Hand Mouse Pro")
        self.hm_chk = QCheckBox("Enable Touchless Hand Mouse")
        self.hm_chk.setChecked(bool(self.cfg.get("hand_mouse_enabled", True)))
        self.hm_chk.toggled.connect(self._set_hand_mouse)
        s1.addWidget(self.hm_chk)

        opts = QHBoxLayout()
        two_chk = QCheckBox("Two-Hand Only")
        two_chk.setChecked(bool(self.cfg.get("hand_mouse_two_hand", False)))
        two_chk.toggled.connect(lambda v: (self._set_cfg("hand_mouse_two_hand", v), setattr(self.hm_engine, "two_hand_only", v) if self.hm_engine else None))
        invx = QCheckBox("Invert X")
        invx.toggled.connect(lambda v: setattr(self.hm_engine, "invert_x", v) if self.hm_engine else None)
        invy = QCheckBox("Invert Y")
        invy.toggled.connect(lambda v: setattr(self.hm_engine, "invert_y", v) if self.hm_engine else None)
        opts.addWidget(two_chk)
        opts.addWidget(invx)
        opts.addWidget(invy)
        s1.addLayout(opts)

        hrow = QHBoxLayout()
        hrow.addWidget(QLabel("Hand:"))
        hc = QComboBox()
        hc.addItems(["right", "left"])
        hc.setCurrentText(str(self.cfg.get("hand_mouse_hand", "right")))
        hc.currentTextChanged.connect(lambda v: self._set_cfg("hand_mouse_hand", v))
        hrow.addWidget(hc)
        lk = QCheckBox("Lock Box")
        lk.setChecked(bool(self.cfg.get("hand_mouse_box_locked", False)))
        lk.toggled.connect(lambda v: (self._set_cfg("hand_mouse_box_locked", v), setattr(self.preview_lbl, "box_locked", bool(v))))
        hrow.addWidget(lk)
        s1.addLayout(hrow)

        micro_btn = QPushButton("Open Micro HUD (Full-Screen Control)")
        micro_btn.setObjectName("PrimaryBtn")
        micro_btn.clicked.connect(self._enter_micro_hud)
        s1.addWidget(micro_btn)

        s_box = self._section(l, "Control Box Calibration")
        bx = self.cfg.get("hand_mouse_box", [0.50, 0.50, 0.55, 0.52])
        self._box_vals = [float(bx[0]), float(bx[1]), float(bx[2]), float(bx[3])]
        self._add_slider(s_box, "Center X %", 10, 90, int(self._box_vals[0] * 100), lambda v: self._update_hm_box(0, v / 100.0))
        self._add_slider(s_box, "Center Y %", 10, 90, int(self._box_vals[1] * 100), lambda v: self._update_hm_box(1, v / 100.0))
        self._add_slider(s_box, "Width %", 15, 95, int(self._box_vals[2] * 100), lambda v: self._update_hm_box(2, v / 100.0))
        self._add_slider(s_box, "Height %", 15, 95, int(self._box_vals[3] * 100), lambda v: self._update_hm_box(3, v / 100.0))

        s2 = self._section(l, "Active App — Software-Specific Controls")
        self.active_app_lbl = QLabel("Active App: Global")
        self.active_app_lbl.setStyleSheet("font-family: Consolas; font-size: 11px; font-weight: 700; color: #34D399;")
        s2.addWidget(self.active_app_lbl)

        btn_row = QHBoxLayout()
        add_g_btn = QPushButton("+ New Hand Control")
        add_g_btn.setObjectName("PrimaryBtn")
        add_g_btn.clicked.connect(lambda: self._open_custom_command_dialog("gesture"))
        btn_row.addWidget(add_g_btn)
        add_v_btn = QPushButton("+ New Voice Word")
        add_v_btn.clicked.connect(lambda: self._open_custom_command_dialog("voice"))
        btn_row.addWidget(add_v_btn)
        mgr_btn = QPushButton("Manage / Apps")
        mgr_btn.clicked.connect(self._open_manage_commands_dialog)
        btn_row.addWidget(mgr_btn)
        s2.addLayout(btn_row)

        self.ctx_cmds_box = QTextBrowser()
        self.ctx_cmds_box.setMinimumHeight(140)
        self.ctx_cmds_box.setStyleSheet("background: #0B0C0E; border: 1px solid #2B2F36; border-radius: 4px; padding: 6px; font-size: 11px;")
        s2.addWidget(self.ctx_cmds_box)

        s3 = self._section(l, "Hand Gesture Commands")
        cheat_box = QTextBrowser()
        cheat_box.setMinimumHeight(180)
        cheat_box.setStyleSheet("background: #0B0C0E; border: 1px solid #2B2F36; border-radius: 4px; padding: 6px; font-size: 11px;")
        try:
            from hand_mouse_engine import HAND_MOUSE_CHEAT_SHEET

            html = "".join(
                f"<div style='margin-bottom:5px;'><b style='color:#4D8DFF;'>{g}</b><br/><span style='color:#C8CFD9;'>{d}</span></div>"
                for g, d in HAND_MOUSE_CHEAT_SHEET
            )
            cheat_box.setHtml(html)
        except Exception:
            cheat_box.setPlainText("Gesture list unavailable.")
        s3.addWidget(cheat_box)

        l.addStretch()
        return self._wrap_scroll(inner)

    def _update_hm_box(self, idx: int, val: float):
        self._box_vals[idx] = val
        self._set_cfg("hand_mouse_box", list(self._box_vals))
        if self.hm_engine is not None:
            try:
                self.hm_engine.set_control_region(*self._box_vals, save=True)
            except Exception:
                pass

    def _build_mic_tab(self) -> QWidget:
        inner = QWidget()
        l = QVBoxLayout(inner)
        l.setContentsMargins(6, 8, 6, 8)
        l.setSpacing(8)

        s1 = self._section(l, "Microphone Input")
        self.mic_combo = QComboBox()
        self.mic_combo.currentIndexChanged.connect(self._on_mic_selected)
        s1.addWidget(self.mic_combo)

        self.mic_meter = QProgressBar()
        self.mic_meter.setRange(0, 60)
        self.mic_meter.setValue(0)
        self.mic_meter.setTextVisible(False)
        s1.addWidget(self.mic_meter)

        s2 = self._section(l, "Audio DSP")
        self._add_slider(s2, "Gain (dB)", -10, 20, int(self.cfg.get("mic_gain_db", 4)), lambda v: self._set_mic_gain(v))
        self._add_slider(s2, "Noise Gate", -60, -15, int(self.cfg.get("noise_gate_db", -46)), lambda v: self._set_noise_gate(v))
        hp = QCheckBox("80 Hz High-Pass (cuts fan/AC hum)")
        hp.setChecked(bool(self.cfg.get("highpass_80hz", True)))
        hp.toggled.connect(self._set_highpass)
        s2.addWidget(hp)

        l.addStretch()
        return self._wrap_scroll(inner)

    def _build_voice_tab(self) -> QWidget:
        inner = QWidget()
        l = QVBoxLayout(inner)
        l.setContentsMargins(6, 8, 6, 8)
        l.setSpacing(8)

        s1 = self._section(l, "Offline Voice Commands")
        self.voice_chk = QCheckBox("Enable Voice Control (Vosk — Local)")
        self.voice_chk.setChecked(bool(self.cfg.get("voice_enabled", True)))
        self.voice_chk.toggled.connect(self._set_voice_enabled)
        s1.addWidget(self.voice_chk)

        wrow = QHBoxLayout()
        self.wake_chk = QCheckBox("Wake Word:")
        self.wake_chk.setChecked(bool(self.cfg.get("voice_require_wake", True)))
        self.wake_chk.toggled.connect(self._update_wake_cfg)
        wrow.addWidget(self.wake_chk)
        self.wake_combo = QComboBox()
        self.wake_combo.addItems(["astro", "computer", "jarvis", "friday", "custom"])
        self.wake_combo.setCurrentText(str(self.cfg.get("voice_wake_word", "astro")))
        self.wake_combo.currentTextChanged.connect(lambda _v: self._update_wake_cfg())
        wrow.addWidget(self.wake_combo, 1)
        s1.addLayout(wrow)

        cw_row = QHBoxLayout()
        cw_row.addWidget(QLabel("Custom Wake:"))
        self.custom_wake_edit = QLineEdit(str(self.cfg.get("voice_custom_wake", "")))
        self.custom_wake_edit.setPlaceholderText("e.g. nova")
        self.custom_wake_edit.editingFinished.connect(self._update_wake_cfg)
        cw_row.addWidget(self.custom_wake_edit, 1)
        s1.addLayout(cw_row)

        vopts = QHBoxLayout()
        chime_chk = QCheckBox("Chime on Command")
        chime_chk.setChecked(bool(self.cfg.get("voice_chime", True)))
        chime_chk.toggled.connect(lambda v: (self._set_cfg("voice_chime", v), setattr(self.voice_engine, "play_chime", v) if self.voice_engine else None))
        reply_chk = QCheckBox("Spoken Reply (TTS / ElevenLabs)")
        reply_chk.setChecked(bool(self.cfg.get("voice_reply", True)))
        reply_chk.toggled.connect(lambda v: self._set_cfg("voice_reply", v))
        vopts.addWidget(chime_chk)
        vopts.addWidget(reply_chk)
        s1.addLayout(vopts)

        self.voice_heard_lbl = QLabel("Last heard: —")
        self.voice_heard_lbl.setObjectName("Telemetry")
        self.voice_heard_lbl.setWordWrap(True)
        s1.addWidget(self.voice_heard_lbl)

        self.voice_log = QTextEdit()
        self.voice_log.setReadOnly(True)
        self.voice_log.setFixedHeight(85)
        self.voice_log.setStyleSheet("background: #0B0C0E; border: 1px solid #2B2F36; border-radius: 4px; padding: 4px; font-family: Consolas; font-size: 10px;")
        s1.addWidget(self.voice_log)

        s2 = self._section(l, "Voice Commands List")
        add_vc_btn = QPushButton("+ Add Custom Voice Command (Global or App-Specific)")
        add_vc_btn.setObjectName("PrimaryBtn")
        add_vc_btn.clicked.connect(lambda: self._open_custom_command_dialog("voice"))
        s2.addWidget(add_vc_btn)

        cmd_box = QTextBrowser()
        cmd_box.setMinimumHeight(240)
        cmd_box.setStyleSheet("background: #0B0C0E; border: 1px solid #2B2F36; border-radius: 4px; padding: 6px; font-size: 11px;")
        try:
            from voice_command_engine import VOICE_COMMANDS_HELP

            html = "".join(
                f"<div style='margin-bottom:5px;'><b style='color:#34D399;'>{c}</b><br/><span style='color:#C8CFD9;'>{d}</span></div>"
                for c, d in VOICE_COMMANDS_HELP
            )
            cmd_box.setHtml(html)
        except Exception:
            cmd_box.setPlainText("Voice command list unavailable.")
        s2.addWidget(cmd_box)

        l.addStretch()
        return self._wrap_scroll(inner)

    def _build_pro_tab(self) -> QWidget:
        inner = QWidget()
        l = QVBoxLayout(inner)
        l.setContentsMargins(6, 8, 6, 8)
        l.setSpacing(8)

        s1 = self._section(l, "3D TSDF Scanner")
        self.depth_status_lbl = QLabel("Works with Xbox One Kinect v2 or Intel RealSense.")
        self.depth_status_lbl.setObjectName("Muted")
        self.depth_status_lbl.setWordWrap(True)
        s1.addWidget(self.depth_status_lbl)

        grid = QGridLayout()
        grid.addWidget(QLabel("Frames:"), 0, 0)
        sf = QSpinBox()
        sf.setRange(1, 120)
        sf.setValue(int(self.cfg.get("scan_frames", 20)))
        sf.valueChanged.connect(lambda v: self._set_cfg("scan_frames", v))
        grid.addWidget(sf, 0, 1)
        grid.addWidget(QLabel("Min Depth mm:"), 1, 0)
        mn = QSpinBox()
        mn.setRange(200, 3000)
        mn.setValue(int(self.cfg.get("scan_min_depth_mm", 450)))
        grid.addWidget(mn, 1, 1)
        grid.addWidget(QLabel("Max Depth mm:"), 2, 0)
        mx = QSpinBox()
        mx.setRange(500, 8000)
        mx.setValue(int(self.cfg.get("scan_max_depth_mm", 4000)))
        grid.addWidget(mx, 2, 1)
        s1.addLayout(grid)

        sbtn_row = QHBoxLayout()
        scan_btn = QPushButton("Start 3D Scan")
        scan_btn.setObjectName("PrimaryBtn")
        scan_btn.clicked.connect(lambda: self._start_3d_scan(sf.value(), mn.value(), mx.value()))
        sbtn_row.addWidget(scan_btn)
        oscan_btn = QPushButton("Open Scans Folder")
        oscan_btn.clicked.connect(self._open_scans_folder)
        sbtn_row.addWidget(oscan_btn)
        s1.addLayout(sbtn_row)

        s2 = self._section(l, "Skeleton & OSC Stream")
        oc = QCheckBox("Enable OSC UDP Stream")
        oc.setChecked(bool(self.cfg.get("osc_enabled", False)))
        oc.toggled.connect(lambda v: self._set_cfg("osc_enabled", v))
        s2.addWidget(oc)
        orow = QHBoxLayout()
        orow.addWidget(QLineEdit(str(self.cfg.get("osc_ip", "127.0.0.1"))))
        op = QSpinBox()
        op.setRange(1024, 65535)
        op.setValue(int(self.cfg.get("osc_port", 9000)))
        orow.addWidget(op)
        s2.addLayout(orow)

        l.addStretch()
        return self._wrap_scroll(inner)

    def _build_astro_tab(self) -> QWidget:
        inner = QWidget()
        l = QVBoxLayout(inner)
        l.setContentsMargins(6, 8, 6, 8)
        l.setSpacing(8)

        s1 = self._section(l, "Astro AI Bridge")
        brow = QHBoxLayout()
        self.astro_url_edit = QLineEdit(self.cfg.get("astro_service_url", "http://127.0.0.1:8765"))
        brow.addWidget(self.astro_url_edit, 1)
        tb = QPushButton("Test")
        tb.clicked.connect(self._test_astro_connection)
        brow.addWidget(tb)
        s1.addLayout(brow)
        self.astro_conn_lbl = QLabel(f"Status: {self.astro.status_label()}")
        self.astro_conn_lbl.setObjectName("Telemetry")
        s1.addWidget(self.astro_conn_lbl)

        s2 = self._section(l, "Ask Astro")
        self.chat_log = QTextEdit()
        self.chat_log.setReadOnly(True)
        self.chat_log.setMinimumHeight(200)
        self.chat_log.setStyleSheet("background: #0B0C0E; border: 1px solid #2B2F36; border-radius: 4px; padding: 6px;")
        s2.addWidget(self.chat_log)

        crow = QHBoxLayout()
        self.chat_input = QLineEdit()
        self.chat_input.setPlaceholderText("Ask Astro anything...")
        self.chat_input.returnPressed.connect(self._send_astro_chat)
        crow.addWidget(self.chat_input, 1)
        sb = QPushButton("Send")
        sb.setObjectName("PrimaryBtn")
        sb.clicked.connect(self._send_astro_chat)
        crow.addWidget(sb)
        scr_b = QPushButton("Screen")
        scr_b.setToolTip("Attach screenshot for Astro Vision")
        scr_b.clicked.connect(self._send_astro_screen)
        crow.addWidget(scr_b)
        s2.addLayout(crow)

        s_sys = self._section(l, "System & Hotkeys")
        tray_chk = QCheckBox("Minimize to System Tray on Close (off = quit completely)")
        tray_chk.setChecked(bool(self.cfg.get("minimize_to_tray", False)))
        tray_chk.toggled.connect(lambda v: self._set_cfg("minimize_to_tray", v))
        s_sys.addWidget(tray_chk)

        boot_chk = QCheckBox("Start Augmented Workstation with Windows")
        boot_chk.setChecked(bool(self.cfg.get("start_with_windows", False)))
        boot_chk.toggled.connect(self._set_start_with_windows)
        s_sys.addWidget(boot_chk)

        hk_lbl = QLabel(
            "Global Hotkeys:\n"
            "  Ctrl+Alt+H  →  Toggle Hand Mouse\n"
            "  Ctrl+Alt+M  →  Toggle Micro HUD\n"
            "  Ctrl+Alt+V  →  Toggle Voice Commands"
        )
        hk_lbl.setObjectName("Telemetry")
        s_sys.addWidget(hk_lbl)

        priv = QLabel(f"Data: {DATA_DIR}")
        priv.setObjectName("Muted")
        priv.setWordWrap(True)
        l.addWidget(priv)
        l.addStretch()
        return self._wrap_scroll(inner)

    # ------------------------------------------------------------------ Hardware
    def _init_hardware_async(self):
        self._rescan_devices_async()
        threading.Thread(target=self._init_engines_bg, daemon=True).start()

    def _rescan_devices_async(self):
        def _w():
            self.sources_discovered.emit([discover_camera_sources(), list_microphones()])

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
            self.cam_mgr.open_source(cams[0])
            if any(c.has_depth for c in cams):
                self.depth_status_lbl.setText("Depth camera detected — 3D Scan & Skeleton ready.")
        else:
            self.status_lbl.setText("No camera detected — plug in a webcam and click Scan")

        self.audio_mgr.gain_db = float(self.cfg.get("mic_gain_db", 4.0))
        self.audio_mgr.noise_gate_db = float(self.cfg.get("noise_gate_db", -46.0))
        self.audio_mgr.highpass_80hz = bool(self.cfg.get("highpass_80hz", True))
        self.audio_mgr.start(None)

    def _init_engines_bg(self):
        try:
            from hand_mouse_engine import HandMouseEngine

            eng = HandMouseEngine(
                on_state_change=lambda active, pres, msg: self._on_hm_state(active, pres, msg),
            )
            eng.set_active(bool(self.cfg.get("hand_mouse_enabled", True)))
            self.hm_engine = eng
        except Exception as exc:
            self.hm_engine = None
            print(f"[Workstation v2] HandMouseEngine init failed: {exc}")

        try:
            from voice_command_engine import KinectVoiceCommandEngine

            model_dir = os.path.join(_root_dir(), "models", "vosk-model-small-en-us-0.15")
            ve = KinectVoiceCommandEngine(
                model_dir=model_dir,
                on_command=lambda act, phr: self.voice_event.emit(act, phr),
                on_partial=lambda part: self.voice_partial.emit(part),
                extra_phrases_provider=(self.hm_engine.get_all_voice_phrases if self.hm_engine else None),
                on_context_voice=(self.hm_engine.execute_context_voice_command if self.hm_engine else None),
            )
            ve.enabled = bool(self.cfg.get("voice_enabled", True))
            ve.set_wake_word_config(
                bool(self.cfg.get("voice_require_wake", True)),
                str(self.cfg.get("voice_wake_word", "astro")),
                "",
                reload_grammar=False,
            )
            self.voice_engine = ve
        except Exception as exc:
            self.voice_engine = None
            print(f"[Workstation v2] VoiceEngine init failed: {exc}")

    def _on_hm_state(self, active: bool, presenting: bool, msg: str):
        self.cfg["hand_mouse_enabled"] = bool(active)
        if isinstance(msg, str) and msg:
            self._last_command_text = msg
        QTimer.singleShot(0, self._sync_active_ui)

    def _sync_active_ui(self):
        ha = bool(self.cfg.get("hand_mouse_enabled", True))
        if hasattr(self, "hm_chk"):
            self.hm_chk.blockSignals(True)
            self.hm_chk.setChecked(ha)
            self.hm_chk.blockSignals(False)
        self._refresh_pills()
        if self.micro_hud.isVisible():
            self.micro_hud.update_state(ha, f"Hand Mouse • {'Active' if ha else 'Paused'}", self._last_command_text)

    def _on_audio_pcm16(self, pcm16: np.ndarray):
        if self.voice_engine is not None:
            self.voice_engine.feed_pcm16(pcm16)

    # ------------------------------------------------------------------ Loop
    def _tick_frame(self):
        bgr, depth, _body = self.cam_mgr.read_frame()
        if bgr is None:
            return
        proc = CameraManager.apply_processing(bgr, self.cfg, depth_mm=depth)
        if self.hm_engine is not None:
            try:
                mode_txt, app_name, _pres, _prog = self.hm_engine.process_frame(proc, draw_hud=True)
                if mode_txt:
                    self._last_command_text = f"{mode_txt} ({app_name})" if app_name else mode_txt
            except Exception as exc:
                self._last_command_text = f"HandMouse warning: {exc}"

        self._last_frame_bgr = proc
        if self._recording_video and self._video_writer is not None:
            try:
                self._video_writer.write(proc)
            except Exception:
                pass
        rgb = cv2.cvtColor(proc, cv2.COLOR_BGR2RGB)
        if self._vcam_enabled and self._vcam is not None:
            try:
                self._vcam.send(cv2.resize(rgb, (self._vcam.width, self._vcam.height)))
            except Exception:
                pass
        h, w, ch = rgb.shape
        qimg = QImage(rgb.data, w, h, ch * w, QImage.Format.Format_RGB888).copy()

        pix = QPixmap.fromImage(qimg).scaled(
            self.preview_lbl.size(),
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.FastTransformation,
        )
        self.preview_lbl.set_frame_pixmap(pix)
        self.status_lbl.setText(f"{self.cam_mgr.status_text}  •  {self.cam_mgr.fps:.1f} FPS  •  {self._last_command_text}")

        if self.micro_hud.isVisible():
            self.micro_hud.update_preview_rgb(qimg)
            ha = bool(self.cfg.get("hand_mouse_enabled", True))
            self.micro_hud.update_state(ha, f"Hand Mouse • {'Active' if ha else 'Paused'}", self._last_command_text)

    def _tick_meter(self):
        self.mic_meter.setValue(int(max(0.0, min(60.0, self.audio_mgr.level_db + 60.0))))
        if self.hm_engine is not None and hasattr(self, "active_app_lbl"):
            app_n = getattr(self.hm_engine, "app_name", "Global")
            if app_n != getattr(self, "_last_ctx_app", None):
                self._last_ctx_app = app_n
                self._refresh_context_commands()

    def _refresh_context_commands(self):
        if self.hm_engine is None or not hasattr(self, "ctx_cmds_box"):
            return
        try:
            app_name, prog, gestures, voices = self.hm_engine.get_active_context_commands()
            prog_tag = f" ({prog})" if prog else ""
            self.active_app_lbl.setText(f"Active App: {app_name}{prog_tag}")
            parts = [f"<div style='color:#4D8DFF;font-weight:bold;margin-bottom:4px;'>GESTURES ({app_name})</div>"]
            for g_key, detail in gestures:
                parts.append(f"<div style='margin-bottom:2px;'><b style='color:#34D399;'>{g_key}</b> → {detail}</div>")
            parts.append(f"<div style='color:#4D8DFF;font-weight:bold;margin:8px 0 4px;'>VOICE ({app_name})</div>")
            for phr, detail in voices:
                parts.append(f"<div style='margin-bottom:2px;'><b style='color:#FF8C42;'>\"{phr}\"</b> → {detail}</div>")
            self.ctx_cmds_box.setHtml("".join(parts))
        except Exception:
            pass

    def _open_custom_command_dialog(self, default_kind: str = "voice"):
        profiles = self.hm_engine.get_profile_names() if self.hm_engine is not None else ["Global"]
        cur_app = getattr(self.hm_engine, "app_name", "Global") if self.hm_engine is not None else "Global"
        default_prof = cur_app if cur_app in profiles else "Global"
        dlg = CustomCommandDialog(profiles, default_kind=default_kind, default_profile=default_prof, parent=self)
        if dlg.exec() and dlg.result_data and self.hm_engine is not None:
            d = dlg.result_data
            self.hm_engine.add_custom_command(
                d["profile_name"],
                d["cmd_kind"],
                d["trigger"],
                d["label"],
                keys_str=d["keys_str"],
                type_text=d["type_text"],
                open_target=d["open_target"],
            )
            if self.voice_engine is not None and d["cmd_kind"] == "voice":
                self.voice_engine.request_grammar_reload()
            self._last_ctx_app = None
            self._refresh_context_commands()
            self._show_toast("COMMAND SAVED", f"[{d['profile_name']}] {d['trigger']} → {d['label']}", "#34D399", 2800)

    def _on_canvas_box_changed(self, cx: float, cy: float, bw: float, bh: float):
        self._box_vals = [cx, cy, bw, bh]
        self._set_cfg("hand_mouse_box", list(self._box_vals))
        if self.hm_engine is not None:
            try:
                self.hm_engine.set_control_region(cx, cy, bw, bh, save=False)
            except Exception:
                pass

    def _open_manage_commands_dialog(self):
        dlg = ManageCommandsDialog(self.hm_engine, parent=self)
        dlg.exec()
        if dlg.changed:
            if self.voice_engine is not None:
                self.voice_engine.request_grammar_reload()
            self._last_ctx_app = None
            self._refresh_context_commands()
            self._show_toast("PROFILES UPDATED", "Custom commands & software profiles saved", "#34D399")

    def _take_snapshot(self):
        if self._last_frame_bgr is None:
            self._show_toast("SNAPSHOT", "No active camera frame yet", "#FF7A2F")
            return
        snaps_dir = os.path.join(DATA_DIR, "snapshots")
        os.makedirs(snaps_dir, exist_ok=True)
        path = os.path.join(snaps_dir, f"snapshot_{datetime.now().strftime('%Y%m%d_%H%M%S')}.png")
        cv2.imwrite(path, self._last_frame_bgr)
        self._show_toast("SNAPSHOT SAVED", os.path.basename(path), "#34D399")

    def _open_snapshots_folder(self):
        snaps_dir = os.path.join(DATA_DIR, "snapshots")
        os.makedirs(snaps_dir, exist_ok=True)
        os.startfile(snaps_dir)

    def _open_scans_folder(self):
        scans_dir = os.path.join(DATA_DIR, "scans")
        os.makedirs(scans_dir, exist_ok=True)
        os.startfile(scans_dir)

    def _toggle_vcam(self, on: bool):
        if not on:
            self._vcam_enabled = False
            if self._vcam is not None:
                try:
                    self._vcam.close()
                except Exception:
                    pass
                self._vcam = None
            self._show_toast("VIRTUAL WEBCAM", "Disabled", "#9AA1AB")
            return
        try:
            import pyvirtualcam

            self._vcam = pyvirtualcam.Camera(width=1280, height=720, fps=30)
            self._vcam_enabled = True
            self._show_toast("VIRTUAL WEBCAM", f"Active: {self._vcam.device}", "#34D399")
        except Exception as exc:
            self._vcam_enabled = False
            self.vcam_chk.blockSignals(True)
            self.vcam_chk.setChecked(False)
            self.vcam_chk.blockSignals(False)
            self._show_toast("VIRTUAL WEBCAM", f"Driver unavailable: {str(exc)[:48]}", "#FF7A2F", 3400)

    def _start_3d_scan(self, frames: int, min_mm: int, max_mm: int):
        if self.cam_mgr._kinect is None:
            self._show_toast("3D SCAN", "Connect Xbox One Kinect v2 to scan", "#FF7A2F", 3000)
            return
        self._show_toast("3D SCAN STARTED", f"Capturing {frames} frames...", "#4D8DFF", 3000)

        def _w():
            try:
                from scanner_3d_tsdf import Kinect3DScanner

                scans_dir = os.path.join(DATA_DIR, "scans")
                os.makedirs(scans_dir, exist_ok=True)
                scanner = Kinect3DScanner(self.cam_mgr._kinect)
                scanner.capture_temporal_superres_scan(
                    num_frames=frames,
                    min_depth_mm=min_mm,
                    max_depth_mm=max_mm,
                    output_dir=scans_dir,
                )
                self._show_toast("3D SCAN COMPLETE", "Saved to scans folder", "#34D399", 3500)
            except Exception as exc:
                self._show_toast("3D SCAN ERROR", str(exc)[:60], "#FF7A2F", 3500)

        threading.Thread(target=_w, daemon=True).start()

    def _refresh_pills(self):
        ha = bool(self.cfg.get("hand_mouse_enabled", True))
        self.hand_pill.setText("HAND: ON" if ha else "HAND: OFF")
        self.hand_pill.setStyleSheet(
            f"font-family: Consolas; font-size: 10px; font-weight: 700; color: {'#34D399' if ha else '#FF7A2F'};"
        )
        va = bool(self.cfg.get("voice_enabled", True))
        self.voice_pill.setText(f"VOICE: '{self.cfg.get('voice_wake_word','astro').upper()}'" if va else "VOICE: OFF")
        self.voice_pill.setStyleSheet(
            f"font-family: Consolas; font-size: 10px; font-weight: 700; color: {'#4D8DFF' if va else '#9AA1AB'};"
        )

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
        for k, b in self._preset_btns.items():
            b.setProperty("active", k == key)
            b.style().unpolish(b)
            b.style().polish(b)
        if info.get("micro_hud", False):
            self._enter_micro_hud()

    def _toggle_controls(self):
        self._controls_visible = not self._controls_visible
        self.right_panel.setVisible(self._controls_visible)
        self.toggle_btn.setText("Hide Controls" if self._controls_visible else "Show Controls")

    def _set_cfg(self, key: str, value: Any):
        self.cfg[key] = value
        save_settings(self.cfg)

    def _on_cam_selected(self, idx: int):
        if 0 <= idx < len(self.camera_sources):
            _ok, msg = self.cam_mgr.open_source(self.camera_sources[idx])
            self.status_lbl.setText(msg)

    def _on_mode_changed(self, idx: int):
        m = self.mode_combo.itemData(idx)
        if m:
            self._set_cfg("camera_mode", m)

    def _on_mic_selected(self, idx: int):
        self.audio_mgr.start(self.mic_combo.itemData(idx))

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
        self.hm_chk.blockSignals(True)
        self.hm_chk.setChecked(bool(on))
        self.hm_chk.blockSignals(False)
        if self.hm_engine is not None:
            self.hm_engine.set_active(bool(on))
        self._refresh_pills()

    def _toggle_hand_mouse(self):
        self._set_hand_mouse(not self.cfg.get("hand_mouse_enabled", True))

    def _set_voice_enabled(self, on: bool):
        self.cfg["voice_enabled"] = bool(on)
        save_settings(self.cfg)
        self.voice_chk.blockSignals(True)
        self.voice_chk.setChecked(bool(on))
        self.voice_chk.blockSignals(False)
        if self.voice_engine is not None:
            self.voice_engine.enabled = bool(on)
        self._refresh_pills()

    def _toggle_voice_commands(self):
        self._set_voice_enabled(not self.cfg.get("voice_enabled", True))

    def _update_wake_cfg(self):
        req = self.wake_chk.isChecked()
        ww = self.wake_combo.currentText()
        cw = self.custom_wake_edit.text().strip().lower() if hasattr(self, "custom_wake_edit") else ""
        self._set_cfg("voice_require_wake", req)
        self._set_cfg("voice_wake_word", ww)
        self._set_cfg("voice_custom_wake", cw)
        if self.voice_engine is not None:
            self.voice_engine.set_wake_word_config(req, ww, cw, reload_grammar=True)
        self._refresh_pills()

    def _toggle_video_record(self, on: bool):
        if not on:
            self._recording_video = False
            if self._video_writer is not None:
                try:
                    self._video_writer.release()
                except Exception:
                    pass
                self._video_writer = None
            self.rec_btn.setText("Record MP4")
            self._show_toast("RECORDING STOPPED", "Saved to recordings folder", "#34D399")
            return
        if self._last_frame_bgr is None:
            self.rec_btn.setChecked(False)
            self._show_toast("RECORDING", "No active camera frame", "#FF7A2F")
            return
        rec_dir = os.path.join(DATA_DIR, "recordings")
        os.makedirs(rec_dir, exist_ok=True)
        h, w = self._last_frame_bgr.shape[:2]
        out_path = os.path.join(rec_dir, f"workstation_{datetime.now().strftime('%Y%m%d_%H%M%S')}.mp4")
        fourcc = cv2.VideoWriter_fourcc(*"mp4v")
        self._video_writer = cv2.VideoWriter(out_path, fourcc, 30.0, (w, h))
        self._recording_video = True
        self.rec_btn.setText("Stop Recording")
        self._show_toast("RECORDING STARTED", os.path.basename(out_path), "#FF7A2F")

    def _send_astro_screen(self):
        q = self.chat_input.text().strip() or "Look at my screen and help me with what's shown."
        self.chat_input.clear()
        self.chat_log.append(f"<b>You [Screen]:</b> {q}")
        self.astro.ask_async(q, lambda r, a, e: self.astro_reply_ready.emit(r, a, e or ""), include_screen=True)

    def _on_voice_partial(self, part: str):
        if part:
            self.voice_heard_lbl.setText(f'Hearing: "{part}..."')

    def _on_voice_event(self, action_id: str, phrase: str):
        ts = datetime.now().strftime("%H:%M:%S")
        self._last_command_text = f"Voice: {phrase}"
        self.voice_heard_lbl.setText(f"Executed: {phrase}")
        self.voice_log.append(f"<span style='color:#9AA1AB;'>[{ts}]</span> <b style='color:#34D399;'>{phrase}</b> → {action_id}")
        if action_id == "wake_listening":
            self._show_toast("WAKE WORD HEARD", f'"{phrase.upper()}" — Listening...', "#4D8DFF", 2800)
            self.astro.play_sfx("wake")
            self.astro.speak("Yes?")
        elif action_id == "hm_on":
            self._set_hand_mouse(True)
            self._show_toast("COMMAND EXECUTED", "Hand Mouse → ON", "#34D399")
            self.astro.speak("Hand mouse on")
        elif action_id == "hm_off":
            self._set_hand_mouse(False)
            self._show_toast("COMMAND EXECUTED", "Hand Mouse → OFF", "#FF7A2F")
            self.astro.speak("Hand mouse off")
        elif action_id.startswith("app_launched:"):
            app_name = action_id.split(":", 1)[1]
            self._show_toast("LAUNCHING APP", app_name, "#34D399")
            self.astro.play_sfx("open")
            self.astro.speak(f"Opening {app_name}")
        elif action_id.startswith("app_closed:"):
            app_name = action_id.split(":", 1)[1]
            self._show_toast("CLOSING APP", app_name, "#FF7A2F")
            self.astro.play_sfx("close")
        elif action_id.startswith("ctx_executed:"):
            lbl = action_id.split(":", 1)[1]
            self._show_toast("APP COMMAND", lbl, "#34D399")
        elif action_id.startswith("assistant_query:"):
            q = action_id.split(":", 1)[1]
            self._show_toast("ASKING ASTRO", q, "#4D8DFF", 3000)
            self.astro.ask_async(q, lambda r, a, e: self.astro_reply_ready.emit(r, a, e or ""))
        else:
            self._show_toast("COMMAND EXECUTED", f"{phrase}", "#34D399")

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
        self.tabs.setCurrentIndex(5)

    def _test_astro_connection(self):
        url = self.astro_url_edit.text().strip() or "http://127.0.0.1:8765"
        self.astro.base_url = url
        self._set_cfg("astro_service_url", url)
        self.astro.check_service(timeout=1.0)
        self.astro_conn_lbl.setText(f"Status: {self.astro.status_label()}")

    def _send_astro_chat(self):
        q = self.chat_input.text().strip()
        if not q:
            return
        self.chat_input.clear()
        self.chat_log.append(f"<b>You:</b> {q}")
        self.astro.ask_async(q, lambda r, a, e: self.astro_reply_ready.emit(r, a, e or ""))

    def _on_astro_reply(self, reply: str, actions: list, err: str):
        if err:
            self.chat_log.append(f"<span style='color:#FF7A2F;'><b>Astro:</b> {err}</span>")
            return
        self.chat_log.append(f"<span style='color:#34D399;'><b>Astro:</b></span> {reply}")
        if reply:
            self.astro.speak(reply)

    def _show_onboarding(self):
        dlg = OnboardingDialog(
            [c.label for c in self.camera_sources],
            [name for _i, name in self.mics],
            self.cfg,
            parent=self,
        )
        if dlg.exec():
            self.cfg.update(dlg.cfg)
            save_settings(self.cfg)
            self.astro.base_url = self.cfg.get("astro_service_url", "http://127.0.0.1:8765")
            self.apply_profile(self.cfg.get("active_profile", "desk_gesture"))

    def _build_tray(self):
        self.tray = None
        if not QSystemTrayIcon.isSystemTrayAvailable():
            return
        ico_path = os.path.join(_root_dir(), "assets", "astraxis.ico")
        icon = QIcon(ico_path) if os.path.exists(ico_path) else self.windowIcon()
        tray = QSystemTrayIcon(icon, self)
        tray.setToolTip(f"{APP_NAME} — {APP_PUBLISHER}")

        menu = QMenu()
        a_show = QAction("Show Workstation", self)
        a_show.triggered.connect(self._exit_micro_hud)
        a_hud = QAction("Micro HUD (Ctrl+Alt+M)", self)
        a_hud.triggered.connect(self._enter_micro_hud)
        a_hand = QAction("Toggle Hand Mouse (Ctrl+Alt+H)", self)
        a_hand.triggered.connect(self._toggle_hand_mouse)
        a_voice = QAction("Toggle Voice (Ctrl+Alt+V)", self)
        a_voice.triggered.connect(self._toggle_voice_commands)
        a_quit = QAction("Quit", self)
        a_quit.triggered.connect(self._quit_app)
        for act in (a_show, a_hud, a_hand, a_voice):
            menu.addAction(act)
        menu.addSeparator()
        menu.addAction(a_quit)
        tray.setContextMenu(menu)
        tray.activated.connect(lambda reason: self._exit_micro_hud() if reason == QSystemTrayIcon.ActivationReason.DoubleClick else None)
        tray.show()
        self.tray = tray

    def _toggle_micro_hud(self):
        if self.micro_hud.isVisible():
            self._exit_micro_hud()
        else:
            self._enter_micro_hud()

    def _set_start_with_windows(self, enable: bool):
        self._set_cfg("start_with_windows", bool(enable))
        if sys.platform != "win32":
            return
        try:
            import winreg

            key_path = r"Software\Microsoft\Windows\CurrentVersion\Run"
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path, 0, winreg.KEY_SET_VALUE) as key:
                if enable:
                    if getattr(sys, "frozen", False):
                        cmd = f'"{sys.executable}"'
                    else:
                        cmd = f'"{sys.executable}" -m workstation.main'
                    winreg.SetValueEx(key, "AstraxisAugmentedWorkstation", 0, winreg.REG_SZ, cmd)
                else:
                    try:
                        winreg.DeleteValue(key, "AstraxisAugmentedWorkstation")
                    except FileNotFoundError:
                        pass
            self._show_toast("STARTUP", "Enabled on Windows login" if enable else "Disabled on login", "#34D399")
        except Exception as exc:
            self._show_toast("STARTUP ERROR", str(exc)[:48], "#FF7A2F")

    def _quit_app(self):
        self._force_quit = True
        self.close()

    def closeEvent(self, event):
        if not self._force_quit and self.cfg.get("minimize_to_tray", False) and self.tray is not None:
            event.ignore()
            self.hide()
            self._show_toast("STILL RUNNING", "Minimized to System Tray (Right-click icon to Quit)", "#4D8DFF", 2600)
            return
        self._frame_timer.stop()
        self._meter_timer.stop()
        self.hotkeys.stop()
        if self._video_writer is not None:
            try:
                self._video_writer.release()
            except Exception:
                pass
            self._video_writer = None
        if self._vcam is not None:
            try:
                self._vcam.close()
            except Exception:
                pass
            self._vcam = None
        if self.tray is not None:
            self.tray.hide()
        self.toast.close()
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
        QApplication.quit()

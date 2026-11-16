# -*- coding: utf-8 -*-
"""
kinect_studio_gui.py
All-in-One Interactive Desktop GUI for Xbox One Kinect (Kinect v2)
Provides real-time embedded video preview, regular webcam & microphone controls,
ePTZ digital zoom/pan/tilt, ISP color grading, hardware ToF depth-keying & bokeh,
Active IR night-vision, 4-mic beamforming radar + DSP, 3D scanning, and 3D OSC mocap.
"""

import ctypes
import json
import math
import os
import subprocess
import sys
import threading
import time
import tkinter as tk
from datetime import datetime
from tkinter import filedialog, messagebox, ttk
from typing import Any, Dict, List, Optional, Tuple
import wave

import cv2
import numpy as np
from PIL import Image, ImageTk
from pythonosc import udp_client
from scipy.signal import butter, sosfilt
import sounddevice as sd

from kinect_v2_core import BONE_CONNECTIONS, JOINT_NAMES, AudioBeamState, KinectV2Core
from motion_tracker_hybrid import OneEuroFilter
from hand_mouse_engine import (
    HAND_MOUSE_CHEAT_SHEET,
    SETTINGS_PATH as HM_SETTINGS_PATH,
    HandMouseEngine,
    HandMouseOverlay,
    target_rect as hm_target_rect,
)
from voice_command_engine import (
    VOICE_COMMANDS_HELP,
    KinectVoiceCommandEngine,
    launch_solidworks_ai_gui,
)

WORKSPACE_DIR = os.path.dirname(os.path.abspath(__file__))
PRESET_PATH = os.path.join(WORKSPACE_DIR, "camera_mic_preset.json")


class KinectStudioGUI:
    CAMERA_MODES = [
        "Regular Webcam (1080p Clean RGB)",
        "Portrait Bokeh (Optical ToF Depth Blur)",
        "Hardware Green Screen (ToF Depth Key)",
        "Dark Studio Backdrop (ToF Depth Key)",
        "Active IR Night-Vision (Zero-Light)",
        "Thermal ToF Depth Map (Heatmap)",
    ]

    def __init__(self, root: tk.Tk):
        self.root = root
        self.root.title("Stark Control Software — Kinect v2 Camera, Mic, 3D Scanner, Voice & Gesture Control")
        self.root.geometry("1360x820")
        self.root.minsize(1180, 740)
        self.root.configure(bg="#111318")
        self.root.lift()
        self.root.attributes("-topmost", True)
        self.root.after(500, lambda: self.root.attributes("-topmost", False))

        # Ensure output directories exist
        for folder in ("snapshots", "recordings", "scans", "mocap_recordings", "audio_recordings"):
            os.makedirs(os.path.join(WORKSPACE_DIR, folder), exist_ok=True)

        # ---- State Variables (Backed by Tkinter Vars for live sliders) ----
        self.mode_var = tk.StringVar(value=self.CAMERA_MODES[0])
        self.unmirror_var = tk.BooleanVar(value=True)
        self.upside_down_var = tk.BooleanVar(value=False)
        self.crop_desk_var = tk.BooleanVar(value=False)
        self.show_hud_var = tk.BooleanVar(value=True)

        # ePTZ Framing
        self.zoom_var = tk.DoubleVar(value=1.0)
        self.pan_x_var = tk.DoubleVar(value=0.0)
        self.tilt_y_var = tk.DoubleVar(value=0.0)

        # ISP Image Adjustments
        self.brightness_var = tk.DoubleVar(value=0.0)
        self.contrast_var = tk.DoubleVar(value=1.0)
        self.saturation_var = tk.DoubleVar(value=1.0)
        self.gamma_var = tk.DoubleVar(value=1.0)
        self.sharpness_var = tk.DoubleVar(value=0.0)
        self.warmth_var = tk.DoubleVar(value=0.0)

        # ToF Depth Key / Bokeh / 3D Scan Settings
        self.depth_cutoff_var = tk.IntVar(value=1800)
        self.bokeh_blur_var = tk.IntVar(value=25)
        self.edge_feather_var = tk.IntVar(value=7)
        self.use_body_mask_var = tk.BooleanVar(value=True)
        self.strip_flying_px_var = tk.BooleanVar(value=True)
        self.scan_min_depth_var = tk.IntVar(value=450)
        self.scan_max_depth_var = tk.IntVar(value=4000)
        self.scan_frames_var = tk.IntVar(value=20)
        self.scan_tag_var = tk.StringVar(value="studio_scan")
        self.scan_auto_view_var = tk.BooleanVar(value=False)

        # Microphone & 4-Mic Array Settings
        self.mic_gain_db_var = tk.DoubleVar(value=6.0)
        self.noise_gate_db_var = tk.DoubleVar(value=-48.0)
        self.mic_highpass_var = tk.BooleanVar(value=True)
        self.mic_compressor_var = tk.BooleanVar(value=True)
        self.mic_monitor_var = tk.BooleanVar(value=False)

        # 3D Motion Tracking & OSC Settings
        self.show_skeleton_var = tk.BooleanVar(value=False)
        self.enable_osc_var = tk.BooleanVar(value=True)
        self.osc_ip_var = tk.StringVar(value="127.0.0.1")
        self.osc_port_var = tk.IntVar(value=9000)

        # Voice Control Settings
        self.voice_enabled_var = tk.BooleanVar(value=True)
        self.voice_wake_word_var = tk.BooleanVar(value=True)
        self.voice_wake_choice_var = tk.StringVar(value="jarvis")
        self.voice_custom_wake_var = tk.StringVar(value="")
        self.voice_chime_var = tk.BooleanVar(value=True)
        self.voice_last_heard_var = tk.StringVar(value="Listening on 4-Mic Array...")
        self.voice_engine: Optional[KinectVoiceCommandEngine] = None
        self.voice_toast_text: str = ""
        self.voice_toast_until: float = 0.0

        # Hand Mouse Pro (Tony Stark Computer Control) Settings
        self.hm_enabled_var = tk.BooleanVar(value=True)
        self.hm_two_hand_only_var = tk.BooleanVar(value=False)
        self.hm_invert_x_var = tk.BooleanVar(value=False)
        self.hm_invert_y_var = tk.BooleanVar(value=False)
        self.hm_gesture_wake_var = tk.BooleanVar(value=True)
        self.hm_commands_var = tk.BooleanVar(value=True)
        self.hm_steady_var = tk.BooleanVar(value=True)
        self.hm_far_var = tk.BooleanVar(value=False)
        self.hm_far_zoom_var = tk.DoubleVar(value=2.5)
        self.hm_hand_var = tk.StringVar(value="right")
        self.hm_monitor_var = tk.StringVar(value="0: All Monitors")
        self.hm_smooth_var = tk.DoubleVar(value=1.0)
        self.hm_status_var = tk.StringVar(value="Hand Mouse ON (1-Hand + 2-Hand Pro) • Hold Both Fists 1s or Ctrl+Alt+H")
        self.hm_active_app_var = tk.StringVar(value="Active App: Global / Desktop")
        self.hm_engine: Optional[HandMouseEngine] = None
        self.hm_overlay: Optional[HandMouseOverlay] = None

        # Virtual Camera
        self.vcam_enabled_var = tk.BooleanVar(value=True)
        self.vcam = None
        self.vcam_status_text = tk.StringVar(value="Initializing...")

        # Load saved preset if exists
        self._load_preset()

        # Runtime objects
        self.running = True
        self.kinect: Optional[KinectV2Core] = None
        self.clahe = cv2.createCLAHE(clipLimit=3.0, tileGridSize=(8, 8))
        self.gamma_lut_cache: Tuple[float, np.ndarray] = (1.0, np.arange(256, dtype=np.uint8))
        self.body_filters: Dict[int, OneEuroFilter] = {}
        self.osc_client = udp_client.SimpleUDPClient(self.osc_ip_var.get(), self.osc_port_var.get())

        # Recording states
        self.video_writer: Optional[cv2.VideoWriter] = None
        self.video_rec_active = False
        self.mocap_rec_active = False
        self.mocap_frames: List[Dict] = []
        self.audio_rec_active = False
        self.audio_chunks: List[np.ndarray] = []
        self.scanning_busy = False
        self.last_scan_pcd: Optional[Any] = None
        self.last_processed_1080p: Optional[np.ndarray] = None

        # Audio stream state
        self.audio_rms_db: float = -60.0
        self.audio_peak: float = 0.0
        self.latest_beam: Optional[AudioBeamState] = None
        self._sos_hp = butter(4, 80.0, btype="highpass", fs=16000, output="sos")
        self._audio_in_stream: Optional[sd.InputStream] = None
        self._audio_out_stream: Optional[sd.OutputStream] = None

        # Build UI and render window immediately (<0.3s startup)
        self._configure_styles()
        self._build_layout()
        self.root.update_idletasks()
        self.root.update()

        # Start hardware threads
        self.root.after(100, self._deferred_hardware_start)
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)

    def _deferred_hardware_start(self):
        try:
            self.hm_engine = HandMouseEngine(
                overlay_callback=lambda p: self.root.after(0, self._apply_hm_overlay_payload, p),
                on_state_change=lambda act, pres, app: self.root.after(0, self._sync_hm_ui_state, act, pres, app),
            )
            self.hm_engine.on_context_change = lambda: self.root.after(0, self._refresh_context_commands_ui)
            self.hm_overlay = HandMouseOverlay(
                self.root,
                hm_target_rect(self.hm_engine.monitors, 0),
                self.hm_engine.settings.get("laser_color", "#ff2020"),
                self.hm_engine.settings.get("pen_color", "#ffd000"),
            )
            # Populate monitor dropdown options
            mon_opts = ["0: All Monitors"] + [
                f"{i}: {r - l}x{b - t} ({l},{t})" for i, (l, t, r, b) in enumerate(self.hm_engine.monitors, 1)
            ]
            if hasattr(self, "hm_mon_combo"):
                self.hm_mon_combo["values"] = mon_opts
            self.hm_engine.invert_x = bool(self.hm_invert_x_var.get())
            self.hm_engine.invert_y = bool(self.hm_invert_y_var.get())
            self._sync_hm_ui_state(self.hm_engine.active, self.hm_engine.presenting, self.hm_engine.current_app)
            self._refresh_context_commands_ui()
        except Exception as e:
            print(f"[HandMouse] Init warning: {e}")

        model_path = os.path.join(WORKSPACE_DIR, "models", "vosk-model-small-en-us-0.15")
        self.voice_engine = KinectVoiceCommandEngine(
            model_dir=model_path,
            on_command=lambda act, phr: self.root.after(0, self._execute_voice_command, act, phr),
            on_partial=lambda part: self.root.after(0, lambda: self.voice_last_heard_var.set(f'Hearing: "{part}..."')),
            extra_phrases_provider=(self.hm_engine.get_all_voice_phrases if self.hm_engine else None),
            on_context_voice=(self.hm_engine.execute_context_voice_command if self.hm_engine else None),
        )
        self.voice_engine.enabled = bool(self.voice_enabled_var.get())
        self.voice_engine.play_chime = bool(self.voice_chime_var.get())
        self.voice_engine.set_wake_word_config(
            bool(self.voice_wake_word_var.get()),
            self.voice_wake_choice_var.get(),
            self.voice_custom_wake_var.get(),
            reload_grammar=False,
        )
        self._init_virtual_camera()
        self._start_audio_engine()
        self.sensor_thread = threading.Thread(target=self._sensor_loop, daemon=True)
        self.sensor_thread.start()

    def _configure_styles(self):
        style = ttk.Style()
        try:
            style.theme_use("clam")
        except Exception:
            pass
        style.configure("TNotebook", background="#161922", borderwidth=0)
        style.configure(
            "TNotebook.Tab",
            background="#1e2330",
            foreground="#b8c4d8",
            padding=(12, 7),
            font=("Segoe UI", 9, "bold"),
        )
        style.map(
            "TNotebook.Tab",
            background=[("selected", "#00b894")],
            foreground=[("selected", "#0b0e14")],
        )

    def _build_layout(self):
        # Top Header Bar (Fixed height so telemetry text updates never cause layout reflow)
        top_bar = tk.Frame(self.root, bg="#181c26", height=46, padx=16)
        top_bar.pack(side=tk.TOP, fill=tk.X)
        top_bar.pack_propagate(False)

        tk.Label(
            top_bar,
            text="STARK CONTROL SOFTWARE — VOICE, GESTURE, CAMERA, 3D SCANNER & MOCAP",
            font=("Segoe UI", 12, "bold"),
            fg="#00f5c4",
            bg="#181c26",
        ).pack(side=tk.LEFT, pady=8)

        self.telemetry_lbl = tk.Label(
            top_bar,
            text="Connecting to Kinect v2...",
            font=("Consolas", 9),
            fg="#7ee8fa",
            bg="#181c26",
            width=58,
            anchor="e",
        )
        self.telemetry_lbl.pack(side=tk.RIGHT, pady=8)

        # Main Split Body: Right = Fixed Tabbed Control Panel, Left = Video Preview + Fixed Bottom Toolbar
        body = tk.Frame(self.root, bg="#111318")
        body.pack(side=tk.TOP, fill=tk.BOTH, expand=True, padx=12, pady=8)

        # ---- RIGHT PANEL: Tabbed Controls (Fixed Width 445, packed first so it never shifts) ----
        right_panel = tk.Frame(body, bg="#161922", width=445)
        right_panel.pack(side=tk.RIGHT, fill=tk.Y, padx=(10, 0))
        right_panel.pack_propagate(False)

        notebook = ttk.Notebook(right_panel)
        notebook.pack(fill=tk.BOTH, expand=True)

        tab_cam = tk.Frame(notebook, bg="#161922", padx=12, pady=10)
        tab_hm = tk.Frame(notebook, bg="#161922", padx=12, pady=10)
        tab_mic = tk.Frame(notebook, bg="#161922", padx=12, pady=10)
        tab_voice = tk.Frame(notebook, bg="#161922", padx=12, pady=10)
        tab_depth = tk.Frame(notebook, bg="#161922", padx=12, pady=10)
        tab_mocap = tk.Frame(notebook, bg="#161922", padx=12, pady=10)

        notebook.add(tab_cam, text="📹 Camera")
        notebook.add(tab_hm, text="🖐️ Hand Mouse")
        notebook.add(tab_mic, text="🎙️ Mic")
        notebook.add(tab_voice, text="🗣️ Voice")
        notebook.add(tab_depth, text="🌊 3D")
        notebook.add(tab_mocap, text="🦴 Mocap")

        self._build_camera_tab(tab_cam)
        self._build_hand_mouse_tab(tab_hm)
        self._build_mic_tab(tab_mic)
        self._build_voice_tab(tab_voice)
        self._build_depth_tab(tab_depth)
        self._build_mocap_tab(tab_mocap)

        # ---- LEFT PANEL: Fixed Bottom Status & Toolbar packed FIRST (side=BOTTOM), Video Canvas LAST ----
        left_panel = tk.Frame(body, bg="#111318")
        left_panel.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

        status_frame = tk.Frame(left_panel, bg="#111318", height=24)
        status_frame.pack(side=tk.BOTTOM, fill=tk.X, pady=(4, 0))
        status_frame.pack_propagate(False)

        self.status_bar_lbl = tk.Label(
            status_frame,
            text="Ready • DirectShow Webcam Index 0 Active • 4-Mic Array Active",
            font=("Segoe UI", 9),
            fg="#9aa8bc",
            bg="#111318",
            anchor="w",
        )
        self.status_bar_lbl.pack(side=tk.LEFT, fill=tk.X, expand=True)

        # Bottom Quick-Action Toolbar (Fixed 48px height, pack_propagate=False so it NEVER shrinks or collapses)
        action_bar = tk.Frame(
            left_panel,
            bg="#181c26",
            height=48,
            padx=10,
            highlightbackground="#283044",
            highlightthickness=1,
        )
        action_bar.pack(side=tk.BOTTOM, fill=tk.X, pady=(8, 0))
        action_bar.pack_propagate(False)

        self._make_action_btn(action_bar, "📸 Snapshot (1080p)", self._take_snapshot, "#00b894", "#081014").pack(
            side=tk.LEFT, padx=4, pady=7
        )
        self.vid_btn = self._make_action_btn(
            action_bar, "🎥 Record Video", self._toggle_video_recording, "#2b3548", "#ffffff"
        )
        self.vid_btn.pack(side=tk.LEFT, padx=4, pady=7)

        self.scan_btn = self._make_action_btn(
            action_bar,
            f"🧊 {self.scan_frames_var.get()}-Frame 3D Scan (.PLY)",
            self._open_scan_options_dialog,
            "#0984e3",
            "#ffffff",
        )
        self.scan_btn.pack(side=tk.LEFT, padx=4, pady=7)

        self._make_action_btn(action_bar, "👁️ View Last 3D Scan", self._view_last_scan, "#2b3548", "#ffffff").pack(
            side=tk.LEFT, padx=4, pady=7
        )
        self.hm_btn = self._make_action_btn(
            action_bar, "🖐️ Hand Mouse: OFF", self._toggle_hand_mouse_btn, "#2b3548", "#ffcc66"
        )
        self.hm_btn.pack(side=tk.LEFT, padx=4, pady=7)
        self._make_action_btn(action_bar, "🔄 Reset Sliders", self._reset_defaults, "#2b3548", "#ffcc66").pack(
            side=tk.RIGHT, padx=4, pady=7
        )
        self._make_action_btn(action_bar, "💾 Save Preset", self._save_preset, "#2b3548", "#00f5c4").pack(
            side=tk.RIGHT, padx=4, pady=7
        )

        # Video Canvas Container (pack_propagate=False prevents video frames from ever resizing the window or toolbars)
        canvas_frame = tk.Frame(left_panel, bg="#0a0c10", highlightbackground="#283044", highlightthickness=1)
        canvas_frame.pack(side=tk.TOP, fill=tk.BOTH, expand=True)
        canvas_frame.pack_propagate(False)

        self.video_canvas = tk.Canvas(canvas_frame, bg="#0a0c10", bd=0, highlightthickness=0)
        self.video_canvas.pack(fill=tk.BOTH, expand=True)
        self._canvas_img_id = None

    def _make_action_btn(self, parent, text, cmd, bg, fg):
        return tk.Button(
            parent,
            text=text,
            command=cmd,
            bg=bg,
            fg=fg,
            activebackground="#00e6b8",
            activeforeground="#000000",
            font=("Segoe UI", 9, "bold"),
            relief=tk.FLAT,
            padx=10,
            pady=5,
            cursor="hand2",
        )

    def _add_section_header(self, parent, title: str):
        tk.Label(
            parent,
            text=title,
            font=("Segoe UI", 9, "bold"),
            fg="#00f5c4",
            bg="#161922",
        ).pack(anchor="w", pady=(8, 3))

    def _add_slider(self, parent, label: str, var, from_, to, res=1.0):
        row = tk.Frame(parent, bg="#161922")
        row.pack(fill=tk.X, pady=2)
        tk.Label(row, text=label, font=("Segoe UI", 8), fg="#c8d2e2", bg="#161922", width=21, anchor="w").pack(side=tk.LEFT)
        scale = tk.Scale(
            row,
            variable=var,
            from_=from_,
            to=to,
            resolution=res,
            orient=tk.HORIZONTAL,
            bg="#161922",
            fg="#ffffff",
            highlightthickness=0,
            troughcolor="#262c3a",
            activebackground="#00f5c4",
            font=("Consolas", 8),
            length=215,
        )
        scale.pack(side=tk.RIGHT, fill=tk.X, expand=True)
        return scale

    # =========================================================================
    # TAB 1: CAMERA, LENS FRAMING (ePTZ), ISP COLOR GRADING & VIRTUAL WEBCAM
    # =========================================================================
    def _build_camera_tab(self, parent):
        self._add_section_header(parent, "CAMERA OPERATING MODE")
        mode_menu = ttk.Combobox(
            parent,
            textvariable=self.mode_var,
            values=self.CAMERA_MODES,
            state="readonly",
            font=("Segoe UI", 9),
        )
        mode_menu.pack(fill=tk.X, pady=(0, 6))

        chk_row = tk.Frame(parent, bg="#161922")
        chk_row.pack(fill=tk.X)
        tk.Checkbutton(
            chk_row,
            text="Un-Mirror (Fix Flip)",
            variable=self.unmirror_var,
            bg="#161922",
            fg="#d0d8e8",
            selectcolor="#262c3a",
            activebackground="#161922",
            font=("Segoe UI", 8),
        ).pack(side=tk.LEFT)
        tk.Checkbutton(
            chk_row,
            text="Auto-Crop Desk Glare",
            variable=self.crop_desk_var,
            bg="#161922",
            fg="#d0d8e8",
            selectcolor="#262c3a",
            activebackground="#161922",
            font=("Segoe UI", 8),
        ).pack(side=tk.LEFT, padx=8)
        tk.Checkbutton(
            chk_row,
            text="Show HUD",
            variable=self.show_hud_var,
            bg="#161922",
            fg="#d0d8e8",
            selectcolor="#262c3a",
            activebackground="#161922",
            font=("Segoe UI", 8),
        ).pack(side=tk.LEFT)

        tk.Checkbutton(
            parent,
            text="Upside-Down Mount (180° Sensor Flip: Video, Depth, Hand Mouse, Mocap & Mic)",
            variable=self.upside_down_var,
            bg="#161922",
            fg="#7ee8fa",
            selectcolor="#262c3a",
            activebackground="#161922",
            font=("Segoe UI", 8, "bold"),
        ).pack(anchor="w", pady=(2, 2))

        self._add_section_header(parent, "DIGITAL FRAMING (ePTZ ZOOM / PAN / TILT)")
        self._add_slider(parent, "Digital Zoom (x)", self.zoom_var, 1.0, 3.0, 0.05)
        self._add_slider(parent, "Pan Left/Right (%)", self.pan_x_var, -100.0, 100.0, 2.0)
        self._add_slider(parent, "Tilt Up/Down (%)", self.tilt_y_var, -100.0, 100.0, 2.0)

        self._add_section_header(parent, "IMAGE & COLOR GRADING (ISP)")
        self._add_slider(parent, "Brightness", self.brightness_var, -80.0, 80.0, 2.0)
        self._add_slider(parent, "Contrast (x)", self.contrast_var, 0.5, 2.2, 0.05)
        self._add_slider(parent, "Saturation (x)", self.saturation_var, 0.0, 2.0, 0.05)
        self._add_slider(parent, "Gamma", self.gamma_var, 0.5, 2.0, 0.05)
        self._add_slider(parent, "Sharpness (%)", self.sharpness_var, 0.0, 100.0, 5.0)
        self._add_slider(parent, "Warm / Cool Shift", self.warmth_var, -50.0, 50.0, 2.0)

        self._add_section_header(parent, "REGULAR PC WEBCAM & VIRTUAL CAMERA")
        vcam_box = tk.Frame(parent, bg="#1d222e", padx=10, pady=8, highlightbackground="#2b3346", highlightthickness=1)
        vcam_box.pack(fill=tk.X, pady=(2, 4))

        tk.Label(
            vcam_box,
            textvariable=self.vcam_status_text,
            font=("Consolas", 8),
            fg="#80ffaa",
            bg="#1d222e",
            justify=tk.LEFT,
            wraplength=390,
        ).pack(anchor="w")

        btn_row = tk.Frame(vcam_box, bg="#1d222e")
        btn_row.pack(fill=tk.X, pady=(6, 0))
        self._make_action_btn(
            btn_row,
            "⚡ Register Virtual Webcam Driver",
            self._register_virtual_webcam_driver,
            "#00b894",
            "#0b0e14",
        ).pack(side=tk.LEFT, padx=(0, 6))
        self._make_action_btn(
            btn_row,
            "🪟 Windows Camera Settings",
            lambda: os.startfile("ms-settings:camera"),
            "#2d364a",
            "#ffffff",
        ).pack(side=tk.LEFT)

    # =========================================================================
    # TAB 1B: TONY STARK HAND MOUSE PRO (COMPUTER CONTROL & PRESENTATION)
    # =========================================================================
    def _build_hand_mouse_tab(self, parent):
        self._add_section_header(parent, "HAND MOUSE PRO — TONY STARK COMPUTER CONTROL")

        def sync_hm():
            if self.hm_engine is None:
                return
            self.hm_engine.set_active(bool(self.hm_enabled_var.get()))
            self.hm_engine.two_hand_only = bool(self.hm_two_hand_only_var.get())
            self.hm_engine.invert_x = bool(self.hm_invert_x_var.get())
            self.hm_engine.invert_y = bool(self.hm_invert_y_var.get())
            self.hm_engine.gesture_wake_enabled = bool(self.hm_gesture_wake_var.get())
            self.hm_engine.commands_on = bool(self.hm_commands_var.get())
            self.hm_engine.steady_on = bool(self.hm_steady_var.get())
            self.hm_engine.set_far_mode(bool(self.hm_far_var.get()), float(self.hm_far_zoom_var.get()))
            self.hm_engine.set_mouse_hand(self.hm_hand_var.get())
            self.hm_engine.set_smoothing(float(self.hm_smooth_var.get()), 0.007)

        tk.Checkbutton(
            parent,
            text="Enable Hand Mouse Pro (Control PC | Hotkey: Ctrl+Alt+H)",
            variable=self.hm_enabled_var,
            command=sync_hm,
            bg="#161922",
            fg="#00f5c4",
            selectcolor="#262c3a",
            activebackground="#161922",
            font=("Segoe UI", 9, "bold"),
        ).pack(anchor="w")

        row_c0 = tk.Frame(parent, bg="#161922")
        row_c0.pack(fill=tk.X, pady=1)
        tk.Checkbutton(
            row_c0,
            text="Two-Hand Only",
            variable=self.hm_two_hand_only_var,
            command=sync_hm,
            bg="#161922",
            fg="#80ffaa",
            selectcolor="#262c3a",
            activebackground="#161922",
            font=("Segoe UI", 8, "bold"),
        ).pack(side=tk.LEFT)
        tk.Checkbutton(
            row_c0,
            text="Invert X",
            variable=self.hm_invert_x_var,
            command=sync_hm,
            bg="#161922",
            fg="#7ee8fa",
            selectcolor="#262c3a",
            activebackground="#161922",
            font=("Segoe UI", 8, "bold"),
        ).pack(side=tk.LEFT, padx=(6, 0))
        tk.Checkbutton(
            row_c0,
            text="Invert Y",
            variable=self.hm_invert_y_var,
            command=sync_hm,
            bg="#161922",
            fg="#7ee8fa",
            selectcolor="#262c3a",
            activebackground="#161922",
            font=("Segoe UI", 8, "bold"),
        ).pack(side=tk.LEFT, padx=(4, 0))
        tk.Checkbutton(
            row_c0,
            text="Both-Fists Wake (1s)",
            variable=self.hm_gesture_wake_var,
            command=sync_hm,
            bg="#161922",
            fg="#ffcc66",
            selectcolor="#262c3a",
            activebackground="#161922",
            font=("Segoe UI", 8),
        ).pack(side=tk.LEFT, padx=8)

        row_c = tk.Frame(parent, bg="#161922")
        row_c.pack(fill=tk.X, pady=1)
        tk.Checkbutton(
            row_c,
            text="Command Gestures",
            variable=self.hm_commands_var,
            command=sync_hm,
            bg="#161922",
            fg="#d0d8e8",
            selectcolor="#262c3a",
            activebackground="#161922",
            font=("Segoe UI", 8),
        ).pack(side=tk.LEFT)
        tk.Checkbutton(
            row_c,
            text="Steady Click",
            variable=self.hm_steady_var,
            command=sync_hm,
            bg="#161922",
            fg="#d0d8e8",
            selectcolor="#262c3a",
            activebackground="#161922",
            font=("Segoe UI", 8),
        ).pack(side=tk.LEFT, padx=6)
        tk.Checkbutton(
            row_c,
            text="Far Mode",
            variable=self.hm_far_var,
            command=sync_hm,
            bg="#161922",
            fg="#ffcc66",
            selectcolor="#262c3a",
            activebackground="#161922",
            font=("Segoe UI", 8),
        ).pack(side=tk.LEFT)

        # Status box
        st_box = tk.Frame(parent, bg="#1d222e", padx=8, pady=6, highlightbackground="#00b894", highlightthickness=1)
        st_box.pack(fill=tk.X, pady=4)
        tk.Label(
            st_box,
            textvariable=self.hm_status_var,
            font=("Consolas", 8, "bold"),
            fg="#80ffaa",
            bg="#1d222e",
            anchor="w",
            justify=tk.LEFT,
            wraplength=395,
        ).pack(fill=tk.X)

        # Hand & Monitor selection
        sel_row = tk.Frame(parent, bg="#161922")
        sel_row.pack(fill=tk.X, pady=4)
        tk.Label(sel_row, text="Mouse Hand:", fg="#c8d2e2", bg="#161922", font=("Segoe UI", 8)).pack(side=tk.LEFT)
        hand_cb = ttk.Combobox(
            sel_row, textvariable=self.hm_hand_var, values=["right", "left"], state="readonly", width=7, font=("Segoe UI", 8)
        )
        hand_cb.pack(side=tk.LEFT, padx=(4, 10))
        hand_cb.bind("<<ComboboxSelected>>", lambda _e: sync_hm())

        tk.Label(sel_row, text="Screen:", fg="#c8d2e2", bg="#161922", font=("Segoe UI", 8)).pack(side=tk.LEFT)
        self.hm_mon_combo = ttk.Combobox(
            sel_row, textvariable=self.hm_monitor_var, values=["0: All Monitors"], state="readonly", width=22, font=("Segoe UI", 8)
        )
        self.hm_mon_combo.pack(side=tk.LEFT, padx=4, fill=tk.X, expand=True)

        def on_mon_select(_e):
            if self.hm_engine is None:
                return
            try:
                idx = int(self.hm_monitor_var.get().split(":")[0])
                self.hm_engine.set_monitor_choice(idx)
            except Exception:
                pass

        self.hm_mon_combo.bind("<<ComboboxSelected>>", on_mon_select)

        self._add_slider(parent, "Cursor Smoothness", self.hm_smooth_var, 0.3, 2.5, 0.1).configure(
            command=lambda _v: sync_hm()
        )
        self._add_slider(parent, "Far Mode Zoom (x)", self.hm_far_zoom_var, 1.5, 3.5, 0.25).configure(
            command=lambda _v: sync_hm()
        )

        # Presentation & Overlay Actions
        pres_row = tk.Frame(parent, bg="#161922")
        pres_row.pack(fill=tk.X, pady=4)
        self._make_action_btn(
            pres_row,
            "🎯 Presentation / Laser (Ctrl+Alt+P)",
            lambda: self.hm_engine.toggle_presentation() if self.hm_engine else None,
            "#0984e3",
            "#ffffff",
        ).pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 4))
        self._make_action_btn(
            pres_row,
            "🧹 Clear Ink (Ctrl+Alt+C)",
            lambda: self.hm_engine.clear_ink() if self.hm_engine else None,
            "#2d364a",
            "#ffffff",
        ).pack(side=tk.RIGHT, padx=(4, 0))

        cfg_row = tk.Frame(parent, bg="#161922")
        cfg_row.pack(fill=tk.X, pady=(0, 4))
        self._make_action_btn(
            cfg_row,
            "➕ New Voice / Gesture Command",
            self._open_custom_command_dialog,
            "#00b894",
            "#081014",
        ).pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 4))
        self._make_action_btn(
            cfg_row,
            "⚙️ Edit JSON",
            lambda: os.startfile(HM_SETTINGS_PATH) if os.path.exists(HM_SETTINGS_PATH) else None,
            "#232836",
            "#c8d2e2",
        ).pack(side=tk.RIGHT, padx=(4, 0))

        # Live Active Software & Context-Aware Voice/Gesture Command List
        hdr_row = tk.Frame(parent, bg="#161922")
        hdr_row.pack(fill=tk.X, pady=(4, 2))
        tk.Label(
            hdr_row,
            textvariable=self.hm_active_app_var,
            font=("Segoe UI", 9, "bold"),
            fg="#00f5c4",
            bg="#161922",
            anchor="w",
        ).pack(side=tk.LEFT, fill=tk.X, expand=True)

        hm_frame = tk.Frame(parent, bg="#0d1016", highlightbackground="#283044", highlightthickness=1)
        hm_frame.pack(fill=tk.BOTH, expand=True)
        sb = tk.Scrollbar(hm_frame, orient=tk.VERTICAL)
        self.hm_ctx_text = tk.Text(
            hm_frame,
            bg="#0d1016",
            fg="#c8d2e2",
            font=("Consolas", 8),
            wrap=tk.WORD,
            yscrollcommand=sb.set,
            relief=tk.FLAT,
            padx=6,
            pady=6,
            height=9,
        )
        sb.config(command=self.hm_ctx_text.yview)
        sb.pack(side=tk.RIGHT, fill=tk.Y)
        self.hm_ctx_text.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        self.hm_ctx_text.tag_configure("sec", foreground="#ffcc66", font=("Segoe UI", 8, "bold"))
        self.hm_ctx_text.tag_configure("g", foreground="#00f5c4", font=("Consolas", 8, "bold"))
        self.hm_ctx_text.tag_configure("v", foreground="#7ee8fa", font=("Consolas", 8, "bold"))
        self.hm_ctx_text.tag_configure("d", foreground="#c8d2e2", font=("Segoe UI", 8))
        self.hm_ctx_text.config(state=tk.DISABLED)

    # =========================================================================
    # TAB 2: MICROPHONE & 4-CAPSULE PHASED ARRAY BEAMFORMING
    # =========================================================================
    def _build_mic_tab(self, parent):
        self._add_section_header(parent, "4-MIC PHASED ARRAY BEAMFORMING RADAR")
        self.radar_canvas = tk.Canvas(
            parent, width=390, height=145, bg="#0d1016", highlightthickness=1, highlightbackground="#283044"
        )
        self.radar_canvas.pack(fill=tk.X, pady=(2, 6))

        self.mic_level_lbl = tk.Label(
            parent,
            text="Mic Input: Microphone Array (Xbox NUI Sensor) | -60 dB",
            font=("Consolas", 8),
            fg="#7ee8fa",
            bg="#161922",
        )
        self.mic_level_lbl.pack(anchor="w")

        self._add_section_header(parent, "REAL-TIME FAR-FIELD VOICE DSP")
        self._add_slider(parent, "Mic Gain Boost (dB)", self.mic_gain_db_var, 0.0, 24.0, 1.0)
        self._add_slider(parent, "Noise Gate (dB)", self.noise_gate_db_var, -60.0, -15.0, 1.0)

        tk.Checkbutton(
            parent,
            text="80 Hz High-Pass Rumble Filter (Strips PC Fan & AC Hum)",
            variable=self.mic_highpass_var,
            bg="#161922",
            fg="#d0d8e8",
            selectcolor="#262c3a",
            activebackground="#161922",
            font=("Segoe UI", 8),
        ).pack(anchor="w", pady=2)

        tk.Checkbutton(
            parent,
            text="Soft-Knee Voice Compressor & Far-Field Normalizer",
            variable=self.mic_compressor_var,
            bg="#161922",
            fg="#d0d8e8",
            selectcolor="#262c3a",
            activebackground="#161922",
            font=("Segoe UI", 8),
        ).pack(anchor="w", pady=2)

        tk.Checkbutton(
            parent,
            text="Live Audio Monitor (Listen to Processed Kinect Mic)",
            variable=self.mic_monitor_var,
            bg="#161922",
            fg="#ffcc66",
            selectcolor="#262c3a",
            activebackground="#161922",
            font=("Segoe UI", 8),
        ).pack(anchor="w", pady=2)

        self._add_section_header(parent, "MICROPHONE TOOLS & RECORDING")
        self.aud_rec_btn = self._make_action_btn(
            parent, "🔴 Record Denoised 4-Mic Audio (.WAV)", self._toggle_audio_recording, "#2b3548", "#ffffff"
        )
        self.aud_rec_btn.pack(fill=tk.X, pady=4)

        self._make_action_btn(
            parent,
            "🪟 Open Windows Sound & Microphone Settings",
            lambda: os.startfile("ms-settings:sound"),
            "#2b3548",
            "#7ee8fa",
        ).pack(fill=tk.X, pady=4)

        self._make_action_btn(
            parent,
            "📂 Open Audio Recordings Folder",
            lambda: os.startfile(os.path.join(WORKSPACE_DIR, "audio_recordings")),
            "#232836",
            "#c8d2e2",
        ).pack(fill=tk.X, pady=4)

    # =========================================================================
    # TAB 2B: HANDS-FREE VOICE COMMANDS & UNIVERSAL PC APP LAUNCHER
    # =========================================================================
    def _build_voice_tab(self, parent):
        self._add_section_header(parent, "4-MIC HANDS-FREE VOICE CONTROL")

        def sync_voice_flags(*_args):
            if self.voice_engine is not None:
                self.voice_engine.enabled = bool(self.voice_enabled_var.get())
                self.voice_engine.play_chime = bool(self.voice_chime_var.get())
                self.voice_engine.set_wake_word_config(
                    bool(self.voice_wake_word_var.get()),
                    self.voice_wake_choice_var.get(),
                    self.voice_custom_wake_var.get(),
                    reload_grammar=True,
                )
            if hasattr(self, "wake_custom_entry"):
                st = "normal" if self.voice_wake_choice_var.get() == "custom" else "disabled"
                self.wake_custom_entry.configure(state=st)

        tk.Checkbutton(
            parent,
            text="Enable 4-Mic Hands-Free Voice Commands",
            variable=self.voice_enabled_var,
            command=sync_voice_flags,
            bg="#161922",
            fg="#00f5c4",
            selectcolor="#262c3a",
            activebackground="#161922",
            font=("Segoe UI", 9, "bold"),
        ).pack(anchor="w")

        chk_row = tk.Frame(parent, bg="#161922")
        chk_row.pack(fill=tk.X, pady=2)
        tk.Checkbutton(
            chk_row,
            text="Require Wake Word (Prevents False Starts)",
            variable=self.voice_wake_word_var,
            command=sync_voice_flags,
            bg="#161922",
            fg="#d0d8e8",
            selectcolor="#262c3a",
            activebackground="#161922",
            font=("Segoe UI", 8),
        ).pack(side=tk.LEFT)
        tk.Checkbutton(
            chk_row,
            text="Audio Beep",
            variable=self.voice_chime_var,
            command=sync_voice_flags,
            bg="#161922",
            fg="#d0d8e8",
            selectcolor="#262c3a",
            activebackground="#161922",
            font=("Segoe UI", 8),
        ).pack(side=tk.RIGHT)

        wake_row = tk.Frame(parent, bg="#161922")
        wake_row.pack(fill=tk.X, pady=(2, 4))
        tk.Label(
            wake_row,
            text="Wake Word:",
            bg="#161922",
            fg="#9aa8bd",
            font=("Segoe UI", 8, "bold"),
        ).pack(side=tk.LEFT, padx=(0, 6))
        wake_combo = ttk.Combobox(
            wake_row,
            textvariable=self.voice_wake_choice_var,
            values=["computer", "jarvis", "friday", "stark", "custom"],
            state="readonly",
            width=10,
        )
        wake_combo.pack(side=tk.LEFT, padx=(0, 6))
        wake_combo.bind("<<ComboboxSelected>>", sync_voice_flags)

        self.wake_custom_entry = tk.Entry(
            wake_row,
            textvariable=self.voice_custom_wake_var,
            bg="#1d222e",
            fg="#ffffff",
            insertbackground="#00f5c4",
            relief=tk.FLAT,
            font=("Segoe UI", 8),
            width=14,
            state=("normal" if self.voice_wake_choice_var.get() == "custom" else "disabled"),
        )
        self.wake_custom_entry.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 4))
        self.wake_custom_entry.bind("<Return>", sync_voice_flags)
        self._make_action_btn(wake_row, "Set", sync_voice_flags, "#2b3548", "#00f5c4").pack(side=tk.RIGHT)

        # Live Heard / Executed Status Box
        heard_box = tk.Frame(parent, bg="#1d222e", padx=8, pady=6, highlightbackground="#00b894", highlightthickness=1)
        heard_box.pack(fill=tk.X, pady=4)
        tk.Label(
            heard_box,
            textvariable=self.voice_last_heard_var,
            font=("Consolas", 8, "bold"),
            fg="#80ffaa",
            bg="#1d222e",
            anchor="w",
            justify=tk.LEFT,
            wraplength=395,
        ).pack(fill=tk.X)

        # Quick Antigravity Dictation & SolidWorks AI Control GUI Bar
        quick_ai_row = tk.Frame(parent, bg="#161922")
        quick_ai_row.pack(fill=tk.X, pady=(2, 4))
        self._make_action_btn(
            quick_ai_row,
            "🎙️ Dictate to Antigravity",
            lambda: self.voice_engine.start_antigravity_dictation_mode(16.0) if self.voice_engine else None,
            "#0984e3",
            "#ffffff",
        ).pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 4))
        self._make_action_btn(
            quick_ai_row,
            "🛠️ Open SolidWorks AI GUI",
            launch_solidworks_ai_gui,
            "#00b894",
            "#081014",
        ).pack(side=tk.RIGHT, fill=tk.X, expand=True, padx=(4, 0))

        self._make_action_btn(
            parent,
            "➕ Create Custom Voice / Gesture Command (Per-App or Global)",
            self._open_custom_command_dialog,
            "#2d364a",
            "#00f5c4",
        ).pack(fill=tk.X, pady=(0, 4))

        # Custom Program / App Voice Launcher Section
        self._add_section_header(parent, "ADD CUSTOM PROGRAM VOICE COMMAND")
        add_box = tk.Frame(parent, bg="#1d222e", padx=8, pady=6, highlightbackground="#2b3346", highlightthickness=1)
        add_box.pack(fill=tk.X, pady=2)

        r1 = tk.Frame(add_box, bg="#1d222e")
        r1.pack(fill=tk.X, pady=2)
        tk.Label(r1, text='Say "Open ...":', fg="#c8d2e2", bg="#1d222e", font=("Segoe UI", 8), width=12, anchor="w").pack(
            side=tk.LEFT
        )
        self.custom_phrase_var = tk.StringVar(value="solid works")
        tk.Entry(r1, textvariable=self.custom_phrase_var, bg="#262c3a", fg="#ffffff", relief=tk.FLAT).pack(
            side=tk.LEFT, fill=tk.X, expand=True, padx=4
        )

        r2 = tk.Frame(add_box, bg="#1d222e")
        r2.pack(fill=tk.X, pady=2)
        tk.Label(r2, text="Program/URL:", fg="#c8d2e2", bg="#1d222e", font=("Segoe UI", 8), width=12, anchor="w").pack(
            side=tk.LEFT
        )
        self.custom_target_var = tk.StringVar(
            value=r"C:\ProgramData\Microsoft\Windows\Start Menu\Programs\SOLIDWORKS 2017\SOLIDWORKS 2017.lnk"
        )
        tk.Entry(r2, textvariable=self.custom_target_var, bg="#262c3a", fg="#ffffff", relief=tk.FLAT).pack(
            side=tk.LEFT, fill=tk.X, expand=True, padx=4
        )

        def browse_target():
            p = filedialog.askopenfilename(
                title="Select Program (.exe / .lnk) to Launch by Voice",
                filetypes=[("Programs & Shortcuts", "*.exe;*.lnk;*.bat"), ("All Files", "*.*")],
            )
            if p:
                self.custom_target_var.set(p)
                base = os.path.splitext(os.path.basename(p))[0]
                self.custom_phrase_var.set(base.lower())

        def save_custom_app():
            phrase = self.custom_phrase_var.get().strip()
            target = self.custom_target_var.get().strip()
            if not phrase or not target:
                return
            if self.voice_engine is not None:
                disp = os.path.splitext(os.path.basename(target))[0] or phrase
                self.voice_engine.app_launcher.add_custom_shortcut(phrase, disp, target)
                self.voice_engine.request_grammar_reload()
                self.status_bar_lbl.config(
                    text=f'✔ Added Voice Command: Say "Open {phrase}" -> {disp}', fg="#00f5c4"
                )

        r3 = tk.Frame(add_box, bg="#1d222e")
        r3.pack(fill=tk.X, pady=(4, 0))
        self._make_action_btn(r3, "📂 Browse .exe/.lnk", browse_target, "#2d364a", "#ffffff").pack(side=tk.LEFT)
        self._make_action_btn(r3, "➕ Save Voice App", save_custom_app, "#00b894", "#081014").pack(side=tk.RIGHT)

        # Scrollable Voice Command Cheat-Sheet
        self._add_section_header(parent, "BUILT-IN VOICE COMMAND CHEAT-SHEET")
        help_frame = tk.Frame(parent, bg="#0d1016", highlightbackground="#283044", highlightthickness=1)
        help_frame.pack(fill=tk.BOTH, expand=True, pady=(2, 0))

        scrollbar = tk.Scrollbar(help_frame, orient=tk.VERTICAL)
        help_text = tk.Text(
            help_frame,
            bg="#0d1016",
            fg="#c8d2e2",
            font=("Consolas", 8),
            wrap=tk.WORD,
            yscrollcommand=scrollbar.set,
            relief=tk.FLAT,
            padx=6,
            pady=6,
            height=12,
        )
        scrollbar.config(command=help_text.yview)
        scrollbar.pack(side=tk.RIGHT, fill=tk.Y)
        help_text.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

        help_text.tag_configure("phrase", foreground="#00f5c4", font=("Consolas", 8, "bold"))
        help_text.tag_configure("desc", foreground="#9aa8bc", font=("Segoe UI", 8))

        for phr, desc in VOICE_COMMANDS_HELP:
            help_text.insert(tk.END, f"• {phr}\n", "phrase")
            help_text.insert(tk.END, f"   → {desc}\n", "desc")
        help_text.config(state=tk.DISABLED)

    # =========================================================================
    # TAB 3: ToF DEPTH KEYING, OPTICAL BOKEH & 3D SCANNER
    # =========================================================================
    def _build_depth_tab(self, parent):
        self._add_section_header(parent, "HARDWARE ToF DEPTH KEY & BOKEH CONTROLS")
        self._add_slider(parent, "Foreground Cutoff (mm)", self.depth_cutoff_var, 500, 4500, 50)
        self._add_slider(parent, "Bokeh Blur Strength", self.bokeh_blur_var, 3, 45, 2)
        self._add_slider(parent, "Edge Feathering (px)", self.edge_feather_var, 1, 21, 2)

        tk.Checkbutton(
            parent,
            text="Fuse Hardware BodyIndex Person Segmentation Mask",
            variable=self.use_body_mask_var,
            bg="#161922",
            fg="#d0d8e8",
            selectcolor="#262c3a",
            activebackground="#161922",
            font=("Segoe UI", 8),
        ).pack(anchor="w", pady=2)

        tk.Checkbutton(
            parent,
            text="Strip ToF Flying Pixels at Depth Discontinuities",
            variable=self.strip_flying_px_var,
            bg="#161922",
            fg="#d0d8e8",
            selectcolor="#262c3a",
            activebackground="#161922",
            font=("Segoe UI", 8),
        ).pack(anchor="w", pady=2)

        self._add_section_header(parent, "HIGH-PRECISION 3D SCANNER (Open3D)")
        self._add_slider(parent, "Max Scan Depth (mm)", self.scan_max_depth_var, 1000, 6000, 100)
        self._add_slider(parent, "Super-Res Stack Frames", self.scan_frames_var, 5, 40, 5)

        self._make_action_btn(
            parent,
            "🧊 Capture Super-Res 3D Point Cloud & Mesh (.PLY / .OBJ)",
            self._trigger_3d_scan,
            "#00b894",
            "#081014",
        ).pack(fill=tk.X, pady=6)

        self._make_action_btn(
            parent,
            "👁️ Open Last Scan in Interactive 3D Viewer",
            self._view_last_scan,
            "#2b3548",
            "#ffffff",
        ).pack(fill=tk.X, pady=4)

        self._make_action_btn(
            parent,
            "📂 Open 3D Scans Folder (scans/)",
            lambda: os.startfile(os.path.join(WORKSPACE_DIR, "scans")),
            "#232836",
            "#c8d2e2",
        ).pack(fill=tk.X, pady=4)

    # =========================================================================
    # TAB 4: 3D MOTION TRACKING & OSC STREAMING
    # =========================================================================
    def _build_mocap_tab(self, parent):
        self._add_section_header(parent, "REAL-TIME 3D SKELETAL MOTION CAPTURE")
        tk.Checkbutton(
            parent,
            text="Overlay 25-Joint 3D Skeleton & Metric Coordinates on Video",
            variable=self.show_skeleton_var,
            bg="#161922",
            fg="#00f5c4",
            selectcolor="#262c3a",
            activebackground="#161922",
            font=("Segoe UI", 9, "bold"),
        ).pack(anchor="w", pady=4)

        tk.Checkbutton(
            parent,
            text="Stream Live 3D OSC Packets (VRChat / Blender / Unreal)",
            variable=self.enable_osc_var,
            bg="#161922",
            fg="#d0d8e8",
            selectcolor="#262c3a",
            activebackground="#161922",
            font=("Segoe UI", 8),
        ).pack(anchor="w", pady=2)

        osc_row = tk.Frame(parent, bg="#161922")
        osc_row.pack(fill=tk.X, pady=4)
        tk.Label(osc_row, text="OSC Target IP:", fg="#c8d2e2", bg="#161922", font=("Segoe UI", 8)).pack(side=tk.LEFT)
        tk.Entry(osc_row, textvariable=self.osc_ip_var, width=14, bg="#232836", fg="#ffffff", relief=tk.FLAT).pack(
            side=tk.LEFT, padx=6
        )
        tk.Label(osc_row, text="Port:", fg="#c8d2e2", bg="#161922", font=("Segoe UI", 8)).pack(side=tk.LEFT)
        tk.Entry(osc_row, textvariable=self.osc_port_var, width=7, bg="#232836", fg="#ffffff", relief=tk.FLAT).pack(
            side=tk.LEFT, padx=6
        )

        self.mocap_info_lbl = tk.Label(
            parent,
            text="Tracked Bodies: 0\nStand 1.2m – 3.5m in front of Kinect for 25-joint tracking.",
            font=("Consolas", 8),
            fg="#80ffaa",
            bg="#1d222e",
            padx=10,
            pady=8,
            justify=tk.LEFT,
        )
        self.mocap_info_lbl.pack(fill=tk.X, pady=8)

        self.mocap_rec_btn = self._make_action_btn(
            parent, "🔴 Record 3D Motion Capture Session (.JSON)", self._toggle_mocap_recording, "#2b3548", "#ffffff"
        )
        self.mocap_rec_btn.pack(fill=tk.X, pady=4)

        self._make_action_btn(
            parent,
            "📂 Open Mocap Recordings Folder",
            lambda: os.startfile(os.path.join(WORKSPACE_DIR, "mocap_recordings")),
            "#232836",
            "#c8d2e2",
        ).pack(fill=tk.X, pady=4)

    # =========================================================================
    # VIRTUAL CAMERA & WINDOWS DRIVER SETUP
    # =========================================================================
    def _init_virtual_camera(self):
        try:
            import pyvirtualcam
            self.vcam = pyvirtualcam.Camera(width=1280, height=720, fps=30, fmt=pyvirtualcam.PixelFormat.BGR)
            self.vcam_status_text.set(
                f"✔ Raw Webcam: 'Kinect V2 Video Sensor' (Active)\n"
                f"✔ Studio VirtualCam: '{self.vcam.device}' (Streaming 720p30 with GUI effects!)"
            )
        except Exception:
            self.vcam = None
            self.vcam_status_text.set(
                "✔ Raw Webcam: 'Kinect V2 Video Sensor' (Active in Windows apps)\n"
                "ℹ Studio VirtualCam: Click 'Register Virtual Webcam Driver' below so Zoom/Discord/OBS receive your GUI Zoom/Bokeh/Green-Screen effects!"
            )

    def _register_virtual_webcam_driver(self):
        dll64 = os.path.join(
            WORKSPACE_DIR, "drivers", "unitycapture", "UnityCapture-master", "Install", "UnityCaptureFilter64.dll"
        )
        dll32 = os.path.join(
            WORKSPACE_DIR, "drivers", "unitycapture", "UnityCapture-master", "Install", "UnityCaptureFilter32.dll"
        )
        if not os.path.exists(dll64):
            messagebox.showwarning("Driver Missing", f"Could not find {dll64}")
            return

        cmd = (
            f'Start-Process regsvr32.exe -ArgumentList \'/s "{dll64}" "/i:UnityCaptureName=Kinect v2 Studio Camera"\' -Verb RunAs -Wait; '
            f'Start-Process regsvr32.exe -ArgumentList \'/s "{dll32}" "/i:UnityCaptureName=Kinect v2 Studio Camera"\' -Verb RunAs -Wait'
        )
        try:
            subprocess.run(["powershell", "-NoProfile", "-Command", cmd], check=False)
            self._init_virtual_camera()
            if self.vcam is not None:
                messagebox.showinfo(
                    "Virtual Webcam Registered",
                    f"Successfully registered and started '{self.vcam.device}'!\n\n"
                    "You can now select it in Zoom, Discord, Teams, OBS, or Chrome.",
                )
        except Exception as e:
            messagebox.showerror("Registration Error", str(e))

    # =========================================================================
    # AUDIO ENGINE (4-MIC ARRAY + DSP + RADAR)
    # =========================================================================
    def _start_audio_engine(self):
        mic_idx = None
        try:
            for idx, dev in enumerate(sd.query_devices()):
                name = str(dev.get("name", ""))
                if dev.get("max_input_channels", 0) > 0 and ("Xbox NUI" in name or "Kinect" in name):
                    mic_idx = idx
                    break
        except Exception:
            pass

        if mic_idx is None:
            return

        def audio_cb(indata, frames, time_info, status):
            mono = np.mean(indata, axis=1).astype(np.float32)
            if self.mic_highpass_var.get():
                mono = sosfilt(self._sos_hp, mono).astype(np.float32)

            # Apply gain boost
            gain_lin = 10.0 ** (float(self.mic_gain_db_var.get()) / 20.0)
            sig = mono * gain_lin

            rms = float(np.sqrt(np.mean(np.square(sig)) + 1e-12))
            rms_db = max(-60.0, 20.0 * math.log10(rms + 1e-9))
            self.audio_rms_db = rms_db
            self.audio_peak = float(np.max(np.abs(sig)))

            # Feed pre-gate, gain-boosted 16 kHz audio to the Offline Voice Command Engine
            if self.voice_engine is not None and self.voice_enabled_var.get():
                voice_sig = np.tanh(sig * 1.3)
                self.voice_engine.feed_pcm16((voice_sig * 32767.0).astype(np.int16))

            # Noise gate
            if rms_db < float(self.noise_gate_db_var.get()):
                sig = sig * 0.05

            # Soft-knee compressor / limiter
            if self.mic_compressor_var.get():
                sig = np.tanh(sig * 1.4).astype(np.float32)
            else:
                sig = np.clip(sig, -1.0, 1.0)

            if self.audio_rec_active:
                self.audio_chunks.append((sig * 32767.0).astype(np.int16))

            if self.mic_monitor_var.get() and self._audio_out_stream is not None:
                try:
                    self._audio_out_stream.write(sig.reshape(-1, 1))
                except Exception:
                    pass

        try:
            self._audio_out_stream = sd.OutputStream(samplerate=16000, channels=1, blocksize=1024)
            self._audio_out_stream.start()
        except Exception:
            self._audio_out_stream = None

        try:
            self._audio_in_stream = sd.InputStream(
                device=mic_idx,
                channels=1,
                samplerate=16000,
                blocksize=1024,
                callback=audio_cb,
            )
            self._audio_in_stream.start()
        except Exception:
            self._audio_in_stream = None

    def _update_radar_ui(self):
        c = self.radar_canvas
        c.delete("all")
        w, h = 390, 145
        cx, cy = w // 2, h - 28
        r = 95

        # Radar arc and grid lines
        c.create_arc(cx - r, cy - r, cx + r, cy + r, start=40, extent=100, outline="#2b3850", width=2, style=tk.ARC)
        for deg in (-50, -25, 0, 25, 50):
            rad = math.radians(deg - 90)
            x2 = cx + r * math.cos(rad)
            y2 = cy + r * math.sin(rad)
            c.create_line(cx, cy, x2, y2, fill="#1f2838", width=1)
            lx = cx + (r + 14) * math.cos(rad)
            ly = cy + (r + 14) * math.sin(rad)
            c.create_text(lx, ly, text=f"{deg:+d}°", fill="#6c7a92", font=("Consolas", 7))

        beam = self.latest_beam
        if beam is not None:
            deg = beam.beam_angle_deg
            conf = beam.confidence
        else:
            deg, conf = 0.0, 0.0

        rad = math.radians(deg - 90)
        bx = cx + r * math.cos(rad)
        by = cy + r * math.sin(rad)
        beam_col = "#00f5c4" if conf > 0.25 else "#0984e3"
        c.create_line(cx, cy, bx, by, fill=beam_col, width=3)
        c.create_oval(bx - 5, by - 5, bx + 5, by + 5, fill=beam_col, outline="")

        # Level bar at bottom of radar
        norm_lvl = float(np.clip((self.audio_rms_db + 60.0) / 60.0, 0.0, 1.0))
        bar_w = int((w - 30) * norm_lvl)
        c.create_rectangle(15, h - 16, w - 15, h - 6, fill="#1a202c", outline="#283044")
        bar_col = "#00e676" if norm_lvl < 0.75 else ("#ffCA28" if norm_lvl < 0.9 else "#ff5252")
        if bar_w > 0:
            c.create_rectangle(15, h - 16, 15 + bar_w, h - 6, fill=bar_col, outline="")

        self.mic_level_lbl.config(
            text=f"4-Mic Array | Level: {self.audio_rms_db:5.1f} dBFS | Beam Angle: {deg:+5.1f}° (Conf: {conf:.2f})"
        )

    # =========================================================================
    # IMAGE PROCESSING PIPELINE (ISP + ePTZ + DEPTH KEY + SKELETON)
    # =========================================================================
    def _apply_isp_and_eptz(self, bgr: np.ndarray) -> np.ndarray:
        h, w = bgr.shape[:2]

        # 1. Optional Desk Glare Bottom Crop (crops bottom 20% where close desk surface sits)
        if self.crop_desk_var.get():
            bgr = bgr[: int(h * 0.80), :]
            h, w = bgr.shape[:2]

        # 2. Digital ePTZ (Zoom, Pan X, Tilt Y)
        zoom = float(self.zoom_var.get())
        if zoom > 1.01 or abs(self.pan_x_var.get()) > 0.5 or abs(self.tilt_y_var.get()) > 0.5:
            crop_w = int(w / zoom)
            crop_h = int(h / zoom)
            max_dx = (w - crop_w) // 2
            max_dy = (h - crop_h) // 2
            cx = (w // 2) + int((float(self.pan_x_var.get()) / 100.0) * max_dx)
            cy = (h // 2) + int((float(self.tilt_y_var.get()) / 100.0) * max_dy)
            x0 = int(np.clip(cx - crop_w // 2, 0, w - crop_w))
            y0 = int(np.clip(cy - crop_h // 2, 0, h - crop_h))
            bgr = cv2.resize(bgr[y0 : y0 + crop_h, x0 : x0 + crop_w], (1920, 1080), interpolation=cv2.INTER_LINEAR)
        elif (w, h) != (1920, 1080):
            bgr = cv2.resize(bgr, (1920, 1080), interpolation=cv2.INTER_LINEAR)

        # 3. Brightness & Contrast
        alpha = float(self.contrast_var.get())
        beta = float(self.brightness_var.get())
        if abs(alpha - 1.0) > 0.01 or abs(beta) > 0.5:
            bgr = cv2.convertScaleAbs(bgr, alpha=alpha, beta=beta)

        # 4. Warmth / White Balance Shift
        warmth = float(self.warmth_var.get())
        if abs(warmth) > 0.5:
            b, g, r = cv2.split(bgr)
            r = cv2.add(r, int(warmth * 0.8))
            b = cv2.subtract(b, int(warmth * 0.8))
            bgr = cv2.merge([b, g, r])

        # 5. Saturation
        sat = float(self.saturation_var.get())
        if abs(sat - 1.0) > 0.02:
            hsv = cv2.cvtColor(bgr, cv2.COLOR_BGR2HSV).astype(np.float32)
            hsv[:, :, 1] = np.clip(hsv[:, :, 1] * sat, 0, 255)
            bgr = cv2.cvtColor(hsv.astype(np.uint8), cv2.COLOR_HSV2BGR)

        # 6. Gamma Correction
        gamma = float(self.gamma_var.get())
        if abs(gamma - 1.0) > 0.02:
            if abs(self.gamma_lut_cache[0] - gamma) > 0.01:
                inv_g = 1.0 / max(gamma, 0.1)
                lut = np.array([((i / 255.0) ** inv_g) * 255 for i in range(256)], dtype=np.uint8)
                self.gamma_lut_cache = (gamma, lut)
            bgr = cv2.LUT(bgr, self.gamma_lut_cache[1])

        # 7. Sharpness (Unsharp Mask)
        sharp = float(self.sharpness_var.get())
        if sharp > 1.0:
            amount = sharp / 100.0
            blurred = cv2.GaussianBlur(bgr, (0, 0), 2.0)
            bgr = cv2.addWeighted(bgr, 1.0 + amount, blurred, -amount, 0)

        return bgr

    def _compute_depth_alpha_720(self, depth_mm: np.ndarray, body_idx: Optional[np.ndarray]) -> np.ndarray:
        cutoff = int(self.depth_cutoff_var.get())
        if self.strip_flying_px_var.get() and self.kinect is not None:
            d_clean = self.kinect.filter_tof_depth(depth_mm, min_depth_mm=400, max_depth_mm=cutoff, bilateral_sigma_space=0)
        else:
            d_clean = depth_mm

        fg = (d_clean >= 400) & (d_clean <= cutoff)
        if self.use_body_mask_var.get() and body_idx is not None:
            body_fg = body_idx < 6
            if np.any(body_fg):
                fg = fg | body_fg

        mask = (fg.astype(np.uint8)) * 255
        kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5))
        mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, kernel)

        feather = int(self.edge_feather_var.get()) | 1
        mask = cv2.GaussianBlur(mask, (feather, feather), 0)
        mask_720 = cv2.resize(mask, (1280, 720), interpolation=cv2.INTER_LINEAR)

        if self.crop_desk_var.get():
            h = mask_720.shape[0]
            mask_720 = cv2.resize(mask_720[: int(h * 0.80), :], (1280, 720))

        return (mask_720.astype(np.float32) / 255.0)[:, :, None]

    # =========================================================================
    # MAIN SENSOR & RENDERING THREAD
    # =========================================================================
    def _sensor_loop(self):
        try:
            ctypes.windll.ole32.CoInitialize(None)
        except Exception:
            pass
        try:
            self.kinect = KinectV2Core(
                enable_color=True,
                enable_depth=True,
                enable_ir=True,
                enable_body=True,
                enable_body_index=True,
                enable_audio_beam=True,
            )
        except Exception as e:
            self.root.after(0, lambda: self.telemetry_lbl.config(text=f"Sensor Error: {e}", fg="#ff5252"))
            return

        fps_t0 = time.perf_counter()
        fps_smooth = 30.0
        ui_tick = 0

        while self.running:
            unmirror = bool(self.unmirror_var.get())
            upside_down = bool(self.upside_down_var.get())
            eff_flip_h = unmirror ^ upside_down
            color = self.kinect.get_color_frame(flip_horizontal=eff_flip_h)
            depth = self.kinect.get_depth_frame(flip_horizontal=eff_flip_h)
            ir = self.kinect.get_ir_frame(flip_horizontal=eff_flip_h)
            body_idx = self.kinect.get_body_index_frame(flip_horizontal=eff_flip_h)
            if upside_down:
                if color is not None:
                    color = cv2.flip(color, 0)
                if depth is not None:
                    depth = cv2.flip(depth, 0)
                if ir is not None:
                    ir = cv2.flip(ir, 0)
                if body_idx is not None:
                    body_idx = cv2.flip(body_idx, 0)
            bodies, floor_plane = self.kinect.get_bodies()
            beam = self.kinect.get_audio_beam()
            if beam is not None:
                if upside_down:
                    beam.beam_angle_deg = -beam.beam_angle_deg
                self.latest_beam = beam

            if color is None or depth is None:
                time.sleep(0.008)
                continue

            now = time.perf_counter()
            dt = max(now - fps_t0, 1e-4)
            fps_t0 = now
            fps_smooth = 0.88 * fps_smooth + 0.12 * (1.0 / dt)

            mode = self.mode_var.get()

            if mode.startswith("Active IR"):
                if ir is not None:
                    ir_8 = np.clip(ir.astype(np.float32) / 160.0, 0, 255).astype(np.uint8)
                    ir_eq = self.clahe.apply(ir_8)
                    ir_bgr = cv2.cvtColor(ir_eq, cv2.COLOR_GRAY2BGR)
                    base_1080 = cv2.resize(ir_bgr, (1920, 1080), interpolation=cv2.INTER_CUBIC)
                else:
                    base_1080 = color
                proc_1080 = self._apply_isp_and_eptz(base_1080)
                out_720 = cv2.resize(proc_1080, (1280, 720))

            elif mode.startswith("Thermal ToF"):
                max_d = float(self.scan_max_depth_var.get())
                d_norm = np.clip((depth.astype(np.float32) - 400.0) / max(500.0, max_d - 400.0), 0.0, 1.0)
                d_col = cv2.applyColorMap((d_norm * 255).astype(np.uint8), cv2.COLORMAP_TURBO)
                d_col[depth == 0] = 0
                d_720 = cv2.resize(d_col, (1280, 720))
                rgb_720 = cv2.resize(self._apply_isp_and_eptz(color), (1280, 720))
                out_720 = cv2.addWeighted(rgb_720, 0.35, d_720, 0.65, 0)
                proc_1080 = cv2.resize(out_720, (1920, 1080))

            else:
                proc_1080 = self._apply_isp_and_eptz(color)
                rgb_720 = cv2.resize(proc_1080, (1280, 720))

                if mode.startswith("Portrait Bokeh"):
                    alpha = self._compute_depth_alpha_720(depth, body_idx)
                    ksize = int(self.bokeh_blur_var.get()) | 1
                    bg_blur = cv2.GaussianBlur(rgb_720, (ksize, ksize), 0)
                    out_720 = (rgb_720.astype(np.float32) * alpha + bg_blur.astype(np.float32) * (1.0 - alpha)).astype(
                        np.uint8
                    )
                    proc_1080 = cv2.resize(out_720, (1920, 1080))

                elif mode.startswith("Hardware Green Screen"):
                    alpha = self._compute_depth_alpha_720(depth, body_idx)
                    green_bg = np.full_like(rgb_720, (0, 215, 0))
                    out_720 = (rgb_720.astype(np.float32) * alpha + green_bg.astype(np.float32) * (1.0 - alpha)).astype(
                        np.uint8
                    )
                    proc_1080 = cv2.resize(out_720, (1920, 1080))

                elif mode.startswith("Dark Studio Backdrop"):
                    alpha = self._compute_depth_alpha_720(depth, body_idx)
                    dark_bg = (cv2.GaussianBlur(rgb_720, (25, 25), 0) * 0.22).astype(np.float32)
                    out_720 = (rgb_720.astype(np.float32) * alpha + dark_bg * (1.0 - alpha)).astype(np.uint8)
                    proc_1080 = cv2.resize(out_720, (1920, 1080))

                else:
                    out_720 = rgb_720

            self.last_processed_1080p = proc_1080

            # Process 3D Skeletons + OSC + Overlay
            if bodies:
                for b in bodies:
                    if b.tracking_id not in self.body_filters:
                        self.body_filters[b.tracking_id] = OneEuroFilter(min_cutoff=1.4, beta=0.05)
                    smoothed_j3d = self.body_filters[b.tracking_id].filter(b.joints_3d, now)
                    if upside_down:
                        smoothed_j3d = smoothed_j3d.copy()
                        smoothed_j3d[:, 0] = -smoothed_j3d[:, 0]
                        smoothed_j3d[:, 1] = -smoothed_j3d[:, 1]

                    if self.enable_osc_var.get():
                        self._send_osc_skeleton(b, smoothed_j3d)

                    if self.show_skeleton_var.get():
                        self._draw_skeleton_on_frame(out_720, b, smoothed_j3d, unmirror, upside_down)

                    if self.mocap_rec_active:
                        self.mocap_frames.append(
                            {
                                "timestamp": time.time(),
                                "tracking_id": b.tracking_id,
                                "joints_3d": smoothed_j3d.tolist(),
                                "orientations_quat": b.orientations_quat.tolist(),
                                "hand_left": b.hand_left_state,
                                "hand_right": b.hand_right_state,
                            }
                        )

            # Send clean processed frame to Virtual Camera
            if self.vcam is not None and self.vcam_enabled_var.get():
                try:
                    self.vcam.send(out_720)
                except Exception:
                    pass

            # Write to MP4 if video recording is active
            if self.video_rec_active and self.video_writer is not None:
                try:
                    self.video_writer.write(out_720)
                except Exception:
                    pass

            # Optional HUD overlay on preview canvas
            preview_frame = out_720.copy()

            # Tony Stark Hand Mouse Pro processing (never touches VirtualCam output)
            if self.hm_engine is not None:
                hm_mode, hm_app, hm_pres, hm_prog = self.hm_engine.process_frame(preview_frame, draw_hud=True)
                if hm_prog > 0:
                    bx, by, bw = 12, 46, 140
                    cv2.rectangle(preview_frame, (bx, by), (bx + int(bw * hm_prog), by + 8), (0, 255, 0), -1)
                    cv2.rectangle(preview_frame, (bx, by), (bx + bw, by + 8), (255, 255, 255), 1)
                if self.hm_engine.active:
                    pres_tag = " | PRESENTING" if hm_pres else ""
                    cv2.putText(
                        preview_frame,
                        f"HAND MOUSE: {hm_mode} | App: {hm_app}{pres_tag}",
                        (14, 74),
                        cv2.FONT_HERSHEY_SIMPLEX,
                        0.55,
                        (0, 165, 255) if hm_pres else (0, 255, 255),
                        2,
                        cv2.LINE_AA,
                    )

            if self.show_hud_var.get():
                zoom_val = self.zoom_var.get()
                hud_str = (
                    f"{mode.split('(')[0].strip()} | {fps_smooth:.1f} FPS | Zoom {zoom_val:.2f}x | "
                    f"Depth Cutoff {self.depth_cutoff_var.get()}mm | Bodies: {len(bodies)}"
                )
                cv2.rectangle(preview_frame, (8, 8), (740, 38), (15, 18, 24), -1)
                cv2.putText(
                    preview_frame,
                    hud_str,
                    (16, 29),
                    cv2.FONT_HERSHEY_SIMPLEX,
                    0.56,
                    (0, 245, 196),
                    2,
                    cv2.LINE_AA,
                )

            # Show Voice Command Execution Toast Banner when active
            if time.perf_counter() < self.voice_toast_until and self.voice_toast_text:
                cv2.rectangle(preview_frame, (18, 665), (900, 708), (16, 38, 32), -1)
                cv2.rectangle(preview_frame, (18, 665), (900, 708), (0, 245, 196), 2)
                cv2.putText(
                    preview_frame,
                    self.voice_toast_text,
                    (30, 693),
                    cv2.FONT_HERSHEY_SIMPLEX,
                    0.65,
                    (120, 255, 210),
                    2,
                    cv2.LINE_AA,
                )

            # Convert preview_frame to Tkinter PhotoImage resized to fit video_canvas without triggering reflow
            cw = max(640, self.video_canvas.winfo_width() - 4)
            ch = max(360, self.video_canvas.winfo_height() - 4)
            scale = min(cw / 1280.0, ch / 720.0)
            disp_w = max(320, int(1280 * scale))
            disp_h = max(180, int(720 * scale))
            disp_rgb = cv2.cvtColor(cv2.resize(preview_frame, (disp_w, disp_h)), cv2.COLOR_BGR2RGB)
            pil_img = Image.fromarray(disp_rgb)

            ui_tick += 1
            self.root.after(0, self._update_video_ui, pil_img, cw, ch, fps_smooth, bodies, ui_tick)

        if self.kinect is not None:
            self.kinect.close()

    def _update_video_ui(self, pil_img: Image.Image, cw: int, ch: int, fps: float, bodies: List, ui_tick: int):
        if not self.running:
            return
        tk_img = ImageTk.PhotoImage(image=pil_img)
        if self._canvas_img_id is None:
            self._canvas_img_id = self.video_canvas.create_image(cw // 2, ch // 2, image=tk_img, anchor=tk.CENTER)
        else:
            self.video_canvas.coords(self._canvas_img_id, cw // 2, ch // 2)
            self.video_canvas.itemconfig(self._canvas_img_id, image=tk_img)
        self.video_canvas.image = tk_img

        if ui_tick % 3 == 0:
            self._update_radar_ui()
            if self.hm_overlay is not None:
                self.hm_overlay.check_toast_expiry(time.time())
            if self.hm_engine is not None:
                if self.hm_engine.active:
                    pres_tag = " [PRESENTING]" if self.hm_engine.presenting else ""
                    self.hm_status_var.set(
                        f"ACTIVE: {self.hm_engine.current_mode}\nApp Profile: {self.hm_engine.current_app}{pres_tag}"
                    )
                else:
                    self.hm_status_var.set(
                        "Hand Mouse OFF • Click button, press Ctrl+Alt+H, or say 'Hand mouse on'"
                    )
            if self.kinect is not None:
                intr = self.kinect.intrinsics
                self.telemetry_lbl.config(
                    text=f"Kinect v2 ONLINE (fx={intr.fx:.1f}, fy={intr.fy:.1f}) • {fps:.1f} FPS • Mic {self.audio_rms_db:.0f} dB"
                )
            if bodies:
                b0 = bodies[0]
                hx, hy, hz = b0.joints_3d[3]
                self.mocap_info_lbl.config(
                    text=f"Tracked Bodies: {len(bodies)} | Primary ID: {b0.tracking_id % 1000}\n"
                         f"Head 3D: X={hx:+.2f}m, Y={hy:+.2f}m, Z={hz:.2f}m | Hands: L={b0.hand_left_state}, R={b0.hand_right_state}"
                )
            else:
                self.mocap_info_lbl.config(
                    text="Tracked Bodies: 0\nStand 1.2m – 3.5m in front of Kinect for 25-joint tracking."
                )

    def _draw_skeleton_on_frame(
        self, frame_720: np.ndarray, b, smoothed_j3d: np.ndarray, unmirror: bool, upside_down: bool = False
    ):
        sx = 1280.0 / 1920.0
        sy = 720.0 / 1080.0
        pts_2d = []
        for j_idx in range(25):
            cx, cy = b.joints_color_2d[j_idx]
            if np.isfinite(cx) and np.isfinite(cy) and cx > 0 and cy > 0:
                if upside_down:
                    cx = 1920.0 - 1.0 - cx
                    cy = 1080.0 - 1.0 - cy
                px = int(((1920.0 - 1.0 - cx) if unmirror else cx) * sx)
                py = int(cy * sy)
                pts_2d.append((px, py))
            else:
                pts_2d.append(None)

        for j0, j1 in BONE_CONNECTIONS:
            if pts_2d[j0] is not None and pts_2d[j1] is not None:
                cv2.line(frame_720, pts_2d[j0], pts_2d[j1], (0, 255, 140), 3, cv2.LINE_AA)
        for j_idx, pt in enumerate(pts_2d):
            if pt is not None:
                cv2.circle(frame_720, pt, 5, (0, 220, 255), -1, cv2.LINE_AA)

    def _send_osc_skeleton(self, b, smoothed_j3d: np.ndarray):
        try:
            for idx, name in enumerate(JOINT_NAMES):
                x, y, z = smoothed_j3d[idx]
                qx, qy, qz, qw = b.orientations_quat[idx]
                self.osc_client.send_message(
                    f"/kinect/body/{b.tracking_id}/joint/{name}",
                    [float(x), float(y), float(z), float(qx), float(qy), float(qz), float(qw)],
                )
        except Exception:
            pass

    # =========================================================================
    # SNAPSHOTS, RECORDING & 3D SCANNING ACTIONS
    # =========================================================================
    def _take_snapshot(self):
        if self.last_processed_1080p is None:
            return
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        path = os.path.join(WORKSPACE_DIR, "snapshots", f"kinect_1080p_{ts}.png")
        cv2.imwrite(path, self.last_processed_1080p)
        self.status_bar_lbl.config(text=f"✔ Saved 1080p Snapshot: {path}", fg="#00f5c4")

    def _toggle_video_recording(self):
        if not self.video_rec_active:
            ts = datetime.now().strftime("%Y%m%d_%H%M%S")
            self.video_path = os.path.join(WORKSPACE_DIR, "recordings", f"kinect_video_{ts}.mp4")
            fourcc = cv2.VideoWriter_fourcc(*"mp4v")
            self.video_writer = cv2.VideoWriter(self.video_path, fourcc, 30.0, (1280, 720))
            self.video_rec_active = True
            self.vid_btn.config(text="⏹ Stop Video Rec", bg="#e17055")
            self.status_bar_lbl.config(text=f"● Recording 720p30 MP4 -> {self.video_path}", fg="#ff7675")
        else:
            self.video_rec_active = False
            if self.video_writer is not None:
                self.video_writer.release()
                self.video_writer = None
            self.vid_btn.config(text="🎥 Record Video", bg="#2b3548")
            self.status_bar_lbl.config(text=f"✔ Saved Video Recording: {self.video_path}", fg="#00f5c4")

    def _toggle_audio_recording(self):
        if not self.audio_rec_active:
            self.audio_chunks = []
            self.audio_rec_active = True
            self.aud_rec_btn.config(text="⏹ Stop & Save WAV Recording", bg="#e17055")
            self.status_bar_lbl.config(text="● Recording Denoised 4-Mic Array Audio...", fg="#ff7675")
        else:
            self.audio_rec_active = False
            ts = datetime.now().strftime("%Y%m%d_%H%M%S")
            wav_path = os.path.join(WORKSPACE_DIR, "audio_recordings", f"kinect_4mic_{ts}.wav")
            if self.audio_chunks:
                data = np.concatenate(self.audio_chunks, axis=0)
                with wave.open(wav_path, "wb") as wf:
                    wf.setnchannels(1)
                    wf.setsampwidth(2)
                    wf.setframerate(16000)
                    wf.writeframes(data.tobytes())
            self.aud_rec_btn.config(text="🔴 Record Denoised 4-Mic Audio (.WAV)", bg="#2b3548")
            self.status_bar_lbl.config(text=f"✔ Saved Denoised 4-Mic WAV: {wav_path}", fg="#00f5c4")

    def _toggle_mocap_recording(self):
        if not self.mocap_rec_active:
            self.mocap_frames = []
            self.mocap_rec_active = True
            self.mocap_rec_btn.config(text="⏹ Stop & Save 3D Mocap (.JSON)", bg="#e17055")
            self.status_bar_lbl.config(text="● Recording 3D Skeletal Motion Capture...", fg="#ff7675")
        else:
            self.mocap_rec_active = False
            ts = datetime.now().strftime("%Y%m%d_%H%M%S")
            out_path = os.path.join(WORKSPACE_DIR, "mocap_recordings", f"mocap_3d_{ts}.json")
            with open(out_path, "w", encoding="utf-8") as f:
                json.dump(
                    {
                        "sensor": "Xbox One Kinect v2",
                        "joint_names": JOINT_NAMES,
                        "frame_count": len(self.mocap_frames),
                        "frames": self.mocap_frames,
                    },
                    f,
                    indent=2,
                )
            self.mocap_rec_btn.config(text="🔴 Record 3D Motion Capture Session (.JSON)", bg="#2b3548")
            self.status_bar_lbl.config(text=f"✔ Saved {len(self.mocap_frames)} 3D Mocap Frames: {out_path}", fg="#00f5c4")

    def _open_scan_options_dialog(self):
        if self.scanning_busy:
            messagebox.showinfo("3D Scan Busy", "A 3D scan is already in progress.")
            return

        dlg = tk.Toplevel(self.root)
        dlg.title("3D Scan Options — Stark Control Software")
        dlg.configure(bg="#161922")
        dlg.geometry("430x340")
        dlg.transient(self.root)
        dlg.grab_set()

        tk.Label(
            dlg,
            text="3D SCAN OPTIONS (TEMPORAL SUPER-RESOLUTION)",
            bg="#161922",
            fg="#00f5c4",
            font=("Segoe UI", 10, "bold"),
        ).pack(anchor="w", padx=16, pady=(12, 8))

        frames_var = tk.IntVar(value=max(1, int(self.scan_frames_var.get())))
        min_d_var = tk.IntVar(value=int(self.scan_min_depth_var.get()))
        max_d_var = tk.IntVar(value=int(self.scan_max_depth_var.get()))
        tag_var = tk.StringVar(value=self.scan_tag_var.get() or "studio_scan")
        auto_view_var = tk.BooleanVar(value=bool(self.scan_auto_view_var.get()))

        form = tk.Frame(dlg, bg="#161922")
        form.pack(fill=tk.BOTH, expand=True, padx=16, pady=4)

        # Frames row: Spinbox + quick presets + Slider
        f_row = tk.Frame(form, bg="#161922")
        f_row.pack(fill=tk.X, pady=(2, 4))
        tk.Label(f_row, text="Frames to Capture:", bg="#161922", fg="#e6edf6", font=("Segoe UI", 9, "bold")).pack(
            side=tk.LEFT
        )
        tk.Spinbox(
            f_row,
            from_=1,
            to=120,
            textvariable=frames_var,
            width=6,
            bg="#1d222e",
            fg="#00f5c4",
            buttonbackground="#2b3548",
            relief=tk.FLAT,
            font=("Consolas", 10, "bold"),
        ).pack(side=tk.RIGHT)

        tk.Scale(
            form,
            from_=1,
            to=120,
            orient=tk.HORIZONTAL,
            variable=frames_var,
            bg="#161922",
            fg="#7ee8fa",
            troughcolor="#262c3a",
            highlightthickness=0,
            showvalue=False,
        ).pack(fill=tk.X, pady=(0, 4))

        preset_row = tk.Frame(form, bg="#161922")
        preset_row.pack(fill=tk.X, pady=(0, 8))
        tk.Label(preset_row, text="Quick Presets:", bg="#161922", fg="#9aa8bd", font=("Segoe UI", 8)).pack(
            side=tk.LEFT, padx=(0, 6)
        )
        for n in (5, 10, 20, 40, 60, 100):
            tk.Button(
                preset_row,
                text=str(n),
                command=lambda val=n: frames_var.set(val),
                bg="#232836",
                fg="#d0d8e8",
                relief=tk.FLAT,
                font=("Segoe UI", 8, "bold"),
                padx=7,
                pady=2,
                cursor="hand2",
            ).pack(side=tk.LEFT, padx=2)

        # Min / Max depth row
        d_row = tk.Frame(form, bg="#161922")
        d_row.pack(fill=tk.X, pady=4)
        tk.Label(d_row, text="Min Depth (mm):", bg="#161922", fg="#9aa8bd", font=("Segoe UI", 8, "bold")).pack(
            side=tk.LEFT
        )
        tk.Spinbox(
            d_row,
            from_=300,
            to=3000,
            increment=50,
            textvariable=min_d_var,
            width=7,
            bg="#1d222e",
            fg="#ffffff",
            buttonbackground="#2b3548",
            relief=tk.FLAT,
            font=("Consolas", 9),
        ).pack(side=tk.LEFT, padx=(6, 16))
        tk.Label(d_row, text="Max Depth (mm):", bg="#161922", fg="#9aa8bd", font=("Segoe UI", 8, "bold")).pack(
            side=tk.LEFT
        )
        tk.Spinbox(
            d_row,
            from_=800,
            to=8000,
            increment=100,
            textvariable=max_d_var,
            width=7,
            bg="#1d222e",
            fg="#ffffff",
            buttonbackground="#2b3548",
            relief=tk.FLAT,
            font=("Consolas", 9),
        ).pack(side=tk.LEFT, padx=(6, 0))

        # File tag row
        t_row = tk.Frame(form, bg="#161922")
        t_row.pack(fill=tk.X, pady=6)
        tk.Label(t_row, text="Scan Name / Tag:", bg="#161922", fg="#9aa8bd", font=("Segoe UI", 8, "bold")).pack(
            side=tk.LEFT, padx=(0, 8)
        )
        tk.Entry(
            t_row,
            textvariable=tag_var,
            bg="#1d222e",
            fg="#ffffff",
            insertbackground="#00f5c4",
            relief=tk.FLAT,
            font=("Segoe UI", 9),
        ).pack(side=tk.LEFT, fill=tk.X, expand=True)

        tk.Checkbutton(
            form,
            text="Open 3D Viewer automatically when scan completes",
            variable=auto_view_var,
            bg="#161922",
            fg="#d0d8e8",
            selectcolor="#262c3a",
            activebackground="#161922",
            font=("Segoe UI", 8),
        ).pack(anchor="w", pady=(4, 2))

        def start_scan_now():
            n_frames = max(1, min(120, int(frames_var.get())))
            min_d = max(300, int(min_d_var.get()))
            max_d = max(min_d + 200, int(max_d_var.get()))
            clean_tag = "".join(c if (c.isalnum() or c in "-_") else "_" for c in tag_var.get().strip()) or "studio_scan"

            self.scan_frames_var.set(n_frames)
            self.scan_min_depth_var.set(min_d)
            self.scan_max_depth_var.set(max_d)
            self.scan_tag_var.set(clean_tag)
            self.scan_auto_view_var.set(bool(auto_view_var.get()))
            self.scan_btn.config(text=f"🧊 {n_frames}-Frame 3D Scan (.PLY)")
            dlg.destroy()
            self._trigger_3d_scan()

        btn_row = tk.Frame(dlg, bg="#161922")
        btn_row.pack(fill=tk.X, padx=16, pady=(4, 12))
        self._make_action_btn(btn_row, "🧊 Start 3D Scan", start_scan_now, "#0984e3", "#ffffff").pack(
            side=tk.RIGHT, padx=(6, 0)
        )
        self._make_action_btn(btn_row, "Cancel", dlg.destroy, "#2b3548", "#ffffff").pack(side=tk.RIGHT)

    def _trigger_3d_scan(self):
        if self.scanning_busy or self.kinect is None:
            return
        n_frames = max(1, int(self.scan_frames_var.get()))
        min_d = int(self.scan_min_depth_var.get())
        max_d = int(self.scan_max_depth_var.get())
        tag = self.scan_tag_var.get().strip() or "studio_scan"
        auto_view = bool(self.scan_auto_view_var.get())

        self.scanning_busy = True
        self.scan_btn.config(text="⏳ Scanning 3D...", bg="#fdcb6e", fg="#000000")
        self.status_bar_lbl.config(
            text=f"⏳ Capturing {n_frames}-Frame Temporal Super-Resolution 3D Scan...", fg="#fdcb6e"
        )

        def worker():
            try:
                from scanner_3d_tsdf import Kinect3DScanner
                scanner = Kinect3DScanner(
                    output_dir=os.path.join(WORKSPACE_DIR, "scans"),
                    min_depth_mm=min_d,
                    max_depth_mm=max_d,
                )
                pcd_path, mesh_path, pcd, mesh = scanner.capture_temporal_superres_scan(
                    self.kinect, num_frames=n_frames, tag=tag
                )
                self.last_scan_pcd = pcd
                msg = f"✔ 3D Scan Saved ({len(pcd.points)} pts): {os.path.basename(pcd_path)}"
                self.root.after(0, lambda: self.status_bar_lbl.config(text=msg, fg="#00f5c4"))
                if auto_view:
                    self.root.after(0, self._view_last_scan)
            except Exception as e:
                self.root.after(0, lambda: self.status_bar_lbl.config(text=f"Scan Error: {e}", fg="#ff5252"))
            finally:
                self.scanning_busy = False
                self.root.after(
                    0,
                    lambda: self.scan_btn.config(
                        text=f"🧊 {int(self.scan_frames_var.get())}-Frame 3D Scan (.PLY)",
                        bg="#0984e3",
                        fg="#ffffff",
                    ),
                )

        threading.Thread(target=worker, daemon=True).start()

    def _view_last_scan(self):
        def worker():
            import open3d as o3d
            pcd = self.last_scan_pcd
            if pcd is None:
                # Find latest PLY in scans/
                scans_dir = os.path.join(WORKSPACE_DIR, "scans")
                plys = [
                    os.path.join(scans_dir, f)
                    for f in os.listdir(scans_dir)
                    if f.endswith("_pointcloud.ply")
                ]
                if not plys:
                    self.root.after(
                        0, lambda: messagebox.showinfo("No Scans Yet", "Click '20-Frame 3D Scan (.PLY)' first!")
                    )
                    return
                latest = max(plys, key=os.path.getmtime)
                pcd = o3d.io.read_point_cloud(latest)
            if pcd is not None and len(pcd.points) > 0:
                o3d.visualization.draw_geometries([pcd], window_name="Kinect v2 3D Scan Viewer")

        threading.Thread(target=worker, daemon=True).start()

    # =========================================================================
    # HAND MOUSE PRO UI & OVERLAY HELPERS
    # =========================================================================
    def _toggle_hand_mouse_btn(self):
        if self.hm_engine is None:
            return
        self.hm_engine.set_active(not self.hm_engine.active)

    def _sync_hm_ui_state(self, active: bool, presenting: bool, app_name: str):
        self.hm_enabled_var.set(active)
        if hasattr(self, "hm_btn"):
            if active:
                self.hm_btn.config(text="🖐️ Hand Mouse: ON", bg="#00b894", fg="#081014")
            else:
                self.hm_btn.config(text="🖐️ Hand Mouse: OFF", bg="#2b3548", fg="#ffcc66")

    def _apply_hm_overlay_payload(self, payload: dict):
        if self.hm_overlay is None or not self.running:
            return
        if payload.get("clear_ink"):
            self.hm_overlay.clear_ink()
        if "laser" in payload:
            self.hm_overlay.set_laser(payload["laser"])
        if payload.get("pen_to") is not None:
            self.hm_overlay.pen_to(payload["pen_to"])
        elif payload.get("pen_up"):
            self.hm_overlay.pen_up()
        if "toast" in payload:
            txt, pos, ts = payload["toast"]
            self.hm_overlay.toast(txt, pos, ts)

    def _refresh_context_commands_ui(self):
        if self.hm_engine is None or not hasattr(self, "hm_ctx_text"):
            return
        app_name, prog, gestures, voices = self.hm_engine.get_active_context_commands()
        prog_tag = f" ({prog})" if prog else ""
        pres_tag = " [PRESENTING]" if self.hm_engine.presenting else ""
        self.hm_active_app_var.set(f"🟢 Active App: {app_name}{prog_tag}{pres_tag}")

        t = self.hm_ctx_text
        t.config(state=tk.NORMAL)
        t.delete("1.0", tk.END)
        t.insert(tk.END, f"GESTURE COMMANDS ({app_name}):\n", "sec")
        for g_key, detail in gestures:
            t.insert(tk.END, f"  {g_key:12s} ", "g")
            t.insert(tk.END, f"→ {detail}\n", "d")
        t.insert(tk.END, f"\nVOICE COMMANDS ({app_name}):\n", "sec")
        for phr, detail in voices:
            t.insert(tk.END, f'  "{phr}" ', "v")
            t.insert(tk.END, f"→ {detail}\n", "d")
        t.config(state=tk.DISABLED)

    def _open_custom_command_dialog(self):
        if self.hm_engine is None:
            return
        dlg = tk.Toplevel(self.root)
        dlg.title("Create Custom Voice or Gesture Command")
        dlg.geometry("460x430")
        dlg.configure(bg="#161922")
        dlg.transient(self.root)
        dlg.grab_set()

        profiles = self.hm_engine.get_profile_names()
        default_prof = self.hm_engine.app_name if self.hm_engine.app_name in profiles else "Global"

        prof_var = tk.StringVar(value=default_prof)
        kind_var = tk.StringVar(value="Voice Command")
        gesture_var = tk.StringVar(value="THUMBS_UP")
        phrase_var = tk.StringVar(value="slice plate")
        label_var = tk.StringVar(value="Slice Plate")
        keys_var = tk.StringVar(value="ctrl+r")
        type_var = tk.StringVar(value="")
        open_var = tk.StringVar(value="")

        pad = {"padx": 14, "pady": 4}
        tk.Label(dlg, text="CREATE CUSTOM COMMAND", font=("Segoe UI", 11, "bold"), fg="#00f5c4", bg="#161922").pack(
            anchor="w", padx=14, pady=(12, 6)
        )

        def row(lbl_txt):
            r = tk.Frame(dlg, bg="#161922")
            r.pack(fill=tk.X, **pad)
            tk.Label(r, text=lbl_txt, width=16, anchor="w", fg="#c8d2e2", bg="#161922", font=("Segoe UI", 9)).pack(
                side=tk.LEFT
            )
            return r

        r_prof = row("Target Software:")
        ttk.Combobox(r_prof, textvariable=prof_var, values=profiles, state="readonly").pack(
            side=tk.LEFT, fill=tk.X, expand=True
        )

        r_kind = row("Command Type:")
        kind_cb = ttk.Combobox(
            r_kind, textvariable=kind_var, values=["Voice Command", "Gesture Command"], state="readonly"
        )
        kind_cb.pack(side=tk.LEFT, fill=tk.X, expand=True)

        r_trig = row("Trigger:")
        trig_holder = tk.Frame(r_trig, bg="#161922")
        trig_holder.pack(side=tk.LEFT, fill=tk.X, expand=True)

        phrase_entry = tk.Entry(trig_holder, textvariable=phrase_var, bg="#262c3a", fg="#ffffff", relief=tk.FLAT)
        gesture_list = [
            "THUMBS_UP", "THUMBS_DOWN", "ROCK", "SHAKA", "THREE",
            "BOTH_L", "BOTH_POINT", "BOTH_PEACE", "SWIPE_LEFT", "SWIPE_RIGHT",
        ]
        gesture_cb = ttk.Combobox(trig_holder, textvariable=gesture_var, values=gesture_list, state="readonly")

        def update_trig_widget(*_):
            phrase_entry.pack_forget()
            gesture_cb.pack_forget()
            if kind_var.get() == "Voice Command":
                phrase_entry.pack(fill=tk.X, expand=True)
            else:
                gesture_cb.pack(fill=tk.X, expand=True)

        kind_cb.bind("<<ComboboxSelected>>", update_trig_widget)
        update_trig_widget()

        r_lbl = row("Display Label:")
        tk.Entry(r_lbl, textvariable=label_var, bg="#262c3a", fg="#ffffff", relief=tk.FLAT).pack(
            side=tk.LEFT, fill=tk.X, expand=True
        )

        r_keys = row("Hotkey (e.g. ctrl+s):")
        tk.Entry(r_keys, textvariable=keys_var, bg="#262c3a", fg="#ffffff", relief=tk.FLAT).pack(
            side=tk.LEFT, fill=tk.X, expand=True
        )

        r_type = row("Or Type Text:")
        tk.Entry(r_type, textvariable=type_var, bg="#262c3a", fg="#ffffff", relief=tk.FLAT).pack(
            side=tk.LEFT, fill=tk.X, expand=True
        )

        r_open = row("Or Open App/URL:")
        tk.Entry(r_open, textvariable=open_var, bg="#262c3a", fg="#ffffff", relief=tk.FLAT).pack(
            side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 4)
        )
        self._make_action_btn(
            r_open,
            "...",
            lambda: open_var.set(filedialog.askopenfilename() or open_var.get()),
            "#2d364a",
            "#ffffff",
        ).pack(side=tk.RIGHT)

        tk.Label(
            dlg,
            text="Tip: Separate multiple keys with + (e.g. ctrl+shift+m, alt+f1, f, space).",
            fg="#8a96aa",
            bg="#161922",
            font=("Segoe UI", 8),
        ).pack(anchor="w", padx=14, pady=(6, 10))

        def save_and_close():
            is_voice = kind_var.get() == "Voice Command"
            trig = phrase_var.get().strip() if is_voice else gesture_var.get().strip()
            if not trig:
                return
            self.hm_engine.add_custom_command(
                profile_name=prof_var.get(),
                cmd_kind="voice" if is_voice else "gesture",
                trigger=trig,
                label=label_var.get().strip() or trig,
                keys_str=keys_var.get().strip(),
                type_text=type_var.get(),
                open_target=open_var.get().strip(),
            )
            if is_voice and self.voice_engine is not None:
                self.voice_engine.request_grammar_reload()
            self._refresh_context_commands_ui()
            self.status_bar_lbl.config(
                text=f"✔ Saved custom {kind_var.get().lower()} '{trig}' for {prof_var.get()}",
                fg="#00f5c4",
            )
            dlg.destroy()

        btn_row = tk.Frame(dlg, bg="#161922")
        btn_row.pack(fill=tk.X, padx=14, pady=8)
        self._make_action_btn(btn_row, "💾 Save & Activate", save_and_close, "#00b894", "#081014").pack(
            side=tk.RIGHT, padx=(6, 0)
        )
        self._make_action_btn(btn_row, "Cancel", dlg.destroy, "#2b3548", "#ffffff").pack(side=tk.RIGHT)

    # =========================================================================
    # VOICE COMMAND DISPATCHER
    # =========================================================================
    def _execute_voice_command(self, action_id: str, spoken_phrase: str):
        if action_id == "wake_listening":
            msg = f"🟢 Wake word '{spoken_phrase.upper()}' — Listening for command (6s)..."
            self.voice_last_heard_var.set(msg)
            self.voice_toast_text = f"WAKE: {spoken_phrase.upper()}"
            self.voice_toast_until = time.perf_counter() + 3.0
            self.status_bar_lbl.config(text=msg, fg="#00f5c4")
            return
        label = action_id
        if action_id.startswith("app_launched:"):
            app_name = action_id.split("app_launched:", 1)[1]
            label = f"Launched Application: {app_name}"
        elif action_id.startswith("ctx_executed:"):
            ctx_lbl = action_id.split("ctx_executed:", 1)[1]
            label = f"[{self.hm_engine.current_app if self.hm_engine else 'App'}] {ctx_lbl}"
        elif action_id == "hm_on":
            if self.hm_engine is not None:
                self.hm_engine.set_active(True)
            label = "Hand Mouse Pro -> ON"
        elif action_id == "hm_off":
            if self.hm_engine is not None:
                self.hm_engine.set_active(False)
            label = "Hand Mouse Pro -> OFF"
        elif action_id == "hm_pres_toggle":
            if self.hm_engine is not None:
                if not self.hm_engine.active:
                    self.hm_engine.set_active(True)
                self.hm_engine.toggle_presentation()
            label = "Toggled Presentation / Laser Pointer Mode"
        elif action_id == "hm_clear_ink":
            if self.hm_engine is not None:
                self.hm_engine.clear_ink()
            label = "Cleared On-Screen Drawings"
        elif action_id == "hm_far_on":
            self.hm_far_var.set(True)
            if self.hm_engine is not None:
                self.hm_engine.set_far_mode(True, float(self.hm_far_zoom_var.get()))
            label = "Hand Mouse Far Mode -> ON"
        elif action_id == "hm_far_off":
            self.hm_far_var.set(False)
            if self.hm_engine is not None:
                self.hm_engine.set_far_mode(False)
            label = "Hand Mouse Far Mode -> OFF"
        elif action_id == "hm_swap_hands":
            new_side = "left" if self.hm_hand_var.get() == "right" else "right"
            self.hm_hand_var.set(new_side)
            if self.hm_engine is not None:
                self.hm_engine.set_mouse_hand(new_side)
            label = f"Mouse Hand -> {new_side.upper()}"
        elif action_id == "hm_left_hand":
            self.hm_hand_var.set("left")
            if self.hm_engine is not None:
                self.hm_engine.set_mouse_hand("left")
            label = "Mouse Hand -> LEFT"
        elif action_id == "hm_right_hand":
            self.hm_hand_var.set("right")
            if self.hm_engine is not None:
                self.hm_engine.set_mouse_hand("right")
            label = "Mouse Hand -> RIGHT"
        elif action_id == "hm_cmds_on":
            self.hm_commands_var.set(True)
            if self.hm_engine is not None:
                self.hm_engine.commands_on = True
            label = "Hand Command Gestures -> ON"
        elif action_id == "hm_cmds_off":
            self.hm_commands_var.set(False)
            if self.hm_engine is not None:
                self.hm_engine.commands_on = False
            label = "Hand Command Gestures -> OFF"
        elif action_id.startswith("hm_mon_"):
            mon_idx = int(action_id.split("_")[-1])
            if self.hm_engine is not None and mon_idx <= len(self.hm_engine.monitors):
                self.hm_engine.set_monitor_choice(mon_idx)
                if hasattr(self, "hm_mon_combo") and mon_idx < len(self.hm_mon_combo["values"]):
                    self.hm_monitor_var.set(self.hm_mon_combo["values"][mon_idx])
            label = f"Hand Mouse Screen -> {'All' if mon_idx == 0 else mon_idx}"
        elif action_id == "ag_dictation_started":
            label = "Listening for Antigravity Prompt (Speak now...)"
        elif action_id.startswith("ag_dictated:"):
            prompt_txt = action_id.split("ag_dictated:", 1)[1]
            label = f'Sent to Antigravity: "{prompt_txt}"'
        elif action_id == "ag_focus":
            label = "Focused Antigravity IDE"
        elif action_id == "ag_new_chat":
            label = "Antigravity -> Focused Chat (Ctrl+L)"
        elif action_id == "ag_terminal":
            label = "Antigravity -> Toggled Terminal (Ctrl+`)"
        elif action_id == "ag_accept":
            label = "Antigravity -> Accepted Action (Alt+Enter)"
        elif action_id == "ag_save":
            label = "Antigravity -> Saved File (Ctrl+S)"
        elif action_id == "ag_enter":
            label = "Antigravity -> Pressed Enter"
        elif action_id == "ag_stop":
            label = "Antigravity -> Stopped Agent (Esc)"
        elif action_id == "mode_regular":
            self.mode_var.set(self.CAMERA_MODES[0])
            label = "Regular 1080p Webcam Mode"
        elif action_id == "mode_bokeh":
            self.mode_var.set(self.CAMERA_MODES[1])
            label = "Optical ToF Portrait Bokeh Mode"
        elif action_id == "mode_greenscreen":
            self.mode_var.set(self.CAMERA_MODES[2])
            label = "Hardware ToF Green Screen Mode"
        elif action_id == "mode_dark":
            self.mode_var.set(self.CAMERA_MODES[3])
            label = "Dark Studio Backdrop Mode"
        elif action_id == "mode_ir":
            self.mode_var.set(self.CAMERA_MODES[4])
            label = "Active IR Night-Vision Mode"
        elif action_id == "mode_thermal":
            self.mode_var.set(self.CAMERA_MODES[5])
            label = "Thermal ToF Depth Map Mode"
        elif action_id == "snapshot":
            self._take_snapshot()
            label = "Captured 1080p Snapshot"
        elif action_id == "scan_3d":
            self._trigger_3d_scan()
            label = "Started 20-Frame Super-Res 3D Scan"
        elif action_id == "view_scan":
            self._view_last_scan()
            label = "Opened 3D Scan Viewer"
        elif action_id == "start_video":
            if not self.video_rec_active:
                self._toggle_video_recording()
            label = "Started Video Recording"
        elif action_id == "stop_recording":
            if self.video_rec_active:
                self._toggle_video_recording()
            if self.audio_rec_active:
                self._toggle_audio_recording()
            if self.mocap_rec_active:
                self._toggle_mocap_recording()
            label = "Stopped Recording"
        elif action_id == "zoom_in":
            self.zoom_var.set(min(3.0, round(self.zoom_var.get() + 0.35, 2)))
            label = f"Digital Zoom -> {self.zoom_var.get():.2f}x"
        elif action_id == "zoom_out":
            self.zoom_var.set(max(1.0, round(self.zoom_var.get() - 0.35, 2)))
            label = f"Digital Zoom -> {self.zoom_var.get():.2f}x"
        elif action_id == "zoom_max":
            self.zoom_var.set(2.5)
            label = "Digital Zoom -> 2.50x"
        elif action_id == "zoom_reset":
            self.zoom_var.set(1.0)
            self.pan_x_var.set(0.0)
            self.tilt_y_var.set(0.0)
            label = "Reset Digital Zoom & Framing"
        elif action_id == "pan_left":
            self.pan_x_var.set(max(-100.0, self.pan_x_var.get() - 25.0))
            label = f"Pan X -> {self.pan_x_var.get():+.0f}%"
        elif action_id == "pan_right":
            self.pan_x_var.set(min(100.0, self.pan_x_var.get() + 25.0))
            label = f"Pan X -> {self.pan_x_var.get():+.0f}%"
        elif action_id == "tilt_up":
            self.tilt_y_var.set(max(-100.0, self.tilt_y_var.get() - 25.0))
            label = f"Tilt Y -> {self.tilt_y_var.get():+.0f}%"
        elif action_id == "tilt_down":
            self.tilt_y_var.set(min(100.0, self.tilt_y_var.get() + 25.0))
            label = f"Tilt Y -> {self.tilt_y_var.get():+.0f}%"
        elif action_id == "center_cam":
            self.pan_x_var.set(0.0)
            self.tilt_y_var.set(0.0)
            label = "Centered Camera Pan/Tilt"
        elif action_id == "crop_desk_on":
            self.crop_desk_var.set(True)
            label = "Enabled Bottom Desk Glare Crop"
        elif action_id == "crop_desk_off":
            self.crop_desk_var.set(False)
            label = "Disabled Bottom Desk Glare Crop"
        elif action_id == "toggle_mirror":
            self.unmirror_var.set(not self.unmirror_var.get())
            label = f"Un-Mirror -> {self.unmirror_var.get()}"
        elif action_id == "skeleton_on":
            self.show_skeleton_var.set(True)
            label = "Enabled 25-Joint 3D Skeleton Overlay"
        elif action_id == "skeleton_off":
            self.show_skeleton_var.set(False)
            label = "Hidden 25-Joint 3D Skeleton Overlay"
        elif action_id == "brighter":
            self.brightness_var.set(min(80.0, self.brightness_var.get() + 16.0))
            label = f"Brightness -> {self.brightness_var.get():+.0f}"
        elif action_id == "darker":
            self.brightness_var.set(max(-80.0, self.brightness_var.get() - 16.0))
            label = f"Brightness -> {self.brightness_var.get():+.0f}"
        elif action_id == "cutoff_closer":
            self.depth_cutoff_var.set(max(500, self.depth_cutoff_var.get() - 300))
            label = f"Depth Key Cutoff -> {self.depth_cutoff_var.get()}mm"
        elif action_id == "cutoff_further":
            self.depth_cutoff_var.set(min(4500, self.depth_cutoff_var.get() + 300))
            label = f"Depth Key Cutoff -> {self.depth_cutoff_var.get()}mm"
        elif action_id == "save_preset":
            self._save_preset()
            label = "Saved Studio Preset"
        elif action_id == "reset_all":
            self._reset_defaults()
            label = "Reset All Studio Controls"

        toast = f'VOICE: "{spoken_phrase}" -> {label}'
        self.voice_toast_text = toast
        self.voice_toast_until = time.perf_counter() + 2.8
        self.voice_last_heard_var.set(f'✔ "{spoken_phrase}" → {label}')
        self.status_bar_lbl.config(text=f"🎙️ {toast}", fg="#00f5c4")

    # =========================================================================
    # PRESET PERSISTENCE & RESET
    # =========================================================================
    def _reset_defaults(self):
        self.mode_var.set(self.CAMERA_MODES[0])
        self.unmirror_var.set(True)
        self.crop_desk_var.set(False)
        self.zoom_var.set(1.0)
        self.pan_x_var.set(0.0)
        self.tilt_y_var.set(0.0)
        self.brightness_var.set(0.0)
        self.contrast_var.set(1.0)
        self.saturation_var.set(1.0)
        self.gamma_var.set(1.0)
        self.sharpness_var.set(0.0)
        self.warmth_var.set(0.0)
        self.depth_cutoff_var.set(1800)
        self.bokeh_blur_var.set(25)
        self.edge_feather_var.set(7)
        self.mic_gain_db_var.set(6.0)
        self.noise_gate_db_var.set(-48.0)
        self.status_bar_lbl.config(text="✔ Reset all camera & microphone controls to default.", fg="#00f5c4")

    def _save_preset(self):
        data = {
            "mode": self.mode_var.get(),
            "unmirror": self.unmirror_var.get(),
            "upside_down": self.upside_down_var.get(),
            "crop_desk": self.crop_desk_var.get(),
            "zoom": self.zoom_var.get(),
            "pan_x": self.pan_x_var.get(),
            "tilt_y": self.tilt_y_var.get(),
            "brightness": self.brightness_var.get(),
            "contrast": self.contrast_var.get(),
            "saturation": self.saturation_var.get(),
            "gamma": self.gamma_var.get(),
            "sharpness": self.sharpness_var.get(),
            "warmth": self.warmth_var.get(),
            "depth_cutoff": self.depth_cutoff_var.get(),
            "bokeh_blur": self.bokeh_blur_var.get(),
            "edge_feather": self.edge_feather_var.get(),
            "mic_gain_db": self.mic_gain_db_var.get(),
            "noise_gate_db": self.noise_gate_db_var.get(),
            "mic_highpass": self.mic_highpass_var.get(),
            "mic_compressor": self.mic_compressor_var.get(),
            "voice_wake_word": self.voice_wake_word_var.get(),
            "voice_wake_choice": self.voice_wake_choice_var.get(),
            "voice_custom_wake": self.voice_custom_wake_var.get(),
            "hm_invert_x": self.hm_invert_x_var.get(),
            "hm_invert_y": self.hm_invert_y_var.get(),
        }
        with open(PRESET_PATH, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
        self.status_bar_lbl.config(text=f"✔ Saved Studio Preset to {os.path.basename(PRESET_PATH)}", fg="#00f5c4")

    def _load_preset(self):
        if not os.path.exists(PRESET_PATH):
            return
        try:
            with open(PRESET_PATH, "r", encoding="utf-8") as f:
                d = json.load(f)
            self.mode_var.set(d.get("mode", self.CAMERA_MODES[0]))
            self.unmirror_var.set(d.get("unmirror", True))
            self.upside_down_var.set(d.get("upside_down", False))
            self.crop_desk_var.set(d.get("crop_desk", False))
            self.zoom_var.set(d.get("zoom", 1.0))
            self.pan_x_var.set(d.get("pan_x", 0.0))
            self.tilt_y_var.set(d.get("tilt_y", 0.0))
            self.brightness_var.set(d.get("brightness", 0.0))
            self.contrast_var.set(d.get("contrast", 1.0))
            self.saturation_var.set(d.get("saturation", 1.0))
            self.gamma_var.set(d.get("gamma", 1.0))
            self.sharpness_var.set(d.get("sharpness", 0.0))
            self.warmth_var.set(d.get("warmth", 0.0))
            self.depth_cutoff_var.set(d.get("depth_cutoff", 1800))
            self.bokeh_blur_var.set(d.get("bokeh_blur", 25))
            self.edge_feather_var.set(d.get("edge_feather", 7))
            self.mic_gain_db_var.set(d.get("mic_gain_db", 6.0))
            self.noise_gate_db_var.set(d.get("noise_gate_db", -48.0))
            self.mic_highpass_var.set(d.get("mic_highpass", True))
            self.mic_compressor_var.set(d.get("mic_compressor", True))
            self.voice_wake_word_var.set(d.get("voice_wake_word", True))
            self.voice_wake_choice_var.set(d.get("voice_wake_choice", "jarvis"))
            self.voice_custom_wake_var.set(d.get("voice_custom_wake", ""))
            self.hm_invert_x_var.set(d.get("hm_invert_x", False))
            self.hm_invert_y_var.set(d.get("hm_invert_y", False))
        except Exception:
            pass

    def _on_close(self):
        self.running = False
        if self.hm_engine is not None:
            try:
                self.hm_engine.close()
            except Exception:
                pass
        if self.hm_overlay is not None:
            try:
                self.hm_overlay.close()
            except Exception:
                pass
        if self.voice_engine is not None:
            try:
                self.voice_engine.stop()
            except Exception:
                pass
        if self._audio_in_stream is not None:
            try:
                self._audio_in_stream.stop()
                self._audio_in_stream.close()
            except Exception:
                pass
        if self._audio_out_stream is not None:
            try:
                self._audio_out_stream.stop()
                self._audio_out_stream.close()
            except Exception:
                pass
        if self.video_writer is not None:
            try:
                self.video_writer.release()
            except Exception:
                pass
        if self.vcam is not None:
            try:
                self.vcam.close()
            except Exception:
                pass
        self.root.destroy()


def main():
    root = tk.Tk()
    app = KinectStudioGUI(root)
    root.mainloop()


if __name__ == "__main__":
    main()

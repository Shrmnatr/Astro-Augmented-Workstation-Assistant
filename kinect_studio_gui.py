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
import webbrowser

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
from astro_bot_widget import AstroBotCanvas
from astro_assistant import (
    APP_VERSION,
    AstroAssistant,
    capture_screen_jpeg_b64,
    check_for_github_update,
    clone_elevenlabs_voice,
    list_elevenlabs_voices,
    load_assistant_settings,
    play_robot_sfx,
    save_assistant_settings,
)
from voice_command_engine import (
    VOICE_COMMANDS_HELP,
    KinectVoiceCommandEngine,
    StarkVoiceResponder,
    launch_solidworks_ai_gui,
)

from app_paths import get_data_dir, get_resource_dir, get_writable_config_path

RESOURCE_DIR = get_resource_dir()
WORKSPACE_DIR = get_data_dir()
PRESET_PATH = get_writable_config_path("camera_mic_preset.json")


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
        self.root.title("Astro — Augmented Workstation Assistant by Astraxis Labs™")
        ico_path = os.path.join(RESOURCE_DIR, "assets", "astro-bot.ico")
        if os.path.exists(ico_path):
            try:
                self.root.iconbitmap(ico_path)
            except Exception:
                pass
        self.root.geometry("1360x820")
        self.root.minsize(520, 340)
        try:
            self.root.state("zoomed")
            self.root.after(25, lambda: self.root.state("zoomed"))
        except Exception:
            pass
        self.root.configure(bg="#0B0C0E")
        self.root.lift()
        self.root.attributes("-topmost", True)
        self.root.after(500, lambda: self.root.attributes("-topmost", False))

        # Ensure output directories exist
        for folder in ("snapshots", "recordings", "scans", "mocap_recordings", "audio_recordings"):
            os.makedirs(os.path.join(WORKSPACE_DIR, folder), exist_ok=True)

        # ---- State Variables (Backed by Tkinter Vars for live sliders) ----
        self.mode_var = tk.StringVar(value=self.CAMERA_MODES[0])
        self.unmirror_var = tk.BooleanVar(value=True)
        self.upside_down_var = tk.BooleanVar(value=True)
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
        self.voice_wake_choice_var = tk.StringVar(value="astro")
        self.voice_custom_wake_var = tk.StringVar(value="")
        self.voice_chime_var = tk.BooleanVar(value=True)
        self.voice_reply_var = tk.BooleanVar(value=True)
        self.voice_tts_name_var = tk.StringVar(value="")
        self.voice_custom_wav_var = tk.StringVar(value="")
        self.voice_responder: Optional[StarkVoiceResponder] = None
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
        self.hm_box_cx_var = tk.DoubleVar(value=50.0)
        self.hm_box_cy_var = tk.DoubleVar(value=40.0)
        self.hm_box_w_var = tk.DoubleVar(value=60.0)
        self.hm_box_h_var = tk.DoubleVar(value=50.0)
        self.hm_box_locked_var = tk.BooleanVar(value=False)
        self.hm_vol_speed_var = tk.IntVar(value=3)
        self._hm_cmd_visible: bool = True
        self._cam_adv_open: bool = False
        self._disp_rect: Tuple[int, int, int, int] = (0, 0, 1280, 720)
        self._canvas_size: Tuple[int, int] = (880, 640)
        self._box_drag_state: Optional[Dict[str, Any]] = None
        self.micro_mode: bool = False
        self.start_in_micro_var = tk.BooleanVar(value=False)
        self.micro_win: Optional[tk.Toplevel] = None
        self.micro_canvas: Optional[tk.Canvas] = None
        self.micro_cmd_var = tk.StringVar(value="Idle — No Hand")
        self.micro_app_var = tk.StringVar(value="Global / Desktop")
        self.micro_corner_var = tk.StringVar(value="Top-Right")
        self.micro_custom_pos: Optional[Tuple[int, int]] = None
        self._micro_drag_offset: Optional[Tuple[int, int]] = None
        self.hm_status_var = tk.StringVar(value="Hand Mouse ON (1-Hand + 2-Hand Pro) • Hold Both Fists 1s or Ctrl+Alt+H")
        self.hm_active_app_var = tk.StringVar(value="Active App: Global / Desktop")
        self.hm_engine: Optional[HandMouseEngine] = None
        self.hm_overlay: Optional[HandMouseOverlay] = None

        # Virtual Camera & Camera Source Selector
        self.camera_source_var = tk.StringVar(value="Kinect v2 Native SDK (RGB + Depth + IR)")
        self.camera_sources_list: List[str] = ["Kinect v2 Native SDK (RGB + Depth + IR)"]
        self._webcam_cap: Optional[cv2.VideoCapture] = None
        self._rs_pipeline = None
        self._rs_align = None
        self._rs_depth_scale: float = 0.001
        self._rs_intrinsics = None
        self._switch_camera_requested: bool = False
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
        self._scan_request: Optional[Dict[str, Any]] = None
        self.last_scan_pcd: Optional[Any] = None
        self.last_processed_1080p: Optional[np.ndarray] = None

        # Audio stream state
        self.mic_source_var = tk.StringVar(value="Auto (Kinect -> System Default Mic)")
        self.mic_sources_list: List[str] = ["Auto (Kinect -> System Default Mic)"]
        self.active_mic_name: str = "Initializing..."
        self.audio_rms_db: float = -60.0
        self.audio_peak: float = 0.0
        self.latest_beam: Optional[AudioBeamState] = None
        self._sos_hp = butter(4, 80.0, btype="highpass", fs=16000, output="sos")
        self._audio_in_stream: Optional[sd.InputStream] = None
        self._audio_out_stream: Optional[sd.OutputStream] = None
        self.astro_assistant = AstroAssistant()
        self.astro_speaking = False
        self.astro_thinking = False
        self._astro_dlg = None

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
            self.hm_engine.two_hand_only = bool(self.hm_two_hand_only_var.get())
            self.hm_engine.gesture_wake_enabled = bool(self.hm_gesture_wake_var.get())
            self.hm_engine.commands_on = bool(self.hm_commands_var.get())
            self.hm_engine.steady_on = bool(self.hm_steady_var.get())
            self.hm_engine.set_far_mode(bool(self.hm_far_var.get()), float(self.hm_far_zoom_var.get()))
            self.hm_engine.set_mouse_hand(self.hm_hand_var.get())
            self.hm_engine.set_smoothing(float(self.hm_smooth_var.get()), 0.007)
            self.hm_engine.set_active(bool(self.hm_enabled_var.get()))
            try:
                mon_idx = int(self.hm_monitor_var.get().split(":")[0])
                self.hm_engine.set_monitor_choice(mon_idx)
            except Exception:
                pass
            self.hm_engine.volume_speed = max(1, min(5, int(self.hm_vol_speed_var.get())))
            if "box_locked" in self.hm_engine.settings:
                self.hm_box_locked_var.set(bool(self.hm_engine.settings["box_locked"]))
            if "volume_speed" in self.hm_engine.settings:
                self.hm_vol_speed_var.set(max(1, min(5, int(self.hm_engine.settings["volume_speed"]))))
                self.hm_engine.volume_speed = int(self.hm_vol_speed_var.get())
            if "region_x" in self.hm_engine.settings and "region_y" in self.hm_engine.settings:
                rx = self.hm_engine.region_x
                ry = self.hm_engine.region_y
                self.hm_box_cx_var.set(round(((rx[0] + rx[1]) * 0.5) * 100.0, 1))
                self.hm_box_cy_var.set(round(((ry[0] + ry[1]) * 0.5) * 100.0, 1))
                self.hm_box_w_var.set(round((rx[1] - rx[0]) * 100.0, 1))
                self.hm_box_h_var.set(round((ry[1] - ry[0]) * 100.0, 1))
            else:
                self._apply_hm_box_vars(save=False)
            self._sync_hm_box_lock_ui()
            self._sync_hm_ui_state(self.hm_engine.active, self.hm_engine.presenting, self.hm_engine.current_app)
            self._refresh_context_commands_ui()
        except Exception as e:
            print(f"[HandMouse] Init warning: {e}")

        model_path = os.path.join(RESOURCE_DIR, "models", "vosk-model-small-en-us-0.15")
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
        self.voice_responder = StarkVoiceResponder()
        self.voice_responder.enabled = bool(self.voice_reply_var.get())
        self.voice_responder.voice_name = self.voice_tts_name_var.get()
        self.voice_responder.custom_wake_wav = self.voice_custom_wav_var.get()
        self.voice_responder.on_speaking_state = lambda s: setattr(self, "astro_speaking", bool(s))
        self.voice_engine.is_speaking_fn = lambda: self.astro_speaking
        voices = StarkVoiceResponder.list_voices()
        if hasattr(self, "tts_voice_combo") and voices:
            self.tts_voice_combo["values"] = voices
            if not self.voice_tts_name_var.get():
                self.voice_tts_name_var.set(voices[0])
                self.voice_responder.voice_name = voices[0]
        if self.start_in_micro_var.get():
            self.root.after(250, self._enter_micro_gui)
        self._init_virtual_camera()
        self._scan_camera_sources_async()
        self._start_audio_engine()
        self.sensor_thread = threading.Thread(target=self._sensor_loop, daemon=True)
        self.sensor_thread.start()
        self.hotkey_thread = threading.Thread(target=self._global_hotkey_loop, daemon=True)
        self.hotkey_thread.start()
        if not load_assistant_settings().get("first_run_completed", False):
            self.root.after(700, self._show_onboarding_wizard)

    def _configure_styles(self):
        style = ttk.Style()
        try:
            style.theme_use("clam")
        except Exception:
            pass
        style.configure("TNotebook", background="#15171B", borderwidth=0)
        style.configure(
            "TNotebook.Tab",
            background="#1A1D23",
            foreground="#b8c4d8",
            padding=(12, 7),
            font=("Segoe UI", 9, "bold"),
        )
        style.map(
            "TNotebook.Tab",
            background=[("selected", "#4D8DFF")],
            foreground=[("selected", "#FFFFFF")],
        )

    def _build_layout(self):
        # Top Header Bar (Fixed height so telemetry text updates never cause layout reflow)
        top_bar = tk.Frame(self.root, bg="#15171B", height=46, padx=16)
        top_bar.pack(side=tk.TOP, fill=tk.X)
        top_bar.pack_propagate(False)

        AstroBotCanvas(
            top_bar,
            width=46,
            height=32,
            bg="#15171B",
            bob_px=2.0,
            is_active_fn=lambda: self.astro_speaking or self.astro_thinking or (time.perf_counter() < self.voice_toast_until),
            on_click=self._open_astro_assistant,
        ).pack(side=tk.LEFT, padx=(0, 6), pady=6)

        tk.Label(
            top_bar,
            text="ASTRO™ — AUGMENTED WORKSTATION ASSISTANT • ASTRAXIS LABS™",
            font=("Segoe UI", 11, "bold"),
            fg="#4D8DFF",
            bg="#15171B",
        ).pack(side=tk.LEFT, pady=8)

        tk.Button(
            top_bar,
            text="💬 Ask Astro™ (Ctrl+Alt+A)",
            command=self._open_astro_assistant,
            bg="#1A1D23",
            fg="#4D8DFF",
            activebackground="#2563EB",
            activeforeground="#FFFFFF",
            font=("Segoe UI", 8, "bold"),
            relief=tk.FLAT,
            padx=8,
            pady=3,
            cursor="hand2",
        ).pack(side=tk.LEFT, padx=(10, 0), pady=8)

        tk.Button(
            top_bar,
            text="🧙 Setup",
            command=self._show_onboarding_wizard,
            bg="#1A1D23",
            fg="#34D399",
            activebackground="#2563EB",
            activeforeground="#FFFFFF",
            font=("Segoe UI", 8, "bold"),
            relief=tk.FLAT,
            padx=7,
            pady=3,
            cursor="hand2",
        ).pack(side=tk.LEFT, padx=(6, 0), pady=8)

        tk.Button(
            top_bar,
            text="🔄 Updates",
            command=self._check_updates_async,
            bg="#1A1D23",
            fg="#9AA1AB",
            activebackground="#2563EB",
            activeforeground="#FFFFFF",
            font=("Segoe UI", 8, "bold"),
            relief=tk.FLAT,
            padx=7,
            pady=3,
            cursor="hand2",
        ).pack(side=tk.LEFT, padx=(6, 0), pady=8)

        self.controls_visible = True
        self.toggle_controls_btn = tk.Button(
            top_bar,
            text="◧ Hide Controls",
            command=self._toggle_controls_panel,
            bg="#1A1D23",
            fg="#d0d8e8",
            activebackground="#2563EB",
            activeforeground="#000000",
            font=("Segoe UI", 8, "bold"),
            relief=tk.FLAT,
            padx=8,
            pady=3,
            cursor="hand2",
        )
        self.toggle_controls_btn.pack(side=tk.RIGHT, padx=(8, 0), pady=8)

        self.micro_btn = tk.Button(
            top_bar,
            text="🔹 Micro GUI",
            command=self._enter_micro_gui,
            bg="#1A1D23",
            fg="#4D8DFF",
            activebackground="#2563EB",
            activeforeground="#000000",
            font=("Segoe UI", 8, "bold"),
            relief=tk.FLAT,
            padx=8,
            pady=3,
            cursor="hand2",
        )
        self.micro_btn.pack(side=tk.RIGHT, padx=(6, 0), pady=8)

        self.telemetry_lbl = tk.Label(
            top_bar,
            text="Connecting to Kinect v2...",
            font=("Consolas", 9),
            fg="#9AA1AB",
            bg="#15171B",
            anchor="e",
        )
        self.telemetry_lbl.pack(side=tk.RIGHT, pady=8)

        # Main Split Body: Draggable PanedWindow (Left = Resizable Camera Preview, Right = Control Tabs)
        self.body_paned = tk.PanedWindow(
            self.root,
            orient=tk.HORIZONTAL,
            bg="#1A1D23",
            sashwidth=6,
            sashrelief=tk.FLAT,
            bd=0,
        )
        self.body_paned.pack(side=tk.TOP, fill=tk.BOTH, expand=True, padx=12, pady=8)

        # ---- LEFT PANEL: Fixed Bottom Status & Toolbar packed FIRST (side=BOTTOM), Video Canvas LAST ----
        self.left_panel = tk.Frame(self.body_paned, bg="#0B0C0E")

        # ---- RIGHT PANEL: Tabbed Controls (Resizable / Collapsible) ----
        self.right_panel = tk.Frame(self.body_paned, bg="#15171B", width=445)
        self.right_panel.pack_propagate(False)

        self.body_paned.add(self.left_panel, minsize=260, stretch="always")
        self.body_paned.add(self.right_panel, minsize=300, width=445, stretch="never")

        # Quick Mode Presets Bar for 1-click workflow switching
        preset_bar = tk.Frame(self.right_panel, bg="#111317", padx=8, pady=5)
        preset_bar.pack(fill=tk.X)
        tk.Label(preset_bar, text="QUICK:", font=("Consolas", 8, "bold"), fg="#9AA1AB", bg="#111317").pack(side=tk.LEFT, padx=(0, 6))
        for q_lbl, q_mode in (
            ("📹 Video Call", "video"),
            ("🖐️ Hand Mouse", "hand"),
            ("🧊 3D Scan", "scan"),
            ("💬 Assistant", "assistant"),
        ):
            tk.Button(
                preset_bar,
                text=q_lbl,
                command=lambda m=q_mode: self._apply_quick_mode(m),
                bg="#1A1D23",
                fg="#ECEEF0",
                activebackground="#4D8DFF",
                activeforeground="#FFFFFF",
                font=("Segoe UI", 8, "bold"),
                relief=tk.FLAT,
                padx=7,
                pady=2,
                cursor="hand2",
            ).pack(side=tk.LEFT, padx=2)

        self.notebook = ttk.Notebook(self.right_panel)
        notebook = self.notebook
        notebook.pack(fill=tk.BOTH, expand=True)

        tab_cam = tk.Frame(notebook, bg="#15171B", padx=12, pady=10)
        tab_hm = tk.Frame(notebook, bg="#15171B", padx=12, pady=10)
        tab_mic = tk.Frame(notebook, bg="#15171B", padx=12, pady=10)
        tab_voice = tk.Frame(notebook, bg="#15171B", padx=12, pady=10)
        tab_depth = tk.Frame(notebook, bg="#15171B", padx=12, pady=10)
        tab_mocap = tk.Frame(notebook, bg="#15171B", padx=12, pady=10)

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

        # ---- LEFT PANEL CONTENTS ----
        left_panel = self.left_panel

        status_frame = tk.Frame(left_panel, bg="#0B0C0E", height=24)
        status_frame.pack(side=tk.BOTTOM, fill=tk.X, pady=(4, 0))
        status_frame.pack_propagate(False)

        self.status_bar_lbl = tk.Label(
            status_frame,
            text="Ready • DirectShow Webcam Index 0 Active • 4-Mic Array Active",
            font=("Segoe UI", 9),
            fg="#9AA1AB",
            bg="#0B0C0E",
            anchor="w",
        )
        self.status_bar_lbl.pack(side=tk.LEFT, fill=tk.X, expand=True)

        # Bottom Quick-Action Toolbar (Fixed 48px height, pack_propagate=False so it NEVER shrinks or collapses)
        action_bar = tk.Frame(
            left_panel,
            bg="#15171B",
            height=48,
            padx=10,
            highlightbackground="#2B2F36",
            highlightthickness=1,
        )
        action_bar.pack(side=tk.BOTTOM, fill=tk.X, pady=(8, 0))
        action_bar.pack_propagate(False)

        self._make_action_btn(action_bar, "📸 Snapshot (1080p)", self._take_snapshot, "#4D8DFF", "#FFFFFF").pack(
            side=tk.LEFT, padx=4, pady=7
        )
        self.vid_btn = self._make_action_btn(
            action_bar, "🎥 Record Video", self._toggle_video_recording, "#1A1D23", "#ffffff"
        )
        self.vid_btn.pack(side=tk.LEFT, padx=4, pady=7)

        self.scan_btn = self._make_action_btn(
            action_bar,
            f"🧊 {self.scan_frames_var.get()}-Frame 3D Scan (.PLY)",
            self._open_scan_options_dialog,
            "#2563EB",
            "#ffffff",
        )
        self.scan_btn.pack(side=tk.LEFT, padx=4, pady=7)

        self._make_action_btn(action_bar, "👁️ View Last 3D Scan", self._view_last_scan, "#1A1D23", "#ffffff").pack(
            side=tk.LEFT, padx=4, pady=7
        )
        self.hm_btn = self._make_action_btn(
            action_bar, "🖐️ Hand Mouse: OFF", self._toggle_hand_mouse_btn, "#1A1D23", "#ffcc66"
        )
        self.hm_btn.pack(side=tk.LEFT, padx=4, pady=7)
        self._make_action_btn(action_bar, "🔄 Reset Sliders", self._reset_defaults, "#1A1D23", "#ffcc66").pack(
            side=tk.RIGHT, padx=4, pady=7
        )
        self._make_action_btn(action_bar, "💾 Save Settings", self._save_preset, "#1A1D23", "#4D8DFF").pack(
            side=tk.RIGHT, padx=4, pady=7
        )

        # Video Canvas Container (pack_propagate=False prevents video frames from ever resizing the window or toolbars)
        canvas_frame = tk.Frame(left_panel, bg="#0B0C0E", highlightbackground="#2B2F36", highlightthickness=1)
        canvas_frame.pack(side=tk.TOP, fill=tk.BOTH, expand=True)
        canvas_frame.pack_propagate(False)

        self.video_canvas = tk.Canvas(canvas_frame, bg="#0B0C0E", bd=0, highlightthickness=0)
        self.video_canvas.pack(fill=tk.BOTH, expand=True)
        self._canvas_img_id = None
        self.video_canvas.bind(
            "<Configure>",
            lambda e: setattr(self, "_canvas_size", (max(160, e.width - 4), max(90, e.height - 4))),
        )
        self.video_canvas.bind("<ButtonPress-1>", self._on_canvas_box_press)
        self.video_canvas.bind("<B1-Motion>", self._on_canvas_box_drag)
        self.video_canvas.bind("<ButtonRelease-1>", self._on_canvas_box_release)

    def _toggle_controls_panel(self):
        if self.controls_visible:
            self.body_paned.forget(self.right_panel)
            self.controls_visible = False
            self.toggle_controls_btn.config(text="◨ Show Controls")
        else:
            self.body_paned.add(self.right_panel, minsize=300, width=445, stretch="never")
            self.controls_visible = True
            self.toggle_controls_btn.config(text="◧ Hide Controls")

    def _make_action_btn(self, parent, text, cmd, bg, fg):
        return tk.Button(
            parent,
            text=text,
            command=cmd,
            bg=bg,
            fg=fg,
            activebackground="#2563EB",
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
            fg="#4D8DFF",
            bg="#15171B",
        ).pack(anchor="w", pady=(8, 3))

    def _add_slider(self, parent, label: str, var, from_, to, res=1.0):
        row = tk.Frame(parent, bg="#15171B")
        row.pack(fill=tk.X, pady=2)
        tk.Label(row, text=label, font=("Segoe UI", 8), fg="#c8d2e2", bg="#15171B", width=21, anchor="w").pack(side=tk.LEFT)
        scale = tk.Scale(
            row,
            variable=var,
            from_=from_,
            to=to,
            resolution=res,
            orient=tk.HORIZONTAL,
            bg="#15171B",
            fg="#ffffff",
            highlightthickness=0,
            troughcolor="#1A1D23",
            activebackground="#4D8DFF",
            font=("Consolas", 8),
            length=215,
        )
        scale.pack(side=tk.RIGHT, fill=tk.X, expand=True)
        return scale

    # =========================================================================
    # TAB 1: CAMERA, LENS FRAMING (ePTZ), ISP COLOR GRADING & VIRTUAL WEBCAM
    # =========================================================================
    def _build_camera_tab(self, parent):
        self._add_section_header(parent, "CAMERA SOURCE")
        src_row = tk.Frame(parent, bg="#15171B")
        src_row.pack(fill=tk.X, pady=(0, 6))
        self.camera_source_combo = ttk.Combobox(
            src_row,
            textvariable=self.camera_source_var,
            values=self.camera_sources_list,
            state="readonly",
            font=("Segoe UI", 8),
        )
        self.camera_source_combo.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 4))
        self.camera_source_combo.bind("<<ComboboxSelected>>", lambda _e: self._request_camera_switch())
        self._make_action_btn(
            src_row, "🔄 Scan", self._scan_camera_sources_async, "#1A1D23", "#9AA1AB"
        ).pack(side=tk.LEFT, padx=(0, 4))
        self._make_action_btn(
            src_row, "🔌 Reconnect", self._request_camera_switch, "#1A1D23", "#4D8DFF"
        ).pack(side=tk.LEFT)

        self._add_section_header(parent, "CAMERA OPERATING MODE")
        mode_menu = ttk.Combobox(
            parent,
            textvariable=self.mode_var,
            values=self.CAMERA_MODES,
            state="readonly",
            font=("Segoe UI", 9),
        )
        mode_menu.pack(fill=tk.X, pady=(0, 6))

        chk_row = tk.Frame(parent, bg="#15171B")
        chk_row.pack(fill=tk.X)
        tk.Checkbutton(
            chk_row,
            text="Un-Mirror (Fix Flip)",
            variable=self.unmirror_var,
            bg="#15171B",
            fg="#d0d8e8",
            selectcolor="#1A1D23",
            activebackground="#15171B",
            font=("Segoe UI", 8),
        ).pack(side=tk.LEFT)
        tk.Checkbutton(
            chk_row,
            text="Auto-Crop Desk Glare",
            variable=self.crop_desk_var,
            bg="#15171B",
            fg="#d0d8e8",
            selectcolor="#1A1D23",
            activebackground="#15171B",
            font=("Segoe UI", 8),
        ).pack(side=tk.LEFT, padx=8)
        tk.Checkbutton(
            chk_row,
            text="Show HUD",
            variable=self.show_hud_var,
            bg="#15171B",
            fg="#d0d8e8",
            selectcolor="#1A1D23",
            activebackground="#15171B",
            font=("Segoe UI", 8),
        ).pack(side=tk.LEFT)

        tk.Checkbutton(
            parent,
            text="Upside-Down Mount (180° Sensor Flip: Video, Depth, Hand Mouse, Mocap & Mic)",
            variable=self.upside_down_var,
            bg="#15171B",
            fg="#9AA1AB",
            selectcolor="#1A1D23",
            activebackground="#15171B",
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

        self.cam_adv_btn = self._make_action_btn(
            parent,
            "▸ Advanced Settings (Virtual Webcam Driver)",
            self._toggle_cam_advanced,
            "#1A1D23",
            "#9AA1AB",
        )
        self.cam_adv_btn.pack(fill=tk.X, pady=(6, 2))

        self.cam_adv_frame = tk.Frame(parent, bg="#1A1D23", padx=10, pady=8, highlightbackground="#2B2F36", highlightthickness=1)
        # Collapsed by default; shown when user clicks Advanced Settings

        tk.Label(
            self.cam_adv_frame,
            textvariable=self.vcam_status_text,
            font=("Consolas", 8),
            fg="#80ffaa",
            bg="#1A1D23",
            justify=tk.LEFT,
            wraplength=390,
        ).pack(anchor="w")

        tk.Checkbutton(
            self.cam_adv_frame,
            text="Stream Processed Feed to Virtual Webcam",
            variable=self.vcam_enabled_var,
            bg="#1A1D23",
            fg="#d0d8e8",
            selectcolor="#1A1D23",
            activebackground="#1A1D23",
            font=("Segoe UI", 8, "bold"),
        ).pack(anchor="w", pady=(4, 0))

        btn_row = tk.Frame(self.cam_adv_frame, bg="#1A1D23")
        btn_row.pack(fill=tk.X, pady=(6, 0))
        self._make_action_btn(
            btn_row,
            "⚡ Register Virtual Webcam Driver",
            self._register_virtual_webcam_driver,
            "#4D8DFF",
            "#FFFFFF",
        ).pack(side=tk.LEFT, padx=(0, 6))
        self._make_action_btn(
            btn_row,
            "🪟 Windows Camera Settings",
            lambda: os.startfile("ms-settings:camera"),
            "#1A1D23",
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
            self.hm_engine.volume_speed = max(1, min(5, int(self.hm_vol_speed_var.get())))
            self.hm_engine.settings["volume_speed"] = self.hm_engine.volume_speed
            self.hm_engine.save_settings()

        tk.Checkbutton(
            parent,
            text="Enable Hand Mouse Pro (Control PC | Hotkey: Ctrl+Alt+H)",
            variable=self.hm_enabled_var,
            command=sync_hm,
            bg="#15171B",
            fg="#4D8DFF",
            selectcolor="#1A1D23",
            activebackground="#15171B",
            font=("Segoe UI", 9, "bold"),
        ).pack(anchor="w")

        row_c0 = tk.Frame(parent, bg="#15171B")
        row_c0.pack(fill=tk.X, pady=1)
        tk.Checkbutton(
            row_c0,
            text="Two-Hand Only",
            variable=self.hm_two_hand_only_var,
            command=sync_hm,
            bg="#15171B",
            fg="#80ffaa",
            selectcolor="#1A1D23",
            activebackground="#15171B",
            font=("Segoe UI", 8, "bold"),
        ).pack(side=tk.LEFT)
        tk.Checkbutton(
            row_c0,
            text="Invert X",
            variable=self.hm_invert_x_var,
            command=sync_hm,
            bg="#15171B",
            fg="#9AA1AB",
            selectcolor="#1A1D23",
            activebackground="#15171B",
            font=("Segoe UI", 8, "bold"),
        ).pack(side=tk.LEFT, padx=(6, 0))
        tk.Checkbutton(
            row_c0,
            text="Invert Y",
            variable=self.hm_invert_y_var,
            command=sync_hm,
            bg="#15171B",
            fg="#9AA1AB",
            selectcolor="#1A1D23",
            activebackground="#15171B",
            font=("Segoe UI", 8, "bold"),
        ).pack(side=tk.LEFT, padx=(4, 0))
        tk.Checkbutton(
            row_c0,
            text="Both-Fists Wake (1s)",
            variable=self.hm_gesture_wake_var,
            command=sync_hm,
            bg="#15171B",
            fg="#ffcc66",
            selectcolor="#1A1D23",
            activebackground="#15171B",
            font=("Segoe UI", 8),
        ).pack(side=tk.LEFT, padx=8)

        row_c = tk.Frame(parent, bg="#15171B")
        row_c.pack(fill=tk.X, pady=1)
        tk.Checkbutton(
            row_c,
            text="Command Gestures",
            variable=self.hm_commands_var,
            command=sync_hm,
            bg="#15171B",
            fg="#d0d8e8",
            selectcolor="#1A1D23",
            activebackground="#15171B",
            font=("Segoe UI", 8),
        ).pack(side=tk.LEFT)
        tk.Checkbutton(
            row_c,
            text="Steady Click",
            variable=self.hm_steady_var,
            command=sync_hm,
            bg="#15171B",
            fg="#d0d8e8",
            selectcolor="#1A1D23",
            activebackground="#15171B",
            font=("Segoe UI", 8),
        ).pack(side=tk.LEFT, padx=6)
        tk.Checkbutton(
            row_c,
            text="Far Mode",
            variable=self.hm_far_var,
            command=sync_hm,
            bg="#15171B",
            fg="#ffcc66",
            selectcolor="#1A1D23",
            activebackground="#15171B",
            font=("Segoe UI", 8),
        ).pack(side=tk.LEFT)

        # Status box
        st_box = tk.Frame(parent, bg="#1A1D23", padx=8, pady=6, highlightbackground="#4D8DFF", highlightthickness=1)
        st_box.pack(fill=tk.X, pady=4)
        tk.Label(
            st_box,
            textvariable=self.hm_status_var,
            font=("Consolas", 8, "bold"),
            fg="#80ffaa",
            bg="#1A1D23",
            anchor="w",
            justify=tk.LEFT,
            wraplength=395,
        ).pack(fill=tk.X)

        # Hand & Monitor selection
        sel_row = tk.Frame(parent, bg="#15171B")
        sel_row.pack(fill=tk.X, pady=4)
        tk.Label(sel_row, text="Mouse Hand:", fg="#c8d2e2", bg="#15171B", font=("Segoe UI", 8)).pack(side=tk.LEFT)
        hand_cb = ttk.Combobox(
            sel_row, textvariable=self.hm_hand_var, values=["right", "left"], state="readonly", width=7, font=("Segoe UI", 8)
        )
        hand_cb.pack(side=tk.LEFT, padx=(4, 10))
        hand_cb.bind("<<ComboboxSelected>>", lambda _e: sync_hm())

        tk.Label(sel_row, text="Screen:", fg="#c8d2e2", bg="#15171B", font=("Segoe UI", 8)).pack(side=tk.LEFT)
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
        self._add_slider(parent, "Volume Gesture Speed (x)", self.hm_vol_speed_var, 1, 5, 1).configure(
            command=lambda _v: sync_hm()
        )

        # Pink Control Box (Size & Position) — also draggable directly on video preview
        box_hdr = tk.Frame(parent, bg="#15171B")
        box_hdr.pack(fill=tk.X, pady=(4, 1))
        tk.Label(
            box_hdr,
            text="Pink Control Box:",
            bg="#15171B",
            fg="#ff77ff",
            font=("Segoe UI", 8, "bold"),
        ).pack(side=tk.LEFT)
        self.hm_reset_box_btn = self._make_action_btn(
            box_hdr, "Reset Box", self._reset_hm_box, "#1A1D23", "#ff77ff"
        )
        self.hm_reset_box_btn.pack(side=tk.RIGHT)
        tk.Checkbutton(
            box_hdr,
            text="🔒 Lock Box",
            variable=self.hm_box_locked_var,
            command=self._toggle_hm_box_lock,
            bg="#15171B",
            fg="#ffcc66",
            selectcolor="#1A1D23",
            activebackground="#15171B",
            font=("Segoe UI", 8, "bold"),
        ).pack(side=tk.RIGHT, padx=(0, 6))

        micro_row = tk.Frame(parent, bg="#15171B")
        micro_row.pack(fill=tk.X, pady=(2, 3))
        tk.Label(micro_row, text="Micro GUI Corner:", bg="#15171B", fg="#9AA1AB", font=("Segoe UI", 8, "bold")).pack(
            side=tk.LEFT
        )
        micro_combo = ttk.Combobox(
            micro_row,
            textvariable=self.micro_corner_var,
            values=["Top-Right", "Top-Left", "Bottom-Right", "Bottom-Left", "Custom"],
            state="readonly",
            width=12,
        )
        micro_combo.pack(side=tk.LEFT, padx=6)
        micro_combo.bind("<<ComboboxSelected>>", lambda _e: self._position_micro_gui())
        tk.Checkbutton(
            micro_row,
            text="Start Micro",
            variable=self.start_in_micro_var,
            bg="#15171B",
            fg="#9AA1AB",
            selectcolor="#1A1D23",
            activebackground="#15171B",
            font=("Segoe UI", 8, "bold"),
        ).pack(side=tk.LEFT, padx=(2, 4))
        self._make_action_btn(micro_row, "🔹 Micro GUI", self._enter_micro_gui, "#1A1D23", "#4D8DFF").pack(
            side=tk.RIGHT
        )

        box_grid = tk.Frame(parent, bg="#15171B")
        box_grid.pack(fill=tk.X, pady=(0, 3))
        self._hm_box_scales: List[tk.Scale] = []
        for col_idx, (lbl_txt, var, mn, mx) in enumerate(
            [
                ("X%", self.hm_box_cx_var, 10, 90),
                ("Y%", self.hm_box_cy_var, 10, 90),
                ("W%", self.hm_box_w_var, 15, 95),
                ("H%", self.hm_box_h_var, 15, 95),
            ]
        ):
            cell = tk.Frame(box_grid, bg="#15171B")
            cell.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=2)
            tk.Label(cell, text=lbl_txt, bg="#15171B", fg="#9AA1AB", font=("Segoe UI", 7, "bold")).pack(anchor="w")
            sc = tk.Scale(
                cell,
                from_=mn,
                to=mx,
                orient=tk.HORIZONTAL,
                variable=var,
                command=lambda _v: self._apply_hm_box_vars(save=True),
                bg="#15171B",
                fg="#ff77ff",
                troughcolor="#1A1D23",
                highlightthickness=0,
                sliderlength=12,
                font=("Consolas", 7),
            )
            sc.pack(fill=tk.X)
            self._hm_box_scales.append(sc)

        # Presentation & Overlay Actions
        pres_row = tk.Frame(parent, bg="#15171B")
        pres_row.pack(fill=tk.X, pady=4)
        self._make_action_btn(
            pres_row,
            "🎯 Presentation / Laser (Ctrl+Alt+P)",
            lambda: self.hm_engine.toggle_presentation() if self.hm_engine else None,
            "#2563EB",
            "#ffffff",
        ).pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 4))
        self._make_action_btn(
            pres_row,
            "🧹 Clear Ink (Ctrl+Alt+C)",
            lambda: self.hm_engine.clear_ink() if self.hm_engine else None,
            "#1A1D23",
            "#ffffff",
        ).pack(side=tk.RIGHT, padx=(4, 0))

        cfg_row = tk.Frame(parent, bg="#15171B")
        cfg_row.pack(fill=tk.X, pady=(0, 4))
        self._make_action_btn(
            cfg_row,
            "➕ New Voice / Gesture Command",
            self._open_custom_command_dialog,
            "#4D8DFF",
            "#FFFFFF",
        ).pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 4))
        self._make_action_btn(
            cfg_row,
            "⚙️ Edit JSON",
            lambda: os.startfile(HM_SETTINGS_PATH) if os.path.exists(HM_SETTINGS_PATH) else None,
            "#1A1D23",
            "#c8d2e2",
        ).pack(side=tk.RIGHT, padx=(4, 0))

        # Live Active Software & Context-Aware Voice/Gesture Command List
        hdr_row = tk.Frame(parent, bg="#15171B")
        hdr_row.pack(fill=tk.X, pady=(4, 2))
        tk.Label(
            hdr_row,
            textvariable=self.hm_active_app_var,
            font=("Segoe UI", 9, "bold"),
            fg="#4D8DFF",
            bg="#15171B",
            anchor="w",
        ).pack(side=tk.LEFT, fill=tk.X, expand=True)
        self.hm_cmd_toggle_btn = self._make_action_btn(
            hdr_row, "▾ Minimize", self._toggle_hm_commands_list, "#1A1D23", "#9AA1AB"
        )
        self.hm_cmd_toggle_btn.pack(side=tk.RIGHT)

        self.hm_ctx_frame = tk.Frame(parent, bg="#0B0C0E", highlightbackground="#2B2F36", highlightthickness=1)
        self.hm_ctx_frame.pack(fill=tk.BOTH, expand=True)
        sb = tk.Scrollbar(self.hm_ctx_frame, orient=tk.VERTICAL)
        self.hm_ctx_text = tk.Text(
            self.hm_ctx_frame,
            bg="#0B0C0E",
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
        self.hm_ctx_text.tag_configure("g", foreground="#4D8DFF", font=("Consolas", 8, "bold"))
        self.hm_ctx_text.tag_configure("v", foreground="#9AA1AB", font=("Consolas", 8, "bold"))
        self.hm_ctx_text.tag_configure("d", foreground="#c8d2e2", font=("Segoe UI", 8))
        self.hm_ctx_text.config(state=tk.DISABLED)

    # =========================================================================
    # TAB 2: MICROPHONE & 4-CAPSULE PHASED ARRAY BEAMFORMING
    # =========================================================================
    def _build_mic_tab(self, parent):
        self._add_section_header(parent, "MICROPHONE INPUT (ANY MIC / KINECT ARRAY)")
        mic_row = tk.Frame(parent, bg="#15171B")
        mic_row.pack(fill=tk.X, pady=(0, 6))
        self.mic_source_combo = ttk.Combobox(
            mic_row,
            textvariable=self.mic_source_var,
            values=self.mic_sources_list,
            state="readonly",
            font=("Segoe UI", 8),
        )
        self.mic_source_combo.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 4))
        self.mic_source_combo.bind("<<ComboboxSelected>>", lambda _e: self._start_audio_engine())
        self._make_action_btn(mic_row, "🔄 Scan", self._refresh_mic_sources, "#1A1D23", "#9AA1AB").pack(
            side=tk.LEFT, padx=(0, 4)
        )
        self._make_action_btn(mic_row, "🔌 Connect", self._start_audio_engine, "#1A1D23", "#4D8DFF").pack(side=tk.LEFT)

        self._add_section_header(parent, "4-MIC PHASED ARRAY BEAMFORMING RADAR")
        self.radar_canvas = tk.Canvas(
            parent, width=390, height=145, bg="#0B0C0E", highlightthickness=1, highlightbackground="#2B2F36"
        )
        self.radar_canvas.pack(fill=tk.X, pady=(2, 6))

        self.mic_level_lbl = tk.Label(
            parent,
            text="Mic Input: Microphone Array (Xbox NUI Sensor) | -60 dB",
            font=("Consolas", 8),
            fg="#9AA1AB",
            bg="#15171B",
        )
        self.mic_level_lbl.pack(anchor="w")

        self._add_section_header(parent, "REAL-TIME FAR-FIELD VOICE DSP")
        self._add_slider(parent, "Mic Gain Boost (dB)", self.mic_gain_db_var, 0.0, 24.0, 1.0)
        self._add_slider(parent, "Noise Gate (dB)", self.noise_gate_db_var, -60.0, -15.0, 1.0)

        tk.Checkbutton(
            parent,
            text="80 Hz High-Pass Rumble Filter (Strips PC Fan & AC Hum)",
            variable=self.mic_highpass_var,
            bg="#15171B",
            fg="#d0d8e8",
            selectcolor="#1A1D23",
            activebackground="#15171B",
            font=("Segoe UI", 8),
        ).pack(anchor="w", pady=2)

        tk.Checkbutton(
            parent,
            text="Soft-Knee Voice Compressor & Far-Field Normalizer",
            variable=self.mic_compressor_var,
            bg="#15171B",
            fg="#d0d8e8",
            selectcolor="#1A1D23",
            activebackground="#15171B",
            font=("Segoe UI", 8),
        ).pack(anchor="w", pady=2)

        tk.Checkbutton(
            parent,
            text="Live Audio Monitor (Listen to Processed Kinect Mic)",
            variable=self.mic_monitor_var,
            bg="#15171B",
            fg="#ffcc66",
            selectcolor="#1A1D23",
            activebackground="#15171B",
            font=("Segoe UI", 8),
        ).pack(anchor="w", pady=2)

        self._add_section_header(parent, "MICROPHONE TOOLS & RECORDING")
        self.aud_rec_btn = self._make_action_btn(
            parent, "🔴 Record Denoised 4-Mic Audio (.WAV)", self._toggle_audio_recording, "#1A1D23", "#ffffff"
        )
        self.aud_rec_btn.pack(fill=tk.X, pady=4)

        self._make_action_btn(
            parent,
            "🪟 Open Windows Sound & Microphone Settings",
            lambda: os.startfile("ms-settings:sound"),
            "#1A1D23",
            "#9AA1AB",
        ).pack(fill=tk.X, pady=4)

        self._make_action_btn(
            parent,
            "📂 Open Audio Recordings Folder",
            lambda: os.startfile(os.path.join(WORKSPACE_DIR, "audio_recordings")),
            "#1A1D23",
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
            if self.voice_responder is not None:
                self.voice_responder.enabled = bool(self.voice_reply_var.get())
                self.voice_responder.voice_name = self.voice_tts_name_var.get()
                self.voice_responder.custom_wake_wav = self.voice_custom_wav_var.get()

        tk.Checkbutton(
            parent,
            text="Enable 4-Mic Hands-Free Voice Commands",
            variable=self.voice_enabled_var,
            command=sync_voice_flags,
            bg="#15171B",
            fg="#4D8DFF",
            selectcolor="#1A1D23",
            activebackground="#15171B",
            font=("Segoe UI", 9, "bold"),
        ).pack(anchor="w")

        chk_row = tk.Frame(parent, bg="#15171B")
        chk_row.pack(fill=tk.X, pady=2)
        tk.Checkbutton(
            chk_row,
            text="Require Wake Word (Prevents False Starts)",
            variable=self.voice_wake_word_var,
            command=sync_voice_flags,
            bg="#15171B",
            fg="#d0d8e8",
            selectcolor="#1A1D23",
            activebackground="#15171B",
            font=("Segoe UI", 8),
        ).pack(side=tk.LEFT)
        tk.Checkbutton(
            chk_row,
            text="Audio Beep",
            variable=self.voice_chime_var,
            command=sync_voice_flags,
            bg="#15171B",
            fg="#d0d8e8",
            selectcolor="#1A1D23",
            activebackground="#15171B",
            font=("Segoe UI", 8),
        ).pack(side=tk.RIGHT)

        wake_row = tk.Frame(parent, bg="#15171B")
        wake_row.pack(fill=tk.X, pady=(2, 4))
        tk.Label(
            wake_row,
            text="Wake Word:",
            bg="#15171B",
            fg="#9AA1AB",
            font=("Segoe UI", 8, "bold"),
        ).pack(side=tk.LEFT, padx=(0, 6))
        wake_combo = ttk.Combobox(
            wake_row,
            textvariable=self.voice_wake_choice_var,
            values=["astro", "computer", "jarvis", "friday", "stark", "custom"],
            state="readonly",
            width=10,
        )
        wake_combo.pack(side=tk.LEFT, padx=(0, 6))
        wake_combo.bind("<<ComboboxSelected>>", sync_voice_flags)

        self.wake_custom_entry = tk.Entry(
            wake_row,
            textvariable=self.voice_custom_wake_var,
            bg="#1A1D23",
            fg="#ffffff",
            insertbackground="#4D8DFF",
            relief=tk.FLAT,
            font=("Segoe UI", 8),
            width=14,
            state=("normal" if self.voice_wake_choice_var.get() == "custom" else "disabled"),
        )
        self.wake_custom_entry.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 4))
        self.wake_custom_entry.bind("<Return>", sync_voice_flags)
        self._make_action_btn(wake_row, "Set", sync_voice_flags, "#1A1D23", "#4D8DFF").pack(side=tk.RIGHT)

        # Voice Reply (TTS & Custom .WAV Wake Clip)
        tts_row = tk.Frame(parent, bg="#15171B")
        tts_row.pack(fill=tk.X, pady=(2, 2))
        tk.Checkbutton(
            tts_row,
            text="Voice Reply:",
            variable=self.voice_reply_var,
            command=sync_voice_flags,
            bg="#15171B",
            fg="#9AA1AB",
            selectcolor="#1A1D23",
            activebackground="#15171B",
            font=("Segoe UI", 8, "bold"),
        ).pack(side=tk.LEFT)
        self.tts_voice_combo = ttk.Combobox(
            tts_row,
            textvariable=self.voice_tts_name_var,
            values=[],
            state="readonly",
            font=("Segoe UI", 8),
        )
        self.tts_voice_combo.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=4)
        self.tts_voice_combo.bind("<<ComboboxSelected>>", sync_voice_flags)
        self._make_action_btn(
            tts_row,
            "🔊 Test",
            lambda: (sync_voice_flags(), self.voice_responder.play_wake_response("Stark Control online and ready.") if self.voice_responder else None),
            "#1A1D23",
            "#4D8DFF",
        ).pack(side=tk.RIGHT)

        wav_row = tk.Frame(parent, bg="#15171B")
        wav_row.pack(fill=tk.X, pady=(0, 4))
        tk.Label(wav_row, text="Custom Wake .WAV:", bg="#15171B", fg="#9AA1AB", font=("Segoe UI", 8)).pack(
            side=tk.LEFT, padx=(0, 4)
        )
        tk.Entry(
            wav_row,
            textvariable=self.voice_custom_wav_var,
            bg="#1A1D23",
            fg="#ffffff",
            insertbackground="#4D8DFF",
            relief=tk.FLAT,
            font=("Segoe UI", 8),
        ).pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 4))
        self._make_action_btn(
            wav_row,
            "...",
            lambda: (
                self.voice_custom_wav_var.set(
                    filedialog.askopenfilename(filetypes=[("WAV Audio", "*.wav")]) or self.voice_custom_wav_var.get()
                ),
                sync_voice_flags(),
            ),
            "#1A1D23",
            "#ffffff",
        ).pack(side=tk.LEFT, padx=(0, 2))
        self._make_action_btn(
            wav_row,
            "✖",
            lambda: (self.voice_custom_wav_var.set(""), sync_voice_flags()),
            "#1A1D23",
            "#ff7675",
        ).pack(side=tk.RIGHT)

        # Live Heard / Executed Status Box
        heard_box = tk.Frame(parent, bg="#1A1D23", padx=8, pady=6, highlightbackground="#4D8DFF", highlightthickness=1)
        heard_box.pack(fill=tk.X, pady=4)
        tk.Label(
            heard_box,
            textvariable=self.voice_last_heard_var,
            font=("Consolas", 8, "bold"),
            fg="#80ffaa",
            bg="#1A1D23",
            anchor="w",
            justify=tk.LEFT,
            wraplength=395,
        ).pack(fill=tk.X)

        # Quick Antigravity Dictation & SolidWorks AI Control GUI Bar
        quick_ai_row = tk.Frame(parent, bg="#15171B")
        quick_ai_row.pack(fill=tk.X, pady=(2, 4))
        self._make_action_btn(
            quick_ai_row,
            "🎙️ Dictate to Antigravity",
            lambda: self.voice_engine.start_antigravity_dictation_mode(16.0) if self.voice_engine else None,
            "#2563EB",
            "#ffffff",
        ).pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 4))
        self._make_action_btn(
            quick_ai_row,
            "🛠️ Open SolidWorks AI GUI",
            launch_solidworks_ai_gui,
            "#4D8DFF",
            "#FFFFFF",
        ).pack(side=tk.RIGHT, fill=tk.X, expand=True, padx=(4, 0))

        self._make_action_btn(
            parent,
            "➕ Create Custom Voice / Gesture Command (Per-App or Global)",
            self._open_custom_command_dialog,
            "#1A1D23",
            "#4D8DFF",
        ).pack(fill=tk.X, pady=(0, 4))

        # Custom Program / App Voice Launcher Section
        self._add_section_header(parent, "ADD CUSTOM PROGRAM VOICE COMMAND")
        add_box = tk.Frame(parent, bg="#1A1D23", padx=8, pady=6, highlightbackground="#2B2F36", highlightthickness=1)
        add_box.pack(fill=tk.X, pady=2)

        r1 = tk.Frame(add_box, bg="#1A1D23")
        r1.pack(fill=tk.X, pady=2)
        tk.Label(r1, text='Say "Open ...":', fg="#c8d2e2", bg="#1A1D23", font=("Segoe UI", 8), width=12, anchor="w").pack(
            side=tk.LEFT
        )
        self.custom_phrase_var = tk.StringVar(value="solid works")
        tk.Entry(r1, textvariable=self.custom_phrase_var, bg="#1A1D23", fg="#ffffff", relief=tk.FLAT).pack(
            side=tk.LEFT, fill=tk.X, expand=True, padx=4
        )

        r2 = tk.Frame(add_box, bg="#1A1D23")
        r2.pack(fill=tk.X, pady=2)
        tk.Label(r2, text="Program/URL:", fg="#c8d2e2", bg="#1A1D23", font=("Segoe UI", 8), width=12, anchor="w").pack(
            side=tk.LEFT
        )
        self.custom_target_var = tk.StringVar(
            value=r"C:\ProgramData\Microsoft\Windows\Start Menu\Programs\SOLIDWORKS 2017\SOLIDWORKS 2017.lnk"
        )
        tk.Entry(r2, textvariable=self.custom_target_var, bg="#1A1D23", fg="#ffffff", relief=tk.FLAT).pack(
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
                    text=f'✔ Added Voice Command: Say "Open {phrase}" -> {disp}', fg="#4D8DFF"
                )

        r3 = tk.Frame(add_box, bg="#1A1D23")
        r3.pack(fill=tk.X, pady=(4, 0))
        self._make_action_btn(r3, "📂 Browse .exe/.lnk", browse_target, "#1A1D23", "#ffffff").pack(side=tk.LEFT)
        self._make_action_btn(r3, "➕ Save Voice App", save_custom_app, "#4D8DFF", "#FFFFFF").pack(side=tk.RIGHT)

        # Scrollable Voice Command Cheat-Sheet
        self._add_section_header(parent, "BUILT-IN VOICE COMMAND CHEAT-SHEET")
        help_frame = tk.Frame(parent, bg="#0B0C0E", highlightbackground="#2B2F36", highlightthickness=1)
        help_frame.pack(fill=tk.BOTH, expand=True, pady=(2, 0))

        scrollbar = tk.Scrollbar(help_frame, orient=tk.VERTICAL)
        help_text = tk.Text(
            help_frame,
            bg="#0B0C0E",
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

        help_text.tag_configure("phrase", foreground="#4D8DFF", font=("Consolas", 8, "bold"))
        help_text.tag_configure("desc", foreground="#9AA1AB", font=("Segoe UI", 8))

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
            bg="#15171B",
            fg="#d0d8e8",
            selectcolor="#1A1D23",
            activebackground="#15171B",
            font=("Segoe UI", 8),
        ).pack(anchor="w", pady=2)

        tk.Checkbutton(
            parent,
            text="Strip ToF Flying Pixels at Depth Discontinuities",
            variable=self.strip_flying_px_var,
            bg="#15171B",
            fg="#d0d8e8",
            selectcolor="#1A1D23",
            activebackground="#15171B",
            font=("Segoe UI", 8),
        ).pack(anchor="w", pady=2)

        self._add_section_header(parent, "HIGH-PRECISION 3D SCANNER (Open3D)")
        self._add_slider(parent, "Max Scan Depth (mm)", self.scan_max_depth_var, 1000, 6000, 100)
        self._add_slider(parent, "Super-Res Stack Frames", self.scan_frames_var, 5, 40, 5)

        self._make_action_btn(
            parent,
            "🧊 Capture Super-Res 3D Point Cloud & Mesh (.PLY / .OBJ)",
            self._trigger_3d_scan,
            "#4D8DFF",
            "#FFFFFF",
        ).pack(fill=tk.X, pady=6)

        self._make_action_btn(
            parent,
            "👁️ Open Last Scan in Interactive 3D Viewer",
            self._view_last_scan,
            "#1A1D23",
            "#ffffff",
        ).pack(fill=tk.X, pady=4)

        self._make_action_btn(
            parent,
            "📂 Open 3D Scans Folder (scans/)",
            lambda: os.startfile(os.path.join(WORKSPACE_DIR, "scans")),
            "#1A1D23",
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
            bg="#15171B",
            fg="#4D8DFF",
            selectcolor="#1A1D23",
            activebackground="#15171B",
            font=("Segoe UI", 9, "bold"),
        ).pack(anchor="w", pady=4)

        tk.Checkbutton(
            parent,
            text="Stream Live 3D OSC Packets (VRChat / Blender / Unreal)",
            variable=self.enable_osc_var,
            bg="#15171B",
            fg="#d0d8e8",
            selectcolor="#1A1D23",
            activebackground="#15171B",
            font=("Segoe UI", 8),
        ).pack(anchor="w", pady=2)

        osc_row = tk.Frame(parent, bg="#15171B")
        osc_row.pack(fill=tk.X, pady=4)
        tk.Label(osc_row, text="OSC Target IP:", fg="#c8d2e2", bg="#15171B", font=("Segoe UI", 8)).pack(side=tk.LEFT)
        tk.Entry(osc_row, textvariable=self.osc_ip_var, width=14, bg="#1A1D23", fg="#ffffff", relief=tk.FLAT).pack(
            side=tk.LEFT, padx=6
        )
        tk.Label(osc_row, text="Port:", fg="#c8d2e2", bg="#15171B", font=("Segoe UI", 8)).pack(side=tk.LEFT)
        tk.Entry(osc_row, textvariable=self.osc_port_var, width=7, bg="#1A1D23", fg="#ffffff", relief=tk.FLAT).pack(
            side=tk.LEFT, padx=6
        )

        self.mocap_info_lbl = tk.Label(
            parent,
            text="Tracked Bodies: 0\nStand 1.2m – 3.5m in front of Kinect for 25-joint tracking.",
            font=("Consolas", 8),
            fg="#80ffaa",
            bg="#1A1D23",
            padx=10,
            pady=8,
            justify=tk.LEFT,
        )
        self.mocap_info_lbl.pack(fill=tk.X, pady=8)

        self.mocap_rec_btn = self._make_action_btn(
            parent, "🔴 Record 3D Motion Capture Session (.JSON)", self._toggle_mocap_recording, "#1A1D23", "#ffffff"
        )
        self.mocap_rec_btn.pack(fill=tk.X, pady=4)

        self._make_action_btn(
            parent,
            "📂 Open Mocap Recordings Folder",
            lambda: os.startfile(os.path.join(WORKSPACE_DIR, "mocap_recordings")),
            "#1A1D23",
            "#c8d2e2",
        ).pack(fill=tk.X, pady=4)

    # =========================================================================
    # VIRTUAL CAMERA & WINDOWS DRIVER SETUP
    # =========================================================================
    def _scan_camera_sources_async(self):
        def worker():
            sources = ["Kinect v2 Native SDK (RGB + Depth + IR)"]
            # Detect Intel RealSense (D400 / L500 / SR300)
            try:
                import pyrealsense2 as rs

                ctx = rs.context()
                for dev in ctx.query_devices():
                    dname = dev.get_info(rs.camera_info.name)
                    serial = dev.get_info(rs.camera_info.serial_number)
                    sources.append(f"Intel RealSense: {dname} ({serial})")
            except Exception:
                pass

            pnp_names: List[str] = []
            try:
                out = subprocess.check_output(
                    [
                        "powershell",
                        "-NoProfile",
                        "-Command",
                        "Get-PnpDevice -Class Camera -Status OK -ErrorAction SilentlyContinue | Select-Object -ExpandProperty FriendlyName",
                    ],
                    text=True,
                    timeout=3,
                )
                pnp_names = [line.strip() for line in out.splitlines() if line.strip()]
            except Exception:
                pass

            for idx in range(8):
                opened = False
                for backend in (cv2.CAP_DSHOW, cv2.CAP_MSMF):
                    cap = None
                    try:
                        cap = cv2.VideoCapture(idx, backend)
                        if cap is not None and cap.isOpened():
                            ok, frm = cap.read()
                            if ok and frm is not None:
                                opened = True
                                break
                    except Exception:
                        pass
                    finally:
                        if cap is not None:
                            try:
                                cap.release()
                            except Exception:
                                pass
                if opened:
                    label = pnp_names[idx] if idx < len(pnp_names) else "USB Camera"
                    sources.append(f"Webcam {idx}: {label}")
            self.camera_sources_list = sources

            def apply_ui():
                if hasattr(self, "camera_source_combo"):
                    self.camera_source_combo["values"] = sources
                if self.camera_source_var.get() not in sources:
                    self.camera_source_var.set(sources[0])
                self.status_bar_lbl.config(
                    text=f"✔ Detected {len(sources)} camera source(s): {', '.join(sources)}",
                    fg="#9AA1AB",
                )

            self.root.after(0, apply_ui)

        threading.Thread(target=worker, daemon=True).start()

    def _request_camera_switch(self):
        self._switch_camera_requested = True
        src = self.camera_source_var.get()
        self.status_bar_lbl.config(text=f"⏳ Switching camera source to: {src}...", fg="#fdcb6e")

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
            RESOURCE_DIR, "drivers", "unitycapture", "UnityCapture-master", "Install", "UnityCaptureFilter64.dll"
        )
        dll32 = os.path.join(
            RESOURCE_DIR, "drivers", "unitycapture", "UnityCapture-master", "Install", "UnityCaptureFilter32.dll"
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
    def _refresh_mic_sources(self):
        items = ["Auto (Kinect -> System Default Mic)"]
        try:
            seen_names = set()
            for idx, dev in enumerate(sd.query_devices()):
                if dev.get("max_input_channels", 0) > 0:
                    name = str(dev.get("name", f"Mic {idx}")).strip()
                    if name in seen_names:
                        continue
                    seen_names.add(name)
                    items.append(f"[{idx}] {name}")
        except Exception:
            pass
        self.mic_sources_list = items
        if hasattr(self, "mic_source_combo"):
            self.mic_source_combo["values"] = items
        if self.mic_source_var.get() not in items:
            self.mic_source_var.set(items[0])

    def _start_audio_engine(self):
        self._refresh_mic_sources()
        if self._audio_in_stream is not None:
            try:
                self._audio_in_stream.stop()
                self._audio_in_stream.close()
            except Exception:
                pass
            self._audio_in_stream = None
        if self._audio_out_stream is not None:
            try:
                self._audio_out_stream.stop()
                self._audio_out_stream.close()
            except Exception:
                pass
            self._audio_out_stream = None

        mic_idx = None
        mic_name = "No Microphone"
        sel = self.mic_source_var.get()
        try:
            devs = sd.query_devices()
            if sel.startswith("[") and "]" in sel:
                cand = int(sel[1 : sel.index("]")])
                if 0 <= cand < len(devs) and devs[cand].get("max_input_channels", 0) > 0:
                    mic_idx = cand
                    mic_name = str(devs[cand].get("name", sel))
            if mic_idx is None:
                for idx, dev in enumerate(devs):
                    name = str(dev.get("name", ""))
                    if dev.get("max_input_channels", 0) > 0 and ("Xbox NUI" in name or "Kinect" in name):
                        mic_idx = idx
                        mic_name = name
                        break
            if mic_idx is None:
                def_in = sd.default.device[0] if isinstance(sd.default.device, (list, tuple)) else sd.default.device
                if def_in is not None and 0 <= int(def_in) < len(devs) and devs[int(def_in)].get("max_input_channels", 0) > 0:
                    mic_idx = int(def_in)
                    mic_name = str(devs[mic_idx].get("name", "Default Mic"))
                else:
                    for idx, dev in enumerate(devs):
                        if dev.get("max_input_channels", 0) > 0:
                            mic_idx = idx
                            mic_name = str(dev.get("name", f"Mic {idx}"))
                            break
        except Exception:
            pass

        if mic_idx is None:
            self.active_mic_name = "No input microphone detected"
            return

        self.active_mic_name = mic_name
        native_sr = 16000
        try:
            dev_info = sd.query_devices(mic_idx)
            dev_sr = int(dev_info.get("default_samplerate", 16000) or 16000)
        except Exception:
            dev_sr = 16000

        # Try 16 kHz directly first (best for Vosk); fall back to device native rate + resample
        chosen_sr = 16000
        for test_sr in (16000, dev_sr, 48000, 44100):
            try:
                sd.check_input_settings(device=mic_idx, channels=1, samplerate=test_sr)
                chosen_sr = int(test_sr)
                break
            except Exception:
                continue

        if chosen_sr != 16000:
            self._sos_hp = butter(4, 80.0, btype="highpass", fs=chosen_sr, output="sos")
        else:
            self._sos_hp = butter(4, 80.0, btype="highpass", fs=16000, output="sos")

        def audio_cb(indata, frames, time_info, status):
            if not self.running:
                return
            try:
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
                    if chosen_sr != 16000 and len(sig) > 1:
                        n_out = max(1, int(round(len(sig) * (16000.0 / chosen_sr))))
                        x_old = np.linspace(0.0, 1.0, len(sig), endpoint=False)
                        x_new = np.linspace(0.0, 1.0, n_out, endpoint=False)
                        sig_16k = np.interp(x_new, x_old, sig).astype(np.float32)
                    else:
                        sig_16k = sig
                    voice_sig = np.tanh(sig_16k * 1.3)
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
            except (RuntimeError, tk.TclError):
                pass

        try:
            self._audio_out_stream = sd.OutputStream(samplerate=chosen_sr, channels=1, blocksize=1024)
            self._audio_out_stream.start()
        except Exception:
            self._audio_out_stream = None

        try:
            self._audio_in_stream = sd.InputStream(
                device=mic_idx,
                channels=1,
                samplerate=chosen_sr,
                blocksize=1024,
                callback=audio_cb,
            )
            self._audio_in_stream.start()
        except Exception:
            self._audio_in_stream = None
            self.active_mic_name = f"Failed to open: {mic_name}"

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
        beam_col = "#4D8DFF" if conf > 0.25 else "#2563EB"
        c.create_line(cx, cy, bx, by, fill=beam_col, width=3)
        c.create_oval(bx - 5, by - 5, bx + 5, by + 5, fill=beam_col, outline="")

        # Level bar at bottom of radar
        norm_lvl = float(np.clip((self.audio_rms_db + 60.0) / 60.0, 0.0, 1.0))
        bar_w = int((w - 30) * norm_lvl)
        c.create_rectangle(15, h - 16, w - 15, h - 6, fill="#1a202c", outline="#2B2F36")
        bar_col = "#00e676" if norm_lvl < 0.75 else ("#ffCA28" if norm_lvl < 0.9 else "#ff5252")
        if bar_w > 0:
            c.create_rectangle(15, h - 16, 15 + bar_w, h - 6, fill=bar_col, outline="")

        self.mic_level_lbl.config(
            text=f"{self.active_mic_name[:34]} | {self.audio_rms_db:5.1f} dBFS | Beam: {deg:+5.1f}° ({conf:.2f})"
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
        init_src = self.camera_source_var.get()
        if init_src.startswith("Webcam "):
            self._switch_camera_requested = True
        else:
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
                self.kinect = None
                self.root.after(
                    0,
                    lambda err=e: self.telemetry_lbl.config(
                        text=f"Kinect offline ({err}) — Select a Webcam", fg="#ffcc66"
                    ),
                )

        fps_t0 = time.perf_counter()
        fps_smooth = 30.0
        ui_tick = 0
        kinect_wait_start = time.perf_counter()
        auto_fell_back = False

        while self.running:
            if self._switch_camera_requested:
                self._switch_camera_requested = False
                if self._webcam_cap is not None:
                    try:
                        self._webcam_cap.release()
                    except Exception:
                        pass
                    self._webcam_cap = None
                if self._rs_pipeline is not None:
                    try:
                        self._rs_pipeline.stop()
                    except Exception:
                        pass
                    self._rs_pipeline = None
                    self._rs_align = None
                    self._rs_intrinsics = None
                src = self.camera_source_var.get()
                if src.startswith("Intel RealSense:"):
                    try:
                        import pyrealsense2 as rs
                        from types import SimpleNamespace

                        pipe = rs.pipeline()
                        cfg = rs.config()
                        if "(" in src and ")" in src:
                            serial = src.rsplit("(", 1)[-1].rstrip(")").strip()
                            if serial:
                                cfg.enable_device(serial)
                        cfg.enable_stream(rs.stream.color, 1280, 720, rs.format.bgr8, 30)
                        cfg.enable_stream(rs.stream.depth, 640, 480, rs.format.z16, 30)
                        profile = pipe.start(cfg)
                        self._rs_depth_scale = profile.get_device().first_depth_sensor().get_depth_scale()
                        self._rs_align = rs.align(rs.stream.color)
                        d_prof = profile.get_stream(rs.stream.depth).as_video_stream_profile()
                        intr = d_prof.get_intrinsics()
                        self._rs_intrinsics = SimpleNamespace(fx=intr.fx, fy=intr.fy, cx=intr.ppx, cy=intr.ppy)
                        self._rs_pipeline = pipe
                        self.root.after(
                            0, lambda s=src: self.status_bar_lbl.config(text=f"✔ Active Camera: {s}", fg="#4D8DFF")
                        )
                    except Exception as e:
                        self._rs_pipeline = None
                        self.root.after(
                            0, lambda err=e: self.status_bar_lbl.config(text=f"RealSense Error: {err}", fg="#ff5252")
                        )
                elif src.startswith("Webcam "):
                    try:
                        cam_idx = int(src.split()[1].rstrip(":"))
                        cap = cv2.VideoCapture(cam_idx, cv2.CAP_DSHOW)
                        if not cap.isOpened():
                            cap = cv2.VideoCapture(cam_idx, cv2.CAP_MSMF)
                        if not cap.isOpened():
                            cap = cv2.VideoCapture(cam_idx)
                        if cap.isOpened():
                            cap.set(cv2.CAP_PROP_FRAME_WIDTH, 1280)
                            cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 720)
                            self._webcam_cap = cap
                            self.root.after(
                                0,
                                lambda s=src: self.status_bar_lbl.config(text=f"✔ Active Camera: {s}", fg="#4D8DFF"),
                            )
                        else:
                            self.root.after(
                                0,
                                lambda s=src: self.status_bar_lbl.config(
                                    text=f"⚠ Could not open {s}", fg="#ff5252"
                                ),
                            )
                    except Exception as e:
                        self.root.after(0, lambda err=e: self.status_bar_lbl.config(text=f"Camera Error: {err}", fg="#ff5252"))
                else:
                    kinect_wait_start = time.perf_counter()
                    if self.kinect is None:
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
                            self.kinect = None
                            self.root.after(
                                0, lambda err=e: self.telemetry_lbl.config(text=f"Kinect offline: {err}", fg="#ffcc66")
                            )
                    self.root.after(
                        0,
                        lambda: self.status_bar_lbl.config(
                            text="✔ Active Camera: Kinect v2 Native SDK (RGB + Depth + IR)", fg="#4D8DFF"
                        ),
                    )

            unmirror = bool(self.unmirror_var.get())
            upside_down = bool(self.upside_down_var.get())
            eff_flip_h = unmirror ^ upside_down

            if self._rs_pipeline is not None:
                try:
                    frames = self._rs_pipeline.wait_for_frames(timeout_ms=1500)
                    aligned = self._rs_align.process(frames) if self._rs_align else frames
                    cf = aligned.get_color_frame()
                    df = aligned.get_depth_frame()
                    if not cf or not df:
                        time.sleep(0.01)
                        continue
                    color_raw = np.asanyarray(cf.get_data())
                    depth_raw = (
                        np.asanyarray(df.get_data()).astype(np.float32) * (self._rs_depth_scale * 1000.0)
                    ).astype(np.uint16)
                    color = cv2.resize(color_raw, (1920, 1080), interpolation=cv2.INTER_LINEAR)
                    depth = cv2.resize(depth_raw, (512, 424), interpolation=cv2.INTER_NEAREST)
                    if eff_flip_h:
                        color = cv2.flip(color, 1)
                        depth = cv2.flip(depth, 1)
                    if upside_down:
                        color = cv2.flip(color, 0)
                        depth = cv2.flip(depth, 0)
                    ir = None
                    body_idx = None
                    bodies, floor_plane = [], None
                    if self._scan_request is not None and self._rs_intrinsics is not None:
                        req = self._scan_request
                        if (depth > 0).sum() > 1500:
                            req["stack"].append(depth.copy())
                            req["color"] = color.copy()
                        done_count = len(req["stack"])
                        if done_count >= req["n_frames"] or (time.perf_counter() - req["t0"]) > 12.0:
                            self._scan_request = None
                            self._run_3d_scan_worker(req, self._rs_intrinsics)
                except Exception:
                    time.sleep(0.02)
                    continue
            elif self._webcam_cap is not None:
                ok, frame_cam = self._webcam_cap.read()
                if not ok or frame_cam is None:
                    time.sleep(0.01)
                    continue
                color = cv2.resize(frame_cam, (1920, 1080), interpolation=cv2.INTER_LINEAR)
                if eff_flip_h:
                    color = cv2.flip(color, 1)
                if upside_down:
                    color = cv2.flip(color, 0)
                depth = None
                ir = None
                body_idx = None
                bodies, floor_plane = [], None
            elif self.kinect is not None:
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
                    time.sleep(0.01)
                    continue

                # Thread-safe 3D scan frame collection right on the COM-owning sensor thread
                if self._scan_request is not None:
                    req = self._scan_request
                    if (depth > 0).sum() > 1500:
                        req["stack"].append(depth.copy())
                        req["color"] = color.copy()
                    done_count = len(req["stack"])
                    if done_count >= req["n_frames"] or (time.perf_counter() - req["t0"]) > 12.0:
                        self._scan_request = None
                        self._run_3d_scan_worker(req, self.kinect.intrinsics)
                    elif done_count % 3 == 0:
                        self.root.after(
                            0,
                            lambda d=done_count, n=req["n_frames"]: self.scan_btn.config(
                                text=f"⏳ Scanning {d}/{n}..."
                            ),
                        )
            else:
                if not auto_fell_back:
                    webcams = [s for s in self.camera_sources_list if s.startswith("Webcam ")]
                    if webcams:
                        auto_fell_back = True
                        self.root.after(0, lambda w=webcams[0]: self.camera_source_var.set(w))
                        self._switch_camera_requested = True
                time.sleep(0.05)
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

            elif mode.startswith("Thermal ToF") and depth is not None:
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

                if mode.startswith("Portrait Bokeh") and depth is not None:
                    alpha = self._compute_depth_alpha_720(depth, body_idx)
                    ksize = int(self.bokeh_blur_var.get()) | 1
                    bg_blur = cv2.GaussianBlur(rgb_720, (ksize, ksize), 0)
                    out_720 = (rgb_720.astype(np.float32) * alpha + bg_blur.astype(np.float32) * (1.0 - alpha)).astype(
                        np.uint8
                    )
                    proc_1080 = cv2.resize(out_720, (1920, 1080))

                elif mode.startswith("Hardware Green Screen") and depth is not None:
                    alpha = self._compute_depth_alpha_720(depth, body_idx)
                    green_bg = np.full_like(rgb_720, (0, 215, 0))
                    out_720 = (rgb_720.astype(np.float32) * alpha + green_bg.astype(np.float32) * (1.0 - alpha)).astype(
                        np.uint8
                    )
                    proc_1080 = cv2.resize(out_720, (1920, 1080))

                elif mode.startswith("Dark Studio Backdrop") and depth is not None:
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
                try:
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
                except Exception as hm_err:
                    print(f"[HandMouse] frame error: {hm_err}")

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

            # Convert preview_frame to Tkinter PhotoImage resized to fit cached canvas size (thread-safe!)
            cw, ch = self._canvas_size
            scale = min(cw / 1280.0, ch / 720.0)
            disp_w = max(160, int(1280 * scale))
            disp_h = max(90, int(720 * scale))
            disp_rgb = cv2.cvtColor(cv2.resize(preview_frame, (disp_w, disp_h)), cv2.COLOR_BGR2RGB)
            pil_img = Image.fromarray(disp_rgb)

            ui_tick += 1
            try:
                self.root.after(0, self._update_video_ui, pil_img, cw, ch, fps_smooth, bodies, ui_tick)
            except (RuntimeError, tk.TclError):
                break

        if self.kinect is not None:
            self.kinect.close()

    def _update_video_ui(self, pil_img: Image.Image, cw: int, ch: int, fps: float, bodies: List, ui_tick: int):
        if not self.running:
            return
        tk_img = ImageTk.PhotoImage(image=pil_img)
        iw, ih = pil_img.size
        ix0 = (cw - iw) // 2
        iy0 = (ch - ih) // 2
        self._disp_rect = (ix0, iy0, max(1, iw), max(1, ih))
        if self._canvas_img_id is None:
            self._canvas_img_id = self.video_canvas.create_image(cw // 2, ch // 2, image=tk_img, anchor=tk.CENTER)
        else:
            self.video_canvas.coords(self._canvas_img_id, cw // 2, ch // 2)
            self.video_canvas.itemconfig(self._canvas_img_id, image=tk_img)
        self.video_canvas.image = tk_img

        if ui_tick % 3 == 0:
            self._update_radar_ui()
            if self.micro_mode:
                self._update_micro_hud()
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
            if self._rs_pipeline is not None:
                self.telemetry_lbl.config(
                    text=f"{self.camera_source_var.get()[:32]} • {fps:.1f} FPS • Mic {self.audio_rms_db:.0f} dB",
                    fg="#9AA1AB",
                )
            elif self._webcam_cap is not None:
                self.telemetry_lbl.config(
                    text=f"{self.camera_source_var.get()[:32]} • {fps:.1f} FPS • Mic {self.audio_rms_db:.0f} dB",
                    fg="#9AA1AB",
                )
            elif self.kinect is not None:
                intr = self.kinect.intrinsics
                self.telemetry_lbl.config(
                    text=f"Kinect v2 ONLINE (fx={intr.fx:.1f}, fy={intr.fy:.1f}) • {fps:.1f} FPS • Mic {self.audio_rms_db:.0f} dB",
                    fg="#9AA1AB",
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
        self.status_bar_lbl.config(text=f"✔ Saved 1080p Snapshot: {path}", fg="#4D8DFF")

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
            self.vid_btn.config(text="🎥 Record Video", bg="#1A1D23")
            self.status_bar_lbl.config(text=f"✔ Saved Video Recording: {self.video_path}", fg="#4D8DFF")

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
            self.aud_rec_btn.config(text="🔴 Record Denoised 4-Mic Audio (.WAV)", bg="#1A1D23")
            self.status_bar_lbl.config(text=f"✔ Saved Denoised 4-Mic WAV: {wav_path}", fg="#4D8DFF")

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
            self.mocap_rec_btn.config(text="🔴 Record 3D Motion Capture Session (.JSON)", bg="#1A1D23")
            self.status_bar_lbl.config(text=f"✔ Saved {len(self.mocap_frames)} 3D Mocap Frames: {out_path}", fg="#4D8DFF")

    def _open_scan_options_dialog(self):
        if self.scanning_busy:
            messagebox.showinfo("3D Scan Busy", "A 3D scan is already in progress.")
            return

        dlg = tk.Toplevel(self.root)
        dlg.title("3D Scan Options — Stark Control Software")
        dlg.configure(bg="#15171B")
        dlg.geometry("430x340")
        dlg.transient(self.root)
        dlg.grab_set()

        tk.Label(
            dlg,
            text="3D SCAN OPTIONS (TEMPORAL SUPER-RESOLUTION)",
            bg="#15171B",
            fg="#4D8DFF",
            font=("Segoe UI", 10, "bold"),
        ).pack(anchor="w", padx=16, pady=(12, 8))

        frames_var = tk.IntVar(value=max(1, int(self.scan_frames_var.get())))
        min_d_var = tk.IntVar(value=int(self.scan_min_depth_var.get()))
        max_d_var = tk.IntVar(value=int(self.scan_max_depth_var.get()))
        tag_var = tk.StringVar(value=self.scan_tag_var.get() or "studio_scan")
        auto_view_var = tk.BooleanVar(value=bool(self.scan_auto_view_var.get()))

        form = tk.Frame(dlg, bg="#15171B")
        form.pack(fill=tk.BOTH, expand=True, padx=16, pady=4)

        # Frames row: Spinbox + quick presets + Slider
        f_row = tk.Frame(form, bg="#15171B")
        f_row.pack(fill=tk.X, pady=(2, 4))
        tk.Label(f_row, text="Frames to Capture:", bg="#15171B", fg="#e6edf6", font=("Segoe UI", 9, "bold")).pack(
            side=tk.LEFT
        )
        tk.Spinbox(
            f_row,
            from_=1,
            to=120,
            textvariable=frames_var,
            width=6,
            bg="#1A1D23",
            fg="#4D8DFF",
            buttonbackground="#1A1D23",
            relief=tk.FLAT,
            font=("Consolas", 10, "bold"),
        ).pack(side=tk.RIGHT)

        tk.Scale(
            form,
            from_=1,
            to=120,
            orient=tk.HORIZONTAL,
            variable=frames_var,
            bg="#15171B",
            fg="#9AA1AB",
            troughcolor="#1A1D23",
            highlightthickness=0,
            showvalue=False,
        ).pack(fill=tk.X, pady=(0, 4))

        preset_row = tk.Frame(form, bg="#15171B")
        preset_row.pack(fill=tk.X, pady=(0, 8))
        tk.Label(preset_row, text="Quick Presets:", bg="#15171B", fg="#9AA1AB", font=("Segoe UI", 8)).pack(
            side=tk.LEFT, padx=(0, 6)
        )
        for n in (5, 10, 20, 40, 60, 100):
            tk.Button(
                preset_row,
                text=str(n),
                command=lambda val=n: frames_var.set(val),
                bg="#1A1D23",
                fg="#d0d8e8",
                relief=tk.FLAT,
                font=("Segoe UI", 8, "bold"),
                padx=7,
                pady=2,
                cursor="hand2",
            ).pack(side=tk.LEFT, padx=2)

        # Min / Max depth row
        d_row = tk.Frame(form, bg="#15171B")
        d_row.pack(fill=tk.X, pady=4)
        tk.Label(d_row, text="Min Depth (mm):", bg="#15171B", fg="#9AA1AB", font=("Segoe UI", 8, "bold")).pack(
            side=tk.LEFT
        )
        tk.Spinbox(
            d_row,
            from_=300,
            to=3000,
            increment=50,
            textvariable=min_d_var,
            width=7,
            bg="#1A1D23",
            fg="#ffffff",
            buttonbackground="#1A1D23",
            relief=tk.FLAT,
            font=("Consolas", 9),
        ).pack(side=tk.LEFT, padx=(6, 16))
        tk.Label(d_row, text="Max Depth (mm):", bg="#15171B", fg="#9AA1AB", font=("Segoe UI", 8, "bold")).pack(
            side=tk.LEFT
        )
        tk.Spinbox(
            d_row,
            from_=800,
            to=8000,
            increment=100,
            textvariable=max_d_var,
            width=7,
            bg="#1A1D23",
            fg="#ffffff",
            buttonbackground="#1A1D23",
            relief=tk.FLAT,
            font=("Consolas", 9),
        ).pack(side=tk.LEFT, padx=(6, 0))

        # File tag row
        t_row = tk.Frame(form, bg="#15171B")
        t_row.pack(fill=tk.X, pady=6)
        tk.Label(t_row, text="Scan Name / Tag:", bg="#15171B", fg="#9AA1AB", font=("Segoe UI", 8, "bold")).pack(
            side=tk.LEFT, padx=(0, 8)
        )
        tk.Entry(
            t_row,
            textvariable=tag_var,
            bg="#1A1D23",
            fg="#ffffff",
            insertbackground="#4D8DFF",
            relief=tk.FLAT,
            font=("Segoe UI", 9),
        ).pack(side=tk.LEFT, fill=tk.X, expand=True)

        tk.Checkbutton(
            form,
            text="Open 3D Viewer automatically when scan completes",
            variable=auto_view_var,
            bg="#15171B",
            fg="#d0d8e8",
            selectcolor="#1A1D23",
            activebackground="#15171B",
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

        btn_row = tk.Frame(dlg, bg="#15171B")
        btn_row.pack(fill=tk.X, padx=16, pady=(4, 12))
        self._make_action_btn(btn_row, "🧊 Start 3D Scan", start_scan_now, "#2563EB", "#ffffff").pack(
            side=tk.RIGHT, padx=(6, 0)
        )
        self._make_action_btn(btn_row, "Cancel", dlg.destroy, "#1A1D23", "#ffffff").pack(side=tk.RIGHT)

    def _trigger_3d_scan(self):
        if self.scanning_busy:
            return
        if (self.kinect is None and self._rs_pipeline is None) or self._webcam_cap is not None:
            self.status_bar_lbl.config(
                text="⚠ 3D Scan requires Kinect v2 or Intel RealSense depth sensor.",
                fg="#ffcc66",
            )
            return
        n_frames = max(1, int(self.scan_frames_var.get()))
        min_d = int(self.scan_min_depth_var.get())
        max_d = int(self.scan_max_depth_var.get())
        tag = self.scan_tag_var.get().strip() or "studio_scan"
        auto_view = bool(self.scan_auto_view_var.get())

        self.scanning_busy = True
        self.scan_btn.config(text=f"⏳ Scanning 0/{n_frames}...", bg="#fdcb6e", fg="#000000")
        self.status_bar_lbl.config(
            text=f"⏳ Capturing {n_frames}-Frame Temporal Super-Resolution 3D Scan...", fg="#fdcb6e"
        )
        self._scan_request = {
            "n_frames": n_frames,
            "min_d": min_d,
            "max_d": max_d,
            "tag": tag,
            "auto_view": auto_view,
            "stack": [],
            "color": None,
            "t0": time.perf_counter(),
        }

    def _run_3d_scan_worker(self, req: Dict[str, Any], intrinsics):
        self.root.after(0, lambda: self.scan_btn.config(text="⏳ Building 3D Mesh..."))

        def worker():
            try:
                from scanner_3d_tsdf import Kinect3DScanner

                scanner = Kinect3DScanner(
                    output_dir=os.path.join(WORKSPACE_DIR, "scans"),
                    min_depth_mm=req["min_d"],
                    max_depth_mm=req["max_d"],
                )
                pcd_path, mesh_path, pcd, mesh = scanner.process_depth_stack(
                    req["stack"], req["color"], intrinsics, tag=req["tag"]
                )
                self.last_scan_pcd = pcd
                msg = f"✔ 3D Scan Saved ({len(pcd.points)} pts): {os.path.basename(pcd_path)}"
                self.root.after(0, lambda: self.status_bar_lbl.config(text=msg, fg="#4D8DFF"))
                if req["auto_view"]:
                    self.root.after(0, self._view_last_scan)
            except Exception as e:
                self.root.after(0, lambda err=e: self.status_bar_lbl.config(text=f"Scan Error: {err}", fg="#ff5252"))
            finally:
                self.scanning_busy = False
                self.root.after(
                    0,
                    lambda: self.scan_btn.config(
                        text=f"🧊 {int(self.scan_frames_var.get())}-Frame 3D Scan (.PLY)",
                        bg="#2563EB",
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
                self.hm_btn.config(text="🖐️ Hand Mouse: ON", bg="#4D8DFF", fg="#FFFFFF")
            else:
                self.hm_btn.config(text="🖐️ Hand Mouse: OFF", bg="#1A1D23", fg="#ffcc66")

    def _enter_micro_gui(self):
        if self.micro_win is not None and self.micro_win.winfo_exists():
            self.micro_mode = True
            self.root.withdraw()
            self._position_micro_gui()
            self.micro_win.deiconify()
            return

        win = tk.Toplevel(self.root)
        win.title("Astro Micro HUD")
        win.overrideredirect(True)
        win.attributes("-topmost", True)
        try:
            win.attributes("-alpha", 0.94)
        except Exception:
            pass
        win.configure(bg="#0B0C0E", highlightbackground="#4D8DFF", highlightthickness=1)
        self.micro_win = win

        hdr = tk.Frame(win, bg="#15171B", height=28)
        hdr.pack(fill=tk.X)
        hdr.pack_propagate(False)

        AstroBotCanvas(
            hdr,
            width=32,
            height=22,
            bg="#15171B",
            bob_px=1.2,
            is_active_fn=lambda: time.perf_counter() < self.voice_toast_until,
            on_click=self._show_astro_help,
        ).pack(side=tk.LEFT, padx=(4, 2), pady=2)

        title_lbl = tk.Label(
            hdr,
            text="ASTRO™ MICRO",
            bg="#15171B",
            fg="#4D8DFF",
            font=("Segoe UI", 8, "bold"),
            cursor="fleur",
        )
        title_lbl.pack(side=tk.LEFT, padx=4)

        tk.Button(
            hdr,
            text="⛶ Full",
            command=self._exit_micro_gui,
            bg="#4D8DFF",
            fg="#FFFFFF",
            relief=tk.FLAT,
            font=("Segoe UI", 7, "bold"),
            padx=6,
            pady=1,
            cursor="hand2",
        ).pack(side=tk.RIGHT, padx=4, pady=3)

        for tag, corner_name in (("⌟", "Bottom-Right"), ("⌞", "Bottom-Left"), ("⌝", "Top-Right"), ("⌜", "Top-Left")):
            tk.Button(
                hdr,
                text=tag,
                command=lambda cn=corner_name: (self.micro_corner_var.set(cn), self._position_micro_gui()),
                bg="#232a3b",
                fg="#9AA1AB",
                relief=tk.FLAT,
                font=("Segoe UI", 7, "bold"),
                padx=4,
                pady=0,
                cursor="hand2",
            ).pack(side=tk.RIGHT, padx=1, pady=3)

        c = tk.Canvas(win, width=252, height=78, bg="#0B0C0E", highlightthickness=1, highlightbackground="#263044")
        c.pack(padx=8, pady=(6, 4))
        self.micro_canvas = c

        cmd_lbl = tk.Label(
            win,
            textvariable=self.micro_cmd_var,
            bg="#0B0C0E",
            fg="#ffffff",
            font=("Segoe UI", 8, "bold"),
            anchor="w",
            width=36,
        )
        cmd_lbl.pack(fill=tk.X, padx=8)

        app_lbl = tk.Label(
            win,
            textvariable=self.micro_app_var,
            bg="#0B0C0E",
            fg="#9AA1AB",
            font=("Consolas", 7),
            anchor="w",
            width=38,
        )
        app_lbl.pack(fill=tk.X, padx=8, pady=(0, 6))

        def start_drag(e):
            self._micro_drag_offset = (e.x_root - win.winfo_x(), e.y_root - win.winfo_y())

        def do_drag(e):
            if self._micro_drag_offset is None:
                return
            nx = e.x_root - self._micro_drag_offset[0]
            ny = e.y_root - self._micro_drag_offset[1]
            win.geometry(f"+{nx}+{ny}")
            self.micro_custom_pos = (nx, ny)
            self.micro_corner_var.set("Custom")

        def end_drag(_e):
            self._micro_drag_offset = None

        for w_drag in (win, hdr, title_lbl, c, cmd_lbl, app_lbl):
            w_drag.bind("<ButtonPress-1>", start_drag)
            w_drag.bind("<B1-Motion>", do_drag)
            w_drag.bind("<ButtonRelease-1>", end_drag)
            w_drag.bind("<Double-Button-1>", lambda _e: self._exit_micro_gui())

        self.micro_mode = True
        self._position_micro_gui()
        self.root.withdraw()
        self._update_micro_hud()

    def _position_micro_gui(self):
        if self.micro_win is None or not self.micro_win.winfo_exists():
            return
        w_hud, h_hud = 270, 154
        margin = 18
        sw = self.root.winfo_screenwidth()
        sh = self.root.winfo_screenheight()
        corner = self.micro_corner_var.get()
        if corner == "Custom" and self.micro_custom_pos is not None:
            x, y = self.micro_custom_pos
        elif corner == "Top-Left":
            x, y = margin, margin
        elif corner == "Bottom-Left":
            x, y = margin, sh - h_hud - 56
        elif corner == "Bottom-Right":
            x, y = sw - w_hud - margin, sh - h_hud - 56
        else:  # Top-Right default
            x, y = sw - w_hud - margin, margin
        self.micro_win.geometry(f"{w_hud}x{h_hud}+{int(x)}+{int(y)}")

    def _exit_micro_gui(self):
        self.micro_mode = False
        if self.micro_win is not None and self.micro_win.winfo_exists():
            self.micro_win.withdraw()
        self.root.deiconify()
        self.root.lift()

    def _update_micro_hud(self):
        if self.micro_canvas is None or not self.micro_win or not self.micro_win.winfo_exists():
            return
        c = self.micro_canvas
        c.delete("all")
        cw, ch = 252, 78

        if self.hm_engine is not None:
            x0, x1 = self.hm_engine.region_x
            y0, y1 = self.hm_engine.region_y
            m_txt = self.hm_engine.current_mode or ""
            is_paused = (not self.hm_engine.active) or ("PAUSED" in m_txt) or ("paused" in m_txt)
            box_hex = "#ff8c00" if is_paused else "#3399ff"
            c.create_rectangle(
                int(x0 * cw),
                int(y0 * ch),
                int(x1 * cw),
                int(y1 * ch),
                outline=box_hex,
                width=2,
            )

            hands = getattr(self.hm_engine, "hud_hands", [])
            if len(hands) == 2:
                hx0, hy0 = int(hands[0][0] * cw), int(hands[0][1] * ch)
                hx1, hy1 = int(hands[1][0] * cw), int(hands[1][1] * ch)
                c.create_line(hx0, hy0, hx1, hy1, fill="#334455", dash=(2, 2))

            for nx, ny, role, pinching in hands:
                px, py = int(nx * cw), int(ny * ch)
                r = 6 if role == "mouse" else 5
                fill = "#ff5252" if pinching else ("#4D8DFF" if role == "mouse" else "#ffcc66")
                c.create_oval(px - r, py - r, px + r, py + r, fill=fill, outline="#ffffff", width=1)
                tag = "M" if role == "mouse" else "C"
                c.create_text(px + 10, py - 8, text=tag, fill=fill, font=("Consolas", 7, "bold"))

            if not hands:
                msg = "Hand Mouse OFF" if not self.hm_engine.active else "Show 1 or 2 hands..."
                c.create_text(cw // 2, ch // 2, text=msg, fill="#6c7a93", font=("Segoe UI", 8))

            cmd_txt = self.hm_engine.current_mode or "Idle"
            if time.perf_counter() < self.voice_toast_until and self.voice_toast_text:
                cmd_txt = self.voice_toast_text
            self.micro_cmd_var.set(f"Cmd: {cmd_txt[:34]}")
            pres = " [PRESENTING]" if self.hm_engine.presenting else ""
            self.micro_app_var.set(f"App: {self.hm_engine.current_app}{pres} | {len(hands)} hand(s)")

    def _apply_hm_box_vars(self, save: bool = True):
        if self.hm_engine is None:
            return
        rx, ry = self.hm_engine.set_control_region(
            cx=float(self.hm_box_cx_var.get()) / 100.0,
            cy=float(self.hm_box_cy_var.get()) / 100.0,
            width=float(self.hm_box_w_var.get()) / 100.0,
            height=float(self.hm_box_h_var.get()) / 100.0,
            save=save,
        )
        self.hm_box_cx_var.set(round(((rx[0] + rx[1]) * 0.5) * 100.0, 1))
        self.hm_box_cy_var.set(round(((ry[0] + ry[1]) * 0.5) * 100.0, 1))
        self.hm_box_w_var.set(round((rx[1] - rx[0]) * 100.0, 1))
        self.hm_box_h_var.set(round((ry[1] - ry[0]) * 100.0, 1))

    def _show_astro_help(self, topic: Optional[str] = None):
        if topic is None and hasattr(self, "notebook"):
            try:
                topic = self.notebook.tab(self.notebook.select(), "text")
            except Exception:
                topic = "General"
        topic = str(topic or "General")

        guides = {
            "Camera": (
                "Camera & Sensor Guide",
                "• Select Kinect v2, Intel RealSense, or any USB webcam under CAMERA SOURCE.\n"
                "• Click 🔄 Scan after plugging in a USB camera, or 🔌 Reconnect to switch.\n"
                "• Use Upside-Down Mount (180°) if your sensor is mounted inverted.\n"
                "• Expand Advanced Settings to enable/register the Virtual Webcam Driver.",
            ),
            "Hand Mouse": (
                "Hand Mouse & Gesture Guide",
                "• 1 hand controls cursor + pinch clicks; 2 hands activate Pro mode (Right = Mouse, Left = Commands).\n"
                "• Hold Both Fists for 1s (or say 'Astro pause' / 'Astro resume') to pause or unpause.\n"
                "• Box turns Blue when active and Orange when paused.\n"
                "• Drag the box on the video preview or use X%/Y%/W%/H% sliders, then check 🔒 Lock Box.\n"
                "• Use 🔹 Micro GUI for a compact corner HUD.",
            ),
            "Mic": (
                "Microphone & Audio Guide",
                "• Pick any Kinect array, USB mic, or headset in MICROPHONE INPUT.\n"
                "• Adjust Mic Gain Boost and Noise Gate for clear far-field voice detection.\n"
                "• 80 Hz High-Pass strips fan/AC hum automatically.",
            ),
            "Voice": (
                "Astro™ Voice Assistant Guide",
                "• Say 'Hey Astro' when the app is closed to launch Astro™ 24/7.\n"
                "• Say 'Astro <command>' (e.g., 'Astro open solidworks', 'Astro save', 'Astro close cursor').\n"
                "• Say 'Goodbye Astro' to save settings and close.\n"
                "• Pick a Windows voice or custom .WAV clip under Voice Reply, or click ➕ New Voice Command.",
            ),
            "3D": (
                "3D Scanner Guide",
                "• Click the 3D Scan button to choose frame count (1–120), min/max depth, and name tag.\n"
                "• Supports Kinect v2 ToF depth and Intel RealSense aligned depth.\n"
                "• Exports .PLY point clouds and .OBJ/.PLY meshes to scans/.",
            ),
            "Mocap": (
                "3D Motion Capture & OSC Guide",
                "• Stand 1.2m–3.5m in front of the Kinect for 25-joint skeletal tracking.\n"
                "• Stream live smoothed joints over OSC (UDP) or record .JSON sessions.",
            ),
        }

        title_txt, body_txt = next(
            (v for k, v in guides.items() if k.lower() in topic.lower()),
            (
                "Astro™ Workstation Help",
                "• Say 'Hey Astro' to wake Astro™ from the desktop or issue commands.\n"
                "• Use Hand Mouse for touchless cursor, pinch clicks, and app-aware gestures.\n"
                "• Click Astro™ anytime on any screen for tips on that section.",
            ),
        )

        dlg = tk.Toplevel(self.root)
        dlg.title(f"Ask Astro™ — {title_txt}")
        dlg.configure(bg="#0B0C0E")
        dlg.geometry("500x360")
        dlg.transient(self.root)
        dlg.attributes("-topmost", True)

        card = tk.Frame(dlg, bg="#15171B", highlightbackground="#2B2F36", highlightthickness=1, padx=18, pady=14)
        card.pack(fill=tk.BOTH, expand=True, padx=10, pady=10)

        hdr = tk.Frame(card, bg="#15171B")
        hdr.pack(fill=tk.X, pady=(0, 8))
        AstroBotCanvas(hdr, width=112, height=76, bg="#15171B", bob_px=3.0).pack(side=tk.LEFT, padx=(0, 12))
        tbox = tk.Frame(hdr, bg="#15171B")
        tbox.pack(side=tk.LEFT, fill=tk.X, expand=True)
        tk.Label(tbox, text="ASTRO™ HELP BOT", font=("Consolas", 8, "bold"), fg="#4D8DFF", bg="#15171B").pack(anchor="w")
        tk.Label(tbox, text=title_txt, font=("Segoe UI", 12, "bold"), fg="#FFFFFF", bg="#15171B").pack(anchor="w")

        txt_box = tk.Frame(card, bg="#1A1D23", highlightbackground="#2B2F36", highlightthickness=1, padx=12, pady=10)
        txt_box.pack(fill=tk.BOTH, expand=True, pady=(0, 10))
        tk.Label(
            txt_box,
            text=body_txt,
            justify=tk.LEFT,
            wraplength=420,
            fg="#ECEEF0",
            bg="#1A1D23",
            font=("Segoe UI", 9),
        ).pack(anchor="nw")

        btn_row = tk.Frame(card, bg="#15171B")
        btn_row.pack(fill=tk.X)
        self._make_action_btn(
            btn_row,
            "🔊 Read Aloud",
            lambda: self.voice_responder.speak(body_txt.replace("•", "")) if self.voice_responder else None,
            "#1A1D23",
            "#4D8DFF",
        ).pack(side=tk.LEFT)
        self._make_action_btn(btn_row, "Got It", dlg.destroy, "#4D8DFF", "#FFFFFF").pack(side=tk.RIGHT)

    def _run_astro_action(self, act: Dict[str, Any]):
        atype = str(act.get("type", "")).lower()
        if atype == "open_url":
            url = str(act.get("url", "")).strip()
            if url:
                play_robot_sfx("open")
                self.root.after(0, lambda u=url: webbrowser.open(u))
        elif atype == "open_app":
            target = str(act.get("target", "")).strip()
            if target and self.voice_engine is not None:
                play_robot_sfx("open")
                self.root.after(0, lambda t=target: self.voice_engine.app_launcher.resolve_and_launch(t))
        elif atype == "set_reminder":
            secs = max(1, int(act.get("seconds", 60)))
            msg = str(act.get("message", "Reminder from Astro™"))
            def _fire():
                if self.voice_responder is not None:
                    self.voice_responder.speak(f"Reminder: {msg}")
                messagebox.showinfo("Astro™ Reminder", msg, parent=self.root)
            self.root.after(secs * 1000, _fire)
        elif atype == "ws_command":
            cmd = str(act.get("action", "")).lower()
            def _exec():
                if cmd == "hand_mouse_on" and self.hm_engine:
                    self.hm_engine.set_active(True)
                elif cmd == "hand_mouse_off" and self.hm_engine:
                    self.hm_engine.set_active(False)
                elif cmd == "take_snapshot":
                    self._take_snapshot()
                elif cmd == "start_3d_scan":
                    self._start_3d_scan()
                elif cmd.startswith("switch_tab_") and hasattr(self, "notebook"):
                    key = cmd.replace("switch_tab_", "")
                    for idx in range(self.notebook.index("end")):
                        if key in self.notebook.tab(idx, "text").lower():
                            self.notebook.select(idx)
                            break
            self.root.after(0, _exec)

    def _open_astro_assistant(self):
        if self._astro_dlg is not None:
            try:
                if self._astro_dlg.winfo_exists():
                    self._astro_dlg.lift()
                    self._astro_dlg.focus_force()
                    return
            except Exception:
                pass

        dlg = tk.Toplevel(self.root)
        self._astro_dlg = dlg
        dlg.title("Astro™ — Digital Assistant & ElevenLabs Voice")
        dlg.configure(bg="#0B0C0E")
        dlg.geometry("760x660")
        dlg.transient(self.root)
        ico_path = os.path.join(RESOURCE_DIR, "assets", "astro-bot.ico")
        if os.path.exists(ico_path):
            try:
                dlg.iconbitmap(ico_path)
            except Exception:
                pass

        cfg = load_assistant_settings()
        outer = tk.Frame(dlg, bg="#15171B", highlightbackground="#2B2F36", highlightthickness=1, padx=14, pady=12)
        outer.pack(fill=tk.BOTH, expand=True, padx=10, pady=10)

        # Header with live AstroBotCanvas
        hdr = tk.Frame(outer, bg="#15171B")
        hdr.pack(fill=tk.X, pady=(0, 8))
        bot = AstroBotCanvas(
            hdr,
            width=120,
            height=78,
            bg="#15171B",
            bob_px=3.0,
            is_active_fn=lambda: self.astro_speaking or self.astro_thinking,
        )
        bot.pack(side=tk.LEFT, padx=(0, 12))
        hdr_info = tk.Frame(hdr, bg="#15171B")
        hdr_info.pack(side=tk.LEFT, fill=tk.X, expand=True)
        tk.Label(hdr_info, text="ASTRO™ DIGITAL ASSISTANT", font=("Segoe UI", 13, "bold"), fg="#FFFFFF", bg="#15171B").pack(anchor="w")
        status_var = tk.StringVar(value=f"Brain: {cfg.get('llm_provider','gemini').upper()}  |  Voice: {'ElevenLabs' if cfg.get('use_elevenlabs') and cfg.get('elevenlabs_voice_id') else 'Windows SAPI5'}")
        tk.Label(hdr_info, textvariable=status_var, font=("Consolas", 8, "bold"), fg="#4D8DFF", bg="#15171B").pack(anchor="w", pady=(2, 0))
        self._make_action_btn(hdr, "❓ Page Guide", self._show_astro_help, "#1A1D23", "#9AA1AB").pack(side=tk.RIGHT, padx=4)

        nb = ttk.Notebook(outer)
        nb.pack(fill=tk.BOTH, expand=True)

        # ---- Tab 1: Chat & Voice Conversation ----
        chat_tab = tk.Frame(nb, bg="#15171B", padx=10, pady=10)
        nb.add(chat_tab, text="💬 Assistant Chat")

        log = tk.Text(
            chat_tab,
            bg="#0B0C0E",
            fg="#ECEEF0",
            insertbackground="#FFFFFF",
            font=("Segoe UI", 10),
            wrap=tk.WORD,
            relief=tk.FLAT,
            padx=10,
            pady=8,
            state=tk.DISABLED,
        )
        log.pack(fill=tk.BOTH, expand=True, pady=(0, 8))
        log.tag_configure("user", foreground="#4D8DFF", font=("Segoe UI", 10, "bold"))
        log.tag_configure("astro", foreground="#34D399", font=("Segoe UI", 10, "bold"))
        log.tag_configure("meta", foreground="#9AA1AB", font=("Consolas", 8))

        def _append(sender: str, text: str, tag: str = ""):
            if not dlg.winfo_exists():
                return
            log.configure(state=tk.NORMAL)
            if sender:
                log.insert(tk.END, f"{sender}: ", tag)
            log.insert(tk.END, f"{text}\n\n")
            log.see(tk.END)
            log.configure(state=tk.DISABLED)

        for msg in self.astro_assistant.history:
            _append("You" if msg["role"] == "user" else "Astro™", msg["text"], "user" if msg["role"] == "user" else "astro")
        if not self.astro_assistant.history:
            _append("Astro™", "Hey! I'm Astro™. Ask me anything, have me open apps or URLs, take notes, set reminders, or control your workstation.", "astro")

        input_row = tk.Frame(chat_tab, bg="#15171B")
        input_row.pack(fill=tk.X)
        prompt_var = tk.StringVar()
        entry = tk.Entry(
            input_row,
            textvariable=prompt_var,
            bg="#0B0C0E",
            fg="#FFFFFF",
            insertbackground="#FFFFFF",
            font=("Segoe UI", 10),
            relief=tk.FLAT,
        )
        entry.pack(side=tk.LEFT, fill=tk.X, expand=True, ipady=7, padx=(0, 8))
        entry.focus_set()

        hands_free_var = tk.BooleanVar(value=False)

        def _send_prompt(text_override: Optional[str] = None, image_b64: Optional[str] = None):
            q = (text_override if text_override is not None else prompt_var.get()).strip()
            if not q and image_b64:
                q = "Look at my screen and tell me what you see or how you can help."
            if not q:
                return
            if text_override is None:
                prompt_var.set("")
            _append("You", f"{'[Screen Attached] ' if image_b64 else ''}{q}", "user")
            self.astro_thinking = True
            bot.set_expression("focused", 0.0)
            status_var.set("Astro™ is thinking...")

            def _worker():
                try:
                    reply, actions = self.astro_assistant.ask(q, on_action=self._run_astro_action, image_b64=image_b64)
                    def _ui_ok():
                        self.astro_thinking = False
                        bot.set_expression("happy", 2.2)
                        status_var.set("Listening (Hands-Free)..." if hands_free_var.get() else "Ready")
                        if dlg.winfo_exists():
                            _append("Astro™", reply, "astro")
                            if actions:
                                _append("", f"[Executed: {', '.join(str(a.get('type','action')) for a in actions)}]", "meta")
                        if self.voice_responder is not None and reply:
                            self.voice_responder.speak(reply)
                    self.root.after(0, _ui_ok)
                except Exception as exc:
                    err_txt = str(exc)
                    def _ui_err():
                        self.astro_thinking = False
                        bot.set_expression("surprised", 1.8)
                        status_var.set("Error — check API key in Voice & Brain tab")
                        if dlg.winfo_exists():
                            _append("System", err_txt, "meta")
                    self.root.after(0, _ui_err)

            threading.Thread(target=_worker, daemon=True).start()

        def _send_with_screen():
            try:
                b64 = capture_screen_jpeg_b64()
                _send_prompt(image_b64=b64)
            except Exception as exc:
                _append("System", f"Screen capture failed: {exc}", "meta")

        def _talk_once():
            if self.voice_engine is None or not self.voice_engine.ready:
                _append("System", "Offline voice mic model is not ready yet.", "meta")
                return
            cont = bool(hands_free_var.get())
            bot.set_expression("curious", 0.0)
            status_var.set("🎙️ Hands-Free Conversation Active (say 'goodbye' to stop)" if cont else "🎙️ Listening — speak to Astro™ now...")
            self.voice_engine.start_assistant_listen(
                lambda spoken: self.root.after(0, lambda s=spoken: _send_prompt(s)),
                timeout_sec=14.0 if cont else 12.0,
                continuous=cont,
            )

        entry.bind("<Return>", lambda _e: _send_prompt())
        self._make_action_btn(input_row, "Send", _send_prompt, "#4D8DFF", "#FFFFFF").pack(side=tk.LEFT, padx=(0, 4))
        self._make_action_btn(input_row, "👁️ Screen", _send_with_screen, "#1A1D23", "#FFB347").pack(side=tk.LEFT, padx=(0, 4))
        self._make_action_btn(input_row, "🎤 Talk", _talk_once, "#1A1D23", "#34D399").pack(side=tk.LEFT, padx=(0, 4))
        tk.Checkbutton(
            input_row,
            text="Hands-Free",
            variable=hands_free_var,
            command=lambda: self.voice_engine.stop_assistant_listen() if (not hands_free_var.get() and self.voice_engine) else None,
            bg="#15171B",
            fg="#9AA1AB",
            selectcolor="#0B0C0E",
            activebackground="#15171B",
            font=("Segoe UI", 8),
        ).pack(side=tk.LEFT, padx=(0, 4))
        self._make_action_btn(
            input_row,
            "Clear",
            lambda: (self.astro_assistant.clear_history(), log.configure(state=tk.NORMAL), log.delete("1.0", tk.END), log.configure(state=tk.DISABLED)),
            "#1A1D23",
            "#9AA1AB",
        ).pack(side=tk.LEFT)

        # ---- Tab 2: ElevenLabs Voice & AI Brain Settings ----
        cfg_tab = tk.Frame(nb, bg="#15171B", padx=12, pady=10)
        nb.add(cfg_tab, text="🎙️ ElevenLabs Voice & Brain")

        provider_var = tk.StringVar(value=cfg.get("llm_provider", "gemini"))
        gem_key_var = tk.StringVar(value=cfg.get("gemini_api_key", ""))
        gem_mod_var = tk.StringVar(value=cfg.get("gemini_model", "gemini-3.5-flash-lite"))
        gem_web_var = tk.BooleanVar(value=bool(cfg.get("gemini_web_search", True)))
        grok_key_var = tk.StringVar(value=cfg.get("grok_api_key", ""))
        grok_mod_var = tk.StringVar(value=cfg.get("grok_model", "grok-3-mini"))
        ant_key_var = tk.StringVar(value=cfg.get("anthropic_api_key", ""))
        ant_mod_var = tk.StringVar(value=cfg.get("anthropic_model", "claude-sonnet-4-20250514"))
        cust_url_var = tk.StringVar(value=cfg.get("custom_base_url", "http://localhost:11434/v1"))
        cust_key_var = tk.StringVar(value=cfg.get("custom_api_key", ""))
        cust_mod_var = tk.StringVar(value=cfg.get("custom_model", "llama3.2"))

        use_el_var = tk.BooleanVar(value=bool(cfg.get("use_elevenlabs", True)))
        el_key_var = tk.StringVar(value=cfg.get("elevenlabs_api_key", ""))
        el_vid_var = tk.StringVar(value=cfg.get("elevenlabs_voice_id", ""))
        el_vname_var = tk.StringVar(value=cfg.get("elevenlabs_voice_name", ""))
        el_mod_var = tk.StringVar(value=cfg.get("elevenlabs_model_id", "eleven_turbo_v2_5"))
        clone_name_var = tk.StringVar(value="Astro Custom Voice")

        brain_box = tk.LabelFrame(cfg_tab, text=" AI Brain (Attach Any Assistant API) ", bg="#15171B", fg="#4D8DFF", font=("Segoe UI", 9, "bold"), padx=10, pady=8)
        brain_box.pack(fill=tk.X, pady=(0, 8))

        prow = tk.Frame(brain_box, bg="#15171B")
        prow.pack(fill=tk.X, pady=2)
        tk.Label(prow, text="Active Brain:", fg="#ECEEF0", bg="#15171B", width=16, anchor="w").pack(side=tk.LEFT)
        for p_lbl, p_val in (("Gemini", "gemini"), ("Grok", "grok"), ("Claude", "anthropic"), ("Any OpenAI / Local", "openai_compat")):
            tk.Radiobutton(prow, text=p_lbl, variable=provider_var, value=p_val, bg="#15171B", fg="#FFFFFF", selectcolor="#0B0C0E", activebackground="#15171B").pack(side=tk.LEFT, padx=(0, 10))

        for lbl, kv, mv, models in (
            ("Gemini Key / Model:", gem_key_var, gem_mod_var, ("gemini-3.5-flash-lite", "gemini-3.5-flash", "gemini-3.5-pro", "gemini-2.5-pro")),
            ("Grok Key / Model:", grok_key_var, grok_mod_var, ("grok-3-mini", "grok-3", "grok-2-latest")),
            ("Claude Key / Model:", ant_key_var, ant_mod_var, ("claude-sonnet-4-20250514", "claude-3-7-sonnet-latest")),
        ):
            r = tk.Frame(brain_box, bg="#15171B")
            r.pack(fill=tk.X, pady=2)
            tk.Label(r, text=lbl, fg="#ECEEF0", bg="#15171B", width=18, anchor="w").pack(side=tk.LEFT)
            tk.Entry(r, textvariable=kv, show="*", bg="#0B0C0E", fg="#FFFFFF", insertbackground="#FFFFFF", relief=tk.FLAT).pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 6), ipady=2)
            ttk.Combobox(r, textvariable=mv, values=models, width=20).pack(side=tk.LEFT)

        r_cust = tk.Frame(brain_box, bg="#15171B")
        r_cust.pack(fill=tk.X, pady=2)
        tk.Label(r_cust, text="Custom URL/Key/Mod:", fg="#ECEEF0", bg="#15171B", width=18, anchor="w").pack(side=tk.LEFT)
        tk.Entry(r_cust, textvariable=cust_url_var, bg="#0B0C0E", fg="#FFFFFF", insertbackground="#FFFFFF", relief=tk.FLAT, width=24).pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 4), ipady=2)
        tk.Entry(r_cust, textvariable=cust_key_var, show="*", bg="#0B0C0E", fg="#FFFFFF", insertbackground="#FFFFFF", relief=tk.FLAT, width=14).pack(side=tk.LEFT, padx=(0, 4), ipady=2)
        tk.Entry(r_cust, textvariable=cust_mod_var, bg="#0B0C0E", fg="#FFFFFF", insertbackground="#FFFFFF", relief=tk.FLAT, width=14).pack(side=tk.LEFT, ipady=2)

        tk.Checkbutton(brain_box, text="Enable Google Search Grounding for Gemini", variable=gem_web_var, bg="#15171B", fg="#9AA1AB", selectcolor="#0B0C0E", activebackground="#15171B").pack(anchor="w", pady=(2, 0))

        el_box = tk.LabelFrame(cfg_tab, text=" ElevenLabs Neural Voice & Cloning ", bg="#15171B", fg="#34D399", font=("Segoe UI", 9, "bold"), padx=10, pady=8)
        el_box.pack(fill=tk.X, pady=(0, 10))

        tk.Checkbutton(el_box, text="Use ElevenLabs Voice (falls back to Windows SAPI5 if offline)", variable=use_el_var, bg="#15171B", fg="#ECEEF0", selectcolor="#0B0C0E", activebackground="#15171B").pack(anchor="w", pady=(0, 4))

        r_key = tk.Frame(el_box, bg="#15171B")
        r_key.pack(fill=tk.X, pady=3)
        tk.Label(r_key, text="ElevenLabs API Key:", fg="#ECEEF0", bg="#15171B", width=18, anchor="w").pack(side=tk.LEFT)
        tk.Entry(r_key, textvariable=el_key_var, show="*", bg="#0B0C0E", fg="#FFFFFF", insertbackground="#FFFFFF", relief=tk.FLAT).pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 6), ipady=3)

        voices_map: Dict[str, str] = {}
        r_voice = tk.Frame(el_box, bg="#15171B")
        r_voice.pack(fill=tk.X, pady=3)
        tk.Label(r_voice, text="Select Voice:", fg="#ECEEF0", bg="#15171B", width=18, anchor="w").pack(side=tk.LEFT)
        voice_combo = ttk.Combobox(r_voice, textvariable=el_vname_var, state="readonly", width=28)
        voice_combo.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 6))

        def _on_voice_pick(_e=None):
            sel = el_vname_var.get()
            if sel in voices_map:
                el_vid_var.set(voices_map[sel])

        voice_combo.bind("<<ComboboxSelected>>", _on_voice_pick)

        def _load_voices():
            try:
                items = list_elevenlabs_voices(el_key_var.get())
                voices_map.clear()
                labels = []
                for vid, vname, vcat in items:
                    lbl = f"{vname} ({vcat})"
                    voices_map[lbl] = vid
                    labels.append(lbl)
                    if vid == el_vid_var.get():
                        el_vname_var.set(lbl)
                voice_combo["values"] = labels
                if labels and not el_vid_var.get():
                    voice_combo.current(0)
                    _on_voice_pick()
                status_var.set(f"Loaded {len(labels)} ElevenLabs voices!")
            except Exception as exc:
                messagebox.showerror("ElevenLabs", str(exc), parent=dlg)

        self._make_action_btn(r_key, "Load Voices", _load_voices, "#1A1D23", "#4D8DFF").pack(side=tk.LEFT)

        r_vid = tk.Frame(el_box, bg="#15171B")
        r_vid.pack(fill=tk.X, pady=3)
        tk.Label(r_vid, text="Voice ID / Model:", fg="#ECEEF0", bg="#15171B", width=18, anchor="w").pack(side=tk.LEFT)
        tk.Entry(r_vid, textvariable=el_vid_var, bg="#0B0C0E", fg="#FFFFFF", insertbackground="#FFFFFF", relief=tk.FLAT).pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 6), ipady=3)
        ttk.Combobox(r_vid, textvariable=el_mod_var, values=("eleven_turbo_v2_5", "eleven_flash_v2_5", "eleven_multilingual_v2"), width=20).pack(side=tk.LEFT)

        r_clone = tk.Frame(el_box, bg="#15171B")
        r_clone.pack(fill=tk.X, pady=(6, 2))
        tk.Label(r_clone, text="Clone Voice Name:", fg="#ECEEF0", bg="#15171B", width=18, anchor="w").pack(side=tk.LEFT)
        tk.Entry(r_clone, textvariable=clone_name_var, bg="#0B0C0E", fg="#FFFFFF", insertbackground="#FFFFFF", relief=tk.FLAT).pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 6), ipady=3)

        def _clone_sample():
            files = filedialog.askopenfilenames(
                parent=dlg,
                title="Select Clean Voice Sample(s) (.wav / .mp3)",
                filetypes=[("Audio Files", "*.wav *.mp3"), ("All Files", "*.*")],
            )
            if not files:
                return
            status_var.set("Cloning voice on ElevenLabs...")
            def _w():
                try:
                    vid, vname = clone_elevenlabs_voice(el_key_var.get(), clone_name_var.get(), list(files))
                    def _ok():
                        el_vid_var.set(vid)
                        el_vname_var.set(f"{vname} (cloned)")
                        _save_cfg()
                        status_var.set(f"Cloned & selected '{vname}' ({vid})!")
                        messagebox.showinfo("Voice Cloned", f"Cloned '{vname}'!\nVoice ID: {vid}", parent=dlg)
                    self.root.after(0, _ok)
                except Exception as exc:
                    self.root.after(0, lambda e=str(exc): messagebox.showerror("Clone Failed", e, parent=dlg))
            threading.Thread(target=_w, daemon=True).start()

        self._make_action_btn(r_clone, "🎙️ Clone from Audio...", _clone_sample, "#1A1D23", "#FFB347").pack(side=tk.LEFT)

        def _save_cfg():
            new_cfg = dict(load_assistant_settings())
            new_cfg.update({
                "llm_provider": provider_var.get(),
                "gemini_api_key": gem_key_var.get().strip(),
                "gemini_model": gem_mod_var.get().strip(),
                "gemini_web_search": bool(gem_web_var.get()),
                "grok_api_key": grok_key_var.get().strip(),
                "grok_model": grok_mod_var.get().strip(),
                "anthropic_api_key": ant_key_var.get().strip(),
                "anthropic_model": ant_mod_var.get().strip(),
                "custom_base_url": cust_url_var.get().strip(),
                "custom_api_key": cust_key_var.get().strip(),
                "custom_model": cust_mod_var.get().strip(),
                "use_elevenlabs": bool(use_el_var.get()),
                "elevenlabs_api_key": el_key_var.get().strip(),
                "elevenlabs_voice_id": el_vid_var.get().strip(),
                "elevenlabs_voice_name": el_vname_var.get().strip(),
                "elevenlabs_model_id": el_mod_var.get().strip(),
            })
            save_assistant_settings(new_cfg)
            self.astro_assistant.reload_settings()
            if self.voice_responder is not None:
                self.voice_responder._load_elevenlabs_settings()
            status_var.set(f"Saved! Brain: {new_cfg['llm_provider'].upper()} | ElevenLabs: {'ON' if new_cfg['use_elevenlabs'] and new_cfg['elevenlabs_voice_id'] else 'OFF'}")

        def _test_voice():
            _save_cfg()
            if self.voice_responder is not None:
                self.voice_responder.speak("Systems online. Astro Augmented Workstation Assistant ready to help!")

        btn_cfg = tk.Frame(cfg_tab, bg="#15171B")
        btn_cfg.pack(fill=tk.X, pady=(6, 0))
        self._make_action_btn(btn_cfg, "🔊 Test Astro™ Voice", _test_voice, "#1A1D23", "#34D399").pack(side=tk.LEFT)
        self._make_action_btn(btn_cfg, "💾 Save Voice & Brain Settings", _save_cfg, "#4D8DFF", "#FFFFFF").pack(side=tk.RIGHT)

    def _apply_quick_mode(self, mode: str):
        """1-click workflow preset switcher for Video Call, Hand Mouse, 3D Scan, or Assistant."""
        def _select_tab(key: str):
            if not hasattr(self, "notebook"):
                return
            for idx in range(self.notebook.index("end")):
                if key in self.notebook.tab(idx, "text").lower():
                    self.notebook.select(idx)
                    break

        if mode == "video":
            self.mode_var.set(self.CAMERA_MODES[1])  # Portrait Bokeh
            if self.hm_engine is not None:
                self.hm_engine.set_active(False)
            _select_tab("camera")
            self.status_bar_lbl.config(text="Quick Mode: Video Call (Portrait Bokeh)", fg="#4D8DFF")
        elif mode == "hand":
            self.hm_enabled_var.set(True)
            if self.hm_engine is not None:
                self.hm_engine.set_active(True)
            _select_tab("hand")
            self.status_bar_lbl.config(text="Quick Mode: Hand Mouse Gesture Control Active", fg="#34D399")
        elif mode == "scan":
            _select_tab("3d")
            self.status_bar_lbl.config(text="Quick Mode: 3D Scanner Ready", fg="#4D8DFF")
        elif mode == "assistant":
            self._open_astro_assistant()

    def _summon_astro_hotkey(self):
        try:
            self.root.deiconify()
            self.root.lift()
            self._open_astro_assistant()
        except Exception:
            pass

    def _global_hotkey_loop(self):
        """Listen for Ctrl+Alt+A (id=1) and Ctrl+Shift+Space (id=2) to summon Astro from any app."""
        try:
            import ctypes.wintypes as wt

            user32 = ctypes.windll.user32
            MOD_ALT, MOD_CONTROL, MOD_SHIFT = 0x0001, 0x0002, 0x0004
            user32.RegisterHotKey(None, 1, MOD_CONTROL | MOD_ALT, 0x41)       # Ctrl+Alt+A
            user32.RegisterHotKey(None, 2, MOD_CONTROL | MOD_SHIFT, 0x20)     # Ctrl+Shift+Space
            msg = wt.MSG()
            while self.running:
                if user32.PeekMessageW(ctypes.byref(msg), None, 0x0312, 0x0312, 1):
                    self.root.after(0, self._summon_astro_hotkey)
                time.sleep(0.08)
            user32.UnregisterHotKey(None, 1)
            user32.UnregisterHotKey(None, 2)
        except Exception:
            pass

    def _check_updates_async(self):
        self.status_bar_lbl.config(text=f"Checking GitHub Releases (current v{APP_VERSION})...", fg="#4D8DFF")

        def _w():
            try:
                info = check_for_github_update(APP_VERSION)
                def _ui():
                    if info["has_update"]:
                        if messagebox.askyesno(
                            "Astro™ Update Available",
                            f"Astro™ v{info['latest_version']} is available (you have v{info['current_version']}).\n\nDownload the new Windows installer now?",
                            parent=self.root,
                        ):
                            webbrowser.open(info["download_url"])
                    else:
                        self.status_bar_lbl.config(text=f"Astro™ v{APP_VERSION} is up to date", fg="#34D399")
                        messagebox.showinfo("Up to Date", f"You are running the latest version (v{APP_VERSION}).", parent=self.root)
                self.root.after(0, _ui)
            except Exception as exc:
                self.root.after(0, lambda e=str(exc): messagebox.showwarning("Update Check", f"Could not reach GitHub Releases:\n{e}", parent=self.root))

        threading.Thread(target=_w, daemon=True).start()

    def _show_onboarding_wizard(self):
        cfg = load_assistant_settings()
        wiz = tk.Toplevel(self.root)
        wiz.title("Welcome to Astro™ — Quick Setup Wizard")
        wiz.configure(bg="#0B0C0E")
        wiz.geometry("600x540")
        wiz.transient(self.root)
        wiz.attributes("-topmost", True)
        ico_path = os.path.join(RESOURCE_DIR, "assets", "astro-bot.ico")
        if os.path.exists(ico_path):
            try:
                wiz.iconbitmap(ico_path)
            except Exception:
                pass

        card = tk.Frame(wiz, bg="#15171B", highlightbackground="#2B2F36", highlightthickness=1, padx=20, pady=16)
        card.pack(fill=tk.BOTH, expand=True, padx=12, pady=12)

        hdr = tk.Frame(card, bg="#15171B")
        hdr.pack(fill=tk.X, pady=(0, 10))
        AstroBotCanvas(hdr, width=108, height=70, bg="#15171B", bob_px=3.0).pack(side=tk.LEFT, padx=(0, 12))
        ht = tk.Frame(hdr, bg="#15171B")
        ht.pack(side=tk.LEFT, fill=tk.X, expand=True)
        tk.Label(ht, text="WELCOME TO ASTRO™", font=("Segoe UI", 14, "bold"), fg="#FFFFFF", bg="#15171B").pack(anchor="w")
        tk.Label(ht, text="Works with any USB Webcam & Mic — Kinect / RealSense optional", font=("Segoe UI", 9), fg="#4D8DFF", bg="#15171B").pack(anchor="w")

        # Step 1: Hardware
        s1 = tk.LabelFrame(card, text=" 1. Hardware Detected ", bg="#15171B", fg="#34D399", font=("Segoe UI", 9, "bold"), padx=10, pady=6)
        s1.pack(fill=tk.X, pady=(0, 8))
        cam_txt = self.camera_source_var.get() if hasattr(self, "camera_source_var") else "Webcam / Sensor Auto"
        mic_txt = getattr(self, "active_mic_name", "System Default Mic")
        tk.Label(s1, text=f"Camera: {cam_txt}\nMic: {mic_txt}", justify=tk.LEFT, fg="#ECEEF0", bg="#15171B", font=("Segoe UI", 9)).pack(anchor="w")

        # Step 2: AI Brain
        s2 = tk.LabelFrame(card, text=" 2. AI Assistant Brain (Optional) ", bg="#15171B", fg="#4D8DFF", font=("Segoe UI", 9, "bold"), padx=10, pady=6)
        s2.pack(fill=tk.X, pady=(0, 8))
        prov_v = tk.StringVar(value=cfg.get("llm_provider", "gemini"))
        pr = tk.Frame(s2, bg="#15171B")
        pr.pack(fill=tk.X)
        for lbl, val in (("Gemini", "gemini"), ("Grok", "grok"), ("Claude", "anthropic"), ("Local / Custom", "openai_compat")):
            tk.Radiobutton(pr, text=lbl, variable=prov_v, value=val, bg="#15171B", fg="#FFFFFF", selectcolor="#0B0C0E", activebackground="#15171B").pack(side=tk.LEFT, padx=(0, 10))
        key_v = tk.StringVar(value=cfg.get(f"{prov_v.get()}_api_key", "") if prov_v.get() != "openai_compat" else cfg.get("custom_api_key", ""))
        kr = tk.Frame(s2, bg="#15171B")
        kr.pack(fill=tk.X, pady=(4, 0))
        tk.Label(kr, text="API Key:", fg="#ECEEF0", bg="#15171B", width=9, anchor="w").pack(side=tk.LEFT)
        tk.Entry(kr, textvariable=key_v, show="*", bg="#0B0C0E", fg="#FFFFFF", insertbackground="#FFFFFF", relief=tk.FLAT).pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 6), ipady=3)
        self._make_action_btn(kr, "Get Free Gemini Key", lambda: webbrowser.open("https://aistudio.google.com/apikey"), "#1A1D23", "#4D8DFF").pack(side=tk.LEFT)

        # Step 3: Voice
        s3 = tk.LabelFrame(card, text=" 3. Astro™'s Voice ", bg="#15171B", fg="#FFB347", font=("Segoe UI", 9, "bold"), padx=10, pady=6)
        s3.pack(fill=tk.X, pady=(0, 10))
        el_k = tk.StringVar(value=cfg.get("elevenlabs_api_key", ""))
        el_v = tk.StringVar(value=cfg.get("elevenlabs_voice_id", ""))
        er1 = tk.Frame(s3, bg="#15171B")
        er1.pack(fill=tk.X, pady=2)
        tk.Label(er1, text="ElevenLabs Key:", fg="#ECEEF0", bg="#15171B", width=14, anchor="w").pack(side=tk.LEFT)
        tk.Entry(er1, textvariable=el_k, show="*", bg="#0B0C0E", fg="#FFFFFF", insertbackground="#FFFFFF", relief=tk.FLAT).pack(side=tk.LEFT, fill=tk.X, expand=True, ipady=2)
        er2 = tk.Frame(s3, bg="#15171B")
        er2.pack(fill=tk.X, pady=2)
        tk.Label(er2, text="Voice ID:", fg="#ECEEF0", bg="#15171B", width=14, anchor="w").pack(side=tk.LEFT)
        tk.Entry(er2, textvariable=el_v, bg="#0B0C0E", fg="#FFFFFF", insertbackground="#FFFFFF", relief=tk.FLAT).pack(side=tk.LEFT, fill=tk.X, expand=True, ipady=2)
        tk.Label(s3, text="Leave blank to use built-in offline Windows voice anytime.", fg="#9AA1AB", bg="#15171B", font=("Segoe UI", 8)).pack(anchor="w")

        def _finish():
            nc = dict(load_assistant_settings())
            p = prov_v.get()
            nc["llm_provider"] = p
            if key_v.get().strip():
                if p == "gemini":
                    nc["gemini_api_key"] = key_v.get().strip()
                elif p == "grok":
                    nc["grok_api_key"] = key_v.get().strip()
                elif p == "anthropic":
                    nc["anthropic_api_key"] = key_v.get().strip()
                else:
                    nc["custom_api_key"] = key_v.get().strip()
            if el_k.get().strip():
                nc["elevenlabs_api_key"] = el_k.get().strip()
            if el_v.get().strip():
                nc["elevenlabs_voice_id"] = el_v.get().strip()
                nc["use_elevenlabs"] = True
            nc["first_run_completed"] = True
            save_assistant_settings(nc)
            self.astro_assistant.reload_settings()
            if self.voice_responder is not None:
                self.voice_responder._load_elevenlabs_settings()
            wiz.destroy()

        br = tk.Frame(card, bg="#15171B")
        br.pack(fill=tk.X)
        self._make_action_btn(br, "Skip for Now", _finish, "#1A1D23", "#9AA1AB").pack(side=tk.LEFT)
        self._make_action_btn(br, "Save & Start Using Astro™", _finish, "#4D8DFF", "#FFFFFF").pack(side=tk.RIGHT)

    def _toggle_cam_advanced(self):
        self._cam_adv_open = not self._cam_adv_open
        if self._cam_adv_open:
            self.cam_adv_frame.pack(fill=tk.X, pady=(2, 4))
            self.cam_adv_btn.config(text="▾ Advanced Settings (Virtual Webcam Driver)")
        else:
            self.cam_adv_frame.pack_forget()
            self.cam_adv_btn.config(text="▸ Advanced Settings (Virtual Webcam Driver)")

    def _toggle_hm_commands_list(self):
        self._hm_cmd_visible = not self._hm_cmd_visible
        if self._hm_cmd_visible:
            self.hm_ctx_frame.pack(fill=tk.BOTH, expand=True)
            self.hm_cmd_toggle_btn.config(text="▾ Minimize")
        else:
            self.hm_ctx_frame.pack_forget()
            self.hm_cmd_toggle_btn.config(text="▸ Show Commands")

    def _sync_hm_box_lock_ui(self):
        locked = bool(self.hm_box_locked_var.get())
        st = "disabled" if locked else "normal"
        for sc in getattr(self, "_hm_box_scales", []):
            sc.configure(state=st)
        if hasattr(self, "hm_reset_box_btn"):
            self.hm_reset_box_btn.configure(state=st)

    def _toggle_hm_box_lock(self):
        self._sync_hm_box_lock_ui()
        if self.hm_engine is not None:
            self.hm_engine.settings["box_locked"] = bool(self.hm_box_locked_var.get())
            self.hm_engine.save_settings()

    def _reset_hm_box(self):
        if self.hm_box_locked_var.get():
            return
        self.hm_box_cx_var.set(50.0)
        self.hm_box_cy_var.set(40.0)
        self.hm_box_w_var.set(60.0)
        self.hm_box_h_var.set(50.0)
        self._apply_hm_box_vars(save=True)

    def _canvas_to_norm(self, x_px: int, y_px: int) -> Tuple[float, float]:
        ix0, iy0, iw, ih = self._disp_rect
        nx = max(0.0, min(1.0, (x_px - ix0) / max(1, iw)))
        ny = max(0.0, min(1.0, (y_px - iy0) / max(1, ih)))
        return nx, ny

    def _on_canvas_box_press(self, event):
        if self.hm_engine is None or self.hm_engine.presenting or self.hm_box_locked_var.get():
            return
        nx, ny = self._canvas_to_norm(event.x, event.y)
        x0, x1 = self.hm_engine.region_x
        y0, y1 = self.hm_engine.region_y
        tol = 0.045

        near_l = abs(nx - x0) <= tol and (y0 - tol) <= ny <= (y1 + tol)
        near_r = abs(nx - x1) <= tol and (y0 - tol) <= ny <= (y1 + tol)
        near_t = abs(ny - y0) <= tol and (x0 - tol) <= nx <= (x1 + tol)
        near_b = abs(ny - y1) <= tol and (x0 - tol) <= nx <= (x1 + tol)

        mode = ""
        if near_l or near_r or near_t or near_b:
            mode = "resize"
        elif x0 <= nx <= x1 and y0 <= ny <= y1:
            mode = "move"
        else:
            return

        self._box_drag_state = {
            "mode": mode,
            "start_nx": nx,
            "start_ny": ny,
            "x0": x0,
            "x1": x1,
            "y0": y0,
            "y1": y1,
            "l": near_l,
            "r": near_r,
            "t": near_t,
            "b": near_b,
        }

    def _on_canvas_box_drag(self, event):
        st = self._box_drag_state
        if not st or self.hm_engine is None:
            return
        nx, ny = self._canvas_to_norm(event.x, event.y)
        dx = nx - st["start_nx"]
        dy = ny - st["start_ny"]
        x0, x1, y0, y1 = st["x0"], st["x1"], st["y0"], st["y1"]

        if st["mode"] == "move":
            w_n = x1 - x0
            h_n = y1 - y0
            cx = (x0 + x1) * 0.5 + dx
            cy = (y0 + y1) * 0.5 + dy
            rx, ry = self.hm_engine.set_control_region(cx, cy, w_n, h_n, save=False)
        else:
            if st["l"]:
                x0 = min(x1 - 0.12, max(0.02, x0 + dx))
            if st["r"]:
                x1 = max(x0 + 0.12, min(0.98, x1 + dx))
            if st["t"]:
                y0 = min(y1 - 0.12, max(0.02, y0 + dy))
            if st["b"]:
                y1 = max(y0 + 0.12, min(0.98, y1 + dy))
            rx, ry = self.hm_engine.set_control_region((x0 + x1) * 0.5, (y0 + y1) * 0.5, x1 - x0, y1 - y0, save=False)

        self.hm_box_cx_var.set(round(((rx[0] + rx[1]) * 0.5) * 100.0, 1))
        self.hm_box_cy_var.set(round(((ry[0] + ry[1]) * 0.5) * 100.0, 1))
        self.hm_box_w_var.set(round((rx[1] - rx[0]) * 100.0, 1))
        self.hm_box_h_var.set(round((ry[1] - ry[0]) * 100.0, 1))

    def _on_canvas_box_release(self, _event):
        if self._box_drag_state is not None:
            self._box_drag_state = None
            self._apply_hm_box_vars(save=True)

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
        dlg.configure(bg="#15171B")
        dlg.transient(self.root)
        dlg.grab_set()

        profiles = self.hm_engine.get_profile_names()
        default_prof = self.hm_engine.app_name if self.hm_engine.app_name in profiles else "Global"

        prof_var = tk.StringVar(value="Global")
        kind_var = tk.StringVar(value="Voice Command")
        gesture_var = tk.StringVar(value="THUMBS_UP")
        phrase_var = tk.StringVar(value="")
        label_var = tk.StringVar(value="")
        keys_var = tk.StringVar(value="")
        type_var = tk.StringVar(value="")
        open_var = tk.StringVar(value="")

        pad = {"padx": 14, "pady": 4}
        tk.Label(dlg, text="CREATE CUSTOM COMMAND", font=("Segoe UI", 11, "bold"), fg="#4D8DFF", bg="#15171B").pack(
            anchor="w", padx=14, pady=(12, 6)
        )

        def row(lbl_txt):
            r = tk.Frame(dlg, bg="#15171B")
            r.pack(fill=tk.X, **pad)
            tk.Label(r, text=lbl_txt, width=16, anchor="w", fg="#c8d2e2", bg="#15171B", font=("Segoe UI", 9)).pack(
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
        trig_holder = tk.Frame(r_trig, bg="#15171B")
        trig_holder.pack(side=tk.LEFT, fill=tk.X, expand=True)

        phrase_entry = tk.Entry(trig_holder, textvariable=phrase_var, bg="#1A1D23", fg="#ffffff", relief=tk.FLAT)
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
        tk.Entry(r_lbl, textvariable=label_var, bg="#1A1D23", fg="#ffffff", relief=tk.FLAT).pack(
            side=tk.LEFT, fill=tk.X, expand=True
        )

        r_keys = row("Hotkey (e.g. ctrl+s):")
        tk.Entry(r_keys, textvariable=keys_var, bg="#1A1D23", fg="#ffffff", relief=tk.FLAT).pack(
            side=tk.LEFT, fill=tk.X, expand=True
        )

        r_type = row("Or Type Text:")
        tk.Entry(r_type, textvariable=type_var, bg="#1A1D23", fg="#ffffff", relief=tk.FLAT).pack(
            side=tk.LEFT, fill=tk.X, expand=True
        )

        r_open = row("Or Open App/URL:")
        tk.Entry(r_open, textvariable=open_var, bg="#1A1D23", fg="#ffffff", relief=tk.FLAT).pack(
            side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 4)
        )
        self._make_action_btn(
            r_open,
            "...",
            lambda: open_var.set(filedialog.askopenfilename() or open_var.get()),
            "#1A1D23",
            "#ffffff",
        ).pack(side=tk.RIGHT)

        tk.Label(
            dlg,
            text="Tip: Separate multiple keys with + (e.g. ctrl+shift+m, alt+f1, f, space).",
            fg="#9AA1AB",
            bg="#15171B",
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
                fg="#4D8DFF",
            )
            dlg.destroy()

        btn_row = tk.Frame(dlg, bg="#15171B")
        btn_row.pack(fill=tk.X, padx=14, pady=8)
        self._make_action_btn(btn_row, "💾 Save & Activate", save_and_close, "#4D8DFF", "#FFFFFF").pack(
            side=tk.RIGHT, padx=(6, 0)
        )
        self._make_action_btn(btn_row, "Cancel", dlg.destroy, "#1A1D23", "#ffffff").pack(side=tk.RIGHT)

    # =========================================================================
    # VOICE COMMAND DISPATCHER
    # =========================================================================
    def _ask_astro_voice_async(self, query: str):
        q = (query or "").strip()
        if not q:
            return
        self.astro_thinking = True
        self.voice_last_heard_var.set(f'💬 Astro™ thinking: "{q}"')
        self.status_bar_lbl.config(text=f'Astro™ thinking: "{q}"', fg="#4D8DFF")

        def _w():
            try:
                reply, _actions = self.astro_assistant.ask(q, on_action=self._run_astro_action)
                def _ok():
                    self.astro_thinking = False
                    self.voice_toast_text = f"ASTRO™: {reply[:44]}"
                    self.voice_toast_until = time.perf_counter() + 3.5
                    self.status_bar_lbl.config(text=f"Astro™: {reply}", fg="#34D399")
                    if self.voice_responder is not None and reply:
                        self.voice_responder.speak(reply)
                self.root.after(0, _ok)
            except Exception as exc:
                err = str(exc)
                def _err():
                    self.astro_thinking = False
                    play_robot_sfx("error")
                    self.status_bar_lbl.config(text=f"Astro™ error: {err[:90]}", fg="#FF7A2F")
                self.root.after(0, _err)

        threading.Thread(target=_w, daemon=True).start()

    def _handle_alexa_voice_turn(self, spoken_text: str):
        txt = (spoken_text or "").strip()
        if not txt:
            return
        low = txt.lower()
        if low in ("goodbye", "goodbye astro", "thanks astro", "thank you astro", "stop listening", "that's all", "never mind"):
            play_robot_sfx("close")
            if self.voice_responder is not None:
                self.voice_responder.speak("Anytime!")
            self.status_bar_lbl.config(text="Astro™ standing by.", fg="#9AA1AB")
            return
        if self.voice_engine is not None and self.voice_engine._match_and_dispatch(txt, allow_app_launch=True):
            return
        self._ask_astro_voice_async(txt)

    def _execute_voice_command(self, action_id: str, spoken_phrase: str):
        if action_id == "wake_listening":
            msg = f"🟢 Wake word '{spoken_phrase.upper()}' — Listening (Alexa mode)..."
            self.voice_last_heard_var.set(msg)
            self.voice_toast_text = f"WAKE: {spoken_phrase.upper()}"
            self.voice_toast_until = time.perf_counter() + 3.5
            self.status_bar_lbl.config(text=msg, fg="#4D8DFF")
            play_robot_sfx("wake")
            if self.voice_responder is not None:
                self.voice_responder.play_wake_response("Yes?")
            if self.voice_engine is not None:
                self.voice_engine.start_assistant_listen(
                    lambda s: self.root.after(0, lambda sp=s: self._handle_alexa_voice_turn(sp)),
                    timeout_sec=14.0,
                    continuous=True,
                )
            return
        if action_id.startswith("assistant_query:"):
            q = action_id.split("assistant_query:", 1)[1].strip()
            self._ask_astro_voice_async(q)
            if self.voice_engine is not None:
                self.voice_engine.start_assistant_listen(
                    lambda s: self.root.after(0, lambda sp=s: self._handle_alexa_voice_turn(sp)),
                    timeout_sec=14.0,
                    continuous=True,
                )
            return
        label = action_id
        spoken_reply = ""
        if action_id.startswith("app_launched:"):
            app_name = action_id.split("app_launched:", 1)[1]
            label = f"Launched Application: {app_name}"
            spoken_reply = f"Opening {app_name}"
            play_robot_sfx("open")
        elif action_id.startswith("app_closed:"):
            app_name = action_id.split("app_closed:", 1)[1]
            label = f"Closed Application: {app_name}"
            spoken_reply = f"Closing {app_name}"
            play_robot_sfx("close")
        elif action_id.startswith("ctx_executed:"):
            ctx_lbl = action_id.split("ctx_executed:", 1)[1]
            label = f"[{self.hm_engine.current_app if self.hm_engine else 'App'}] {ctx_lbl}"
            spoken_reply = ctx_lbl
        elif action_id == "hm_on":
            if self.hm_engine is not None:
                self.hm_engine.set_active(True)
            label = "Hand Mouse Pro -> ON"
            spoken_reply = "Hand mouse on"
        elif action_id == "hm_off":
            if self.hm_engine is not None:
                self.hm_engine.set_active(False)
            label = "Hand Mouse Pro -> OFF"
            spoken_reply = "Hand mouse off"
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
        elif action_id == "app_exit":
            label = "Goodbye — Shutting Down Astro™"
            self.voice_last_heard_var.set("👋 Goodbye — Shutting down Astro™...")
            self.status_bar_lbl.config(text="👋 Goodbye — Saving settings & closing Astro™...", fg="#FFCC66")
            if self.voice_responder is not None:
                self.voice_responder.speak("Goodbye")
            self.root.after(800, self._on_close)
            return

        toast = f'VOICE: "{spoken_phrase}" -> {label}'
        self.voice_toast_text = toast
        self.voice_toast_until = time.perf_counter() + 2.8
        self.voice_last_heard_var.set(f'✔ "{spoken_phrase}" → {label}')
        self.status_bar_lbl.config(text=f"🎙️ {toast}", fg="#4D8DFF")
        if self.voice_responder is not None:
            self.voice_responder.speak(spoken_reply or label.replace("->", " "))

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
        self.status_bar_lbl.config(text="✔ Reset all camera & microphone controls to default.", fg="#4D8DFF")

    def _save_preset(self, quiet: bool = False):
        data = {
            "mode": self.mode_var.get(),
            "unmirror": self.unmirror_var.get(),
            "upside_down": self.upside_down_var.get(),
            "crop_desk": self.crop_desk_var.get(),
            "show_hud": self.show_hud_var.get(),
            "vcam_enabled": self.vcam_enabled_var.get(),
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
            "scan_min_depth": self.scan_min_depth_var.get(),
            "scan_max_depth": self.scan_max_depth_var.get(),
            "scan_frames": self.scan_frames_var.get(),
            "scan_tag": self.scan_tag_var.get(),
            "scan_auto_view": self.scan_auto_view_var.get(),
            "mic_gain_db": self.mic_gain_db_var.get(),
            "noise_gate_db": self.noise_gate_db_var.get(),
            "mic_highpass": self.mic_highpass_var.get(),
            "mic_compressor": self.mic_compressor_var.get(),
            "show_skeleton": self.show_skeleton_var.get(),
            "enable_osc": self.enable_osc_var.get(),
            "osc_ip": self.osc_ip_var.get(),
            "osc_port": self.osc_port_var.get(),
            "voice_enabled": self.voice_enabled_var.get(),
            "voice_chime": self.voice_chime_var.get(),
            "voice_wake_word": self.voice_wake_word_var.get(),
            "voice_wake_choice": self.voice_wake_choice_var.get(),
            "voice_custom_wake": self.voice_custom_wake_var.get(),
            "voice_reply": self.voice_reply_var.get(),
            "voice_tts_name": self.voice_tts_name_var.get(),
            "voice_custom_wav": self.voice_custom_wav_var.get(),
            "start_in_micro": self.start_in_micro_var.get(),
            "hm_enabled": self.hm_enabled_var.get(),
            "hm_two_hand_only": self.hm_two_hand_only_var.get(),
            "hm_gesture_wake": self.hm_gesture_wake_var.get(),
            "hm_commands": self.hm_commands_var.get(),
            "hm_steady": self.hm_steady_var.get(),
            "hm_far": self.hm_far_var.get(),
            "hm_far_zoom": self.hm_far_zoom_var.get(),
            "hm_hand": self.hm_hand_var.get(),
            "hm_monitor": self.hm_monitor_var.get(),
            "hm_smooth": self.hm_smooth_var.get(),
            "hm_invert_x": self.hm_invert_x_var.get(),
            "hm_invert_y": self.hm_invert_y_var.get(),
            "hm_box_cx": self.hm_box_cx_var.get(),
            "hm_box_cy": self.hm_box_cy_var.get(),
            "hm_box_w": self.hm_box_w_var.get(),
            "hm_box_h": self.hm_box_h_var.get(),
            "hm_box_locked": self.hm_box_locked_var.get(),
            "hm_vol_speed": self.hm_vol_speed_var.get(),
            "micro_corner": self.micro_corner_var.get(),
            "micro_custom_pos": list(self.micro_custom_pos) if self.micro_custom_pos else None,
            "camera_source": self.camera_source_var.get(),
            "mic_source": self.mic_source_var.get(),
            "window_geometry": self.root.geometry(),
        }
        try:
            with open(PRESET_PATH, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2)
            if self.hm_engine is not None:
                self.hm_engine.settings["box_locked"] = bool(self.hm_box_locked_var.get())
                self.hm_engine.settings["volume_speed"] = int(self.hm_vol_speed_var.get())
                self.hm_engine.settings["region_x"] = [
                    round(self.hm_engine.region_x[0], 4),
                    round(self.hm_engine.region_x[1], 4),
                ]
                self.hm_engine.settings["region_y"] = [
                    round(self.hm_engine.region_y[0], 4),
                    round(self.hm_engine.region_y[1], 4),
                ]
                self.hm_engine.save_settings()
            if not quiet and hasattr(self, "status_bar_lbl"):
                self.status_bar_lbl.config(
                    text=f"✔ All settings saved to {os.path.basename(PRESET_PATH)}", fg="#4D8DFF"
                )
        except Exception as e:
            if not quiet and hasattr(self, "status_bar_lbl"):
                self.status_bar_lbl.config(text=f"Save Error: {e}", fg="#ff5252")

    def _load_preset(self):
        if not os.path.exists(PRESET_PATH):
            return
        try:
            with open(PRESET_PATH, "r", encoding="utf-8") as f:
                d = json.load(f)
            self.mode_var.set(d.get("mode", self.CAMERA_MODES[0]))
            self.unmirror_var.set(d.get("unmirror", True))
            self.upside_down_var.set(d.get("upside_down", True))
            self.crop_desk_var.set(d.get("crop_desk", False))
            self.show_hud_var.set(d.get("show_hud", True))
            self.vcam_enabled_var.set(d.get("vcam_enabled", True))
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
            self.scan_min_depth_var.set(d.get("scan_min_depth", 450))
            self.scan_max_depth_var.set(d.get("scan_max_depth", 4000))
            self.scan_frames_var.set(d.get("scan_frames", 20))
            self.scan_tag_var.set(d.get("scan_tag", "studio_scan"))
            self.scan_auto_view_var.set(d.get("scan_auto_view", False))
            self.mic_gain_db_var.set(d.get("mic_gain_db", 6.0))
            self.noise_gate_db_var.set(d.get("noise_gate_db", -48.0))
            self.mic_highpass_var.set(d.get("mic_highpass", True))
            self.mic_compressor_var.set(d.get("mic_compressor", True))
            self.show_skeleton_var.set(d.get("show_skeleton", False))
            self.enable_osc_var.set(d.get("enable_osc", True))
            self.osc_ip_var.set(d.get("osc_ip", "127.0.0.1"))
            self.osc_port_var.set(d.get("osc_port", 9000))
            self.voice_enabled_var.set(d.get("voice_enabled", True))
            self.voice_chime_var.set(d.get("voice_chime", True))
            self.voice_wake_word_var.set(d.get("voice_wake_word", True))
            self.voice_wake_choice_var.set(d.get("voice_wake_choice", "astro"))
            self.voice_custom_wake_var.set(d.get("voice_custom_wake", ""))
            self.voice_reply_var.set(d.get("voice_reply", True))
            self.voice_tts_name_var.set(d.get("voice_tts_name", ""))
            self.voice_custom_wav_var.set(d.get("voice_custom_wav", ""))
            self.start_in_micro_var.set(d.get("start_in_micro", False))
            self.hm_enabled_var.set(d.get("hm_enabled", True))
            self.hm_two_hand_only_var.set(d.get("hm_two_hand_only", False))
            self.hm_gesture_wake_var.set(d.get("hm_gesture_wake", True))
            self.hm_commands_var.set(d.get("hm_commands", True))
            self.hm_steady_var.set(d.get("hm_steady", True))
            self.hm_far_var.set(d.get("hm_far", False))
            self.hm_far_zoom_var.set(d.get("hm_far_zoom", 2.5))
            self.hm_hand_var.set(d.get("hm_hand", "right"))
            self.hm_monitor_var.set(d.get("hm_monitor", "0: All Monitors"))
            self.hm_smooth_var.set(d.get("hm_smooth", 1.0))
            self.hm_invert_x_var.set(d.get("hm_invert_x", False))
            self.hm_invert_y_var.set(d.get("hm_invert_y", False))
            self.hm_box_cx_var.set(d.get("hm_box_cx", 50.0))
            self.hm_box_cy_var.set(d.get("hm_box_cy", 40.0))
            self.hm_box_w_var.set(d.get("hm_box_w", 60.0))
            self.hm_box_h_var.set(d.get("hm_box_h", 50.0))
            self.hm_box_locked_var.set(d.get("hm_box_locked", False))
            self.hm_vol_speed_var.set(d.get("hm_vol_speed", 3))
            self.micro_corner_var.set(d.get("micro_corner", "Top-Right"))
            if isinstance(d.get("micro_custom_pos"), (list, tuple)) and len(d["micro_custom_pos"]) == 2:
                self.micro_custom_pos = (int(d["micro_custom_pos"][0]), int(d["micro_custom_pos"][1]))
            self.camera_source_var.set("Kinect v2 Native SDK (RGB + Depth + IR)")
            if d.get("mic_source"):
                self.mic_source_var.set(d["mic_source"])
            if isinstance(d.get("window_geometry"), str) and "x" in d["window_geometry"]:
                self.root.geometry(d["window_geometry"])
            if not self.start_in_micro_var.get():
                try:
                    self.root.state("zoomed")
                except Exception:
                    pass
        except Exception:
            pass

    def _on_close(self):
        self._save_preset(quiet=True)
        self.running = False
        if self.hm_engine is not None:
            try:
                self.hm_engine.close()
            except Exception:
                pass
        if self.micro_win is not None:
            try:
                self.micro_win.destroy()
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
        if self.voice_responder is not None:
            try:
                self.voice_responder.stop()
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
        if self._rs_pipeline is not None:
            try:
                self._rs_pipeline.stop()
            except Exception:
                pass
        if self._webcam_cap is not None:
            try:
                self._webcam_cap.release()
            except Exception:
                pass
        if self.vcam is not None:
            try:
                self.vcam.close()
            except Exception:
                pass
        self.root.destroy()


def show_astro_splash(root: tk.Tk) -> bool:
    """
    Displays the Astro Augmented Workstation by Astraxis Labs splash screen
    with a Launch Workstation button. Returns True if user clicked Launch.
    """
    launched = {"ok": False}
    root.withdraw()

    splash = tk.Toplevel(root)
    splash.title("Astro — Augmented Workstation Assistant | Astraxis Labs™")
    splash.configure(bg="#0B0C0E")
    splash.resizable(False, False)
    sw, sh = 480, 470
    sx = max(0, (splash.winfo_screenwidth() - sw) // 2)
    sy = max(0, (splash.winfo_screenheight() - sh) // 2)
    splash.geometry(f"{sw}x{sh}+{sx}+{sy}")
    splash.attributes("-topmost", True)
    ico_path = os.path.join(RESOURCE_DIR, "assets", "astraxis.ico")
    if os.path.exists(ico_path):
        try:
            splash.iconbitmap(ico_path)
        except Exception:
            pass

    card = tk.Frame(
        splash,
        bg="#15171B",
        highlightbackground="#2B2F36",
        highlightthickness=1,
        padx=36,
        pady=28,
    )
    card.pack(fill=tk.BOTH, expand=True)

    # Hovering & blinking Astro AI Assistant (official image, slow vertical hover + eye pointer tracking)
    splash_bot = AstroBotCanvas(card, width=340, height=220, bg="#15171B", bob_px=7.0, track_pointer=True, variant="iso")
    splash_bot.pack(pady=(0, 8))

    tk.Label(
        card,
        text="ASTRO™",
        font=("Segoe UI", 24, "bold"),
        fg="#FFFFFF",
        bg="#15171B",
    ).pack()
    tk.Label(
        card,
        text="Augmented Workstation Assistant",
        font=("Segoe UI", 13, "bold"),
        fg="#4D8DFF",
        bg="#15171B",
    ).pack(pady=(0, 6))

    # Official Astraxis Labs master logo (ASTRAXIS | LABS)
    by_row = tk.Frame(card, bg="#15171B")
    by_row.pack(pady=(0, 20))
    tk.Label(by_row, text="by", font=("Segoe UI", 9), fg="#9AA1AB", bg="#15171B").pack(side=tk.LEFT, padx=(0, 8))
    primary_logo_path = os.path.join(RESOURCE_DIR, "assets", "astraxis-primary.png")
    if os.path.exists(primary_logo_path):
        try:
            pil_logo = Image.open(primary_logo_path).convert("RGBA")
            pil_logo.thumbnail((190, 42), Image.LANCZOS)
            splash._logo_img = ImageTk.PhotoImage(pil_logo)
            tk.Label(by_row, image=splash._logo_img, bg="#15171B").pack(side=tk.LEFT)
            tk.Label(by_row, text="™", font=("Segoe UI", 8), fg="#9AA1AB", bg="#15171B").pack(side=tk.LEFT, padx=(2, 0))
        except Exception:
            tk.Label(by_row, text="ASTRAXIS | LABS™", font=("Segoe UI", 10, "bold"), fg="#FFFFFF", bg="#15171B").pack(
                side=tk.LEFT
            )
    else:
        tk.Label(by_row, text="ASTRAXIS | LABS™", font=("Segoe UI", 10, "bold"), fg="#FFFFFF", bg="#15171B").pack(
            side=tk.LEFT
        )

    def do_launch(_e=None):
        launched["ok"] = True
        splash.destroy()

    def do_exit():
        launched["ok"] = False
        splash.destroy()

    btn_row = tk.Frame(card, bg="#15171B")
    btn_row.pack(fill=tk.X)
    launch_btn = tk.Button(
        btn_row,
        text="🚀 Launch Workstation",
        command=do_launch,
        bg="#4D8DFF",
        fg="#FFFFFF",
        activebackground="#2563EB",
        activeforeground="#FFFFFF",
        font=("Segoe UI", 11, "bold"),
        relief=tk.FLAT,
        padx=20,
        pady=9,
        cursor="hand2",
    )
    launch_btn.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 8))
    launch_btn.bind("<Enter>", lambda _e: splash_bot.set_expression("happy", 0.0))
    launch_btn.bind("<Leave>", lambda _e: splash_bot.set_expression("neutral", 0.0))
    tk.Button(
        btn_row,
        text="Exit",
        command=do_exit,
        bg="#1A1D23",
        fg="#9AA1AB",
        activebackground="#2B2F36",
        activeforeground="#FFFFFF",
        font=("Segoe UI", 10, "bold"),
        relief=tk.FLAT,
        padx=14,
        pady=9,
        cursor="hand2",
    ).pack(side=tk.RIGHT)

    splash.bind("<Return>", do_launch)
    splash.bind("<Escape>", lambda _e: do_exit())
    splash.protocol("WM_DELETE_WINDOW", do_exit)
    launch_btn.focus_set()

    root.wait_window(splash)
    if launched["ok"]:
        root.deiconify()
    return launched["ok"]


def _setup_frozen_logging():
    """In the windowed .exe there is no console, so send all output/tracebacks to astro.log."""
    if not getattr(sys, "frozen", False):
        return
    try:
        log_f = open(os.path.join(WORKSPACE_DIR, "astro.log"), "w", encoding="utf-8", buffering=1)
        sys.stdout = log_f
        sys.stderr = log_f
        import traceback

        def _thread_hook(args):
            traceback.print_exception(args.exc_type, args.exc_value, args.exc_traceback, file=log_f)

        threading.excepthook = _thread_hook
        print(f"[Astro] Started {datetime.now().isoformat()} | resources={RESOURCE_DIR} | data={WORKSPACE_DIR}")
    except Exception:
        pass


def main():
    _setup_frozen_logging()
    root = tk.Tk()
    root.report_callback_exception = lambda *a: __import__("traceback").print_exception(*a)
    if "--no-splash" not in sys.argv:
        if not show_astro_splash(root):
            root.destroy()
            return
    app = KinectStudioGUI(root)
    root.mainloop()


if __name__ == "__main__":
    main()

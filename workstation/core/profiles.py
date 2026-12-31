# -*- coding: utf-8 -*-
"""
workstation/core/profiles.py
User-friendly one-click workstation profiles & persistent settings stored cleanly
under %LOCALAPPDATA%\\AstraxisLabs\\AugmentedWorkstation.
"""

import json
import os
import sys
from typing import Any, Dict

DATA_DIR = (
    os.path.join(os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"), "AstraxisLabs", "AugmentedWorkstation")
    if sys.platform == "win32"
    else os.path.join(os.path.expanduser("~"), ".augmented_workstation")
)
SETTINGS_PATH = os.path.join(DATA_DIR, "settings.json")

BUILTIN_PROFILES: Dict[str, Dict[str, Any]] = {
    "video_call": {
        "label": "Video Call",
        "description": "Clean webcam with Portrait Bokeh blur, auto-framing, and voice clarity.",
        "icon": "cam",
        "camera_mode": "bokeh",
        "hand_mouse": False,
        "voice_commands": True,
        "micro_hud": False,
        "show_skeleton": False,
        "brightness": 4,
        "contrast": 1.05,
        "saturation": 1.15,
        "bokeh_blur": 21,
        "warmth": 4,
    },
    "desk_gesture": {
        "label": "Desk Gesture Control",
        "description": "Touchless Hand Mouse active with tuned control box and voice commands.",
        "icon": "hand",
        "camera_mode": "clean",
        "hand_mouse": True,
        "voice_commands": True,
        "micro_hud": False,
        "show_skeleton": False,
        "brightness": 2,
        "contrast": 1.0,
        "saturation": 1.05,
        "bokeh_blur": 0,
        "warmth": 0,
    },
    "presentation": {
        "label": "Full-Screen / Couch",
        "description": "Compact translucent Micro HUD with Hand Mouse & voice for full-screen control.",
        "icon": "hud",
        "camera_mode": "clean",
        "hand_mouse": True,
        "voice_commands": True,
        "micro_hud": True,
        "show_skeleton": False,
        "brightness": 2,
        "contrast": 1.0,
        "saturation": 1.0,
        "bokeh_blur": 0,
        "warmth": 0,
    },
    "studio_3d": {
        "label": "3D Scan Studio",
        "description": "Optimized for depth capture (Kinect v2 / Intel RealSense) & skeleton tracking.",
        "icon": "scan",
        "camera_mode": "depth",
        "hand_mouse": False,
        "voice_commands": True,
        "micro_hud": False,
        "show_skeleton": True,
        "brightness": 0,
        "contrast": 1.0,
        "saturation": 1.0,
        "bokeh_blur": 0,
        "warmth": 0,
    },
}

DEFAULT_SETTINGS: Dict[str, Any] = {
    "active_profile": "desk_gesture",
    "camera_source": "auto",
    "mic_source": "auto",
    "camera_mode": "clean",
    "flip_horizontal": True,
    "flip_vertical": False,
    "brightness": 2,
    "contrast": 1.0,
    "saturation": 1.05,
    "gamma": 1.0,
    "sharpness": 0,
    "warmth": 0,
    "zoom": 1.0,
    "pan_x": 0.0,
    "tilt_y": 0.0,
    "bokeh_blur": 21,
    "depth_cutoff_mm": 1800,
    "hand_mouse_enabled": True,
    "hand_mouse_two_hand": False,
    "hand_mouse_box_locked": False,
    "hand_mouse_smoothing": 1.0,
    "hand_mouse_hand": "right",
    "hand_mouse_monitor": 0,
    "hand_mouse_box": [0.50, 0.50, 0.55, 0.52],  # cx, cy, w, h
    "voice_enabled": True,
    "voice_require_wake": True,
    "voice_wake_word": "astro",
    "voice_custom_wake": "",
    "voice_chime": True,
    "voice_reply": True,
    "mic_gain_db": 4.0,
    "noise_gate_db": -46.0,
    "highpass_80hz": True,
    "astro_service_url": "http://127.0.0.1:8765",
    "astro_enabled": True,
    "onboarding_completed": False,
    "hud_opacity": 0.90,
    "hud_pos": None,
    "minimize_to_tray": False,
    "start_with_windows": False,
    "show_skeleton": False,
    "osc_enabled": False,
    "osc_ip": "127.0.0.1",
    "osc_port": 9000,
    "scan_frames": 20,
    "scan_min_depth_mm": 450,
    "scan_max_depth_mm": 4000,
}


def load_settings() -> Dict[str, Any]:
    cfg = dict(DEFAULT_SETTINGS)
    if os.path.exists(SETTINGS_PATH):
        try:
            with open(SETTINGS_PATH, "r", encoding="utf-8") as f:
                raw = json.load(f)
            if isinstance(raw, dict):
                cfg.update(raw)
        except Exception:
            pass
    return cfg


def save_settings(cfg: Dict[str, Any]) -> None:
    try:
        os.makedirs(DATA_DIR, exist_ok=True)
        with open(SETTINGS_PATH, "w", encoding="utf-8") as f:
            json.dump(cfg, f, indent=2)
    except Exception:
        pass

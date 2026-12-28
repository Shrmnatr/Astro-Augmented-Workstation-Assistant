# -*- coding: utf-8 -*-
"""
hand_mouse_engine.py
Tony Stark Hand-Control & Presentation Engine (integrated from Shrmnatr/Hand-Mouse Pro)
for Xbox One Kinect v2 Studio.

Features integrated from Hand Mouse Pro:
  - Multi-monitor WindowsMouse with virtual-desktop drag (for SolidWorks rotate/pan & window drag)
  - Real-mouse takeover detection (pauses automatically when you grab your physical mouse)
  - 1-Euro velocity-adaptive smoothing + Hysteresis pinch detection
  - One-hand & Two-hand control:
      * Open hand = move, Thumb+Index = left click/drag, Thumb+Middle = right click
      * Thumb+Ring = middle click/drag (SolidWorks rotate/pan)
      * Two fingers together = smooth scroll, Fist = pause
      * Steady Click: aim with mouse hand, click/drag with command hand
      * Two-hand pinch zoom (apart = zoom in, together = zoom out)
      * Both fists (hold 1 s) = toggle Hand Mouse ON/OFF
  - Per-app profiles (PowerPoint, Google Slides, Teams, Zoom, YouTube, Spotify, SolidWorks)
  - Auto Presentation Mode with Laser Pointer, On-Screen Drawing/Ink, Clear Ink, Slide Swipes
  - Far Mode: 1080p digital zoom that automatically tracks & searches for your hands
  - Global Hotkeys: Ctrl+Alt+P (Presentation), Ctrl+Alt+H (Hand Mouse On/Off), Ctrl+Alt+C (Clear Ink)
"""

from collections import deque
import ctypes
from ctypes import wintypes
import json
import math
import os
import subprocess
import sys
import time
from typing import Any, Callable, Dict, List, Optional, Tuple

import cv2
import mediapipe as mp
from mediapipe.tasks import python as mp_python
from mediapipe.tasks.python import vision
import numpy as np
import pyautogui

IS_WINDOWS = sys.platform.startswith("win")
from app_paths import get_data_dir, get_resource_dir, get_writable_config_path

WORKSPACE_DIR = get_data_dir()
SETTINGS_PATH = get_writable_config_path("hand_mouse_settings.json")
MODEL_PATH = os.path.join(get_resource_dir(), "models", "hand_landmarker.task")

pyautogui.FAILSAFE = False
pyautogui.PAUSE = 0

if IS_WINDOWS:
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass

    user32 = ctypes.windll.user32
    kernel32 = ctypes.windll.kernel32
    user32.GetForegroundWindow.restype = wintypes.HWND
    user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
    user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
    user32.GetParent.restype = wintypes.HWND
    user32.GetParent.argtypes = [wintypes.HWND]
    user32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.SetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int, wintypes.LONG]
    user32.SetWindowPos.argtypes = [
        wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.UINT
    ]
    user32.GetAsyncKeyState.restype = ctypes.c_short
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel32.QueryFullProcessImageNameW.argtypes = [
        wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)
    ]
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]


NEXT_SLIDE = {"label": "Next slide", "keys": ["right"], "do": "clear_ink"}
PREV_SLIDE = {"label": "Previous slide", "keys": ["left"], "do": "clear_ink"}

DEFAULT_SETTINGS = {
    "_help": [
        "Hand Mouse Pro settings for Kinect v2 Studio. Save this file and reload in GUI after editing.",
        "Gesture names: THUMBS_UP, THUMBS_DOWN, ROCK, SHAKA, THREE, BOTH_L, BOTH_POINT, BOTH_PEACE, SWIPE_LEFT, SWIPE_RIGHT.",
    ],
    "mouse_hand": "right",
    "far_mode": False,
    "far_zoom": 2.5,
    "swipe_distance": 1.4,
    "ring_pinch_middle": True,
    "laser_gain": 0.18,
    "laser_color": "#ff2020",
    "pen_color": "#ffd000",
    "show_toasts": True,
    "global": {
        "THUMBS_UP": {"label": "Volume up", "keys": ["volumeup"], "repeat": True},
        "THUMBS_DOWN": {"label": "Volume down", "keys": ["volumedown"], "repeat": True},
        "ROCK": {"label": "Mute", "keys": ["volumemute"]},
        "SHAKA": {"label": "Start menu", "keys": ["win"]},
        "THREE": {"label": "Play/Pause", "keys": ["playpause"]},
        "BOTH_L": {"label": "Screenshot", "keys": ["win", "shift", "s"]},
        "BOTH_POINT": {"label": "Task view", "keys": ["win", "tab"]},
        "BOTH_PEACE": {"label": "Show desktop", "keys": ["win", "d"]},
        "SWIPE_LEFT": {"label": "Next tab", "keys": ["ctrl", "tab"]},
        "SWIPE_RIGHT": {"label": "Previous tab", "keys": ["ctrl", "shift", "tab"]},
    },
    "global_voice": {
        "copy that": {"label": "Copy", "keys": ["ctrl", "c"]},
        "paste that": {"label": "Paste", "keys": ["ctrl", "v"]},
        "undo that": {"label": "Undo", "keys": ["ctrl", "z"]},
        "redo that": {"label": "Redo", "keys": ["ctrl", "y"]},
        "save": {"label": "Save", "keys": ["ctrl", "s"]},
        "save now": {"label": "Save", "keys": ["ctrl", "s"]},
        "save file": {"label": "Save", "keys": ["ctrl", "s"]},
        "save document": {"label": "Save", "keys": ["ctrl", "s"]},
        "save project": {"label": "Save", "keys": ["ctrl", "s"]},
        "save work": {"label": "Save", "keys": ["ctrl", "s"]},
        "save as": {"label": "Save As", "keys": ["ctrl", "shift", "s"]},
        "select all": {"label": "Select All", "keys": ["ctrl", "a"]},
        "close window": {"label": "Close Window", "keys": ["alt", "f4"]},
        "switch window": {"label": "Switch Window", "keys": ["alt", "tab"]},
    },
    "presentation": {
        "SWIPE_LEFT": NEXT_SLIDE,
        "SWIPE_RIGHT": PREV_SLIDE,
        "THUMBS_UP": NEXT_SLIDE,
        "THUMBS_DOWN": PREV_SLIDE,
        "THREE": {"label": "Black screen", "keys": ["b"]},
        "ROCK": {"label": "Clear drawings", "do": "clear_ink"},
        "BOTH_PEACE": {"label": "End slide show", "keys": ["esc"]},
    },
    "profiles": [
        {
            "name": "SolidWorks",
            "program": "sldworks.exe",
            "command_fist_modifier": ["ctrl"],
            "zoom_modifier": [],
            "zoom_reverse": False,
            "labels": {
                "middle": "ROTATE",
                "middle_mod": "PAN",
                "left": "SELECT / DRAG",
                "left_mod": "ADD TO SELECTION",
            },
            "gestures": {
                "THUMBS_UP": {"label": "Zoom to fit", "keys": ["f"]},
                "THUMBS_DOWN": {"label": "Clear selection", "keys": ["esc"]},
                "ROCK": {"label": "View selector", "keys": ["space"]},
                "SHAKA": {"label": "Normal to", "keys": ["ctrl", "8"]},
                "THREE": {"label": "Isometric", "keys": ["ctrl", "7"]},
                "BOTH_POINT": {"label": "Front view", "keys": ["ctrl", "1"]},
                "BOTH_L": {"label": "Top view", "keys": ["ctrl", "5"]},
                "BOTH_PEACE": {"label": "Hide component", "keys": ["tab"]},
                "SWIPE_LEFT": {"label": "Turn 90 left", "keys": ["shift", "left"]},
                "SWIPE_RIGHT": {"label": "Turn 90 right", "keys": ["shift", "right"]},
            },
            "voice_commands": {
                "zoom to fit": {"label": "Zoom to fit", "keys": ["f"]},
                "view selector": {"label": "View selector", "keys": ["space"]},
                "normal to": {"label": "Normal to", "keys": ["ctrl", "8"]},
                "isometric view": {"label": "Isometric view", "keys": ["ctrl", "7"]},
                "front view": {"label": "Front view", "keys": ["ctrl", "1"]},
                "top view": {"label": "Top view", "keys": ["ctrl", "5"]},
                "right view": {"label": "Right view", "keys": ["ctrl", "4"]},
                "rebuild model": {"label": "Rebuild", "keys": ["ctrl", "b"]},
                "clear selection": {"label": "Clear selection", "keys": ["esc"]},
                "save part": {"label": "Save", "keys": ["ctrl", "s"]},
                "save assembly": {"label": "Save", "keys": ["ctrl", "s"]},
                "save drawing": {"label": "Save", "keys": ["ctrl", "s"]},
                "save model": {"label": "Save", "keys": ["ctrl", "s"]},
            },
        },
        {
            "name": "Bambu Studio",
            "program": ["bambu-studio.exe", "bambustudio.exe"],
            "title_contains": "bambu studio",
            "labels": {
                "middle": "PAN",
                "left": "ROTATE / SELECT",
                "left_mod": "MULTI-SELECT",
            },
            "gestures": {
                "THUMBS_UP": {"label": "Slice plate", "keys": ["ctrl", "r"]},
                "THUMBS_DOWN": {"label": "Undo", "keys": ["ctrl", "z"]},
                "ROCK": {"label": "Arrange all", "keys": ["a"]},
                "SHAKA": {"label": "Prepare tab", "keys": ["ctrl", "1"]},
                "THREE": {"label": "Preview tab", "keys": ["ctrl", "2"]},
                "BOTH_POINT": {"label": "Front view", "keys": ["ctrl", "1"]},
                "BOTH_L": {"label": "Top view", "keys": ["ctrl", "2"]},
                "BOTH_PEACE": {"label": "Center camera", "keys": ["c"]},
                "SWIPE_LEFT": {"label": "Rotate CCW", "keys": ["left"]},
                "SWIPE_RIGHT": {"label": "Rotate CW", "keys": ["right"]},
            },
            "voice_commands": {
                "slice plate": {"label": "Slice plate", "keys": ["ctrl", "r"]},
                "prepare tab": {"label": "Prepare tab", "keys": ["ctrl", "1"]},
                "preview tab": {"label": "Preview tab", "keys": ["ctrl", "2"]},
                "arrange objects": {"label": "Arrange all", "keys": ["a"]},
                "export g code": {"label": "Export G-code", "keys": ["ctrl", "g"]},
                "center view": {"label": "Center view", "keys": ["c"]},
            },
        },
        {
            "name": "Excel",
            "program": "excel.exe",
            "gestures": {
                "THUMBS_UP": {"label": "AutoSum", "keys": ["alt", "="]},
                "THUMBS_DOWN": {"label": "Undo", "keys": ["ctrl", "z"]},
                "ROCK": {"label": "Toggle Filter", "keys": ["ctrl", "shift", "l"]},
                "SHAKA": {"label": "Bold", "keys": ["ctrl", "b"]},
                "THREE": {"label": "Insert Chart", "keys": ["alt", "f1"]},
                "SWIPE_LEFT": {"label": "Next Sheet", "keys": ["ctrl", "pagedown"]},
                "SWIPE_RIGHT": {"label": "Prev Sheet", "keys": ["ctrl", "pageup"]},
            },
            "voice_commands": {
                "auto sum": {"label": "AutoSum", "keys": ["alt", "="]},
                "insert chart": {"label": "Insert Chart", "keys": ["alt", "f1"]},
                "toggle filter": {"label": "Toggle Filter", "keys": ["ctrl", "shift", "l"]},
                "next sheet": {"label": "Next Sheet", "keys": ["ctrl", "pagedown"]},
                "previous sheet": {"label": "Prev Sheet", "keys": ["ctrl", "pageup"]},
                "bold text": {"label": "Bold", "keys": ["ctrl", "b"]},
                "find cell": {"label": "Find", "keys": ["ctrl", "f"]},
            },
        },
        {
            "name": "Antigravity",
            "program": "antigravity.exe",
            "title_contains": "antigravity",
            "gestures": {
                "THUMBS_UP": {"label": "Accept changes", "keys": ["alt", "enter"]},
                "THUMBS_DOWN": {"label": "Stop agent", "keys": ["esc"]},
                "ROCK": {"label": "Toggle terminal", "keys": ["ctrl", "`"]},
                "SHAKA": {"label": "Agent chat", "keys": ["ctrl", "l"]},
                "THREE": {"label": "Save file", "keys": ["ctrl", "s"]},
                "SWIPE_LEFT": {"label": "Next editor", "keys": ["ctrl", "pagedown"]},
                "SWIPE_RIGHT": {"label": "Prev editor", "keys": ["ctrl", "pageup"]},
            },
            "voice_commands": {
                "new chat": {"label": "Agent Chat (Ctrl+L)", "keys": ["ctrl", "l"]},
                "toggle terminal": {"label": "Toggle Terminal", "keys": ["ctrl", "`"]},
                "accept changes": {"label": "Accept (Alt+Enter)", "keys": ["alt", "enter"]},
                "stop agent": {"label": "Stop Agent (Esc)", "keys": ["esc"]},
            },
        },
        {
            "name": "PowerPoint",
            "program": "powerpnt.exe",
            "gestures": {"BOTH_PEACE": {"label": "Start slide show", "keys": ["f5"]}},
            "voice_commands": {
                "start slide show": {"label": "Start Slide Show", "keys": ["f5"]},
                "next slide": {"label": "Next Slide", "keys": ["right"]},
                "previous slide": {"label": "Previous Slide", "keys": ["left"]},
            },
        },
        {
            "name": "Google Slides",
            "title_contains": "google slides",
            "gestures": {"BOTH_PEACE": {"label": "Start presenting", "keys": ["ctrl", "f5"]}},
            "voice_commands": {
                "start presenting": {"label": "Start Presenting", "keys": ["ctrl", "f5"]},
                "next slide": {"label": "Next Slide", "keys": ["right"]},
                "previous slide": {"label": "Previous Slide", "keys": ["left"]},
            },
        },
        {
            "name": "Teams",
            "program": ["ms-teams.exe", "teams.exe"],
            "gestures": {
                "ROCK": {"label": "Mic mute", "keys": ["ctrl", "shift", "m"]},
                "SHAKA": {"label": "Camera", "keys": ["ctrl", "shift", "o"]},
                "THREE": {"label": "Raise hand", "keys": ["ctrl", "shift", "k"]},
            },
            "voice_commands": {
                "mute mic": {"label": "Mic Mute", "keys": ["ctrl", "shift", "m"]},
                "toggle camera": {"label": "Toggle Camera", "keys": ["ctrl", "shift", "o"]},
                "raise hand": {"label": "Raise Hand", "keys": ["ctrl", "shift", "k"]},
            },
        },
        {
            "name": "Zoom",
            "program": "zoom.exe",
            "gestures": {
                "ROCK": {"label": "Mic mute", "keys": ["alt", "a"]},
                "SHAKA": {"label": "Camera", "keys": ["alt", "v"]},
                "THREE": {"label": "Raise hand", "keys": ["alt", "y"]},
            },
            "voice_commands": {
                "mute mic": {"label": "Mic Mute", "keys": ["alt", "a"]},
                "toggle camera": {"label": "Toggle Camera", "keys": ["alt", "v"]},
                "raise hand": {"label": "Raise Hand", "keys": ["alt", "y"]},
            },
        },
        {
            "name": "YouTube",
            "title_contains": "youtube",
            "gestures": {
                "THREE": {"label": "Play/Pause", "keys": ["k"]},
                "SWIPE_LEFT": {"label": "Forward 10s", "keys": ["l"]},
                "SWIPE_RIGHT": {"label": "Back 10s", "keys": ["j"]},
                "BOTH_PEACE": {"label": "Full screen", "keys": ["f"]},
            },
            "voice_commands": {
                "play pause": {"label": "Play / Pause", "keys": ["k"]},
                "skip forward": {"label": "Forward 10s", "keys": ["l"]},
                "skip back": {"label": "Back 10s", "keys": ["j"]},
                "full screen": {"label": "Full Screen", "keys": ["f"]},
            },
        },
        {
            "name": "Spotify",
            "program": "spotify.exe",
            "gestures": {
                "SWIPE_LEFT": {"label": "Next song", "keys": ["nexttrack"]},
                "SWIPE_RIGHT": {"label": "Previous song", "keys": ["prevtrack"]},
            },
            "voice_commands": {
                "next song": {"label": "Next Song", "keys": ["nexttrack"]},
                "previous song": {"label": "Previous Song", "keys": ["prevtrack"]},
            },
        },
        {
            "name": "Web Browser",
            "program": ["chrome.exe", "msedge.exe", "firefox.exe"],
            "gestures": {
                "SWIPE_LEFT": {"label": "Next tab", "keys": ["ctrl", "tab"]},
                "SWIPE_RIGHT": {"label": "Prev tab", "keys": ["ctrl", "shift", "tab"]},
                "BOTH_L": {"label": "New tab", "keys": ["ctrl", "t"]},
                "THUMBS_DOWN": {"label": "Back", "keys": ["alt", "left"]},
            },
            "voice_commands": {
                "new tab": {"label": "New Tab", "keys": ["ctrl", "t"]},
                "close tab": {"label": "Close Tab", "keys": ["ctrl", "w"]},
                "next tab": {"label": "Next Tab", "keys": ["ctrl", "tab"]},
                "previous tab": {"label": "Previous Tab", "keys": ["ctrl", "shift", "tab"]},
                "refresh page": {"label": "Refresh", "keys": ["ctrl", "r"]},
                "go back": {"label": "Back", "keys": ["alt", "left"]},
            },
        },
    ],
}

HAND_MOUSE_CHEAT_SHEET = [
    ("Open Hand", "Move cursor smoothly (1-Euro filter)"),
    ("Thumb + Index Pinch", "Left Click / Drag (or Select in SolidWorks)"),
    ("Thumb + Middle Pinch", "Right Click"),
    ("Thumb + Ring Pinch", "Middle Click / Drag (3D Rotate in SolidWorks!)"),
    ("Index + Middle Together", "Smooth Scroll Up / Down"),
    ("Fist (Mouse Hand)", "Pause cursor movement"),
    ("Command Hand (2nd Hand)", "Steady Click/Drag + Fist = Ctrl (Pan / Add Select)"),
    ("Pinch Both Hands", "Zoom In / Out (Apart = In, Together = Out)"),
    ("Both Fists (Hold 1s)", "Toggle Hand Mouse ON / OFF"),
    ("Thumbs Up / Down (Hold)", "Volume Up/Down (or Zoom Fit / Esc in SolidWorks)"),
    ("Rock / Shaka / Three", "Mute / Start Menu / Play-Pause (App-aware!)"),
    ("Swipes & Both-Hand Poses", "Switch Tabs, Screenshot, Task View, Show Desktop"),
    ("Presentation Mode", "Point = Laser Pointer, Point + Pinch = Draw on Screen!"),
]

# Tuning constants from Hand Mouse Pro
STEADY_DELAY = 0.25
ZOOM_STEP = 0.04
SWIPE_HANDS = 1.4
SWIPE_WINDOW = 0.6
SWIPE_COOLDOWN = 0.5
SWIPE_RETURN_BLOCK = 1.2
SWIPE_GAP = 0.25
POINT_DELAY = 0.15
HOLD_SECONDS = 0.6
TWO_HAND_HOLD = 1.0
REPEAT_SECONDS = 0.10
GRACE_SECONDS = 0.25
LASER_GRACE = 0.4
THUMB_MARGIN = 0.25
THUMB_OUT = 0.6
THUMB_IN = 0.45
PEACE_SPREAD = 0.45
REGION_X = (0.20, 0.80)
REGION_Y = (0.15, 0.65)
SCROLL_UNIT = 120 if IS_WINDOWS else 1
TAKEOVER_PX = 25
TAKEOVER_SECONDS = 1.5

WRIST = 0
THUMB_TIP = 4
INDEX_MCP, INDEX_PIP, INDEX_TIP = 5, 6, 8
MIDDLE_MCP, MIDDLE_PIP, MIDDLE_TIP = 9, 10, 12
RING_PIP, RING_TIP = 14, 16
PINKY_PIP, PINKY_TIP = 18, 20
NON_THUMB = [0] + list(range(5, 21))

HAND_CONNECTIONS = [
    (0, 1), (1, 2), (2, 3), (3, 4),
    (0, 5), (5, 6), (6, 7), (7, 8),
    (5, 9), (9, 10), (10, 11), (11, 12),
    (9, 13), (13, 14), (14, 15), (15, 16),
    (13, 17), (0, 17), (17, 18), (18, 19), (19, 20),
]

GWL_EXSTYLE = -20
WS_EX_LAYERED, WS_EX_TRANSPARENT = 0x80000, 0x20
WS_EX_TOOLWINDOW, WS_EX_NOACTIVATE = 0x80, 0x08000000
SWP_NOZORDER, SWP_NOACTIVATE, SWP_SHOWWINDOW = 0x4, 0x10, 0x40


def load_hand_mouse_settings() -> dict:
    settings = json.loads(json.dumps(DEFAULT_SETTINGS))
    default_names = [p["name"] for p in DEFAULT_SETTINGS["profiles"]]
    if not os.path.exists(SETTINGS_PATH):
        try:
            data = json.loads(json.dumps(DEFAULT_SETTINGS))
            data["_known_profiles"] = default_names
            with open(SETTINGS_PATH, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2)
        except OSError:
            pass
        return settings
    try:
        with open(SETTINGS_PATH, "r", encoding="utf-8") as f:
            user = json.load(f)
    except Exception:
        return settings
    for key, value in user.items():
        if key in ("global", "global_voice", "presentation") and isinstance(value, dict):
            settings[key].update(value)
        elif key != "profiles":
            settings[key] = value

    # Merge user profiles with any new built-in profiles & default voice_commands
    user_profiles = user.get("profiles") if isinstance(user.get("profiles"), list) else []
    by_name = {p.get("name"): p for p in user_profiles if isinstance(p, dict) and p.get("name")}
    merged_profiles = list(user_profiles)
    changed = False
    for dp in DEFAULT_SETTINGS["profiles"]:
        pname = dp["name"]
        if pname not in by_name:
            merged_profiles.append(json.loads(json.dumps(dp)))
            changed = True
        else:
            up = by_name[pname]
            if "voice_commands" in dp:
                vc = dict(dp["voice_commands"])
                vc.update(up.get("voice_commands") or {})
                if vc != up.get("voice_commands"):
                    up["voice_commands"] = vc
                    changed = True
    settings["profiles"] = merged_profiles
    if changed:
        try:
            with open(SETTINGS_PATH, "w", encoding="utf-8") as f:
                json.dump(settings, f, indent=2)
        except OSError:
            pass
    return settings


def actions_for(settings: dict, profile: Optional[dict]) -> dict:
    acts = dict(settings.get("global") or {})
    if profile:
        acts.update(profile.get("gestures") or {})
    return acts


def as_key_list(value) -> List[str]:
    if not value:
        return []
    return [value] if isinstance(value, str) else list(value)


def foreground_window() -> Optional[dict]:
    if not IS_WINDOWS:
        return None
    hwnd = user32.GetForegroundWindow()
    if not hwnd:
        return None
    n = user32.GetWindowTextLengthW(hwnd)
    title = ctypes.create_unicode_buffer(n + 1)
    user32.GetWindowTextW(hwnd, title, n + 1)
    cls = ctypes.create_unicode_buffer(256)
    user32.GetClassNameW(hwnd, cls, 256)
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    program = ""
    hproc = kernel32.OpenProcess(0x1000, False, pid.value)
    if hproc:
        size = wintypes.DWORD(1024)
        path = ctypes.create_unicode_buffer(1024)
        if kernel32.QueryFullProcessImageNameW(hproc, 0, path, ctypes.byref(size)):
            program = os.path.basename(path.value).lower()
        kernel32.CloseHandle(hproc)
    rect = wintypes.RECT()
    user32.GetWindowRect(hwnd, ctypes.byref(rect))
    return {
        "program": program,
        "title": title.value,
        "class": cls.value,
        "rect": (rect.left, rect.top, rect.right, rect.bottom),
    }


def match_profile(win: Optional[dict], profiles: Optional[list]) -> Optional[dict]:
    if not win:
        return None
    for p in profiles or []:
        if not isinstance(p, dict):
            continue
        progs, titles = p.get("program"), p.get("title_contains")
        if not progs and not titles:
            continue
        if progs:
            progs = [progs] if isinstance(progs, str) else progs
            if win["program"] not in [x.lower() for x in progs]:
                continue
        if titles:
            titles = [titles] if isinstance(titles, str) else titles
            if not any(t.lower() in win["title"].lower() for t in titles):
                continue
        return p
    return None


def covers_monitor(rect: Tuple[int, int, int, int], monitors: List[Tuple[int, int, int, int]]) -> bool:
    l, t, r, b = rect
    return any(l <= m[0] + 2 and t <= m[1] + 2 and r >= m[2] - 2 and b >= m[3] - 2 for m in monitors)


def detect_presenting(win: Optional[dict], monitors: List[Tuple[int, int, int, int]]) -> Optional[str]:
    if not win:
        return None
    title = win["title"].lower()
    if win["program"] == "powerpnt.exe" and (
        win["class"] == "screenClass" or "slide show" in title or "presenter view" in title
    ):
        return "PowerPoint"
    if "google slides" in title and covers_monitor(win["rect"], monitors):
        return "Google Slides"
    return None


def monitor_of(rect, monitors, fallback):
    cx, cy = (rect[0] + rect[2]) / 2, (rect[1] + rect[3]) / 2
    for m in monitors:
        if m[0] <= cx < m[2] and m[1] <= cy < m[3]:
            return m
    return fallback


class WindowsMouse:
    LEFTDOWN, LEFTUP = 0x0002, 0x0004
    RIGHTDOWN, RIGHTUP = 0x0008, 0x0010
    MIDDLEDOWN, MIDDLEUP = 0x0020, 0x0040
    WHEEL = 0x0800
    MOVE, ABSOLUTE, VIRTUALDESK = 0x0001, 0x8000, 0x4000

    def __init__(self):
        self.user32 = ctypes.windll.user32
        self.buttons_down = 0

    def monitors(self) -> List[Tuple[int, int, int, int]]:
        found = []
        proc_type = ctypes.WINFUNCTYPE(
            ctypes.c_int, wintypes.HANDLE, wintypes.HDC, ctypes.POINTER(wintypes.RECT), wintypes.LPARAM
        )

        def callback(hmon, hdc, rect, data):
            r = rect.contents
            found.append((r.left, r.top, r.right, r.bottom))
            return 1

        self.user32.EnumDisplayMonitors(None, None, proc_type(callback), 0)
        return found

    def position(self) -> Tuple[int, int]:
        pt = wintypes.POINT()
        self.user32.GetCursorPos(ctypes.byref(pt))
        return pt.x, pt.y

    def move(self, x: float, y: float):
        if self.buttons_down:
            vx = self.user32.GetSystemMetrics(76)
            vy = self.user32.GetSystemMetrics(77)
            vw = self.user32.GetSystemMetrics(78)
            vh = self.user32.GetSystemMetrics(79)
            nx = int(round((x - vx) * 65535 / max(vw - 1, 1)))
            ny = int(round((y - vy) * 65535 / max(vh - 1, 1)))
            self._event(self.MOVE | self.ABSOLUTE | self.VIRTUALDESK, dx=nx, dy=ny)
        else:
            self.user32.SetCursorPos(int(x), int(y))

    def _event(self, flags, data=0, dx=0, dy=0):
        self.user32.mouse_event(flags, dx, dy, data, 0)

    def down(self):
        self.buttons_down += 1
        self._event(self.LEFTDOWN)

    def up(self):
        self._event(self.LEFTUP)
        self.buttons_down = max(0, self.buttons_down - 1)

    def middle_down(self):
        self.buttons_down += 1
        self._event(self.MIDDLEDOWN)

    def middle_up(self):
        self._event(self.MIDDLEUP)
        self.buttons_down = max(0, self.buttons_down - 1)

    def right_click(self):
        self._event(self.RIGHTDOWN)
        self._event(self.RIGHTUP)

    def scroll(self, amount):
        self._event(self.WHEEL, int(amount))


def target_rect(monitors, choice):
    if choice == 0:
        return (
            min(m[0] for m in monitors),
            min(m[1] for m in monitors),
            max(m[2] for m in monitors),
            max(m[3] for m in monitors),
        )
    return monitors[choice - 1]


def _ip(p) -> Tuple[int, int]:
    return int(p[0]), int(p[1])


def draw_hand(frame: np.ndarray, pts: np.ndarray, color: Tuple[int, int, int], thickness: int = 2):
    for a, b in HAND_CONNECTIONS:
        cv2.line(frame, _ip(pts[a]), _ip(pts[b]), color, thickness)
    for p in pts:
        cv2.circle(frame, _ip(p), thickness + 1, (0, 128, 255), -1)


def run_action(action: dict) -> Optional[str]:
    label = action.get("label", "?")
    try:
        keys = as_key_list(action.get("keys"))
        if keys:
            pyautogui.hotkey(*keys)
        if action.get("type"):
            pyautogui.write(str(action["type"]), interval=0.01)
        if action.get("open"):
            target = str(action["open"]).strip()
            if re.match(r"^[a-zA-Z0-9.-]+\.(com|org|net|io|ai|app|dev)(/.*)?$", target) and "://" not in target:
                target = "https://" + target
            try:
                os.startfile(target)
            except Exception:
                import subprocess
                subprocess.Popen(target, shell=True)
    except Exception as e:
        print(f"[HandMouse] Could not run '{label}': {e}")
    return action.get("do")


def zoom_wheel(mouse: WindowsMouse, steps: int, mods=("ctrl",)):
    mods = list(mods)
    for k in mods:
        pyautogui.keyDown(k)
    try:
        mouse.scroll(steps * SCROLL_UNIT)
    finally:
        for k in reversed(mods):
            pyautogui.keyUp(k)


class Hand:
    def __init__(self, pts: np.ndarray):
        self.pts = pts
        self.size = float(np.linalg.norm(pts[WRIST] - pts[MIDDLE_MCP]) + 1e-6)
        self.index_up = self.finger_up(INDEX_TIP, INDEX_PIP)
        self.middle_up = self.finger_up(MIDDLE_TIP, MIDDLE_PIP)
        self.ring_up = self.finger_up(RING_TIP, RING_PIP)
        self.pinky_up = self.finger_up(PINKY_TIP, PINKY_PIP)
        self.curled = not (self.index_up or self.middle_up or self.ring_up or self.pinky_up)
        self.is_open = self.index_up and self.middle_up and self.ring_up and self.pinky_up
        self.d_thumb_index = self.dist(THUMB_TIP, INDEX_TIP)
        self.d_thumb_middle = self.dist(THUMB_TIP, MIDDLE_TIP)
        self.d_thumb_ring = self.dist(THUMB_TIP, RING_TIP)
        thumb_reach = self.dist(THUMB_TIP, INDEX_MCP)
        self.thumb_out = thumb_reach > THUMB_OUT
        self.index_only = self.index_up and not self.middle_up and not self.ring_up and not self.pinky_up
        self.is_l = self.index_only and self.thumb_out
        self.is_point = self.index_only and thumb_reach < THUMB_IN
        self.is_peace = (
            self.index_up
            and self.middle_up
            and not self.ring_up
            and not self.pinky_up
            and self.dist(INDEX_TIP, MIDDLE_TIP) > PEACE_SPREAD
        )
        self.pinch_point = (pts[THUMB_TIP] + pts[INDEX_TIP]) / 2
        self.pose = self._command_pose()

    def dist(self, a: int, b: int) -> float:
        return float(np.linalg.norm(self.pts[a] - self.pts[b]) / self.size)

    def finger_up(self, tip: int, pip: int) -> bool:
        return self.dist(WRIST, tip) > self.dist(WRIST, pip)

    def _command_pose(self) -> Optional[str]:
        others_y = self.pts[NON_THUMB, 1]
        thumb_y = self.pts[THUMB_TIP][1]
        margin = THUMB_MARGIN * self.size
        if self.curled and thumb_y < others_y.min() - margin:
            return "THUMBS_UP"
        if self.curled and thumb_y > others_y.max() + margin:
            return "THUMBS_DOWN"
        if self.index_up and self.pinky_up and not self.middle_up and not self.ring_up:
            return "ROCK"
        if self.pinky_up and not self.index_up and not self.middle_up and not self.ring_up and self.thumb_out:
            return "SHAKA"
        if self.index_up and self.middle_up and self.ring_up and not self.pinky_up:
            return "THREE"
        return None


def fingers_up(hd: Hand) -> int:
    return int(hd.index_up) + int(hd.middle_up) + int(hd.ring_up) + int(hd.pinky_up)


def pinch_vals(hd: Hand, ring_enabled: bool = True) -> Tuple[float, float, float]:
    ring = hd.d_thumb_ring if (ring_enabled and hd.index_up and hd.middle_up) else 9.0
    d = (hd.d_thumb_index, hd.d_thumb_middle, ring)
    k = min(range(3), key=d.__getitem__)
    return tuple(v if i == k else 9.0 for i, v in enumerate(d))


TWO_HAND_HOLDS = [
    ("BOTH_L", lambda hd: hd.is_l),
    ("BOTH_POINT", lambda hd: hd.is_point),
    ("BOTH_PEACE", lambda hd: hd.is_peace),
]


class _LowPass:
    def __init__(self):
        self.y = None

    def __call__(self, x, alpha):
        self.y = x if self.y is None else alpha * x + (1 - alpha) * self.y
        return self.y


class ScalarOneEuroFilter:
    def __init__(self, min_cutoff=1.0, beta=0.007, d_cutoff=1.0):
        self.min_cutoff, self.beta, self.d_cutoff = min_cutoff, beta, d_cutoff
        self.x_filt, self.dx_filt = _LowPass(), _LowPass()
        self.t_prev = None

    @staticmethod
    def _alpha(cutoff, dt):
        tau = 1.0 / (2 * math.pi * cutoff)
        return 1.0 / (1.0 + tau / dt)

    def __call__(self, x, t):
        if self.t_prev is None:
            self.t_prev = t
            self.dx_filt(0.0, 1.0)
            return self.x_filt(x, 1.0)
        dt = max(t - self.t_prev, 1e-6)
        self.t_prev = t
        dx = (x - self.x_filt.y) / dt
        edx = self.dx_filt(dx, self._alpha(self.d_cutoff, dt))
        cutoff = self.min_cutoff + self.beta * abs(edx)
        return self.x_filt(x, self._alpha(cutoff, dt))


class Hysteresis:
    def __init__(self, on: float, off: float):
        self.on, self.off, self.active = on, off, False

    def update(self, value: float):
        prev = self.active
        if not self.active and value < self.on:
            self.active = True
        elif self.active and value > self.off:
            self.active = False
        return self.active, (self.active and not prev), (prev and not self.active)

    def reset(self):
        self.active = False


class GestureTimer:
    def __init__(self, hold: float, repeat_every: float, grace: float):
        self.hold, self.repeat_every, self.grace = hold, repeat_every, grace
        self.reset()

    def reset(self):
        self.pose = None
        self.start = self.last_fire = self.last_seen = 0.0
        self.fired = False

    def _progress(self, now: float) -> float:
        return 1.0 if self.fired else min((now - self.start) / self.hold, 1.0)

    def update(self, pose: Optional[str], now: float, repeat: bool):
        if pose is None and self.pose is not None and now - self.last_seen < self.grace:
            return self.pose, False, self._progress(now)
        if pose != self.pose:
            self.reset()
            self.pose, self.start = pose, now
        if pose is None:
            return None, False, 0.0
        self.last_seen = now
        if now - self.start < self.hold:
            return pose, False, self._progress(now)
        if not self.fired:
            self.fired, self.last_fire = True, now
            return pose, True, 1.0
        if repeat and now - self.last_fire >= self.repeat_every:
            self.last_fire = now
            return pose, True, 1.0
        return pose, False, 1.0


class SwipeDetector:
    def __init__(self, distance: float = SWIPE_HANDS):
        self.distance = float(distance)
        self.hist = deque()
        self.last_t = 0.0
        self.ready_at = 0.0
        self.blocked = None
        self.blocked_until = 0.0
        self.progress = 0.0

    def reset(self):
        self.hist.clear()
        self.progress = 0.0

    def update(self, now, xs, ys, sizes, open_ok=True):
        if self.hist and now - self.last_t > SWIPE_GAP:
            self.hist.clear()
        self.last_t = now
        self.hist.append((now, tuple(xs), tuple(ys), bool(open_ok)))
        while now - self.hist[0][0] > SWIPE_WINDOW:
            self.hist.popleft()
        self.progress = 0.0
        if len(self.hist) < 3:
            return None

        open_share = sum(e[3] for e in self.hist) / len(self.hist)
        score = {}
        for direction in ("SWIPE_LEFT", "SWIPE_RIGHT"):
            worst = 9.0
            for i in range(len(xs)):
                px = [e[1][i] for e in self.hist]
                py = [e[2][i] for e in self.hist]
                if direction == "SWIPE_LEFT":
                    k = max(range(len(px)), key=px.__getitem__)
                    travel = px[k] - xs[i]
                else:
                    k = min(range(len(px)), key=px.__getitem__)
                    travel = xs[i] - px[k]
                rise = abs(ys[i] - py[k])
                ratio = travel / (self.distance * sizes[i])
                if travel <= 0 or rise > travel * 0.8:
                    ratio = 0.0
                worst = min(worst, ratio)
            score[direction] = worst

        direction = max(score, key=score.get)
        self.progress = min(score[direction], 1.0)
        if (
            score[direction] < 1.0
            or open_share < 0.5
            or now < self.ready_at
            or (direction == self.blocked and now < self.blocked_until)
        ):
            return None
        self.ready_at = now + SWIPE_COOLDOWN
        self.blocked = "SWIPE_RIGHT" if direction == "SWIPE_LEFT" else "SWIPE_LEFT"
        self.blocked_until = now + SWIPE_RETURN_BLOCK
        self.hist.clear()
        self.progress = 0.0
        return direction


class CropTracker:
    SPOTS = [(0.5, 0.45), (0.25, 0.45), (0.75, 0.45)]

    def __init__(self, zoom_factor: float):
        self.zoom = max(1.0, float(zoom_factor))
        self.c = None
        self.last_seen = 0.0
        self.scan_i = 0
        self.next_scan = 0.0
        self.box = (0, 0, 1, 1)

    def crop(self, frame: np.ndarray):
        h, w = frame.shape[:2]
        cw, ch = int(w / self.zoom), int(h / self.zoom)
        if self.c is None:
            self.c = [w / 2, h / 2]
        x0 = int(min(max(self.c[0] - cw / 2, 0), w - cw))
        y0 = int(min(max(self.c[1] - ch / 2, 0), h - ch))
        self.box = (x0, y0, cw, ch)
        return frame[y0 : y0 + ch, x0 : x0 + cw], x0, y0

    def update(self, points, now: float, w: int, h: int):
        if points:
            tx = sum(p[0] for p in points) / len(points)
            ty = sum(p[1] for p in points) / len(points)
            self.c[0] += (tx - self.c[0]) * 0.15
            self.c[1] += (ty - self.c[1]) * 0.15
            self.last_seen = now
        elif now - self.last_seen > 1.5 and now >= self.next_scan:
            sx, sy = self.SPOTS[self.scan_i % len(self.SPOTS)]
            self.scan_i += 1
            self.c = [sx * w, sy * h]
            self.next_scan = now + 0.5


class HotkeyWatcher:
    COMBOS = {
        "present": (0x11, 0x12, 0x50),  # Ctrl+Alt+P
        "pause": (0x11, 0x12, 0x48),    # Ctrl+Alt+H
        "clear": (0x11, 0x12, 0x43),    # Ctrl+Alt+C
    }

    def __init__(self):
        self.down = {k: False for k in self.COMBOS}

    def poll(self) -> List[str]:
        if not IS_WINDOWS:
            return []
        fired = []
        for name, keys in self.COMBOS.items():
            pressed = all(user32.GetAsyncKeyState(k) & 0x8000 for k in keys)
            if pressed and not self.down[name]:
                fired.append(name)
            self.down[name] = pressed
        return fired


class HandMouseOverlay:
    """
    Transparent, click-through overlay spanning all monitors for Laser Pointer,
    On-Screen Drawing (Ink), and Toasts. Safely driven on the main Tkinter thread.
    """

    KEY = "#010101"

    def __init__(self, master_root, bounds, laser_color="#ff2020", pen_color="#ffd000"):
        import tkinter as tk

        L, T, R, B = bounds
        self.ox, self.oy = L, T
        self.win = tk.Toplevel(master_root)
        self.win.title("Astro™ Overlay")
        self.win.overrideredirect(True)
        self.win.attributes("-topmost", True)
        self.win.configure(bg=self.KEY)
        self.win.attributes("-transparentcolor", self.KEY)
        self.win.geometry(f"{R - L}x{B - T}+{L}+{T}")
        self.laser_color = self._color(laser_color, "#ff2020")
        self.pen_color = self._color(pen_color, "#ffd000")
        self.canvas = tk.Canvas(self.win, bg=self.KEY, highlightthickness=0, bd=0)
        self.canvas.pack(fill="both", expand=True)
        self.win.update_idletasks()
        hwnd = user32.GetParent(self.win.winfo_id()) or self.win.winfo_id()
        ex = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
        user32.SetWindowLongW(
            hwnd,
            GWL_EXSTYLE,
            ex | WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE,
        )
        user32.SetWindowPos(
            hwnd, None, L, T, R - L, B - T, SWP_NOZORDER | SWP_NOACTIVATE | SWP_SHOWWINDOW
        )
        self.last_pen = None
        self.laser_drawn = None
        self.toast_until = 0.0

    def _color(self, color, fallback):
        try:
            self.win.winfo_rgb(color)
            return color
        except Exception:
            return fallback

    def set_laser(self, pos):
        key = None if pos is None else (int(pos[0]), int(pos[1]))
        if key == self.laser_drawn:
            return
        self.laser_drawn = key
        c = self.canvas
        c.delete("laser")
        if key is None:
            return
        x, y = key[0] - self.ox, key[1] - self.oy
        c.create_oval(x - 20, y - 20, x + 20, y + 20, outline=self.laser_color, width=3, tags="laser")
        c.create_oval(x - 10, y - 10, x + 10, y + 10, fill=self.laser_color, outline="", tags="laser")

    def pen_to(self, pos):
        x, y = pos[0] - self.ox, pos[1] - self.oy
        if self.last_pen is not None:
            self.canvas.create_line(
                self.last_pen[0], self.last_pen[1], x, y,
                fill=self.pen_color, width=6, capstyle="round", tags="ink",
            )
        self.last_pen = (x, y)

    def pen_up(self):
        self.last_pen = None

    def clear_ink(self):
        self.canvas.delete("ink")
        self.last_pen = None

    def toast(self, text, pos, now):
        c = self.canvas
        c.delete("toast")
        x, y = pos[0] - self.ox, pos[1] - self.oy
        t = c.create_text(x, y, text=text, fill="white", font=("Segoe UI", 16, "bold"), tags="toast")
        x1, y1, x2, y2 = c.bbox(t)
        c.create_rectangle(x1 - 14, y1 - 8, x2 + 14, y2 + 8, fill="#202020", outline="#505050", tags="toast")
        c.tag_raise(t)
        self.toast_until = now + 1.2

    def check_toast_expiry(self, now):
        if self.toast_until and now > self.toast_until:
            self.canvas.delete("toast")
            self.toast_until = 0.0

    def close(self):
        try:
            self.win.destroy()
        except Exception:
            pass


class HandMouseEngine:
    """
    Stateful Hand Mouse Pro engine embedded into the Kinect v2 Studio pipeline.
    Call `process_frame(frame_bgr, ...)` on each Kinect color frame.
    """

    def __init__(
        self,
        overlay_callback: Optional[Callable[[dict], None]] = None,
        on_state_change: Optional[Callable[[bool, bool, str], None]] = None,
    ):
        self.settings = load_hand_mouse_settings()
        self.overlay_callback = overlay_callback
        self.on_state_change = on_state_change

        self.mouse = WindowsMouse()
        self.monitors = sorted(self.mouse.monitors(), key=lambda m: (m[0], m[1]))
        if not self.monitors:
            self.monitors = [(0, 0, 1920, 1080)]
        self.primary = next((m for m in self.monitors if m[0] == 0 and m[1] == 0), self.monitors[0])
        self.monitor_choice = 0  # 0 = all monitors, 1..N = specific monitor
        self.target = target_rect(self.monitors, self.monitor_choice)

        # Runtime configuration
        self.active = True  # Master enable (starts ON; toggled by UI, voice, Ctrl+Alt+H, or both fists)
        self.two_hand_only = False  # False = single-hand active anytime + two-hand Pro active when 2 hands shown
        self.invert_x = False  # Preview is already flipped when Un-Mirror is ON; toggle if needed
        self.invert_y = False  # Invert vertical Hand Mouse / laser axis if needed
        self.gesture_wake_enabled = True  # Watch for Both Fists (hold 1s) even when Hand Mouse is OFF
        self._wake_frame_skip = 0
        self._fists_cooldown_until = 0.0
        self.commands_on = True
        self.steady_on = True
        self.far_mode = bool(self.settings.get("far_mode", False))
        self.far_zoom = float(self.settings.get("far_zoom", 2.5))
        self.mouse_side = str(self.settings.get("mouse_hand", "right")).lower()
        if self.mouse_side not in ("right", "left"):
            self.mouse_side = "right"
        self.ring_middle = bool(self.settings.get("ring_pinch_middle", True))
        self.pinch_on = 0.22
        self.pinch_off = 0.32
        self.scroll_speed = 80.0
        self.min_cutoff = 1.0
        self.beta = 0.007
        self.laser_gain = float(self.settings.get("laser_gain", 0.18))
        rx = self.settings.get("region_x", list(REGION_X))
        ry = self.settings.get("region_y", list(REGION_Y))
        self.region_x: Tuple[float, float] = (float(rx[0]), float(rx[1]))
        self.region_y: Tuple[float, float] = (float(ry[0]), float(ry[1]))
        self.show_toasts = bool(self.settings.get("show_toasts", True))
        self.swipe_distance = float(self.settings.get("swipe_distance", SWIPE_HANDS))
        self.volume_speed = max(1, min(5, int(self.settings.get("volume_speed", 3))))
        self.pres_acts = self.settings.get("presentation") or {}

        # MediaPipe HandLandmarker
        if not os.path.exists(MODEL_PATH):
            raise FileNotFoundError(f"Hand Mouse model missing at {MODEL_PATH}")
        with open(MODEL_PATH, "rb") as f:
            model_bytes = f.read()
        options = vision.HandLandmarkerOptions(
            base_options=mp_python.BaseOptions(model_asset_buffer=model_bytes),
            running_mode=vision.RunningMode.VIDEO,
            num_hands=2,
            min_hand_detection_confidence=0.40,
            min_hand_presence_confidence=0.40,
            min_tracking_confidence=0.40,
        )
        self.landmarker = vision.HandLandmarker.create_from_options(options)
        self.crop = CropTracker(self.far_zoom)

        self.hotkeys = HotkeyWatcher()
        self.filt_x = ScalarOneEuroFilter(self.min_cutoff, self.beta)
        self.filt_y = ScalarOneEuroFilter(self.min_cutoff, self.beta)
        self.left_pinch = Hysteresis(self.pinch_on, self.pinch_off)
        self.right_pinch = Hysteresis(self.pinch_on, self.pinch_off)
        self.middle_pinch = Hysteresis(self.pinch_on, self.pinch_off)
        self.steady_left = Hysteresis(self.pinch_on, self.pinch_off)
        self.steady_right = Hysteresis(self.pinch_on, self.pinch_off)
        self.pen_pinch = Hysteresis(self.pinch_on, self.pinch_off)
        self.gesture = GestureTimer(HOLD_SECONDS, REPEAT_SECONDS, GRACE_SECONDS)
        self.two_timer = GestureTimer(TWO_HAND_HOLD, REPEAT_SECONDS, GRACE_SECONDS)
        self.swipe1 = SwipeDetector(self.swipe_distance)
        self.swipe2 = SwipeDetector(self.swipe_distance + 0.4)

        self.state = {
            "mouse_down": False,
            "middle_down": False,
            "held_mods": [],
            "steady": None,
            "steady_t": 0.0,
            "mouse_block": False,
            "steady_block": False,
        }
        self.last_right_click = 0.0
        self.scroll_ref_y = None
        self.scroll_acc = 0.0
        self.zoom_active = False
        self.zoom_ref = 0.0
        self.flash_text, self.flash_until = "", 0.0
        self.last_cmd_src = None
        self.hud_hands: List[Tuple[float, float, str, bool]] = []
        self.last_pos = None
        self.takeover_until = 0.0
        self.t0 = time.monotonic()
        self.last_ts = -1
        self.prev_t = time.time()

        # App / presentation state
        self.presenting = False
        self.pres_override = None
        self.pres_override_auto = False
        self.auto_pres = None
        self.cur_profile = None
        self.acts = actions_for(self.settings, None)
        self.app_name = ""
        self.pres_monitor = self.primary
        self.next_ctx = 0.0
        self.pointer_on = False
        self.point_since = None
        self.anchor = None
        self.last_point_t = 0.0
        self.laser_pos = None
        self.laser_fx = None
        self.laser_fy = None

        # Exposed status for GUI
        self.current_mode = "OFF"
        self.current_app = "Global"
        self.current_program = ""
        self.gesture_progress = 0.0
        self.on_context_change: Optional[Callable[[], None]] = None

    def set_active(self, enabled: bool):
        if self.active == enabled:
            return
        self.active = enabled
        self.release_all()
        self.gesture.reset()
        self.two_timer.reset()
        self.swipe1.reset()
        self.swipe2.reset()
        self._emit_overlay(toast="Hand Mouse ON" if self.active else "Hand Mouse OFF", laser=None, pen_up=True)
        if self.on_state_change:
            self.on_state_change(self.active, self.presenting, self.current_app)

    def set_monitor_choice(self, choice: int):
        if 0 <= choice <= len(self.monitors):
            self.monitor_choice = choice
            self.target = target_rect(self.monitors, choice)
            self.release_all()
            self.filt_x = ScalarOneEuroFilter(self.min_cutoff, self.beta)
            self.filt_y = ScalarOneEuroFilter(self.min_cutoff, self.beta)

    def set_mouse_hand(self, side: str):
        if side in ("right", "left"):
            self.mouse_side = side
            self.release_all()
            self.gesture.reset()
            self.filt_x = ScalarOneEuroFilter(self.min_cutoff, self.beta)
            self.filt_y = ScalarOneEuroFilter(self.min_cutoff, self.beta)

    def set_far_mode(self, enabled: bool, zoom_factor: Optional[float] = None):
        self.far_mode = enabled
        if zoom_factor is not None:
            self.far_zoom = max(1.0, float(zoom_factor))
            self.crop.zoom = self.far_zoom

    def set_smoothing(self, min_cutoff: float, beta: float):
        self.min_cutoff = max(0.2, float(min_cutoff))
        self.beta = max(0.001, float(beta))
        self.filt_x.min_cutoff = self.min_cutoff
        self.filt_x.beta = self.beta
        self.filt_y.min_cutoff = self.min_cutoff
        self.filt_y.beta = self.beta

    def set_control_region(
        self, cx: float, cy: float, width: float, height: float, save: bool = False
    ) -> Tuple[Tuple[float, float], Tuple[float, float]]:
        w_n = max(0.12, min(0.96, float(width)))
        h_n = max(0.12, min(0.96, float(height)))
        x0 = max(0.02, min(0.98 - w_n, float(cx) - w_n / 2.0))
        y0 = max(0.02, min(0.98 - h_n, float(cy) - h_n / 2.0))
        self.region_x = (x0, x0 + w_n)
        self.region_y = (y0, y0 + h_n)
        if save:
            self.settings["region_x"] = [round(self.region_x[0], 4), round(self.region_x[1], 4)]
            self.settings["region_y"] = [round(self.region_y[0], 4), round(self.region_y[1], 4)]
            self.save_settings()
        return self.region_x, self.region_y

    def toggle_presentation(self):
        self.pres_override = not self.presenting
        self.pres_override_auto = bool(self.auto_pres)
        self.next_ctx = 0.0

    def clear_ink(self):
        self._emit_overlay(clear_ink=True)

    def reload_settings(self):
        self.settings = load_hand_mouse_settings()
        self.pres_acts = self.settings.get("presentation") or {}
        self.acts = actions_for(self.settings, self.cur_profile)

    def save_settings(self):
        try:
            with open(SETTINGS_PATH, "w", encoding="utf-8") as f:
                json.dump(self.settings, f, indent=2)
        except OSError as e:
            print(f"[HandMouse] Could not save settings: {e}")

    def get_profile_names(self) -> List[str]:
        names = ["Global"]
        for p in self.settings.get("profiles") or []:
            if isinstance(p, dict) and p.get("name"):
                names.append(p["name"])
        return names

    def get_active_context_commands(self) -> Tuple[str, str, List[Tuple[str, str]], List[Tuple[str, str]]]:
        """
        Returns (app_name, program_exe, gesture_items, voice_items) for the currently active foreground app.
        """
        app_name = self.app_name or "Global / Desktop"
        prog = self.current_program or ""
        g_dict = self.pres_acts if self.presenting else self.acts
        gestures_out: List[Tuple[str, str]] = []
        for g_key, act in (g_dict or {}).items():
            if not act:
                continue
            lbl = act.get("label", g_key)
            keys = "+".join(as_key_list(act.get("keys")))
            detail = f"{lbl} [{keys}]" if keys else lbl
            gestures_out.append((g_key, detail))

        v_dict = dict(self.settings.get("global_voice") or {})
        if self.cur_profile and isinstance(self.cur_profile.get("voice_commands"), dict):
            v_dict.update(self.cur_profile["voice_commands"])
        voice_out: List[Tuple[str, str]] = []
        for phr, act in v_dict.items():
            if not act:
                continue
            lbl = act.get("label", phr)
            keys = "+".join(as_key_list(act.get("keys")))
            detail = f"{lbl} [{keys}]" if keys else lbl
            voice_out.append((phr, detail))

        return app_name, prog, gestures_out, voice_out

    def get_all_voice_phrases(self) -> List[str]:
        phrases = list((self.settings.get("global_voice") or {}).keys())
        for p in self.settings.get("profiles") or []:
            if isinstance(p, dict) and isinstance(p.get("voice_commands"), dict):
                phrases.extend(p["voice_commands"].keys())
        return sorted(set(phrases))

    def execute_context_voice_command(self, spoken_phrase: str) -> Optional[str]:
        """Executes an active-app or global voice command action."""
        p_norm = spoken_phrase.strip().lower()
        if self.cur_profile and isinstance(self.cur_profile.get("voice_commands"), dict):
            act = self.cur_profile["voice_commands"].get(p_norm)
            if act:
                self._fire(act)
                return act.get("label", p_norm)
        g_voice = self.settings.get("global_voice") or {}
        act = g_voice.get(p_norm)
        if act:
            self._fire(act)
            return act.get("label", p_norm)
        return None

    def add_custom_command(
        self,
        profile_name: str,
        cmd_kind: str,  # "gesture" or "voice"
        trigger: str,
        label: str,
        keys_str: str = "",
        type_text: str = "",
        open_target: str = "",
    ):
        action: Dict[str, Any] = {"label": label or trigger}
        if keys_str.strip():
            action["keys"] = [k.strip().lower() for k in keys_str.replace("+", " ").split() if k.strip()]
        if type_text:
            action["type"] = type_text
        if open_target.strip():
            action["open"] = open_target.strip()

        target_dict = None
        if profile_name == "Global" or not profile_name:
            if cmd_kind == "gesture":
                target_dict = self.settings.setdefault("global", {})
            else:
                target_dict = self.settings.setdefault("global_voice", {})
        else:
            for p in self.settings.get("profiles") or []:
                if isinstance(p, dict) and p.get("name") == profile_name:
                    key = "gestures" if cmd_kind == "gesture" else "voice_commands"
                    target_dict = p.setdefault(key, {})
                    break

        if target_dict is not None:
            key_name = trigger.strip().upper() if cmd_kind == "gesture" else trigger.strip().lower()
            target_dict[key_name] = action
            self.save_settings()
            self.acts = actions_for(self.settings, self.cur_profile)
            if self.on_context_change:
                self.on_context_change()

    def _emit_overlay(self, laser=..., pen_to=None, pen_up=False, clear_ink=False, toast=None):
        if self.overlay_callback is None:
            return
        payload: Dict[str, Any] = {}
        if laser is not ...:
            payload["laser"] = laser
        if pen_to is not None:
            payload["pen_to"] = pen_to
        if pen_up:
            payload["pen_up"] = True
        if clear_ink:
            payload["clear_ink"] = True
        if toast and self.show_toasts:
            pl, _, pr, pb = self.primary
            payload["toast"] = (toast, ((pl + pr) / 2, pb - 90), time.time())
        if payload:
            self.overlay_callback(payload)

    def _hold_mods(self, mods):
        if mods and not self.state["held_mods"]:
            for k in mods:
                pyautogui.keyDown(k)
            self.state["held_mods"] = list(mods)

    def _drop_mods(self):
        if self.state["held_mods"] and not self.state["mouse_down"] and not self.state["middle_down"]:
            for k in reversed(self.state["held_mods"]):
                pyautogui.keyUp(k)
            self.state["held_mods"] = []

    def release_all(self):
        if self.state["mouse_down"]:
            self.mouse.up()
            self.state["mouse_down"] = False
        if self.state["middle_down"]:
            self.mouse.middle_up()
            self.state["middle_down"] = False
        for k in reversed(self.state["held_mods"]):
            pyautogui.keyUp(k)
        self.state["held_mods"] = []
        self.left_pinch.reset()
        self.right_pinch.reset()
        self.middle_pinch.reset()
        self.steady_left.reset()
        self.steady_right.reset()
        self.state["steady"] = None

    def _fire(self, action):
        if not action:
            return
        keys = [str(k).lower() for k in as_key_list(action.get("keys"))]
        is_vol = any(k in ("volumeup", "volumedown") for k in keys)
        taps = self.volume_speed if is_vol else 1
        do = None
        for _ in range(max(1, taps)):
            do = run_action(action)
        self._emit_overlay(toast=action.get("label", ""))
        if do == "clear_ink":
            self.clear_ink()
        elif do == "toggle_presentation":
            self.toggle_presentation()
        elif do == "toggle_enabled":
            self.set_active(not self.active)

    def _do_mouse(self, hd: Hand, frame: np.ndarray, now: float, dt: float, clicks: bool = True, mods=()) -> str:
        h, w = frame.shape[:2]
        if hd.curled and not (self.state["mouse_down"] or self.state["middle_down"]):
            self.release_all()
            self.scroll_ref_y = None
            return "PAUSED (fist)"

        if (
            not self.state["mouse_down"]
            and not self.state["middle_down"]
            and hd.index_up
            and hd.middle_up
            and not hd.ring_up
            and not hd.pinky_up
            and hd.dist(INDEX_TIP, MIDDLE_TIP) < 0.35
            and hd.d_thumb_index > self.pinch_off
            and hd.d_thumb_middle > self.pinch_off
        ):
            self.release_all()
            y = hd.pts[MIDDLE_MCP][1] / h
            if self.scroll_ref_y is None:
                self.scroll_ref_y = y
                self.scroll_acc = 0.0
            disp = self.scroll_ref_y - y
            dead = 0.03
            if abs(disp) > dead:
                rate = math.copysign(abs(disp) - dead, disp) * self.scroll_speed
                self.scroll_acc += rate * dt * SCROLL_UNIT
                n = int(self.scroll_acc)
                if n:
                    self.mouse.scroll(n)
                    self.scroll_acc -= n
            ry = int(self.scroll_ref_y * h)
            cv2.line(frame, (0, ry), (w, ry), (255, 200, 0), 2)
            return "SCROLL"

        self.scroll_ref_y = None
        L, T, R, B = self.target
        rx = (1.0 - self.region_x[1], 1.0 - self.region_x[0]) if self.invert_x else self.region_x
        ry = (1.0 - self.region_y[1], 1.0 - self.region_y[0]) if self.invert_y else self.region_y
        sx = float(np.interp(hd.pts[INDEX_MCP][0] / w, rx, (L, R - 1)))
        sy = float(np.interp(hd.pts[INDEX_MCP][1] / h, ry, (T, B - 1)))
        sx = min(max(self.filt_x(sx, now), L), R - 1)
        sy = min(max(self.filt_y(sy, now), T), B - 1)
        self.mouse.move(sx, sy)
        self.last_pos = self.mouse.position()

        if self.state["mouse_block"]:
            if hd.d_thumb_index > self.pinch_off:
                self.state["mouse_block"] = False
            else:
                clicks = False
        if not clicks:
            self.left_pinch.reset()
            self.right_pinch.reset()
            self.middle_pinch.reset()
            ix, iy = _ip(hd.pts[INDEX_MCP])
            if self.invert_x:
                ix = (w - 1) - ix
            if self.invert_y:
                iy = (h - 1) - iy
            cv2.circle(frame, (ix, iy), 8, (0, 255, 0), -1)
            return "MOVE"

        labels = (self.cur_profile or {}).get("labels") or {}
        di, dm, dr = pinch_vals(hd, self.ring_middle)
        _, l_press, l_release = self.left_pinch.update(di)
        _, m_press, m_release = self.middle_pinch.update(dr)

        if l_press and not self.state["middle_down"]:
            self._hold_mods(mods)
            self.mouse.down()
            self.state["mouse_down"] = True
        elif l_release and self.state["mouse_down"]:
            self.mouse.up()
            self.state["mouse_down"] = False
            self._drop_mods()

        if m_press and not self.state["mouse_down"]:
            self._hold_mods(mods)
            self.mouse.middle_down()
            self.state["middle_down"] = True
        elif m_release and self.state["middle_down"]:
            self.mouse.middle_up()
            self.state["middle_down"] = False
            self._drop_mods()

        held = "+".join(k.upper() for k in self.state["held_mods"])
        if self.state["mouse_down"]:
            name = labels.get("left_mod" if held else "left")
            mode = name or ("LEFT DOWN / DRAG" + (f" + {held}" if held else ""))
            self.right_pinch.reset()
            color = (0, 0, 255)
        elif self.state["middle_down"]:
            name = labels.get("middle_mod" if held else "middle")
            mode = name or ("MIDDLE DRAG" + (f" + {held}" if held else ""))
            self.right_pinch.reset()
            color = (255, 0, 255)
        else:
            mode = "MOVE"
            if mods:
                mode += f"  (fist={'+'.join(k.upper() for k in mods)})"
            _, r_press, _ = self.right_pinch.update(dm)
            if r_press and now - self.last_right_click > 0.5:
                self._hold_mods(mods)
                self.mouse.right_click()
                self._drop_mods()
                self.last_right_click = now
                mode = "RIGHT CLICK"
            color = (0, 255, 0)
        ix, iy = _ip(hd.pts[INDEX_MCP])
        if self.invert_x:
            ix = (w - 1) - ix
        if self.invert_y:
            iy = (h - 1) - iy
        cv2.circle(frame, (ix, iy), 8, color, -1)
        return mode

    def _do_steady(self, hd: Hand, frame: np.ndarray, now: float) -> str:
        if self.state["steady_block"]:
            if hd.d_thumb_index > self.pinch_off:
                self.state["steady_block"] = False
            else:
                return ""
        ti, tm = hd.d_thumb_index, hd.d_thumb_middle
        left_val = ti if ti <= tm else 9.0
        right_val = tm if tm < ti else 9.0
        l_active, l_press, l_release = self.steady_left.update(left_val)
        if l_press and not self.state["middle_down"] and not self.state["mouse_down"]:
            self.state["steady"], self.state["steady_t"] = "pending", now
        if self.state["steady"] == "pending":
            if l_release:
                self.mouse.down()
                self.mouse.up()
                self.state["mouse_down"] = False
                self.state["steady"] = None
                return "STEADY CLICK"
            if now - self.state["steady_t"] >= STEADY_DELAY:
                self.mouse.down()
                self.state["mouse_down"] = True
                self.state["steady"] = "down"
            else:
                cv2.circle(frame, _ip(hd.pinch_point), 8, (0, 255, 255), -1)
                return "STEADY CLICK..."
        if self.state["steady"] == "down":
            if l_release:
                self.mouse.up()
                self.state["mouse_down"] = False
                self.state["steady"] = None
                return "STEADY RELEASE"
            cv2.circle(frame, _ip(hd.pinch_point), 8, (0, 0, 255), -1)
            return "STEADY HOLD / DRAG"
        if l_active:
            self.steady_right.reset()
            return ""
        _, r_press, _ = self.steady_right.update(right_val)
        if r_press and now - self.last_right_click > 0.5:
            self.mouse.right_click()
            self.last_right_click = now
            return "STEADY RIGHT CLICK"
        return ""

    def _poll_foreground_context(self, now: float):
        if now < self.next_ctx:
            return
        self.next_ctx = now + 0.35
        win = foreground_window()
        if win and win.get("program") == "python.exe" and (
            "Astro" in win.get("title", "")
            or "Stark Control" in win.get("title", "")
            or "Kinect" in win.get("title", "")
        ):
            # Keep last target app profile visible when user clicks into Astro to view commands!
            return

        profile = match_profile(win, self.settings.get("profiles"))
        self.auto_pres = detect_presenting(win, self.monitors)
        if self.pres_override is not None and bool(self.auto_pres) != self.pres_override_auto:
            self.pres_override = None
        new_presenting = self.pres_override if self.pres_override is not None else bool(self.auto_pres)
        if new_presenting != self.presenting:
            self.presenting = new_presenting
            self.release_all()
            self.gesture.reset()
            self.two_timer.reset()
            self.swipe1.reset()
            self.swipe2.reset()
            self.pointer_on = False
            self.point_since = None
            self.zoom_active = False
            if self.active:
                self._emit_overlay(
                    clear_ink=True,
                    toast="Presentation mode ON" if self.presenting else "Presentation mode OFF",
                )
        if win:
            self.pres_monitor = monitor_of(win["rect"], self.monitors, self.primary)
            self.current_program = win.get("program", "")
        if profile is not self.cur_profile and (self.state["mouse_down"] or self.state["middle_down"]):
            self.release_all()

        prev_app = self.current_app
        self.cur_profile = profile
        self.acts = actions_for(self.settings, profile)
        self.app_name = self.auto_pres or (profile.get("name", "") if profile else "")
        self.current_app = self.app_name or "Global / Desktop"
        if self.current_app != prev_app and self.on_context_change:
            self.on_context_change()

    def process_frame(self, frame_bgr: np.ndarray, draw_hud: bool = True) -> Tuple[str, str, bool, float]:
        """
        Runs one iteration of Hand Mouse Pro on `frame_bgr` (in-place HUD overlay).
        Returns (mode_text, app_name, presenting, gesture_progress).
        """
        now = time.time()
        self._poll_foreground_context(now)

        # Poll global hotkeys even when paused so Ctrl+Alt+H can re-enable
        for name in self.hotkeys.poll():
            if name == "present":
                self.toggle_presentation()
            elif name == "pause":
                self.set_active(not self.active)
            elif name == "clear":
                self.clear_ink()

        # When OFF, optionally watch for "Both Fists (hold 1s)" to activate by gesture!
        if not self.active:
            self.hud_hands = []
            if draw_hud and not self.presenting:
                h_f, w_f = frame_bgr.shape[:2]
                x_0, x_1 = int(self.region_x[0] * w_f), int(self.region_x[1] * w_f)
                y_0, y_1 = int(self.region_y[0] * h_f), int(self.region_y[1] * h_f)
                thick_off = 2 if w_f <= 1000 else 3
                cv2.rectangle(frame_bgr, (x_0, y_0), (x_1, y_1), (0, 140, 255), thick_off)
                for cx_k, cy_k in ((x_0, y_0), (x_1, y_0), (x_0, y_1), (x_1, y_1)):
                    cv2.circle(frame_bgr, (cx_k, cy_k), max(4, thick_off + 2), (0, 140, 255), -1)
            if self.gesture_wake_enabled and now >= self._fists_cooldown_until:
                h, w = frame_bgr.shape[:2]
                rgb = np.ascontiguousarray(cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2RGB))
                mp_image = mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb)
                ts = int((time.monotonic() - self.t0) * 1000)
                if ts <= self.last_ts:
                    ts = self.last_ts + 1
                self.last_ts = ts
                result = self.landmarker.detect_for_video(mp_image, ts)
                hands = [
                    Hand(np.array([(p.x * w, p.y * h) for p in lm]))
                    for lm in result.hand_landmarks[:2]
                ]
                self.hud_hands = [
                    (
                        max(0.0, min(1.0, ((w - 1 - float(hd.pts[INDEX_MCP][0])) if self.invert_x else float(hd.pts[INDEX_MCP][0])) / max(1, w))),
                        max(0.0, min(1.0, ((h - 1 - float(hd.pts[INDEX_MCP][1])) if self.invert_y else float(hd.pts[INDEX_MCP][1])) / max(1, h))),
                        "mouse" if i == 0 else "cmd",
                        False,
                    )
                    for i, hd in enumerate(hands)
                ]
                two_pose = None
                if len(hands) == 2:
                    if (
                        hands[0].curled
                        and hands[1].curled
                        and hands[0].pose is None
                        and hands[1].pose is None
                    ):
                        two_pose = "BOTH_FISTS"
                two_active, two_fire, two_prog = self.two_timer.update(two_pose, now, False)
                if two_fire and two_active == "BOTH_FISTS":
                    self._fists_cooldown_until = now + 1.5
                    self.set_active(True)
                    return "Hand Mouse ON!", self.current_app, self.presenting, 1.0
                if two_active == "BOTH_FISTS":
                    if draw_hud:
                        for hd in hands:
                            draw_hand(frame_bgr, hd.pts, (0, 220, 255), 2)
                    self.current_mode = "Both fists: turn ON (hold)"
                    self.gesture_progress = two_prog
                    return self.current_mode, self.current_app, self.presenting, two_prog

            self.current_mode = "OFF (Hold Both Fists 1s, Ctrl+Alt+H, or Say 'Hand mouse on')"
            self.gesture_progress = 0.0
            return self.current_mode, self.current_app, self.presenting, 0.0

        h, w = frame_bgr.shape[:2]
        if self.far_mode:
            sub, x0, y0 = self.crop.crop(frame_bgr)
        else:
            sub, x0, y0 = frame_bgr, 0, 0
        sh, sw = sub.shape[:2]

        rgb = np.ascontiguousarray(cv2.cvtColor(sub, cv2.COLOR_BGR2RGB))
        mp_image = mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb)

        ts = int((time.monotonic() - self.t0) * 1000)
        if ts <= self.last_ts:
            ts = self.last_ts + 1
        self.last_ts = ts
        result = self.landmarker.detect_for_video(mp_image, ts)

        dt = max(now - self.prev_t, 1e-6)
        self.prev_t = now

        mode = "no hand"
        gesture_progress = 0.0
        show_laser = False
        drawing = False
        pres_branch = False

        def _hud_x(x_val: float) -> float:
            return (w - 1 - x_val) if self.invert_x else x_val

        def _hud_y(y_val: float) -> float:
            return (h - 1 - y_val) if self.invert_y else y_val

        def _hud_pt(pt) -> Tuple[int, int]:
            return (int(_hud_x(pt[0])), int(_hud_y(pt[1])))

        hands = [
            Hand(np.array([(_hud_x(x0 + p.x * sw), _hud_y(y0 + p.y * sh)) for p in lm]))
            for lm in result.hand_landmarks[:2]
        ]
        if self.far_mode:
            self.crop.update(
                [np.array([_hud_x(hd.pts[MIDDLE_MCP][0]), _hud_y(hd.pts[MIDDLE_MCP][1])]) for hd in hands],
                now,
                w,
                h,
            )

        # Assign MOUSE vs COMMANDS hand
        hands.sort(key=lambda hd: hd.pts[WRIST][0])
        mouse_hand = other_hand = None
        if len(hands) == 2:
            if self.mouse_side == "right":
                mouse_hand, other_hand = hands
            else:
                other_hand, mouse_hand = hands
        elif hands:
            mouse_hand = hands[0]

        self.hud_hands = [
            (
                max(0.0, min(1.0, float(hd.pts[INDEX_MCP][0]) / max(1, w))),
                max(0.0, min(1.0, float(hd.pts[INDEX_MCP][1]) / max(1, h))),
                "mouse" if hd is mouse_hand else "cmd",
                bool(hd.d_thumb_index < self.pinch_on),
            )
            for hd in hands
        ]

        thick = 2 if w <= 1000 else 3
        if draw_hud:
            for hd in hands:
                is_mouse = hd is mouse_hand
                color = (255, 255, 255) if is_mouse else (255, 200, 120)
                hud_pts = hd.pts.copy()
                if self.invert_x:
                    hud_pts[:, 0] = (w - 1) - hud_pts[:, 0]
                if self.invert_y:
                    hud_pts[:, 1] = (h - 1) - hud_pts[:, 1]
                draw_hand(frame_bgr, hud_pts, color, thick)
                if other_hand is not None:
                    wx, wy = _ip(hud_pts[WRIST])
                    cv2.putText(
                        frame_bgr,
                        "MOUSE" if is_mouse else "COMMANDS",
                        (max(wx - 50, 0), min(wy + 30, h - 10)),
                        cv2.FONT_HERSHEY_SIMPLEX,
                        0.32 * thick,
                        color,
                        max(1, thick - 1),
                    )

        # Physical mouse takeover detection
        cur = self.mouse.position()
        if self.last_pos is not None and (abs(cur[0] - self.last_pos[0]) + abs(cur[1] - self.last_pos[1])) > TAKEOVER_PX:
            self.takeover_until = now + TAKEOVER_SECONDS
            self.release_all()
        self.last_pos = cur
        user_has_mouse = now < self.takeover_until

        # Two-hand hold gestures
        holds = self.pres_acts if self.presenting else self.acts
        busy_button = self.state["mouse_down"] or self.state["middle_down"]
        two_pose = None
        if other_hand is not None and not user_has_mouse and now >= self._fists_cooldown_until:
            if (
                mouse_hand.curled
                and other_hand.curled
                and not busy_button
                and mouse_hand.pose is None
                and other_hand.pose is None
            ):
                two_pose = "BOTH_FISTS"
            elif (self.presenting or self.commands_on) and not busy_button:
                for name, test in TWO_HAND_HOLDS:
                    if holds.get(name) and test(mouse_hand) and test(other_hand):
                        two_pose = name
                        break
        two_active, two_fire, two_prog = self.two_timer.update(two_pose, now, False)
        if two_fire:
            if two_active == "BOTH_FISTS":
                self._fists_cooldown_until = now + 1.5
                self.set_active(not self.active)
                self.gesture.reset()
            else:
                self._fire(holds.get(two_active))

        # Two-hand swipe in normal mode
        if (
            not self.presenting
            and other_hand is not None
            and self.commands_on
            and not user_has_mouse
            and not two_active
            and not busy_button
        ):
            d = self.swipe2.update(
                now,
                [mouse_hand.pts[MIDDLE_MCP][0], other_hand.pts[MIDDLE_MCP][0]],
                [mouse_hand.pts[MIDDLE_MCP][1], other_hand.pts[MIDDLE_MCP][1]],
                [mouse_hand.size, other_hand.size],
                open_ok=fingers_up(mouse_hand) >= 3 and fingers_up(other_hand) >= 3,
            )
            if d and self.acts.get(d):
                self._fire(self.acts[d])
                self.flash_text = self.acts[d].get("label", "")
                self.flash_until = now + 0.8
        else:
            self.swipe2.reset()

        # Two-hand pinch zoom
        if self.presenting or other_hand is None or user_has_mouse:
            self.zoom_active = False
        elif not (mouse_hand.d_thumb_index < self.pinch_off and other_hand.d_thumb_index < self.pinch_off):
            self.zoom_active = False
        start_zoom = (
            not self.presenting
            and other_hand is not None
            and not self.zoom_active
            and self.state["steady"] != "down"
            and not self.state["middle_down"]
            and mouse_hand.d_thumb_index < self.pinch_on
            and other_hand.d_thumb_index < self.pinch_on
        )

        if user_has_mouse:
            mode = "REAL MOUSE - paused"
            self.gesture.reset()
            self.scroll_ref_y = None
        elif two_active:
            self.release_all()
            self.gesture.reset()
            self.scroll_ref_y = None
            self.zoom_active = False
            gesture_progress = two_prog
            if two_active == "BOTH_FISTS":
                mode = "Both fists: turn OFF (hold)" if two_prog < 1.0 else "Hand Mouse OFF"
            else:
                label = (holds.get(two_active) or {}).get("label", two_active)
                mode = label if two_prog >= 1.0 else f"{label} (hold)"
        elif self.presenting:
            pres_branch = True
            self.release_all()
            self.scroll_ref_y = None
            hd = mouse_hand
            if hd is None:
                self.gesture.reset()
                self.pen_pinch.reset()
                self.point_since = None
                if self.pointer_on and now - self.last_point_t < LASER_GRACE:
                    show_laser = True
                else:
                    self.pointer_on = False
                mode = "PRESENTING"
            else:
                pen_on, _, _ = self.pen_pinch.update(hd.d_thumb_index)
                if hd.index_only:
                    if self.point_since is None:
                        self.point_since = now
                else:
                    self.point_since = None
                pointing = (self.point_since is not None and now - self.point_since >= POINT_DELAY) or (
                    self.pointer_on and (pen_on or hd.index_only)
                )
                if pointing:
                    knuckle = hd.pts[INDEX_MCP]
                    L, T, R, B = self.pres_monitor
                    span = (R - L) * self.laser_gain
                    if not self.pointer_on:
                        self.pointer_on = True
                        self.anchor = knuckle.copy()
                        self.laser_fx = ScalarOneEuroFilter(0.8, 0.02)
                        self.laser_fy = ScalarOneEuroFilter(0.8, 0.02)
                    self.last_point_t = now
                    rx = (L + R) / 2 + (knuckle[0] - self.anchor[0]) / hd.size * span
                    ry = (T + B) / 2 + (knuckle[1] - self.anchor[1]) / hd.size * span
                    cx = min(max(rx, L), R - 1)
                    cy = min(max(ry, T), B - 1)
                    self.anchor[0] += (rx - cx) / span * hd.size
                    self.anchor[1] += (ry - cy) / span * hd.size
                    self.laser_pos = (self.laser_fx(cx, now), self.laser_fy(cy, now))
                    show_laser = True
                    if pen_on:
                        drawing = True
                        mode = "DRAWING"
                    else:
                        mode = "LASER"
                    self.gesture.reset()
                    self.swipe1.reset()
                else:
                    if self.pointer_on and now - self.last_point_t < LASER_GRACE:
                        show_laser = True
                    else:
                        self.pointer_on = False
                    mode = "PRESENTING"

                    d = self.swipe1.update(
                        now,
                        [hd.pts[MIDDLE_MCP][0]],
                        [hd.pts[MIDDLE_MCP][1]],
                        [hd.size],
                        open_ok=fingers_up(hd) >= 3,
                    )
                    if d and self.pres_acts.get(d):
                        self._fire(self.pres_acts[d])
                        self.flash_text = self.pres_acts[d].get("label", "")
                        self.flash_until = now + 0.8

                    pose = hd.pose or (other_hand.pose if other_hand else None)
                    if pose and not self.pres_acts.get(pose):
                        pose = None
                    act = self.pres_acts.get(pose) if pose else None
                    active_g, fire_now, gesture_progress = self.gesture.update(
                        pose, now, bool(act and act.get("repeat"))
                    )
                    if fire_now:
                        self._fire(self.pres_acts.get(active_g))
                    if active_g:
                        lab = (self.pres_acts.get(active_g) or {}).get("label", active_g)
                        mode = lab if gesture_progress >= 1.0 else f"{lab} (hold)"
                    elif self.swipe1.progress > 0.15:
                        gesture_progress = self.swipe1.progress
                        mode = "Swiping..."
        elif mouse_hand is None:
            self.release_all()
            self.gesture.reset()
            self.scroll_ref_y = None
        elif self.two_hand_only and other_hand is None:
            self.release_all()
            self.gesture.reset()
            self.scroll_ref_y = None
            mode = "TWO-HAND PRO (Show both hands)"
        elif self.zoom_active or start_zoom:
            sep = float(np.linalg.norm(mouse_hand.pinch_point - other_hand.pinch_point)) / w
            if not self.zoom_active:
                self.zoom_active, self.zoom_ref = True, sep
                self.release_all()
                self.gesture.reset()
                self.scroll_ref_y = None
            self.state["mouse_block"] = self.state["steady_block"] = True
            steps = 0
            while sep - self.zoom_ref >= ZOOM_STEP:
                steps += 1
                self.zoom_ref += ZOOM_STEP
            while self.zoom_ref - sep >= ZOOM_STEP:
                steps -= 1
                self.zoom_ref -= ZOOM_STEP
            if steps:
                zp = self.cur_profile or {}
                zmods = as_key_list(zp.get("zoom_modifier", ["ctrl"]))
                if zp.get("zoom_reverse"):
                    steps = -steps
                zoom_wheel(self.mouse, steps, zmods)
            mode = "ZOOM (apart=in, together=out)"
            if draw_hud:
                cv2.line(frame_bgr, _hud_pt(mouse_hand.pinch_point), _hud_pt(other_hand.pinch_point), (0, 255, 255), thick)
        else:
            if other_hand is None and self.state["steady"]:
                self.release_all()
            steady_mode = ""
            steady_busy = False
            if other_hand is not None and self.steady_on:
                steady_mode = self._do_steady(other_hand, frame_bgr, now)
                steady_busy = (
                    self.state["steady"] is not None or self.steady_left.active or self.steady_right.active
                )

            fist_mods = []
            if other_hand is not None and self.cur_profile:
                fm = as_key_list(self.cur_profile.get("command_fist_modifier"))
                if fm and other_hand.curled and other_hand.pose is None and other_hand.d_thumb_index > self.pinch_off:
                    fist_mods = fm

            cmd_src = "other" if other_hand is not None else "mouse"
            if cmd_src != self.last_cmd_src:
                self.gesture.reset()
                self.last_cmd_src = cmd_src
            cmd_hand = other_hand if other_hand is not None else mouse_hand
            buttons_held = self.state["mouse_down"] or self.state["middle_down"]
            pose = cmd_hand.pose if (self.commands_on and not steady_busy and not buttons_held) else None
            if pose and not self.acts.get(pose):
                pose = None
            action = self.acts.get(pose) if pose else None
            active_g, fire_now, gesture_progress = self.gesture.update(
                pose, now, bool(action and action.get("repeat"))
            )
            if fire_now:
                self._fire(self.acts.get(active_g))
            label = ""
            if active_g:
                lab = (self.acts.get(active_g) or {}).get("label", active_g)
                label = lab if gesture_progress >= 1.0 else f"{lab} (hold)"

            if active_g and other_hand is None:
                self.release_all()
                self.scroll_ref_y = None
                mode = label
            else:
                mode = self._do_mouse(mouse_hand, frame_bgr, now, dt, clicks=not steady_busy, mods=fist_mods)
                if steady_mode:
                    mode = steady_mode
                if label:
                    mode = f"{mode} | {label}"

        if not pres_branch:
            self.pointer_on = False
            self.point_since = None
        if now < self.flash_until:
            mode = f"{mode} | {self.flash_text}"

        # Emit overlay updates safely to main GUI thread
        self._emit_overlay(
            laser=self.laser_pos if show_laser else None,
            pen_to=self.laser_pos if drawing else None,
            pen_up=not drawing,
        )

        # Draw active control region & far-mode crop box on preview frame
        if draw_hud:
            if self.far_mode:
                bx0, by0, bcw, bch = self.crop.box
                cv2.rectangle(frame_bgr, (bx0, by0), (bx0 + bcw, by0 + bch), (0, 200, 255), thick)
            if not self.presenting:
                x_0, x_1 = int(self.region_x[0] * w), int(self.region_x[1] * w)
                y_0, y_1 = int(self.region_y[0] * h), int(self.region_y[1] * h)
                is_paused = user_has_mouse or ("PAUSED" in mode) or ("paused" in mode)
                box_bgr = (0, 140, 255) if is_paused else (255, 140, 0)  # Orange when paused, Blue when active
                cv2.rectangle(frame_bgr, (x_0, y_0), (x_1, y_1), box_bgr, thick)
                for cx_k, cy_k in ((x_0, y_0), (x_1, y_0), (x_0, y_1), (x_1, y_1)):
                    cv2.circle(frame_bgr, (cx_k, cy_k), max(4, thick + 2), box_bgr, -1)

        self.current_mode = mode
        self.current_app = self.app_name or "-"
        self.gesture_progress = gesture_progress
        return mode, self.current_app, self.presenting, gesture_progress

    def close(self):
        self.release_all()
        try:
            self.landmarker.close()
        except Exception:
            pass

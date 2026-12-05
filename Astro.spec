# -*- mode: python ; coding: utf-8 -*-
import os
from PyInstaller.utils.hooks import collect_all

datas = [
    ("assets", "assets"),
    ("models", "models"),
    ("drivers", "drivers"),
    ("hand_mouse_settings.json", "."),
    ("camera_mic_preset.json", "."),
    ("voice_app_shortcuts.json", "."),
]
binaries = []
hiddenimports = [
    "app_paths",
    "astro_assistant",
    "astro_bot_widget",
    "kinect_v2_core",
    "motion_tracker_hybrid",
    "hand_mouse_engine",
    "voice_command_engine",
    "scanner_3d_tsdf",
    "pykinect_v2_com",
    "camera_mic_studio",
    "kinect_power_hub",
    "comtypes",
    "comtypes.stream",
    "win32gui",
    "win32con",
    "win32api",
    "win32process",
    "pythonosc",
    "pythonosc.udp_client",
    "pyautogui",
    "PIL._tkinter_finder",
]

hiddenimports += ["pyttsx3", "pyttsx3.drivers", "pyttsx3.drivers.sapi5", "win32com", "win32com.client", "pythoncom"]

for pkg in ("mediapipe", "vosk", "sounddevice", "pyrealsense2", "open3d", "pyttsx3", "comtypes"):
    try:
        pkg_datas, pkg_bins, pkg_hidden = collect_all(pkg)
        datas += pkg_datas
        binaries += pkg_bins
        hiddenimports += pkg_hidden
    except Exception:
        pass

a = Analysis(
    ["kinect_studio_gui.py"],
    pathex=["."],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["pytest", "IPython", "jupyter"],
    noarchive=False,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="Astro",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon="assets\\astro-bot.ico",
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="Astro",
)

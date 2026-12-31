# -*- mode: python ; coding: utf-8 -*-
from PyInstaller.utils.hooks import collect_all

datas = [
    ("assets", "assets"),
    ("models", "models"),
    ("hand_mouse_settings.json", "."),
    ("voice_app_shortcuts.json", "."),
]
binaries = []
hiddenimports = [
    "workstation",
    "workstation.core.astro_client",
    "workstation.core.audio_engine",
    "workstation.core.camera_manager",
    "workstation.core.hotkeys",
    "workstation.core.profiles",
    "workstation.ui.custom_command_dialog",
    "workstation.ui.main_window",
    "workstation.ui.micro_hud",
    "workstation.ui.onboarding",
    "workstation.ui.theme",
    "workstation.ui.video_canvas",
    "hand_mouse_engine",
    "voice_command_engine",
    "kinect_v2_core",
    "scanner_3d_tsdf",
    "pykinect_v2_com",
    "app_paths",
    "astro_assistant",
    "pyttsx3.drivers.sapi5",
    "comtypes",
    "win32gui",
    "win32con",
    "win32api",
]

for pkg in ("mediapipe", "vosk", "pyrealsense2", "pyvirtualcam"):
    try:
        pd, pb, ph = collect_all(pkg)
        datas += pd
        binaries += pb
        hiddenimports += ph
    except Exception:
        pass

a = Analysis(
    ["workstation/main.py"],
    pathex=["."],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    runtime_hooks=[],
    excludes=["pytest", "IPython", "jupyter", "PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets"],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="AstraxisStudio",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    icon="assets\\astraxis-studio.ico",
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name="AstraxisStudio",
)

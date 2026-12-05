# -*- coding: utf-8 -*-
"""
app_paths.py
Unified resource and writable data directory resolution for both source runs
and PyInstaller-frozen standalone / installed builds.
"""

import os
import shutil
import sys


def is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def get_resource_dir() -> str:
    """Return read-only bundled resource root (sys._MEIPASS when frozen)."""
    if is_frozen():
        return getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(sys.executable)))
    return os.path.dirname(os.path.abspath(__file__))


def get_data_dir() -> str:
    """Return writable directory for user configs, snapshots, recordings, and scans."""
    if is_frozen():
        base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
        data_dir = os.path.join(base, "AstraxisLabs", "Astro")
        os.makedirs(data_dir, exist_ok=True)
        return data_dir
    return os.path.dirname(os.path.abspath(__file__))


def get_writable_config_path(filename: str) -> str:
    """Return writable config path, seeding from bundled defaults on first frozen run."""
    data_path = os.path.join(get_data_dir(), filename)
    if is_frozen() and not os.path.exists(data_path):
        bundled = os.path.join(get_resource_dir(), filename)
        if os.path.exists(bundled):
            try:
                os.makedirs(os.path.dirname(data_path), exist_ok=True)
                shutil.copy2(bundled, data_path)
            except Exception:
                pass
    return data_path

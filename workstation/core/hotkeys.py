# -*- coding: utf-8 -*-
"""
workstation/core/hotkeys.py
Lightweight Win32 RegisterHotKey listener for global workstation shortcuts:
  - Ctrl+Alt+M : Toggle Micro HUD / Full Workstation
  - Ctrl+Alt+V : Toggle Voice Commands
(Note: Ctrl+Alt+H is already monitored by HandMouseEngine.)
"""

import ctypes
import ctypes.wintypes as wt
import threading
import time
from typing import Callable, Optional

MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
WM_HOTKEY = 0x0312

HOTKEY_MICRO_HUD = 101   # Ctrl+Alt+M
HOTKEY_VOICE = 102       # Ctrl+Alt+V


class GlobalHotkeyListener:
    """Daemon thread listening for global Windows hotkeys."""

    def __init__(
        self,
        on_micro_hud: Optional[Callable[[], None]] = None,
        on_voice_toggle: Optional[Callable[[], None]] = None,
    ):
        self.on_micro_hud = on_micro_hud
        self.on_voice_toggle = on_voice_toggle
        self._running = False
        self._thread: Optional[threading.Thread] = None

    def start(self) -> None:
        if self._running:
            return
        self._running = True
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._running = False

    def _loop(self) -> None:
        try:
            user32 = ctypes.windll.user32
            user32.RegisterHotKey(None, HOTKEY_MICRO_HUD, MOD_CONTROL | MOD_ALT, ord("M"))
            user32.RegisterHotKey(None, HOTKEY_VOICE, MOD_CONTROL | MOD_ALT, ord("V"))
            msg = wt.MSG()
            while self._running:
                while user32.PeekMessageW(ctypes.byref(msg), None, WM_HOTKEY, WM_HOTKEY, 1):
                    hk_id = int(msg.wParam)
                    if hk_id == HOTKEY_MICRO_HUD and self.on_micro_hud is not None:
                        self.on_micro_hud()
                    elif hk_id == HOTKEY_VOICE and self.on_voice_toggle is not None:
                        self.on_voice_toggle()
                time.sleep(0.06)
            user32.UnregisterHotKey(None, HOTKEY_MICRO_HUD)
            user32.UnregisterHotKey(None, HOTKEY_VOICE)
        except Exception:
            pass

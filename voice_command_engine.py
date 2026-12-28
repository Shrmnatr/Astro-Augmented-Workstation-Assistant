# -*- coding: utf-8 -*-
"""
voice_command_engine.py
Real-Time Offline Voice Command, Universal PC Program Launcher, SolidWorks AI Control GUI
Launcher, and Antigravity Voice Command & Dictation Bridge for Xbox One Kinect v2.
"""

import ctypes
from ctypes import wintypes
import difflib
import json
import os
import queue
import re
import socket
import subprocess
import sys
import threading
import time
import winsound
from typing import Callable, Dict, List, Optional, Tuple

import numpy as np

from app_paths import get_data_dir, get_writable_config_path

WORKSPACE_DIR = get_data_dir()
CUSTOM_APPS_JSON = get_writable_config_path("voice_app_shortcuts.json")

SOLIDWORKS_AI_GUI_BAT = r"D:\Users\Owner\Desktop\Life-Trac\AI Training Materials\Cad Training\Launch_SolidWorks_CoDesign_Studio.bat"
SOLIDWORKS_AI_SERVER_PY = r"D:\Users\Owner\Desktop\Life-Trac\AI Training Materials\Cad Training\.agents\plugins\solidworks-2017\server\codesign_studio.py"
ANTIGRAVITY_EXE = r"C:\Users\Owner\AppData\Local\Programs\antigravity\Antigravity.exe"


VOICE_COMMANDS_HELP: List[Tuple[str, str]] = [
    ('"Hand mouse on" / "Hand mouse off"', "Enable or Disable Tony Stark Hand Mouse Computer Control"),
    ('"Presentation mode" / "Laser pointer"', "Toggle Presentation Mode (Laser Pointer + Screen Drawing)"),
    ('"Clear drawings" / "Clear ink"', "Erase all Hand Mouse on-screen drawings"),
    ('"Far mode on" / "Far mode off"', "Toggle Auto-Zoom Hand Tracking for across-the-room control"),
    ('"Swap hands" / "Left hand mouse"', "Switch Mouse Hand between Right and Left"),
    ('"Open SolidWorks AI" / "SolidWorks Control GUI"', "Launch SolidWorks 2017 Live AI Co-Design Studio GUI"),
    ('"Open SolidWorks"', "Launch SOLIDWORKS 2017 Desktop CAD"),
    ('"Open Antigravity" / "Focus Antigravity"', "Bring Antigravity IDE to the foreground"),
    ('"Dictate to Antigravity" / "Ask Antigravity"', "Speak a free-form prompt and auto-send it to Antigravity Chat"),
    ('"Antigravity new chat" / "Antigravity terminal"', "Focus Antigravity Chat (Ctrl+L) or Terminal (Ctrl+`)"),
    ('"Antigravity accept" / "Antigravity save"', "Accept changes or Save active file in Antigravity"),
    ('"Open Bambu Studio"', "Launch Bambu Studio 3D Slicer"),
    ('"Open Steam"', "Launch Steam Client"),
    ('"Open browser" / "Open Chrome"', "Launch Google Chrome / Web Browser"),
    ('"Open [Any Program Name]"', "Launch any Start Menu / Desktop app (Discord, Cursor, Calculator, etc.)"),
    ('"Regular camera" / "Webcam mode"', "Switch to 1080p Clean RGB Webcam"),
    ('"Portrait mode" / "Blur background"', "Switch to Optical ToF Depth Bokeh"),
    ('"Green screen" / "Chroma key"', "Switch to Hardware ToF Depth Green Screen"),
    ('"Dark studio" / "Dark background"', "Switch to Dark Studio Backdrop"),
    ('"Night vision" / "Infrared mode"', "Switch to Active IR Night-Vision"),
    ('"Thermal mode" / "Depth map"', "Switch to Thermal ToF Depth Heatmap"),
    ('"Take photo" / "Take snapshot"', "Capture 1080p PNG Snapshot"),
    ('"Three D scan" / "Capture scan"', "Run 20-Frame Super-Resolution 3D Scan"),
    ('"View scan" / "Show point cloud"', "Open Last 3D Scan in Open3D Viewer"),
    ('"Record video" / "Stop recording"', "Start or Stop MP4 Video Recording"),
    ('"Zoom in" / "Zoom out" / "Reset zoom"', "Adjust ePTZ Digital Zoom"),
    ('"Pan left" / "Pan right" / "Center camera"', "Adjust ePTZ Pan/Tilt Framing"),
    ('"Crop desk" / "Full frame"', "Toggle Bottom 20% Desk Glare Crop"),
    ('"Show skeleton" / "Hide skeleton"', "Toggle 25-Joint 3D Skeleton Overlay"),
    ('"Brighter" / "Darker"', "Adjust Image Brightness (+/- 15)"),
]


def launch_solidworks_ai_gui() -> bool:
    """
    Launches the SolidWorks 2017 Live Co-Design AI Control Studio (http://127.0.0.1:8788).
    Starts codesign_studio.py in the background if port 8788 is not yet listening,
    then opens the studio web app window in Microsoft Edge / Chrome.
    """
    try:
        port_open = False
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.settimeout(0.25)
            port_open = s.connect_ex(("127.0.0.1", 8788)) == 0

        if not port_open and os.path.exists(SOLIDWORKS_AI_SERVER_PY):
            subprocess.Popen(
                ["python", SOLIDWORKS_AI_SERVER_PY, "--no-browser"],
                cwd=os.path.dirname(SOLIDWORKS_AI_SERVER_PY),
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
            time.sleep(0.9)

        edge_path = r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"
        chrome_path = r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe"
        if os.path.exists(edge_path):
            subprocess.Popen([edge_path, "--app=http://127.0.0.1:8788"])
        elif os.path.exists(chrome_path):
            subprocess.Popen([chrome_path, "--app=http://127.0.0.1:8788"])
        elif os.path.exists(SOLIDWORKS_AI_GUI_BAT):
            os.startfile(SOLIDWORKS_AI_GUI_BAT)
        else:
            os.startfile("http://127.0.0.1:8788")
        return True
    except Exception:
        return False


class AntigravityBridge:
    """
    Controls the Antigravity IDE window by voice:
      - Focuses or launches Antigravity
      - Sends IDE keyboard shortcuts (New Chat, Terminal, Save, Accept, Stop)
      - Copies dictated voice prompts to clipboard, focuses Antigravity chat, pastes, and submits
    """

    @staticmethod
    def find_antigravity_hwnd() -> Optional[int]:
        user32 = ctypes.windll.user32
        found_hwnds: List[int] = []

        WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

        def enum_cb(hwnd, lparam):
            if user32.IsWindowVisible(hwnd):
                length = user32.GetWindowTextLengthW(hwnd)
                if length > 0:
                    buf = ctypes.create_unicode_buffer(length + 1)
                    user32.GetWindowTextW(hwnd, buf, length + 1)
                    title = buf.value
                    if "Antigravity" in title and "Kinect" not in title:
                        found_hwnds.append(hwnd)
            return True

        user32.EnumWindows(WNDENUMPROC(enum_cb), 0)
        return found_hwnds[0] if found_hwnds else None

    @classmethod
    def focus_or_launch(cls) -> bool:
        user32 = ctypes.windll.user32
        hwnd = cls.find_antigravity_hwnd()
        if hwnd:
            # Restore if minimized (SW_RESTORE = 9) and bring to foreground
            if user32.IsIconic(hwnd):
                user32.ShowWindow(hwnd, 9)
            # Simulate Alt key tap so Windows allows SetForegroundWindow from background thread
            user32.keybd_event(0x12, 0, 0, 0)
            user32.SetForegroundWindow(hwnd)
            user32.keybd_event(0x12, 0, 2, 0)
            return True
        if os.path.exists(ANTIGRAVITY_EXE):
            subprocess.Popen([ANTIGRAVITY_EXE])
            return True
        return False

    @classmethod
    def send_keys_to_antigravity(cls, sendkeys_str: str) -> bool:
        if not cls.focus_or_launch():
            return False
        time.sleep(0.18)
        ps_cmd = (
            f"$ws = New-Object -ComObject WScript.Shell; "
            f"$ws.SendKeys('{sendkeys_str}')"
        )
        subprocess.run(
            ["powershell", "-NoProfile", "-WindowStyle", "Hidden", "-Command", ps_cmd],
            creationflags=subprocess.CREATE_NO_WINDOW,
            check=False,
        )
        return True

    @classmethod
    def send_voice_prompt(cls, prompt_text: str, auto_submit: bool = True) -> bool:
        if not prompt_text.strip():
            return False
        if not cls.focus_or_launch():
            return False
        time.sleep(0.22)
        # Copy text to clipboard, press Ctrl+L to focus Antigravity chat input, Ctrl+V to paste, and Enter
        safe_txt = prompt_text.replace("'", "''")
        enter_cmd = "$ws.SendKeys('{ENTER}');" if auto_submit else ""
        ps_cmd = (
            f"Set-Clipboard -Value '{safe_txt}'; "
            f"$ws = New-Object -ComObject WScript.Shell; "
            f"$ws.SendKeys('^l'); Start-Sleep -Milliseconds 180; "
            f"$ws.SendKeys('^v'); Start-Sleep -Milliseconds 120; "
            f"{enter_cmd}"
        )
        subprocess.run(
            ["powershell", "-NoProfile", "-WindowStyle", "Hidden", "-Command", ps_cmd],
            creationflags=subprocess.CREATE_NO_WINDOW,
            check=False,
        )
        return True


class PCProgramLauncher:
    """
    Indexes all installed Windows Start Menu & Desktop shortcuts (.lnk), built-in Windows tools,
    and custom user shortcuts so any program can be opened by voice ("Open <program>").
    """

    BRAND_SPLITS = {
        "solidworks": "solid works",
        "antigravity": "anti gravity",
        "autocad": "auto cad",
        "circuitmaker": "circuit maker",
        "capcut": "cap cut",
        "chitubox": "chitu box",
        "edrawings": "e drawings",
        "inkscape": "ink scape",
        "powerpoint": "power point",
        "powershell": "power shell",
        "wordpad": "word pad",
        "onenote": "one note",
        "peazip": "pea zip",
        "winscp": "win s c p",
        "putty": "putty",
    }

    def __init__(self):
        self.app_map: Dict[str, Tuple[str, str]] = {}
        self.rebuild_index()

    @classmethod
    def normalize_spoken_name(cls, raw_name: str) -> str:
        s = re.sub(r"([a-z])([A-Z])", r"\1 \2", raw_name).lower()
        s = re.sub(r"\b(20\d\d|x64|x86|64-bit|32-bit|edition|english|shortcut|classic|inc)\b", " ", s)
        s = re.sub(r"v\d+(\.\d+)*", " ", s)
        for k, v in cls.BRAND_SPLITS.items():
            s = s.replace(k, v)
        s = re.sub(r"[^a-z\s]", " ", s)
        s = re.sub(r"\s+", " ", s).strip()
        return s

    def rebuild_index(self):
        self.app_map.clear()

        chrome_path = r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe"
        edge_path = r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"
        default_browser = (
            chrome_path
            if os.path.exists(chrome_path)
            else (edge_path if os.path.exists(edge_path) else "https://www.google.com")
        )

        builtins = {
            "browser": ("Google Chrome (Browser)", default_browser),
            "internet": ("Google Chrome (Browser)", default_browser),
            "internet browser": ("Google Chrome (Browser)", default_browser),
            "web browser": ("Google Chrome (Browser)", default_browser),
            "google chrome": ("Google Chrome", default_browser),
            "chrome": ("Google Chrome", default_browser),
            "microsoft edge": ("Microsoft Edge", edge_path if os.path.exists(edge_path) else "msedge.exe"),
            "edge": ("Microsoft Edge", edge_path if os.path.exists(edge_path) else "msedge.exe"),
            "anti gravity": ("Antigravity IDE", ANTIGRAVITY_EXE),
            "solid works a i": ("SolidWorks AI Control GUI", SOLIDWORKS_AI_GUI_BAT),
            "solid works ai": ("SolidWorks AI Control GUI", SOLIDWORKS_AI_GUI_BAT),
            "solid works control gui": ("SolidWorks AI Control GUI", SOLIDWORKS_AI_GUI_BAT),
            "solid works gui": ("SolidWorks AI Control GUI", SOLIDWORKS_AI_GUI_BAT),
            "solid works studio": ("SolidWorks AI Control GUI", SOLIDWORKS_AI_GUI_BAT),
            "calculator": ("Calculator", "calc.exe"),
            "notepad": ("Notepad", "notepad.exe"),
            "file explorer": ("File Explorer", "explorer.exe"),
            "explorer": ("File Explorer", "explorer.exe"),
            "task manager": ("Task Manager", "taskmgr.exe"),
            "command prompt": ("Command Prompt", "cmd.exe"),
            "power shell": ("Windows PowerShell", "powershell.exe"),
            "paint": ("Paint", "mspaint.exe"),
            "settings": ("Windows Settings", "ms-settings:"),
            "control panel": ("Control Panel", "control.exe"),
            "snipping tool": ("Snipping Tool", "snippingtool.exe"),
        }
        self.app_map.update(builtins)

        start_menu_dirs = [
            r"C:\ProgramData\Microsoft\Windows\Start Menu\Programs",
            os.path.expandvars(r"%APPDATA%\Microsoft\Windows\Start Menu\Programs"),
        ]
        desktop_dirs = [
            r"C:\Users\Public\Desktop",
            os.path.expanduser(r"~\Desktop"),
            r"D:\Users\Owner\Desktop",
        ]
        ignore_words = ("uninstall", "readme", "help", "manual", "website", "license", "check for", "update")

        def register_lnk(full_path: str, fn: str):
            if not fn.lower().endswith(".lnk"):
                return
            base = os.path.splitext(fn)[0]
            if any(ig in base.lower() for ig in ignore_words):
                return
            spoken = self.normalize_spoken_name(base)
            if len(spoken) >= 3 and len(spoken.split()) <= 4:
                if spoken not in self.app_map or len(base) < len(self.app_map[spoken][0]):
                    self.app_map[spoken] = (base, full_path)

        for root_dir in start_menu_dirs:
            if not os.path.exists(root_dir):
                continue
            for dirpath, _, filenames in os.walk(root_dir):
                for fn in filenames:
                    register_lnk(os.path.join(dirpath, fn), fn)

        for desk_dir in desktop_dirs:
            if not os.path.exists(desk_dir):
                continue
            for fn in os.listdir(desk_dir):
                register_lnk(os.path.join(desk_dir, fn), fn)

        priority_shortcuts = [
            (
                ["solid works", "solid works cad"],
                "SOLIDWORKS 2017",
                r"C:\ProgramData\Microsoft\Windows\Start Menu\Programs\SOLIDWORKS 2017\SOLIDWORKS 2017.lnk",
            ),
            (
                ["solid works visualize", "visualize"],
                "SOLIDWORKS Visualize 2017",
                r"C:\ProgramData\Microsoft\Windows\Start Menu\Programs\SOLIDWORKS 2017\SOLIDWORKS Visualize 2017.lnk",
            ),
            (
                ["solid works electrical"],
                "SOLIDWORKS Electrical",
                r"C:\ProgramData\Microsoft\Windows\Start Menu\Programs\SOLIDWORKS 2017\SOLIDWORKS Electrical.lnk",
            ),
            (
                ["steam", "steam client"],
                "Steam",
                r"C:\ProgramData\Microsoft\Windows\Start Menu\Programs\Steam\Steam.lnk",
            ),
            (
                ["bambu studio", "bamboo studio", "bambu", "bamboo"],
                "Bambu Studio",
                r"C:\Users\Public\Desktop\Bambu Studio.lnk",
            ),
            (
                ["discord"],
                "Discord",
                os.path.expandvars(r"%APPDATA%\Microsoft\Windows\Start Menu\Programs\Discord Inc\Discord.lnk"),
            ),
            (
                ["circuit maker"],
                "CircuitMaker",
                os.path.expandvars(r"%APPDATA%\Microsoft\Windows\Start Menu\Programs\Altium\CircuitMaker.lnk"),
            ),
            (
                ["cricut", "design space", "cricut design space"],
                "Cricut Design Space",
                os.path.expandvars(r"%APPDATA%\Microsoft\Windows\Start Menu\Programs\Cricut Design Space.lnk"),
            ),
            (
                ["cap cut"],
                "CapCut",
                os.path.expandvars(r"%APPDATA%\Microsoft\Windows\Start Menu\Programs\CapCut\CapCut.lnk"),
            ),
            (
                ["cursor"],
                "Cursor",
                os.path.expandvars(r"%APPDATA%\Microsoft\Windows\Start Menu\Programs\Cursor\Cursor.lnk"),
            ),
            (
                ["grok bot", "grok bots", "grog bot", "grog bots", "rock bot", "rock bots"],
                "Grok Bots",
                os.path.expandvars(r"%APPDATA%\Microsoft\Windows\Start Menu\Programs\Grok Bot.lnk"),
            ),
            (
                ["inkscape", "ink scape"],
                "Inkscape",
                r"C:\Program Files\Inkscape\bin\inkscape.exe",
            ),
        ]
        for keys, disp, path in priority_shortcuts:
            if os.path.exists(path):
                for k in keys:
                    self.app_map[k] = (disp, path)

        if os.path.exists(CUSTOM_APPS_JSON):
            try:
                with open(CUSTOM_APPS_JSON, "r", encoding="utf-8") as f:
                    custom_dict = json.load(f)
                for phrase, info in custom_dict.items():
                    norm = self.normalize_spoken_name(phrase)
                    if norm and isinstance(info, dict):
                        self.app_map[norm] = (info.get("name", phrase), info.get("path", ""))
            except Exception:
                pass

    def add_custom_shortcut(self, voice_phrase: str, display_name: str, target_path: str):
        custom_dict = {}
        if os.path.exists(CUSTOM_APPS_JSON):
            try:
                with open(CUSTOM_APPS_JSON, "r", encoding="utf-8") as f:
                    custom_dict = json.load(f)
            except Exception:
                custom_dict = {}
        norm = self.normalize_spoken_name(voice_phrase)
        custom_dict[norm] = {"name": display_name, "path": target_path}
        with open(CUSTOM_APPS_JSON, "w", encoding="utf-8") as f:
            json.dump(custom_dict, f, indent=2)
        self.app_map[norm] = (display_name, target_path)

    def resolve_and_launch(self, spoken_target: str) -> Optional[str]:
        q = self.normalize_spoken_name(spoken_target)
        if not q:
            return None

        if q in self.app_map:
            disp, path = self.app_map[q]
            if self._launch_target(path):
                return disp

        best_key = None
        best_score = 0.0
        q_tokens = set(q.split())
        for key in self.app_map:
            k_tokens = set(key.split())
            overlap = len(q_tokens & k_tokens)
            if overlap > 0:
                score = overlap / max(len(q_tokens), len(k_tokens))
                if q in key or key in q:
                    score += 0.35
                if score > best_score:
                    best_score = score
                    best_key = key

        if best_key and best_score >= 0.55:
            disp, path = self.app_map[best_key]
            if self._launch_target(path):
                return disp

        close = difflib.get_close_matches(q, list(self.app_map.keys()), n=1, cutoff=0.72)
        if close:
            disp, path = self.app_map[close[0]]
            if self._launch_target(path):
                return disp

        return None

    @staticmethod
    def _launch_target(target: str) -> bool:
        if not target:
            return False
        if target == SOLIDWORKS_AI_GUI_BAT:
            return launch_solidworks_ai_gui()
        if target == ANTIGRAVITY_EXE:
            return AntigravityBridge.focus_or_launch()
        try:
            os.startfile(target)
            return True
        except Exception:
            try:
                subprocess.Popen(target, shell=True)
                return True
            except Exception:
                return False

    CLOSE_ALIASES = {
        "solid works": ("sldworks.exe", "solidworks"),
        "solidworks": ("sldworks.exe", "solidworks"),
        "bambu studio": ("bambu-studio.exe", "bambu studio"),
        "bamboo studio": ("bambu-studio.exe", "bambu studio"),
        "chrome": ("chrome.exe", "google chrome"),
        "google chrome": ("chrome.exe", "google chrome"),
        "edge": ("msedge.exe", "microsoft edge"),
        "microsoft edge": ("msedge.exe", "microsoft edge"),
        "browser": ("chrome.exe", "msedge.exe", "firefox.exe"),
        "internet browser": ("chrome.exe", "msedge.exe", "firefox.exe"),
        "web browser": ("chrome.exe", "msedge.exe", "firefox.exe"),
        "cursor": ("cursor.exe", "cursor"),
        "ink scape": ("inkscape.exe", "inkscape"),
        "inkscape": ("inkscape.exe", "inkscape"),
        "grog bots": ("grok", "grok bot"),
        "grok bots": ("grok", "grok bot"),
        "steam": ("steam.exe", "steam"),
        "discord": ("discord.exe", "discord"),
        "notepad": ("notepad.exe", "notepad"),
        "calculator": ("calculatorapp.exe", "calculator"),
        "anti gravity": ("antigravity.exe", "antigravity"),
        "antigravity": ("antigravity.exe", "antigravity"),
        "excel": ("excel.exe", "excel"),
        "power point": ("powerpnt.exe", "powerpoint"),
        "powerpoint": ("powerpnt.exe", "powerpoint"),
        "teams": ("ms-teams.exe", "teams.exe", "microsoft teams"),
        "zoom": ("zoom.exe", "zoom"),
        "spotify": ("spotify.exe", "spotify"),
    }

    def close_by_spoken_name(self, spoken_target: str) -> Optional[str]:
        """Gracefully closes any open application window matching `spoken_target` via WM_CLOSE."""
        q = self.normalize_spoken_name(spoken_target)
        if not q:
            return None

        tokens: List[str] = list(self.CLOSE_ALIASES.get(q, ()))
        if not tokens:
            tokens = [q, q.replace(" ", "")]
            if q in self.app_map:
                disp, _ = self.app_map[q]
                tokens.append(disp.lower())

        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32
        WM_CLOSE = 0x0010
        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000

        matched_hwnds: List[int] = []
        matched_label = ""

        @ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
        def enum_cb(hwnd, _lp):
            nonlocal matched_label
            if not user32.IsWindowVisible(hwnd):
                return True
            n = user32.GetWindowTextLengthW(hwnd)
            if n <= 0:
                return True
            buf = ctypes.create_unicode_buffer(n + 1)
            user32.GetWindowTextW(hwnd, buf, n + 1)
            title = buf.value
            title_l = title.lower()
            if "stark control software" in title_l or "stark micro hud" in title_l:
                return True

            proc_name = ""
            pid = ctypes.c_ulong(0)
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            if pid.value:
                hproc = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid.value)
                if hproc:
                    try:
                        pbuf = ctypes.create_unicode_buffer(260)
                        plen = ctypes.c_ulong(260)
                        if kernel32.QueryFullProcessImageNameW(hproc, 0, pbuf, ctypes.byref(plen)):
                            proc_name = os.path.basename(pbuf.value).lower()
                    finally:
                        kernel32.CloseHandle(hproc)

            for tok in tokens:
                t = tok.lower()
                if t and (t in title_l or t == proc_name or t in proc_name):
                    matched_hwnds.append(hwnd)
                    if not matched_label:
                        matched_label = proc_name.replace(".exe", "").title() if proc_name else title[:32]
                    break
            return True

        user32.EnumWindows(enum_cb, 0)
        if not matched_hwnds:
            return None
        for hwnd in matched_hwnds:
            user32.PostMessageW(hwnd, WM_CLOSE, 0, 0)
        return matched_label or spoken_target.title()


# Ordered longest/most-specific first so "open solid works control gui" matches before "open solid works"
PHRASE_TO_ACTION: List[Tuple[str, str]] = [
    # --- Hand Mouse Pro (Tony Stark Hand Control) ---
    ("enable hand mouse", "hm_on"),
    ("start hand mouse", "hm_on"),
    ("resume hand mouse", "hm_on"),
    ("resume hand control", "hm_on"),
    ("resume hands", "hm_on"),
    ("resume gestures", "hm_on"),
    ("hand mouse on", "hm_on"),
    ("hand control on", "hm_on"),
    ("resume", "hm_on"),
    ("disable hand mouse", "hm_off"),
    ("pause hand mouse", "hm_off"),
    ("pause hand control", "hm_off"),
    ("pause hands", "hm_off"),
    ("pause gestures", "hm_off"),
    ("stop hand mouse", "hm_off"),
    ("hand mouse off", "hm_off"),
    ("hand control off", "hm_off"),
    ("pause", "hm_off"),
    ("toggle presentation mode", "hm_pres_toggle"),
    ("presentation mode", "hm_pres_toggle"),
    ("laser pointer", "hm_pres_toggle"),
    ("clear drawings", "hm_clear_ink"),
    ("erase drawings", "hm_clear_ink"),
    ("clear ink", "hm_clear_ink"),
    ("far mode on", "hm_far_on"),
    ("far mode off", "hm_far_off"),
    ("swap hands", "hm_swap_hands"),
    ("left hand mouse", "hm_left_hand"),
    ("right hand mouse", "hm_right_hand"),
    ("hand commands on", "hm_cmds_on"),
    ("hand commands off", "hm_cmds_off"),
    ("control all monitors", "hm_mon_0"),
    ("control monitor one", "hm_mon_1"),
    ("control monitor two", "hm_mon_2"),
    ("control monitor three", "hm_mon_3"),
    # --- SolidWorks AI Control GUI (Co-Design Studio) ---
    ("open solid works a i control gui", "sw_ai_gui"),
    ("open solid works ai control gui", "sw_ai_gui"),
    ("open solid works control gui", "sw_ai_gui"),
    ("open solid works a i gui", "sw_ai_gui"),
    ("open solid works ai gui", "sw_ai_gui"),
    ("open solid works a i control", "sw_ai_gui"),
    ("open solid works ai control", "sw_ai_gui"),
    ("open solid works a i", "sw_ai_gui"),
    ("open solid works ai", "sw_ai_gui"),
    ("open solid works gui", "sw_ai_gui"),
    ("open solid works control", "sw_ai_gui"),
    ("open solid works studio", "sw_ai_gui"),
    ("open co design studio", "sw_ai_gui"),
    ("open cad studio", "sw_ai_gui"),
    ("launch solid works a i", "sw_ai_gui"),
    ("launch solid works gui", "sw_ai_gui"),
    ("launch solid works studio", "sw_ai_gui"),
    ("solid works control gui", "sw_ai_gui"),
    ("solid works a i gui", "sw_ai_gui"),
    ("solid works ai gui", "sw_ai_gui"),
    ("solid works studio", "sw_ai_gui"),
    # --- Antigravity IDE & Voice Dictation Commands ---
    ("dictate to anti gravity", "ag_start_dictation"),
    ("ask anti gravity", "ag_start_dictation"),
    ("prompt anti gravity", "ag_start_dictation"),
    ("tell anti gravity", "ag_start_dictation"),
    ("open anti gravity", "ag_focus"),
    ("launch anti gravity", "ag_focus"),
    ("focus anti gravity", "ag_focus"),
    ("anti gravity new chat", "ag_new_chat"),
    ("anti gravity chat", "ag_new_chat"),
    ("anti gravity terminal", "ag_terminal"),
    ("toggle terminal", "ag_terminal"),
    ("anti gravity accept", "ag_accept"),
    ("accept changes", "ag_accept"),
    ("anti gravity save", "ag_save"),
    ("anti gravity send", "ag_enter"),
    ("anti gravity enter", "ag_enter"),
    ("anti gravity stop", "ag_stop"),
    ("stop agent", "ag_stop"),
    # --- Priority Desktop Applications ---
    ("open bambu studio", "app_direct:bambu studio"),
    ("open bamboo studio", "app_direct:bambu studio"),
    ("launch bambu studio", "app_direct:bambu studio"),
    ("launch bamboo studio", "app_direct:bambu studio"),
    ("start bambu studio", "app_direct:bambu studio"),
    ("start bamboo studio", "app_direct:bambu studio"),
    ("open bambu", "app_direct:bambu studio"),
    ("open bamboo", "app_direct:bambu studio"),
    ("bambu studio", "app_direct:bambu studio"),
    ("bamboo studio", "app_direct:bambu studio"),
    ("open solid works", "app_direct:solid works"),
    ("launch solid works", "app_direct:solid works"),
    ("start solid works", "app_direct:solid works"),
    ("open steam", "app_direct:steam"),
    ("launch steam", "app_direct:steam"),
    ("start steam", "app_direct:steam"),
    ("open internet browser", "app_direct:browser"),
    ("open web browser", "app_direct:browser"),
    ("open browser", "app_direct:browser"),
    ("launch browser", "app_direct:browser"),
    ("open google chrome", "app_direct:chrome"),
    ("open chrome", "app_direct:chrome"),
    ("launch chrome", "app_direct:chrome"),
    ("open microsoft edge", "app_direct:edge"),
    ("open edge", "app_direct:edge"),
    ("open discord", "app_direct:discord"),
    ("open cursor", "app_direct:cursor"),
    ("launch cursor", "app_direct:cursor"),
    ("start cursor", "app_direct:cursor"),
    ("open ink scape", "app_direct:ink scape"),
    ("launch ink scape", "app_direct:ink scape"),
    ("start ink scape", "app_direct:ink scape"),
    ("ink scape", "app_direct:ink scape"),
    ("open grog bots", "app_direct:grok bot"),
    ("open grog bot", "app_direct:grok bot"),
    ("open rock bots", "app_direct:grok bot"),
    ("open rock bot", "app_direct:grok bot"),
    ("grog bots", "app_direct:grok bot"),
    ("grog bot", "app_direct:grok bot"),
    ("rock bots", "app_direct:grok bot"),
    ("open calculator", "app_direct:calculator"),
    ("open notepad", "app_direct:notepad"),
    ("open file explorer", "app_direct:file explorer"),
    ("open task manager", "app_direct:task manager"),
    # --- Kinect Camera, 3D Scanner & Mocap Modes ---
    ("regular camera", "mode_regular"),
    ("normal camera", "mode_regular"),
    ("clean camera", "mode_regular"),
    ("webcam mode", "mode_regular"),
    ("portrait mode", "mode_bokeh"),
    ("bokeh mode", "mode_bokeh"),
    ("blur background", "mode_bokeh"),
    ("green screen", "mode_greenscreen"),
    ("chroma key", "mode_greenscreen"),
    ("dark studio", "mode_dark"),
    ("dark background", "mode_dark"),
    ("studio backdrop", "mode_dark"),
    ("night vision", "mode_ir"),
    ("infrared mode", "mode_ir"),
    ("infrared camera", "mode_ir"),
    ("thermal mode", "mode_thermal"),
    ("depth map", "mode_thermal"),
    ("heatmap", "mode_thermal"),
    ("take snapshot", "snapshot"),
    ("take picture", "snapshot"),
    ("take photo", "snapshot"),
    ("capture photo", "snapshot"),
    ("three d scan", "scan_3d"),
    ("scan three d", "scan_3d"),
    ("start scan", "scan_3d"),
    ("capture scan", "scan_3d"),
    ("view scan", "view_scan"),
    ("open scan", "view_scan"),
    ("show point cloud", "view_scan"),
    ("record video", "start_video"),
    ("start video", "start_video"),
    ("stop video", "stop_recording"),
    ("stop recording", "stop_recording"),
    ("zoom in", "zoom_in"),
    ("zoom out", "zoom_out"),
    ("max zoom", "zoom_max"),
    ("reset zoom", "zoom_reset"),
    ("wide angle", "zoom_reset"),
    ("pan left", "pan_left"),
    ("pan right", "pan_right"),
    ("tilt up", "tilt_up"),
    ("tilt down", "tilt_down"),
    ("center camera", "center_cam"),
    ("crop desk", "crop_desk_on"),
    ("hide desk", "crop_desk_on"),
    ("full frame", "crop_desk_off"),
    ("show desk", "crop_desk_off"),
    ("mirror camera", "toggle_mirror"),
    ("flip camera", "toggle_mirror"),
    ("show skeleton", "skeleton_on"),
    ("track body", "skeleton_on"),
    ("motion tracking", "skeleton_on"),
    ("hide skeleton", "skeleton_off"),
    ("stop tracking", "skeleton_off"),
    ("increase brightness", "brighter"),
    ("brighter", "brighter"),
    ("decrease brightness", "darker"),
    ("darker", "darker"),
    ("closer cutoff", "cutoff_closer"),
    ("further cutoff", "cutoff_further"),
    ("save preset", "save_preset"),
    ("save settings", "save_preset"),
    ("reset settings", "reset_all"),
    ("reset all", "reset_all"),
    ("goodbye", "app_exit"),
    ("good bye", "app_exit"),
    ("shut down stark", "app_exit"),
    ("exit stark control", "app_exit"),
]


class KinectVoiceCommandEngine:
    """
    Asynchronous 16 kHz voice command recognizer + universal PC app launcher +
    free-form Antigravity voice dictation engine.
    """

    def __init__(
        self,
        model_dir: str,
        on_command: Callable[[str, str], None],
        on_partial: Optional[Callable[[str], None]] = None,
        extra_phrases_provider: Optional[Callable[[], List[str]]] = None,
        on_context_voice: Optional[Callable[[str], Optional[str]]] = None,
        sample_rate: int = 16000,
    ):
        self.model_dir = model_dir
        self.on_command = on_command
        self.on_partial = on_partial
        self.extra_phrases_provider = extra_phrases_provider
        self.on_context_voice = on_context_voice
        self.sample_rate = sample_rate

        self.app_launcher = PCProgramLauncher()
        self.enabled: bool = True
        self.require_wake_word: bool = False
        self.wake_word_mode: str = "astro"  # "astro", "computer", "jarvis", "friday", "stark", "custom"
        self.custom_wake_word: str = ""
        self.play_chime: bool = True
        self.auto_submit_antigravity: bool = True
        self.ready: bool = False
        self.status_message: str = "Loading offline voice model..."

        self._audio_queue: "queue.Queue[bytes]" = queue.Queue(maxsize=60)
        self._running = True
        self._last_trigger_time = 0.0
        self._last_trigger_action = ""
        self._wake_window_until = 0.0
        self._dictation_mode_until = 0.0
        self._assistant_listen_until = 0.0
        self._assistant_listen_cb: Optional[Callable[[str], None]] = None
        self.is_speaking_fn: Optional[Callable[[], bool]] = None
        self.min_word_conf: float = 0.72
        self._echo_cooldown_until: float = 0.0
        self._reload_grammar_requested = False
        self._phonetic_to_custom: Dict[str, str] = {}

        if model_dir:
            self._worker = threading.Thread(target=self._loop, daemon=True)
            self._worker.start()

    def start_antigravity_dictation_mode(self, duration_sec: float = 15.0):
        """Activates free-form English dictation mode for the next utterance."""
        self._dictation_mode_until = time.perf_counter() + duration_sec
        if self.play_chime:
            threading.Thread(
                target=lambda: (winsound.Beep(1046, 60), winsound.Beep(1568, 90)),
                daemon=True,
            ).start()
        if self.on_partial:
            self.on_partial("🎙️ DICTATING TO ANTIGRAVITY — Speak your prompt now...")

    BUILTIN_WAKE_WORDS = ("astro", "computer", "jarvis", "friday", "stark")

    def get_active_wake_words(self) -> List[str]:
        mode = (self.wake_word_mode or "astro").strip().lower()
        if mode == "custom":
            cw = re.sub(r"[^a-z\s]", "", (self.custom_wake_word or "").strip().lower()).strip()
            return [cw] if cw else ["astro"]
        if mode in self.BUILTIN_WAKE_WORDS:
            return [mode]
        return ["astro"]

    def set_wake_word_config(self, require: bool, mode: str, custom: str = "", reload_grammar: bool = True):
        self.require_wake_word = bool(require)
        self.wake_word_mode = (mode or "jarvis").strip().lower()
        self.custom_wake_word = (custom or "").strip().lower()
        self._wake_window_until = 0.0
        if reload_grammar and self.ready:
            self._reload_grammar_requested = True

    def build_grammar_list(self, model=None) -> List[str]:
        def valid_phrase(p: str) -> bool:
            if model is None:
                return True
            for w in p.split():
                if w == "[unk]":
                    continue
                if model.vosk_model_find_word(w) == -1:
                    return False
            return True

        base_cmds: List[str] = []
        for p, _ in PHRASE_TO_ACTION:
            if valid_phrase(p):
                base_cmds.append(p)
        self._phonetic_to_custom.clear()
        if self.extra_phrases_provider is not None:
            try:
                for ep in self.extra_phrases_provider():
                    ep_clean = ep.strip().lower()
                    if not ep_clean:
                        continue
                    if valid_phrase(ep_clean):
                        base_cmds.append(ep_clean)
                    else:
                        # Try brand-split / phonetic fallback so custom commands with OOV words still work
                        alt = ep_clean
                        for k, v in PCProgramLauncher.BRAND_SPLITS.items():
                            alt = alt.replace(k, v)
                        alt = re.sub(r"\bgrok\b", "grog", alt)
                        if valid_phrase(alt):
                            base_cmds.append(alt)
                            self._phonetic_to_custom[alt] = ep_clean
            except Exception:
                pass
        for app_key in self.app_launcher.app_map.keys():
            if valid_phrase(app_key):
                base_cmds.append(f"open {app_key}")
                base_cmds.append(f"launch {app_key}")
                base_cmds.append(f"start {app_key}")
                base_cmds.append(f"close {app_key}")
                base_cmds.append(f"quit {app_key}")
                base_cmds.append(f"exit {app_key}")
        for alias_key in self.app_launcher.CLOSE_ALIASES.keys():
            if valid_phrase(alias_key):
                base_cmds.append(f"close {alias_key}")
                base_cmds.append(f"quit {alias_key}")
                base_cmds.append(f"exit {alias_key}")

        phrases = ["[unk]", "goodbye astro", "good bye astro"]
        for bw in self.BUILTIN_WAKE_WORDS:
            if valid_phrase(bw):
                phrases.append(bw)
                phrases.append(f"hey {bw}")
        active_wakes = [w for w in self.get_active_wake_words() if valid_phrase(w)]
        for w in active_wakes:
            phrases.append(w)
            phrases.append(f"hey {w}")

        phrases.extend(base_cmds)
        if self.require_wake_word and active_wakes:
            for w in active_wakes:
                for cmd in base_cmds:
                    phrases.append(f"{w} {cmd}")
                    phrases.append(f"hey {w} {cmd}")
        return sorted(set(phrases))

    def request_grammar_reload(self):
        self.app_launcher.rebuild_index()
        self._reload_grammar_requested = True

    def start_assistant_listen(self, callback: Callable[[str], None], timeout_sec: float = 12.0, continuous: bool = False):
        """Capture unconstrained spoken sentence(s) via Vosk and pass to callback(text)."""
        self._assistant_listen_cb = callback
        self._assistant_continuous = bool(continuous)
        self._assistant_listen_until = time.perf_counter() + max(3.0, timeout_sec)

    def stop_assistant_listen(self):
        self._assistant_continuous = False
        self._assistant_listen_until = 0.0
        self._assistant_listen_cb = None

    def feed_pcm16(self, pcm16_array: np.ndarray):
        if not self.enabled or not self.ready:
            return
        now = time.perf_counter()
        if self.is_speaking_fn is not None and self.is_speaking_fn():
            self._echo_cooldown_until = now + 0.45
            raw = b"\x00" * (pcm16_array.size * 2)
        elif now < self._echo_cooldown_until:
            raw = b"\x00" * (pcm16_array.size * 2)
        else:
            raw = pcm16_array.tobytes()
        try:
            self._audio_queue.put_nowait(raw)
        except queue.Full:
            pass

    def _play_confirm_beep(self):
        if not self.play_chime:
            return

        def beep_worker():
            try:
                winsound.Beep(880, 55)
                winsound.Beep(1320, 75)
            except Exception:
                pass

        threading.Thread(target=beep_worker, daemon=True).start()

    def _match_and_dispatch(self, text: str, allow_app_launch: bool = True) -> bool:
        clean = text.strip().lower().replace("[unk]", "").strip()
        if not clean:
            return False

        now = time.perf_counter()
        wake_words = self.get_active_wake_words()
        matched_wake = ""
        for w in wake_words:
            if re.search(rf"\b{re.escape(w)}\b", clean):
                matched_wake = w
                break
        has_wake = bool(matched_wake)

        if self.require_wake_word and not (has_wake or now < self._wake_window_until):
            return False

        cmd_text = clean
        for w in wake_words:
            cmd_text = re.sub(rf"\bhey\s+{re.escape(w)}\b", " ", cmd_text)
            cmd_text = re.sub(rf"\b{re.escape(w)}\b", " ", cmd_text)
        cmd_text = re.sub(r"\s+", " ", cmd_text).strip()

        if has_wake and not cmd_text:
            self._wake_window_until = now + 6.0
            if self.play_chime:
                threading.Thread(target=lambda: winsound.Beep(1046, 55), daemon=True).start()
            self.on_command("wake_listening", matched_wake)
            return True

        # 1. Check Studio Camera / Scan / Mocap / Direct Priority Apps / Antigravity / SolidWorks AI GUI
        for phrase, action_id in PHRASE_TO_ACTION:
            if phrase in cmd_text:
                if action_id == "sw_ai_gui":
                    if action_id == self._last_trigger_action and (now - self._last_trigger_time) < 2.5:
                        return False
                    self._last_trigger_action = action_id
                    self._last_trigger_time = now
                    self._play_confirm_beep()
                    launch_solidworks_ai_gui()
                    self.on_command("app_launched:SolidWorks AI Control GUI (Co-Design Studio)", phrase)
                    return True

                if action_id == "ag_start_dictation":
                    if action_id == self._last_trigger_action and (now - self._last_trigger_time) < 2.0:
                        return False
                    self._last_trigger_action = action_id
                    self._last_trigger_time = now
                    self.start_antigravity_dictation_mode(duration_sec=16.0)
                    self.on_command("ag_dictation_started", phrase)
                    return True

                if action_id.startswith("ag_"):
                    if action_id == self._last_trigger_action and (now - self._last_trigger_time) < 1.5:
                        return False
                    self._last_trigger_action = action_id
                    self._last_trigger_time = now
                    self._play_confirm_beep()
                    if action_id == "ag_focus":
                        AntigravityBridge.focus_or_launch()
                    elif action_id == "ag_new_chat":
                        AntigravityBridge.send_keys_to_antigravity("^l")
                    elif action_id == "ag_terminal":
                        AntigravityBridge.send_keys_to_antigravity("^`")
                    elif action_id == "ag_accept":
                        AntigravityBridge.send_keys_to_antigravity("%{ENTER}")
                    elif action_id == "ag_save":
                        AntigravityBridge.send_keys_to_antigravity("^s")
                    elif action_id == "ag_enter":
                        AntigravityBridge.send_keys_to_antigravity("{ENTER}")
                    elif action_id == "ag_stop":
                        AntigravityBridge.send_keys_to_antigravity("{ESC}")
                    self.on_command(action_id, phrase)
                    return True

                if action_id.startswith("app_direct:"):
                    if action_id == self._last_trigger_action and (now - self._last_trigger_time) < 2.5:
                        return False
                    app_key = action_id.split("app_direct:", 1)[1]
                    launched_name = self.app_launcher.resolve_and_launch(app_key)
                    if launched_name:
                        self._last_trigger_action = action_id
                        self._last_trigger_time = now
                        self._wake_window_until = 0.0
                        self._play_confirm_beep()
                        self.on_command(f"app_launched:{launched_name}", phrase)
                        return True
                    continue

                if action_id == self._last_trigger_action and (now - self._last_trigger_time) < 1.25:
                    return False
                self._last_trigger_action = action_id
                self._last_trigger_time = now
                self._wake_window_until = 0.0
                self._play_confirm_beep()
                self.on_command(action_id, phrase)
                return True

        # 2. Active-App Context Voice Commands & Custom User Voice Commands
        if self.on_context_voice is not None:
            try:
                mapped_cmd = self._phonetic_to_custom.get(cmd_text, cmd_text)
                ctx_phrases = self.extra_phrases_provider() if self.extra_phrases_provider else []
                for cp in sorted(ctx_phrases, key=len, reverse=True):
                    cp_l = cp.strip().lower()
                    if cp_l and (cp_l in cmd_text or cp_l in mapped_cmd):
                        action_key = f"ctx_voice:{cp_l}"
                        if action_key == self._last_trigger_action and (now - self._last_trigger_time) < 1.5:
                            return False
                        executed_label = self.on_context_voice(cp_l)
                        if executed_label:
                            self._last_trigger_action = action_key
                            self._last_trigger_time = now
                            self._wake_window_until = 0.0
                            self._play_confirm_beep()
                            self.on_command(f"ctx_executed:{executed_label}", cp_l)
                            return True
            except Exception:
                pass

        # 3. Universal Program Launcher ("open <program>", "launch <program>", "start <program>")
        if allow_app_launch:
            m = re.search(r"\b(?:open|launch|start)\s+([a-z\s]{3,40})$", cmd_text)
            if m:
                target_spoken = m.group(1).strip()
                if target_spoken not in ("scan", "video", "recording", "photo", "picture", "snapshot", "camera"):
                    action_key = f"launch_app:{target_spoken}"
                    if action_key == self._last_trigger_action and (now - self._last_trigger_time) < 2.5:
                        return False
                    launched_name = self.app_launcher.resolve_and_launch(target_spoken)
                    if launched_name:
                        self._last_trigger_action = action_key
                        self._last_trigger_time = now
                        self._wake_window_until = 0.0
                        self._play_confirm_beep()
                        self.on_command(f"app_launched:{launched_name}", f"open {target_spoken}")
                        return True

            m_close = re.search(r"\b(?:close|quit|exit)\s+([a-z\s]{2,40})$", cmd_text)
            if m_close:
                target_spoken = m_close.group(1).strip()
                if target_spoken not in ("window", "this", "app", "application"):
                    action_key = f"close_app:{target_spoken}"
                    if action_key == self._last_trigger_action and (now - self._last_trigger_time) < 2.0:
                        return False
                    closed_name = self.app_launcher.close_by_spoken_name(target_spoken)
                    if closed_name:
                        self._last_trigger_action = action_key
                        self._last_trigger_time = now
                        self._wake_window_until = 0.0
                        self._play_confirm_beep()
                        self.on_command(f"app_closed:{closed_name}", f"close {target_spoken}")
                        return True

        return False

    def _loop(self):
        try:
            import vosk
            vosk.SetLogLevel(-1)
            if not os.path.exists(self.model_dir):
                self.status_message = f"Voice model not found at {self.model_dir}"
                return
            model = vosk.Model(self.model_dir)
            rec = vosk.KaldiRecognizer(model, self.sample_rate, json.dumps(self.build_grammar_list(model)))
            rec.SetWords(True)
            rec_free = vosk.KaldiRecognizer(model, self.sample_rate)
            rec_free.SetWords(True)
            self.ready = True
            self.status_message = "🎙️ Voice Control ACTIVE"
        except Exception as e:
            self.status_message = f"Voice engine error: {e}"
            return

        while self._running:
            if self._reload_grammar_requested:
                self._reload_grammar_requested = False
                try:
                    rec = vosk.KaldiRecognizer(model, self.sample_rate, json.dumps(self.build_grammar_list(model)))
                    rec.SetWords(True)
                except Exception:
                    pass

            try:
                data = self._audio_queue.get(timeout=0.1)
            except queue.Empty:
                continue

            if not self.enabled:
                continue

            # Keep Alexa-style listen window alive while Astro is still speaking his reply
            if self._assistant_listen_cb is not None and self.is_speaking_fn is not None and self.is_speaking_fn():
                if self._assistant_listen_until > 0:
                    self._assistant_listen_until = max(self._assistant_listen_until, time.perf_counter() + 10.0)

            # If in Free-Form Astro Assistant Listen Mode, decode unconstrained speech
            if time.perf_counter() < self._assistant_listen_until and self._assistant_listen_cb is not None:
                if rec_free.AcceptWaveform(data):
                    res = json.loads(rec_free.Result())
                    spoken_prompt = res.get("text", "").strip()
                    words_f = res.get("result", [])
                    avg_f = (sum(float(w.get("conf", 1.0)) for w in words_f) / len(words_f)) if words_f else 1.0
                    if len(spoken_prompt) >= 2 and avg_f >= 0.60:
                        cb = self._assistant_listen_cb
                        if spoken_prompt.lower() in ("goodbye", "goodbye astro", "thanks astro", "thank you astro", "stop listening", "that's all", "never mind"):
                            self.stop_assistant_listen()
                        elif not getattr(self, "_assistant_continuous", False):
                            self._assistant_listen_until = 0.0
                            self._assistant_listen_cb = None
                        else:
                            self._assistant_listen_until = time.perf_counter() + 14.0
                        rec.Reset()
                        rec_free.Reset()
                        try:
                            cb(spoken_prompt)
                        except Exception:
                            pass
                else:
                    part = json.loads(rec_free.PartialResult()).get("partial", "").strip()
                    if part and self.on_partial is not None:
                        self.on_partial(f'🎙️ Astro™ listening: "{part}..."')
                continue

            # If in Free-Form Antigravity Dictation Mode, decode unconstrained speech
            if time.perf_counter() < self._dictation_mode_until:
                if rec_free.AcceptWaveform(data):
                    res = json.loads(rec_free.Result())
                    spoken_prompt = res.get("text", "").strip()
                    if len(spoken_prompt) >= 3:
                        self._dictation_mode_until = 0.0
                        self._play_confirm_beep()
                        AntigravityBridge.send_voice_prompt(spoken_prompt, auto_submit=self.auto_submit_antigravity)
                        self.on_command(f"ag_dictated:{spoken_prompt}", spoken_prompt)
                        rec.Reset()
                        rec_free.Reset()
                else:
                    part = json.loads(rec_free.PartialResult()).get("partial", "").strip()
                    if part and self.on_partial is not None:
                        self.on_partial(f'🎙️ Dictating to Antigravity: "{part}..."')
                continue

            # Run unconstrained recognizer in parallel for one-breath "Hey Astro, <question>"
            free_handled = False
            if rec_free.AcceptWaveform(data):
                f_res = json.loads(rec_free.Result())
                f_text = f_res.get("text", "").strip().lower()
                f_words = f_res.get("result", [])
                f_conf = (sum(float(w.get("conf", 1.0)) for w in f_words) / len(f_words)) if f_words else 0.0
                if f_text and f_conf >= self.min_word_conf:
                    wake_words = self.get_active_wake_words()
                    matched_w = next((w for w in wake_words if re.search(rf"\b{re.escape(w)}\b", f_text)), "")
                    if matched_w:
                        cmd_q = f_text
                        for w in wake_words:
                            cmd_q = re.sub(rf"\bhey\s+{re.escape(w)}\b", " ", cmd_q)
                            cmd_q = re.sub(rf"\b{re.escape(w)}\b", " ", cmd_q)
                        cmd_q = re.sub(r"\s+", " ", cmd_q).strip()
                        if cmd_q and len(cmd_q.split()) >= 2:
                            if self._match_and_dispatch(f_text, allow_app_launch=True):
                                rec.Reset()
                                free_handled = True
                            else:
                                self._wake_window_until = 0.0
                                self.on_command(f"assistant_query:{cmd_q}", f_text)
                                rec.Reset()
                                free_handled = True

            if free_handled:
                continue

            if rec.AcceptWaveform(data):
                res = json.loads(rec.Result())
                text = res.get("text", "").strip()
                words = res.get("result", [])
                if text and "[unk]" not in text.split():
                    if words:
                        avg_conf = sum(float(w.get("conf", 1.0)) for w in words) / len(words)
                        min_req = 0.78 if len(words) == 1 else self.min_word_conf
                        if avg_conf < min_req:
                            continue
                    if self._match_and_dispatch(text, allow_app_launch=True):
                        rec_free.Reset()
            else:
                part = json.loads(rec.PartialResult()).get("partial", "")
                if part:
                    clean_p = part.replace("[unk]", "").strip()
                    if clean_p and self.on_partial is not None:
                        self.on_partial(clean_p)

    def stop(self):
        self._running = False


class StarkVoiceResponder:
    """
    Non-blocking TTS responder supporting ElevenLabs Neural Voice (PCM 24kHz)
    with automatic fallback to offline Windows SAPI5 (pyttsx3) + custom .WAV.
    """

    def __init__(self):
        self.enabled: bool = True
        self.voice_name: str = ""
        self.rate: int = 190
        self.custom_wake_wav: str = ""
        self.use_elevenlabs: bool = True
        self.elevenlabs_api_key: str = ""
        self.elevenlabs_voice_id: str = ""
        self.elevenlabs_model_id: str = "eleven_turbo_v2_5"
        self.elevenlabs_stability: float = 0.45
        self.elevenlabs_similarity: float = 0.80
        self.on_speaking_state: Optional[Callable[[bool], None]] = None
        self._queue: "queue.Queue[Optional[str]]" = queue.Queue(maxsize=12)
        self._running = True
        self._load_elevenlabs_settings()
        self._thread = threading.Thread(target=self._worker, daemon=True)
        self._thread.start()

    def _load_elevenlabs_settings(self):
        try:
            from astro_assistant import load_assistant_settings

            cfg = load_assistant_settings()
            self.use_elevenlabs = bool(cfg.get("use_elevenlabs", True))
            self.elevenlabs_api_key = str(cfg.get("elevenlabs_api_key", "") or "")
            self.elevenlabs_voice_id = str(cfg.get("elevenlabs_voice_id", "") or "")
            self.elevenlabs_model_id = str(cfg.get("elevenlabs_model_id", "eleven_turbo_v2_5") or "eleven_turbo_v2_5")
            self.elevenlabs_stability = float(cfg.get("elevenlabs_stability", 0.45))
            self.elevenlabs_similarity = float(cfg.get("elevenlabs_similarity", 0.80))
        except Exception:
            pass

    def _notify_speaking(self, state: bool):
        if self.on_speaking_state is not None:
            try:
                self.on_speaking_state(state)
            except Exception:
                pass

    @staticmethod
    def list_voices() -> List[str]:
        try:
            import pyttsx3

            eng = pyttsx3.init()
            names = [str(v.name) for v in eng.getProperty("voices") if getattr(v, "name", None)]
            eng.stop()
            return names
        except Exception:
            return []

    def speak(self, text: str):
        if not self.enabled or not text.strip():
            return
        try:
            self._queue.put_nowait(text.strip())
        except queue.Full:
            pass

    def play_wake_response(self, default_text: str = "Yes?"):
        if not self.enabled:
            return
        wav = (self.custom_wake_wav or "").strip()
        if wav and os.path.exists(wav):
            try:
                winsound.PlaySound(wav, winsound.SND_FILENAME | winsound.SND_ASYNC)
                return
            except Exception:
                pass
        self.speak(default_text)

    def _worker(self):
        eng = None
        last_voice = None
        last_rate = None
        try:
            import pyttsx3

            eng = pyttsx3.init()
        except Exception:
            eng = None

        while self._running:
            try:
                txt = self._queue.get(timeout=0.5)
            except queue.Empty:
                continue
            if txt is None:
                break
            self._notify_speaking(True)
            spoke_eleven = False
            if self.use_elevenlabs and self.elevenlabs_api_key.strip() and self.elevenlabs_voice_id.strip():
                try:
                    import numpy as np
                    import sounddevice as sd
                    from astro_assistant import synthesize_elevenlabs_pcm24k

                    pcm = synthesize_elevenlabs_pcm24k(
                        self.elevenlabs_api_key,
                        self.elevenlabs_voice_id,
                        txt,
                        model_id=self.elevenlabs_model_id,
                        stability=self.elevenlabs_stability,
                        similarity_boost=self.elevenlabs_similarity,
                    )
                    if pcm:
                        audio = np.frombuffer(pcm, dtype=np.int16)
                        sd.play(audio, samplerate=24000, blocking=True)
                        spoke_eleven = True
                except Exception:
                    spoke_eleven = False

            if not spoke_eleven and eng is not None:
                try:
                    if self.voice_name and self.voice_name != last_voice:
                        for v in eng.getProperty("voices"):
                            if str(v.name) == self.voice_name:
                                eng.setProperty("voice", v.id)
                                last_voice = self.voice_name
                                break
                    if self.rate != last_rate:
                        eng.setProperty("rate", int(self.rate))
                        last_rate = self.rate
                    eng.say(txt)
                    eng.runAndWait()
                except Exception:
                    pass
            self._notify_speaking(False)

    def stop(self):
        self._running = False
        try:
            self._queue.put_nowait(None)
        except Exception:
            pass


AstroVoiceResponder = StarkVoiceResponder

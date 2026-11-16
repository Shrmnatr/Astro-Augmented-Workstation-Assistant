# -*- coding: utf-8 -*-
"""
kinect_power_hub.py
Unified Desktop Control Center for the Xbox One Kinect (Kinect v2) Power Suite
Provides a dark-mode Windows GUI dashboard and CLI launcher for:
  - Module 1: High-Precision Open3D 3D Scanner (TSDF Volumetric Fusion + Temporal Super-Resolution)
  - Module 2: Hybrid 3D Motion Tracker (ToF 25-Joint Skeleton + AI Hands/Face + 1-Euro Filter + OSC)
  - Module 3: Hardware Depth-Keyed Camera, Active IR Night-Vision & 4-Mic Beamforming Studio
  - Module 4: Turnkey External Power Tool Installer (SDK 2.0, OBS + obs-kinect, Equalizer APO, RTAB-Map)
"""

import os
import subprocess
import sys
import threading
import tkinter as tk
from tkinter import messagebox, ttk

import open3d as o3d

from kinect_v2_core import KinectV2Core

WORKSPACE_DIR = os.path.dirname(os.path.abspath(__file__))
PYTHON_EXE = os.path.join(WORKSPACE_DIR, ".venv", "Scripts", "python.exe")
if not os.path.exists(PYTHON_EXE):
    PYTHON_EXE = sys.executable


class KinectPowerHubGUI:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.root.title("Xbox One Kinect v2 — PC Power Suite Control Center")
        self.root.geometry("760x580")
        self.root.configure(bg="#12141a")

        self._build_ui()
        self.root.after(200, self._probe_hardware_async)

    def _build_ui(self):
        # Header
        hdr = tk.Frame(self.root, bg="#1b1f2a", padx=20, pady=14)
        hdr.pack(fill=tk.X)

        tk.Label(
            hdr,
            text="XBOX ONE KINECT V2 — PC POWER SUITE",
            font=("Segoe UI", 15, "bold"),
            fg="#00ffcc",
            bg="#1b1f2a",
        ).pack(anchor="w")
        tk.Label(
            hdr,
            text="Time-of-Flight 3D Scanner • Hybrid AI+ToF 3D Mocap • Hardware Depth-Key Camera • 4-Mic Array Beamforming",
            font=("Segoe UI", 9),
            fg="#a0aab8",
            bg="#1b1f2a",
        ).pack(anchor="w", pady=(2, 0))

        # Hardware Telemetry Banner
        self.status_frame = tk.Frame(self.root, bg="#171a22", padx=20, pady=10)
        self.status_frame.pack(fill=tk.X, padx=18, pady=(12, 6))

        self.hw_label = tk.Label(
            self.status_frame,
            text="Probing Kinect v2 Hardware & EEPROM Intrinsics...",
            font=("Consolas", 9),
            fg="#70e0ff",
            bg="#171a22",
            justify=tk.LEFT,
        )
        self.hw_label.pack(anchor="w")

        # Main Modules Grid
        cards = tk.Frame(self.root, bg="#12141a", padx=18, pady=6)
        cards.pack(fill=tk.BOTH, expand=True)

        self._add_module_card(
            cards,
            title="1. High-Precision 3D Scanner (Open3D TSDF & Super-Resolution)",
            desc="Replaces Microsoft 3D Scan. Uses factory EEPROM lens intrinsics, ToF flying-pixel edge stripping,\n"
                 "20-frame temporal super-resolution stacking, and 6-DoF RGB-D TSDF fusion (.ply & .obj export).",
            btn1_text="Launch Interactive 3D Scanner",
            btn1_cmd=lambda: self._spawn_script("scanner_3d_tsdf.py"),
            btn2_text="Quick 20-Frame 3D Scan + View",
            btn2_cmd=self._quick_scan_and_view,
        )

        self._add_module_card(
            cards,
            title="2. Hybrid 3D Motion Tracker (ToF 25-Joint + AI Hands/Face + OSC)",
            desc="Fuses hardware 25-joint metric 3D skeletons & bone quaternions with MediaPipe 21-joint hands & face\n"
                 "projected onto the ToF depth map, smoothed by a 1-Euro velocity filter with live UDP OSC output.",
            btn1_text="Launch 3D Motion Tracker",
            btn1_cmd=lambda: self._spawn_script("motion_tracker_hybrid.py"),
            btn2_text="Open Mocap Recordings",
            btn2_cmd=lambda: self._open_folder("mocap_recordings"),
        )

        self._add_module_card(
            cards,
            title="3. Camera & 4-Mic Array Studio (Depth Green Screen, Bokeh & IR Night Vision)",
            desc="Hardware ToF depth-keyed background removal (zero AI flicker), real optical depth-of-field bokeh,\n"
                 "Active IR zero-light night vision, Virtual Camera streaming, and 4-Mic beamforming radar + WAV recorder.",
            btn1_text="Launch Camera & Mic Studio",
            btn1_cmd=lambda: self._spawn_script("camera_mic_studio.py"),
            btn2_text="Open Scans & Snapshots Folder",
            btn2_cmd=lambda: self._open_folder("scans"),
        )

        # Footer Bar
        ftr = tk.Frame(self.root, bg="#12141a", padx=18, pady=10)
        ftr.pack(fill=tk.X)

        tk.Button(
            ftr,
            text="Install External Turnkey Tools (SDK 2.0 / OBS / Equalizer APO / RTAB-Map)",
            command=self._run_external_installer,
            bg="#2b3346",
            fg="#ffffff",
            activebackground="#3b4660",
            activeforeground="#00ffcc",
            font=("Segoe UI", 9, "bold"),
            relief=tk.FLAT,
            padx=12,
            pady=6,
        ).pack(side=tk.LEFT)

        tk.Button(
            ftr,
            text="Refresh Sensor Status",
            command=self._probe_hardware_async,
            bg="#232834",
            fg="#c0cad8",
            relief=tk.FLAT,
            font=("Segoe UI", 9),
            padx=12,
            pady=6,
        ).pack(side=tk.RIGHT)

    def _add_module_card(self, parent, title, desc, btn1_text, btn1_cmd, btn2_text, btn2_cmd):
        card = tk.Frame(parent, bg="#1b1f2a", padx=16, pady=12, highlightbackground="#2c3344", highlightthickness=1)
        card.pack(fill=tk.X, pady=6)

        tk.Label(card, text=title, font=("Segoe UI", 11, "bold"), fg="#ffffff", bg="#1b1f2a").pack(anchor="w")
        tk.Label(card, text=desc, font=("Segoe UI", 9), fg="#9aa4b4", bg="#1b1f2a", justify=tk.LEFT).pack(
            anchor="w", pady=(3, 8)
        )

        btn_row = tk.Frame(card, bg="#1b1f2a")
        btn_row.pack(anchor="w")

        tk.Button(
            btn_row,
            text=btn1_text,
            command=btn1_cmd,
            bg="#00b894",
            fg="#0b0e12",
            activebackground="#00e6b8",
            font=("Segoe UI", 9, "bold"),
            relief=tk.FLAT,
            padx=14,
            pady=5,
        ).pack(side=tk.LEFT, padx=(0, 10))

        tk.Button(
            btn_row,
            text=btn2_text,
            command=btn2_cmd,
            bg="#2d3548",
            fg="#e0e6f0",
            activebackground="#3c465e",
            font=("Segoe UI", 9),
            relief=tk.FLAT,
            padx=12,
            pady=5,
        ).pack(side=tk.LEFT)

    def _probe_hardware_async(self):
        def worker():
            try:
                with KinectV2Core(
                    enable_color=False,
                    enable_depth=True,
                    enable_ir=False,
                    enable_body=False,
                    enable_body_index=False,
                    enable_audio_beam=True,
                ) as k:
                    intr = k.intrinsics
                    beam = k.get_audio_beam()
                    beam_txt = f"{beam.beam_angle_deg:+.1f} deg" if beam else "Ready"
                    msg = (
                        f"[ONLINE] Xbox One Kinect v2 (WDF Interface 0 + 4-Mic Array) | GPU: NVIDIA GTX 1060 6GB\n"
                        f"Factory EEPROM Intrinsics: fx={intr.fx:.2f}px, fy={intr.fy:.2f}px, "
                        f"cx={intr.cx:.2f}, cy={intr.cy:.2f} | Radial k1={intr.k1:.4f}, k2={intr.k2:.4f} | Mic Beam: {beam_txt}"
                    )
                    self.root.after(0, lambda: self.hw_label.config(text=msg, fg="#00ffaa"))
            except Exception as e:
                self.root.after(
                    0,
                    lambda: self.hw_label.config(
                        text=f"[WARNING] Sensor check: {e}", fg="#ffaa44"
                    ),
                )

        threading.Thread(target=worker, daemon=True).start()

    def _spawn_script(self, script_name: str, extra_args=None):
        cmd = [PYTHON_EXE, os.path.join(WORKSPACE_DIR, script_name)]
        if extra_args:
            cmd.extend(extra_args)
        subprocess.Popen(cmd, cwd=WORKSPACE_DIR)

    def _quick_scan_and_view(self):
        def worker():
            try:
                from scanner_3d_tsdf import Kinect3DScanner
                scanner = Kinect3DScanner(
                    output_dir=os.path.join(WORKSPACE_DIR, "scans"),
                    min_depth_mm=400,
                    max_depth_mm=5000,
                )
                with KinectV2Core(
                    enable_color=True,
                    enable_depth=True,
                    enable_ir=False,
                    enable_body=False,
                    enable_body_index=False,
                    enable_audio_beam=False,
                ) as k:
                    for _ in range(12):
                        k.get_depth_frame()
                        k.get_color_frame()
                    pcd_path, mesh_path, pcd, _ = scanner.capture_temporal_superres_scan(
                        k, num_frames=20, tag="quick_superres"
                    )
                if len(pcd.points) > 0:
                    o3d.visualization.draw_geometries(
                        [pcd], window_name=f"Kinect v2 3D Scan ({len(pcd.points)} pts) - {os.path.basename(pcd_path)}"
                    )
            except Exception as e:
                self.root.after(0, lambda: messagebox.showerror("Scan Error", str(e)))

        threading.Thread(target=worker, daemon=True).start()

    def _open_folder(self, folder_name: str):
        path = os.path.join(WORKSPACE_DIR, folder_name)
        os.makedirs(path, exist_ok=True)
        os.startfile(path)

    def _run_external_installer(self):
        ps_script = os.path.join(WORKSPACE_DIR, "install_power_tools.ps1")
        subprocess.Popen(
            ["powershell.exe", "-NoExit", "-ExecutionPolicy", "Bypass", "-File", ps_script],
            cwd=WORKSPACE_DIR,
        )


def main():
    root = tk.Tk()
    app = KinectPowerHubGUI(root)
    root.mainloop()


if __name__ == "__main__":
    main()

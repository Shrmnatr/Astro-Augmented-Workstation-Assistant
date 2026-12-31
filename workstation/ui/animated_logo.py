# -*- coding: utf-8 -*-
"""
workstation/ui/animated_logo.py
Live energized circuit logo widget for Astraxis Studio.
Pulses smoothly between Datum Blue (#4D8DFF) and Warm Orange (#FF7A2F)
outward from the palm ring along all circuit traces to the fingertips.
"""

import math
import os
from typing import List

import numpy as np
from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import QLabel


class AnimatedCircuitLogo(QLabel):
    """Pre-cached zero-CPU 24-frame animated live-circuit QLabel."""

    def __init__(self, logo_path: str, size: int = 196, fps_ms: int = 45, parent=None):
        super().__init__(parent)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setFixedSize(size, size)
        self.setStyleSheet("border: none; background: transparent;")
        self._frames: List[QPixmap] = []
        self._idx = 0

        if os.path.exists(logo_path):
            self._frames = self._build_frames(logo_path, size, num_frames=28)

        if self._frames:
            self.setPixmap(self._frames[0])
            self._timer = QTimer(self)
            self._timer.setInterval(fps_ms)
            self._timer.timeout.connect(self._advance)
            self._timer.start()
        else:
            self._timer = None

    @staticmethod
    def _build_frames(logo_path: str, size: int, num_frames: int = 28) -> List[QPixmap]:
        from PIL import Image

        pil = Image.open(logo_path).convert("RGBA").resize((size, size), Image.LANCZOS)
        arr = np.array(pil, dtype=np.float32)
        rgb = arr[:, :, :3]
        alpha = arr[:, :, 3]  # 0..255

        # Normalized coordinate grid centered on the palm power ring (~0.51, 0.63)
        yy, xx = np.mgrid[0:size, 0:size].astype(np.float32) / float(size)
        dist = np.sqrt((xx - 0.51) ** 2 + (yy - 0.63) ** 2)

        # Colors: Datum Blue (#4D8DFF), Bright White (#F5F8FF), Live Orange (#FF7A2F)
        c_blue = np.array([77.0, 141.0, 255.0], dtype=np.float32)
        c_orange = np.array([255.0, 122.0, 47.0], dtype=np.float32)
        c_hot_orange = np.array([255.0, 184.0, 82.0], dtype=np.float32)

        # Detect the existing blue ring pixels so we keep them intensely energized
        is_ring = ((rgb[:, :, 2] - rgb[:, :, 0]) > 40.0) & (alpha > 40.0)
        line_mask = (alpha > 20.0).astype(np.float32)

        frames: List[QPixmap] = []
        for i in range(num_frames):
            phase = (i / float(num_frames)) * math.tau
            # Traveling wave radiating outward from palm ring to fingertips
            wave = 0.5 + 0.5 * np.sin(dist * 16.0 - phase)
            # Slow global tint sway between blue and orange
            ring_pulse = 0.5 + 0.5 * math.sin(phase)

            # Trace color: base white line art tinted by traveling blue <-> orange current
            current_col = c_blue[None, None, :] * (1.0 - wave[:, :, None]) + c_orange[None, None, :] * wave[:, :, None]
            # Mix subtle crisp white core with vivid energy wave so lines stay sharp
            energy_strength = 0.35 + 0.55 * (wave ** 1.6)
            out_rgb = rgb * (1.0 - energy_strength[:, :, None] * 0.78) + current_col * (energy_strength[:, :, None] * 0.78)

            # Central power ring pulses vividly between electric blue and glowing orange
            ring_col = c_blue * (1.0 - ring_pulse) + c_hot_orange * ring_pulse
            out_rgb[is_ring] = np.clip(ring_col * (0.95 + 0.25 * ring_pulse), 0, 255)

            out_rgba = np.zeros((size, size, 4), dtype=np.uint8)
            out_rgba[:, :, :3] = np.clip(out_rgb, 0, 255).astype(np.uint8)
            # Slight alpha boost on active wave peaks for a crisp luminous feel
            out_alpha = alpha * (0.88 + 0.12 * wave) * line_mask
            out_rgba[:, :, 3] = np.clip(out_alpha, 0, 255).astype(np.uint8)

            # Ensure contiguous buffer for Qt
            buf = np.ascontiguousarray(out_rgba)
            qimg = QImage(buf.data, size, size, size * 4, QImage.Format.Format_RGBA8888).copy()
            frames.append(QPixmap.fromImage(qimg))
        return frames

    def _advance(self):
        if not self._frames:
            return
        self._idx = (self._idx + 1) % len(self._frames)
        self.setPixmap(self._frames[self._idx])

    def stop(self):
        if self._timer is not None:
            self._timer.stop()

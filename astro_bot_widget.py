# -*- coding: utf-8 -*-
"""
astro_bot_widget.py
Animated Astro AI Assistant Widget — renders the official Astro bot image
(assets/astro-bot.png) with smooth slow vertical hover, global mouse-pointer
eye tracking from load, natural blinking, and expressive eye states.
"""

import math
import os
import time
import tkinter as tk
from typing import Callable, Optional

from PIL import Image, ImageTk

from app_paths import get_resource_dir

BASE_DIR = get_resource_dir()
ASTRO_IMG_PATH = os.path.join(BASE_DIR, "assets", "astro-bot.png")
ASTRO_ISO_IMG_PATH = os.path.join(BASE_DIR, "assets", "astro-bot-iso.png")

# Exact normalized eye boxes inside cropped assets/astro-bot.png (479x223)
LEFT_EYE_NORM = (0.436, 0.543, 0.463, 0.659)
RIGHT_EYE_NORM = (0.534, 0.543, 0.562, 0.664)

# Exact normalized eye boxes inside cropped assets/astro-bot-iso.png (371x240)
ISO_LEFT_EYE_NORM = (0.294, 0.596, 0.315, 0.696)
ISO_RIGHT_EYE_NORM = (0.377, 0.633, 0.399, 0.733)

EXPRESSIONS = (
    "happy",
    "curious",
    "wink",
    "surprised",
    "focused",
    "love",
    "excited",
    "sleepy",
)


class AstroBotCanvas(tk.Canvas):
    """
    Self-animating Tkinter Canvas displaying Astro with slow up/down hover,
    pointer-following eyes from load, natural blinking, and rich facial expressions.
    """

    def __init__(
        self,
        parent,
        width: int = 320,
        height: int = 215,
        bg: str = "#15171B",
        bob_px: float = 6.0,
        track_pointer: bool = True,
        is_active_fn: Optional[Callable[[], bool]] = None,
        on_click: Optional[Callable[[], None]] = None,
        fps_ms: int = 33,
        variant: str = "front",
    ):
        super().__init__(parent, width=width, height=height, bg=bg, highlightthickness=0, bd=0)
        self.w = width
        self.h = height
        self.bob_px = bob_px
        self.track_pointer = track_pointer
        self.is_active_fn = is_active_fn
        self.on_click = on_click
        self.fps_ms = fps_ms
        self.variant = variant
        if variant == "iso" and os.path.exists(ASTRO_ISO_IMG_PATH):
            self._img_path = ASTRO_ISO_IMG_PATH
            self._eye_boxes = (ISO_LEFT_EYE_NORM, ISO_RIGHT_EYE_NORM)
        else:
            self._img_path = ASTRO_IMG_PATH
            self._eye_boxes = (LEFT_EYE_NORM, RIGHT_EYE_NORM)
        self._t0 = time.perf_counter()
        self._running = True
        self._next_blink = time.perf_counter() + 2.4
        self._blink_until = 0.0
        self._look_x = 0.0
        self._look_y = 0.0
        self._expression = "neutral"
        self._expr_until = 0.0
        self._expr_idx = 0
        self._next_auto_expr = time.perf_counter() + 4.0

        self._tk_img: Optional[ImageTk.PhotoImage] = None
        self._img_w = width
        self._img_h = height
        self._img_id = None
        self._load_image()

        if on_click is not None:
            self.configure(cursor="hand2")
            self.bind("<Button-1>", self._handle_click)
        else:
            self.bind("<Button-1>", lambda _e: self._cycle_click_expression())
        self.bind("<Destroy>", lambda _e: setattr(self, "_running", False))
        self._tick()

    def _cycle_click_expression(self):
        self._expr_idx = (self._expr_idx + 1) % len(EXPRESSIONS)
        self.set_expression(EXPRESSIONS[self._expr_idx], 2.0)

    def _handle_click(self, _event):
        self._cycle_click_expression()
        if self.on_click is not None:
            self.on_click()

    def set_expression(self, expr: str, duration_sec: float = 0.0):
        self._expression = expr
        self._expr_until = (time.perf_counter() + duration_sec) if duration_sec > 0 else 0.0

    def _load_image(self):
        if not os.path.exists(self._img_path):
            return
        try:
            pil = Image.open(self._img_path).convert("RGBA")
            avail_w = max(16, self.w - 4)
            avail_h = max(12, int(self.h - self.bob_px * 2 - 4))
            pil.thumbnail((avail_w, avail_h), Image.LANCZOS)
            self._img_w, self._img_h = pil.size
            self._tk_img = ImageTk.PhotoImage(pil)
            self._img_id = self.create_image(self.w * 0.5, self.h * 0.5, image=self._tk_img, anchor=tk.CENTER)
        except Exception:
            self._tk_img = None

    def _tick(self):
        if not self._running:
            return
        try:
            if not self.winfo_exists():
                return
        except Exception:
            return

        now = time.perf_counter()
        t = now - self._t0
        active_boost = bool(self.is_active_fn and self.is_active_fn())

        # Smooth slow up-and-down hover
        bob_amp = self.bob_px * (1.25 if active_boost else 1.0)
        bob = math.sin(t * 1.55) * bob_amp
        cy = self.h * 0.5 + bob
        if self._img_id is not None:
            self.coords(self._img_id, self.w * 0.5, cy)

        # Track mouse pointer globally from first load
        tx, ty = 0.0, 0.0
        if self.track_pointer:
            try:
                px, py = self.winfo_pointerxy()
                cx_scr = self.winfo_rootx() + self.w * 0.5
                cy_scr = self.winfo_rooty() + cy
                tx = max(-1.0, min(1.0, (px - cx_scr) / 360.0))
                ty = max(-1.0, min(1.0, (py - cy_scr) / 260.0))
            except Exception:
                pass
        self._look_x += (tx - self._look_x) * 0.22
        self._look_y += (ty - self._look_y) * 0.22

        # Natural eye blink + periodic expression variety
        if now >= self._next_blink:
            self._blink_until = now + 0.14
            self._next_blink = now + 2.9 + (math.sin(t * 0.7) + 1.0) * 1.2

        if self._expr_until > 0 and now >= self._expr_until:
            self._expression = "neutral"
            self._expr_until = 0.0
        elif self._expr_until == 0.0 and now >= self._next_auto_expr:
            self._expr_idx = (self._expr_idx + 1) % len(EXPRESSIONS)
            self.set_expression(EXPRESSIONS[self._expr_idx], 1.65)
            self._next_auto_expr = now + 4.8

        self.delete("eye_anim")
        if self._tk_img is not None:
            x0 = self.w * 0.5 - self._img_w * 0.5
            y0 = cy - self._img_h * 0.5
            blinking = now < self._blink_until
            expr = "excited" if active_boost else self._expression

            # Floating slotted eyes & rich facial expressions
            shift_x = self._look_x * (self._img_w * 0.022)
            shift_y = self._look_y * (self._img_h * 0.024)

            def _draw_slot_pill(cx_p, cy_p, half_w, half_h, fill_col):
                r = min(half_w, half_h)
                x_a, x_b = cx_p - half_w, cx_p + half_w
                y_a, y_b = cy_p - half_h, cy_p + half_h
                if half_h <= half_w:
                    self.create_oval(x_a, y_a, x_b, y_b, fill=fill_col, outline="", tags="eye_anim")
                    return
                pts = [
                    x_a + r, y_a,
                    x_b - r, y_a,
                    x_b, y_a, x_b, y_a + r,
                    x_b, y_b - r,
                    x_b, y_b, x_b - r, y_b,
                    x_a + r, y_b,
                    x_a, y_b, x_a, y_b - r,
                    x_a, y_a + r,
                    x_a, y_a, x_a + r, y_a,
                ]
                self.create_polygon(pts, smooth=True, fill=fill_col, outline="", tags="eye_anim")

            def _draw_heart(cx_h, cy_h, size, fill_col):
                pts = []
                for step in range(24):
                    a = (step / 24.0) * math.tau
                    hx = 16 * (math.sin(a) ** 3)
                    hy = -(13 * math.cos(a) - 5 * math.cos(2 * a) - 2 * math.cos(3 * a) - math.cos(4 * a))
                    pts.extend([cx_h + hx * size / 16.0, cy_h + hy * size / 16.0])
                self.create_polygon(pts, smooth=True, fill=fill_col, outline="", tags="eye_anim")

            def _draw_smile(kind="smile"):
                if self._img_h < 60:
                    return
                le, re = self._eye_boxes
                mx = x0 + ((le[2] + re[0]) * 0.5) * self._img_w + shift_x * 0.5
                my = y0 + (max(le[3], re[3]) + 0.045) * self._img_h + shift_y * 0.5
                mw = self._img_w * 0.036
                mh = self._img_h * 0.028
                lw = max(1.5, int(self._img_h * 0.014))
                if kind == "smile":
                    self.create_arc(
                        mx - mw, my - mh * 0.6, mx + mw, my + mh,
                        start=200, extent=140, style=tk.ARC, outline="#FFFFFF", width=lw, tags="eye_anim",
                    )
                elif kind == "o":
                    r = max(2.5, self._img_h * 0.022)
                    self.create_oval(mx - r, my - r * 0.4, mx + r, my + r * 1.4, outline="#FFFFFF", width=lw, tags="eye_anim")

            if blinking:
                for ex0, ey0, ex1, ey1 in self._eye_boxes:
                    ecx = x0 + ((ex0 + ex1) * 0.5) * self._img_w + shift_x * 0.4
                    ecy = y0 + ((ey0 + ey1) * 0.5) * self._img_h + shift_y * 0.4
                    hw = (ex1 - ex0) * self._img_w * 0.46
                    self.create_line(
                        ecx - hw, ecy, ecx + hw, ecy,
                        fill="#FFFFFF", width=max(1.5, int(self._img_h * 0.016)), capstyle=tk.ROUND, tags="eye_anim",
                    )
            elif expr == "happy":
                for ex0, ey0, ex1, ey1 in self._eye_boxes:
                    lx0, ly0 = x0 + ex0 * self._img_w, y0 + ey0 * self._img_h
                    lx1, ly1 = x0 + ex1 * self._img_w, y0 + ey1 * self._img_h
                    self.create_arc(
                        lx0 + shift_x * 0.5,
                        ly0 + (ly1 - ly0) * 0.25 + shift_y * 0.5,
                        lx1 + shift_x * 0.5,
                        ly1 + (ly1 - ly0) * 0.35 + shift_y * 0.5,
                        start=15, extent=150, style=tk.ARC, outline="#FFFFFF",
                        width=max(2, int(self._img_h * 0.028)), tags="eye_anim",
                    )
                _draw_smile("smile")
            elif expr == "wink":
                for idx, (ex0, ey0, ex1, ey1) in enumerate(self._eye_boxes):
                    lx0, ly0 = x0 + ex0 * self._img_w, y0 + ey0 * self._img_h
                    lx1, ly1 = x0 + ex1 * self._img_w, y0 + ey1 * self._img_h
                    ecx = (lx0 + lx1) * 0.5 + shift_x
                    ecy = (ly0 + ly1) * 0.5 + shift_y
                    if idx == 0:
                        _draw_slot_pill(ecx, ecy, (lx1 - lx0) * 0.36, (ly1 - ly0) * 0.46, "#FFFFFF")
                    else:
                        hw = (lx1 - lx0) * 0.45
                        hh = (ly1 - ly0) * 0.24
                        self.create_line(
                            ecx - hw, ecy - hh, ecx + hw * 0.6, ecy, ecx - hw, ecy + hh,
                            fill="#FFFFFF", width=max(2, int(self._img_h * 0.024)),
                            capstyle=tk.ROUND, joinstyle=tk.ROUND, tags="eye_anim",
                        )
                _draw_smile("smile")
            elif expr == "love":
                for ex0, ey0, ex1, ey1 in self._eye_boxes:
                    ecx = x0 + ((ex0 + ex1) * 0.5) * self._img_w + shift_x * 0.7
                    ecy = y0 + ((ey0 + ey1) * 0.5) * self._img_h + shift_y * 0.7
                    sz = (ey1 - ey0) * self._img_h * (0.48 + 0.06 * math.sin(t * 7.0))
                    _draw_heart(ecx, ecy, sz, "#FF6B8B")
                _draw_smile("smile")
            elif expr == "surprised":
                for ex0, ey0, ex1, ey1 in self._eye_boxes:
                    lx0, ly0 = x0 + ex0 * self._img_w, y0 + ey0 * self._img_h
                    lx1, ly1 = x0 + ex1 * self._img_w, y0 + ey1 * self._img_h
                    ecx = (lx0 + lx1) * 0.5 + shift_x * 0.6
                    ecy = (ly0 + ly1) * 0.5 + shift_y * 0.6
                    r = (ly1 - ly0) * 0.46
                    if self._img_h >= 60:
                        self.create_oval(ecx - r * 1.18, ecy - r * 1.18, ecx + r * 1.18, ecy + r * 1.18, fill="#4D8DFF", outline="", tags="eye_anim")
                    self.create_oval(ecx - r, ecy - r, ecx + r, ecy + r, fill="#FFFFFF", outline="", tags="eye_anim")
                _draw_smile("o")
            elif expr == "focused":
                for idx, (ex0, ey0, ex1, ey1) in enumerate(self._eye_boxes):
                    lx0, ly0 = x0 + ex0 * self._img_w, y0 + ey0 * self._img_h
                    lx1, ly1 = x0 + ex1 * self._img_w, y0 + ey1 * self._img_h
                    ecx = (lx0 + lx1) * 0.5 + shift_x
                    ecy = (ly0 + ly1) * 0.5 + shift_y
                    hw = (lx1 - lx0) * 0.42
                    hh = (ly1 - ly0) * 0.25
                    tilt = hh * (0.35 if idx == 0 else -0.35)
                    pts = [ecx - hw, ecy - hh - tilt, ecx + hw, ecy - hh + tilt, ecx + hw, ecy + hh + tilt, ecx - hw, ecy + hh - tilt]
                    if self._img_h >= 60:
                        _draw_slot_pill(ecx, ecy, hw * 1.2, hh * 1.3, "#4D8DFF")
                    self.create_polygon(pts, smooth=True, fill="#FFFFFF", outline="", tags="eye_anim")
            elif expr == "sleepy":
                for ex0, ey0, ex1, ey1 in self._eye_boxes:
                    lx0, ly0 = x0 + ex0 * self._img_w, y0 + ey0 * self._img_h
                    lx1, ly1 = x0 + ex1 * self._img_w, y0 + ey1 * self._img_h
                    ecx = (lx0 + lx1) * 0.5 + shift_x * 0.3
                    ecy = (ly0 + ly1) * 0.5 + (ly1 - ly0) * 0.12 + shift_y * 0.3
                    _draw_slot_pill(ecx, ecy, (lx1 - lx0) * 0.44, (ly1 - ly0) * 0.14, "#D7E3F7")
            else:
                for idx, (ex0, ey0, ex1, ey1) in enumerate(self._eye_boxes):
                    lx0, ly0 = x0 + ex0 * self._img_w, y0 + ey0 * self._img_h
                    lx1, ly1 = x0 + ex1 * self._img_w, y0 + ey1 * self._img_h
                    hw = (lx1 - lx0) * (0.40 if expr == "excited" else 0.36)
                    hh = (ly1 - ly0) * (0.50 if expr == "excited" else (0.28 if (expr == "curious" and idx == 1) else 0.45))
                    ecx = (lx0 + lx1) * 0.5 + shift_x
                    ecy = (ly0 + ly1) * 0.5 + shift_y
                    if expr == "excited" and self._img_h >= 60:
                        _draw_slot_pill(ecx, ecy, hw * 1.28, hh * 1.12, "#4D8DFF")
                    _draw_slot_pill(ecx, ecy, hw, hh, "#FFFFFF")
                if expr == "excited":
                    _draw_smile("smile")
                elif expr == "curious":
                    _draw_smile("o")

        self.after(self.fps_ms, self._tick)

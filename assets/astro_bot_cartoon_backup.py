# -*- coding: utf-8 -*-
"""
astro_bot_cartoon_backup.py
Saved backup of the procedural animated cartoon Astro bot widget
(Datum Blue #4D8DFF, Carbon Black #0B0C0E visor, Paper White #FFFFFF pill eyes,
orange #FF7A2F bezel & tips, articulating wing flaps, stubby side pods).
"""

import math
import time
import tkinter as tk
from typing import Callable, Optional


class AstroCartoonBotCanvas(tk.Canvas):
    def __init__(
        self,
        parent,
        width: int = 200,
        height: int = 150,
        bg: str = "#15171B",
        is_active_fn: Optional[Callable[[], bool]] = None,
        fps_ms: int = 33,
    ):
        super().__init__(parent, width=width, height=height, bg=bg, highlightthickness=0, bd=0)
        self.w = width
        self.h = height
        self.s = min(width / 200.0, height / 150.0)
        self.is_active_fn = is_active_fn
        self.fps_ms = fps_ms
        self._t0 = time.perf_counter()
        self._running = True
        self._look_tx = 0.0
        self._look_ty = 0.0
        self._look_x = 0.0
        self._look_y = 0.0
        self._spin_until = 0.0
        self._spin_start = 0.0
        self._next_blink = time.perf_counter() + 2.6
        self._blink_until = 0.0
        self._hover = False

        self.bind("<Motion>", self._on_motion)
        self.bind("<Enter>", lambda _e: setattr(self, "_hover", True))
        self.bind("<Leave>", lambda _e: setattr(self, "_hover", False))
        self.bind("<Button-1>", lambda _e: self.trigger_spin())
        self.bind("<Destroy>", lambda _e: setattr(self, "_running", False))
        self._tick()

    def trigger_spin(self):
        now = time.perf_counter()
        self._spin_start = now
        self._spin_until = now + 0.85

    def _on_motion(self, event):
        nx = max(-1.0, min(1.0, (event.x - self.w * 0.5) / max(1.0, self.w * 0.4)))
        ny = max(-1.0, min(1.0, (event.y - self.h * 0.5) / max(1.0, self.h * 0.4)))
        self._look_tx = nx
        self._look_ty = ny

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

        if not self._hover:
            self._look_tx = math.sin(t * 1.15) * 0.68 + math.sin(t * 0.43) * 0.22
            self._look_ty = math.cos(t * 0.85) * 0.35

        self._look_x += (self._look_tx - self._look_x) * 0.16
        self._look_y += (self._look_ty - self._look_y) * 0.16

        if now >= self._next_blink:
            self._blink_until = now + 0.14
            self._next_blink = now + 3.0 + (math.sin(t) + 1.0) * 1.1
        is_blinking = now < self._blink_until

        yaw_scale = 1.0
        if now < self._spin_until:
            p = (now - self._spin_start) / 0.85
            yaw_scale = math.cos(p * 2.0 * math.pi)

        flap_open = 0.35 + 0.40 * (0.5 + 0.5 * math.sin(t * 1.8))
        if self._hover or active_boost or now < self._spin_until:
            flap_open = min(1.0, flap_open + 0.35)

        self._draw_bot(t, yaw_scale, flap_open, is_blinking, active_boost)
        self.after(self.fps_ms, self._tick)

    def _round_rect(self, x0, y0, x1, y1, r, **kwargs):
        r = min(r, abs(x1 - x0) * 0.48, abs(y1 - y0) * 0.48)
        pts = [
            x0 + r, y0, x1 - r, y0, x1, y0, x1, y0 + r,
            x1, y1 - r, x1, y1, x1 - r, y1, x0 + r, y1,
            x0, y1, x0, y1 - r, x0, y0 + r, x0, y0, x0 + r, y0,
        ]
        return self.create_polygon(pts, smooth=True, **kwargs)

    def _draw_bot(self, t: float, yaw_scale: float, flap_open: float, blinking: bool, active_boost: bool):
        self.delete("all")
        s = self.s
        cx = self.w * 0.5
        bob = math.sin(t * 2.6) * 4.5 * s
        cy = self.h * 0.56 + bob
        ay = abs(yaw_scale)

        BLUE_MAIN, BLUE_HI, BLUE_DARK, ORANGE, VISOR_BG = "#4D8DFF", "#6EA4FF", "#2563EB", "#FF7A2F", "#0B0C0E"

        sh_rx = (30 + 3 * math.sin(t * 2.6)) * s
        self.create_oval(cx - sh_rx, self.h * 0.90 - 4 * s, cx + sh_rx, self.h * 0.90 + 4 * s,
                         fill="#192B4D" if not active_boost else BLUE_DARK, outline="")

        ant_w = max(2.5, 8.5 * s * max(0.35, ay))
        for sign in (-1, 1):
            bx, by = cx + sign * 11 * s * yaw_scale, cy - 26 * s
            tx, ty = cx + sign * (21 + 3 * flap_open) * s * yaw_scale, cy - (54 + 3 * flap_open) * s
            self.create_line(bx, by, tx, ty, fill=BLUE_DARK, width=ant_w + 1.2 * s, capstyle=tk.ROUND)
            self.create_line(bx, by, tx, ty, fill=BLUE_MAIN, width=ant_w, capstyle=tk.ROUND)
            tr = max(1.8, 4.4 * s * max(0.45, ay))
            self.create_oval(tx - tr, ty - tr, tx + tr, ty + tr, fill=ORANGE, outline="")

        for sign in (-1, 1):
            px, py = cx + sign * 39 * s * ay, cy + 12 * s
            pw, ph = max(2.0, 9.5 * s * ay), max(2.0, 8.5 * s)
            self.create_oval(px - pw, py - ph, px + pw, py + ph, fill=BLUE_DARK, outline="")
            self.create_oval(px - pw * 0.88, py - ph * 0.88, px + pw * 0.88, py + ph * 0.88, fill=BLUE_MAIN, outline="")
            ox = px + sign * 3.5 * s * ay
            self.create_oval(ox - pw * 0.42, py - ph * 0.56, ox + pw * 0.42, py + ph * 0.56, fill=ORANGE, outline="")

        bw, bh = 38 * s * ay, 31 * s
        if bw > 2:
            self._round_rect(cx - bw, cy - bh, cx + bw, cy + bh, 22 * s, fill=BLUE_DARK, outline="")
            self._round_rect(cx - bw + 1.5 * s, cy - bh + 1.2 * s, cx + bw - 1.5 * s, cy + bh - 2.2 * s, 21 * s, fill=BLUE_MAIN, outline="")
            self.create_oval(cx - bw * 0.62, cy - bh * 0.90, cx + bw * 0.62, cy - bh * 0.35, fill=BLUE_HI, outline="")
            if yaw_scale > 0.15:
                vw, vh, vy = 28 * s * yaw_scale, 21 * s, cy + 1 * s
                self._round_rect(cx - vw - 2.2 * s * yaw_scale, vy - vh - 2.2 * s, cx + vw + 2.2 * s * yaw_scale, vy + vh + 2.2 * s, 15 * s, fill=ORANGE, outline="")
                self._round_rect(cx - vw, vy - vh, cx + vw, vy + vh, 13 * s, fill=VISOR_BG, outline="")
                ex_off, ey_off, eye_sep = self._look_x * 6.5 * s * yaw_scale, self._look_y * 4.2 * s, 10.5 * s * yaw_scale
                for sign in (-1, 1):
                    ex, ey = cx + sign * eye_sep + ex_off, vy + ey_off
                    ew = max(1.6, 4.4 * s * yaw_scale)
                    eh = max(1.0, 1.3 * s) if blinking else max(2.2, 8.2 * s)
                    if not blinking and s >= 0.35:
                        self._round_rect(ex - ew * 1.28, ey - eh * 1.15, ex + ew * 1.28, ey + eh * 1.15, ew, fill="#2B4C7E", outline="")
                    self._round_rect(ex - ew, ey - eh, ex + ew, ey + eh, ew * 0.9, fill="#FFFFFF", outline="")

        flap_ang = 0.08 + 0.48 * flap_open
        for sign in (-1, 1):
            hx, hy = cx + sign * 28 * s * ay, cy - 18 * s
            dx, dy = sign * (35 * math.cos(flap_ang) + 8) * s * ay, (-17 * math.sin(flap_ang) + 6) * s
            self.create_polygon(hx, hy + 2 * s, hx + dx * 0.45, hy + dy - 5 * s, hx + dx * 0.92, hy + dy + 5 * s, hx + dx * 0.35, hy + 8 * s, fill=ORANGE, outline="", smooth=True)
            self.create_polygon(hx - sign * 3 * s * ay, hy, hx + dx * 0.35, hy + dy - 10 * s, hx + dx * 0.85, hy + dy - 6 * s, hx + dx * 1.02, hy + dy + 4 * s, hx + dx * 0.60, hy + 3 * s, hx + dx * 0.15, hy + 5 * s, fill=BLUE_MAIN, outline=BLUE_DARK, width=max(1, 1.3 * s), smooth=True)

# -*- coding: utf-8 -*-
"""
workstation/ui/video_canvas.py
Interactive QLabel video preview supporting direct drag-to-move and
edge/corner drag-to-resize of the Hand Mouse control region box.
"""

from typing import List, Optional, Tuple

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import QLabel


class VideoCanvas(QLabel):
    """QLabel that displays scaled camera frames and lets users drag/resize the Hand Mouse box."""

    box_changed = Signal(float, float, float, float)  # cx, cy, w, h (normalized 0..1)

    def __init__(self, text: str = "Connecting to camera...", parent=None):
        super().__init__(text, parent)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setMouseTracking(True)
        self.box_locked: bool = False
        self.box: List[float] = [0.50, 0.50, 0.55, 0.52]  # cx, cy, w, h
        self._img_rect: Tuple[int, int, int, int] = (0, 0, 1, 1)  # x0, y0, w, h
        self._drag: Optional[dict] = None

    def set_frame_pixmap(self, pix: QPixmap) -> None:
        self.setPixmap(pix)
        pw, ph = pix.width(), pix.height()
        lw, lh = self.width(), self.height()
        x0 = max(0, (lw - pw) // 2)
        y0 = max(0, (lh - ph) // 2)
        self._img_rect = (x0, y0, max(1, pw), max(1, ph))

    def _to_norm(self, px: float, py: float) -> Tuple[float, float]:
        x0, y0, w, h = self._img_rect
        return (
            max(0.0, min(1.0, (px - x0) / w)),
            max(0.0, min(1.0, (py - y0) / h)),
        )

    def _box_edges(self) -> Tuple[float, float, float, float]:
        cx, cy, bw, bh = self.box
        return cx - bw * 0.5, cx + bw * 0.5, cy - bh * 0.5, cy + bh * 0.5

    def mousePressEvent(self, event):
        if self.box_locked or event.button() != Qt.MouseButton.LeftButton:
            return
        nx, ny = self._to_norm(event.position().x(), event.position().y())
        x0, x1, y0, y1 = self._box_edges()
        tol = 0.045
        nl = abs(nx - x0) <= tol and (y0 - tol) <= ny <= (y1 + tol)
        nr = abs(nx - x1) <= tol and (y0 - tol) <= ny <= (y1 + tol)
        nt = abs(ny - y0) <= tol and (x0 - tol) <= nx <= (x1 + tol)
        nb = abs(ny - y1) <= tol and (x0 - tol) <= nx <= (x1 + tol)

        if nl or nr or nt or nb:
            mode = "resize"
        elif x0 <= nx <= x1 and y0 <= ny <= y1:
            mode = "move"
        else:
            return

        self._drag = {"mode": mode, "nx": nx, "ny": ny, "x0": x0, "x1": x1, "y0": y0, "y1": y1, "l": nl, "r": nr, "t": nt, "b": nb}
        event.accept()

    def mouseMoveEvent(self, event):
        nx, ny = self._to_norm(event.position().x(), event.position().y())
        if self._drag is None:
            if not self.box_locked:
                x0, x1, y0, y1 = self._box_edges()
                tol = 0.045
                nl = abs(nx - x0) <= tol and (y0 - tol) <= ny <= (y1 + tol)
                nr = abs(nx - x1) <= tol and (y0 - tol) <= ny <= (y1 + tol)
                nt = abs(ny - y0) <= tol and (x0 - tol) <= nx <= (x1 + tol)
                nb = abs(ny - y1) <= tol and (x0 - tol) <= nx <= (x1 + tol)
                if (nl or nr) and (nt or nb):
                    self.setCursor(Qt.CursorShape.SizeFDiagCursor if (nl and nt) or (nr and nb) else Qt.CursorShape.SizeBDiagCursor)
                elif nl or nr:
                    self.setCursor(Qt.CursorShape.SizeHorCursor)
                elif nt or nb:
                    self.setCursor(Qt.CursorShape.SizeVerCursor)
                elif x0 <= nx <= x1 and y0 <= ny <= y1:
                    self.setCursor(Qt.CursorShape.OpenHandCursor)
                else:
                    self.setCursor(Qt.CursorShape.ArrowCursor)
            return

        d = self._drag
        dx, dy = nx - d["nx"], ny - d["ny"]
        x0, x1, y0, y1 = d["x0"], d["x1"], d["y0"], d["y1"]
        if d["mode"] == "move":
            bw, bh = x1 - x0, y1 - y0
            cx = max(bw * 0.5, min(1.0 - bw * 0.5, (x0 + x1) * 0.5 + dx))
            cy = max(bh * 0.5, min(1.0 - bh * 0.5, (y0 + y1) * 0.5 + dy))
            self.box = [cx, cy, bw, bh]
        else:
            if d["l"]:
                x0 = min(x1 - 0.12, max(0.02, x0 + dx))
            if d["r"]:
                x1 = max(x0 + 0.12, min(0.98, x1 + dx))
            if d["t"]:
                y0 = min(y1 - 0.12, max(0.02, y0 + dy))
            if d["b"]:
                y1 = max(y0 + 0.12, min(0.98, y1 + dy))
            self.box = [(x0 + x1) * 0.5, (y0 + y1) * 0.5, x1 - x0, y1 - y0]
        self.box_changed.emit(*self.box)
        event.accept()

    def mouseReleaseEvent(self, event):
        self._drag = None

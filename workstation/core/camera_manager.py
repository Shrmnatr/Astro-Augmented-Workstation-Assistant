# -*- coding: utf-8 -*-
"""
workstation/core/camera_manager.py
Unified multi-camera engine supporting standard USB Webcams (DirectShow),
Xbox One Kinect v2 (RGB + ToF Depth + IR + Skeleton), and Intel RealSense.
Handles hot-plug discovery, ISP color grading, Portrait Bokeh, and clean fallback.
"""

import threading
import time
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple

import cv2
import numpy as np


@dataclass
class CameraSource:
    id: str          # e.g. "kinect_v2", "realsense", "usb:0"
    label: str       # human-readable name for UI dropdown
    kind: str        # "kinect" | "realsense" | "usb"
    index: int = -1
    has_depth: bool = False


def discover_camera_sources(max_usb_index: int = 4) -> List[CameraSource]:
    """Enumerate available Kinect v2, Intel RealSense, and USB webcams."""
    sources: List[CameraSource] = []

    # 1. Xbox One Kinect v2
    try:
        from kinect_v2_core import KinectV2Core  # noqa: F401
        import ctypes

        ctypes.WinDLL("Kinect20")
        sources.append(CameraSource("kinect_v2", "Xbox One Kinect v2 (RGB + Depth + IR)", "kinect", has_depth=True))
    except Exception:
        pass

    # 2. Intel RealSense
    try:
        import pyrealsense2 as rs

        ctx = rs.context()
        if len(ctx.query_devices()) > 0:
            name = ctx.query_devices()[0].get_info(rs.camera_info.name)
            sources.append(CameraSource("realsense", f"Intel RealSense — {name}", "realsense", has_depth=True))
    except Exception:
        pass

    # 3. Standard USB / Built-in Webcams (DirectShow)
    for idx in range(max_usb_index):
        cap = None
        try:
            cap = cv2.VideoCapture(idx, cv2.CAP_DSHOW)
            if cap.isOpened():
                ok, frame = cap.read()
                if ok and frame is not None and frame.size > 0:
                    h, w = frame.shape[:2]
                    sources.append(CameraSource(f"usb:{idx}", f"USB Webcam {idx} ({w}×{h})", "usb", index=idx))
        except Exception:
            pass
        finally:
            if cap is not None:
                try:
                    cap.release()
                except Exception:
                    pass

    return sources


class CameraManager:
    """Thread-safe camera capture manager with ISP adjustments and frame modes."""

    def __init__(self):
        self._lock = threading.Lock()
        self.active_source: Optional[CameraSource] = None
        self.status_text: str = "No camera started"
        self.is_connected: bool = False
        self.fps: float = 0.0

        self._usb_cap: Optional[cv2.VideoCapture] = None
        self._kinect = None
        self._rs_pipe = None
        self._rs_align = None

        self._last_fps_t = time.perf_counter()
        self._frame_count = 0

    def open_source(self, source: CameraSource) -> Tuple[bool, str]:
        """Close any current device and open the requested CameraSource."""
        with self._lock:
            self._close_locked()
            try:
                if source.kind == "kinect":
                    from kinect_v2_core import KinectV2Core

                    kv = KinectV2Core()
                    self._kinect = kv
                    self.active_source = source
                    self.is_connected = True
                    self.status_text = f"Live • {source.label}"
                    return True, self.status_text

                if source.kind == "realsense":
                    import pyrealsense2 as rs

                    pipe = rs.pipeline()
                    cfg = rs.config()
                    cfg.enable_stream(rs.stream.color, 1280, 720, rs.format.bgr8, 30)
                    cfg.enable_stream(rs.stream.depth, 640, 480, rs.format.z16, 30)
                    pipe.start(cfg)
                    self._rs_pipe = pipe
                    self._rs_align = rs.align(rs.stream.color)
                    self.active_source = source
                    self.is_connected = True
                    self.status_text = f"Live • {source.label}"
                    return True, self.status_text

                cap = cv2.VideoCapture(source.index, cv2.CAP_DSHOW)
                if not cap.isOpened():
                    return False, f"Could not open USB Webcam {source.index}."
                cap.set(cv2.CAP_PROP_FRAME_WIDTH, 1280)
                cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 720)
                cap.set(cv2.CAP_PROP_FPS, 30)
                self._usb_cap = cap
                self.active_source = source
                self.is_connected = True
                self.status_text = f"Live • {source.label}"
                return True, self.status_text
            except Exception as exc:
                self.is_connected = False
                self.status_text = f"Camera error: {exc}"
                return False, self.status_text

    def read_frame(self) -> Tuple[Optional[np.ndarray], Optional[np.ndarray], Optional[Any]]:
        """Return (bgr_frame, depth_mm_or_none, skeleton_or_none)."""
        with self._lock:
            bgr, depth, body = None, None, None
            try:
                if self._kinect is not None:
                    bgr = self._kinect.get_color_frame(flip_horizontal=False)
                    depth = self._kinect.get_depth_frame(flip_horizontal=False)
                elif self._rs_pipe is not None:
                    frames = self._rs_pipe.poll_for_frames()
                    if frames:
                        aligned = self._rs_align.process(frames)
                        c_f = aligned.get_color_frame()
                        d_f = aligned.get_depth_frame()
                        if c_f:
                            bgr = np.asanyarray(c_f.get_data())
                        if d_f:
                            depth = np.asanyarray(d_f.get_data())
                elif self._usb_cap is not None and self._usb_cap.isOpened():
                    ok, frame = self._usb_cap.read()
                    if ok and frame is not None:
                        bgr = frame
            except Exception as exc:
                self.status_text = f"Read warning: {exc}"
                return None, None, None

            if bgr is not None:
                self._frame_count += 1
                now = time.perf_counter()
                dt = now - self._last_fps_t
                if dt >= 0.75:
                    self.fps = self._frame_count / dt
                    self._frame_count = 0
                    self._last_fps_t = now
            return bgr, depth, body

    @staticmethod
    def apply_processing(
        bgr: np.ndarray,
        cfg: Dict[str, Any],
        depth_mm: Optional[np.ndarray] = None,
    ) -> np.ndarray:
        """Apply orientation, ISP color controls, and Portrait Bokeh / Depth view."""
        out = bgr
        if cfg.get("flip_horizontal", True):
            out = cv2.flip(out, 1)
        if cfg.get("flip_vertical", False):
            out = cv2.flip(out, 0)

        mode = cfg.get("camera_mode", "clean")
        if mode == "depth" and depth_mm is not None:
            d = depth_mm
            if cfg.get("flip_horizontal", True):
                d = cv2.flip(d, 1)
            if cfg.get("flip_vertical", False):
                d = cv2.flip(d, 0)
            norm = np.clip((d.astype(np.float32) - 400.0) / 3600.0, 0.0, 1.0)
            u8 = (norm * 255).astype(np.uint8)
            return cv2.applyColorMap(u8, cv2.COLORMAP_TURBO)

        # ePTZ Digital Zoom / Pan / Tilt
        zoom = float(cfg.get("zoom", 1.0))
        if zoom > 1.01:
            h, w = out.shape[:2]
            cw = max(16, int(w / zoom))
            ch = max(16, int(h / zoom))
            pan_x = float(cfg.get("pan_x", 0.0))  # -1..1
            tilt_y = float(cfg.get("tilt_y", 0.0))  # -1..1
            max_dx = max(0, (w - cw) // 2)
            max_dy = max(0, (h - ch) // 2)
            x0 = max(0, min(w - cw, (w - cw) // 2 + int(pan_x * max_dx)))
            y0 = max(0, min(h - ch, (h - ch) // 2 + int(tilt_y * max_dy)))
            out = cv2.resize(out[y0 : y0 + ch, x0 : x0 + cw], (w, h), interpolation=cv2.INTER_LINEAR)

        # Brightness, contrast, gamma, sharpness, saturation, warmth
        brightness = float(cfg.get("brightness", 0))
        contrast = float(cfg.get("contrast", 1.0))
        gamma = float(cfg.get("gamma", 1.0))
        sharpness = float(cfg.get("sharpness", 0.0))
        saturation = float(cfg.get("saturation", 1.0))
        warmth = float(cfg.get("warmth", 0))

        if abs(brightness) > 0.1 or abs(contrast - 1.0) > 0.01:
            out = cv2.convertScaleAbs(out, alpha=contrast, beta=brightness)
        if abs(gamma - 1.0) > 0.02 and gamma > 0.1:
            inv_g = 1.0 / gamma
            lut = np.array([((i / 255.0) ** inv_g) * 255 for i in range(256)], dtype=np.uint8)
            out = cv2.LUT(out, lut)
        if sharpness > 1.0:
            blur_s = cv2.GaussianBlur(out, (0, 0), 2.0)
            amt = min(1.5, sharpness / 100.0)
            out = cv2.addWeighted(out, 1.0 + amt, blur_s, -amt, 0)
        if abs(saturation - 1.0) > 0.02:
            hsv = cv2.cvtColor(out, cv2.COLOR_BGR2HSV).astype(np.float32)
            hsv[:, :, 1] = np.clip(hsv[:, :, 1] * saturation, 0, 255)
            out = cv2.cvtColor(hsv.astype(np.uint8), cv2.COLOR_HSV2BGR)
        if abs(warmth) > 0.5:
            out = out.astype(np.int16)
            out[:, :, 2] = np.clip(out[:, :, 2] + int(warmth), 0, 255)
            out[:, :, 0] = np.clip(out[:, :, 0] - int(warmth * 0.7), 0, 255)
            out = out.astype(np.uint8)

        # Depth-keyed Green Screen / Dark Studio / Bokeh
        cutoff = int(cfg.get("depth_cutoff_mm", 1800))
        if mode in ("green_screen", "dark_studio") and depth_mm is not None:
            h, w = out.shape[:2]
            d = depth_mm
            if cfg.get("flip_horizontal", True):
                d = cv2.flip(d, 1)
            if cfg.get("flip_vertical", False):
                d = cv2.flip(d, 0)
            d_res = cv2.resize(d, (w, h), interpolation=cv2.INTER_NEAREST)
            mask = ((d_res > 300) & (d_res < cutoff)).astype(np.float32)
            mask = cv2.GaussianBlur(mask, (11, 11), 0)[:, :, None]
            bg_col = np.array([0, 200, 0] if mode == "green_screen" else [18, 20, 24], dtype=np.float32)
            out = (out.astype(np.float32) * mask + bg_col * (1.0 - mask)).astype(np.uint8)
        elif mode == "bokeh":
            k = max(5, int(cfg.get("bokeh_blur", 21)) | 1)
            blurred = cv2.GaussianBlur(out, (k, k), 0)
            h, w = out.shape[:2]
            if depth_mm is not None:
                d = depth_mm
                if cfg.get("flip_horizontal", True):
                    d = cv2.flip(d, 1)
                if cfg.get("flip_vertical", False):
                    d = cv2.flip(d, 0)
                d_res = cv2.resize(d, (w, h), interpolation=cv2.INTER_NEAREST)
                mask = ((d_res > 300) & (d_res < cutoff)).astype(np.float32)
                mask = cv2.GaussianBlur(mask, (15, 15), 0)[:, :, None]
            else:
                yy, xx = np.ogrid[:h, :w]
                ell = ((xx - w * 0.5) / (w * 0.30)) ** 2 + ((yy - h * 0.52) / (h * 0.44)) ** 2
                mask = np.clip(1.6 - ell, 0.0, 1.0).astype(np.float32)[:, :, None]
            out = (out.astype(np.float32) * mask + blurred.astype(np.float32) * (1.0 - mask)).astype(np.uint8)

        return out

    def _close_locked(self) -> None:
        if self._usb_cap is not None:
            try:
                self._usb_cap.release()
            except Exception:
                pass
            self._usb_cap = None
        if self._kinect is not None:
            try:
                self._kinect.close()
            except Exception:
                pass
            self._kinect = None
        if self._rs_pipe is not None:
            try:
                self._rs_pipe.stop()
            except Exception:
                pass
            self._rs_pipe = None
        self.is_connected = False
        self.active_source = None

    def close(self) -> None:
        with self._lock:
            self._close_locked()

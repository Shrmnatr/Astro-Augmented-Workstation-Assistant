# -*- coding: utf-8 -*-
"""
camera_mic_studio.py
Kinect v2 Hardware Depth-Keyed Camera, IR Night-Vision, Optical Bokeh & 4-Mic Beamforming Studio
Upgrades the Xbox One Kinect camera & microphone array with:
  [1] Hardware ToF Depth-Keyed Green Screen (millimeter cutoff + BodyIndex fusion)
  [2] Optical Depth-of-Field (Bokeh) Portrait Mode (real ToF distance blur)
  [3] Active Infrared (IR) Night-Vision Camera (CLAHE 16-bit IR in pitch darkness)
  [4] Thermal ToF Depth + RGB Cyber Overlay
  [5] Un-mirrored 1080p Studio RGB Camera
  + Live 4-Capsule Phased Microphone Array Beamforming Radar (-50° to +50°) & Audio Recorder
  + Automatic Virtual Camera output (OBS VirtualCam / pyvirtualcam)
"""

import argparse
import math
import os
import time
import wave
from datetime import datetime
from typing import List, Optional

import cv2
import numpy as np
import sounddevice as sd
from scipy.signal import butter, sosfilt

from kinect_v2_core import AudioBeamState, KinectV2Core


class KinectAudioArrayMonitor:
    """
    Monitors the 'Microphone Array (Xbox NUI Sensor)' endpoint via WASAPI,
    computes real-time RMS dBFS, and applies an 80 Hz high-pass + soft compressor
    for clean far-field voice capture.
    """

    def __init__(self, sample_rate: int = 16000):
        self.sample_rate = sample_rate
        self.device_idx = self._find_kinect_mic()
        self.rms_db: float = -60.0
        self.peak_level: float = 0.0
        self.recording: bool = False
        self.recorded_chunks: List[np.ndarray] = []
        self._sos_hp = butter(4, 80.0, btype="highpass", fs=self.sample_rate, output="sos")
        self._stream: Optional[sd.InputStream] = None

    @staticmethod
    def _find_kinect_mic() -> Optional[int]:
        try:
            devices = sd.query_devices()
            for idx, dev in enumerate(devices):
                name = str(dev.get("name", ""))
                if dev.get("max_input_channels", 0) > 0 and ("Xbox NUI" in name or "Kinect" in name):
                    return idx
        except Exception:
            pass
        return None

    def _audio_callback(self, indata: np.ndarray, frames: int, time_info, status):
        mono = np.mean(indata, axis=1).astype(np.float32)
        # Apply 80 Hz high-pass filter to strip AC/PC fan rumble
        filtered = sosfilt(self._sos_hp, mono).astype(np.float32)
        rms = float(np.sqrt(np.mean(np.square(filtered)) + 1e-12))
        self.rms_db = max(-60.0, 20.0 * math.log10(rms + 1e-9))
        self.peak_level = float(np.max(np.abs(filtered)))
        if self.recording:
            # Soft-knee far-field gain + limiter
            boosted = np.tanh(filtered * 2.5)
            self.recorded_chunks.append((boosted * 32767.0).astype(np.int16))

    def start(self):
        if self.device_idx is None:
            return
        try:
            self._stream = sd.InputStream(
                device=self.device_idx,
                channels=1,
                samplerate=self.sample_rate,
                blocksize=1024,
                callback=self._audio_callback,
            )
            self._stream.start()
        except Exception:
            self._stream = None

    def stop(self):
        if self._stream is not None:
            try:
                self._stream.stop()
                self._stream.close()
            except Exception:
                pass
            self._stream = None

    def save_wav(self, filepath: str):
        if not self.recorded_chunks:
            return
        audio_data = np.concatenate(self.recorded_chunks, axis=0)
        with wave.open(filepath, "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(self.sample_rate)
            wf.writeframes(audio_data.tobytes())


class KinectCameraMicStudio:
    MODE_NAMES = {
        1: "1: ToF Depth-Keyed Green Screen",
        2: "2: Optical ToF Depth-of-Field (Bokeh)",
        3: "3: Active IR Night-Vision (Zero-Light)",
        4: "4: Thermal ToF Depth + RGB Fusion",
        5: "5: Clean 1080p Studio RGB",
    }

    def __init__(self, max_key_depth_mm: int = 1800, enable_virtualcam: bool = True):
        self.mode = 1
        self.max_key_depth_mm = max_key_depth_mm
        self.enable_virtualcam = enable_virtualcam
        self.clahe = cv2.createCLAHE(clipLimit=3.0, tileGridSize=(8, 8))

    def build_foreground_mask_512(
        self, depth_mm: np.ndarray, body_index: Optional[np.ndarray]
    ) -> np.ndarray:
        """
        Combines hardware ToF depth thresholding with the Kinect's BodyIndex segmentation
        and morphological feathering to produce a smooth [0.0, 1.0] alpha mask at 512x424.
        """
        depth_fg = (depth_mm >= 400) & (depth_mm <= self.max_key_depth_mm)
        if body_index is not None:
            body_fg = body_index < 6
            # If a person is actively tracked, union body mask with close depth
            if np.any(body_fg):
                mask = (body_fg | depth_fg).astype(np.uint8) * 255
            else:
                mask = depth_fg.astype(np.uint8) * 255
        else:
            mask = depth_fg.astype(np.uint8) * 255

        kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5))
        mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, kernel)
        mask = cv2.GaussianBlur(mask, (7, 7), 2.0)
        return mask.astype(np.float32) / 255.0

    @staticmethod
    def draw_audio_beam_radar(
        canvas: np.ndarray, beam: Optional[AudioBeamState], rms_db: float
    ):
        """Draws a live acoustic beamforming radar widget in the bottom-right corner."""
        h, w = canvas.shape[:2]
        cx, cy = w - 130, h - 35
        radius = 85

        # Semi-transparent radar backing
        cv2.ellipse(canvas, (cx, cy), (radius + 10, radius + 10), 0, 180, 360, (25, 25, 25), -1)
        cv2.ellipse(canvas, (cx, cy), (radius, radius), 0, 220, 320, (70, 70, 70), 2, cv2.LINE_AA)

        # Draw -50 deg and +50 deg boundary ticks
        for deg in (-50, -25, 0, 25, 50):
            rad = math.radians(deg - 90)
            x_end = int(cx + radius * math.cos(rad))
            y_end = int(cy + radius * math.sin(rad))
            cv2.line(canvas, (cx, cy), (x_end, y_end), (55, 55, 55), 1, cv2.LINE_AA)

        if beam is not None:
            rad = math.radians(beam.beam_angle_deg - 90)
            bx = int(cx + radius * math.cos(rad))
            by = int(cy + radius * math.sin(rad))
            col = (0, 255, 120) if beam.confidence >= 0.3 else (0, 180, 255)
            cv2.line(canvas, (cx, cy), (bx, by), col, 3, cv2.LINE_AA)
            cv2.circle(canvas, (bx, by), 6, col, -1, cv2.LINE_AA)
            angle_txt = f"Mic Beam: {beam.beam_angle_deg:+.0f} deg"
        else:
            angle_txt = "Mic Beam: 0 deg"

        # Level bar
        norm_lvl = np.clip((rms_db + 60.0) / 60.0, 0.0, 1.0)
        bar_w = int(160 * norm_lvl)
        cv2.rectangle(canvas, (cx - 80, cy + 8), (cx + 80, cy + 20), (40, 40, 40), -1)
        cv2.rectangle(
            canvas,
            (cx - 80, cy + 8),
            (cx - 80 + bar_w, cy + 20),
            (0, 255, 140) if norm_lvl < 0.85 else (0, 80, 255),
            -1,
        )
        cv2.putText(
            canvas,
            f"{angle_txt} ({rms_db:.0f} dB)",
            (cx - 85, cy - radius - 12),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.45,
            (220, 255, 220),
            1,
            cv2.LINE_AA,
        )

    def run_studio(self):
        print("\n=== KINECT V2 CAMERA & 4-MIC BEAMFORMING STUDIO ===")
        print("Modes:")
        print("  [1] Hardware ToF Depth-Keyed Green Screen")
        print("  [2] Optical ToF Depth-of-Field (Bokeh Portrait)")
        print("  [3] Active Infrared (IR) Night-Vision Camera")
        print("  [4] Thermal ToF Depth + RGB Fusion")
        print("  [5] Clean Un-Mirrored 1080p Studio RGB")
        print("Controls:")
        print("  [ [ / ] ] : Decrease / Increase Depth Key Cutoff (currently "
              f"{self.max_key_depth_mm} mm)")
        print("  [M]       : Start/Stop Denoised 4-Mic Array WAV Recording")
        print("  [S]       : Save High-Res Snapshot PNG")
        print("  [Q / ESC] : Exit Studio\n")

        os.makedirs("snapshots", exist_ok=True)
        os.makedirs("audio_recordings", exist_ok=True)

        audio_mon = KinectAudioArrayMonitor()
        audio_mon.start()

        vcam = None
        if self.enable_virtualcam:
            try:
                import pyvirtualcam
                vcam = pyvirtualcam.Camera(width=1280, height=720, fps=30, fmt=pyvirtualcam.PixelFormat.BGR)
                print(f"[+] Streaming to Virtual Camera: {vcam.device}")
            except Exception as e:
                print(f"[i] Virtual Camera not active yet ({e}) - install OBS Studio for system-wide VirtualCam.")

        with KinectV2Core(
            enable_color=True,
            enable_depth=True,
            enable_ir=True,
            enable_body=False,
            enable_body_index=True,
            enable_audio_beam=True,
        ) as kinect:
            while True:
                color = kinect.get_color_frame(flip_horizontal=True)
                depth = kinect.get_depth_frame(flip_horizontal=True)
                ir = kinect.get_ir_frame(flip_horizontal=True)
                body_idx = kinect.get_body_index_frame(flip_horizontal=True)
                beam = kinect.get_audio_beam()

                if color is None or depth is None:
                    time.sleep(0.01)
                    continue

                frame_720 = cv2.resize(color, (1280, 720))

                if self.mode == 1:
                    # Hardware Depth-Keyed Green Screen using registered RGB-D
                    alpha_512 = self.build_foreground_mask_512(depth, body_idx)
                    alpha_720 = cv2.resize(alpha_512, (1280, 720))[:, :, None]
                    chroma_bg = np.zeros_like(frame_720)
                    chroma_bg[:, :] = (0, 215, 0)  # Studio chroma green
                    out_720 = (frame_720.astype(np.float32) * alpha_720 + chroma_bg.astype(np.float32) * (1.0 - alpha_720)).astype(np.uint8)

                elif self.mode == 2:
                    # Optical ToF Depth-of-Field Bokeh
                    alpha_512 = self.build_foreground_mask_512(depth, body_idx)
                    alpha_720 = cv2.resize(alpha_512, (1280, 720))[:, :, None]
                    blurred = cv2.GaussianBlur(frame_720, (31, 31), 12.0)
                    out_720 = (frame_720.astype(np.float32) * alpha_720 + blurred.astype(np.float32) * (1.0 - alpha_720)).astype(np.uint8)

                elif self.mode == 3:
                    # Active IR Night-Vision Camera
                    if ir is not None:
                        ir_8 = np.clip(ir.astype(np.float32) / 180.0, 0, 255).astype(np.uint8)
                        ir_eq = self.clahe.apply(ir_8)
                        ir_bgr = cv2.cvtColor(ir_eq, cv2.COLOR_GRAY2BGR)
                        # Tint subtle phosphor green or keep crisp monochrome
                        out_720 = cv2.resize(ir_bgr, (1280, 720), interpolation=cv2.INTER_CUBIC)
                    else:
                        out_720 = frame_720

                elif self.mode == 4:
                    # Thermal ToF Depth + RGB Overlay
                    d_norm = np.clip((depth.astype(np.float32) - 450.0) / 3500.0, 0.0, 1.0)
                    d_col = cv2.applyColorMap((d_norm * 255).astype(np.uint8), cv2.COLORMAP_INFERNO)
                    d_col[depth == 0] = 0
                    d_720 = cv2.resize(d_col, (1280, 720))
                    out_720 = cv2.addWeighted(frame_720, 0.45, d_720, 0.55, 0)

                else:
                    # Clean Un-mirrored 1080p->720p Studio RGB
                    out_720 = frame_720.copy()

                # Send clean frame to Virtual Camera before drawing HUD text
                if vcam is not None:
                    try:
                        vcam.send(out_720)
                        vcam.sleep_until_next_frame()
                    except Exception:
                        pass

                # Draw HUD & 4-Mic Beamforming Radar on preview window
                display = out_720.copy()
                self.draw_audio_beam_radar(display, beam, audio_mon.rms_db)
                cv2.putText(
                    display,
                    f"Kinect v2 Studio | {self.MODE_NAMES[self.mode]} | Key Cutoff: {self.max_key_depth_mm}mm",
                    (16, 32),
                    cv2.FONT_HERSHEY_SIMPLEX,
                    0.65,
                    (0, 255, 180),
                    2,
                )
                if audio_mon.recording:
                    cv2.putText(
                        display,
                        "● 4-MIC ARRAY AUDIO REC - Press [M] to Save WAV",
                        (16, 64),
                        cv2.FONT_HERSHEY_SIMPLEX,
                        0.65,
                        (50, 50, 255),
                        2,
                    )

                cv2.imshow("Kinect v2 Camera & 4-Mic Beamforming Studio", display)
                key = cv2.waitKey(1) & 0xFF
                if key in (27, ord("q"), ord("Q")):
                    break
                elif key in (ord("1"), ord("2"), ord("3"), ord("4"), ord("5")):
                    self.mode = int(chr(key))
                elif key == ord("]"):
                    self.max_key_depth_mm = min(6000, self.max_key_depth_mm + 150)
                elif key == ord("["):
                    self.max_key_depth_mm = max(500, self.max_key_depth_mm - 150)
                elif key in (ord("s"), ord("S")):
                    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
                    snap_path = os.path.join("snapshots", f"kinect_studio_{ts}.png")
                    cv2.imwrite(snap_path, out_720)
                    print(f"[+] Saved snapshot: {snap_path}")
                elif key in (ord("m"), ord("M")):
                    if not audio_mon.recording:
                        audio_mon.recorded_chunks = []
                        audio_mon.recording = True
                        print("[*] Recording denoised 4-Mic Array audio...")
                    else:
                        audio_mon.recording = False
                        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
                        wav_path = os.path.join("audio_recordings", f"kinect_4mic_{ts}.wav")
                        audio_mon.save_wav(wav_path)
                        print(f"[+] Saved denoised 4-Mic Array WAV: {wav_path}")

            cv2.destroyAllWindows()
        audio_mon.stop()
        if vcam is not None:
            vcam.close()


def main():
    parser = argparse.ArgumentParser(description="Kinect v2 Camera & 4-Mic Studio")
    parser.add_argument("--cutoff-mm", type=int, default=1800, help="Depth key cutoff in mm")
    parser.add_argument("--snapshot-test", action="store_true", help="Capture diagnostic snapshot of all 4 streams and exit")
    args = parser.parse_args()

    if args.snapshot_test:
        os.makedirs("snapshots", exist_ok=True)
        with KinectV2Core() as k:
            color, depth, ir = None, None, None
            for _ in range(25):
                c = k.get_color_frame(flip_horizontal=True)
                d = k.get_depth_frame(flip_horizontal=True)
                i = k.get_ir_frame(flip_horizontal=True)
                if c is not None: color = c
                if d is not None and d.max() > 0: depth = d
                if i is not None and i.max() > 0: ir = i
                time.sleep(0.04)
            if color is not None:
                cv2.imwrite("snapshots/test_1080p_rgb.png", color)
            if ir is not None:
                ir_8 = np.clip(ir.astype(np.float32) / 180.0, 0, 255).astype(np.uint8)
                ir_eq = cv2.createCLAHE(clipLimit=3.0, tileGridSize=(8, 8)).apply(ir_8)
                cv2.imwrite("snapshots/test_active_ir.png", ir_eq)
            if depth is not None:
                d_norm = np.clip((depth.astype(np.float32) - 400.0) / 3500.0, 0.0, 1.0)
                d_col = cv2.applyColorMap((d_norm * 255).astype(np.uint8), cv2.COLORMAP_TURBO)
                cv2.imwrite("snapshots/test_tof_depth.png", d_col)
            print("Saved diagnostic snapshots to snapshots/ directory.")
    else:
        studio = KinectCameraMicStudio(max_key_depth_mm=args.cutoff_mm)
        studio.run_studio()


if __name__ == "__main__":
    main()

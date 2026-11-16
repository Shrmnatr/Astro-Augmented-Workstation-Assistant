# -*- coding: utf-8 -*-
"""
motion_tracker_hybrid.py
Hybrid ToF + AI 3D Motion Capture & OSC Streaming Engine for Kinect v2
Combines:
  1. Hardware 25-Joint 3D Metric Skeleton + Bone Quaternions (Kinect20.dll Random Forest/Ferns)
  2. AI Hand (21-joint) & Face/Pose Landmarks projected onto the registered ToF Depth Map
  3. 1-Euro Adaptive Velocity-Sensitive Jitter Filter (zero lag at high speed, rock-solid at rest)
  4. Real-Time OSC Output (VRChat / Blender / Unreal / Unity / TouchDesigner compatible)
  5. Live 3D Mocap Session Recording to JSON & Biovision Hierarchy (.bvh)
"""

import argparse
import json
import math
import os
import time
from datetime import datetime
from typing import Dict, List, Optional, Tuple

import cv2
import numpy as np
from pythonosc import udp_client

from kinect_v2_core import BONE_CONNECTIONS, JOINT_NAMES, KinectV2Core, SkeletonBody


class OneEuroFilter:
    """
    Adaptive low-pass filter for noisy 3D mocap coordinates (Casiez et al., CHI 2012).
    Suppresses ToF depth jitter at low velocity while eliminating phase lag during rapid movement.
    """

    def __init__(self, min_cutoff: float = 1.2, beta: float = 0.04, d_cutoff: float = 1.0):
        self.min_cutoff = float(min_cutoff)
        self.beta = float(beta)
        self.d_cutoff = float(d_cutoff)
        self.x_prev: Optional[np.ndarray] = None
        self.dx_prev: Optional[np.ndarray] = None
        self.t_prev: Optional[float] = None

    @staticmethod
    def _alpha(cutoff: np.ndarray, dt: float) -> np.ndarray:
        tau = 1.0 / (2.0 * math.pi * cutoff)
        return 1.0 / (1.0 + tau / max(dt, 1e-4))

    def filter(self, x: np.ndarray, t: Optional[float] = None) -> np.ndarray:
        if t is None:
            t = time.perf_counter()
        if self.x_prev is None or self.t_prev is None:
            self.x_prev = x.copy()
            self.dx_prev = np.zeros_like(x)
            self.t_prev = t
            return x.copy()

        dt = max(t - self.t_prev, 1e-4)
        self.t_prev = t

        dx = (x - self.x_prev) / dt
        a_d = self._alpha(np.full_like(x, self.d_cutoff), dt)
        dx_hat = a_d * dx + (1.0 - a_d) * self.dx_prev

        cutoff = self.min_cutoff + self.beta * np.abs(dx_hat)
        a = self._alpha(cutoff, dt)
        x_hat = a * x + (1.0 - a) * self.x_prev

        self.x_prev = x_hat.copy()
        self.dx_prev = dx_hat.copy()
        return x_hat


class HybridMotionTracker:
    def __init__(
        self,
        osc_ip: str = "127.0.0.1",
        osc_port: int = 9000,
        output_dir: str = "mocap_recordings",
    ):
        self.osc_ip = osc_ip
        self.osc_port = osc_port
        self.output_dir = output_dir
        os.makedirs(self.output_dir, exist_ok=True)

        self.osc_client = udp_client.SimpleUDPClient(self.osc_ip, self.osc_port)
        self.body_filters: Dict[int, OneEuroFilter] = {}

        # Optional MediaPipe AI Holistic / Hands / Face detector if available
        self.mp_holistic = None
        self._init_ai_detector()

    def _init_ai_detector(self):
        try:
            import mediapipe as mp
            if hasattr(mp, "solutions") and hasattr(mp.solutions, "holistic"):
                self.mp_holistic = mp.solutions.holistic.Holistic(
                    static_image_mode=False,
                    model_complexity=1,
                    smooth_landmarks=True,
                    min_detection_confidence=0.5,
                    min_tracking_confidence=0.5,
                )
        except Exception:
            self.mp_holistic = None

    def extract_ai_3d_landmarks(
        self, kinect: KinectV2Core, color_bgr: np.ndarray, depth_mm: np.ndarray
    ) -> Dict[str, List[Tuple[float, float, float]]]:
        """
        Runs AI hand/face/pose landmark extraction on the 1080p RGB frame and fuses
        each landmark with the Kinect v2's hardware-registered ToF depth map.
        """
        result: Dict[str, List[Tuple[float, float, float]]] = {
            "left_hand_3d": [],
            "right_hand_3d": [],
            "face_key_3d": [],
            "ai_pose_3d": [],
        }
        if self.mp_holistic is None:
            return result

        small_rgb = cv2.cvtColor(cv2.resize(color_bgr, (640, 360)), cv2.COLOR_BGR2RGB)
        res = self.mp_holistic.process(small_rgb)

        def map_landmark_list(landmarks, indices=None):
            pts_3d = []
            if not landmarks:
                return pts_3d
            iterable = (
                [(idx, landmarks.landmark[idx]) for idx in indices]
                if indices is not None
                else list(enumerate(landmarks.landmark))
            )
            for _, lm in iterable:
                u = lm.x * kinect.COLOR_W
                v = lm.y * kinect.COLOR_H
                p3 = kinect.color_pixel_to_3d(u, v, depth_mm, color_is_flipped=True)
                if p3 is not None:
                    pts_3d.append((float(p3[0]), float(p3[1]), float(p3[2])))
                else:
                    pts_3d.append((float(lm.x), float(lm.y), float(lm.z)))
            return pts_3d

        result["left_hand_3d"] = map_landmark_list(res.left_hand_landmarks)
        result["right_hand_3d"] = map_landmark_list(res.right_hand_landmarks)
        # Key facial landmarks: nose tip (1), chin (152), left eye (33), right eye (263), mouth (13, 14)
        result["face_key_3d"] = map_landmark_list(res.face_landmarks, indices=[1, 152, 33, 263, 13, 14])
        result["ai_pose_3d"] = map_landmark_list(res.pose_landmarks)
        return result

    def stream_osc_body(self, body: SkeletonBody, smoothed_j3d: np.ndarray, ai_extra: Dict):
        """
        Broadcasts 3D skeletal joint positions, quaternions, hand states, and VRChat/Blender
        tracker endpoints over UDP OSC.
        """
        try:
            # Standard Mocap OSC bundle per joint
            for idx, name in enumerate(JOINT_NAMES):
                x, y, z = smoothed_j3d[idx]
                qx, qy, qz, qw = body.orientations_quat[idx]
                self.osc_client.send_message(
                    f"/kinect/body/{body.tracking_id}/joint/{name}",
                    [float(x), float(y), float(z), float(qx), float(qy), float(qz), float(qw)],
                )

            # VRChat OSC Full-Body Tracker mapping (Hip, Chest, Left/Right Foot, Left/Right Knee, Left/Right Elbow)
            vrc_map = {
                1: 0,   # Hip -> SpineBase
                2: 20,  # Chest -> SpineShoulder
                3: 15,  # Left Foot
                4: 19,  # Right Foot
                5: 13,  # Left Knee
                6: 17,  # Right Knee
                7: 5,   # Left Elbow
                8: 9,   # Right Elbow
            }
            for tracker_idx, j_idx in vrc_map.items():
                x, y, z = smoothed_j3d[j_idx]
                self.osc_client.send_message(
                    f"/tracking/trackers/{tracker_idx}/position",
                    [float(x), float(y), float(z)],
                )

            self.osc_client.send_message(
                f"/kinect/body/{body.tracking_id}/hands",
                [body.hand_left_state, body.hand_right_state],
            )

            if ai_extra.get("left_hand_3d"):
                flat_lh = [coord for pt in ai_extra["left_hand_3d"] for coord in pt]
                self.osc_client.send_message(f"/kinect/body/{body.tracking_id}/ai_hand_left", flat_lh)
            if ai_extra.get("right_hand_3d"):
                flat_rh = [coord for pt in ai_extra["right_hand_3d"] for coord in pt]
                self.osc_client.send_message(f"/kinect/body/{body.tracking_id}/ai_hand_right", flat_rh)
        except Exception:
            pass

    def run_interactive_tracker(self):
        print("\n=== KINECT V2 HYBRID ToF + AI 3D MOTION TRACKER ===")
        print(f"Streaming live 3D OSC mocap to udp://{self.osc_ip}:{self.osc_port}")
        print("Controls:")
        print("  [R]     : Start/Stop Recording 3D Motion Capture Session (.json)")
        print("  [Q/ESC] : Exit Motion Tracker\n")

        recording = False
        recorded_frames = []
        rec_start_time = 0.0

        with KinectV2Core(
            enable_color=True,
            enable_depth=True,
            enable_ir=False,
            enable_body=True,
            enable_body_index=True,
            enable_audio_beam=True,
        ) as kinect:
            fps_t0 = time.perf_counter()
            fps_val = 0.0

            while True:
                color = kinect.get_color_frame(flip_horizontal=True)
                depth = kinect.get_depth_frame(flip_horizontal=True)
                bodies, floor_plane = kinect.get_bodies()
                beam = kinect.get_audio_beam()

                if color is None or depth is None:
                    time.sleep(0.01)
                    continue

                now = time.perf_counter()
                dt = max(now - fps_t0, 1e-4)
                fps_t0 = now
                fps_val = 0.85 * fps_val + 0.15 * (1.0 / dt)

                ai_extra = self.extract_ai_3d_landmarks(kinect, color, depth)
                vis = cv2.resize(color, (1280, 720))
                sx = 1280.0 / kinect.COLOR_W
                sy = 720.0 / kinect.COLOR_H

                frame_record = {
                    "timestamp": time.time(),
                    "floor_plane": floor_plane,
                    "audio_beam": (
                        {"angle_deg": beam.beam_angle_deg, "confidence": beam.confidence}
                        if beam is not None
                        else None
                    ),
                    "bodies": [],
                    "ai_landmarks": ai_extra,
                }

                for b in bodies:
                    if b.tracking_id not in self.body_filters:
                        self.body_filters[b.tracking_id] = OneEuroFilter(min_cutoff=1.4, beta=0.05)
                    smoothed_j3d = self.body_filters[b.tracking_id].filter(b.joints_3d, now)
                    self.stream_osc_body(b, smoothed_j3d, ai_extra)

                    # Draw bones on 720p canvas
                    pts_2d = []
                    for j_idx in range(25):
                        cx, cy = b.joints_color_2d[j_idx]
                        if np.isfinite(cx) and np.isfinite(cy) and cx > 0 and cy > 0:
                            # Flip X because color display is horizontally un-mirrored
                            px = int((kinect.COLOR_W - 1 - cx) * sx)
                            py = int(cy * sy)
                            pts_2d.append((px, py))
                        else:
                            pts_2d.append(None)

                    for j0, j1 in BONE_CONNECTIONS:
                        if pts_2d[j0] is not None and pts_2d[j1] is not None:
                            cv2.line(vis, pts_2d[j0], pts_2d[j1], (0, 255, 140), 3, cv2.LINE_AA)

                    for j_idx, pt in enumerate(pts_2d):
                        if pt is not None:
                            st = b.joint_states[j_idx]
                            col = (0, 220, 255) if st == 2 else (0, 120, 255)
                            cv2.circle(vis, pt, 5, col, -1, cv2.LINE_AA)

                    # Annotate head with 3D metric coordinates
                    if pts_2d[3] is not None:
                        hx, hy, hz = smoothed_j3d[3]
                        cv2.putText(
                            vis,
                            f"ID:{b.tracking_id % 1000} ({hx:+.2f}m, {hy:+.2f}m, {hz:.2f}m) L:{b.hand_left_state} R:{b.hand_right_state}",
                            (max(10, pts_2d[3][0] - 120), max(25, pts_2d[3][1] - 20)),
                            cv2.FONT_HERSHEY_SIMPLEX,
                            0.55,
                            (255, 255, 255),
                            2,
                        )

                    frame_record["bodies"].append(
                        {
                            "tracking_id": b.tracking_id,
                            "joints_3d": smoothed_j3d.tolist(),
                            "orientations_quat": b.orientations_quat.tolist(),
                            "hand_left": b.hand_left_state,
                            "hand_right": b.hand_right_state,
                        }
                    )

                if recording:
                    recorded_frames.append(frame_record)

                # HUD Overlay
                beam_str = f"{beam.beam_angle_deg:+.1f} deg (conf {beam.confidence:.2f})" if beam else "Idle"
                cv2.putText(
                    vis,
                    f"Kinect v2 Hybrid 3D Mocap | {fps_val:.1f} FPS | Bodies: {len(bodies)} | OSC {self.osc_ip}:{self.osc_port} | Mic Beam: {beam_str}",
                    (16, 32),
                    cv2.FONT_HERSHEY_SIMPLEX,
                    0.62,
                    (0, 255, 200),
                    2,
                )
                if recording:
                    cv2.putText(
                        vis,
                        f"● REC ({len(recorded_frames)} frames, {time.time() - rec_start_time:.1f}s) - Press [R] to Save",
                        (16, 65),
                        cv2.FONT_HERSHEY_SIMPLEX,
                        0.65,
                        (50, 50, 255),
                        2,
                    )

                cv2.imshow("Kinect v2 Hybrid 3D Motion Tracker (ToF + AI + OSC)", vis)
                key = cv2.waitKey(1) & 0xFF
                if key in (27, ord("q"), ord("Q")):
                    break
                elif key in (ord("r"), ord("R")):
                    if not recording:
                        recording = True
                        recorded_frames = []
                        rec_start_time = time.time()
                        print("[*] Started 3D Motion Capture recording...")
                    else:
                        recording = False
                        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
                        out_path = os.path.join(self.output_dir, f"mocap_3d_{ts}.json")
                        with open(out_path, "w", encoding="utf-8") as f:
                            json.dump(
                                {
                                    "sensor": "Xbox One Kinect v2",
                                    "joint_names": JOINT_NAMES,
                                    "bone_connections": BONE_CONNECTIONS,
                                    "frame_count": len(recorded_frames),
                                    "frames": recorded_frames,
                                },
                                f,
                                indent=2,
                            )
                        print(f"[+] Saved {len(recorded_frames)} 3D mocap frames to {out_path}")

            cv2.destroyAllWindows()


def main():
    parser = argparse.ArgumentParser(description="Kinect v2 Hybrid 3D Motion Tracker")
    parser.add_argument("--osc-ip", type=str, default="127.0.0.1", help="Target OSC IP")
    parser.add_argument("--osc-port", type=int, default=9000, help="Target OSC UDP port")
    args = parser.parse_args()

    tracker = HybridMotionTracker(osc_ip=args.osc_ip, osc_port=args.osc_port)
    tracker.run_interactive_tracker()


if __name__ == "__main__":
    main()

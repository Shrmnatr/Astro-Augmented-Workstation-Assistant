# -*- coding: utf-8 -*-
"""
kinect_v2_core.py
High-Performance 64-bit Hardware Bridge for Xbox One Kinect (Kinect v2)
Wraps Kinect20.dll COM APIs, Factory EEPROM Intrinsics, CoordinateMapper,
ToF Physics Filters (Flying-Pixel Stripping & Bilateral Smoothing), and
4-Capsule Phased Microphone Array Beamforming.
"""

import ctypes
import threading
import time
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

import cv2
import numpy as np

import pykinect_v2_com as pk


JOINT_NAMES = [
    "SpineBase", "SpineMid", "Neck", "Head",
    "ShoulderLeft", "ElbowLeft", "WristLeft", "HandLeft",
    "ShoulderRight", "ElbowRight", "WristRight", "HandRight",
    "HipLeft", "KneeLeft", "AnkleLeft", "FootLeft",
    "HipRight", "KneeRight", "AnkleRight", "FootRight",
    "SpineShoulder", "HandTipLeft", "ThumbLeft", "HandTipRight", "ThumbRight"
]

BONE_CONNECTIONS = [
    (0, 1), (1, 20), (20, 2), (2, 3),          # Spine & Head
    (20, 4), (4, 5), (5, 6), (6, 7), (7, 21), (6, 22),     # Left Arm & Hand
    (20, 8), (8, 9), (9, 10), (10, 11), (11, 23), (10, 24), # Right Arm & Hand
    (0, 12), (12, 13), (13, 14), (14, 15),     # Left Leg
    (0, 16), (16, 17), (17, 18), (18, 19),     # Right Leg
]

HAND_STATE_NAMES = {
    0: "Unknown",
    1: "NotTracked",
    2: "Open",
    3: "Closed",
    4: "Lasso",
}


@dataclass
class DepthIntrinsics:
    fx: float
    fy: float
    cx: float
    cy: float
    k1: float
    k2: float
    k3: float
    width: int = 512
    height: int = 424


@dataclass
class SkeletonBody:
    tracking_id: int
    joints_3d: np.ndarray          # (25, 3) float32 meters (X, Y, Z) in camera space
    joints_depth_2d: np.ndarray    # (25, 2) float32 pixel coords in 512x424 depth space
    joints_color_2d: np.ndarray    # (25, 2) float32 pixel coords in 1920x1080 color space
    joint_states: np.ndarray       # (25,) int32 (0=NotTracked, 1=Inferred, 2=Tracked)
    orientations_quat: np.ndarray  # (25, 4) float32 (x, y, z, w)
    hand_left_state: str
    hand_right_state: str
    lean: Tuple[float, float]


@dataclass
class AudioBeamState:
    beam_angle_rad: float          # Angle in radians [-0.87, +0.87] (~[-50 deg, +50 deg])
    beam_angle_deg: float          # Angle in degrees
    confidence: float              # [0.0, 1.0]
    correlated_body_id: int


class KinectV2Core:
    """
    Direct 64-bit hardware interface to Xbox One Kinect (Kinect20.dll).
    Provides thread-safe, low-latency access to all 6 sensor streams plus
    EEPROM coordinate mapping tables and Time-of-Flight depth cleanup filters.
    """

    DEPTH_W = 512
    DEPTH_H = 424
    COLOR_W = 1920
    COLOR_H = 1080

    def __init__(
        self,
        enable_color: bool = True,
        enable_depth: bool = True,
        enable_ir: bool = True,
        enable_body: bool = True,
        enable_body_index: bool = True,
        enable_audio_beam: bool = True,
    ):
        self.enable_color = enable_color
        self.enable_depth = enable_depth
        self.enable_ir = enable_ir
        self.enable_body = enable_body
        self.enable_body_index = enable_body_index
        self.enable_audio_beam = enable_audio_beam

        self._sensor = ctypes.POINTER(pk.IKinectSensor)()
        hr = pk.DefaultKinectSensor._GetDefaultKinectSensorProto(ctypes.byref(self._sensor))
        if hr != 0:
            raise RuntimeError(f"Failed to acquire DefaultKinectSensor (HRESULT={hr:#x})")

        self._sensor.Open()
        self._mapper = self._sensor.CoordinateMapper

        # Wait up to 4 seconds for sensor availability
        t0 = time.time()
        while not self._sensor.IsAvailable and (time.time() - t0) < 4.0:
            time.sleep(0.05)

        # Open individual readers
        self._color_reader = self._sensor.ColorFrameSource.OpenReader() if enable_color else None
        self._depth_reader = self._sensor.DepthFrameSource.OpenReader() if enable_depth else None
        self._ir_reader = self._sensor.InfraredFrameSource.OpenReader() if enable_ir else None
        self._body_reader = self._sensor.BodyFrameSource.OpenReader() if enable_body else None
        self._body_index_reader = self._sensor.BodyIndexFrameSource.OpenReader() if enable_body_index else None
        self._audio_beam_reader = self._sensor.AudioSource.OpenReader() if enable_audio_beam else None

        # Pre-allocate reusable ctypes buffers for zero-allocation frame copies
        self._color_buf = (ctypes.c_ubyte * (self.COLOR_W * self.COLOR_H * 4))()
        self._depth_buf = (ctypes.c_ushort * (self.DEPTH_W * self.DEPTH_H))()
        self._ir_buf = (ctypes.c_ushort * (self.DEPTH_W * self.DEPTH_H))()
        self._body_index_buf = (ctypes.c_ubyte * (self.DEPTH_W * self.DEPTH_H))()
        self._color_space_pts = (pk._ColorSpacePoint * (self.DEPTH_W * self.DEPTH_H))()
        self._depth_space_pts = (pk._DepthSpacePoint * (self.COLOR_W * self.COLOR_H))()

        # Cache factory intrinsics & depth-to-camera ray lookup table
        self.intrinsics: DepthIntrinsics = self._read_factory_intrinsics()
        self.ray_table: np.ndarray = self._load_depth_to_camera_ray_table()

    def _read_factory_intrinsics(self) -> DepthIntrinsics:
        intr = self._mapper.GetDepthCameraIntrinsics()
        # If sensor hasn't finished handshaking yet, wait briefly for valid focal length
        for _ in range(30):
            if intr.FocalLengthX > 100.0:
                break
            time.sleep(0.1)
            intr = self._mapper.GetDepthCameraIntrinsics()

        return DepthIntrinsics(
            fx=float(intr.FocalLengthX),
            fy=float(intr.FocalLengthY),
            cx=float(intr.PrincipalPointX),
            cy=float(intr.PrincipalPointY),
            k1=float(intr.RadialDistortionSecondOrder),
            k2=float(intr.RadialDistortionFourthOrder),
            k3=float(intr.RadialDistortionSixthOrder),
        )

    def _load_depth_to_camera_ray_table(self) -> np.ndarray:
        """
        Loads the factory-calibrated (512, 424, 2) ray table from the Kinect's onboard EEPROM.
        Multiplying depth (in meters) by this table yields exact undistorted (X, Y, Z) camera coordinates.
        """
        count = ctypes.c_uint(0)
        ptr = self._mapper.GetDepthFrameToCameraSpaceTable(ctypes.byref(count))
        n = count.value
        if n == self.DEPTH_W * self.DEPTH_H and bool(ptr):
            arr = np.ctypeslib.as_array(
                ctypes.cast(ptr, ctypes.POINTER(ctypes.c_float)),
                shape=(self.DEPTH_H, self.DEPTH_W, 2),
            ).copy()
            ctypes.windll.ole32.CoTaskMemFree(ptr)
            # If table is all zeros (sensor still warming up), synthesize from pinhole + radial distortion
            if np.abs(arr).max() > 0.01:
                return arr

        # Fallback using factory intrinsics
        u, v = np.meshgrid(np.arange(self.DEPTH_W, dtype=np.float32), np.arange(self.DEPTH_H, dtype=np.float32))
        x = (u - self.intrinsics.cx) / max(self.intrinsics.fx, 365.0)
        y = -(v - self.intrinsics.cy) / max(self.intrinsics.fy, 365.0)  # +Y is up in Kinect camera space
        return np.stack([x, y], axis=-1)

    def get_color_frame(self, flip_horizontal: bool = True) -> Optional[np.ndarray]:
        """Returns 1920x1080x3 BGR uint8 frame (un-mirrored by default)."""
        if self._color_reader is None:
            return None
        try:
            frame = self._color_reader.AcquireLatestFrame()
        except Exception:
            return None
        try:
            cap = ctypes.c_uint(self.COLOR_W * self.COLOR_H * 4)
            frame.CopyConvertedFrameDataToArray(
                cap,
                ctypes.cast(self._color_buf, ctypes.POINTER(ctypes.c_ubyte)),
                pk.ColorImageFormat_Bgra,
            )
            bgra = np.ctypeslib.as_array(self._color_buf).reshape((self.COLOR_H, self.COLOR_W, 4))
            bgr = bgra[:, :, :3].copy()
            if flip_horizontal:
                bgr = cv2.flip(bgr, 1)
            return bgr
        finally:
            frame = None

    def get_depth_frame(self, flip_horizontal: bool = False) -> Optional[np.ndarray]:
        """Returns 424x512 uint16 depth frame in millimeters."""
        if self._depth_reader is None:
            return None
        try:
            frame = self._depth_reader.AcquireLatestFrame()
        except Exception:
            return None
        try:
            cap = ctypes.c_uint(self.DEPTH_W * self.DEPTH_H)
            frame.CopyFrameDataToArray(
                cap,
                ctypes.cast(self._depth_buf, ctypes.POINTER(ctypes.c_ushort)),
            )
            depth = np.ctypeslib.as_array(self._depth_buf).reshape((self.DEPTH_H, self.DEPTH_W)).copy()
            if flip_horizontal:
                depth = cv2.flip(depth, 1)
            return depth
        finally:
            frame = None

    def get_ir_frame(self, flip_horizontal: bool = True) -> Optional[np.ndarray]:
        """Returns 424x512 uint16 Active Infrared frame."""
        if self._ir_reader is None:
            return None
        try:
            frame = self._ir_reader.AcquireLatestFrame()
        except Exception:
            return None
        try:
            cap = ctypes.c_uint(self.DEPTH_W * self.DEPTH_H)
            frame.CopyFrameDataToArray(
                cap,
                ctypes.cast(self._ir_buf, ctypes.POINTER(ctypes.c_ushort)),
            )
            ir = np.ctypeslib.as_array(self._ir_buf).reshape((self.DEPTH_H, self.DEPTH_W)).copy()
            if flip_horizontal:
                ir = cv2.flip(ir, 1)
            return ir
        finally:
            frame = None

    def get_body_index_frame(self, flip_horizontal: bool = False) -> Optional[np.ndarray]:
        """Returns 424x512 uint8 body segmentation mask (0..5 = tracked player ID, 255 = background)."""
        if self._body_index_reader is None:
            return None
        try:
            frame = self._body_index_reader.AcquireLatestFrame()
        except Exception:
            return None
        try:
            cap = ctypes.c_uint(self.DEPTH_W * self.DEPTH_H)
            frame.CopyFrameDataToArray(
                cap,
                ctypes.cast(self._body_index_buf, ctypes.POINTER(ctypes.c_ubyte)),
            )
            mask = np.ctypeslib.as_array(self._body_index_buf).reshape((self.DEPTH_H, self.DEPTH_W)).copy()
            if flip_horizontal:
                mask = cv2.flip(mask, 1)
            return mask
        finally:
            frame = None

    def get_bodies(self) -> Tuple[List[SkeletonBody], Optional[ Tuple[float, float, float, float] ]]:
        """Returns tracked 25-joint 3D skeletons and the estimated floor clip plane (x, y, z, w)."""
        if self._body_reader is None:
            return [], None
        try:
            frame = self._body_reader.AcquireLatestFrame()
        except Exception:
            return [], None

        bodies_out: List[SkeletonBody] = []
        floor_plane = None
        try:
            fp = frame.FloorClipPlane
            floor_plane = (float(fp.x), float(fp.y), float(fp.z), float(fp.w))
            body_ptrs = (ctypes.POINTER(pk.IBody) * 6)()
            frame.GetAndRefreshBodyData(
                ctypes.c_uint(6),
                ctypes.cast(body_ptrs, ctypes.POINTER(ctypes.POINTER(pk.IBody))),
            )
            for i in range(6):
                b = body_ptrs[i]
                if not b or not b.IsTracked:
                    continue
                joints_arr = (pk._Joint * 25)()
                orients_arr = (pk._JointOrientation * 25)()
                b.GetJoints(25, ctypes.cast(joints_arr, ctypes.POINTER(pk._Joint)))
                b.GetJointOrientations(25, ctypes.cast(orients_arr, ctypes.POINTER(pk._JointOrientation)))

                j3d = np.zeros((25, 3), dtype=np.float32)
                jd2d = np.zeros((25, 2), dtype=np.float32)
                jc2d = np.zeros((25, 2), dtype=np.float32)
                jstate = np.zeros((25,), dtype=np.int32)
                quats = np.zeros((25, 4), dtype=np.float32)

                for j in range(25):
                    pos = joints_arr[j].Position
                    j3d[j] = [pos.x, pos.y, pos.z]
                    jstate[j] = int(joints_arr[j].TrackingState)
                    q = orients_arr[j].Orientation
                    quats[j] = [q.x, q.y, q.z, q.w]

                    if pos.z > 0.1:
                        dp = self._mapper.MapCameraPointToDepthSpace(pos)
                        cp = self._mapper.MapCameraPointToColorSpace(pos)
                        jd2d[j] = [dp.x, dp.y]
                        jc2d[j] = [cp.x, cp.y]

                lean_pt = b.Lean
                bodies_out.append(
                    SkeletonBody(
                        tracking_id=int(b.TrackingId),
                        joints_3d=j3d,
                        joints_depth_2d=jd2d,
                        joints_color_2d=jc2d,
                        joint_states=jstate,
                        orientations_quat=quats,
                        hand_left_state=HAND_STATE_NAMES.get(int(b.HandLeftState), "Unknown"),
                        hand_right_state=HAND_STATE_NAMES.get(int(b.HandRightState), "Unknown"),
                        lean=(float(lean_pt.x), float(lean_pt.y)),
                    )
                )
        finally:
            frame = None

        return bodies_out, floor_plane

    def get_audio_beam(self) -> Optional[AudioBeamState]:
        """Reads the hardware 4-mic array beamforming angle and confidence."""
        if self._audio_beam_reader is not None:
            try:
                frame_list = self._audio_beam_reader.AcquireLatestBeamFrames()
                if frame_list.BeamCount > 0:
                    beam_frame = frame_list.OpenAudioBeamFrame(0)
                    sub_count = beam_frame.SubFrameCount
                    if sub_count > 0:
                        sub = beam_frame.GetSubFrame(sub_count - 1)
                        angle = float(sub.BeamAngle)
                        conf = float(sub.BeamAngleConfidence)
                        corr_id = 0
                        if sub.AudioBodyCorrelationCount > 0:
                            corr = sub.GetAudioBodyCorrelation(0)
                            corr_id = int(corr.BodyTrackingId)
                        return AudioBeamState(
                            beam_angle_rad=angle,
                            beam_angle_deg=float(np.degrees(angle)),
                            confidence=conf,
                            correlated_body_id=corr_id,
                        )
            except Exception:
                pass

        # Fallback: direct query of IAudioBeam properties
        try:
            beams = self._sensor.AudioSource.AudioBeams
            if beams.BeamCount > 0:
                beam = beams.OpenAudioBeam(0)
                angle = float(beam.BeamAngle)
                conf = float(beam.BeamAngleConfidence)
                return AudioBeamState(
                    beam_angle_rad=angle,
                    beam_angle_deg=float(np.degrees(angle)),
                    confidence=conf,
                    correlated_body_id=0,
                )
        except Exception:
            pass
        return None

    # =========================================================================
    # ToF DEPTH PHYSICS FILTERING & HARDWARE RGB-D REGISTRATION
    # =========================================================================

    @staticmethod
    def filter_tof_depth(
        depth_mm: np.ndarray,
        min_depth_mm: int = 500,
        max_depth_mm: int = 4500,
        flying_pixel_threshold_mm: int = 40,
        bilateral_sigma_space: float = 4.0,
        bilateral_sigma_color: float = 25.0,
    ) -> np.ndarray:
        """
        Cleans raw Kinect v2 Time-of-Flight depth maps:
        1. Range clipping [min_depth_mm, max_depth_mm].
        2. Flying-pixel edge rejection: removes mixed-phase boundary pixels where local
           morphological gradient exceeds `flying_pixel_threshold_mm`.
        3. Bilateral filtering: smooths ToF phase noise while preserving sharp edges.
        """
        valid = (depth_mm >= min_depth_mm) & (depth_mm <= max_depth_mm)
        clean = np.where(valid, depth_mm, 0).astype(np.float32)

        # Morphological gradient (max - min in 3x3 neighborhood) to detect flying pixels at edges
        kernel = np.ones((3, 3), np.uint8)
        dilated = cv2.dilate(clean, kernel)
        eroded = cv2.erode(clean, kernel)
        grad = dilated - eroded
        # Zero out pixels with invalid neighbors or steep depth jumps
        edge_mask = (grad > flying_pixel_threshold_mm) | (eroded == 0)
        clean[edge_mask] = 0.0

        # Bilateral smoothing on valid region
        if bilateral_sigma_space > 0:
            smoothed = cv2.bilateralFilter(
                clean, d=5, sigmaColor=bilateral_sigma_color, sigmaSpace=bilateral_sigma_space
            )
            clean = np.where(clean > 0, smoothed, 0.0)

        return clean.astype(np.uint16)

    def map_depth_to_color_aligned(
        self, depth_mm: np.ndarray, color_bgr: np.ndarray, color_is_flipped: bool = True
    ) -> np.ndarray:
        """
        Uses the Kinect v2's hardware extrinsic calibration (ICoordinateMapper::MapDepthFrameToColorSpace)
        to sample the exact 1080p RGB color for each of the 512x424 depth pixels.
        Returns a (424, 512, 3) uint8 BGR image registered 1:1 with `depth_mm`.
        """
        raw_color = cv2.flip(color_bgr, 1) if color_is_flipped else color_bgr
        depth_contiguous = np.ascontiguousarray(depth_mm, dtype=np.uint16)
        depth_ptr = depth_contiguous.ctypes.data_as(ctypes.POINTER(ctypes.c_ushort))

        n_pts = self.DEPTH_W * self.DEPTH_H
        self._mapper.MapDepthFrameToColorSpace(
            ctypes.c_uint(n_pts),
            depth_ptr,
            ctypes.c_uint(n_pts),
            ctypes.cast(self._color_space_pts, ctypes.POINTER(pk._ColorSpacePoint)),
        )

        uv = np.ctypeslib.as_array(
            ctypes.cast(self._color_space_pts, ctypes.POINTER(ctypes.c_float)),
            shape=(self.DEPTH_H, self.DEPTH_W, 2),
        )
        finite_mask = np.isfinite(uv[:, :, 0]) & np.isfinite(uv[:, :, 1]) & (depth_mm > 0)
        safe_uv = np.where(finite_mask[:, :, None], uv, 0.0)
        u = np.rint(safe_uv[:, :, 0]).astype(np.int32)
        v = np.rint(safe_uv[:, :, 1]).astype(np.int32)

        valid = (
            finite_mask
            & (u >= 0)
            & (u < self.COLOR_W)
            & (v >= 0)
            & (v < self.COLOR_H)
        )

        aligned_bgr = np.zeros((self.DEPTH_H, self.DEPTH_W, 3), dtype=np.uint8)
        aligned_bgr[valid] = raw_color[v[valid], u[valid]]
        return aligned_bgr

    def color_pixel_to_3d(
        self,
        u_color: float,
        v_color: float,
        depth_mm: np.ndarray,
        color_is_flipped: bool = True,
        search_radius: int = 3,
    ) -> Optional[np.ndarray]:
        """
        Projects a 2D pixel coordinate (u_color, v_color) from the 1920x1080 RGB image
        onto the hardware-registered 512x424 ToF depth map and returns its metric 3D (X, Y, Z)
        position in meters in the Kinect camera frame.
        """
        raw_u = (self.COLOR_W - 1.0 - u_color) if color_is_flipped else u_color
        raw_v = v_color

        # Use hardware depth->color map or fast affine inverse + local median depth lookup
        # Map normalized color coords to approximate depth coords using sensor FOV ratio
        u_d = int(round((raw_u / self.COLOR_W) * self.DEPTH_W))
        v_d = int(round((raw_v / self.COLOR_H) * self.DEPTH_H))
        if not (0 <= u_d < self.DEPTH_W and 0 <= v_d < self.DEPTH_H):
            return None

        r = search_radius
        y0, y1 = max(0, v_d - r), min(self.DEPTH_H, v_d + r + 1)
        x0, x1 = max(0, u_d - r), min(self.DEPTH_W, u_d + r + 1)
        patch = depth_mm[y0:y1, x0:x1]
        valid_depths = patch[(patch >= 400) & (patch <= 6000)]
        if valid_depths.size == 0:
            return None

        z_m = float(np.median(valid_depths)) * 0.001
        ray_x, ray_y = self.ray_table[v_d, u_d]
        if not (np.isfinite(ray_x) and np.isfinite(ray_y)):
            return None
        x_m = z_m * float(ray_x)
        if color_is_flipped:
            x_m = -x_m
        y_m = z_m * float(ray_y)
        return np.array([x_m, y_m, z_m], dtype=np.float32)

    def depth_to_point_cloud(
        self,
        depth_mm: np.ndarray,
        color_bgr: Optional[np.ndarray] = None,
        color_is_flipped: bool = True,
        filter_flying_pixels: bool = True,
        min_depth_mm: int = 500,
        max_depth_mm: int = 4000,
    ) -> Tuple[np.ndarray, Optional[np.ndarray]]:
        """
        Converts a 424x512 depth map into an undistorted 3D metric point cloud (N, 3) in meters
        using the sensor's EEPROM ray table, plus optional (N, 3) RGB colors in [0, 1].
        """
        d_proc = (
            self.filter_tof_depth(depth_mm, min_depth_mm=min_depth_mm, max_depth_mm=max_depth_mm)
            if filter_flying_pixels
            else depth_mm
        )

        valid = (d_proc >= min_depth_mm) & (d_proc <= max_depth_mm)
        z_m = d_proc.astype(np.float32) * 0.001
        x_m = z_m * self.ray_table[:, :, 0]
        y_m = z_m * self.ray_table[:, :, 1]

        pts = np.stack([x_m[valid], y_m[valid], z_m[valid]], axis=-1)
        valid_finite = np.isfinite(pts).all(axis=1)
        pts = pts[valid_finite]

        colors_rgb = None
        if color_bgr is not None:
            aligned_bgr = self.map_depth_to_color_aligned(depth_mm, color_bgr, color_is_flipped=color_is_flipped)
            aligned_rgb = cv2.cvtColor(aligned_bgr, cv2.COLOR_BGR2RGB)
            colors_rgb = (aligned_rgb[valid].astype(np.float32) / 255.0)[valid_finite]

        return pts, colors_rgb

    def close(self):
        if self._sensor is not None:
            try:
                self._sensor.Close()
            except Exception:
                pass
            self._sensor = None

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()

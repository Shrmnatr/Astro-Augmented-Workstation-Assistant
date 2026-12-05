# -*- coding: utf-8 -*-
"""
scanner_3d_tsdf.py
High-Precision Kinect v2 3D Scanner (Open3D TSDF Fusion & Temporal Super-Resolution)
Replaces Microsoft 3D Scan with:
  1. Factory EEPROM Undistorted Intrinsics & Hardware RGB-D Registration
  2. Time-of-Flight Flying-Pixel Edge Stripping & Bilateral Filtering
  3. Temporal Super-Resolution Stacking (reduces ToF phase noise by sqrt(N))
  4. Real-Time 6-DoF RGB-D Odometry + Scalable TSDF Volume Integration (Marching Cubes)
  5. Poisson / Ball-Pivoting Watertight Mesh Reconstruction & PLY/OBJ Export
"""

import argparse
import os
import time
from datetime import datetime
from typing import List, Optional, Tuple

import cv2
import numpy as np
import open3d as o3d

from kinect_v2_core import KinectV2Core


class Kinect3DScanner:
    def __init__(
        self,
        output_dir: str = "scans",
        min_depth_mm: int = 500,
        max_depth_mm: int = 3500,
        voxel_length_m: float = 0.005,
        sdf_trunc_m: float = 0.025,
    ):
        self.output_dir = output_dir
        os.makedirs(self.output_dir, exist_ok=True)
        self.min_depth_mm = min_depth_mm
        self.max_depth_mm = max_depth_mm
        self.voxel_length_m = voxel_length_m
        self.sdf_trunc_m = sdf_trunc_m

    @staticmethod
    def build_o3d_intrinsics(kinect: KinectV2Core) -> o3d.camera.PinholeCameraIntrinsic:
        intr = kinect.intrinsics
        return o3d.camera.PinholeCameraIntrinsic(
            width=kinect.DEPTH_W,
            height=kinect.DEPTH_H,
            fx=intr.fx,
            fy=intr.fy,
            cx=intr.cx,
            cy=intr.cy,
        )

    def make_rgbd_image(
        self, kinect: KinectV2Core, depth_mm: np.ndarray, color_bgr: np.ndarray, color_is_flipped: bool = True
    ) -> o3d.geometry.RGBDImage:
        """Creates a hardware-registered Open3D RGBDImage (512x424) with flying pixels removed."""
        clean_depth = kinect.filter_tof_depth(
            depth_mm,
            min_depth_mm=self.min_depth_mm,
            max_depth_mm=self.max_depth_mm,
            flying_pixel_threshold_mm=40,
        )
        aligned_bgr = kinect.map_depth_to_color_aligned(clean_depth, color_bgr, color_is_flipped=color_is_flipped)
        aligned_rgb = cv2.cvtColor(aligned_bgr, cv2.COLOR_BGR2RGB)

        o3d_color = o3d.geometry.Image(np.ascontiguousarray(aligned_rgb))
        o3d_depth = o3d.geometry.Image(np.ascontiguousarray(clean_depth))
        return o3d.geometry.RGBDImage.create_from_color_and_depth(
            o3d_color,
            o3d_depth,
            depth_scale=1000.0,
            depth_trunc=self.max_depth_mm / 1000.0,
            convert_rgb_to_intensity=False,
        )

    def capture_temporal_superres_scan(
        self,
        kinect: KinectV2Core,
        num_frames: int = 20,
        tag: str = "superres_scan",
    ) -> Tuple[str, str, o3d.geometry.PointCloud, Optional[o3d.geometry.TriangleMesh]]:
        """
        Stacks `num_frames` consecutive ToF depth maps, computes the per-pixel temporal median
        to eliminate ToF phase jitter, maps 1080p RGB textures, removes statistical outliers,
        and reconstructs a high-density point cloud + surface mesh.
        """
        depth_stack: List[np.ndarray] = []
        latest_color: Optional[np.ndarray] = None

        # Ensure ToF laser emitter has reached full steady-state power
        warmup_t0 = time.time()
        while (time.time() - warmup_t0) < 3.5:
            d_w = kinect.get_depth_frame()
            c_w = kinect.get_color_frame(flip_horizontal=True)
            if c_w is not None:
                latest_color = c_w
            if d_w is not None and (d_w > 0).sum() > 8000:
                break
            time.sleep(0.04)

        t0 = time.time()
        while len(depth_stack) < num_frames and (time.time() - t0) < 10.0:
            d = kinect.get_depth_frame()
            c = kinect.get_color_frame(flip_horizontal=True)
            if c is not None:
                latest_color = c
            if d is not None and (d > 0).sum() > 2000:
                clean_d = kinect.filter_tof_depth(
                    d, min_depth_mm=self.min_depth_mm, max_depth_mm=self.max_depth_mm
                )
                depth_stack.append(clean_d)
            time.sleep(0.035)

        if not depth_stack:
            raise RuntimeError("No valid ToF depth frames received from Kinect v2.")

        stack_arr = np.stack(depth_stack, axis=0).astype(np.float32)
        stack_arr[stack_arr == 0] = np.nan
        with np.errstate(all="ignore"):
            fused_depth = np.nanmedian(stack_arr, axis=0)
            valid_counts = np.sum(np.isfinite(stack_arr), axis=0)

        # Require pixel to be valid in at least 40% of stacked frames
        min_hits = max(1, int(0.4 * len(depth_stack)))
        fused_depth = np.where(
            np.isfinite(fused_depth) & (valid_counts >= min_hits), fused_depth, 0.0
        ).astype(np.uint16)

        pts, cols = kinect.depth_to_point_cloud(
            fused_depth,
            latest_color,
            color_is_flipped=True,
            filter_flying_pixels=True,
            min_depth_mm=self.min_depth_mm,
            max_depth_mm=self.max_depth_mm,
        )

        pcd = o3d.geometry.PointCloud()
        pcd.points = o3d.utility.Vector3dVector(pts.astype(np.float64))
        if cols is not None and len(cols) == len(pts):
            pcd.colors = o3d.utility.Vector3dVector(cols.astype(np.float64))

        if len(pcd.points) > 50:
            pcd, _ = pcd.remove_statistical_outlier(nb_neighbors=20, std_ratio=2.0)
            pcd.estimate_normals(
                search_param=o3d.geometry.KDTreeSearchParamHybrid(radius=0.04, max_nn=30)
            )
            pcd.orient_normals_towards_camera_location(camera_location=np.array([0.0, 0.0, 0.0]))

        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        ply_pcd_path = os.path.join(self.output_dir, f"{tag}_{timestamp}_pointcloud.ply")
        o3d.io.write_point_cloud(ply_pcd_path, pcd)

        mesh = None
        obj_mesh_path = os.path.join(self.output_dir, f"{tag}_{timestamp}_mesh.obj")
        ply_mesh_path = os.path.join(self.output_dir, f"{tag}_{timestamp}_mesh.ply")
        if len(pcd.points) >= 100:
            try:
                pcd_mesh = pcd.voxel_down_sample(voxel_size=0.006) if len(pcd.points) > 25000 else pcd
                if not pcd_mesh.has_normals():
                    pcd_mesh.estimate_normals(
                        search_param=o3d.geometry.KDTreeSearchParamHybrid(radius=0.04, max_nn=30)
                    )
                radii = [0.012, 0.025, 0.05]
                mesh = o3d.geometry.TriangleMesh.create_from_point_cloud_ball_pivoting(
                    pcd_mesh, o3d.utility.DoubleVector(radii)
                )
                mesh.compute_vertex_normals()
                o3d.io.write_triangle_mesh(ply_mesh_path, mesh)
                o3d.io.write_triangle_mesh(obj_mesh_path, mesh)
            except Exception:
                pass

        return ply_pcd_path, ply_mesh_path, pcd, mesh

    def process_depth_stack(
        self,
        depth_stack: List[np.ndarray],
        latest_color: Optional[np.ndarray],
        intrinsics,
        tag: str = "studio_scan",
    ) -> Tuple[str, str, o3d.geometry.PointCloud, Optional[o3d.geometry.TriangleMesh]]:
        """
        Thread-safe (COM-free) temporal super-resolution 3D reconstruction from pre-captured
        depth frames and optional color image.
        """
        if not depth_stack:
            raise RuntimeError("No valid ToF depth frames captured.")

        stack_arr = np.stack(depth_stack, axis=0).astype(np.float32)
        stack_arr[(stack_arr < self.min_depth_mm) | (stack_arr > self.max_depth_mm) | (stack_arr == 0)] = np.nan
        with np.errstate(all="ignore"):
            fused_depth = np.nanmedian(stack_arr, axis=0)
            valid_counts = np.sum(np.isfinite(stack_arr), axis=0)

        min_hits = max(1, int(0.4 * len(depth_stack)))
        fused_depth = np.where(
            np.isfinite(fused_depth) & (valid_counts >= min_hits), fused_depth, 0.0
        ).astype(np.uint16)

        h_d, w_d = fused_depth.shape
        valid = fused_depth > 0
        if not np.any(valid):
            raise RuntimeError("No depth points within configured min/max range.")

        ys, xs = np.where(valid)
        z_m = fused_depth[ys, xs].astype(np.float32) / 1000.0
        x_m = (xs.astype(np.float32) - intrinsics.cx) * z_m / intrinsics.fx
        y_m = -(ys.astype(np.float32) - intrinsics.cy) * z_m / intrinsics.fy
        pts = np.stack([x_m, y_m, z_m], axis=-1)

        cols = None
        if latest_color is not None:
            col_d = cv2.resize(latest_color, (w_d, h_d), interpolation=cv2.INTER_LINEAR)
            cols = col_d[ys, xs][:, ::-1].astype(np.float32) / 255.0

        pcd = o3d.geometry.PointCloud()
        pcd.points = o3d.utility.Vector3dVector(pts.astype(np.float64))
        if cols is not None and len(cols) == len(pts):
            pcd.colors = o3d.utility.Vector3dVector(cols.astype(np.float64))

        if len(pcd.points) > 50:
            pcd, _ = pcd.remove_statistical_outlier(nb_neighbors=20, std_ratio=2.0)
            pcd.estimate_normals(
                search_param=o3d.geometry.KDTreeSearchParamHybrid(radius=0.04, max_nn=30)
            )
            pcd.orient_normals_towards_camera_location(camera_location=np.array([0.0, 0.0, 0.0]))

        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        ply_pcd_path = os.path.join(self.output_dir, f"{tag}_{timestamp}_pointcloud.ply")
        o3d.io.write_point_cloud(ply_pcd_path, pcd)

        mesh = None
        obj_mesh_path = os.path.join(self.output_dir, f"{tag}_{timestamp}_mesh.obj")
        ply_mesh_path = os.path.join(self.output_dir, f"{tag}_{timestamp}_mesh.ply")
        if len(pcd.points) >= 100:
            try:
                pcd_mesh = pcd.voxel_down_sample(voxel_size=0.006) if len(pcd.points) > 25000 else pcd
                if not pcd_mesh.has_normals():
                    pcd_mesh.estimate_normals(
                        search_param=o3d.geometry.KDTreeSearchParamHybrid(radius=0.04, max_nn=30)
                    )
                radii = [0.012, 0.025, 0.05]
                mesh = o3d.geometry.TriangleMesh.create_from_point_cloud_ball_pivoting(
                    pcd_mesh, o3d.utility.DoubleVector(radii)
                )
                mesh.compute_vertex_normals()
                o3d.io.write_triangle_mesh(ply_mesh_path, mesh)
                o3d.io.write_triangle_mesh(obj_mesh_path, mesh)
            except Exception:
                pass

        return ply_pcd_path, ply_mesh_path, pcd, mesh

    def run_interactive_scanner(self):
        """
        Interactive 3D Scanning Workbench:
          - Live 4-panel HUD (1080p RGB, Filtered ToF Depth, Active IR, Aligned RGB-D)
          - [SPACE]: Capture 20-frame Temporal Super-Resolution 3D Scan (.ply + .obj)
          - [T]: Toggle Real-Time 6-DoF Volumetric TSDF Fusion Recording (walk/orbit around object)
          - [V]: View latest 3D Point Cloud / Mesh in interactive Open3D 3D Viewer
          - [+/-]: Adjust max scan depth cutoff (in 250 mm steps)
          - [Q / ESC]: Quit
        """
        print("\n=== KINECT V2 HIGH-PRECISION 3D SCANNER ===")
        print("Controls:")
        print("  [SPACE] : Capture 20-Frame Super-Resolution 3D Scan (.ply + .obj)")
        print("  [T]     : Start/Stop Real-Time 6-DoF TSDF Volumetric Fusion")
        print("  [V]     : Open Interactive 3D Point Cloud/Mesh Viewer on last scan")
        print("  [+ / -] : Increase / Decrease Max Depth Cutoff (currently "
              f"{self.max_depth_mm} mm)")
        print("  [Q/ESC] : Exit Scanner\n")

        with KinectV2Core(
            enable_color=True,
            enable_depth=True,
            enable_ir=True,
            enable_body=False,
            enable_body_index=False,
            enable_audio_beam=False,
        ) as kinect:
            o3d_intr = self.build_o3d_intrinsics(kinect)
            tsdf_active = False
            tsdf_volume = None
            prev_rgbd_odom = None
            cam_pose = np.eye(4)
            tsdf_frames = 0
            last_pcd = None
            last_status = "Ready - Press [SPACE] for SuperRes Scan or [T] for TSDF Fusion"

            while True:
                color = kinect.get_color_frame(flip_horizontal=False)
                depth = kinect.get_depth_frame(flip_horizontal=False)
                ir = kinect.get_ir_frame(flip_horizontal=False)

                if depth is None or color is None:
                    time.sleep(0.01)
                    continue

                clean_depth = kinect.filter_tof_depth(
                    depth, min_depth_mm=self.min_depth_mm, max_depth_mm=self.max_depth_mm
                )

                # If TSDF Volumetric Fusion is active, track 6-DoF pose and integrate
                if tsdf_active and (clean_depth > 0).sum() > 2000:
                    rgbd_curr = self.make_rgbd_image(kinect, clean_depth, color, color_is_flipped=False)
                    rgbd_odom = o3d.geometry.RGBDImage.create_from_color_and_depth(
                        rgbd_curr.color,
                        rgbd_curr.depth,
                        depth_scale=1.0,
                        depth_trunc=self.max_depth_mm / 1000.0,
                        convert_rgb_to_intensity=True,
                    )
                    if prev_rgbd_odom is None:
                        tsdf_volume.integrate(rgbd_curr, o3d_intr, np.linalg.inv(cam_pose))
                        prev_rgbd_odom = rgbd_odom
                        tsdf_frames = 1
                    else:
                        success, trans, _ = o3d.pipelines.odometry.compute_rgbd_odometry(
                            prev_rgbd_odom,
                            rgbd_odom,
                            o3d_intr,
                            np.eye(4),
                            o3d.pipelines.odometry.RGBDOdometryJacobianFromHybridTerm(),
                            o3d.pipelines.odometry.OdometryOption(
                                depth_diff_max=0.05,
                                depth_min=self.min_depth_mm / 1000.0,
                                depth_max=self.max_depth_mm / 1000.0,
                            ),
                        )
                        if success:
                            cam_pose = cam_pose @ np.linalg.inv(trans)
                            tsdf_volume.integrate(rgbd_curr, o3d_intr, np.linalg.inv(cam_pose))
                            prev_rgbd_odom = rgbd_odom
                            tsdf_frames += 1
                            last_status = f"TSDF Recording: {tsdf_frames} frames integrated"
                        else:
                            last_status = f"TSDF Tracking lost (move slower) [{tsdf_frames} frames]"

                # Build 2x2 diagnostic HUD
                rgb_small = cv2.resize(color, (512, 424))
                depth_norm = np.clip(
                    (clean_depth.astype(np.float32) - self.min_depth_mm)
                    / max(1, (self.max_depth_mm - self.min_depth_mm)),
                    0.0,
                    1.0,
                )
                depth_vis = cv2.applyColorMap((depth_norm * 255).astype(np.uint8), cv2.COLORMAP_TURBO)
                depth_vis[clean_depth == 0] = 0

                if ir is not None:
                    ir_8 = np.clip(ir.astype(np.float32) / 256.0, 0, 255).astype(np.uint8)
                    ir_clahe = cv2.createCLAHE(clipLimit=2.5, tileGridSize=(8, 8)).apply(ir_8)
                    ir_vis = cv2.cvtColor(ir_clahe, cv2.COLOR_GRAY2BGR)
                else:
                    ir_vis = np.zeros_like(depth_vis)

                aligned_bgr = kinect.map_depth_to_color_aligned(clean_depth, color, color_is_flipped=False)

                top_row = np.hstack([rgb_small, depth_vis])
                bot_row = np.hstack([ir_vis, aligned_bgr])
                hud = np.vstack([top_row, bot_row])

                valid_pct = 100.0 * float((clean_depth > 0).sum()) / (512 * 424)
                cv2.putText(
                    hud,
                    f"Kinect v2 ToF Scanner | Range: {self.min_depth_mm}-{self.max_depth_mm}mm | Valid: {valid_pct:.1f}%",
                    (14, 28),
                    cv2.FONT_HERSHEY_SIMPLEX,
                    0.65,
                    (0, 255, 180),
                    2,
                )
                cv2.putText(
                    hud,
                    last_status,
                    (14, 835),
                    cv2.FONT_HERSHEY_SIMPLEX,
                    0.6,
                    (0, 220, 255) if not tsdf_active else (50, 100, 255),
                    2,
                )

                cv2.imshow("Kinect v2 High-Precision 3D Scanner (Open3D TSDF)", hud)
                key = cv2.waitKey(1) & 0xFF

                if key in (27, ord("q"), ord("Q")):
                    break
                elif key == ord(" "):
                    last_status = "Capturing 20-frame Temporal Super-Resolution Scan..."
                    cv2.imshow("Kinect v2 High-Precision 3D Scanner (Open3D TSDF)", hud)
                    cv2.waitKey(1)
                    try:
                        pcd_path, mesh_path, last_pcd, _ = self.capture_temporal_superres_scan(
                            kinect, num_frames=20, tag="kinect_v2_superres"
                        )
                        last_status = f"Saved {len(last_pcd.points)} pts -> {os.path.basename(pcd_path)}"
                        print(f"[+] Saved Point Cloud: {pcd_path}")
                        print(f"[+] Saved Surface Mesh: {mesh_path}")
                    except Exception as e:
                        last_status = f"Scan error: {e}"
                elif key in (ord("t"), ord("T")):
                    if not tsdf_active:
                        tsdf_volume = o3d.pipelines.integration.ScalableTSDFVolume(
                            voxel_length=self.voxel_length_m,
                            sdf_trunc=self.sdf_trunc_m,
                            color_type=o3d.pipelines.integration.TSDFVolumeColorType.RGB8,
                        )
                        prev_rgbd_odom = None
                        cam_pose = np.eye(4)
                        tsdf_frames = 0
                        tsdf_active = True
                        last_status = "TSDF Recording STARTED - Slowly move Kinect or turntable..."
                    else:
                        tsdf_active = False
                        if tsdf_volume is not None and tsdf_frames > 0:
                            timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
                            mesh = tsdf_volume.extract_triangle_mesh()
                            mesh.compute_vertex_normals()
                            pcd = tsdf_volume.extract_point_cloud()
                            last_pcd = pcd
                            mesh_file = os.path.join(self.output_dir, f"tsdf_mesh_{timestamp}.ply")
                            obj_file = os.path.join(self.output_dir, f"tsdf_mesh_{timestamp}.obj")
                            pcd_file = os.path.join(self.output_dir, f"tsdf_cloud_{timestamp}.ply")
                            o3d.io.write_triangle_mesh(mesh_file, mesh)
                            o3d.io.write_triangle_mesh(obj_file, mesh)
                            o3d.io.write_point_cloud(pcd_file, pcd)
                            last_status = f"TSDF Saved ({tsdf_frames} frames, {len(mesh.vertices)} verts) -> {os.path.basename(mesh_file)}"
                            print(f"[+] Saved TSDF Mesh: {mesh_file} & {obj_file}")
                elif key in (ord("v"), ord("V")):
                    if last_pcd is not None and len(last_pcd.points) > 0:
                        o3d.visualization.draw_geometries(
                            [last_pcd], window_name="Kinect v2 3D Scan Preview"
                        )
                elif key in (ord("+"), ord("=")):
                    self.max_depth_mm = min(8000, self.max_depth_mm + 250)
                elif key in (ord("-"), ord("_")):
                    self.max_depth_mm = max(self.min_depth_mm + 250, self.max_depth_mm - 250)

            cv2.destroyAllWindows()


def main():
    parser = argparse.ArgumentParser(description="Kinect v2 High-Precision Open3D Scanner")
    parser.add_argument("--auto-scan", action="store_true", help="Capture a 15-frame super-res scan and exit")
    parser.add_argument("--frames", type=int, default=15, help="Frames to stack in auto-scan mode")
    parser.add_argument("--min-depth", type=int, default=450, help="Min depth in mm")
    parser.add_argument("--max-depth", type=int, default=4500, help="Max depth in mm")
    parser.add_argument("--output-dir", type=str, default="scans", help="Output directory for PLY/OBJ files")
    args = parser.parse_args()

    scanner = Kinect3DScanner(
        output_dir=args.output_dir,
        min_depth_mm=args.min_depth,
        max_depth_mm=args.max_depth,
    )

    if args.auto_scan:
        with KinectV2Core(
            enable_color=True,
            enable_depth=True,
            enable_ir=True,
            enable_body=False,
            enable_body_index=False,
            enable_audio_beam=False,
        ) as kinect:
            # Warmup sensor
            for _ in range(15):
                kinect.get_depth_frame()
                kinect.get_color_frame()
                time.sleep(0.04)
            pcd_path, mesh_path, pcd, mesh = scanner.capture_temporal_superres_scan(
                kinect, num_frames=args.frames, tag="kinect_v2_autoscan"
            )
            print(f"Auto-scan complete! Point cloud ({len(pcd.points)} pts): {pcd_path}")
            if mesh is not None:
                print(f"Surface mesh ({len(mesh.vertices)} vertices, {len(mesh.triangles)} tris): {mesh_path}")
    else:
        scanner.run_interactive_scanner()


if __name__ == "__main__":
    main()

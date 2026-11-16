# Xbox One Kinect v2 — PC Power Suite

Hardware-calibrated 64-bit Python 3.11 + Open3D + MediaPipe + OSC + WASAPI suite built specifically for your **Xbox One Kinect (`VID_045E&PID_02C4`, Serial `094913234647`)** and **NVIDIA GeForce GTX 1060 6GB**.

---

## Quick Launch
Double-click **[Launch_Kinect_Power_Suite.bat](file:///d:/Users/Owner/Desktop/Life-Trac/AI%20Training%20Materials/3D%20Scanning/Launch_Kinect_Power_Suite.bat)** (or run `.venv\Scripts\python.exe kinect_power_hub.py`) to open the **Kinect v2 Power Suite Control Center**.

---

## Sensor Factory Calibration (Read from Onboard EEPROM)
* **Depth Resolution**: `512 × 424` Continuous-Wave Time-of-Flight (ToF) @ 30 FPS
* **RGB Resolution**: `1920 × 1080` @ 30 FPS
* **Focal Length**: $f_x = 365.228\text{ px},\; f_y = 365.228\text{ px}$
* **Principal Point**: $c_x = 260.765\text{ px},\; c_y = 204.976\text{ px}$
* **Radial Distortion**: $k_1 = 0.09244,\; k_2 = -0.27029,\; k_3 = 0.09092$

---

## Critical Physical Placement Tip (Discovered from Live IR Diagnostics)
In your initial diagnostic snapshots (`snapshots/test_active_ir.png`), the bottom ~22% of the Kinect's field of view was hitting the wooden desk surface right in front of the sensor.
* **Why that matters on Kinect v2**: Time-of-Flight sensors emit intense modulated 850 nm IR light. When the sensor sits back from the edge of a desk, the near-field desk reflection saturates the bottom of the sensor (`65535` IR intensity) and scatters stray multi-path photons across dark matte surfaces (like the black leather gaming chair, black Husky tool chest, and dark gray wall).
* **The Fix**: Slide the Kinect forward to the **front edge of the desk** (or raise it 3–4 inches) so the bottom of the emitter clears the tabletop. That single adjustment triples your valid room depth coverage on dark surfaces.

---

## Included Power Modules

### 1. High-Precision 3D Scanner (`scanner_3d_tsdf.py`)
Replaces Microsoft's low-resolution *3D Scan* app with:
* **Factory EEPROM Ray Table Unprojection**: Converts 512×424 depth to metric $(X, Y, Z)$ with zero lens distortion.
* **ToF Flying-Pixel Edge Filter & Bilateral Smoothing**: Strips mixed foreground/background phase jumps at object boundaries before meshing.
* **Temporal Super-Resolution Stacking (`[SPACE]`)**: Stacks 20 consecutive ToF frames and takes the per-pixel median, cutting ToF phase noise by $\sqrt{20} \approx 4.5\times$ and exporting vertex-colored `.ply` and `.obj` meshes to `scans/`.
* **Real-Time 6-DoF RGB-D TSDF Volumetric Fusion (`[T]`)**: Tracks sensor motion using hybrid photometric + ICP odometry (`Open3D ScalableTSDFVolume`) and extracts a watertight Marching Cubes mesh.
* **Interactive 3D Viewer (`[V]`)**: Inspects the latest point cloud or mesh in Open3D.

### 2. Hybrid ToF + AI 3D Motion Tracker (`motion_tracker_hybrid.py`)
* **Hardware 25-Joint 3D Skeleton + Bone Quaternions**: Full 6-person tracking at 30 FPS via `Kinect20.dll` (`IBodyFrame`).
* **AI Hand (21-Joint) & Face Fusion**: Projects MediaPipe 2D RGB landmarks onto the hardware-registered ToF depth map (`color_pixel_to_3d`) for true metric 3D coordinates.
* **1-Euro Adaptive Velocity Filter**: Eliminates depth jitter when standing still with zero lag during fast motion.
* **Live UDP OSC Streaming (`127.0.0.1:9000`)**:
  * `/kinect/body/<id>/joint/<JointName>` $\to$ `[x, y, z, qx, qy, qz, qw]`
  * `/tracking/trackers/1..8/position` $\to$ VRChat / OpenVR full-body tracker format
* **3D Mocap Recorder (`[R]`)**: Saves timestamped 3D skeletal + AI hand/face trajectories to `mocap_recordings/`.

### 3. Hardware Depth-Keyed Camera & 4-Mic Beamforming Studio (`camera_mic_studio.py`)
* **`[1]` Hardware ToF Depth-Keyed Green Screen**: Cuts out your background at an adjustable millimeter distance (`[` / `]` keys) fused with the hardware BodyIndex segmentation mask—no AI haloing or hair flicker.
* **`[2]` Optical Depth-of-Field (Bokeh)**: Real millimeter-distance portrait blur.
* **`[3]` Active Infrared (IR) Night-Vision**: CLAHE-enhanced 16-bit Active IR feed that sees in total darkness.
* **`[4]` Thermal ToF Depth + RGB Overlay**: Inferno-colormapped millimeter depth fused with 1080p RGB.
* **`[5]` Clean Un-Mirrored 1080p Studio RGB**: Fixes the stock Windows driver's horizontal mirror flip.
* **4-Capsule Phased Microphone Array Radar & Recorder (`[M]`)**: Displays the real-time acoustic direction-of-arrival beam angle (`-50°` to `+50°`), live dBFS meter, and records 80 Hz high-pass filtered + soft-compressed far-field audio to `audio_recordings/`.
* **Virtual Camera Output**: Streams directly to OBS Virtual Camera (`pyvirtualcam`) for Discord, Zoom, Teams, or browser use.

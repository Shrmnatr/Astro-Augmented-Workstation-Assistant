# -*- coding: utf-8 -*-
"""
workstation/ui/onboarding.py
Clean 3-step first-run Setup Wizard for everyday users (no Kinect required!).
Steps:
  1. Auto-detect Camera & Microphone
  2. Pick Starting Profile (Video Call / Gesture Control / Full-Screen HUD / 3D Studio)
  3. Optional Astro AI Service connection
"""

from typing import List

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from workstation.core.profiles import BUILTIN_PROFILES


class OnboardingDialog(QDialog):
    """Commercial-grade 3-step first-run setup dialog."""

    def __init__(self, camera_labels: List[str], mic_labels: List[str], cfg: dict, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Welcome to Augmented Workstation")
        self.setMinimumSize(580, 440)
        self.setModal(True)
        self.cfg = dict(cfg)
        self._selected_profile = cfg.get("active_profile", "desk_gesture")

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 20)
        layout.setSpacing(14)

        self.step_lbl = QLabel("STEP 1 OF 3  •  HARDWARE CHECK")
        self.step_lbl.setObjectName("SectionTitle")
        layout.addWidget(self.step_lbl)

        self.title_lbl = QLabel("Let's set up your camera & microphone")
        self.title_lbl.setObjectName("PageTitle")
        layout.addWidget(self.title_lbl)

        self.stack = QStackedWidget()
        layout.addWidget(self.stack, 1)

        # Page 1: Camera & Mic
        p1 = QFrame()
        p1.setObjectName("Card")
        p1_l = QVBoxLayout(p1)
        p1_l.setContentsMargins(20, 18, 20, 18)
        p1_l.setSpacing(12)
        intro = QLabel(
            "Augmented Workstation works out of the box with any standard USB webcam and mic.\n"
            "Xbox Kinect v2 and Intel RealSense automatically unlock 3D Scanning & Mocap."
        )
        intro.setObjectName("Muted")
        intro.setWordWrap(True)
        p1_l.addWidget(intro)

        p1_l.addWidget(QLabel("Camera Source"))
        self.cam_combo = QComboBox()
        self.cam_combo.addItems(camera_labels or ["No cameras found (plug in a webcam)"])
        p1_l.addWidget(self.cam_combo)

        p1_l.addWidget(QLabel("Microphone Input"))
        self.mic_combo = QComboBox()
        self.mic_combo.addItems(mic_labels or ["System Default Microphone"])
        p1_l.addWidget(self.mic_combo)
        p1_l.addStretch()
        self.stack.addWidget(p1)

        # Page 2: Choose Profile
        p2 = QFrame()
        p2.setObjectName("Card")
        p2_l = QVBoxLayout(p2)
        p2_l.setContentsMargins(20, 18, 20, 18)
        p2_l.setSpacing(10)
        self._profile_btns = {}
        for key, info in BUILTIN_PROFILES.items():
            b = QPushButton(f"{info['label']}  —  {info['description']}")
            b.setCheckable(True)
            b.setChecked(key == self._selected_profile)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setStyleSheet(
                "QPushButton { text-align: left; padding: 12px 14px; border-radius: 10px; }"
                "QPushButton:checked { background: rgba(77,141,255,0.20); border: 1px solid #4D8DFF; color: #FFFFFF; }"
            )
            b.clicked.connect(lambda _c=False, k=key: self._pick_profile(k))
            self._profile_btns[key] = b
            p2_l.addWidget(b)
        p2_l.addStretch()
        self.stack.addWidget(p2)

        # Page 3: Optional Astro AI Link
        p3 = QFrame()
        p3.setObjectName("Card")
        p3_l = QVBoxLayout(p3)
        p3_l.setContentsMargins(20, 18, 20, 18)
        p3_l.setSpacing(12)
        note = QLabel(
            "Astro AI is now designed to run as its own standalone assistant so all your apps can share it.\n"
            "You can leave the default local address below or disable it and use built-in offline voice commands only."
        )
        note.setObjectName("Muted")
        note.setWordWrap(True)
        p3_l.addWidget(note)

        p3_l.addWidget(QLabel("Astro AI Service URL"))
        self.astro_url_edit = QLineEdit(self.cfg.get("astro_service_url", "http://127.0.0.1:8765"))
        p3_l.addWidget(self.astro_url_edit)

        priv = QLabel(
            "Privacy: Camera frames and microphone audio stay 100% local on your PC.\n"
            "Nothing is uploaded unless you explicitly use an AI assistant feature."
        )
        priv.setObjectName("BadgeOk")
        priv.setWordWrap(True)
        p3_l.addWidget(priv)
        p3_l.addStretch()
        self.stack.addWidget(p3)

        # Footer buttons
        btn_row = QHBoxLayout()
        self.skip_btn = QPushButton("Skip")
        self.skip_btn.clicked.connect(self._finish)
        btn_row.addWidget(self.skip_btn)
        btn_row.addStretch()

        self.back_btn = QPushButton("Back")
        self.back_btn.setVisible(False)
        self.back_btn.clicked.connect(self._go_back)
        btn_row.addWidget(self.back_btn)

        self.next_btn = QPushButton("Next")
        self.next_btn.setObjectName("PrimaryBtn")
        self.next_btn.clicked.connect(self._go_next)
        btn_row.addWidget(self.next_btn)
        layout.addLayout(btn_row)

    def _pick_profile(self, key: str):
        self._selected_profile = key
        for k, b in self._profile_btns.items():
            b.setChecked(k == key)

    def _sync_header(self):
        idx = self.stack.currentIndex()
        headers = [
            ("STEP 1 OF 3  •  HARDWARE CHECK", "Let's set up your camera & microphone"),
            ("STEP 2 OF 3  •  WORKFLOW PROFILE", "How will you use Augmented Workstation?"),
            ("STEP 3 OF 3  •  ASTRO AI BRIDGE", "Connect your AI assistant (optional)"),
        ]
        self.step_lbl.setText(headers[idx][0])
        self.title_lbl.setText(headers[idx][1])
        self.back_btn.setVisible(idx > 0)
        self.next_btn.setText("Finish Setup" if idx == 2 else "Next")

    def _go_back(self):
        self.stack.setCurrentIndex(max(0, self.stack.currentIndex() - 1))
        self._sync_header()

    def _go_next(self):
        if self.stack.currentIndex() < 2:
            self.stack.setCurrentIndex(self.stack.currentIndex() + 1)
            self._sync_header()
        else:
            self._finish()

    def _finish(self):
        self.cfg["active_profile"] = self._selected_profile
        self.cfg["astro_service_url"] = self.astro_url_edit.text().strip() or "http://127.0.0.1:8765"
        self.cfg["onboarding_completed"] = True
        self.accept()

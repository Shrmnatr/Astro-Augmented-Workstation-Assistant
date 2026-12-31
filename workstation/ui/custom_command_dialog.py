# -*- coding: utf-8 -*-
"""
workstation/ui/custom_command_dialog.py
Dialog for creating custom user-defined Hand Gesture or Voice commands,
either Global or scoped to a specific software profile (e.g., SolidWorks,
Chrome, VS Code, Blender).
"""

from typing import List

from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
)

GESTURE_TRIGGERS = [
    "THUMBS_UP",
    "THUMBS_DOWN",
    "PEACE",
    "OK",
    "FIST",
    "OPEN",
    "THREE",
    "FOUR",
    "ROCK",
    "SHAKA",
    "POINT_UP",
    "INDEX_MIDDLE",
]


class CustomCommandDialog(QDialog):
    """Create a custom Global or software-specific Gesture or Voice command."""

    def __init__(self, profiles: List[str], default_kind: str = "voice", default_profile: str = "Global", parent=None):
        super().__init__(parent)
        self.setWindowTitle("Create Custom Hand or Voice Command")
        self.setMinimumWidth(460)
        self.setModal(True)
        self.result_data = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 16)
        layout.setSpacing(10)

        hdr = QLabel("CREATE CUSTOM COMMAND")
        hdr.setObjectName("SectionTitle")
        layout.addWidget(hdr)

        sub = QLabel("Add a new hand gesture or spoken control word for Global use or a specific program.")
        sub.setObjectName("Muted")
        sub.setWordWrap(True)
        layout.addWidget(sub)

        form = QFormLayout()
        form.setSpacing(8)

        self.prof_combo = QComboBox()
        prof_list = list(profiles) if profiles else ["Global"]
        if "Global" not in prof_list:
            prof_list.insert(0, "Global")
        self.prof_combo.addItems(prof_list)
        if default_profile in prof_list:
            self.prof_combo.setCurrentText(default_profile)
        form.addRow("Target Software:", self.prof_combo)

        self.kind_combo = QComboBox()
        self.kind_combo.addItem("Voice Command", "voice")
        self.kind_combo.addItem("Gesture Command", "gesture")
        self.kind_combo.setCurrentIndex(1 if default_kind == "gesture" else 0)
        self.kind_combo.currentIndexChanged.connect(self._sync_trigger_ui)
        form.addRow("Command Type:", self.kind_combo)

        self.phrase_edit = QLineEdit()
        self.phrase_edit.setPlaceholderText('e.g. "save model" or "center view"')
        form.addRow("Voice Phrase:", self.phrase_edit)

        self.gesture_combo = QComboBox()
        self.gesture_combo.addItems(GESTURE_TRIGGERS)
        form.addRow("Hand Gesture:", self.gesture_combo)

        self.label_edit = QLineEdit()
        self.label_edit.setPlaceholderText("Friendly name shown on toast (optional)")
        form.addRow("Display Label:", self.label_edit)

        self.keys_edit = QLineEdit()
        self.keys_edit.setPlaceholderText("e.g. ctrl+s, alt+tab, space")
        form.addRow("Keyboard Shortcut:", self.keys_edit)

        self.type_edit = QLineEdit()
        self.type_edit.setPlaceholderText("Optional text to type out")
        form.addRow("Type Text:", self.type_edit)

        self.open_edit = QLineEdit()
        self.open_edit.setPlaceholderText("Optional app path or URL (e.g. https://...)")
        form.addRow("Open App / URL:", self.open_edit)

        layout.addLayout(form)
        self._sync_trigger_ui()

        btns = QHBoxLayout()
        btns.addStretch()
        cancel_b = QPushButton("Cancel")
        cancel_b.clicked.connect(self.reject)
        btns.addWidget(cancel_b)
        save_b = QPushButton("Save Command")
        save_b.setObjectName("PrimaryBtn")
        save_b.clicked.connect(self._on_save)
        btns.addWidget(save_b)
        layout.addLayout(btns)

    def _sync_trigger_ui(self):
        is_gesture = self.kind_combo.currentData() == "gesture"
        self.gesture_combo.setEnabled(is_gesture)
        self.phrase_edit.setEnabled(not is_gesture)

    def _on_save(self):
        kind = self.kind_combo.currentData()
        trigger = self.gesture_combo.currentText() if kind == "gesture" else self.phrase_edit.text().strip()
        if not trigger:
            QMessageBox.warning(self, "Missing Trigger", "Please enter a spoken voice phrase.")
            return
        keys = self.keys_edit.text().strip()
        txt = self.type_edit.text()
        opn = self.open_edit.text().strip()
        if not (keys or txt or opn):
            QMessageBox.warning(self, "Missing Action", "Enter at least a Keyboard Shortcut, Text to Type, or App/URL to Open.")
            return

        self.result_data = {
            "profile_name": self.prof_combo.currentText(),
            "cmd_kind": kind,
            "trigger": trigger,
            "label": self.label_edit.text().strip() or trigger,
            "keys_str": keys,
            "type_text": txt,
            "open_target": opn,
        }
        self.accept()


class ManageCommandsDialog(QDialog):
    """View/Delete existing custom commands and add new software profiles."""

    def __init__(self, hm_engine, parent=None):
        super().__init__(parent)
        self.hm_engine = hm_engine
        self.changed = False
        self.setWindowTitle("Manage Custom Commands & Software Profiles")
        self.setMinimumSize(540, 440)
        self.setModal(True)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(10)

        hdr = QLabel("MANAGE SOFTWARE PROFILES & CUSTOM COMMANDS")
        hdr.setObjectName("SectionTitle")
        layout.addWidget(hdr)

        # Add new software profile row
        add_row = QHBoxLayout()
        self.prof_name_edit = QLineEdit()
        self.prof_name_edit.setPlaceholderText("New Software Name (e.g. AutoCAD, Fusion 360)")
        add_row.addWidget(self.prof_name_edit, 1)
        self.prof_match_edit = QLineEdit()
        self.prof_match_edit.setPlaceholderText("Window/EXE match (e.g. acad.exe)")
        add_row.addWidget(self.prof_match_edit, 1)
        add_prof_btn = QPushButton("+ Add App")
        add_prof_btn.setObjectName("PrimaryBtn")
        add_prof_btn.clicked.connect(self._add_profile)
        add_row.addWidget(add_prof_btn)
        layout.addLayout(add_row)

        # Profile selector
        prow = QHBoxLayout()
        prow.addWidget(QLabel("Viewing Profile:"))
        self.prof_combo = QComboBox()
        self.prof_combo.currentTextChanged.connect(self._refresh_list)
        prow.addWidget(self.prof_combo, 1)
        layout.addLayout(prow)

        self.cmd_list = QListWidget()
        self.cmd_list.setStyleSheet("background: #0B0C0E; border: 1px solid #2B2F36; border-radius: 4px; padding: 4px;")
        layout.addWidget(self.cmd_list, 1)

        br = QHBoxLayout()
        del_btn = QPushButton("Delete Selected Command")
        del_btn.clicked.connect(self._delete_selected)
        br.addWidget(del_btn)
        br.addStretch()
        close_btn = QPushButton("Done")
        close_btn.setObjectName("PrimaryBtn")
        close_btn.clicked.connect(self.accept)
        br.addWidget(close_btn)
        layout.addLayout(br)

        self._reload_profiles()

    def _reload_profiles(self):
        self.prof_combo.blockSignals(True)
        self.prof_combo.clear()
        names = ["Global"]
        if self.hm_engine is not None:
            for p in self.hm_engine.get_profile_names():
                if p != "Global":
                    names.append(p)
        self.prof_combo.addItems(names)
        self.prof_combo.blockSignals(False)
        self._refresh_list(self.prof_combo.currentText())

    def _get_dicts(self, prof_name: str):
        if self.hm_engine is None:
            return {}, {}
        if prof_name == "Global":
            return self.hm_engine.settings.setdefault("global", {}), self.hm_engine.settings.setdefault("global_voice", {})
        for p in self.hm_engine.settings.get("profiles") or []:
            if isinstance(p, dict) and p.get("name") == prof_name:
                return p.setdefault("gestures", {}), p.setdefault("voice_commands", {})
        return {}, {}

    def _refresh_list(self, prof_name: str):
        self.cmd_list.clear()
        g_dict, v_dict = self._get_dicts(prof_name)
        for k, act in g_dict.items():
            lbl = act.get("label", str(act)) if isinstance(act, dict) else str(act)
            self.cmd_list.addItem(f"[GESTURE] {k}  →  {lbl}")
        for k, act in v_dict.items():
            lbl = act.get("label", str(act)) if isinstance(act, dict) else str(act)
            self.cmd_list.addItem(f'[VOICE] "{k}"  →  {lbl}')

    def _add_profile(self):
        name = self.prof_name_edit.text().strip()
        match = self.prof_match_edit.text().strip()
        if not name or not match or self.hm_engine is None:
            QMessageBox.warning(self, "Missing Info", "Enter both a Software Name and Window/EXE match.")
            return
        profs = self.hm_engine.settings.setdefault("profiles", [])
        if any(isinstance(p, dict) and p.get("name") == name for p in profs):
            QMessageBox.information(self, "Exists", f"Profile '{name}' already exists.")
            return
        profs.append({"name": name, "match": [match], "gestures": {}, "voice_commands": {}})
        self.hm_engine.save_settings()
        self.prof_name_edit.clear()
        self.prof_match_edit.clear()
        self.changed = True
        self._reload_profiles()
        self.prof_combo.setCurrentText(name)

    def _delete_selected(self):
        item = self.cmd_list.currentItem()
        if item is None or self.hm_engine is None:
            return
        txt = item.text()
        prof = self.prof_combo.currentText()
        g_dict, v_dict = self._get_dicts(prof)
        if txt.startswith("[GESTURE] "):
            key = txt.split("[GESTURE] ", 1)[1].split("  →  ", 1)[0].strip()
            g_dict.pop(key, None)
        elif txt.startswith('[VOICE] "'):
            key = txt.split('[VOICE] "', 1)[1].split('"  →  ', 1)[0].strip()
            v_dict.pop(key, None)
        self.hm_engine.save_settings()
        self.changed = True
        self._refresh_list(prof)

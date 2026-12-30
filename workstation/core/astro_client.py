# -*- coding: utf-8 -*-
"""
workstation/core/astro_client.py
Decoupled client bridge to the standalone Astro AI assistant service
(http://127.0.0.1:8765). When Astro runs as its own system-tray app, the
Augmented Workstation talks to it over local HTTP without bundling LLM or
ElevenLabs dependencies inside the workstation.

During migration, if no external Astro service is listening, falls back cleanly
to the local `astro_assistant` module when available (never required).
"""

import json
import threading
import urllib.error
import urllib.request
from typing import Any, Callable, Dict, List, Optional, Tuple


class AstroClient:
    """Thin client connecting Augmented Workstation to standalone Astro AI."""

    def __init__(self, base_url: str = "http://127.0.0.1:8765"):
        self.base_url = (base_url or "http://127.0.0.1:8765").rstrip("/")
        self.enabled: bool = True
        self._local_assistant = None
        self._local_responder = None
        self._remote_available: Optional[bool] = None

    def check_service(self, timeout: float = 0.6) -> bool:
        """Return True if the standalone Astro tray service is reachable."""
        if not self.enabled:
            self._remote_available = False
            return False
        try:
            req = urllib.request.Request(f"{self.base_url}/health", method="GET")
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                self._remote_available = resp.status == 200
                return self._remote_available
        except Exception:
            self._remote_available = False
            return False

    def status_label(self) -> str:
        if not self.enabled:
            return "Disconnected"
        if self._remote_available:
            return "Astro Service Online"
        if self._get_local_assistant() is not None:
            return "Embedded Bridge Ready"
        return "Standby (Optional)"

    def _get_local_assistant(self):
        if self._local_assistant is None:
            try:
                from astro_assistant import AstroAssistant

                self._local_assistant = AstroAssistant()
            except Exception:
                self._local_assistant = False
        return self._local_assistant or None

    def _get_local_responder(self):
        if self._local_responder is None:
            try:
                from voice_command_engine import AstroVoiceResponder

                self._local_responder = AstroVoiceResponder()
            except Exception:
                self._local_responder = False
        return self._local_responder or None

    def speak(self, text: str) -> None:
        """Ask Astro to speak via remote service or local voice responder."""
        if not self.enabled or not text.strip():
            return

        def _worker():
            if self._remote_available or self.check_service(timeout=0.35):
                try:
                    data = json.dumps({"text": text}).encode("utf-8")
                    req = urllib.request.Request(
                        f"{self.base_url}/speak",
                        data=data,
                        headers={"Content-Type": "application/json"},
                        method="POST",
                    )
                    urllib.request.urlopen(req, timeout=5).read()
                    return
                except Exception:
                    pass
            resp = self._get_local_responder()
            if resp is not None:
                resp.speak(text)

        threading.Thread(target=_worker, daemon=True).start()

    def play_sfx(self, category: str = "click") -> None:
        """Trigger a robot sound effect through Astro."""
        if not self.enabled:
            return

        def _worker():
            if self._remote_available:
                try:
                    data = json.dumps({"category": category}).encode("utf-8")
                    req = urllib.request.Request(
                        f"{self.base_url}/sfx",
                        data=data,
                        headers={"Content-Type": "application/json"},
                        method="POST",
                    )
                    urllib.request.urlopen(req, timeout=2).read()
                    return
                except Exception:
                    pass
            try:
                from astro_assistant import play_robot_sfx

                play_robot_sfx(category)
            except Exception:
                pass

        threading.Thread(target=_worker, daemon=True).start()

    def ask_async(
        self,
        prompt: str,
        callback: Callable[[str, List[Dict[str, Any]], Optional[str]], None],
        on_action: Optional[Callable[[Dict[str, Any]], None]] = None,
        include_screen: bool = False,
    ) -> None:
        """Send a conversational prompt to Astro without blocking the UI."""

        def _worker():
            try:
                img_b64 = None
                if include_screen:
                    try:
                        from astro_assistant import capture_screen_jpeg_b64

                        img_b64 = capture_screen_jpeg_b64()
                    except Exception:
                        pass

                if self.check_service(timeout=0.5):
                    payload = json.dumps({"prompt": prompt, "image_b64": img_b64}).encode("utf-8")
                    req = urllib.request.Request(
                        f"{self.base_url}/ask",
                        data=payload,
                        headers={"Content-Type": "application/json"},
                        method="POST",
                    )
                    with urllib.request.urlopen(req, timeout=35) as resp:
                        out = json.loads(resp.read().decode("utf-8"))
                    reply = str(out.get("reply", ""))
                    actions = list(out.get("actions", []))
                    if on_action is not None:
                        for act in actions:
                            try:
                                on_action(act)
                            except Exception:
                                pass
                    callback(reply, actions, None)
                    return

                local = self._get_local_assistant()
                if local is None:
                    callback("", [], "Astro AI service is not running. Start Astro or configure an API key.")
                    return
                reply, actions = local.ask(prompt, on_action=on_action, image_b64=img_b64)
                callback(reply, actions, None)
            except Exception as exc:
                callback("", [], str(exc))

        threading.Thread(target=_worker, daemon=True).start()

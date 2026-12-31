# -*- coding: utf-8 -*-
"""
astro_service/server.py
Standalone local HTTP IPC service for Astro AI (http://127.0.0.1:8765).
Allows Augmented Workstation, SolidWorks AI, Kraken Trader, and any other app
to share ONE Astro brain, ONE ElevenLabs voice, and ONE robot SFX engine.

Endpoints:
  GET  /health  -> {"status": "ok", "version": "2.0.0"}
  POST /speak   -> {"text": "..."}
  POST /sfx     -> {"category": "wake|open|close|click|happy|error"}
  POST /ask     -> {"prompt": "...", "image_b64": null} -> {"reply": "...", "actions": [...]}
"""

import json
import os
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

from astro_assistant import AstroAssistant, play_robot_sfx
from voice_command_engine import AstroVoiceResponder

HOST = "127.0.0.1"
PORT = 8765

_assistant = AstroAssistant()
_responder = AstroVoiceResponder()


class AstroRequestHandler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):  # noqa: A002
        return

    def _send_json(self, status: int, payload: dict):
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _read_json(self) -> dict:
        length = int(self.headers.get("Content-Length", 0))
        if length <= 0:
            return {}
        return json.loads(self.rfile.read(length).decode("utf-8"))

    def do_GET(self):  # noqa: N802
        if self.path.rstrip("/") == "/health":
            self._send_json(200, {"status": "ok", "service": "Astro AI", "version": "2.0.0"})
        else:
            self._send_json(404, {"error": "Not found"})

    def do_POST(self):  # noqa: N802
        try:
            data = self._read_json()
        except Exception as exc:
            self._send_json(400, {"error": f"Invalid JSON: {exc}"})
            return

        path = self.path.rstrip("/")
        if path == "/speak":
            text = str(data.get("text", "")).strip()
            if text:
                _responder.speak(text)
            self._send_json(200, {"ok": True})
        elif path == "/sfx":
            cat = str(data.get("category", "click")).strip()
            play_robot_sfx(cat)
            self._send_json(200, {"ok": True})
        elif path == "/ask":
            prompt = str(data.get("prompt", "")).strip()
            img_b64 = data.get("image_b64")
            try:
                reply, actions = _assistant.ask(prompt, image_b64=img_b64)
                self._send_json(200, {"reply": reply, "actions": actions})
            except Exception as exc:
                self._send_json(500, {"error": str(exc)})
        else:
            self._send_json(404, {"error": "Not found"})


def main():
    server = ThreadingHTTPServer((HOST, PORT), AstroRequestHandler)
    print(f"[Astro Service] Listening on http://{HOST}:{PORT}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()

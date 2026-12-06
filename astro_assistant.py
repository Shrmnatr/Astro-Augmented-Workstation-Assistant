# -*- coding: utf-8 -*-
"""
astro_assistant.py
Full-featured Digital Assistant Brain (Gemini & Grok) + ElevenLabs Neural Voice
(custom Voice ID & Instant Voice Cloning) for Astro.
"""

import json
import os
import re
import threading
import time
import urllib.error
import urllib.request
import uuid
from datetime import datetime
from typing import Any, Callable, Dict, List, Optional, Tuple

from app_paths import get_data_dir, get_writable_config_path

ASSISTANT_SETTINGS_PATH = get_writable_config_path("astro_assistant_settings.json")
NOTES_DIR = os.path.join(get_data_dir(), "notes")

DEFAULT_SYSTEM_PROMPT = (
    "You are Astro, an intelligent, upbeat, 3D-rendered AI Augmented Workstation Assistant "
    "built by Astraxis Labs. Keep spoken replies concise, natural, warm, and helpful (usually 1-3 sentences "
    "unless the user asks for detail).\n\n"
    "You can also execute real workstation & desktop actions by appending ONE or MORE lines in the exact format:\n"
    "[ACTION: {\"type\": \"...\", ...}]\n\n"
    "Supported action types:\n"
    "- open_url: {\"type\": \"open_url\", \"url\": \"https://...\"}\n"
    "- open_app: {\"type\": \"open_app\", \"target\": \"notepad|calc|chrome|solidworks|explorer|cmd|...\"}\n"
    "- save_note: {\"type\": \"save_note\", \"title\": \"...\", \"content\": \"...\"}\n"
    "- set_reminder: {\"type\": \"set_reminder\", \"seconds\": 60, \"message\": \"...\"}\n"
    "- ws_command: {\"type\": \"ws_command\", \"action\": \"hand_mouse_on|hand_mouse_off|take_snapshot|"
    "start_3d_scan|switch_tab_camera|switch_tab_hand|switch_tab_voice|switch_tab_3d|switch_tab_mocap\"}\n"
    "Only emit [ACTION: ...] when the user actually asks you to perform that action."
)

DEFAULT_SETTINGS: Dict[str, Any] = {
    "llm_provider": "gemini",
    "gemini_api_key": "",
    "gemini_model": "gemini-2.5-flash",
    "gemini_web_search": True,
    "grok_api_key": "",
    "grok_model": "grok-3-mini",
    "anthropic_api_key": "",
    "anthropic_model": "claude-sonnet-4-20250514",
    "custom_base_url": "http://localhost:11434/v1",
    "custom_api_key": "",
    "custom_model": "llama3.2",
    "elevenlabs_api_key": "",
    "elevenlabs_voice_id": "",
    "elevenlabs_voice_name": "",
    "elevenlabs_model_id": "eleven_turbo_v2_5",
    "elevenlabs_stability": 0.45,
    "elevenlabs_similarity": 0.80,
    "use_elevenlabs": True,
    "system_prompt": DEFAULT_SYSTEM_PROMPT,
}


def load_assistant_settings() -> Dict[str, Any]:
    cfg = dict(DEFAULT_SETTINGS)
    if os.path.exists(ASSISTANT_SETTINGS_PATH):
        try:
            with open(ASSISTANT_SETTINGS_PATH, "r", encoding="utf-8") as f:
                loaded = json.load(f)
            if isinstance(loaded, dict):
                cfg.update(loaded)
        except Exception:
            pass
    if not cfg.get("gemini_api_key"):
        cfg["gemini_api_key"] = os.environ.get("GEMINI_API_KEY", "")
    if not cfg.get("grok_api_key"):
        cfg["grok_api_key"] = os.environ.get("XAI_API_KEY", "")
    if not cfg.get("anthropic_api_key"):
        cfg["anthropic_api_key"] = os.environ.get("ANTHROPIC_API_KEY", "")
    if not cfg.get("custom_api_key"):
        cfg["custom_api_key"] = os.environ.get("OPENAI_API_KEY", "")
    if not cfg.get("elevenlabs_api_key"):
        cfg["elevenlabs_api_key"] = os.environ.get("ELEVENLABS_API_KEY", "")
    return cfg


def save_assistant_settings(cfg: Dict[str, Any]):
    try:
        os.makedirs(os.path.dirname(ASSISTANT_SETTINGS_PATH), exist_ok=True)
        with open(ASSISTANT_SETTINGS_PATH, "w", encoding="utf-8") as f:
            json.dump(cfg, f, indent=2)
    except Exception:
        pass


# ---------------------------------------------------------------------------
# ElevenLabs API Helpers (pure stdlib urllib, zero extra dependencies)
# ---------------------------------------------------------------------------

def list_elevenlabs_voices(api_key: str) -> List[Tuple[str, str, str]]:
    """Return list of (voice_id, name, category) from ElevenLabs account."""
    key = (api_key or "").strip()
    if not key:
        raise ValueError("ElevenLabs API key is required.")
    req = urllib.request.Request(
        "https://api.elevenlabs.io/v1/voices",
        headers={"xi-api-key": key, "Accept": "application/json"},
        method="GET",
    )
    with urllib.request.urlopen(req, timeout=15) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    out: List[Tuple[str, str, str]] = []
    for v in data.get("voices", []):
        vid = str(v.get("voice_id", ""))
        name = str(v.get("name", vid))
        cat = str(v.get("category", "custom"))
        if vid:
            out.append((vid, name, cat))
    return out


def clone_elevenlabs_voice(
    api_key: str,
    name: str,
    sample_paths: List[str],
    description: str = "Astro Workstation Assistant cloned voice",
) -> Tuple[str, str]:
    """
    Create an Instant Voice Clone on ElevenLabs from 1+ audio files (.wav/.mp3).
    Returns (voice_id, name).
    """
    key = (api_key or "").strip()
    if not key:
        raise ValueError("ElevenLabs API key is required.")
    if not sample_paths:
        raise ValueError("Please select at least one .wav or .mp3 voice sample.")

    boundary = f"----AstroBoundary{uuid.uuid4().hex}"
    body_parts: List[bytes] = []

    def add_field(field_name: str, value: str):
        body_parts.append(
            (
                f"--{boundary}\r\n"
                f'Content-Disposition: form-data; name="{field_name}"\r\n\r\n'
                f"{value}\r\n"
            ).encode("utf-8")
        )

    add_field("name", name.strip() or "Astro Voice")
    add_field("description", description)

    for path in sample_paths:
        fname = os.path.basename(path)
        ctype = "audio/wav" if fname.lower().endswith(".wav") else "audio/mpeg"
        with open(path, "rb") as f:
            raw = f.read()
        body_parts.append(
            (
                f"--{boundary}\r\n"
                f'Content-Disposition: form-data; name="files"; filename="{fname}"\r\n'
                f"Content-Type: {ctype}\r\n\r\n"
            ).encode("utf-8")
            + raw
            + b"\r\n"
        )

    body_parts.append(f"--{boundary}--\r\n".encode("utf-8"))
    payload = b"".join(body_parts)

    req = urllib.request.Request(
        "https://api.elevenlabs.io/v1/voices/add",
        data=payload,
        headers={
            "xi-api-key": key,
            "Content-Type": f"multipart/form-data; boundary={boundary}",
            "Accept": "application/json",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=45) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    vid = str(data.get("voice_id", ""))
    if not vid:
        raise RuntimeError(f"Unexpected ElevenLabs response: {data}")
    return vid, (name.strip() or "Astro Voice")


def synthesize_elevenlabs_pcm24k(
    api_key: str,
    voice_id: str,
    text: str,
    model_id: str = "eleven_turbo_v2_5",
    stability: float = 0.45,
    similarity_boost: float = 0.80,
) -> bytes:
    """Synthesize speech as raw 16-bit signed PCM @ 24000 Hz (no mp3/ffmpeg needed)."""
    key = (api_key or "").strip()
    vid = (voice_id or "").strip()
    if not key or not vid:
        raise ValueError("ElevenLabs API key and Voice ID are required.")

    url = f"https://api.elevenlabs.io/v1/text-to-speech/{vid}?output_format=pcm_24000"
    payload = json.dumps(
        {
            "text": text,
            "model_id": model_id or "eleven_turbo_v2_5",
            "voice_settings": {
                "stability": float(stability),
                "similarity_boost": float(similarity_boost),
            },
        }
    ).encode("utf-8")

    req = urllib.request.Request(
        url,
        data=payload,
        headers={
            "xi-api-key": key,
            "Content-Type": "application/json",
            "Accept": "audio/pcm",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=25) as resp:
        return resp.read()


# ---------------------------------------------------------------------------
# Digital Assistant Brain (Gemini & Grok with Action Execution)
# ---------------------------------------------------------------------------

_ACTION_RE = re.compile(r"\[ACTION:\s*(\{.*?\})\s*\]", re.IGNORECASE | re.DOTALL)


class AstroAssistant:
    """
    Multi-turn conversational AI assistant powered by Google Gemini or xAI Grok,
    capable of executing desktop/workstation actions and saving notes/reminders.
    """

    def __init__(self, settings: Optional[Dict[str, Any]] = None):
        self.settings: Dict[str, Any] = settings if settings is not None else load_assistant_settings()
        self.history: List[Dict[str, str]] = []  # {"role": "user"|"assistant", "text": "..."}
        self._lock = threading.Lock()

    def reload_settings(self):
        with self._lock:
            self.settings = load_assistant_settings()

    def clear_history(self):
        with self._lock:
            self.history.clear()

    def _call_gemini(self, messages: List[Dict[str, str]]) -> str:
        key = (self.settings.get("gemini_api_key") or "").strip()
        if not key:
            raise ValueError("Gemini API key is not configured. Open Astro Settings to add it.")
        model = (self.settings.get("gemini_model") or "gemini-2.5-flash").strip()
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={key}"

        contents = []
        for m in messages:
            role = "user" if m["role"] == "user" else "model"
            contents.append({"role": role, "parts": [{"text": m["text"]}]})

        body: Dict[str, Any] = {
            "system_instruction": {
                "parts": [{"text": self.settings.get("system_prompt") or DEFAULT_SYSTEM_PROMPT}]
            },
            "contents": contents,
            "generationConfig": {"temperature": 0.7, "maxOutputTokens": 600},
        }
        if self.settings.get("gemini_web_search", True):
            body["tools"] = [{"google_search": {}}]
        payload = json.dumps(body).encode("utf-8")

        req = urllib.request.Request(
            url,
            data=payload,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                data = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            detail = e.read().decode("utf-8", errors="ignore")
            raise RuntimeError(f"Gemini API error ({e.code}): {detail[:260]}")

        candidates = data.get("candidates") or []
        if not candidates:
            raise RuntimeError(f"Gemini returned no candidates: {data}")
        parts = candidates[0].get("content", {}).get("parts", [])
        return "".join(str(p.get("text", "")) for p in parts).strip()

    def _call_grok(self, messages: List[Dict[str, str]]) -> str:
        key = (self.settings.get("grok_api_key") or "").strip()
        if not key:
            raise ValueError("Grok (xAI) API key is not configured. Open Astro Settings to add it.")
        model = (self.settings.get("grok_model") or "grok-3-mini").strip()

        api_msgs = [{"role": "system", "content": self.settings.get("system_prompt") or DEFAULT_SYSTEM_PROMPT}]
        for m in messages:
            api_msgs.append({"role": m["role"], "content": m["text"]})

        payload = json.dumps(
            {
                "model": model,
                "messages": api_msgs,
                "temperature": 0.7,
                "max_tokens": 600,
            }
        ).encode("utf-8")

        req = urllib.request.Request(
            "https://api.x.ai/v1/chat/completions",
            data=payload,
            headers={
                "Authorization": f"Bearer {key}",
                "Content-Type": "application/json",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                data = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            detail = e.read().decode("utf-8", errors="ignore")
            raise RuntimeError(f"Grok API error ({e.code}): {detail[:260]}")

        choices = data.get("choices") or []
        if not choices:
            raise RuntimeError(f"Grok returned no choices: {data}")
        return str(choices[0].get("message", {}).get("content", "")).strip()

    def _call_openai_compat(self, messages: List[Dict[str, str]]) -> str:
        base_url = (self.settings.get("custom_base_url") or "https://api.openai.com/v1").strip().rstrip("/")
        key = (self.settings.get("custom_api_key") or "").strip()
        model = (self.settings.get("custom_model") or "gpt-4o-mini").strip()

        api_msgs = [{"role": "system", "content": self.settings.get("system_prompt") or DEFAULT_SYSTEM_PROMPT}]
        for m in messages:
            api_msgs.append({"role": m["role"], "content": m["text"]})

        payload = json.dumps(
            {
                "model": model,
                "messages": api_msgs,
                "temperature": 0.7,
                "max_tokens": 600,
            }
        ).encode("utf-8")
        headers = {"Content-Type": "application/json"}
        if key:
            headers["Authorization"] = f"Bearer {key}"

        req = urllib.request.Request(f"{base_url}/chat/completions", data=payload, headers=headers, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=45) as resp:
                data = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            detail = e.read().decode("utf-8", errors="ignore")
            raise RuntimeError(f"API error ({e.code}): {detail[:260]}")

        choices = data.get("choices") or []
        if not choices:
            raise RuntimeError(f"Provider returned no choices: {data}")
        return str(choices[0].get("message", {}).get("content", "")).strip()

    def _call_anthropic(self, messages: List[Dict[str, str]]) -> str:
        key = (self.settings.get("anthropic_api_key") or "").strip()
        if not key:
            raise ValueError("Anthropic API key is not configured. Open Astro Settings to add it.")
        model = (self.settings.get("anthropic_model") or "claude-sonnet-4-20250514").strip()

        payload = json.dumps(
            {
                "model": model,
                "max_tokens": 600,
                "system": self.settings.get("system_prompt") or DEFAULT_SYSTEM_PROMPT,
                "messages": [{"role": m["role"], "content": m["text"]} for m in messages],
            }
        ).encode("utf-8")

        req = urllib.request.Request(
            "https://api.anthropic.com/v1/messages",
            data=payload,
            headers={
                "x-api-key": key,
                "anthropic-version": "2023-06-01",
                "Content-Type": "application/json",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                data = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            detail = e.read().decode("utf-8", errors="ignore")
            raise RuntimeError(f"Claude API error ({e.code}): {detail[:260]}")

        parts = data.get("content") or []
        return "".join(str(p.get("text", "")) for p in parts if p.get("type") == "text").strip()

    def ask(
        self,
        user_text: str,
        on_action: Optional[Callable[[Dict[str, Any]], None]] = None,
    ) -> Tuple[str, List[Dict[str, Any]]]:
        """
        Send user_text to the configured LLM (Gemini or Grok), parse & execute any
        [ACTION: ...] directives, and return (clean_spoken_reply, executed_actions).
        """
        prompt = (user_text or "").strip()
        if not prompt:
            return "", []

        with self._lock:
            self.history.append({"role": "user", "text": prompt})
            recent = list(self.history[-16:])
            provider = (self.settings.get("llm_provider") or "gemini").strip().lower()

        if provider == "grok":
            raw_reply = self._call_grok(recent)
        elif provider == "anthropic":
            raw_reply = self._call_anthropic(recent)
        elif provider == "openai_compat":
            raw_reply = self._call_openai_compat(recent)
        else:
            raw_reply = self._call_gemini(recent)

        actions: List[Dict[str, Any]] = []
        for match in _ACTION_RE.finditer(raw_reply):
            try:
                act = json.loads(match.group(1))
                if isinstance(act, dict):
                    actions.append(act)
            except Exception:
                pass

        clean_reply = _ACTION_RE.sub("", raw_reply).strip()
        if not clean_reply and actions:
            clean_reply = "Done!"

        with self._lock:
            self.history.append({"role": "assistant", "text": clean_reply})

        for act in actions:
            if act.get("type") == "save_note":
                try:
                    os.makedirs(NOTES_DIR, exist_ok=True)
                    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
                    safe_title = re.sub(r"[^a-zA-Z0-9_-]+", "_", str(act.get("title", "note"))).strip("_") or "note"
                    note_path = os.path.join(NOTES_DIR, f"{ts}_{safe_title}.md")
                    with open(note_path, "w", encoding="utf-8") as f:
                        f.write(f"# {act.get('title', 'Astro Note')}\n\n{act.get('content', '')}\n")
                except Exception:
                    pass
            if on_action is not None:
                try:
                    on_action(act)
                except Exception:
                    pass

        return clean_reply, actions

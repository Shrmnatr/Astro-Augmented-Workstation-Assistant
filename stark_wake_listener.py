# -*- coding: utf-8 -*-
"""
stark_wake_listener.py
Ultra-low-power background wake-word daemon for Stark Control Software.
Runs headlessly (pythonw.exe) on the desktop/startup, pauses automatically while
Stark Control Software is already open, and launches it when you speak a wake phrase.
"""

import ctypes
import json
import os
import queue
import subprocess
import time
import winsound
from typing import List, Optional

import numpy as np
import sounddevice as sd
import vosk

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
MODEL_DIR = os.path.join(BASE_DIR, "models", "vosk-model-small-en-us-0.15")
PRESET_PATH = os.path.join(BASE_DIR, "camera_mic_preset.json")
LAUNCHER_BAT = os.path.join(BASE_DIR, "Launch_Kinect_Power_Suite.bat")
LOG_PATH = os.path.join(BASE_DIR, "wake_listener.log")


def _log(msg: str):
    try:
        if os.path.exists(LOG_PATH) and os.path.getsize(LOG_PATH) > 200_000:
            with open(LOG_PATH, "w", encoding="utf-8") as f:
                f.write(f"[{time.strftime('%H:%M:%S')}] Log rotated\n")
        with open(LOG_PATH, "a", encoding="utf-8") as f:
            f.write(f"[{time.strftime('%H:%M:%S')}] {msg}\n")
    except Exception:
        pass


def _refresh_audio_devices():
    """Re-initializes PortAudio so mics reconnected after Windows sleep/wake are detected."""
    try:
        sd._terminate()
        sd._initialize()
    except Exception:
        pass


def _acquire_single_instance_mutex() -> bool:
    kernel32 = ctypes.windll.kernel32
    handle = kernel32.CreateMutexW(None, False, "Local\\StarkControlWakeListenerMutex")
    if not handle:
        return True
    # ERROR_ALREADY_EXISTS == 183
    return kernel32.GetLastError() != 183


def _is_stark_gui_running() -> bool:
    """Fast Win32 check: returns True if a Stark Control Software window is open."""
    found = False
    EnumWindows = ctypes.windll.user32.EnumWindows
    EnumWindowsProc = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
    GetWindowTextW = ctypes.windll.user32.GetWindowTextW
    GetWindowTextLengthW = ctypes.windll.user32.GetWindowTextLengthW

    def cb(hwnd, _lparam):
        nonlocal found
        n = GetWindowTextLengthW(hwnd)
        if n > 0:
            buf = ctypes.create_unicode_buffer(n + 1)
            GetWindowTextW(hwnd, buf, n + 1)
            t = buf.value
            if "Astro — Augmented Workstation" in t or "Astro Micro HUD" in t or "Stark Control Software" in t:
                found = True
                return False
        return True

    EnumWindows(EnumWindowsProc(cb), 0)
    return found


def _load_wake_config():
    wake_word = "astro"
    mic_source = ""
    if os.path.exists(PRESET_PATH):
        try:
            with open(PRESET_PATH, "r", encoding="utf-8") as f:
                d = json.load(f)
            choice = str(d.get("voice_wake_choice", "astro")).strip().lower()
            custom = str(d.get("voice_custom_wake", "")).strip().lower()
            if choice == "custom" and custom:
                wake_word = custom
            elif choice:
                wake_word = choice
            mic_source = str(d.get("mic_source", ""))
        except Exception:
            pass
    return wake_word, mic_source


def _pick_mic_index(preferred_source: str) -> Optional[int]:
    skip_words = ("steam streaming", "stereo mix", "sound mapper", "primary sound capture")
    try:
        devs = sd.query_devices()
        if preferred_source.startswith("[") and "]" in preferred_source:
            idx = int(preferred_source[1 : preferred_source.index("]")])
            if 0 <= idx < len(devs) and devs[idx].get("max_input_channels", 0) > 0:
                return idx
        for idx, dev in enumerate(devs):
            name = str(dev.get("name", ""))
            if dev.get("max_input_channels", 0) > 0 and ("Xbox NUI" in name or "Kinect" in name):
                return idx
        def_in = sd.default.device[0] if isinstance(sd.default.device, (list, tuple)) else sd.default.device
        if def_in is not None and 0 <= int(def_in) < len(devs) and devs[int(def_in)].get("max_input_channels", 0) > 0:
            dname = str(devs[int(def_in)].get("name", "")).lower()
            if not any(sw in dname for sw in skip_words):
                return int(def_in)
        for idx, dev in enumerate(devs):
            if dev.get("max_input_channels", 0) > 0:
                dname = str(dev.get("name", "")).lower()
                if not any(sw in dname for sw in skip_words):
                    return idx
        for idx, dev in enumerate(devs):
            if dev.get("max_input_channels", 0) > 0:
                return idx
    except Exception:
        pass
    return None


def _build_phrases(model: vosk.Model, wake_word: str) -> List[str]:
    candidates = [
        f"hey {wake_word}",
        f"{wake_word} wake up",
        f"wake up {wake_word}",
    ]
    valid = ["[unk]"]
    for p in candidates:
        words = p.split()
        if all(model.vosk_model_find_word(w) != -1 for w in words):
            valid.append(p)
    return sorted(set(valid))


def _speak_wake_ack():
    wav_path = ""
    voice_name = ""
    enabled = True
    if os.path.exists(PRESET_PATH):
        try:
            with open(PRESET_PATH, "r", encoding="utf-8") as f:
                d = json.load(f)
            enabled = bool(d.get("voice_reply", True))
            wav_path = str(d.get("voice_custom_wav", "")).strip()
            voice_name = str(d.get("voice_tts_name", "")).strip()
        except Exception:
            pass
    if not enabled:
        return
    if wav_path and os.path.exists(wav_path):
        try:
            winsound.PlaySound(wav_path, winsound.SND_FILENAME | winsound.SND_ASYNC)
            return
        except Exception:
            pass
    def _tts():
        try:
            import pyttsx3
            eng = pyttsx3.init()
            if voice_name:
                for v in eng.getProperty("voices"):
                    if str(v.name) == voice_name:
                        eng.setProperty("voice", v.id)
                        break
            eng.setProperty("rate", 190)
            eng.say("Astro online")
            eng.runAndWait()
        except Exception:
            pass
    import threading
    threading.Thread(target=_tts, daemon=True).start()


def _launch_stark_software():
    try:
        winsound.Beep(880, 60)
        winsound.Beep(1320, 90)
    except Exception:
        pass
    _speak_wake_ack()
    try:
        res = subprocess.run(
            ["schtasks", "/run", "/tn", "KinectStudioGUI_Launcher"],
            capture_output=True,
            creationflags=subprocess.CREATE_NO_WINDOW,
            timeout=5,
        )
        if res.returncode == 0:
            return
    except Exception:
        pass
    if os.path.exists(LAUNCHER_BAT):
        subprocess.Popen(
            ["cmd.exe", "/c", LAUNCHER_BAT],
            cwd=BASE_DIR,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )


def main():
    if not _acquire_single_instance_mutex():
        return
    if not os.path.exists(MODEL_DIR):
        return

    try:
        with open(LOG_PATH, "w", encoding="utf-8") as f:
            f.write(f"[{time.strftime('%H:%M:%S')}] StarkWakeListener starting\n")
    except Exception:
        pass

    vosk.SetLogLevel(-1)
    model = vosk.Model(MODEL_DIR)

    while True:
        # Pause mic & CPU completely while Stark Control Software is already open
        if _is_stark_gui_running():
            time.sleep(2.0)
            continue

        wake_word, mic_pref = _load_wake_config()
        phrases = _build_phrases(model, wake_word)
        rec = vosk.KaldiRecognizer(model, 16000, json.dumps(phrases))
        rec.SetWords(True)

        mic_idx = _pick_mic_index(mic_pref)
        if mic_idx is None:
            _log("No microphone found; refreshing audio devices and retrying in 5s")
            _refresh_audio_devices()
            time.sleep(5.0)
            continue

        try:
            dev_info = sd.query_devices(mic_idx)
            dev_name = str(dev_info.get("name", mic_idx))
            dev_sr = int(dev_info.get("default_samplerate", 16000) or 16000)
        except Exception:
            dev_name = str(mic_idx)
            dev_sr = 16000
        chosen_sr = 16000
        for test_sr in (16000, dev_sr, 48000, 44100):
            try:
                sd.check_input_settings(device=mic_idx, channels=1, samplerate=test_sr)
                chosen_sr = int(test_sr)
                break
            except Exception:
                continue

        _log(f"Listening on mic [{mic_idx}] {dev_name} @ {chosen_sr} Hz | phrases={phrases}")
        audio_q: "queue.Queue[bytes]" = queue.Queue(maxsize=24)
        block_sz = int(chosen_sr * 0.15)
        gain_lin = 10.0 ** (10.0 / 20.0)  # +10 dB far-field boost

        def cb(indata, frames, time_info, status):
            mono = np.mean(indata, axis=1).astype(np.float32) * gain_lin
            if chosen_sr != 16000 and len(mono) > 1:
                n_out = max(1, int(round(len(mono) * (16000.0 / chosen_sr))))
                x_old = np.linspace(0.0, 1.0, len(mono), endpoint=False)
                x_new = np.linspace(0.0, 1.0, n_out, endpoint=False)
                mono = np.interp(x_new, x_old, mono).astype(np.float32)
            mono = np.tanh(mono * 1.4)
            pcm = np.clip(mono * 32767.0, -32768, 32767).astype(np.int16).tobytes()
            try:
                audio_q.put_nowait(pcm)
            except queue.Full:
                pass

        try:
            with sd.InputStream(device=mic_idx, channels=1, samplerate=chosen_sr, blocksize=block_sz, callback=cb):
                last_check = time.perf_counter()
                last_reset = time.perf_counter()
                session_start = time.perf_counter()
                while True:
                    now_p = time.perf_counter()
                    if now_p - last_check >= 2.0:
                        last_check = now_p
                        if _is_stark_gui_running():
                            break
                    # Recycle recognizer periodically for 24/7 memory stability
                    if now_p - session_start >= 900.0:
                        break
                    if now_p - last_reset >= 60.0:
                        last_reset = now_p
                        try:
                            rec.Reset()
                        except Exception:
                            pass
                    try:
                        chunk = audio_q.get(timeout=0.5)
                    except queue.Empty:
                        continue
                    matched = ""
                    match_conf = 0.0
                    if rec.AcceptWaveform(chunk):
                        res = json.loads(rec.Result())
                        raw_txt = res.get("text", "").strip().lower()
                        # Reject if utterance contains [unk] or doesn't match a full wake phrase
                        if raw_txt and "[unk]" not in raw_txt:
                            for p in phrases:
                                if p != "[unk]" and raw_txt == p:
                                    words_info = res.get("result", [])
                                    confs = [float(w.get("conf", 0.0)) for w in words_info] if words_info else []
                                    min_c = min(confs) if confs else 0.0
                                    avg_c = (sum(confs) / len(confs)) if confs else 0.0
                                    if min_c >= 0.65 and avg_c >= 0.78:
                                        matched = p
                                        match_conf = avg_c
                                    else:
                                        _log(f"IGNORED low-conf '{raw_txt}' (min={min_c:.2f}, avg={avg_c:.2f})")
                                    break
                    if matched:
                        _log(f"TRIGGERED by '{matched}' (conf={match_conf:.2f}) -> launching Stark Control Software")
                        _launch_stark_software()
                        time.sleep(5.0)
                        break
        except Exception as e:
            _log(f"Stream error: {e} (refreshing audio devices)")
            _refresh_audio_devices()
            time.sleep(3.0)


if __name__ == "__main__":
    main()

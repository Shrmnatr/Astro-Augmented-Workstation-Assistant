# -*- coding: utf-8 -*-
"""
workstation/core/audio_engine.py
Clean microphone capture with 80 Hz high-pass DSP, gain boost, noise gate,
RMS dB level meter, and pcm16 feed for offline Vosk command recognition.
"""

import math
from typing import Callable, List, Optional, Tuple

import numpy as np


def list_microphones() -> List[Tuple[int, str]]:
    """Return list of (device_index, device_name) for available input microphones."""
    out: List[Tuple[int, str]] = []
    try:
        import sounddevice as sd

        for idx, dev in enumerate(sd.query_devices()):
            if int(dev.get("max_input_channels", 0)) > 0:
                name = str(dev.get("name", f"Microphone {idx}"))
                out.append((idx, name))
    except Exception:
        pass
    return out


class AudioEngine:
    """Non-blocking 16kHz mono microphone DSP stream."""

    def __init__(self, on_pcm16: Optional[Callable[[np.ndarray], None]] = None):
        self.on_pcm16 = on_pcm16
        self.gain_db: float = 4.0
        self.noise_gate_db: float = -46.0
        self.highpass_80hz: bool = True
        self.level_db: float = -60.0
        self.active_name: str = "Not started"
        self.is_running: bool = False
        self._stream = None
        self._sos_hp = None
        self._zi = None
        try:
            from scipy.signal import butter

            self._sos_hp = butter(4, 80.0, btype="highpass", fs=16000, output="sos")
        except Exception:
            self._sos_hp = None

    def start(self, device_index: Optional[int] = None) -> Tuple[bool, str]:
        self.stop()
        try:
            import sounddevice as sd

            def _cb(indata, frames, time_info, status):
                samples = indata[:, 0].astype(np.float32)
                if self.highpass_80hz and self._sos_hp is not None:
                    try:
                        from scipy.signal import sosfilt

                        if self._zi is None or self._zi.shape[0] != self._sos_hp.shape[0]:
                            self._zi = np.zeros((self._sos_hp.shape[0], 2), dtype=np.float32)
                        samples, self._zi = sosfilt(self._sos_hp, samples, zi=self._zi)
                    except Exception:
                        pass

                gain_lin = 10.0 ** (self.gain_db / 20.0)
                samples = np.clip(samples * gain_lin, -1.0, 1.0)
                rms = float(np.sqrt(np.mean(samples * samples)) + 1e-9)
                db = 20.0 * math.log10(rms)
                self.level_db = max(-60.0, min(0.0, db))

                if db < self.noise_gate_db:
                    gated = np.zeros_like(samples)
                else:
                    gated = samples

                if self.on_pcm16 is not None:
                    pcm16 = (np.clip(gated, -1.0, 1.0) * 32767.0).astype(np.int16)
                    try:
                        self.on_pcm16(pcm16)
                    except Exception:
                        pass

            self._stream = sd.InputStream(
                samplerate=16000,
                channels=1,
                dtype="float32",
                blocksize=1600,
                device=device_index,
                callback=_cb,
            )
            self._stream.start()
            self.is_running = True
            if device_index is None:
                self.active_name = "System Default Microphone"
            else:
                dev = sd.query_devices(device_index)
                self.active_name = str(dev.get("name", f"Mic {device_index}"))
            return True, self.active_name
        except Exception as exc:
            self.active_name = f"Mic error: {exc}"
            self.is_running = False
            return False, self.active_name

    def stop(self) -> None:
        if self._stream is not None:
            try:
                self._stream.stop()
                self._stream.close()
            except Exception:
                pass
            self._stream = None
        self.is_running = False

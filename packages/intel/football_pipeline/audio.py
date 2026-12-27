import uuid
import wave
from pathlib import Path
from typing import List

import numpy as np

from .io import extract_audio_wav
from .models import AudioSignal


class AudioAnalyzer:
    def __init__(self, window_sec: float = 2.5, sample_rate: int = 16000):
        self.window_sec = window_sec
        self.sample_rate = sample_rate

    def analyze(self, video_path: str, step_sec: float = 0.5) -> List[AudioSignal]:
        wav_path = Path(video_path).resolve().parent / f".audio_extract_{uuid.uuid4().hex}.wav"
        try:
            extract_audio_wav(video_path, wav_path, sr=self.sample_rate)
            with wave.open(str(wav_path), "rb") as handle:
                frame_rate = handle.getframerate()
                frame_count = handle.getnframes()
                raw = handle.readframes(frame_count)
        finally:
            if wav_path.exists():
                try:
                    wav_path.unlink()
                except OSError:
                    pass

        if not raw:
            return []

        audio = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
        if audio.size == 0:
            return []

        hop = max(1, int(step_sec * frame_rate))
        win = max(1, int(self.window_sec * frame_rate))
        rms_values = []
        times = []

        max_start = max(1, len(audio) - win + 1)
        for start in range(0, max_start, hop):
            chunk = audio[start:start + win]
            rms = float(np.sqrt(np.mean(np.square(chunk)))) if chunk.size else 0.0
            times.append(start / frame_rate)
            rms_values.append(rms)

        arr = np.array(rms_values, dtype=np.float32) if rms_values else np.array([0.0], dtype=np.float32)
        mean = float(arr.mean())
        std = float(arr.std() + 1e-8)

        return [
            AudioSignal(t=t, rms=r, zscore=(r - mean) / std)
            for t, r in zip(times, rms_values)
        ]

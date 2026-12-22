"""faster-whisper adapter (small, int8, CPU). Runs offline: the model is baked into the image.

Imported only by the transcriber image and the slow test; the slim image has no Whisper.
"""

import io
import os
import wave

from frisco.domain import Segment

MODEL_NAME = "small"
# Pinned Hugging Face revision of Systran/faster-whisper-small.
MODEL_REVISION = "536b0662742c02347bc0e980a01041f333bce120"
MODEL_REPO = "Systran/faster-whisper-small"


def _to_float32(mono_wav: bytes):  # numpy array; numpy comes with faster-whisper (ctranslate2)
    """Decode a 16 kHz mono 16-bit WAV ourselves. faster-whisper 1.2.1 decodes files through
    PyAV, and the PyAV that the lock resolves (19.x) no longer accepts the arguments it passes."""
    import numpy as np

    with wave.open(io.BytesIO(mono_wav)) as w:
        if (w.getnchannels(), w.getsampwidth(), w.getframerate()) != (1, 2, 16000):
            raise ValueError("expected 16 kHz mono 16-bit WAV")
        raw = w.readframes(w.getnframes())
    return np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768.0


class FasterWhisperTranscriber:
    def __init__(self, model_dir: str | None = None) -> None:
        from faster_whisper import WhisperModel  # lazy: heavy import, optional dependency

        offline = os.environ.get("HF_HUB_OFFLINE") == "1"
        self._model = WhisperModel(
            model_dir or MODEL_REPO,
            device="cpu",
            compute_type="int8",
            local_files_only=offline or model_dir is not None,
            **({} if model_dir else {"revision": MODEL_REVISION}),
        )

    def transcribe(self, mono_wav: bytes) -> list[Segment]:
        segments, _info = self._model.transcribe(
            _to_float32(mono_wav), language="en", vad_filter=True
        )
        return [
            Segment(start=s.start, end=max(s.end, s.start), text=s.text.strip())
            for s in segments
            if s.text.strip()
        ]

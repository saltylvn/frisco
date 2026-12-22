import io
import wave
from collections.abc import Callable

import pytest


@pytest.fixture
def make_wav() -> Callable[..., bytes]:
    """Build a tiny synthetic WAV (silence plus a marker sample). No real audio anywhere."""

    def build(
        *, channels: int = 2, width: int = 2, rate: int = 16000, seconds: float = 0.1, tag: int = 1
    ) -> bytes:
        frame = tag.to_bytes(width, "little", signed=True) * channels
        buf = io.BytesIO()
        with wave.open(buf, "wb") as w:
            w.setnchannels(channels)
            w.setsampwidth(width)
            w.setframerate(rate)
            w.writeframes(frame * int(rate * seconds))
        return buf.getvalue()

    return build

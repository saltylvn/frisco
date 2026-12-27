"""Transcribe stage: stereo call audio in, speaker-labelled transcript out.

Left channel = rep, right = prospect (docs/spec.md). The stage is idempotent: a call that
already has a transcript is a no-op. Transcript text is never logged. The functions are
queue-agnostic: the worker acks after `transcribe_call` and `hand_off_to_scoring` return.
"""

import io
import logging
import sys
import wave
from array import array
from collections.abc import Callable
from typing import Literal, Protocol

from frisco.adapters.storage import Storage
from frisco.domain import Segment, merge_channels

log = logging.getLogger(__name__)


class AudioFormatError(ValueError):
    """The audio is not a 16-bit stereo WAV. Never includes audio or transcript content."""


class CallNotFound(LookupError):
    """No call row (so no audio key) for this call id."""


class Transcriber(Protocol):
    def transcribe(self, mono_wav: bytes) -> list[Segment]: ...


class TranscriptStore(Protocol):
    def get_audio_key(self, call_id: str) -> str | None: ...

    def has_transcript(self, call_id: str) -> bool: ...

    def save_transcript(self, call_id: str, body: dict) -> bool:
        """Insert-if-absent. True if a row was written, False if one already existed."""
        ...

    def score_published(self, call_id: str) -> bool: ...

    def mark_score_published(self, call_id: str) -> None: ...


def _mono_wav(samples: array, rate: int) -> bytes:
    if sys.byteorder == "big":
        samples = array("h", samples)
        samples.byteswap()
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(samples.tobytes())
    return buf.getvalue()


def split_stereo_wav(data: bytes) -> tuple[bytes, bytes]:
    """Split a 16-bit stereo WAV into (left, right) mono WAVs. Pure: bytes in, bytes out."""
    try:
        with wave.open(io.BytesIO(data)) as w:
            channels, width, rate = w.getnchannels(), w.getsampwidth(), w.getframerate()
            frames = w.readframes(w.getnframes())
    except (wave.Error, EOFError) as err:
        raise AudioFormatError("not a readable WAV file") from err
    if channels != 2 or width != 2:
        raise AudioFormatError("expected a 16-bit stereo WAV")
    samples = array("h")
    samples.frombytes(frames)
    if sys.byteorder == "big":
        samples.byteswap()
    return _mono_wav(samples[0::2], rate), _mono_wav(samples[1::2], rate)


def transcribe_call(
    call_id: str,
    *,
    storage: Storage,
    store: TranscriptStore,
    transcriber: Transcriber,
) -> Literal["transcribed", "skipped"]:
    """Transcribe one call. Returns "skipped" (ack, nothing done) if a transcript exists."""
    if store.has_transcript(call_id):
        log.info("transcribe skipped call_id=%s reason=exists", call_id)
        return "skipped"
    audio_key = store.get_audio_key(call_id)
    if audio_key is None:
        raise CallNotFound(call_id)
    left, right = split_stereo_wav(storage.get(audio_key))
    transcript = merge_channels(transcriber.transcribe(left), transcriber.transcribe(right))
    written = store.save_transcript(call_id, transcript.model_dump(mode="json"))
    log.info(
        "transcribe done call_id=%s segments=%d written=%s",
        call_id,
        len(transcript.segments),
        written,
    )
    return "transcribed"


def hand_off_to_scoring(
    call_id: str, *, store: TranscriptStore, publish: Callable[[str], None]
) -> None:
    """Publish a committed transcript's id to scoring, then set the marker: a failure in
    either publishes again (at least once; the idempotent score stage absorbs that)."""
    if store.score_published(call_id):
        log.info("score hand-off skipped call_id=%s reason=published", call_id)
        return
    publish(call_id)  # raises if the broker does not confirm it
    store.mark_score_published(call_id)
    log.info("score hand-off done call_id=%s", call_id)

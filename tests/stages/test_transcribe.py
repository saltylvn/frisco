import io
import logging
import wave

import pytest

from frisco.adapters.storage import LocalFolderStorage
from frisco.domain import Segment, Speaker
from frisco.stages.transcribe import (
    AudioFormatError,
    CallNotFound,
    split_stereo_wav,
    transcribe_call,
)


def stereo_wav(left: list[int], right: list[int], rate: int = 16000, width: int = 2) -> bytes:
    frames = bytearray()
    for lv, rv in zip(left, right, strict=True):
        frames += lv.to_bytes(width, "little", signed=True) + rv.to_bytes(
            width, "little", signed=True
        )
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(width)
        w.setframerate(rate)
        w.writeframes(bytes(frames))
    return buf.getvalue()


def read_mono(data: bytes) -> tuple[int, list[int]]:
    with wave.open(io.BytesIO(data)) as w:
        raw = w.readframes(w.getnframes())
        samples = [
            int.from_bytes(raw[i : i + 2], "little", signed=True) for i in range(0, len(raw), 2)
        ]
        return w.getnchannels(), samples


def test_split_stereo_wav_separates_channels():
    left, right = split_stereo_wav(stereo_wav([1, 2, 3], [-1, -2, -3]))
    assert read_mono(left) == (1, [1, 2, 3])
    assert read_mono(right) == (1, [-1, -2, -3])


def test_split_keeps_sample_rate():
    left, _ = split_stereo_wav(stereo_wav([5], [6], rate=8000))
    with wave.open(io.BytesIO(left)) as w:
        assert w.getframerate() == 8000


def test_split_rejects_mono_and_garbage():
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        w.writeframes(b"\x00\x00")
    with pytest.raises(AudioFormatError):
        split_stereo_wav(buf.getvalue())
    with pytest.raises(AudioFormatError):
        split_stereo_wav(b"not a wav")


class FakeTranscriber:
    """Returns canned segments per channel, in call order (left first, then right)."""

    def __init__(self) -> None:
        self.calls: list[bytes] = []

    def transcribe(self, mono_wav: bytes) -> list[Segment]:
        self.calls.append(mono_wav)
        if len(self.calls) == 1:
            return [Segment(start=0, end=2, text="rep line SECRET-TEXT")]
        return [Segment(start=1, end=3, text="prospect line")]


class FakeStore:
    def __init__(self, audio_key: str | None = "calls/c1.wav", existing: dict | None = None):
        self.audio_key = audio_key
        self.saved: dict[str, dict] = {} if existing is None else {"c1": existing}
        self.writes = 0

    def get_audio_key(self, call_id: str) -> str | None:
        return self.audio_key

    def has_transcript(self, call_id: str) -> bool:
        return call_id in self.saved

    def save_transcript(self, call_id: str, body: dict) -> bool:
        self.writes += 1
        if call_id in self.saved:
            return False
        self.saved[call_id] = body
        return True


@pytest.fixture
def storage(tmp_path):
    s = LocalFolderStorage(tmp_path)
    s.put("calls/c1.wav", stereo_wav([1, 2], [3, 4]))
    return s


def test_transcribes_each_channel_and_merges_with_speaker_labels(storage):
    store, tr = FakeStore(), FakeTranscriber()
    assert transcribe_call("c1", storage=storage, store=store, transcriber=tr) == "transcribed"
    segs = store.saved["c1"]["segments"]
    assert [(s["speaker"], s["text"]) for s in segs] == [
        (Speaker.REP, "rep line SECRET-TEXT"),
        (Speaker.PROSPECT, "prospect line"),
    ]
    assert read_mono(tr.calls[0])[1] == [1, 2]  # left channel first
    assert read_mono(tr.calls[1])[1] == [3, 4]


def test_existing_transcript_is_a_noop_ack(storage):
    store, tr = FakeStore(existing={"segments": []}), FakeTranscriber()
    assert transcribe_call("c1", storage=storage, store=store, transcriber=tr) == "skipped"
    assert tr.calls == [] and store.writes == 0


def test_redelivery_writes_once(storage):
    store = FakeStore()
    for _ in range(2):
        transcribe_call("c1", storage=storage, store=store, transcriber=FakeTranscriber())
    assert len(store.saved) == 1


def test_unknown_call_raises(storage):
    with pytest.raises(CallNotFound):
        transcribe_call(
            "c1", storage=storage, store=FakeStore(audio_key=None), transcriber=FakeTranscriber()
        )


def test_transcript_text_is_never_logged(storage, caplog):
    caplog.set_level(logging.DEBUG)
    transcribe_call("c1", storage=storage, store=FakeStore(), transcriber=FakeTranscriber())
    assert "SECRET-TEXT" not in caplog.text


def test_dockerfile_model_revision_matches_adapter():
    from pathlib import Path

    from frisco.adapters.whisper import MODEL_REVISION

    text = (Path(__file__).parents[2] / "Dockerfile.transcriber").read_text()
    assert f"ARG MODEL_REVISION={MODEL_REVISION}" in text
    assert text.count("HF_HUB_DISABLE_IMPLICIT_TOKEN=1") == 2  # build and runtime stage
    assert text.count("HF_XET_TELEMETRY_ENABLED=0") == 2
    assert "HF_HUB_OFFLINE=1" in text.split("\nFROM ")[-1]  # runtime stage only

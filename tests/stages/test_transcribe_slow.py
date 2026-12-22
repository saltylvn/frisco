"""Golden call 1 through real faster-whisper (small, int8, CPU). Slow: `make test-slow`.

Needs the model cached locally (first run downloads it unless HF_HUB_OFFLINE=1); skips when
faster-whisper is not installed (`uv sync --group whisper`).
"""

import time
from pathlib import Path

import pytest

from frisco.adapters.storage import LocalFolderStorage
from frisco.domain import Speaker, verify_quote
from frisco.stages.transcribe import transcribe_call

pytest.importorskip("faster_whisper")
from frisco.adapters.whisper import FasterWhisperTranscriber  # noqa: E402

GOLDEN = Path(__file__).parents[1] / "fixtures" / "calls" / "golden-call-1.wav"


class MemStore:
    def __init__(self) -> None:
        self.saved: dict[str, dict] = {}

    def get_audio_key(self, call_id: str) -> str | None:
        return "golden-call-1.wav"

    def has_transcript(self, call_id: str) -> bool:
        return call_id in self.saved

    def save_transcript(self, call_id: str, body: dict) -> bool:
        self.saved.setdefault(call_id, body)
        return True


@pytest.mark.slow
def test_golden_call_1_has_both_speakers_and_a_known_line(tmp_path):
    from frisco.domain import Transcript

    storage = LocalFolderStorage(tmp_path)
    storage.put("golden-call-1.wav", GOLDEN.read_bytes())
    store = MemStore()
    start = time.monotonic()
    transcribe_call("g1", storage=storage, store=store, transcriber=FasterWhisperTranscriber())
    elapsed = time.monotonic() - start
    print(f"golden call 1 transcribe wall time: {elapsed:.1f}s")  # no transcript text
    transcript = Transcript.model_validate(store.saved["g1"])
    assert {s.speaker for s in transcript.segments} == {Speaker.REP, Speaker.PROSPECT}
    assert verify_quote("reporting is clumsy for our planners", transcript)

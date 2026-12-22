import importlib.util
import wave
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
FIXTURES = ROOT / "tests" / "fixtures" / "calls"
SCRIPT = FIXTURES / "golden-call-1.script.txt"
WAV = FIXTURES / "golden-call-1.wav"
EVIDENCE = FIXTURES / "golden-call-1.expected.md"

spec = importlib.util.spec_from_file_location("make_call", ROOT / "scripts" / "make_call.py")
make_call = importlib.util.module_from_spec(spec)
spec.loader.exec_module(make_call)


def _samples(data: bytes) -> list[int]:
    return [int.from_bytes(data[i : i + 2], "little", signed=True) for i in range(0, len(data), 2)]


def test_parse_script_skips_comments_and_splits_speakers(tmp_path):
    path = tmp_path / "s.txt"
    path.write_text("# note\n\nrep: Hello there.\nprospect: Hi.\n")
    assert make_call.parse_script(path) == [("rep", "Hello there."), ("prospect", "Hi.")]


def test_parse_script_rejects_unknown_speaker(tmp_path):
    path = tmp_path / "s.txt"
    path.write_text("manager: Hello.\n")
    with pytest.raises(ValueError):
        make_call.parse_script(path)


def test_mix_stereo_puts_rep_left_and_prospect_right():
    loud = (1000).to_bytes(2, "little", signed=True) * 4
    out = make_call.mix_stereo([("rep", loud), ("prospect", loud)], rate=16000, gap_s=0)
    samples = _samples(out)
    frames = list(zip(samples[0::2], samples[1::2], strict=True))
    assert frames[:4] == [(1000, 0)] * 4
    assert frames[4:] == [(0, 1000)] * 4


def test_golden_wav_is_stereo_16k_60_to_90_seconds():
    with wave.open(str(WAV)) as w:
        assert w.getnchannels() == 2
        assert w.getframerate() == 16000
        assert w.getsampwidth() == 2
        assert 60 <= w.getnframes() / w.getframerate() <= 90


def test_golden_wav_has_audio_on_both_channels():
    with wave.open(str(WAV)) as w:
        samples = _samples(w.readframes(w.getnframes()))
    assert max(abs(s) for s in samples[0::2]) > 1000
    assert max(abs(s) for s in samples[1::2]) > 1000


def test_evidence_quotes_are_verbatim_prospect_lines():
    turns = make_call.parse_script(SCRIPT)
    assert {speaker for speaker, _ in turns} == {"rep", "prospect"}
    prospect_text = " ".join(t for s, t in turns if s == "prospect")
    quotes = [ln[2:].strip() for ln in EVIDENCE.read_text().splitlines() if ln.startswith("> ")]
    assert len(quotes) >= 4
    for quote in quotes:
        assert quote in prospect_text


def test_evidence_covers_at_least_four_meddicc_letters():
    text = EVIDENCE.read_text()
    letters = [
        "Metrics",
        "Economic buyer",
        "Decision criteria",
        "Decision process",
        "Identify pain",
        "Champion",
        "Competition",
    ]
    assert len([h for h in letters if f"## {h}" in text]) >= 4


def _fake_say(channels):
    def fake_run(cmd, check):
        out = Path(cmd[cmd.index("-o") + 1])
        with wave.open(str(out), "wb") as w:
            w.setnchannels(channels)
            w.setsampwidth(2)
            w.setframerate(make_call.RATE)
            w.writeframes(b"\x01\x00\x02\x00" if channels == 1 else b"\x00" * 4)
        fake_run.calls.append((cmd, check))

    fake_run.calls = []
    return fake_run


def test_synthesize_calls_say_with_mocked_subprocess(monkeypatch):
    fake = _fake_say(1)
    monkeypatch.setattr(make_call.subprocess, "run", fake)
    assert make_call.synthesize("hello", "Samantha") == b"\x01\x00\x02\x00"
    cmd, check = fake.calls[0]
    assert cmd[:3] == ["say", "-v", "Samantha"] and cmd[-2:] == ["--", "hello"]
    assert check is True


def test_synthesize_rejects_unexpected_format(monkeypatch):
    monkeypatch.setattr(make_call.subprocess, "run", _fake_say(2))
    with pytest.raises(RuntimeError):
        make_call.synthesize("hello", "Samantha")

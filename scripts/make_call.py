"""Build a stereo call WAV from a script file with macOS `say` and the stdlib `wave` module.

Script format: one `speaker: text` per line (`rep` or `prospect`); `#` lines and blanks are skipped.
Rep goes to the left channel, prospect to the right. Turns do not overlap.

Usage: python scripts/make_call.py SCRIPT OUT.wav
"""

import subprocess
import sys
import tempfile
import wave
from pathlib import Path

RATE = 16000
GAP_S = 0.4
VOICES = {"rep": "Samantha", "prospect": "Daniel"}


def parse_script(path: Path) -> list[tuple[str, str]]:
    turns = []
    for n, raw in enumerate(path.read_text().splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        speaker, sep, text = line.partition(":")
        speaker, text = speaker.strip(), text.strip()
        if not sep or speaker not in VOICES or not text:
            raise ValueError(f"{path}:{n}: expected 'rep: text' or 'prospect: text'")
        turns.append((speaker, text))
    return turns


def synthesize(text: str, voice: str, rate: int = RATE) -> bytes:
    """Return mono 16-bit little-endian PCM from `say`."""
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "line.wav"
        subprocess.run(
            [
                "say",
                "-v",
                voice,
                "-o",
                str(out),
                "--file-format=WAVE",
                f"--data-format=LEI16@{rate}",
                "--",
                text,
            ],
            check=True,
        )
        with wave.open(str(out)) as w:
            if (w.getnchannels(), w.getsampwidth(), w.getframerate()) != (1, 2, rate):
                raise RuntimeError("say returned unexpected audio format")
            return w.readframes(w.getnframes())


def mix_stereo(segments: list[tuple[str, bytes]], rate: int = RATE, gap_s: float = GAP_S) -> bytes:
    """Place each mono segment on its speaker's channel, one after another."""
    gap = b"\x00\x00" * int(rate * gap_s)
    out = bytearray()
    for speaker, pcm in segments:
        mono = pcm + gap
        silence = bytes(len(mono))
        left, right = (mono, silence) if speaker == "rep" else (silence, mono)
        stereo = bytearray(len(mono) * 2)
        for i in range(len(mono) // 2):
            stereo[4 * i : 4 * i + 2] = left[2 * i : 2 * i + 2]
            stereo[4 * i + 2 : 4 * i + 4] = right[2 * i : 2 * i + 2]
        out += stereo
    return bytes(out)


def build(script: Path, out: Path) -> None:
    segments = [(s, synthesize(t, VOICES[s])) for s, t in parse_script(script)]
    with wave.open(str(out), "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(mix_stereo(segments))


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print(__doc__, file=sys.stderr)
        return 2
    build(Path(argv[0]), Path(argv[1]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))

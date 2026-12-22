"""Download the pinned faster-whisper model into a folder (used at image build, and by hand).

Usage: python scripts/fetch_model.py <revision> <target-dir>
Public weights, no token. Run it with the whisper group installed (`uv sync --group whisper`).
"""

import sys

from huggingface_hub import snapshot_download

REPO = "Systran/faster-whisper-small"


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print("usage: fetch_model.py <revision> <target-dir>", file=sys.stderr)
        return 2
    revision, target = argv
    snapshot_download(REPO, revision=revision, local_dir=target)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

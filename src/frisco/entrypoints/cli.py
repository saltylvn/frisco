"""The `frisco` command line: wiring only, no business logic."""

import argparse
import os
import sys
from collections.abc import Callable, Sequence

from frisco.adapters import queue

Handler = Callable[[], int]
STORAGE_ROOT_ENV = "FRISCO_STORAGE_ROOT"


def _stub(name: str) -> Handler:
    def run() -> int:
        print(f"frisco {name}: not implemented yet (M0 stub).")
        return 0

    return run


COMMANDS: dict[str, tuple[str, Handler]] = {
    "api": ("Run the intake API.", _stub("api")),
    "score": ("Run the scoring stage.", _stub("score")),
}


def _transcribe(call_id: str) -> int:
    """Wiring only: build the adapters, call the stage. Heavy imports stay inside."""
    from pathlib import Path

    from frisco.adapters.db import connect
    from frisco.adapters.repository import PostgresTranscriptStore
    from frisco.adapters.storage import LocalFolderStorage
    from frisco.adapters.whisper import FasterWhisperTranscriber
    from frisco.stages.transcribe import transcribe_call

    root = os.environ.get(STORAGE_ROOT_ENV)
    if not root:
        print(f"frisco transcribe: {STORAGE_ROOT_ENV} is not set", file=sys.stderr)
        return 2
    with connect() as conn:
        outcome = transcribe_call(
            call_id,
            storage=LocalFolderStorage(Path(root)),
            store=PostgresTranscriptStore(conn),
            transcriber=FasterWhisperTranscriber(os.environ.get("FRISCO_WHISPER_MODEL_DIR")),
        )
    print(f"frisco transcribe: {call_id} {outcome}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="frisco", description="Frisco call intelligence.")
    sub = parser.add_subparsers(
        dest="command", required=True, metavar="{api,score,transcribe,replay}"
    )
    for name, (help_text, handler) in COMMANDS.items():
        sub.add_parser(name, help=help_text, description=help_text).set_defaults(handler=handler)
    transcribe_help = "Transcribe one call by id."
    transcribe = sub.add_parser("transcribe", help=transcribe_help, description=transcribe_help)
    transcribe.add_argument("call_id", help="id of a received call")
    replay_help = "Move dead-lettered messages of a stage back to its queue."
    replay = sub.add_parser("replay", help=replay_help, description=replay_help)
    replay.add_argument("stage", choices=queue.STAGES)
    replay.set_defaults(handler=None)
    return parser


def _replay(stage: str) -> int:
    try:
        moved = queue.replay_dead_letters(stage)
    except queue.MissingRabbitUrl as exc:
        print(f"frisco replay: {exc}", file=sys.stderr)
        return 2
    print(f"frisco replay: moved {moved} message(s) from {queue.dlq_name(stage)}")
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.command == "transcribe":
        return _transcribe(args.call_id)
    if args.command == "replay":
        return _replay(args.stage)
    return args.handler()


if __name__ == "__main__":
    sys.exit(main())

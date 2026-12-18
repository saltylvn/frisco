"""The `frisco` command line: wiring only, no business logic."""

import argparse
import sys
from collections.abc import Callable, Sequence

Handler = Callable[[], int]


def _stub(name: str) -> Handler:
    def run() -> int:
        print(f"frisco {name}: not implemented yet (M0 stub).")
        return 0

    return run


COMMANDS: dict[str, tuple[str, Handler]] = {
    "api": ("Run the intake API.", _stub("api")),
    "score": ("Run the scoring stage.", _stub("score")),
    "transcribe": ("Run the transcription stage.", _stub("transcribe")),
}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="frisco", description="Frisco call intelligence.")
    sub = parser.add_subparsers(dest="command", required=True, metavar="{api,score,transcribe}")
    for name, (help_text, handler) in COMMANDS.items():
        sub.add_parser(name, help=help_text, description=help_text).set_defaults(handler=handler)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.handler()


if __name__ == "__main__":
    sys.exit(main())

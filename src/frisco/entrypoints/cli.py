"""The `frisco` command line: wiring only, no business logic."""

import argparse
import logging
import os
import sys
import uuid
from collections.abc import Callable, Sequence
from datetime import date
from typing import TYPE_CHECKING

from frisco.adapters import queue
from frisco.adapters.model.gemini import GeminiScorer, ModelConfigError

if TYPE_CHECKING:
    from frisco.adapters.model import ModelScorer
    from frisco.domain import CompetitorConfig, ReleaseConfig
    from frisco.stages.score import Caps, ScoreStore

Handler = Callable[[], int]
STORAGE_ROOT_ENV = "FRISCO_STORAGE_ROOT"
CONFIG_DIR_ENV = "FRISCO_CONFIG_DIR"
SCORER_ENV = "FRISCO_SCORER"
SCORERS = ("gemini", "rules")


def _api() -> int:
    """`frisco api`: wiring only. Fails fast, naming the missing setting, never a value."""
    from pathlib import Path

    from frisco.adapters.db import MissingDatabaseUrl, connect, database_url
    from frisco.adapters.repository import PostgresIntakeStore
    from frisco.adapters.storage import LocalFolderStorage
    from frisco.entrypoints.api import IntakeSettings, api_port, create_app, serve

    root = os.environ.get(STORAGE_ROOT_ENV)
    if not root:
        print(f"frisco api: {STORAGE_ROOT_ENV} is not set", file=sys.stderr)
        return 2
    try:
        queue.rabbitmq_url()
        database_url()
        settings = IntakeSettings.from_env(os.environ)
        api_port(os.environ)  # fail on a bad port before building anything
    except (queue.MissingRabbitUrl, MissingDatabaseUrl, ValueError) as exc:
        print(f"frisco api: {exc}", file=sys.stderr)
        return 2

    class RabbitPublisher:
        def publish(self, call_id: str) -> None:
            queue.publish_call(call_id)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    serve(
        create_app(
            storage=LocalFolderStorage(Path(root)),
            store=PostgresIntakeStore(connect),
            publisher=RabbitPublisher(),
            settings=settings,
        )
    )
    return 0


COMMANDS: dict[str, tuple[str, Handler]] = {
    "api": ("Run the intake API.", _api),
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


def _transcribe_worker(max_messages: int | None) -> int:
    """The frisco.transcribe worker: commit the transcript, publish to score, mark, ack."""
    from pathlib import Path

    from frisco.adapters.db import MissingDatabaseUrl, connect, database_url
    from frisco.adapters.repository import PostgresTranscriptStore
    from frisco.adapters.storage import LocalFolderStorage
    from frisco.adapters.whisper import FasterWhisperTranscriber
    from frisco.stages.transcribe import hand_off_to_scoring, transcribe_call

    def fail(message: str, code: int = 2) -> int:
        print(f"frisco transcribe: {message}", file=sys.stderr)
        return code

    root = os.environ.get(STORAGE_ROOT_ENV)
    if not root:
        return fail(f"{STORAGE_ROOT_ENV} is not set")
    try:
        queue.rabbitmq_url()
        database_url()
    except (queue.MissingRabbitUrl, MissingDatabaseUrl) as exc:
        return fail(str(exc))
    try:
        storage = LocalFolderStorage(Path(root))
        transcriber = FasterWhisperTranscriber(os.environ.get("FRISCO_WHISPER_MODEL_DIR"))
    except Exception as exc:
        return fail(f"cannot load the transcriber ({type(exc).__name__})")
    logging.basicConfig(format="%(asctime)s %(name)s %(message)s")
    logging.getLogger("frisco").setLevel(logging.INFO)
    try:
        connection = queue.connect()
        ch = connection.channel()
        queue.declare(ch)
    except Exception as exc:  # the text can quote the URL: report the type only
        return fail(f"cannot connect to RabbitMQ ({type(exc).__name__})")

    def handler(call_id: str) -> None:
        with connect() as conn:
            conn.autocommit = True  # the transcript is committed before its id goes out
            store = PostgresTranscriptStore(conn)
            queue.run_keeping_alive(
                connection,
                lambda: transcribe_call(
                    call_id, storage=storage, store=store, transcriber=transcriber
                ),
            )
            hand_off_to_scoring(
                call_id, store=store, publish=lambda i: queue.publish(ch, "score", i)
            )

    try:
        handled = queue.consume(ch, "transcribe", handler, max_messages=max_messages)
    except Exception as exc:  # a traceback could chain text from the failed stage
        return fail(f"worker stopped ({type(exc).__name__})", 1)
    finally:
        if connection.is_open:
            connection.close()
    print(f"frisco transcribe: handled {handled} message(s)")
    return 0


def score_handler(
    call_id: str,
    *,
    store: "ScoreStore",
    model: "ModelScorer",
    fallback: "ModelScorer",
    caps: "Caps",
    competitors: "CompetitorConfig | None" = None,
    releases: "ReleaseConfig | None" = None,
    call_date: date | None = None,
    scorer_name: str = "model",
) -> queue.HandlerResult:
    """Run the score stage for one message and map its outcome for the queue: a cap hit
    (DEFERRED) keeps the message queued; anything else is done. `call_date` is the call's
    stored date (None: stated dates stay blank); `scorer_name` says what `model` is."""
    from frisco.stages.score import Outcome, score_call

    outcome = score_call(
        call_id,
        store=store,
        model=model,
        fallback=fallback,
        caps=caps,
        run_id=uuid.uuid4().hex,
        competitors=competitors,
        releases=releases,
        call_date=call_date,
        scorer_name=scorer_name,
    )
    return queue.HandlerResult.DEFERRED if outcome is Outcome.DEFERRED else queue.HandlerResult.DONE


def _fail(message: str) -> int:
    print(f"frisco score: {message}", file=sys.stderr)
    return 2


def _score(max_messages: int | None) -> int:
    """`frisco score`: a long-running worker on frisco.score. It runs until a deferral (the
    daily cap), `max_messages`, or it is stopped; it does not exit when the queue is idle.
    Startup errors exit 2 and name the setting or the error type, never exception text for
    URLs or connections (it can quote a password)."""
    from pathlib import Path

    from frisco.adapters.db import MissingDatabaseUrl, connect, database_url
    from frisco.adapters.model.rules import RulesScorer
    from frisco.adapters.score_store import PostgresScoreStore
    from frisco.domain import load_competitors, load_releases, load_rubric
    from frisco.stages.score import Caps

    scorer = os.environ.get(SCORER_ENV, "gemini")
    if scorer not in SCORERS:  # the value is not echoed: it may be a pasted secret
        return _fail(f"{SCORER_ENV} must be one of: {', '.join(SCORERS)}")
    try:
        queue.rabbitmq_url()  # fail on missing settings before building anything
        database_url()
        caps = Caps.from_env(os.environ)
    except (queue.MissingRabbitUrl, MissingDatabaseUrl, ValueError) as exc:
        return _fail(str(exc))  # these messages name a variable, never a value
    config = Path(os.environ.get(CONFIG_DIR_ENV, "config"))
    try:
        rubric = load_rubric(config / "rubrics" / "meddicc.toml")
        competitors = load_competitors(config / "competitors.toml")
        releases = load_releases(config / "releases.toml")
    except (OSError, ValueError) as exc:
        return _fail(f"cannot load config from {config} ({type(exc).__name__})")
    gemini = None
    if scorer == "gemini":
        try:
            gemini = GeminiScorer.from_env(os.environ, rubric, competitors)
        except ModelConfigError as exc:
            return _fail(str(exc))
        except ImportError:
            return _fail("the google-genai package is not installed")
    # Only the frisco logger goes to INFO: library loggers can print URLs at that level.
    logging.basicConfig(format="%(asctime)s %(name)s %(message)s")
    logging.getLogger("frisco").setLevel(logging.INFO)
    logging.getLogger("frisco.score").info("scorer: %s", scorer)

    def handler(call_id: str) -> queue.HandlerResult:
        with connect() as conn:
            store = PostgresScoreStore(conn)
            call_date = store.get_call_date(call_id)
            rules = RulesScorer(rubric, call_date, competitors)
            return score_handler(
                call_id,
                store=store,
                model=gemini or rules,
                fallback=rules,
                caps=caps,
                competitors=competitors,
                releases=releases,
                call_date=call_date,
                scorer_name="model" if gemini else "rules",
            )

    try:
        connection = queue.connect()
    except Exception as exc:  # the text can quote the URL: report the type only
        return _fail(f"cannot connect to RabbitMQ ({type(exc).__name__})")
    try:
        ch = connection.channel()
        queue.declare(ch)
        handled = queue.consume(ch, "score", handler, max_messages=max_messages)
    finally:
        connection.close()
    print(f"frisco score: handled {handled} message(s)")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="frisco", description="Frisco call intelligence.")
    sub = parser.add_subparsers(
        dest="command", required=True, metavar="{api,score,transcribe,replay}"
    )
    for name, (help_text, handler) in COMMANDS.items():
        sub.add_parser(name, help=help_text, description=help_text).set_defaults(handler=handler)
    transcribe_help = "Transcribe one call by id, or run the frisco.transcribe worker."
    transcribe = sub.add_parser("transcribe", help=transcribe_help, description=transcribe_help)
    transcribe.add_argument("call_id", nargs="?", help="id of a received call (none: worker)")
    transcribe.add_argument(
        "--max-messages", type=int, default=None, help="worker only: stop after N messages"
    )
    score_help = "Run the scoring worker on the frisco.score queue."
    score = sub.add_parser("score", help=score_help, description=score_help)
    score.add_argument("--max-messages", type=int, default=None, help="stop after N messages")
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
        if args.call_id is None:
            return _transcribe_worker(args.max_messages)
        return _transcribe(args.call_id)
    if args.command == "score":
        return _score(args.max_messages)
    if args.command == "replay":
        return _replay(args.stage)
    return args.handler()


if __name__ == "__main__":
    sys.exit(main())

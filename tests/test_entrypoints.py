import subprocess
import sys

import pytest

from frisco.entrypoints.cli import main

COMMANDS = ["api", "score", "transcribe"]


def test_help_lists_all_commands(capsys):
    with pytest.raises(SystemExit) as exit_info:
        main(["--help"])
    assert exit_info.value.code == 0
    out = capsys.readouterr().out
    for name in COMMANDS:
        assert name in out


STUBS = ["api"]


@pytest.mark.parametrize("name", STUBS)
def test_each_entrypoint_is_a_stub_that_exits_zero(name, capsys):
    assert main([name]) == 0
    out = capsys.readouterr().out
    assert name in out
    assert "not implemented" in out


def test_transcribe_needs_a_call_id():
    with pytest.raises(SystemExit) as exit_info:
        main(["transcribe"])
    assert exit_info.value.code == 2


def test_transcribe_without_storage_root_fails_clearly(monkeypatch, capsys):
    monkeypatch.delenv("FRISCO_STORAGE_ROOT", raising=False)
    assert main(["transcribe", "c1"]) == 2
    assert "FRISCO_STORAGE_ROOT" in capsys.readouterr().err


@pytest.mark.parametrize("name", STUBS)
def test_module_runs_as_process(name):
    result = subprocess.run(
        [sys.executable, "-m", "frisco.entrypoints.cli", name],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0
    assert "not implemented" in result.stdout


def test_replay_reports_moved_messages(monkeypatch, capsys):
    from frisco.adapters import queue

    monkeypatch.setattr(queue, "replay_dead_letters", lambda stage: 2)
    assert main(["replay", "score"]) == 0
    assert "moved 2 message(s) from frisco.score.dlq" in capsys.readouterr().out


def test_replay_without_a_broker_url_exits_2(monkeypatch, capsys):
    monkeypatch.delenv("FRISCO_RABBITMQ_URL", raising=False)
    assert main(["replay", "transcribe"]) == 2
    assert "FRISCO_RABBITMQ_URL is not set" in capsys.readouterr().err


def test_replay_rejects_an_unknown_stage():
    with pytest.raises(SystemExit) as exit_info:
        main(["replay", "nope"])
    assert exit_info.value.code == 2


def test_score_without_a_broker_url_exits_2(monkeypatch, capsys):
    monkeypatch.delenv("FRISCO_RABBITMQ_URL", raising=False)
    monkeypatch.setenv("FRISCO_DAILY_MODEL_CALLS", "1")
    monkeypatch.setenv("FRISCO_DAILY_MODEL_TOKENS", "1")
    assert main(["score"]) == 2
    assert "FRISCO_RABBITMQ_URL is not set" in capsys.readouterr().err


def test_score_without_caps_exits_2_before_connecting(monkeypatch, capsys):
    monkeypatch.setenv("FRISCO_DATABASE_URL", "postgresql://x")
    monkeypatch.setenv("FRISCO_RABBITMQ_URL", "amqp://x")
    monkeypatch.delenv("FRISCO_DAILY_MODEL_CALLS", raising=False)
    assert main(["score"]) == 2
    assert "FRISCO_DAILY_MODEL_CALLS" in capsys.readouterr().err


def test_score_consumes_the_score_queue(monkeypatch):
    from frisco.adapters import queue

    seen: dict = {}

    class Conn:
        def channel(self):
            return "ch"

        def close(self):
            seen["closed"] = True

    monkeypatch.setenv("FRISCO_DAILY_MODEL_CALLS", "1")
    monkeypatch.setenv("FRISCO_DAILY_MODEL_TOKENS", "1")
    from frisco.adapters.model.gemini import GeminiScorer

    monkeypatch.setenv("FRISCO_RABBITMQ_URL", "amqp://x")
    monkeypatch.setenv("FRISCO_DATABASE_URL", "postgresql://x")
    monkeypatch.setattr(GeminiScorer, "from_env", classmethod(lambda cls, *a, **k: object()))
    monkeypatch.setattr(queue, "connect", lambda: Conn())
    monkeypatch.setattr(queue, "declare", lambda ch: seen.setdefault("declared", ch))

    def fake_consume(ch, stage, handler, **kw):
        seen.update(stage=stage, kw=kw)
        return 1

    monkeypatch.setattr(queue, "consume", fake_consume)
    assert main(["score", "--max-messages", "1"]) == 0
    assert seen["stage"] == "score" and seen["declared"] == "ch" and seen["closed"]
    assert seen["kw"]["max_messages"] == 1


# GH-308 review round 1: the score worker's wiring and startup errors.
SECRET = "S3CRETpw"


def _score_env(monkeypatch, tmp_path=None):
    monkeypatch.setenv("FRISCO_RABBITMQ_URL", "amqp://guest:guest@localhost/")
    monkeypatch.setenv("FRISCO_DATABASE_URL", "postgresql://u:p@localhost/db")
    monkeypatch.setenv("FRISCO_DAILY_MODEL_CALLS", "1")
    monkeypatch.setenv("FRISCO_DAILY_MODEL_TOKENS", "1")
    monkeypatch.setenv("GEMINI_API_KEY", "k")
    monkeypatch.setenv("GEMINI_MODEL", "m")


def test_score_handler_keeps_an_alias_competitor_mention_end_to_end():
    from pathlib import Path

    from frisco.adapters.model import InvalidModelOutput
    from frisco.adapters.model.rules import RulesScorer
    from frisco.domain import Segment, Speaker, Transcript, load_competitors, load_rubric
    from frisco.entrypoints.cli import score_handler
    from frisco.stages.score import Caps, Usage

    config = Path(__file__).resolve().parents[1] / "config"
    competitors = load_competitors(config / "competitors.toml")
    rubric = load_rubric(config / "rubrics" / "meddicc.toml")
    text = "NGA is the other name on the list, and the board likes the brand."
    transcript = Transcript(segments=[Segment(start=0, end=1, text=text, speaker=Speaker.PROSPECT)])

    class Store:
        scores: dict = {}

        def get_transcript(self, call_id):
            return transcript.model_dump()

        def usage_today(self):
            return Usage(0, 0)

        def insert_score(self, call_id, scorer, body):
            self.scores[call_id] = body
            return True

        def insert_proposal(self, call_id, body):
            return True

        def record_trace(self, **kw):
            pass

    class BadModel:
        def score(self, t):
            raise InvalidModelOutput()

    store = Store()
    score_handler(
        "c1",
        store=store,
        model=BadModel(),
        fallback=RulesScorer(rubric, competitors=competitors),
        caps=Caps(10, 1000),
        competitors=competitors,
    )
    assert [m["name"] for m in store.scores["c1"]["mentions"]] == ["Northgate Analytics"]


def test_score_handler_passes_the_release_config_to_the_stage(monkeypatch):
    from frisco.entrypoints.cli import score_handler
    from frisco.stages import score as stage

    seen: dict = {}

    def fake(call_id, **kw):
        seen.update(kw)
        return stage.Outcome.SCORED

    monkeypatch.setattr(stage, "score_call", fake)
    sentinel = object()
    score_handler(
        "c1", store=None, model=None, fallback=None, caps=None,  # type: ignore[arg-type]
        competitors=sentinel, releases=sentinel,  # type: ignore[arg-type]
    )  # fmt: skip
    assert seen["releases"] is sentinel and seen["competitors"] is sentinel


def test_score_without_a_database_url_exits_2_at_startup(monkeypatch, capsys):
    _score_env(monkeypatch)
    monkeypatch.delenv("FRISCO_DATABASE_URL")
    assert main(["score"]) == 2
    assert "FRISCO_DATABASE_URL is not set" in capsys.readouterr().err


@pytest.mark.parametrize("var", ["FRISCO_RABBITMQ_URL", "FRISCO_DATABASE_URL"])
def test_score_startup_errors_never_print_url_text(monkeypatch, capsys, var):
    _score_env(monkeypatch)
    monkeypatch.setenv(var, f"amqp://user:{SECRET}/x#y@host:notaport/")
    code = main(["score"])
    out = capsys.readouterr()
    assert code == 2
    assert SECRET not in out.out + out.err


def test_score_with_a_missing_config_file_exits_2_without_a_traceback(
    monkeypatch, capsys, tmp_path
):
    _score_env(monkeypatch)
    monkeypatch.setenv("FRISCO_CONFIG_DIR", str(tmp_path))
    assert main(["score"]) == 2
    assert "config" in capsys.readouterr().err


def test_score_without_the_genai_package_exits_2(monkeypatch, capsys):
    from frisco.adapters.model.gemini import GeminiScorer

    _score_env(monkeypatch)

    def no_sdk(cls, *a, **k):
        raise ImportError("No module named google")

    monkeypatch.setattr(GeminiScorer, "from_env", classmethod(no_sdk))
    assert main(["score"]) == 2
    assert "google-genai" in capsys.readouterr().err


def test_score_connection_errors_name_the_type_only(monkeypatch, capsys):
    from frisco.adapters import queue
    from frisco.adapters.model.gemini import GeminiScorer

    _score_env(monkeypatch)
    monkeypatch.setattr(GeminiScorer, "from_env", classmethod(lambda cls, *a, **k: object()))

    def bad_connect():
        raise ValueError(f"bad url amqp://u:{SECRET}@h")

    monkeypatch.setattr(queue, "connect", bad_connect)
    assert main(["score"]) == 2
    err = capsys.readouterr().err
    assert "ValueError" in err and SECRET not in err

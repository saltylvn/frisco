import os
import subprocess
import sys
from pathlib import Path

import pytest

from frisco.adapters import queue
from frisco.adapters.model import InvalidModelOutput
from frisco.adapters.model.gemini import GeminiScorer
from frisco.adapters.model.rules import RulesScorer
from frisco.domain import Segment, Speaker, Transcript, load_competitors, load_rubric
from frisco.entrypoints.cli import main, score_handler
from frisco.stages import score as stage
from frisco.stages.score import Caps, Usage

COMMANDS = ["api", "score", "transcribe"]


def test_help_lists_all_commands(capsys):
    with pytest.raises(SystemExit) as exit_info:
        main(["--help"])
    assert exit_info.value.code == 0
    out = capsys.readouterr().out
    for name in COMMANDS:
        assert name in out


def test_api_without_storage_root_fails_clearly(monkeypatch, capsys):
    monkeypatch.delenv("FRISCO_STORAGE_ROOT", raising=False)
    assert main(["api"]) == 2
    assert "FRISCO_STORAGE_ROOT" in capsys.readouterr().err


def test_api_without_database_url_fails_clearly(monkeypatch, capsys, tmp_path):
    monkeypatch.setenv("FRISCO_STORAGE_ROOT", str(tmp_path))
    monkeypatch.setenv("FRISCO_RABBITMQ_URL", "amqp://u:secret@h/")
    monkeypatch.delenv("FRISCO_DATABASE_URL", raising=False)
    assert main(["api"]) == 2
    err = capsys.readouterr().err
    assert "FRISCO_DATABASE_URL" in err
    assert "secret" not in err


def test_a_bad_api_port_exits_2_naming_the_variable(monkeypatch, capsys, tmp_path):
    monkeypatch.setenv("FRISCO_STORAGE_ROOT", str(tmp_path))
    monkeypatch.setenv("FRISCO_RABBITMQ_URL", "amqp://u:secret@h/")
    monkeypatch.setenv("FRISCO_DATABASE_URL", "postgresql://u:secret@h/db")
    monkeypatch.setenv("FRISCO_API_PORT", "not-a-port")
    assert main(["api"]) == 2
    err = capsys.readouterr().err
    assert "FRISCO_API_PORT" in err
    assert "Traceback" not in err
    assert "secret" not in err


def test_transcribe_needs_a_call_id():
    with pytest.raises(SystemExit) as exit_info:
        main(["transcribe"])
    assert exit_info.value.code == 2


def test_transcribe_without_storage_root_fails_clearly(monkeypatch, capsys):
    monkeypatch.delenv("FRISCO_STORAGE_ROOT", raising=False)
    assert main(["transcribe", "c1"]) == 2
    assert "FRISCO_STORAGE_ROOT" in capsys.readouterr().err


def test_module_runs_as_process():
    result = subprocess.run(
        [sys.executable, "-m", "frisco.entrypoints.cli", "api"],
        capture_output=True,
        text=True,
        check=False,
        env={"PATH": os.environ["PATH"]},
    )
    assert result.returncode == 2
    assert "FRISCO_STORAGE_ROOT" in result.stderr


def test_replay_reports_moved_messages(monkeypatch, capsys):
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


SECRET = "S3CRETpw"
CONFIG = Path(__file__).resolve().parents[1] / "config"


def _score_env(monkeypatch):
    monkeypatch.setenv("FRISCO_RABBITMQ_URL", "amqp://guest:guest@localhost/")
    monkeypatch.setenv("FRISCO_DATABASE_URL", "postgresql://u:p@localhost/db")
    monkeypatch.setenv("FRISCO_DAILY_MODEL_CALLS", "1")
    monkeypatch.setenv("FRISCO_DAILY_MODEL_TOKENS", "1")
    monkeypatch.setenv("GEMINI_API_KEY", "k")
    monkeypatch.setenv("GEMINI_MODEL", "m")


def _fake_gemini(monkeypatch):
    monkeypatch.setattr(GeminiScorer, "from_env", classmethod(lambda cls, *a, **k: object()))


@pytest.mark.parametrize(
    ("var", "message"),
    [
        ("FRISCO_RABBITMQ_URL", "FRISCO_RABBITMQ_URL is not set"),
        ("FRISCO_DATABASE_URL", "FRISCO_DATABASE_URL is not set"),
        ("FRISCO_DAILY_MODEL_CALLS", "FRISCO_DAILY_MODEL_CALLS"),
    ],
)
def test_score_with_a_missing_setting_exits_2_naming_it(monkeypatch, capsys, var, message):
    _score_env(monkeypatch)
    monkeypatch.delenv(var)
    assert main(["score"]) == 2
    assert message in capsys.readouterr().err


def test_score_consumes_the_score_queue(monkeypatch):
    seen: dict = {}

    class Conn:
        def channel(self):
            return "ch"

        def close(self):
            seen["closed"] = True

    _score_env(monkeypatch)
    _fake_gemini(monkeypatch)
    monkeypatch.setattr(queue, "connect", lambda: Conn())
    monkeypatch.setattr(queue, "declare", lambda ch: seen.setdefault("declared", ch))

    def fake_consume(ch, stage, handler, **kw):
        seen.update(stage=stage, kw=kw)
        return 1

    monkeypatch.setattr(queue, "consume", fake_consume)
    assert main(["score", "--max-messages", "1"]) == 0
    assert seen["stage"] == "score" and seen["declared"] == "ch" and seen["closed"]
    assert seen["kw"]["max_messages"] == 1


def test_score_handler_keeps_an_alias_competitor_mention_end_to_end():
    competitors = load_competitors(CONFIG / "competitors.toml")
    rubric = load_rubric(CONFIG / "rubrics" / "meddicc.toml")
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

        def insert_payload(self, call_id, body):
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
    def no_sdk(cls, *a, **k):
        raise ImportError("No module named google")

    _score_env(monkeypatch)
    monkeypatch.setattr(GeminiScorer, "from_env", classmethod(no_sdk))
    assert main(["score"]) == 2
    assert "google-genai" in capsys.readouterr().err


def test_score_connection_errors_name_the_type_only(monkeypatch, capsys):
    def bad_connect():
        raise ValueError(f"bad url amqp://u:{SECRET}@h")

    _score_env(monkeypatch)
    _fake_gemini(monkeypatch)
    monkeypatch.setattr(queue, "connect", bad_connect)
    assert main(["score"]) == 2
    err = capsys.readouterr().err
    assert "ValueError" in err and SECRET not in err

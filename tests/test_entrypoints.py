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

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


STUBS = ["api", "score"]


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

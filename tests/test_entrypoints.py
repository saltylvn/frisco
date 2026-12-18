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


@pytest.mark.parametrize("name", COMMANDS)
def test_each_entrypoint_is_a_stub_that_exits_zero(name, capsys):
    assert main([name]) == 0
    out = capsys.readouterr().out
    assert name in out
    assert "not implemented" in out


@pytest.mark.parametrize("name", COMMANDS)
def test_module_runs_as_process(name):
    result = subprocess.run(
        [sys.executable, "-m", "frisco.entrypoints.cli", name],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0
    assert "not implemented" in result.stdout

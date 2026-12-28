"""scripts/wait_shell_eval.sh stops a GUI run on a GNOME Shell that never answers."""

import os
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / "scripts" / "wait_shell_eval.sh"
TIMEOUT = "Error: Timeout was reached"


def run(tmp_path, *replies):
    """Run the script with a fake gdbus that gives one reply per call."""
    (tmp_path / "replies").write_text("".join(f"{r}\n" for r in replies))
    gdbus = tmp_path / "gdbus"
    gdbus.write_text(
        '#!/bin/sh\nhead -n1 "$REPLIES"\nsed -i 1d "$REPLIES"\n'
    )
    gdbus.chmod(0o755)
    (tmp_path / "session.env").write_text("")
    env = {
        **os.environ,
        "PATH": f"{tmp_path}:{os.environ['PATH']}",
        "REPLIES": str(tmp_path / "replies"),
        "SESSION_ENV": str(tmp_path / "session.env"),
        "RETRY_DELAY": "0",
    }
    # Fed on stdin, the way the workflow pipes it over SSH.
    with SCRIPT.open() as script:
        return subprocess.run(
            ["bash", "-s"], stdin=script, env=env, capture_output=True, text=True
        )


def test_confirmed_after_a_slow_start(tmp_path):
    result = run(tmp_path, TIMEOUT, "(true, '1')")

    assert result.returncode == 0
    assert "Shell.Eval confirmed" in result.stdout


def test_fails_when_every_call_times_out(tmp_path):
    result = run(tmp_path, *[TIMEOUT] * 5)

    assert result.returncode == 1
    assert "::error title=GNOME Shell not responding::" in result.stdout


@pytest.mark.parametrize(
    "replies",
    [["(false, '')"] * 5, [TIMEOUT] * 4 + ["(false, '')"]],
)
def test_shell_that_answers_without_eval_only_warns(tmp_path, replies):
    result = run(tmp_path, *replies)

    assert result.returncode == 0
    assert "WARNING: Shell.Eval not confirmed" in result.stdout


def test_workflow_runs_the_script():
    workflow = (REPO / ".github" / "workflows" / "e2e.yml").read_text()

    assert "$SSH 'bash -s' < scripts/wait_shell_eval.sh\n" in workflow
    assert "            scripts/wait_shell_eval.sh\n" in workflow  # sparse checkout

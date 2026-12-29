"""scripts/wait_shell_eval.sh stops a GUI run on a GNOME Shell that never answers."""

import os
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / "scripts" / "wait_shell_eval.sh"
TIMEOUT = "Error: Timeout was reached"
SAMPLE_THREADS = (
    "    TID STAT WCHAN                            COMMAND\n"
    "   4242 Sl   futex_wait_queue                 gnome-shell\n"
    "   4243 Sl   poll_schedule_timeout            gmain\n"
)
SAMPLE_STACKS = (
    "           PID: 4242 (gnome-shell)\n"
    "        Signal: 6 (ABRT)\n"
    "                Stack trace of thread 4242:\n"
    "                #0  0x00007f0000001234 futex_wait (libc.so.6)\n"
)


def _write_exe(path: Path, body: str) -> None:
    path.write_text(body)
    path.chmod(0o755)


def run(
    tmp_path,
    *replies,
    shell_pids="4242",
    coredump_fails=0,
    coredump_wait_attempts=3,
    ps_output=SAMPLE_THREADS,
    stacks_output=SAMPLE_STACKS,
):
    """Run the script with fake system tools so host GNOME Shell is never touched."""
    (tmp_path / "replies").write_text("".join(f"{r}\n" for r in replies))
    calls_log = tmp_path / "calls.log"
    calls_log.write_text("")
    stdin_log = tmp_path / "stdin.log"
    stdin_log.write_text("")
    coredump_counter = tmp_path / "coredump.count"
    coredump_counter.write_text("0\n")
    (tmp_path / "ps.out").write_text(ps_output)
    (tmp_path / "stacks.out").write_text(stacks_output)

    _write_exe(
        tmp_path / "gdbus",
        '#!/bin/sh\n'
        'head -n1 "$REPLIES"\n'
        'sed -i 1d "$REPLIES"\n',
    )
    _write_exe(
        tmp_path / "pgrep",
        '#!/bin/sh\n'
        'printf "pgrep %s\\n" "$*" >> "$CALLS_LOG"\n'
        'printf "pgrep:%s\\n" "$(readlink /proc/self/fd/0 2>/dev/null || true)" >> "$STDIN_LOG"\n'
        'if [ -n "$FAKE_SHELL_PIDS" ]; then\n'
        '  printf "%s\\n" "$FAKE_SHELL_PIDS"\n'
        '  exit 0\n'
        'fi\n'
        'exit 1\n',
    )
    _write_exe(
        tmp_path / "ps",
        '#!/bin/sh\n'
        'printf "ps %s\\n" "$*" >> "$CALLS_LOG"\n'
        'printf "ps:%s\\n" "$(readlink /proc/self/fd/0 2>/dev/null || true)" >> "$STDIN_LOG"\n'
        'cat "$FAKE_PS_OUT"\n',
    )
    _write_exe(
        tmp_path / "kill",
        '#!/bin/sh\n'
        'printf "kill %s\\n" "$*" >> "$CALLS_LOG"\n'
        'printf "kill:%s\\n" "$(readlink /proc/self/fd/0 2>/dev/null || true)" >> "$STDIN_LOG"\n'
        'exit 0\n',
    )
    _write_exe(
        tmp_path / "coredumpctl",
        '#!/bin/sh\n'
        'printf "coredumpctl %s\\n" "$*" >> "$CALLS_LOG"\n'
        'printf "coredumpctl:%s\\n" "$(readlink /proc/self/fd/0 2>/dev/null || true)" >> "$STDIN_LOG"\n'
        'count=$(cat "$COREDUMP_COUNTER")\n'
        'count=$((count + 1))\n'
        'printf "%s\\n" "$count" > "$COREDUMP_COUNTER"\n'
        'if [ "$count" -le "$COREDUMP_FAILS" ]; then\n'
        '  echo "No match found." >&2\n'
        '  exit 1\n'
        'fi\n'
        'cat "$FAKE_STACKS_OUT"\n',
    )
    _write_exe(
        tmp_path / "sudo",
        '#!/bin/sh\n'
        'printf "sudo %s\\n" "$*" >> "$CALLS_LOG"\n'
        'printf "sudo:%s\\n" "$(readlink /proc/self/fd/0 2>/dev/null || true)" >> "$STDIN_LOG"\n'
        'if [ "${1:-}" = "-n" ]; then\n'
        '  shift\n'
        'fi\n'
        'case "${1:-}" in\n'
        '  kill|coredumpctl)\n'
        '    cmd="$1"\n'
        '    shift\n'
        '    exec "$FAKE_BIN/$cmd" "$@"\n'
        '    ;;\n'
        '  *)\n'
        '    echo "unexpected sudo command: $*" >&2\n'
        '    exit 99\n'
        '    ;;\n'
        'esac\n',
    )

    (tmp_path / "session.env").write_text("")
    env = {
        **os.environ,
        "PATH": f"{tmp_path}:{os.environ['PATH']}",
        "FAKE_BIN": str(tmp_path),
        "REPLIES": str(tmp_path / "replies"),
        "CALLS_LOG": str(calls_log),
        "STDIN_LOG": str(stdin_log),
        "COREDUMP_COUNTER": str(coredump_counter),
        "COREDUMP_FAILS": str(coredump_fails),
        "COREDUMP_WAIT_ATTEMPTS": str(coredump_wait_attempts),
        "COREDUMP_WAIT_DELAY": "0",
        "FAKE_SHELL_PIDS": shell_pids,
        "FAKE_PS_OUT": str(tmp_path / "ps.out"),
        "FAKE_STACKS_OUT": str(tmp_path / "stacks.out"),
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
    assert (tmp_path / "calls.log").read_text() == ""


def test_fails_when_every_call_times_out(tmp_path):
    result = run(tmp_path, *[TIMEOUT] * 5)
    calls = (tmp_path / "calls.log").read_text().splitlines()

    assert result.returncode == 1
    assert "== gnome-shell 4242 threads ==" in result.stdout
    assert "futex_wait_queue" in result.stdout
    assert "== gnome-shell 4242 stacks ==" in result.stdout
    assert "Stack trace of thread 4242:" in result.stdout
    assert "::error title=GNOME Shell not responding::" in result.stdout
    assert result.stdout.index("Stack trace of thread 4242:") < result.stdout.index(
        "::error title=GNOME Shell not responding::"
    )
    assert f"pgrep -u {os.getuid()} -x gnome-shell" in calls
    assert "kill -ABRT 4242" in calls
    assert "coredumpctl info --no-pager 4242" in calls
    ps_idx = next(i for i, c in enumerate(calls) if c.startswith("ps "))
    kill_idx = calls.index("kill -ABRT 4242")
    coredump_idx = calls.index("coredumpctl info --no-pager 4242")
    assert ps_idx < kill_idx < coredump_idx


def test_waits_for_coredump_before_printing_stacks(tmp_path):
    result = run(
        tmp_path, *[TIMEOUT] * 5, coredump_fails=2, coredump_wait_attempts=5
    )
    calls = (tmp_path / "calls.log").read_text().splitlines()
    coredump_calls = [c for c in calls if c.startswith("coredumpctl ")]

    assert result.returncode == 1
    assert len(coredump_calls) == 3
    assert "Stack trace of thread 4242:" in result.stdout
    assert "::error title=GNOME Shell not responding::" in result.stdout


@pytest.mark.parametrize(
    ("kwargs", "expected_coredump_calls"),
    [
        ({"coredump_fails": 10, "coredump_wait_attempts": 3}, 3),
        ({"shell_pids": ""}, 0),
    ],
)
def test_still_fails_with_error_when_stack_collection_fails(
    tmp_path, kwargs, expected_coredump_calls
):
    result = run(tmp_path, *[TIMEOUT] * 5, **kwargs)
    calls = (tmp_path / "calls.log").read_text().splitlines()
    coredump_calls = [c for c in calls if c.startswith("coredumpctl ")]

    assert result.returncode == 1
    assert len(coredump_calls) == expected_coredump_calls
    assert "::error title=GNOME Shell not responding::" in result.stdout


def test_diagnostic_commands_do_not_read_script_stdin(tmp_path):
    result = run(tmp_path, *[TIMEOUT] * 5)
    stdin_entries = (tmp_path / "stdin.log").read_text().splitlines()

    assert result.returncode == 1
    assert stdin_entries
    for entry in stdin_entries:
        cmd, target = entry.split(":", 1)
        assert target == "/dev/null", f"{cmd} inherited stdin {target!r}"


@pytest.mark.parametrize(
    "replies",
    [
        ["(false, '')"] * 5,
        [TIMEOUT] * 4 + ["(false, '')"],
        ["Error: GDBus.Error:org.freedesktop.DBus.Error.ServiceUnknown"] * 5,
    ],
)
def test_shell_that_answers_without_eval_only_warns(tmp_path, replies):
    result = run(tmp_path, *replies)

    assert result.returncode == 0
    assert "WARNING: Shell.Eval not confirmed" in result.stdout
    assert (tmp_path / "calls.log").read_text() == ""


def test_workflow_runs_the_script():
    workflow = (REPO / ".github" / "workflows" / "e2e.yml").read_text()

    assert "$SSH 'bash -s' < scripts/wait_shell_eval.sh\n" in workflow
    assert "            scripts/wait_shell_eval.sh\n" in workflow  # sparse checkout

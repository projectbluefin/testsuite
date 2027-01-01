"""Coverage for the guest's piped AppArmor collector and canary."""

import os
from pathlib import Path
import subprocess

import pytest
import yaml


ROOT = Path(__file__).resolve().parents[2]
COLLECTOR = ROOT / "scripts" / "apparmor_collect_denials.sh"
CANARY = ROOT / "scripts" / "apparmor_canary.sh"

DENIED = 'audit: type=1400 audit(1.0:1): apparmor="DENIED" operation="open"'
KILLED = 'audit: type=1400 audit(1.0:3): apparmor="KILLED" operation="open"'
ALLOWED = 'audit: type=1400 audit(1.0:2): apparmor="ALLOWED" operation="open"'


def _run(tmp_path, script: str, commands: dict[str, str], *args: str):
    fakebin = tmp_path / "bin"
    fakebin.mkdir()
    for name, body in commands.items():
        executable = fakebin / name
        executable.write_text("#!/usr/bin/env bash\n" + body)
        executable.chmod(0o755)
    return subprocess.run(
        ["bash", "-s", "--", *args], input=script, text=True, capture_output=True,
        env={**os.environ, "PATH": f"{fakebin}:{os.environ['PATH']}"},
    )


def _collect(tmp_path, commands, *args, audit: dict[str, str] | None = None):
    for name, text in (audit or {}).items():
        (tmp_path / name).write_text(text)
    # Redirect only the guest's fixed audit-log path to the isolated fixture.
    script = COLLECTOR.read_text().replace("/var/log/audit/", f"{tmp_path}/")
    return _run(tmp_path, script, commands, *args)


def _emit(*lines: str) -> str:
    return "".join(f"echo '{line}'\n" for line in lines)


def test_collector_reads_audit_logs_journal_and_dmesg(tmp_path):
    result = _collect(
        tmp_path,
        {"journalctl": _emit("noise", "journal " + DENIED), "dmesg": _emit("dmesg " + DENIED)},
        audit={"audit.log": f"noise\nnew {DENIED}\n", "audit.log.1": f"old {DENIED}\n"},
    )
    assert result.returncode == 0
    assert result.stdout.splitlines() == [
        f"new {DENIED}", f"old {DENIED}", f"journal {DENIED}", f"dmesg {DENIED}",
    ]


@pytest.mark.parametrize("args, expected", [
    ((), [DENIED, KILLED]),
    (("--include-allowed",), [DENIED, KILLED, ALLOWED]),
])
def test_collector_prints_complain_records_only_on_request(tmp_path, args, expected):
    result = _collect(tmp_path, {"journalctl": _emit(DENIED, KILLED, ALLOWED), "dmesg": "exit 1\n"}, *args)
    assert result.returncode == 0
    assert result.stdout.splitlines() == expected


def test_collector_succeeds_with_no_denials(tmp_path):
    result = _collect(tmp_path, {"journalctl": _emit("noise"), "dmesg": _emit("noise")})
    assert (result.returncode, result.stdout) == (0, "")


def test_collector_fails_when_no_source_is_readable(tmp_path):
    result = _collect(tmp_path, {"journalctl": "exit 1\n", "dmesg": "exit 1\n"})
    assert result.returncode == 1
    assert "could be read" in result.stderr


def _canary(tmp_path, parser_body: str):
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    calls = tmp_path / "calls"
    script = CANARY.read_text().replace("/run/apparmor-canary", f"{run_dir}/apparmor-canary")
    result = _run(tmp_path, script, {
        "apparmor_parser": f'echo "$1" >>"{calls}"\ncp "${{@: -1}}" "{tmp_path}/profile"\n{parser_body}',
        "journalctl": "exit 0\n",
        "dmesg": "exit 0\n",
        "systemctl": "echo inactive\n",
        "sleep": "exit 0\n",
    })
    values = dict(line.split("=", 1) for line in result.stdout.splitlines())
    assert list(run_dir.iterdir()) == []
    return result, values, calls.read_text().split()


def test_canary_loads_then_removes_its_profile(tmp_path):
    result, values, calls = _canary(tmp_path, "")
    assert result.returncode == 0
    assert calls == ["--replace", "--remove"]
    assert (values["load_rc"], values["unload_rc"]) == ("0", "0")
    # The fake parser confines nothing, so the read succeeds and is reported.
    assert (values["canary_rc"], values["canary_output"]) == ("0", "canary")
    profile = (tmp_path / "profile").read_text()
    assert values["canary_target"] not in profile
    assert "deny" not in profile


def test_canary_reports_a_profile_that_will_not_load(tmp_path):
    result, values, calls = _canary(tmp_path, "echo 'parse error' >&2\nexit 1\n")
    assert result.returncode == 0
    assert calls == ["--replace"]
    assert (values["load_rc"], values["load_output"]) == ("1", "parse error")
    assert "canary_rc" not in values


def test_canary_fails_when_its_profile_stays_loaded(tmp_path):
    result, values, _ = _canary(tmp_path, '[[ $1 != --remove ]]\n')
    assert result.returncode == 1
    assert values["unload_rc"] == "1"


def test_allowlist_starts_empty():
    data = yaml.safe_load((ROOT / "apparmor_allowlist.yaml").read_text())
    assert data["allowed_denials"] == []
    assert data["baseline_profiles"]

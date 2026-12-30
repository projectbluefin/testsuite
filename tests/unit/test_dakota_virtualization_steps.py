"""Tests for the dx suite's Dakota virtualization checks.

The check scripts run for real in bash, against fake system commands that keep
their state in files, so the teardown is exercised and not just read.
"""

import importlib
import os
import subprocess
import sys
import types
from types import SimpleNamespace
from unittest.mock import patch

import pytest

# Fake commands. $STATE/units lists active units, $STATE/bridge and
# $STATE/guest exist while the network and the guest do, $STATE/users lists
# accounts. BREAK names one behaviour to break.
_FAKES = {
    "systemctl": r"""
case $1 in
  list-units) sed 's/$/ loaded active running x/' "$STATE/units" ;;
  start)
    shift
    [ "$BREAK" != start ] || exit 1
    for u in "$@"; do
      base=${u%.*}
      printf '%s\n' "$base.service" "$base.socket" "$base-ro.socket" "$base-admin.socket" >>"$STATE/units"
      [ "$base" != virtnetworkd ] || touch "$STATE/bridge"
    done
    sort -u -o "$STATE/units" "$STATE/units" ;;
  is-active) grep -qxF "$3" "$STATE/units" ;;
  stop)
    shift
    [ "$BREAK" != stop ] || exit 0
    for u in "$@"; do sed -i "/^$u\$/d" "$STATE/units"; done ;;
  show) [ "$3" = Result ] && echo success || echo virt-secret-init-encryption.service ;;
esac""",
    "stat": 'echo "root 600"',
    "journalctl": "exit 0",
    "ip": 'test -e "$STATE/bridge"',
    "virsh": r"""
echo "$*" >>"$STATE/virsh.log"
# Each URI is served by its own daemon.
case $2 in
  qemu:*) grep -qxF virtqemud.service "$STATE/units" || exit 1 ;;
  secret:*) grep -qxF virtsecretd.service "$STATE/units" || exit 1 ;;
esac
case $* in
  *net-destroy*) [ "$BREAK" = net ] || rm -f "$STATE/bridge" ;;
  *dominfo*) test -e "$STATE/guest" ;;
  *" destroy "*) [ "$BREAK" != destroy ] && rm "$STATE/guest" ;;
  *" create "*) cat >"$STATE/guest"; [ "$BREAK" != create ] ;;
  *"$BREAK"*) [ -z "$BREAK" ] ;;
esac""",
    "useradd": 'for u; do :; done; echo "$u" >>"$STATE/users"',
    "userdel": 'sed -i "/^$1\\$/d" "$STATE/users"',
    "getent": 'grep -xF "$2" "$STATE/users"',
}


def _steps():
    behave = types.ModuleType("behave")
    behave.step = lambda *_a, **_k: (lambda f: f)
    name = "tests.dx.features.steps.dakota_virtualization_steps"
    qecore = {"qecore": types.ModuleType("qecore"),
              "qecore.common_steps": types.ModuleType("qecore.common_steps")}
    with patch.dict(sys.modules, {"behave": behave, **qecore}):
        sys.modules.pop(name, None)
        return importlib.import_module(name)


@pytest.fixture
def run(tmp_path):
    bin_dir, state = tmp_path / "bin", tmp_path / "state"
    bin_dir.mkdir()
    state.mkdir()
    for name, body in _FAKES.items():
        path = bin_dir / name
        path.write_text(f"#!/bin/bash\n{body}\n")
        path.chmod(0o755)
    (state / "users").touch()

    def _run(body, broken="", units=()):
        (state / "units").write_text("".join(f"{u}\n" for u in units))
        env = {"PATH": f"{bin_dir}:{os.environ['PATH']}", "STATE": str(state), "BREAK": broken}
        return subprocess.run(["bash", "-c", _steps()._PRELUDE + body], env=env,
                              capture_output=True, text=True, timeout=60)

    _run.state = state
    return _run


def test_daemon_check_leaves_no_units_and_no_network(run):
    result = run(_steps()._DAEMONS)
    assert result.returncode == 0, result.stdout + result.stderr
    assert (run.state / "units").read_text() == ""
    assert not (run.state / "bridge").exists()


def test_units_and_network_that_were_already_there_stay(run):
    before = ("virtnetworkd.service", "virtnetworkd.socket")
    (run.state / "bridge").touch()
    result = run(_steps()._DAEMONS, units=before)
    assert result.returncode == 0, result.stdout + result.stderr
    assert (run.state / "units").read_text().split() == list(before)
    assert (run.state / "bridge").exists()


@pytest.mark.parametrize("broken, message", [
    ("start", "virtqemud did not start"),
    ("nodedev-list", "virsh nodedev-list failed"),
    ("libvirt-sock", "virtproxyd did not reach virtqemud"),
    ("net", "default network is still up"),
    ("stop", "units still running"),
])
def test_daemon_check_reports_what_is_broken(run, broken, message):
    result = run(_steps()._DAEMONS, broken)
    assert result.returncode == 1
    assert message in result.stdout


@pytest.mark.parametrize("broken", ["", "create"])
def test_the_guest_is_destroyed_even_when_the_check_fails(run, broken):
    # There is no guest process here, so the owner check always fails.
    result = run(_steps()._GUEST, broken)
    assert result.returncode != 0
    assert not (run.state / "guest").exists()
    assert (run.state / "units").read_text() == ""


def test_a_guest_that_cannot_be_destroyed_is_reported(run):
    result = run(_steps()._GUEST, "destroy")
    assert "could not undo its changes" in result.stdout


def test_polkit_accounts_are_removed_when_the_check_fails(run):
    # The rules file may be missing here; either way the trap must clean up.
    body = _steps()._POLKIT.replace("test -s /usr", "true || test -s /usr")
    result = run(body, "start")
    assert "virtqemud did not start" in result.stdout
    assert (run.state / "users").read_text() == ""


@pytest.mark.parametrize("broken, rc", [("", 0), ("secret-list", 1)])
def test_secret_check_asks_the_only_daemon_it_started(run, tmp_path, broken, rc):
    key = tmp_path / "key"
    key.write_text("key")
    body = _steps()._SECRETS.replace(
        "/var/lib/libvirt/secrets/secrets-encryption-key", str(key))
    result = run(body, broken)
    assert result.returncode == rc, result.stdout + result.stderr
    assert ("virtsecretd does not answer" in result.stdout) == bool(broken)
    assert (run.state / "units").read_text() == ""


@pytest.mark.parametrize("body", ["_DAEMONS", "_GUEST", "_POLKIT", "_HELPERS", "_SECRETS"])
def test_scripts_parse(body):
    steps = _steps()
    subprocess.run(["bash", "-n", "-c", steps._PRELUDE + getattr(steps, body)], check=True)


# --- when the checks apply -------------------------------------------------

def _check(image, answer=None):
    """Run a step against ``image``; return its skip reasons and SSH calls."""
    steps = _steps()
    skipped, calls = [], []

    def ssh(argv, **_kwargs):
        calls.append(argv)
        return answer

    context = SimpleNamespace(
        config=SimpleNamespace(userdata={"image": image}),
        scenario=SimpleNamespace(skip=skipped.append),
    )
    with patch.dict(os.environ), patch.object(steps.subprocess, "run", side_effect=ssh):
        os.environ.pop("BASE_IMAGE", None)
        os.environ.pop("IMAGE", None)
        steps.helpers_run(context)
    return skipped, calls


def _answer(rc, stdout):
    return SimpleNamespace(returncode=rc, stdout=stdout, stderr="")


def test_other_images_skip_without_an_ssh_call():
    skipped, calls = _check("ghcr.io/projectbluefin/bluefin:testing")
    assert skipped and not calls


@pytest.mark.parametrize("stdout, skips", [
    ("SKIP: modular Dakota host without the virtualization extension\n", 1),
    ("virtiofsd 1.15.0\n", 0),
])
def test_dakota_runs_the_check_and_honours_its_skip(stdout, skips):
    skipped, calls = _check("ghcr.io/projectbluefin/dakota:testing", _answer(0, stdout))
    assert len(skipped) == skips and len(calls) == 1


def test_a_failed_check_fails_the_step_with_its_output():
    with pytest.raises(AssertionError, match="FAIL: reason"):
        _check("ghcr.io/projectbluefin/dakota:testing", _answer(1, "FAIL: reason"))


@pytest.mark.parametrize("catalog, programs, skips", [
    (True, False, True), (True, True, False), (False, False, False), (False, True, False),
])
def test_only_a_modular_host_without_the_programs_skips(tmp_path, catalog, programs, skips):
    for name in ["dakota-catalog"] * catalog + ["virtqemud", "qemu-img"] * programs:
        (tmp_path / name).write_text("#!/bin/sh\n")
        (tmp_path / name).chmod(0o755)
    script = _steps()._SKIP_WITHOUT_EXTENSION.replace(
        "/usr/libexec/dakota-catalog", str(tmp_path / "dakota-catalog"))
    result = subprocess.run(["/bin/bash", "-c", script + "echo ran"],
                            env={"PATH": str(tmp_path)}, capture_output=True, text=True)
    assert result.stdout.startswith("SKIP: " if skips else "ran")

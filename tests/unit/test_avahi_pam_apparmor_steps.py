"""Logic checks for avahi_pam_apparmor_steps.py; no AppArmor kernel is involved."""
import subprocess
import sys
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

PASSWORD = "unit-secret"


@pytest.fixture
def steps(monkeypatch):
    from tests.security.features.steps import avahi_pam_apparmor_steps as module

    monkeypatch.setattr(module, "run_ssh", Mock(return_value=("", 0)))
    return module


@pytest.fixture
def context():
    return SimpleNamespace(
        add_cleanup=Mock(), last_ssh_result=None, vm_ip="192.0.2.1",
        config=SimpleNamespace(userdata={}), scenario=Mock(), auth_password=PASSWORD,
    )


def _replies(steps, *outputs):
    steps.run_ssh.side_effect = [(out, 0) for out in outputs]


def _run_cleanup(call):
    call.args[0](*call.args[1:])


@pytest.mark.parametrize("image,skipped", [
    ("ghcr.io/projectbluefin/dakota:testing", False),
    ("ghcr.io/projectbluefin/utah:testing", True),
    ("", True),
])
def test_only_a_dakota_vm_runs(steps, context, monkeypatch, image, skipped):
    monkeypatch.setattr(steps, "image_under_test", lambda userdata: image)
    monkeypatch.setattr(steps, "in_container_lane", lambda: False)
    steps.require_dakota_vm(context)
    assert context.scenario.skip.called is skipped


def test_denial_after_the_cursor_fails_the_cleanup(steps, context):
    _replies(steps, 'apparmor="STATUS"', "line\n-- cursor: s=a;i=1",
             'apparmor="STATUS"\naudit: apparmor="DENIED" profile="unix-chkpwd"')
    steps.watch_denials(context)
    with pytest.raises(AssertionError, match="unix-chkpwd"):
        _run_cleanup(context.add_cleanup.call_args)
    assert "--after-cursor=" in steps.run_ssh.call_args.args[1]
    assert "s=a;i=1" in steps.run_ssh.call_args.args[1]


def test_journal_without_apparmor_records_fails(steps, context):
    steps.run_ssh.return_value = ("", 1)
    with pytest.raises(AssertionError):
        steps.watch_denials(context)
    context.add_cleanup.assert_not_called()


def test_masked_avahi_is_reported(steps, context):
    _replies(steps, "masked\ninactive")
    with pytest.raises(AssertionError, match="is masked"):
        steps.restart_avahi(context)


def test_avahi_is_stopped_again_only_if_it_was_not_running(steps, context):
    _replies(steps, "loaded\nactive", "loaded\ninactive", "")
    steps.restart_avahi(context)
    assert context.add_cleanup.call_args.args[-1] == "systemctl stop avahi-daemon.service"


@pytest.mark.parametrize("labels", ["", "unconfined", "avahi-daemon (enforce)\nunconfined",
                                    "avahi-daemon (complain)"])
def test_unconfined_avahi_fails(steps, context, labels):
    _replies(steps, labels)
    with pytest.raises(AssertionError):
        steps.avahi_label(context, "avahi-daemon (enforce)")


BROWSED = '=;eth0;IPv4;aa-1;_aa-probe._tcp;local;dakota.local;10.0.2.15;4242;"x"'


def test_mdns_resolves_the_browsed_host(steps, context):
    _replies(steps, BROWSED, "dakota.local\t10.0.2.15")
    steps.mdns_browse_and_resolve(context)
    assert "avahi-resolve -n dakota.local" in steps.run_ssh.call_args.args[1]


def test_mdns_resolve_failure_with_exit_zero_fails(steps, context):
    _replies(steps, BROWSED, "")
    with pytest.raises(AssertionError, match="Could not resolve"):
        steps.mdns_browse_and_resolve(context)


@pytest.mark.parametrize("profiles,ok", [
    ("dnsmasq (enforce)\nunix-chkpwd (enforce)", True),
    ("unix-chkpwd (complain)", False),
    ("other-unix-chkpwd (enforce)", False),
    ("", False),
])
def test_profile_must_be_enforced(steps, context, profiles, ok):
    _replies(steps, profiles)
    if ok:
        steps.profile_enforced(context, "unix-chkpwd")
    else:
        with pytest.raises(AssertionError):
            steps.profile_enforced(context, "unix-chkpwd")


def test_password_goes_to_stdin_only(steps, context, monkeypatch):
    run = Mock(return_value=SimpleNamespace(returncode=0, stdout="uid=1001 pam=0\n", stderr=""))
    monkeypatch.setattr(steps.subprocess, "run", run)
    steps.pam_accepts(context)
    assert run.call_args.kwargs["input"] == f"{PASSWORD}\n"
    assert not any(PASSWORD in arg for arg in run.call_args.args[0])


@pytest.mark.parametrize("output", ["uid=0 pam=0", "uid=1001 pam=7", "Traceback"])
def test_pam_must_succeed_without_root(steps, context, monkeypatch, output):
    monkeypatch.setattr(steps, "_with_password", lambda *args, **kwargs: output)
    with pytest.raises(AssertionError):
        steps.pam_accepts(context)


def test_accepting_a_wrong_password_fails(steps, context, monkeypatch):
    monkeypatch.setattr(steps, "_with_password", lambda *args, **kwargs: "uid=1001 pam=0")
    with pytest.raises(AssertionError, match="wrong password"):
        steps.pam_refuses(context)


@pytest.mark.parametrize("output", ["ran-as=0 prompted=False exit=0", "prompted=True exit=1",
                                    "ran-as=1001 prompted=True exit=0"])
def test_sudo_needs_a_prompt_and_root(steps, context, monkeypatch, output):
    _replies(steps, "sudo-rs 0.2.16")
    monkeypatch.setattr(steps, "_with_password", lambda *args, **kwargs: output)
    with pytest.raises(AssertionError):
        steps.sudo_with_password(context)


# Refuses to run without a terminal, as shadow's su does.
PROMPT = 'test -t 0 || exit 3; printf "Password: "; read -r p; test "$p" = unit-secret && echo ran-as=me'


@pytest.mark.parametrize("password,expected", [
    (PASSWORD, ["ran-as=me", "prompted=True exit=0"]),
    ("wrong", ["prompted=True exit=1"]),
])
def test_terminal_probe_answers_a_real_prompt(steps, password, expected):
    result = subprocess.run(
        [sys.executable, "-I", "-c", steps.AUTH_PROBE, "tty", "bash", "-c", PROMPT],
        input=f"{password}\n", capture_output=True, text=True, timeout=30, check=True,
    )
    for line in expected:
        assert line in result.stdout

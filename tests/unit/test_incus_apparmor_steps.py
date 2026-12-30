"""Unit tests for the Incus AppArmor steps and the security suite's Dakota gate."""

from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from tests.security.features import environment
from tests.security.features.steps import incus_apparmor_steps as steps

PROFILE = "incus-c1_</var/lib/incus>"


def _fake_vm(monkeypatch, replies):
    """Answer each SSH command with the first reply whose key it contains."""
    commands = []

    def run_ssh(context, command, timeout=60):
        commands.append(command)
        context.last_ssh_result = SimpleNamespace(stderr="")
        for key, reply in replies.items():
            if key in command:
                return reply if isinstance(reply, tuple) else (reply, 0)
        return "", 0

    monkeypatch.setattr(steps, "run_ssh", run_ssh)
    return commands


def test_failed_command_fails_the_step(monkeypatch):
    _fake_vm(monkeypatch, {"restart": ("", 1)})
    with pytest.raises(AssertionError, match="exited 1"):
        steps.restart_incus(MagicMock())


def test_audit_position_is_the_journal_cursor(monkeypatch):
    _fake_vm(monkeypatch, {"show-cursor": "-- cursor: s=ab;i=1"})
    context = MagicMock()
    steps.record_audit_position(context)
    assert context.apparmor_cursor == "s=ab;i=1"


def test_missing_journal_cursor_fails(monkeypatch):
    _fake_vm(monkeypatch, {})
    with pytest.raises(AssertionError, match="no cursor"):
        steps.record_audit_position(MagicMock())


def _journal(monkeypatch, whole_boot, since_cursor):
    return _fake_vm(monkeypatch, {"--after-cursor": since_cursor, "journalctl": whole_boot})


STATUS = 'AVC apparmor="STATUS" operation="profile_load"'
DENIED = 'AVC apparmor="DENIED" operation="mount"'


def test_no_denials_passes(monkeypatch):
    commands = _journal(monkeypatch, STATUS, STATUS)
    steps.no_denials_since_position(SimpleNamespace(apparmor_cursor="s=ab;i=1"))
    assert "s=ab;i=1" in commands[-1]


def test_denial_fails(monkeypatch):
    _journal(monkeypatch, STATUS, f"{STATUS}\n{DENIED}")
    with pytest.raises(AssertionError, match='operation="mount"'):
        steps.no_denials_since_position(SimpleNamespace(apparmor_cursor="c"))


def test_journal_without_apparmor_records_fails(monkeypatch):
    _journal(monkeypatch, "", "")
    with pytest.raises(AssertionError, match="no AppArmor records"):
        steps.no_denials_since_position(SimpleNamespace(apparmor_cursor="c"))


def test_unreadable_journal_fails(monkeypatch):
    _fake_vm(monkeypatch, {"journalctl": ("", 1)})
    with pytest.raises(AssertionError, match="exited 1"):
        steps.no_denials_since_position(SimpleNamespace(apparmor_cursor="c"))


def test_dnsmasq_label(monkeypatch):
    label = "incus_dnsmasq-incusbr0_</var/lib/incus> (enforce)"
    _fake_vm(monkeypatch, {"pgrep": "42", "/proc/42/": label})
    steps.dnsmasq_is_confined(MagicMock(), "incusbr0")


@pytest.mark.parametrize(
    "pids, label, message",
    [
        ("42", "unconfined", "runs as 'unconfined'"),
        ("42\n43", "", "Expected one dnsmasq"),
    ],
)
def test_dnsmasq_unconfined_or_ambiguous_fails(monkeypatch, pids, label, message):
    _fake_vm(monkeypatch, {"pgrep": pids, "/proc/": label})
    with pytest.raises(AssertionError, match=message):
        steps.dnsmasq_is_confined(MagicMock(), "incusbr0")


@pytest.mark.parametrize(
    "loaded, label",
    [
        (f"{PROFILE} (complain)", f"{PROFILE} (complain)"),
        ("other (enforce)", f"{PROFILE} (enforce)"),
        (f"{PROFILE} (enforce)", "unconfined"),
    ],
)
def test_container_not_enforced_fails(monkeypatch, loaded, label):
    _fake_vm(monkeypatch, {steps.LOADED_PROFILES: loaded, "incus list": label})
    with pytest.raises(AssertionError):
        steps.container_profile_enforced(MagicMock(), "c1")


def test_container_enforced_with_stacked_label(monkeypatch):
    stacked = f"{PROFILE}//&:incus-c1_<var-lib-incus>:unconfined (enforce)"
    _fake_vm(monkeypatch, {steps.LOADED_PROFILES: f"{PROFILE} (enforce)", "incus list": stacked})
    steps.container_profile_enforced(MagicMock(), "c1")


def test_profile_left_behind_fails(monkeypatch):
    _fake_vm(monkeypatch, {steps.LOADED_PROFILES: f"{PROFILE} (enforce)"})
    with pytest.raises(AssertionError, match="still loaded"):
        steps.container_profile_removed(MagicMock(), "c1")


def test_nesting_launch_sets_the_key_and_registers_cleanup(monkeypatch):
    commands = _fake_vm(monkeypatch, {"config get": "true"})
    context = MagicMock()
    steps.launch_nesting_container(context, "c1")
    assert any("-c security.nesting=true" in command for command in commands)
    context.add_cleanup.assert_called_once_with(steps._delete_container, context, "c1")


LXC_NAMES = (*steps.LXC_PROFILES, "lxc-container-default-with-nesting")


def test_lxc_profiles_enforced(monkeypatch):
    _fake_vm(monkeypatch, {steps.LOADED_PROFILES: "\n".join(f"{n} (enforce)" for n in LXC_NAMES)})
    steps.lxc_profiles_enforced(MagicMock())


@pytest.mark.parametrize("broken", LXC_NAMES)
def test_lxc_profile_in_complain_mode_fails(monkeypatch, broken):
    loaded = "\n".join(f"{n} ({'complain' if n == broken else 'enforce'})" for n in LXC_NAMES)
    _fake_vm(monkeypatch, {steps.LOADED_PROFILES: loaded})
    with pytest.raises(AssertionError, match=broken):
        steps.lxc_profiles_enforced(MagicMock())


@pytest.mark.parametrize(
    "image, skipped",
    [("ghcr.io/projectbluefin/dakota:testing", False), ("ghcr.io/projectbluefin/bluefin:testing", True)],
)
def test_dakota_only_scenarios_skip_elsewhere(monkeypatch, image, skipped):
    monkeypatch.setenv("BASE_IMAGE", image)
    context = MagicMock()
    context.config.userdata = {}
    environment.before_all(context)
    scenario = MagicMock(effective_tags=["security", "apparmor", "dakota_only"])
    environment.before_scenario(context, scenario)
    assert scenario.skip.called is skipped

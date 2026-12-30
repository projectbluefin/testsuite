"""Regression checks for the guest probes without a Podman host."""

from types import SimpleNamespace
from unittest.mock import Mock

import pytest


@pytest.fixture
def probes(monkeypatch):
    from tests.security.features.steps import podman_apparmor_steps as steps

    commands = Mock()
    monkeypatch.setattr(steps, "_checked", commands)
    context = SimpleNamespace(
        scenario=SimpleNamespace(tags=[]),
        add_cleanup=Mock(),
        probe_name="probe",
        probe_image="localhost/probe:latest",
    )
    return steps, context, commands


def test_audit_covers_failed_run_and_cleanup(probes):
    steps, context, commands = probes
    commands.side_effect = [
        'apparmor="STATUS"',
        "-- cursor: s=boot;i=42",
        "unconfined",
        "",
        'apparmor="DENIED" operation="userns_create"',
    ]
    steps.monitor_denials(context)
    with pytest.raises(AssertionError, match="unconfined"):
        steps.confined(context)

    cleanup, audit = reversed(context.add_cleanup.call_args_list)
    cleanup.args[0](*cleanup.args[1:])
    assert "podman rm" in commands.call_args.args[1]
    with pytest.raises(AssertionError, match="userns_create"):
        audit.args[0](*audit.args[1:])
    assert "--after-cursor='s=boot;i=42'" in commands.call_args.args[1]


@pytest.mark.parametrize("journal", [[""], ['apparmor="STATUS"', "no cursor"]])
def test_missing_audit_evidence_fails(probes, journal):
    steps, context, commands = probes
    commands.side_effect = journal
    with pytest.raises(AssertionError):
        steps.monitor_denials(context)


@pytest.mark.parametrize(
    "saved,live,after",
    [
        ("", "", ""),
        ("/sys/fs/selinux", "2 1 0:1 / /sys/fs/selinux ro", "/sys/fs/selinux"),
        ("/sys/fs/selinux", "", ""),
    ],
)
def test_legacy_start_requires_saved_bind_but_no_live_mount(probes, saved, live, after):
    steps, context, commands = probes
    commands.side_effect = ["id", saved, f"1 0 0:1 / /sys ro\n{live}".strip(), after]
    with pytest.raises(AssertionError):
        steps.legacy_start(context)
    assert "podman rm" in context.add_cleanup.call_args.args[-1]

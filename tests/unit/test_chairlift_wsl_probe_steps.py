"""Unit tests for tests/chairlift/features/steps/wsl_probe_steps.py."""
from __future__ import annotations

import subprocess
import sys
import types
from types import SimpleNamespace
from unittest.mock import patch

import pytest


def _import_module():
    behave_stub = types.ModuleType("behave")
    behave_stub.step = lambda *a, **kw: (lambda f: f)
    sys.modules["behave"] = behave_stub
    for key in list(sys.modules):
        if "chairlift.features.steps" in key or key == "steps" or key.startswith("steps."):
            del sys.modules[key]
    import tests.chairlift.features.steps.wsl_probe_steps as m  # noqa: PLC0415
    return m


with patch.dict(sys.modules):
    m = _import_module()
base = m.base


def _context():
    return SimpleNamespace(config=SimpleNamespace(userdata={}))


def test_parse_probe_when_kvm_and_nsl_present():
    raw = "\n".join([
        "__KVM_BEGIN__",
        "crw-rw---- 1 root kvm 10, 232 Dec  4 09:32 /dev/kvm",
        "__KVM_RC__=0",
        "__CPUINFO_VMX_SVM__=4",
        "__NSL_BIN__=/home/linuxbrew/.linuxbrew/bin/nsl",
        "__NSL_DOCTOR_BEGIN__",
        "OK   /dev/kvm is readable",
        "OK   CPU virtualization=enabled",
        "__NSL_DOCTOR_RC__=0",
        "__PROBE_DONE__=yes",
    ])
    probe = m.parse_wsl_nested_vm_probe(raw)
    assert probe == {
        "kvm_rc": "0",
        "kvm_ls": "crw-rw---- 1 root kvm 10, 232 Dec 4 09:32 /dev/kvm",
        "vmx_svm": "4",
        "nsl_bin": "/home/linuxbrew/.linuxbrew/bin/nsl",
        "nsl_doctor_rc": "0",
        "nsl_doctor": "OK /dev/kvm is readable | OK CPU virtualization=enabled",
    }
    line = m.format_wsl_evidence(probe)
    assert line.startswith("CHAIRLIFT wsl: ")
    assert "\n" not in line
    assert "dev_kvm=(rc=0) crw-rw---- 1 root kvm 10, 232 Dec 4 09:32 /dev/kvm" in line
    assert "cpuinfo_vmx_svm=4" in line
    assert "nsl=/home/linuxbrew/.linuxbrew/bin/nsl" in line
    assert "nsl_doctor=(rc=0) OK /dev/kvm is readable | OK CPU virtualization=enabled" in line


def test_parse_probe_when_kvm_missing_and_nsl_absent():
    raw = "\n".join([
        "__KVM_BEGIN__",
        "ls: cannot access '/dev/kvm': No such file or directory",
        "__KVM_RC__=2",
        "__CPUINFO_VMX_SVM__=0",
        "__NSL_BIN__=",
        "__NSL_DOCTOR_BEGIN__",
        "__NSL_DOCTOR_RC__=absent",
        "__PROBE_DONE__=yes",
    ])
    probe = m.parse_wsl_nested_vm_probe(raw)
    assert probe["kvm_rc"] == "2"
    assert "No such file or directory" in probe["kvm_ls"]
    assert probe["vmx_svm"] == "0"
    assert probe["nsl_bin"] == ""
    assert probe["nsl_doctor_rc"] == "absent"
    line = m.format_wsl_evidence(probe)
    assert line == (
        "CHAIRLIFT wsl: dev_kvm=(rc=2) ls: cannot access '/dev/kvm': "
        "No such file or directory; cpuinfo_vmx_svm=0; "
        "nsl=not installed; nsl_doctor=not installed"
    )


def test_parse_probe_when_nsl_doctor_fails_with_empty_output():
    raw = "\n".join([
        "__KVM_BEGIN__",
        "crw-rw---- 1 root kvm 10, 232 Dec  4 09:32 /dev/kvm",
        "__KVM_RC__=0",
        "__CPUINFO_VMX_SVM__=0",
        "__NSL_BIN__=/usr/bin/nsl",
        "__NSL_DOCTOR_BEGIN__",
        "__NSL_DOCTOR_RC__=1",
        "__PROBE_DONE__=yes",
    ])
    probe = m.parse_wsl_nested_vm_probe(raw)
    line = m.format_wsl_evidence(probe)
    assert "nsl=/usr/bin/nsl; nsl_doctor=(rc=1) (no output)" in line


def test_parse_probe_rejects_incomplete_output():
    with pytest.raises(AssertionError, match="incomplete"):
        m.parse_wsl_nested_vm_probe("__KVM_BEGIN__\n__KVM_RC__=2\n")


def test_step_runs_probe_over_ssh_and_prints_evidence(monkeypatch, capsys):
    captured = {}
    sample = "\n".join([
        "__KVM_BEGIN__",
        "ls: cannot access '/dev/kvm': No such file or directory",
        "__KVM_RC__=2",
        "__CPUINFO_VMX_SVM__=0",
        "__NSL_BIN__=/usr/bin/nsl",
        "__NSL_DOCTOR_BEGIN__",
        "MISSING KVM device",
        "__NSL_DOCTOR_RC__=1",
        "__PROBE_DONE__=yes",
    ])

    def fake_ssh(context, cmd, timeout=60):
        captured["cmd"] = cmd
        captured["timeout"] = timeout
        return sample, 0

    monkeypatch.setattr(base, "run_ssh", fake_ssh)
    ctx = _context()
    m.record_wsl_nested_vm_readiness(ctx)

    assert "ls -l /dev/kvm" in captured["cmd"]
    assert "grep -c -E 'vmx|svm' /proc/cpuinfo" in captured["cmd"]
    assert "nsl" in captured["cmd"]
    assert "doctor" in captured["cmd"]
    assert base.BREW_PREFIX in captured["cmd"]
    assert captured["timeout"] == m.WSL_PROBE_TIMEOUT
    assert ctx.chairlift_wsl_probe["nsl_doctor"] == "MISSING KVM device"

    out = capsys.readouterr().out.strip().splitlines()
    assert len(out) == 1
    assert out[0].startswith("CHAIRLIFT wsl: ")
    assert "nsl_doctor=(rc=1) MISSING KVM device" in out[0]


def test_step_fails_when_ssh_returns_nonzero(monkeypatch):
    monkeypatch.setattr(base, "run_ssh", lambda ctx, cmd, timeout=60: ("ssh failed", 255))
    with pytest.raises(AssertionError, match="rc=255"):
        m.record_wsl_nested_vm_readiness(_context())


def test_probe_shell_command_executes_cleanly_in_bash():
    """Execute WSL_NESTED_VM_PROBE locally in bash to verify shell syntax and parsing."""
    res = subprocess.run(
        ["bash", "-c", m.WSL_NESTED_VM_PROBE],
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )
    assert res.returncode == 0, f"stderr={res.stderr}"
    probe = m.parse_wsl_nested_vm_probe(res.stdout)
    line = m.format_wsl_evidence(probe)
    assert line.startswith("CHAIRLIFT wsl: ")
    assert "\n" not in line


def test_probe_shell_command_runs_nsl_doctor_and_handles_missing_trailing_newline(tmp_path):
    """Real bash run with a stub nsl returning multiline output and non-zero rc."""
    nsl = tmp_path / "nsl"
    nsl.write_text("#!/bin/sh\nprintf 'OK cpu\\nMISSING kvm'\nexit 1\n", encoding="utf-8")
    nsl.chmod(0o755)
    env = {"PATH": f"{tmp_path}:/usr/bin:/bin"}
    res = subprocess.run(
        ["bash", "-c", m.WSL_NESTED_VM_PROBE],
        capture_output=True,
        text=True,
        env=env,
        check=False,
        timeout=30,
    )
    assert res.returncode == 0, f"stderr={res.stderr}"
    probe = m.parse_wsl_nested_vm_probe(res.stdout)
    assert probe["nsl_bin"] == str(nsl)
    assert probe["nsl_doctor_rc"] == "1"
    assert probe["nsl_doctor"] == "OK cpu | MISSING kvm"
    line = m.format_wsl_evidence(probe)
    assert line.startswith("CHAIRLIFT wsl: ")
    assert "\n" not in line
    assert f"nsl={nsl}; nsl_doctor=(rc=1) OK cpu | MISSING kvm" in line

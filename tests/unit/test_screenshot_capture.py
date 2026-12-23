"""Unit coverage for the capture path of tests/shared/screenshot.py.

tests/unit/test_screenshot.py covers the pure helpers (``_safe_fragment``,
``_screenshot_path``, ``_flatpak_installed``). This module covers the capture
path itself, which every GNOME GUI suite depends on for failure artifacts:

* ``_ssh_run``          — SSH argv construction from the VM env vars
* ``_take_screenshot_via_ssh`` — grim → gnome-screenshot → gdbus fallback chain
* ``_gdbus_screenshot`` — container (SSH) vs on-VM (local gdbus) routing
* ``take_screenshot``   — stale-file removal and the materialization wait loop
* ``take_app_screenshot`` — launcher selection and process teardown
* ``take_fastfetch_screenshot`` — terminal selection and no-terminal fallback
"""

import subprocess
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from tests.shared import screenshot


def _completed(returncode=0, stdout="", stderr=""):
    return SimpleNamespace(returncode=returncode, stdout=stdout, stderr=stderr)


# ── _ssh_run ─────────────────────────────────────────────────────────────────


def test_ssh_run_builds_argv_from_vm_environment(monkeypatch):
    monkeypatch.setenv("SSH_KEY", "/keys/id_test")
    monkeypatch.setenv("VM_IP", "10.0.0.5")
    monkeypatch.setenv("VM_USER", "tester")
    monkeypatch.setenv("SSH_PORT", "2222")

    with patch("tests.shared.screenshot.subprocess.run", return_value=_completed()) as run_mock:
        screenshot._ssh_run("echo hi", timeout=7)

    argv = run_mock.call_args.args[0]
    # The contract is where the command runs and what runs there, not the
    # option list: ssh_config owns the flags and may reorder them.
    assert argv[0] == "ssh"
    assert argv[-1] == "echo hi"
    assert "tester@10.0.0.5" in argv
    # SSH_KEY and SSH_PORT overrides must actually reach the connection.
    assert "/keys/id_test" in argv
    assert "2222" in argv
    assert run_mock.call_args.kwargs["timeout"] == 7
    assert run_mock.call_args.kwargs["capture_output"] is True


def test_ssh_run_falls_back_to_default_vm_identity(monkeypatch):
    for var in ("SSH_KEY", "VM_IP", "VM_USER", "SSH_PORT"):
        monkeypatch.delenv(var, raising=False)

    with patch("tests.shared.screenshot.subprocess.run", return_value=_completed()) as run_mock:
        screenshot._ssh_run("true")

    argv = run_mock.call_args.args[0]
    # With no VM_* overrides the helper must still target the default VM
    # identity on the default port. The literal key path is a default value,
    # not a behaviour, so it is deliberately not pinned here.
    assert "bluefin-test@127.0.0.1" in argv
    assert "22" in argv


# ── _take_screenshot_via_ssh fallback chain ──────────────────────────────────


def test_via_ssh_returns_on_first_grim_success(monkeypatch):
    calls = []

    def fake_ssh(cmd, timeout=15):
        calls.append(cmd)
        return _completed(0)

    monkeypatch.setattr(screenshot, "_ssh_run", fake_ssh)

    assert screenshot._take_screenshot_via_ssh("/tmp/out.png") is True
    # grim is tried first and, on success, nothing after it runs.
    assert "grim" in calls[0]
    assert not any("gnome-screenshot" in c or "gdbus" in c for c in calls)
    # The remote command must source the session env or Wayland vars are absent.
    assert "/tmp/session.env" in calls[0]


def test_via_ssh_falls_back_to_gnome_screenshot_when_grim_missing(monkeypatch):
    calls = []

    def fake_ssh(cmd, timeout=15):
        calls.append(cmd)
        if "grim" in cmd:
            return _completed(127, stderr="bash: grim: command not found")
        return _completed(0)

    monkeypatch.setattr(screenshot, "_ssh_run", fake_ssh)

    assert screenshot._take_screenshot_via_ssh("/tmp/out.png") is True
    # grim is attempted first, then gnome-screenshot picks the capture up.
    assert "grim" in calls[0]
    assert any("gnome-screenshot -f" in c for c in calls[1:])


def test_via_ssh_quotes_paths_with_spaces(monkeypatch):
    calls = []

    def fake_ssh(cmd, timeout=15):
        calls.append(cmd)
        return _completed(0)

    monkeypatch.setattr(screenshot, "_ssh_run", fake_ssh)

    screenshot._take_screenshot_via_ssh("/tmp/a b/out.png")

    assert "'/tmp/a b/out.png'" in calls[0]


def test_via_ssh_falls_through_to_gdbus_and_enables_unsafe_mode(monkeypatch):
    calls = []

    def fake_ssh(cmd, timeout=15):
        calls.append(cmd)
        if "grim" in cmd or "gnome-screenshot" in cmd:
            return _completed(1, stderr="boom")
        return _completed(0)

    monkeypatch.setattr(screenshot, "_ssh_run", fake_ssh)

    assert screenshot._take_screenshot_via_ssh("/tmp/out.png") is True

    unsafe_calls = [c for c in calls if "SetUnsafeMode" in c or "unsafe_mode = true" in c]
    # SetUnsafeMode succeeded, so Shell.Eval must not be attempted.
    assert len(unsafe_calls) == 1
    assert "SetUnsafeMode" in unsafe_calls[0]
    assert any("org.gnome.Shell.Screenshot.Screenshot" in c for c in calls)


def test_via_ssh_tries_shell_eval_when_set_unsafe_mode_fails(monkeypatch):
    calls = []

    def fake_ssh(cmd, timeout=15):
        calls.append(cmd)
        if "SetUnsafeMode" in cmd:
            return _completed(1, stderr="rejected")
        if "grim" in cmd or "gnome-screenshot" in cmd:
            return _completed(1, stderr="boom")
        return _completed(0)

    monkeypatch.setattr(screenshot, "_ssh_run", fake_ssh)

    assert screenshot._take_screenshot_via_ssh("/tmp/out.png") is True
    assert any("unsafe_mode = true" in c for c in calls)


def test_via_ssh_returns_false_when_every_method_fails(monkeypatch):
    monkeypatch.setattr(
        screenshot, "_ssh_run", lambda cmd, timeout=15: _completed(1, stderr="nope")
    )

    assert screenshot._take_screenshot_via_ssh("/tmp/out.png") is False


def test_via_ssh_passes_gdbus_path_as_quoted_gvariant(monkeypatch):
    calls = []

    def fake_ssh(cmd, timeout=15):
        calls.append(cmd)
        if "Screenshot.Screenshot" in cmd:
            return _completed(0)
        return _completed(1, stderr="boom")

    monkeypatch.setattr(screenshot, "_ssh_run", fake_ssh)

    screenshot._take_screenshot_via_ssh("/tmp/out.png")

    gdbus = next(c for c in calls if "Screenshot.Screenshot" in c)
    assert 'true false \'"/tmp/out.png"\'' in gdbus


# ── _gdbus_screenshot routing ────────────────────────────────────────────────


def test_gdbus_screenshot_routes_over_ssh_inside_container(monkeypatch):
    monkeypatch.setattr(screenshot, "_IN_CONTAINER", True)
    with patch("tests.shared.screenshot._take_screenshot_via_ssh", return_value=True) as via_ssh:
        with patch("tests.shared.screenshot.subprocess.run") as run_mock:
            assert screenshot._gdbus_screenshot("/tmp/out.png") is True

    via_ssh.assert_called_once_with("/tmp/out.png")
    run_mock.assert_not_called()


@pytest.mark.parametrize(("returncode", "expected"), [(0, True), (1, False)])
def test_gdbus_screenshot_runs_local_gdbus_on_vm(monkeypatch, returncode, expected):
    monkeypatch.setattr(screenshot, "_IN_CONTAINER", False)

    with patch(
        "tests.shared.screenshot.subprocess.run",
        return_value=_completed(returncode, stderr="err"),
    ) as run_mock:
        assert screenshot._gdbus_screenshot("/tmp/out.png") is expected

    argv = run_mock.call_args.args[0]
    assert argv[0] == "gdbus"
    # The path is passed as a JSON-encoded GVariant string, not bare.
    assert '"/tmp/out.png"' in argv[-1]
    assert "org.gnome.Shell.Screenshot.Screenshot" in argv


# ── take_screenshot ──────────────────────────────────────────────────────────


def test_take_screenshot_returns_path_once_file_materializes(tmp_path, monkeypatch):
    monkeypatch.setenv("TESTSUITE_RESULTS_DIR", str(tmp_path))
    monkeypatch.setattr(screenshot, "_CURRENT_CONTEXT", None)
    monkeypatch.setattr(screenshot, "_CURRENT_SUITE", "smoke")
    monkeypatch.setattr(screenshot, "_CURRENT_SCENARIO", "scenario")

    def fake_capture(path):
        open(path, "wb").close()
        return True

    monkeypatch.setattr(screenshot, "_gdbus_screenshot", fake_capture)

    result = screenshot.take_screenshot("label")

    assert result is not None
    assert result.endswith(".png")
    assert "label" in result


def test_take_screenshot_deletes_stale_file_before_capturing(tmp_path, monkeypatch):
    monkeypatch.setenv("TESTSUITE_RESULTS_DIR", str(tmp_path))
    monkeypatch.setattr(screenshot, "_CURRENT_CONTEXT", None)
    monkeypatch.setattr(screenshot, "_CURRENT_SUITE", "smoke")
    monkeypatch.setattr(screenshot, "_CURRENT_SCENARIO", "scenario")
    monkeypatch.setattr(screenshot, "_CAPTURE_WAIT_SECONDS", 0.0)

    stale = screenshot._screenshot_path("label")
    with open(stale, "w", encoding="utf-8") as handle:
        handle.write("stale")

    seen = {}

    def fake_capture(path):
        seen["existed"] = screenshot.os.path.exists(path)
        return True

    monkeypatch.setattr(screenshot, "_gdbus_screenshot", fake_capture)

    # A stale file must never be reported as a fresh capture.
    assert screenshot.take_screenshot("label") is None
    assert seen["existed"] is False


def test_take_screenshot_returns_none_when_capture_fails(tmp_path, monkeypatch):
    monkeypatch.setenv("TESTSUITE_RESULTS_DIR", str(tmp_path))
    monkeypatch.setattr(screenshot, "_CURRENT_CONTEXT", None)
    monkeypatch.setattr(screenshot, "_gdbus_screenshot", lambda path: False)

    assert screenshot.take_screenshot("label") is None


def test_take_screenshot_creates_results_dir(tmp_path, monkeypatch):
    target = tmp_path / "nested" / "results"
    monkeypatch.setenv("TESTSUITE_RESULTS_DIR", str(target))
    monkeypatch.setattr(screenshot, "_CURRENT_CONTEXT", None)
    monkeypatch.setattr(screenshot, "_gdbus_screenshot", lambda path: False)

    screenshot.take_screenshot("label")

    assert target.is_dir()


# ── take_app_screenshot ──────────────────────────────────────────────────────


class _FakeProc:
    def __init__(self):
        self.terminated = False
        self.waited = False

    def terminate(self):
        self.terminated = True

    def wait(self, timeout=None):
        self.waited = True


@pytest.fixture
def _app_launch(monkeypatch):
    proc = _FakeProc()
    launched = {}

    def fake_popen(cmd, **kwargs):
        launched["cmd"] = cmd
        return proc

    monkeypatch.setattr(screenshot.subprocess, "Popen", fake_popen)
    monkeypatch.setattr(screenshot.time, "sleep", lambda seconds: None)
    monkeypatch.setattr(screenshot, "take_screenshot", lambda label, context=None: f"/r/{label}.png")
    return SimpleNamespace(proc=proc, launched=launched)


def test_take_app_screenshot_prefers_flatpak_for_installed_app_id(monkeypatch, _app_launch):
    monkeypatch.setattr(screenshot, "_flatpak_installed", lambda app_id: True)

    assert screenshot.take_app_screenshot("org.gnome.Calculator", wait=0) == "/r/org.gnome.Calculator.png"
    assert _app_launch.launched["cmd"] == ["flatpak", "run", "org.gnome.Calculator"]
    assert _app_launch.proc.terminated is True


def test_take_app_screenshot_uses_binary_on_path_when_not_a_flatpak(monkeypatch, _app_launch):
    monkeypatch.setattr(screenshot, "_flatpak_installed", lambda app_id: False)
    monkeypatch.setattr(screenshot.shutil, "which", lambda name: "/usr/bin/nautilus")

    screenshot.take_app_screenshot("nautilus", label="files", wait=0)

    assert _app_launch.launched["cmd"] == ["nautilus"]


def test_take_app_screenshot_falls_back_to_gtk_launch_without_desktop_suffix(monkeypatch, _app_launch):
    monkeypatch.setattr(screenshot, "_flatpak_installed", lambda app_id: False)
    monkeypatch.setattr(screenshot.shutil, "which", lambda name: None)

    screenshot.take_app_screenshot("org.gnome.Nautilus.desktop", wait=0)

    assert _app_launch.launched["cmd"] == ["gtk-launch", "org.gnome.Nautilus"]


def test_take_app_screenshot_returns_none_when_launch_raises(monkeypatch):
    monkeypatch.setattr(screenshot, "_flatpak_installed", lambda app_id: False)
    monkeypatch.setattr(screenshot.shutil, "which", lambda name: None)

    def boom(cmd, **kwargs):
        raise OSError("no such binary")

    monkeypatch.setattr(screenshot.subprocess, "Popen", boom)

    assert screenshot.take_app_screenshot("missing-app", wait=0) is None


def test_take_app_screenshot_still_returns_when_terminate_raises(monkeypatch, _app_launch):
    monkeypatch.setattr(screenshot, "_flatpak_installed", lambda app_id: False)
    monkeypatch.setattr(screenshot.shutil, "which", lambda name: "/usr/bin/app")

    def boom():
        raise OSError("already gone")

    monkeypatch.setattr(_app_launch.proc, "terminate", boom)

    assert screenshot.take_app_screenshot("app", wait=0) == "/r/app.png"


# ── take_fastfetch_screenshot ────────────────────────────────────────────────


def test_fastfetch_uses_ghostty(monkeypatch):
    proc = _FakeProc()
    launched = {}

    monkeypatch.setattr(screenshot, "_IN_CONTAINER", False)
    monkeypatch.setattr(screenshot.shutil, "which", lambda name: "/usr/bin/ghostty" if name == "ghostty" else None)
    monkeypatch.setattr(screenshot.time, "sleep", lambda seconds: None)
    monkeypatch.setattr(
        screenshot.subprocess, "Popen", lambda cmd, **kwargs: (launched.setdefault("cmd", cmd), proc)[1]
    )
    monkeypatch.setattr(screenshot, "take_screenshot", lambda label, context=None: "/r/fastfetch.png")

    assert screenshot.take_fastfetch_screenshot() == "/r/fastfetch.png"
    assert launched["cmd"][0] == "ghostty"
    assert proc.terminated is True


def test_fastfetch_falls_back_to_desktop_fallback_without_ghostty(monkeypatch):
    monkeypatch.setattr(screenshot, "_IN_CONTAINER", False)
    monkeypatch.setattr(screenshot.shutil, "which", lambda name: None)
    labels = []
    monkeypatch.setattr(
        screenshot,
        "take_screenshot",
        lambda label, context=None: labels.append(label) or "/r/desktop_fallback.png",
    )
    monkeypatch.setattr(screenshot.subprocess, "Popen", lambda *a, **k: pytest.fail("no terminal to launch"))

    assert screenshot.take_fastfetch_screenshot() == "/r/desktop_fallback.png"
    assert labels == ["desktop_fallback"]


def test_fastfetch_returns_none_when_ghostty_capture_fails(monkeypatch):
    proc = _FakeProc()
    monkeypatch.setattr(screenshot, "_IN_CONTAINER", False)
    monkeypatch.setattr(screenshot.shutil, "which", lambda name: "/usr/bin/ghostty" if name == "ghostty" else None)
    monkeypatch.setattr(screenshot.time, "sleep", lambda seconds: None)
    monkeypatch.setattr(screenshot.subprocess, "Popen", lambda cmd, **kwargs: proc)
    monkeypatch.setattr(screenshot, "take_screenshot", lambda label, context=None: None)

    assert screenshot.take_fastfetch_screenshot() is None
    assert proc.terminated is True


def test_fastfetch_falls_back_on_ghostty_launch_oserror(monkeypatch):
    monkeypatch.setattr(screenshot, "_IN_CONTAINER", False)
    monkeypatch.setattr(screenshot.shutil, "which", lambda name: "/usr/bin/ghostty" if name == "ghostty" else None)
    monkeypatch.setattr(screenshot.time, "sleep", lambda seconds: None)

    def boom(cmd, **kwargs):
        raise OSError("ghostty crashed")

    labels = []
    monkeypatch.setattr(screenshot.subprocess, "Popen", boom)
    monkeypatch.setattr(
        screenshot,
        "take_screenshot",
        lambda label, context=None: labels.append(label) or "/r/desktop_fallback.png",
    )

    assert screenshot.take_fastfetch_screenshot() == "/r/desktop_fallback.png"
    assert labels == ["desktop_fallback"]


def test_fastfetch_via_ssh_launches_ghostty_and_cleans_up_pid(monkeypatch):
    ssh_calls = []

    def fake_ssh(cmd, timeout=15):
        ssh_calls.append(cmd)
        if cmd == "command -v ghostty":
            return _completed(0, stdout="/usr/bin/ghostty\n")
        if "nohup ghostty" in cmd:
            return _completed(0, stdout="4242\n")
        return _completed(0)

    monkeypatch.setattr(screenshot, "_IN_CONTAINER", True)
    monkeypatch.setattr(screenshot, "_ssh_run", fake_ssh)
    monkeypatch.setattr(screenshot.time, "sleep", lambda seconds: None)

    labels = []
    monkeypatch.setattr(
        screenshot,
        "take_screenshot",
        lambda label, context=None: labels.append(label) or "/r/fastfetch.png",
    )

    assert screenshot.take_fastfetch_screenshot() == "/r/fastfetch.png"
    assert labels == ["fastfetch"]
    assert ssh_calls[0] == "command -v ghostty"
    assert "source /tmp/session.env" in ssh_calls[1]
    assert "nohup ghostty -e bash -c 'fastfetch; sleep 15'" in ssh_calls[1]
    assert ssh_calls[2] == "kill 4242 2>/dev/null || true"


def test_fastfetch_ssh_launch_closes_session_pipes(monkeypatch, tmp_path):
    ghostty = tmp_path / "ghostty"
    ghostty.write_text('#!/bin/bash\nexec sleep 5\n')
    ghostty.chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path}:{screenshot.os.environ['PATH']}")

    def run_remote_shell(cmd, timeout=15):
        # Substitute the session file, but run the production launch and
        # cleanup commands with the same captured pipes that SSH uses.
        return subprocess.run(
            ["bash", "-c", f"source() {{ return 0; }}; {cmd}"],
            capture_output=True, text=True, timeout=2,
        )

    monkeypatch.setattr(screenshot, "_IN_CONTAINER", True)
    monkeypatch.setattr(screenshot, "_ssh_run", run_remote_shell)
    monkeypatch.setattr(screenshot.time, "sleep", lambda seconds: None)
    monkeypatch.setattr(screenshot, "take_screenshot", lambda label, context=None: label)

    assert screenshot.take_fastfetch_screenshot() == "fastfetch"


@pytest.mark.parametrize(
    ("stage", "expected_label", "expected_path", "expected_warning"),
    [
        ("probe", "desktop_fallback", "/r/desktop_fallback.png", "degraded"),
        ("launch", "desktop_fallback", "/r/desktop_fallback.png", "degraded"),
        ("fallback", "desktop_fallback", None, "unavailable"),
        ("capture", "fastfetch", None, "unavailable"),
        ("cleanup", "fastfetch", "/r/fastfetch.png", None),
    ],
)
def test_fastfetch_ssh_timeout_stays_out_of_suite_verdict(
    monkeypatch, capsys, stage, expected_label, expected_path, expected_warning,
):
    def fake_ssh(cmd, timeout=15):
        if cmd == "command -v ghostty":
            if stage in {"probe", "fallback"}:
                raise subprocess.TimeoutExpired(cmd, timeout)
            return _completed(0)
        if "nohup ghostty" in cmd:
            if stage == "launch":
                raise subprocess.TimeoutExpired(cmd, timeout)
            return _completed(0, stdout="4242\n")
        if stage == "cleanup":
            raise subprocess.TimeoutExpired(cmd, timeout)
        return _completed(0)

    labels = []

    def capture(label, context=None):
        labels.append(label)
        if stage in {"capture", "fallback"}:
            raise subprocess.TimeoutExpired("grim", 15)
        return f"/r/{label}.png"

    monkeypatch.setattr(screenshot, "_IN_CONTAINER", True)
    monkeypatch.setattr(screenshot, "_ssh_run", fake_ssh)
    monkeypatch.setattr(screenshot.time, "sleep", lambda seconds: None)
    monkeypatch.setattr(screenshot, "take_screenshot", capture)

    assert screenshot.take_fastfetch_screenshot() == expected_path
    assert labels == [expected_label]
    output = capsys.readouterr().out
    if expected_warning is None:
        assert "::warning::" not in output
    else:
        assert f"::warning::Fastfetch screenshot {expected_warning}" in output


def test_fastfetch_via_ssh_falls_back_when_ghostty_missing_on_vm(monkeypatch):
    ssh_calls = []

    def fake_ssh(cmd, timeout=15):
        ssh_calls.append(cmd)
        return _completed(1)

    monkeypatch.setattr(screenshot, "_IN_CONTAINER", True)
    monkeypatch.setattr(screenshot, "_ssh_run", fake_ssh)
    labels = []
    monkeypatch.setattr(
        screenshot,
        "take_screenshot",
        lambda label, context=None: labels.append(label) or "/r/desktop_fallback.png",
    )

    assert screenshot.take_fastfetch_screenshot() == "/r/desktop_fallback.png"
    assert labels == ["desktop_fallback"]
    assert ssh_calls == ["command -v ghostty"]


def test_fastfetch_via_ssh_falls_back_when_launch_returns_bad_pid(monkeypatch):
    def fake_ssh(cmd, timeout=15):
        if cmd == "command -v ghostty":
            return _completed(0, stdout="/usr/bin/ghostty\n")
        return _completed(1, stdout="", stderr="failed")

    monkeypatch.setattr(screenshot, "_IN_CONTAINER", True)
    monkeypatch.setattr(screenshot, "_ssh_run", fake_ssh)
    labels = []
    monkeypatch.setattr(
        screenshot,
        "take_screenshot",
        lambda label, context=None: labels.append(label) or "/r/desktop_fallback.png",
    )

    assert screenshot.take_fastfetch_screenshot() == "/r/desktop_fallback.png"
    assert labels == ["desktop_fallback"]


def test_fastfetch_via_ssh_kills_pid_when_capture_returns_none(monkeypatch):
    ssh_calls = []

    def fake_ssh(cmd, timeout=15):
        ssh_calls.append(cmd)
        if cmd == "command -v ghostty":
            return _completed(0, stdout="/usr/bin/ghostty\n")
        if "nohup ghostty" in cmd:
            return _completed(0, stdout="9999\n")
        return _completed(0)

    monkeypatch.setattr(screenshot, "_IN_CONTAINER", True)
    monkeypatch.setattr(screenshot, "_ssh_run", fake_ssh)
    monkeypatch.setattr(screenshot.time, "sleep", lambda seconds: None)
    monkeypatch.setattr(screenshot, "take_screenshot", lambda label, context=None: None)

    assert screenshot.take_fastfetch_screenshot() is None
    assert ssh_calls[-1] == "kill 9999 2>/dev/null || true"

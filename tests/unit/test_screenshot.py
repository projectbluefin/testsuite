"""Unit tests for shared screenshot helpers."""

import subprocess
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from tests.shared import screenshot


def test_safe_fragment_replaces_spaces_and_special_chars():
    fragment = screenshot._safe_fragment("Hello World!!!", "fallback")

    assert fragment == "hello_world"
    assert " " not in fragment
    assert fragment.replace("_", "").isalnum()


def test_safe_fragment_uses_fallback_for_empty_value():
    assert screenshot._safe_fragment("", "fallback") == "fallback"


def test_screenshot_path_uses_png_suffix_and_label(tmp_path, monkeypatch):
    monkeypatch.setenv("TESTSUITE_RESULTS_DIR", str(tmp_path))
    monkeypatch.setattr(screenshot, "_CURRENT_CONTEXT", None)
    monkeypatch.setattr(screenshot, "_CURRENT_SUITE", "Software")
    monkeypatch.setattr(screenshot, "_CURRENT_SCENARIO", "Launch App")

    path = Path(screenshot._screenshot_path("Capture Label"))

    assert path.parent == tmp_path
    assert path.suffix == ".png"
    assert "capture_label" in path.name


@pytest.mark.parametrize(("returncode", "expected"), [(0, True), (1, False)])
def test_flatpak_installed_uses_subprocess_return_code(returncode, expected):
    with patch(
        "tests.shared.screenshot.subprocess.run",
        return_value=SimpleNamespace(returncode=returncode),
    ) as run_mock:
        assert screenshot._flatpak_installed("org.gnome.Foo") is expected

    run_mock.assert_called_once_with(
        ["flatpak", "info", "org.gnome.Foo"],
        stdout=screenshot.subprocess.DEVNULL,
        stderr=screenshot.subprocess.DEVNULL,
        check=False,
    )


# ── screenshot_steps.py ───────────────────────────────────────────────────────


from tests.shared import screenshot_steps  # noqa: E402


class _FakeContext:
    pass


def test_step_take_screenshot_labeled_passes_when_path_returned():
    """Step succeeds when take_screenshot returns a non-None path."""
    with patch(
        "tests.shared.screenshot_steps.take_screenshot",
        return_value="/tmp/results/foo.png",
    ):
        # Should not raise
        screenshot_steps.step_take_screenshot_labeled(_FakeContext(), "my-label")


def test_step_take_screenshot_labeled_asserts_on_none():
    """Step raises AssertionError when take_screenshot returns None."""
    with patch(
        "tests.shared.screenshot_steps.take_screenshot",
        return_value=None,
    ):
        with pytest.raises(AssertionError, match="Screenshot failed"):
            screenshot_steps.step_take_screenshot_labeled(_FakeContext(), "my-label")


def test_step_launch_and_screenshot_passes_when_path_returned():
    """Step succeeds when take_app_screenshot returns a non-None path."""
    with patch(
        "tests.shared.screenshot_steps.take_app_screenshot",
        return_value="/tmp/results/app.png",
    ):
        screenshot_steps.step_launch_and_screenshot(_FakeContext(), "org.gnome.Foo")


def test_step_launch_and_screenshot_asserts_on_none():
    """Step raises AssertionError when take_app_screenshot returns None."""
    with patch(
        "tests.shared.screenshot_steps.take_app_screenshot",
        return_value=None,
    ):
        with pytest.raises(AssertionError, match="Screenshot failed"):
            screenshot_steps.step_launch_and_screenshot(_FakeContext(), "org.gnome.Foo")


def test_gdbus_screenshot_uses_ssh_in_container(monkeypatch):
    monkeypatch.setattr(screenshot, "_IN_CONTAINER", True)
    with patch.object(screenshot, "_take_screenshot_via_ssh", return_value=True) as helper:
        assert screenshot._gdbus_screenshot("/tmp/results/foo.png") is True
    helper.assert_called_once_with("/tmp/results/foo.png")


def test_take_screenshot_does_not_require_sandbox_context(tmp_path, monkeypatch):
    context = SimpleNamespace(config=SimpleNamespace(userdata={"results_dir": str(tmp_path)}))
    monkeypatch.setattr(screenshot, "_CURRENT_CONTEXT", context)
    monkeypatch.setattr(screenshot, "_CURRENT_SUITE", "Smoke")
    monkeypatch.setattr(screenshot, "_CURRENT_SCENARIO", "Scenario")

    target = tmp_path / "shot.png"
    with patch.object(screenshot, "_screenshot_path", return_value=str(target)), \
         patch.object(screenshot, "_gdbus_screenshot", return_value=True), \
         patch.object(screenshot.os, "makedirs"), \
         patch.object(screenshot.os.path, "exists", side_effect=[False, False, True]):
        assert screenshot.take_screenshot("passed", context) == str(target)


# ── take_fastfetch_screenshot fallback ───────────────────────────────────────


def test_take_fastfetch_screenshot_falls_back_when_no_terminal_found(monkeypatch):
    """When ghostty is not on PATH, fall back to plain desktop_fallback capture."""
    monkeypatch.setattr(screenshot, "_IN_CONTAINER", False)
    monkeypatch.setattr(screenshot.shutil, "which", lambda _name: None)

    with patch.object(screenshot, "take_screenshot", return_value="/tmp/results/x.png") as mock_ts:
        result = screenshot.take_fastfetch_screenshot(context=None)

    assert result == "/tmp/results/x.png"
    mock_ts.assert_called_once_with("desktop_fallback", None)


def test_take_fastfetch_screenshot_skips_fallback_when_terminal_succeeds(monkeypatch):
    """When ghostty is found and screenshot succeeds, fallback is not called."""
    monkeypatch.setattr(screenshot, "_IN_CONTAINER", False)

    def _which(name):
        return "/usr/bin/ghostty" if name == "ghostty" else None

    monkeypatch.setattr(screenshot.shutil, "which", _which)
    monkeypatch.setattr(screenshot.time, "sleep", lambda _s: None)

    with patch.object(screenshot.subprocess, "Popen") as mock_popen:
        mock_popen.return_value.__enter__ = lambda s: s
        mock_popen.return_value.__exit__ = lambda *a: False
        mock_popen.return_value.terminate = lambda: None
        mock_popen.return_value.wait = lambda timeout=None: None

        with patch.object(screenshot, "take_screenshot", return_value="/tmp/results/ff.png") as mock_ts:
            result = screenshot.take_fastfetch_screenshot(context=None)

    assert result == "/tmp/results/ff.png"
    mock_ts.assert_called_once_with("fastfetch", None)


def test_fastfetch_via_ssh_falls_back_when_launch_times_out(monkeypatch):
    """An SSH timeout while launching ghostty must not escape into after_all."""
    monkeypatch.setattr(screenshot, "_IN_CONTAINER", True)
    calls = []

    def _ssh(cmd, timeout=15):
        calls.append(cmd)
        if cmd == "command -v ghostty":
            return subprocess.CompletedProcess(cmd, 0, "/usr/bin/ghostty\n", "")
        raise subprocess.TimeoutExpired(cmd, timeout)

    monkeypatch.setattr(screenshot, "_ssh_run", _ssh)

    with patch.object(screenshot, "take_screenshot", return_value="/tmp/results/d.png") as mock_ts:
        result = screenshot.take_fastfetch_screenshot(context=None)

    assert result == "/tmp/results/d.png"
    mock_ts.assert_called_once_with("desktop_fallback", None)
    assert len(calls) == 2


def test_fastfetch_via_ssh_falls_back_when_probe_times_out(monkeypatch):
    """An SSH timeout on the ghostty probe falls back to a desktop capture."""
    monkeypatch.setattr(screenshot, "_IN_CONTAINER", True)

    def _ssh(cmd, timeout=15):
        raise subprocess.TimeoutExpired(cmd, timeout)

    monkeypatch.setattr(screenshot, "_ssh_run", _ssh)

    with patch.object(screenshot, "take_screenshot", return_value="/tmp/results/d.png") as mock_ts:
        result = screenshot.take_fastfetch_screenshot(context=None)

    assert result == "/tmp/results/d.png"
    mock_ts.assert_called_once_with("desktop_fallback", None)


def test_fastfetch_via_ssh_ignores_kill_timeout(monkeypatch):
    """A timeout on the cleanup kill keeps the captured screenshot."""
    monkeypatch.setattr(screenshot, "_IN_CONTAINER", True)
    monkeypatch.setattr(screenshot.time, "sleep", lambda _s: None)

    def _ssh(cmd, timeout=15):
        if cmd.startswith("kill "):
            raise subprocess.TimeoutExpired(cmd, timeout)
        out = "/usr/bin/ghostty\n" if cmd == "command -v ghostty" else "4242\n"
        return subprocess.CompletedProcess(cmd, 0, out, "")

    monkeypatch.setattr(screenshot, "_ssh_run", _ssh)

    with patch.object(screenshot, "take_screenshot", return_value="/tmp/results/ff.png") as mock_ts:
        result = screenshot.take_fastfetch_screenshot(context=None)

    assert result == "/tmp/results/ff.png"
    mock_ts.assert_called_once_with("fastfetch", None)


def test_take_screenshot_returns_none_when_every_ssh_call_times_out(tmp_path, monkeypatch):
    """A slow VM (every SSH call timing out) yields None, never TimeoutExpired."""
    monkeypatch.setattr(screenshot, "_IN_CONTAINER", True)
    monkeypatch.setattr(screenshot, "_results_dir", lambda _ctx=None: str(tmp_path))
    calls = []

    def _ssh(cmd, timeout=15):
        calls.append(cmd)
        raise subprocess.TimeoutExpired(cmd, timeout)

    monkeypatch.setattr(screenshot, "_ssh_run", _ssh)

    assert screenshot.take_screenshot("desktop_fallback", context=None) is None
    assert len(calls) == 1


def test_fastfetch_via_ssh_survives_unmocked_fallback_timeout(tmp_path, monkeypatch):
    """take_fastfetch_screenshot must not raise when its desktop fallback times out too."""
    monkeypatch.setattr(screenshot, "_IN_CONTAINER", True)
    monkeypatch.setattr(screenshot, "_results_dir", lambda _ctx=None: str(tmp_path))

    def _ssh(cmd, timeout=15):
        raise subprocess.TimeoutExpired(cmd, timeout)

    monkeypatch.setattr(screenshot, "_ssh_run", _ssh)

    assert screenshot.take_fastfetch_screenshot(context=None) is None


def test_fastfetch_via_ssh_survives_capture_timeout_after_launch(tmp_path, monkeypatch):
    """A timeout during the fastfetch capture itself returns None and still kills ghostty."""
    monkeypatch.setattr(screenshot, "_IN_CONTAINER", True)
    monkeypatch.setattr(screenshot, "_results_dir", lambda _ctx=None: str(tmp_path))
    monkeypatch.setattr(screenshot.time, "sleep", lambda _s: None)
    calls = []

    def _ssh(cmd, timeout=15):
        calls.append(cmd)
        if cmd == "command -v ghostty":
            return subprocess.CompletedProcess(cmd, 0, "/usr/bin/ghostty\n", "")
        if "nohup ghostty" in cmd:
            return subprocess.CompletedProcess(cmd, 0, "4242\n", "")
        if cmd.startswith("kill "):
            return subprocess.CompletedProcess(cmd, 0, "", "")
        raise subprocess.TimeoutExpired(cmd, timeout)

    monkeypatch.setattr(screenshot, "_ssh_run", _ssh)

    assert screenshot.take_fastfetch_screenshot(context=None) is None
    assert calls[-1] == "kill 4242 2>/dev/null || true"

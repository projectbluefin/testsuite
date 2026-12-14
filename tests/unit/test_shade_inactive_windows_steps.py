"""Regression coverage for the shared shade setup's failure reporting.

The shade scenarios share one setup step that opens fresh Text Editor and
Calculator windows and waits for each to become ready. Before this coverage a
failed wait raised a generic "Shell condition not reached" that named neither
the application nor which window-readiness condition failed (absent window,
wrong window count, unmapped, or not fully opaque). The two helpers below make
that failure specific.
"""

import sys
from types import SimpleNamespace

import pytest

from tests.extensions.features.steps.shade_inactive_windows_steps import (
    _close_application_windows,
    _restore_overview,
    _window_readiness_failure,
    launch_application_windows,
)


# ---------------------------------------------------------------------------
# Pure failure-message helper
# ---------------------------------------------------------------------------

class TestWindowReadinessFailure:
    def test_absent_window_names_the_application(self):
        message = _window_readiness_failure("Text Editor", {"count": 0, "mapped": None, "opacity": None})
        assert "Text Editor" in message
        assert "no window opened" in message

    def test_wrong_window_count_names_the_count(self):
        message = _window_readiness_failure("Calculator", {"count": 2, "mapped": True, "opacity": 255})
        assert "Calculator" in message
        assert "instead of exactly one" in message

    def test_unmapped_window(self):
        message = _window_readiness_failure("Text Editor", {"count": 1, "mapped": False, "opacity": None})
        assert "never mapped" in message

    def test_unmapped_window_notes_visible_overview(self):
        message = _window_readiness_failure(
            "Text Editor",
            {"count": 1, "mapped": False, "opacity": 255, "overviewVisible": True},
        )
        assert "never mapped" in message
        assert "overview is still visible" in message

    def test_not_fully_opaque_window_reports_the_opacity(self):
        message = _window_readiness_failure("Calculator", {"count": 1, "mapped": True, "opacity": 200})
        assert "not fully opaque" in message
        assert "200" in message


# ---------------------------------------------------------------------------
# Integration: the shared setup step reports the failing application
# ---------------------------------------------------------------------------

class _FakeExtension:
    """A guest that launches the app but never reaches the readiness condition."""

    def __init__(self, readiness_state):
        self._readiness_state = readiness_state

    def shell_json(self, expression):
        # The readiness probe is the only call carrying a `count` property.
        # Every other call is the pre-launch "no existing window" probe.
        if "count" in expression:
            return self._readiness_state
        return 0

    def wait_for(self, expression, expected=True, timeout=10):
        raise AssertionError("Shell condition not reached: ...")


def _install_fake_gi(monkeypatch):
    gi = SimpleNamespace(require_version=lambda name, version: None)
    app_info = SimpleNamespace(new=lambda desktop_id: SimpleNamespace(launch=lambda *a, **k: True))
    gi.repository = SimpleNamespace(Gio=SimpleNamespace(DesktopAppInfo=app_info))
    monkeypatch.setitem(sys.modules, "gi", gi)
    monkeypatch.setitem(sys.modules, "gi.repository", gi.repository)


def test_launch_reports_the_application_and_condition_that_failed(monkeypatch):
    _install_fake_gi(monkeypatch)
    extension = _FakeExtension({"count": 0, "mapped": None, "opacity": None})
    context = SimpleNamespace(extension=extension, shade_windows={}, extension_cleanups=[])

    with pytest.raises(AssertionError, match="Text Editor.*no window opened"):
        launch_application_windows(context)


def test_launch_chains_the_original_wait_error(monkeypatch):
    # The specific readiness message must chain from the underlying
    # ``wait_for`` error. ``from None`` (the pre-fix behaviour) suppresses that
    # error and leaves no traceback of why the wait failed; ``from exc`` keeps
    # it so the diagnostic stays complete.
    _install_fake_gi(monkeypatch)
    extension = _FakeExtension({"count": 0, "mapped": None, "opacity": None})
    context = SimpleNamespace(extension=extension, shade_windows={}, extension_cleanups=[])

    with pytest.raises(AssertionError, match="Text Editor.*no window opened") as excinfo:
        launch_application_windows(context)

    cause = excinfo.value.__cause__
    assert isinstance(cause, AssertionError)
    assert "Shell condition not reached" in str(cause)


class _OverviewGuestExtension:
    """A guest whose session starts in the Activities overview (or desktop)."""

    def __init__(self, *, overview_visible, overview_mapped=None):
        self.overview_visible = overview_visible
        self.overview_mapped = overview_visible if overview_mapped is None else overview_mapped
        self.events = []
        self._sequence = 10

    def shell_json(self, expression):
        if "Main.overview.visible" in expression and "overviewGroup.mapped" in expression:
            return {"visible": self.overview_visible, "mapped": self.overview_mapped}
        if "Main.overview.hide()" in expression:
            self.events.append("overview_hide")
            self.overview_visible = False
            self.overview_mapped = False
            return True
        if "get_stable_sequence" in expression:
            self._sequence += 1
            return {"sequence": self._sequence, "opacity": 255, "windowClass": "org.gnome.App"}
        return 0

    def wait_for(self, expression, expected=True, timeout=10):
        if "!Main.overview.visible" in expression:
            self.events.append("wait_overview_hidden")
            assert not self.overview_visible and not self.overview_mapped
            return
        self.events.append("wait_window_mapped")
        # Real MetaWindowActors stay unmapped while the overview hides window_group.
        if self.overview_visible or self.overview_mapped:
            raise AssertionError("Shell condition not reached: window unmapped under overview")


def test_launch_dismisses_startup_overview_before_launching_apps(monkeypatch):
    events = []
    extension = _OverviewGuestExtension(overview_visible=True)

    def fake_launch(*_args, **_kwargs):
        extension.events.append("launch_app")
        events.append("launch_app")
        return True

    gi = SimpleNamespace(require_version=lambda name, version: None)
    app_info = SimpleNamespace(new=lambda desktop_id: SimpleNamespace(launch=fake_launch))
    gi.repository = SimpleNamespace(Gio=SimpleNamespace(DesktopAppInfo=app_info))
    monkeypatch.setitem(sys.modules, "gi", gi)
    monkeypatch.setitem(sys.modules, "gi.repository", gi.repository)

    context = SimpleNamespace(extension=extension, shade_windows={}, extension_cleanups=[])
    launch_application_windows(context)

    assert extension.events[:3] == ["overview_hide", "wait_overview_hidden", "launch_app"]
    assert len(events) == 2
    assert set(context.shade_windows) == {"Text Editor", "Calculator"}
    # Cleanup is LIFO: close windows first, then restore the initial overview state.
    assert [cb for cb, _ in context.extension_cleanups] == [
        _restore_overview,
        _close_application_windows,
    ]
    assert context.extension_cleanups[0][1] == (extension, True)


def test_launch_skips_overview_hide_when_already_on_desktop(monkeypatch):
    extension = _OverviewGuestExtension(overview_visible=False)
    _install_fake_gi(monkeypatch)
    context = SimpleNamespace(extension=extension, shade_windows={}, extension_cleanups=[])

    launch_application_windows(context)

    assert "overview_hide" not in extension.events
    assert [cb for cb, _ in context.extension_cleanups] == [_close_application_windows]

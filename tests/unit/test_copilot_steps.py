"""Unit tests for the copilot suite's steps (#1834)."""

from __future__ import annotations

import importlib
from types import SimpleNamespace

import pytest

ID = "GitHub Copilot.desktop"


@pytest.fixture()
def steps(monkeypatch):
    module = importlib.import_module("tests.copilot.features.steps.steps")
    monkeypatch.setattr(module.time, "sleep", lambda _s: None)
    monkeypatch.setattr(module, "take_screenshot", lambda *a: "shot.png")
    return module


def _window(seq=2, wm_class="github", title="", app=""):
    return {"seq": seq, "pid": 42, "wm_class": wm_class, "title": title, "app": app}


@pytest.mark.parametrize(
    "window, expected",
    [
        (_window(wm_class="x", app=ID), True),
        (_window(wm_class="github"), True),
        (_window(wm_class="x", title="GitHub Copilot"), True),
        (_window(wm_class="org.gnome.Nautilus", title="github notes"), False),
    ],
)
def test_is_copilot_window(steps, window, expected):
    assert steps.is_copilot_window(window, ID) is expected


def _context():
    return SimpleNamespace(copilot_desktop_id=ID, copilot_windows_before={1})


def test_no_window_fails_with_diagnostics(steps, monkeypatch):
    monkeypatch.setattr(steps, "WINDOW_TIMEOUT", 0)
    monkeypatch.setattr(steps, "_windows", lambda: [])
    monkeypatch.setattr(steps, "_diagnostics", lambda _c: "fuse: missing")
    with pytest.raises(AssertionError, match="fuse: missing"):
        steps.window_stays(_context())


def test_window_that_closes_again_fails(steps, monkeypatch):
    answers = iter([[_window()], []])
    monkeypatch.setattr(steps, "_windows", lambda: next(answers))
    monkeypatch.setattr(steps, "_diagnostics", lambda _c: "crashed")
    with pytest.raises(AssertionError, match="window was gone"):
        steps.window_stays(_context())


def test_failed_command_reports_its_output(steps, monkeypatch):
    monkeypatch.setattr(steps, "run_ssh", lambda *a, **k: ("no such cask", 1))
    with pytest.raises(AssertionError, match="no such cask"):
        steps._brew(None, "install --cask x", "brew install")


def test_leftover_menu_entry_fails_after_uninstall(steps, monkeypatch):
    monkeypatch.setattr(steps, "MENU_TIMEOUT", 0)
    monkeypatch.setattr(steps, "run_ssh", lambda *a, **k: ("", 0))
    monkeypatch.setattr(steps, "_app_info", lambda _id: None)
    monkeypatch.setattr(steps, "_menu_entries", lambda: [{"id": "com.github.githubapp.desktop"}])
    with pytest.raises(AssertionError, match="still in the app menu"):
        steps.app_gone(_context())


def test_suite_gates_nothing():
    plan = importlib.import_module("scripts.vm_validation_plan").plan(
        ["tests/copilot/features/steps/steps.py"], pr=True
    )
    assert plan["vm_required"] is False
    assert plan["no_hosted_lane"] == []
    assert "copilot" in plan["advisory"]

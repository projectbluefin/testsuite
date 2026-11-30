"""Unit tests for tests/chairlift/features/steps/first_run_steps.py.

SSH and the AT-SPI tree are fakes: these check command construction, settings
parsing, dialog selection, the dry-run guard and the completion poll. They are
logic checks, not proof of what a booted image shows.
"""

import sys
import types
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest


def _import_module():
    behave_stub = types.ModuleType("behave")
    behave_stub.step = lambda *a, **kw: (lambda f: f)
    sys.modules["behave"] = behave_stub
    for key in list(sys.modules):
        if "chairlift.features.steps" in key:
            del sys.modules[key]
    import tests.chairlift.features.steps.first_run_steps as m  # noqa: PLC0415
    return m


with patch.dict(sys.modules):
    m = _import_module()


class Node:
    """The handful of dogtail node attributes these steps read."""

    def __init__(self, role, name="", children=(), showing=True, actions=(), sensitive=True, text=""):
        self.roleName = role
        self.name = name
        self.children = list(children)
        self.showing = showing
        self.actions = {action: object() for action in actions}
        self.sensitive = sensitive
        self.text = text

    def findChildren(self, predicate):
        found = []
        for child in self.children:
            if predicate(child):
                found.append(child)
            found.extend(child.findChildren(predicate))
        return found


def _dialog(name="Welcome to Bluefin", *children):
    return Node("dialog", name, children)


def _button(label, sensitive=True):
    return Node("push button", label, actions=("click",), sensitive=sensitive)


def _context():
    return SimpleNamespace(config=SimpleNamespace(userdata={}), scenario=MagicMock())


@pytest.fixture(autouse=True)
def _fast(monkeypatch):
    monkeypatch.setattr(m.base, "sleep", lambda _seconds: None)


LISTED_ARMED = "\n".join([
    f"{m.SCHEMA} completed-version ''",
    f"{m.SCHEMA} disposition 'not-addressed'",
])
LISTED_COMPLETED = "\n".join([
    f"{m.SCHEMA} completed-version '26.11.9'",
    f"{m.SCHEMA} disposition 'completed'",
])


def _ssh(responses):
    calls = []

    def fake(context, cmd, timeout=60):
        calls.append(cmd)
        for needle, answer in responses.items():
            if needle in cmd:
                if isinstance(answer, list):
                    answer = answer.pop(0) if len(answer) > 1 else answer[0]
                return answer
        return "", 0

    return fake, calls


# ---------------------------------------------------------------- parsing


def test_parse_gsettings_keeps_values_with_spaces_and_ignores_other_schemas():
    text = "\n".join([
        "org.example other 'x y'",
        f"{m.SCHEMA} disposition 'completed'",
        f"{m.SCHEMA} completed-version '26.11.9 (testing)'",
        "gsettings: schema not found",
    ])
    assert m.parse_gsettings(text) == {
        "disposition": "completed",
        "completed-version": "26.11.9 (testing)",
    }


def test_parse_gsettings_returns_nothing_for_a_missing_schema():
    assert m.parse_gsettings("No such schema “io.projectbluefin.chairlift.firstrun”") == {}


# ---------------------------------------------------------------- dialogs


def test_current_dialog_skips_a_toast_but_returns_the_dialog():
    toast = Node("alert", "", [_button("Dismiss")])
    dialog = _dialog()
    app = Node("application", "chairlift", [toast, dialog])
    with patch.object(m.base, "_app", lambda: app):
        assert m._current_dialog() is dialog
    with patch.object(m.base, "_app", lambda: Node("application", "chairlift", [toast])):
        assert m._current_dialog() is None


def test_texts_reads_names_and_text_from_showing_nodes_only():
    shown = Node("label", "Configure Everything")
    hidden = Node("label", "Get Moving", showing=False)
    dialog = _dialog("Welcome to Bluefin", shown, hidden, Node("label", "", text="body copy"))
    assert m._texts(dialog) == ["Welcome to Bluefin", "Configure Everything", "body copy"]


# ---------------------------------------------------------------- buttons


def test_press_uses_the_buttons_primary_action(monkeypatch):
    button = _button("Next")
    dialog = _dialog("Appearance", button)
    used = MagicMock()
    monkeypatch.setattr(m.base, "activate", used)
    assert m._press(dialog, "Next") is used.return_value
    used.assert_called_once_with(button)


def test_press_refuses_an_insensitive_or_actionless_button(monkeypatch):
    monkeypatch.setattr(m.base, "ROW_TIMEOUT", 0)
    dialog = _dialog("Appearance", _button("Next", sensitive=False))
    with pytest.raises(AssertionError, match="button 'Next' in the first-run tour"):
        m._press(dialog, "Next")


# ---------------------------------------------------------------- arming


def test_first_run_has_not_run_stops_the_app_resets_both_keys_and_reads_them_back(monkeypatch, capsys):
    fake, calls = _ssh({m.RESET: ("", 0), m.READ: (LISTED_ARMED, 0)})
    monkeypatch.setattr(m.base, "run_ssh", fake)
    stop = MagicMock()
    monkeypatch.setattr(m.base, "stop_app_instances", stop)
    monkeypatch.setattr(m.base, "_closed", lambda _context: True)
    m.first_run_has_not_run(_context())
    stop.assert_called_once_with("chairlift")
    assert calls[0] == m.RESET
    assert f"gsettings reset {m.SCHEMA} completed-version" in m.RESET
    assert f"gsettings reset {m.SCHEMA} disposition" in m.RESET
    assert m.RESET.startswith(m.base.SESSION)
    out = capsys.readouterr().out
    assert "CHAIRLIFT first-run: armed the tour: disposition='not-addressed' completed-version=''" in out


def test_first_run_has_not_run_fails_when_the_reset_leaves_a_decision(monkeypatch):
    fake, _ = _ssh({m.RESET: ("", 0), m.READ: (LISTED_COMPLETED, 0)})
    monkeypatch.setattr(m.base, "run_ssh", fake)
    monkeypatch.setattr(m.base, "stop_app_instances", MagicMock())
    monkeypatch.setattr(m.base, "_closed", lambda _context: True)
    with pytest.raises(AssertionError, match="after a reset, not 'not-addressed'"):
        m.first_run_has_not_run(_context())


def test_first_run_has_not_run_explains_a_missing_schema(monkeypatch):
    fake, _ = _ssh({m.RESET: ("No such schema\n", 1)})
    monkeypatch.setattr(m.base, "run_ssh", fake)
    monkeypatch.setattr(m.base, "stop_app_instances", MagicMock())
    monkeypatch.setattr(m.base, "_closed", lambda _context: True)
    with pytest.raises(AssertionError, match="GSettings schema is missing"):
        m.first_run_has_not_run(_context())


# ---------------------------------------------------------------- welcome


def test_welcome_screen_requires_the_title_and_both_buttons(monkeypatch, capsys):
    dialog = _dialog(m.WELCOME_TITLE, _button("Configure Everything"), _button("Get Moving"))
    monkeypatch.setattr(m, "_wait_dialog", lambda what, predicate, timeout=None: dialog)
    monkeypatch.setattr(m.base, "gui_pid", lambda _context: 123)
    monkeypatch.setattr(m.base, "process_arguments", lambda _context, _pid: ["chairlift"])
    m.tour_is_showing_on_the_welcome_screen(_context())
    out = capsys.readouterr().out
    assert "CHAIRLIFT first-run: welcome screen 'Welcome to Bluefin'" in out
    assert "automatic presentation (chairlift)" in out


@pytest.mark.parametrize("extra,words", [
    ("--dry-run", "preview mode"),
    ("--setup", "requested explicitly"),
])
def test_welcome_screen_rejects_a_preview_or_explicit_launch(monkeypatch, extra, words):
    dialog = _dialog(m.WELCOME_TITLE, _button("Configure Everything"), _button("Get Moving"))
    monkeypatch.setattr(m, "_wait_dialog", lambda what, predicate, timeout=None: dialog)
    monkeypatch.setattr(m.base, "gui_pid", lambda _context: 123)
    monkeypatch.setattr(
        m.base, "process_arguments", lambda _context, _pid: ["chairlift", extra]
    )
    with pytest.raises(AssertionError, match=words):
        m.tour_is_showing_on_the_welcome_screen(_context())


# ---------------------------------------------------------------- steps


def test_step_lookup_requires_two_headings_and_a_back_button(monkeypatch, capsys):
    dialog = _dialog(
        "Appearance",
        Node("label", "Appearance"),
        Node("label", "Appearance"),
        _button("Back"),
        _button("Next"),
    )

    def wait(what, predicate, timeout=None):
        found = predicate(dialog)
        assert found, what
        return found

    monkeypatch.setattr(m, "_wait_dialog", wait)
    m.tour_shows_the_step(_context(), "Appearance")
    assert "forward button(s) on screen: ['Next']" in capsys.readouterr().out


def test_step_lookup_rejects_a_page_without_the_back_button(monkeypatch):
    dialog = _dialog("Appearance", Node("label", "Appearance"), Node("label", "Appearance"), _button("Next"))

    def wait(what, predicate, timeout=None):
        found = predicate(dialog)
        assert found, what
        return found

    monkeypatch.setattr(m, "_wait_dialog", wait)
    with pytest.raises(AssertionError, match="Appearance"):
        m.tour_shows_the_step(_context(), "Appearance")


# ---------------------------------------------------------------- completion


def test_completion_poll_waits_for_the_asynchronous_write(monkeypatch, capsys):
    fake, _ = _ssh({m.READ: [(LISTED_ARMED, 0), (LISTED_COMPLETED, 0)]})
    monkeypatch.setattr(m.base, "run_ssh", fake)
    m.tour_records_completed(_context())
    out = capsys.readouterr().out
    assert "CHAIRLIFT first-run: recorded disposition='completed' completed-version='26.11.9'" in out


def test_completion_fails_when_only_the_disposition_is_recorded(monkeypatch):
    listed = "\n".join([
        f"{m.SCHEMA} completed-version ''",
        f"{m.SCHEMA} disposition 'completed'",
    ])
    fake, _ = _ssh({m.READ: (listed, 0)})
    monkeypatch.setattr(m.base, "run_ssh", fake)
    with pytest.raises(AssertionError, match="no completed-version"):
        m.tour_records_completed(_context())


def test_completion_times_out_when_the_disposition_stays_undecided(monkeypatch):
    monkeypatch.setattr(m, "DISPOSITION_TIMEOUT", 0)
    fake, _ = _ssh({m.READ: (LISTED_ARMED, 0)})
    monkeypatch.setattr(m.base, "run_ssh", fake)
    with pytest.raises(AssertionError, match="disposition to be 'completed'"):
        m.tour_records_completed(_context())


# ---------------------------------------------------------------- relaunch


def test_no_tour_waits_a_quiet_moment_and_checks_the_arguments(monkeypatch, capsys):
    slept = []
    monkeypatch.setattr(m.base, "sleep", slept.append)
    monkeypatch.setattr(m, "_current_dialog", lambda: None)
    monkeypatch.setattr(m.base, "gui_pid", lambda _context: 123)
    monkeypatch.setattr(m.base, "process_arguments", lambda _context, _pid: ["chairlift"])
    m.no_first_run_tour_is_showing(_context())
    assert slept == [m.QUIET_SECONDS]
    assert "showed no tour" in capsys.readouterr().out


def test_no_tour_fails_when_the_dialog_came_back(monkeypatch):
    monkeypatch.setattr(m, "_current_dialog", lambda: _dialog("Welcome to Bluefin"))
    with pytest.raises(AssertionError, match="appeared again after 'completed'"):
        m.no_first_run_tour_is_showing(_context())

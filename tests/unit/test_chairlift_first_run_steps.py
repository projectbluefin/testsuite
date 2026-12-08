"""Unit tests for tests/chairlift/features/steps/first_run_steps.py.

SSH and the AT-SPI tree are fakes: these check command construction, settings
parsing, window and button selection, the explicit-launch guard and the
completion poll. They are logic checks, not proof of what a booted image shows.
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


def _button(label, sensitive=True):
    return Node("push button", label, actions=("click",), sensitive=sensitive)


def _window(*children):
    return Node("frame", "Control Center", children)


def _welcome_window():
    return _window(
        Node("label", m.WELCOME_TEXT),
        _button(m.SETUP_DISMISS),
        _button("Next"),
    )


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


# ---------------------------------------------------------------- window reading


def test_texts_reads_names_and_text_from_showing_nodes_only():
    shown = Node("label", "Dismiss Setup")
    hidden = Node("label", "Next", showing=False)
    window = _window(shown, hidden, Node("label", "", text="body copy"))
    assert m._texts(window) == ["Control Center", "Dismiss Setup", "body copy"]


def test_setup_is_showing_only_while_the_dismiss_button_is_published():
    assert m._setup_showing(_welcome_window()) is True
    assert m._setup_showing(_window(Node("label", m.WELCOME_TEXT))) is False
    insensitive = _window(_button(m.SETUP_DISMISS, sensitive=False))
    assert m._setup_showing(insensitive) is False


def test_page_detection_requires_the_dismiss_button_title_and_showing_page(monkeypatch):
    page = _window(Node("label", "Livery"), _button(m.SETUP_DISMISS), _button("Next"))
    monkeypatch.setattr(m.nav, "shown_pages", lambda window: ["Livery"] if window is page else [])
    assert m._page_showing(page, "Livery") is True
    assert m._page_showing(page, "Apps") is False
    assert m._page_showing(_window(Node("label", "Livery")), "Livery") is False


def test_page_detection_does_not_need_the_collapsed_sidebar(monkeypatch):
    # The setup collapses the split view, so the sidebar row is not readable;
    # the destination page's own grouping is enough.
    def no_sidebar(_window):
        raise AssertionError("the setup page read must not depend on the sidebar")

    monkeypatch.setattr(m.nav, "page_is_showing", no_sidebar)
    monkeypatch.setattr(m.nav, "selected_pages", no_sidebar)
    page = _window(
        Node("grouping", "Livery"),
        Node("label", "Livery"),
        _button(m.SETUP_DISMISS),
        _button("Next"),
    )
    assert m._page_showing(page, "Livery") is True


def test_features_needs_its_developer_mode_content(monkeypatch):
    monkeypatch.setattr(m.nav, "shown_pages", lambda _window: ["Features"])
    bare = _window(Node("label", "Features"), _button(m.SETUP_DISMISS))
    populated = _window(
        Node("label", "Features"),
        Node("label", "Developer Mode"),
        _button(m.SETUP_DISMISS),
    )
    assert m._page_showing(bare, "Features") is False
    assert m._page_showing(populated, "Features") is True


def test_conclusion_needs_you_are_ready_and_finish():
    assert m._conclusion_showing(
        _window(Node("label", m.READY_TEXT), _button(m.SETUP_DISMISS), _button("Finish"))
    ) is True
    assert m._conclusion_showing(
        _window(Node("label", m.READY_TEXT), _button(m.SETUP_DISMISS), _button("Next"))
    ) is False


# ---------------------------------------------------------------- buttons


def test_press_uses_the_buttons_primary_action(monkeypatch):
    button = _button("Next")
    window = _window(button)
    used = MagicMock()
    monkeypatch.setattr(m.base, "activate", used)
    assert m._press(window, "Next") is used.return_value
    used.assert_called_once_with(button)


def test_press_refuses_an_insensitive_or_actionless_button(monkeypatch):
    monkeypatch.setattr(m.base, "ROW_TIMEOUT", 0)
    window = _window(_button("Next", sensitive=False))
    with pytest.raises(AssertionError, match="button 'Next' in the setup"):
        m._press(window, "Next")


# ---------------------------------------------------------------- arming


def test_setup_has_not_run_stops_the_app_resets_both_keys_and_reads_them_back(monkeypatch, capsys):
    fake, calls = _ssh({m.RESET: ("", 0), m.READ: (LISTED_ARMED, 0)})
    monkeypatch.setattr(m.base, "run_ssh", fake)
    stop = MagicMock()
    monkeypatch.setattr(m.base, "stop_app_instances", stop)
    monkeypatch.setattr(m.base, "_closed", lambda _context: True)
    m.setup_has_not_run(_context())
    stop.assert_called_once_with("chairlift")
    assert calls[0] == m.RESET
    assert f"gsettings reset {m.SCHEMA} completed-version" in m.RESET
    assert f"gsettings reset {m.SCHEMA} disposition" in m.RESET
    assert m.RESET.startswith(m.base.SESSION)
    out = capsys.readouterr().out
    assert "CHAIRLIFT first-run: armed the setup: disposition='not-addressed' completed-version=''" in out


def test_setup_has_not_run_fails_when_the_reset_leaves_a_decision(monkeypatch):
    fake, _ = _ssh({m.RESET: ("", 0), m.READ: (LISTED_COMPLETED, 0)})
    monkeypatch.setattr(m.base, "run_ssh", fake)
    monkeypatch.setattr(m.base, "stop_app_instances", MagicMock())
    monkeypatch.setattr(m.base, "_closed", lambda _context: True)
    with pytest.raises(AssertionError, match="after a reset, not 'not-addressed'"):
        m.setup_has_not_run(_context())


def test_setup_has_not_run_explains_a_missing_schema(monkeypatch):
    fake, _ = _ssh({m.RESET: ("No such schema\n", 1)})
    monkeypatch.setattr(m.base, "run_ssh", fake)
    monkeypatch.setattr(m.base, "stop_app_instances", MagicMock())
    monkeypatch.setattr(m.base, "_closed", lambda _context: True)
    with pytest.raises(AssertionError, match="GSettings schema is missing"):
        m.setup_has_not_run(_context())


# ---------------------------------------------------------------- launch


def test_launch_requests_the_setup_explicitly(monkeypatch):
    launch = MagicMock()
    monkeypatch.setattr(m.base, "_launch", launch)
    context = _context()
    m.launch_control_centers_setup(context)
    launch.assert_called_once_with(context, "--first-run")


# ---------------------------------------------------------------- welcome


def test_welcome_screen_requires_the_text_and_both_buttons(monkeypatch, capsys):
    window = _welcome_window()
    monkeypatch.setattr(m, "_wait_setup", lambda what, predicate, timeout=None: window)
    monkeypatch.setattr(m.base, "gui_pid", lambda _context: 123)
    monkeypatch.setattr(m.base, "process_arguments", lambda _context, _pid: ["chairlift", "--first-run"])
    m.setup_shows(_context(), "Welcome")
    out = capsys.readouterr().out
    assert "CHAIRLIFT first-run: welcome screen 'Welcome to'" in out
    assert "explicit request (chairlift --first-run)" in out


@pytest.mark.parametrize("arguments,words", [
    (["chairlift", "--first-run", "--dry-run"], "preview mode"),
    (["chairlift"], "not requested explicitly"),
])
def test_welcome_screen_rejects_a_preview_or_unrequested_launch(monkeypatch, arguments, words):
    monkeypatch.setattr(m, "_wait_setup", lambda what, predicate, timeout=None: _welcome_window())
    monkeypatch.setattr(m.base, "gui_pid", lambda _context: 123)
    monkeypatch.setattr(m.base, "process_arguments", lambda _context, _pid: arguments)
    with pytest.raises(AssertionError, match=words):
        m.setup_shows(_context(), "Welcome")


# ---------------------------------------------------------------- pages


def test_page_step_reports_the_forward_button(monkeypatch, capsys):
    window = _window(Node("label", "Livery"), _button(m.SETUP_DISMISS), _button("Next"))
    monkeypatch.setattr(m, "_wait_setup", lambda what, predicate, timeout=None: window)
    monkeypatch.setattr(m, "_page_showing", lambda _window, title: title == "Livery")
    m.setup_shows(_context(), "Livery")
    assert "'Livery' page showing; forward button(s) on screen: ['Next']" in capsys.readouterr().out


def test_conclusion_step_reports_the_finish_button(monkeypatch, capsys):
    window = _window(Node("label", m.READY_TEXT), _button(m.SETUP_DISMISS), _button("Finish"))
    monkeypatch.setattr(m, "_wait_setup", lambda what, predicate, timeout=None: window)
    m.setup_shows(_context(), "Conclusion")
    assert "conclusion 'You Are Ready' with a Finish button" in capsys.readouterr().out


def test_press_step_uses_the_buttons_action(monkeypatch, capsys):
    window = _window(_button("Next"))
    monkeypatch.setattr(m, "_wait_setup", lambda what, predicate, timeout=None: window)
    monkeypatch.setattr(m.base, "activate", lambda _node: "click")
    m.press_in_the_setup(_context(), "Next")
    assert "pressed 'Next' with the AT-SPI action 'click'" in capsys.readouterr().out


def test_press_until_the_setup_shows_presses_again_after_a_refusal(monkeypatch, capsys):
    # ChairLift turns Next on Features down while its startup update check
    # runs and stays on the page; the second press, after the check, advances.
    window = _window(_button("Next"))
    monkeypatch.setattr(m.base, "_window", lambda: window)
    state = {"page": "Features"}
    presses = []

    def activate(_node):
        presses.append(1)
        if len(presses) == 2:
            state["page"] = "Apps"
        return "click"

    monkeypatch.setattr(m, "_page_showing", lambda _window, title: state["page"] == title)
    monkeypatch.setattr(m.base, "activate", activate)
    m.press_until_the_setup_shows(_context(), "Next", "Features", "Apps")
    assert len(presses) == 2
    assert "'Apps' showed after 2 press(es) of 'Next' from 'Features'" in capsys.readouterr().out


def test_press_until_the_setup_shows_waits_out_an_insensitive_next(monkeypatch):
    # While the Bluefin CLI install runs, ChairLift makes Next insensitive;
    # pressing it then would fail the step instead of waiting.
    state = {"page": "Features", "sensitive": False}
    sensitive = _window(_button("Next"))
    insensitive = _window(_button("Next", sensitive=False))
    reads = []

    def window():
        reads.append(1)
        if len(reads) > 1:
            state["sensitive"] = True
        return sensitive if state["sensitive"] else insensitive

    monkeypatch.setattr(m.base, "_window", window)
    monkeypatch.setattr(m, "_page_showing", lambda _window, title: state["page"] == title)
    pressed = []

    def activate(_node):
        pressed.append(1)
        state["page"] = "Apps"
        return "click"

    monkeypatch.setattr(m.base, "activate", activate)
    m.press_until_the_setup_shows(_context(), "Next", "Features", "Apps")
    assert len(pressed) == 1


def test_press_until_the_setup_shows_does_not_press_the_page_it_waits_for(monkeypatch, capsys):
    # ChairLift ends the Bluefin CLI install by making Next sensitive and
    # showing Apps in one callback (window.go:830-839). Ending it just after
    # the button read leaves the fixed order with an insensitive Next, while
    # reading the page first arms a press on Apps' Next and skips Apps.
    world = {"page": "Features", "installing": True, "reads": 0, "presses": []}
    production_button = m._button

    def read():
        world["reads"] += 1
        if world["reads"] == 2:
            # The install ends right after this read.
            world["installing"] = False
            world["page"] = "Apps"

    def window():
        return _window(_button("Next", sensitive=not world["installing"]))

    def page_showing(_window, title):
        showing = world["page"] == title
        read()
        return showing

    def button(_window_node, label):
        found = production_button(window(), label)
        read()
        return found

    def activate(node):
        world["presses"].append(node)
        return "click"

    monkeypatch.setattr(m.base, "_window", window)
    monkeypatch.setattr(m, "_page_showing", page_showing)
    monkeypatch.setattr(m, "_button", button)
    monkeypatch.setattr(m.base, "activate", activate)
    m.press_until_the_setup_shows(_context(), "Next", "Features", "Apps")
    assert world["presses"] == []
    assert "'Apps' showed after 0 press(es) of 'Next' from 'Features'" in capsys.readouterr().out


def test_press_until_the_setup_shows_fails_when_the_page_never_advances(monkeypatch):
    monkeypatch.setattr(m, "SETUP_STEP_TIMEOUT", 0)
    monkeypatch.setattr(m.nav, "CHECK_TIMEOUT", 0)
    window = _window(_button("Next"))
    monkeypatch.setattr(m.base, "_window", lambda: window)
    monkeypatch.setattr(m, "_page_showing", lambda _window, title: title == "Features")
    monkeypatch.setattr(m.base, "activate", lambda _node: "click")
    with pytest.raises(AssertionError, match="the 'Apps' setup page not reached"):
        m.press_until_the_setup_shows(_context(), "Next", "Features", "Apps")


def test_setup_closes_waits_for_control_center_to_exit(monkeypatch, capsys):
    fake, _ = _ssh({"pgrep": [("1234", 0), ("", 1)]})
    monkeypatch.setattr(m.base, "run_ssh", fake)
    m.setup_closes(_context())
    assert "Control Center exited" in capsys.readouterr().out


def test_setup_closes_fails_while_control_center_keeps_running(monkeypatch):
    fake, _ = _ssh({"pgrep": [("1234", 0)]})
    monkeypatch.setattr(m.base, "run_ssh", fake)
    monkeypatch.setattr(m, "SETUP_STEP_TIMEOUT", 0)
    with pytest.raises(AssertionError, match="Control Center to exit after Finish"):
        m.setup_closes(_context())


# ---------------------------------------------------------------- completion


def test_completion_poll_waits_for_the_asynchronous_write(monkeypatch, capsys):
    fake, _ = _ssh({m.READ: [(LISTED_ARMED, 0), (LISTED_COMPLETED, 0)]})
    monkeypatch.setattr(m.base, "run_ssh", fake)
    m.setup_records_completed(_context())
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
        m.setup_records_completed(_context())


def test_completion_times_out_when_the_disposition_stays_undecided(monkeypatch):
    monkeypatch.setattr(m, "DISPOSITION_TIMEOUT", 0)
    fake, _ = _ssh({m.READ: (LISTED_ARMED, 0)})
    monkeypatch.setattr(m.base, "run_ssh", fake)
    with pytest.raises(AssertionError, match="disposition to be 'completed'"):
        m.setup_records_completed(_context())


# ---------------------------------------------------------------- relaunch


def test_no_setup_waits_a_quiet_moment_and_checks_the_arguments(monkeypatch, capsys):
    slept = []
    monkeypatch.setattr(m.base, "sleep", slept.append)
    monkeypatch.setattr(m.base, "_window", lambda: _window(Node("label", "Updates")))
    monkeypatch.setattr(m.base, "gui_pid", lambda _context: 123)
    monkeypatch.setattr(m.base, "process_arguments", lambda _context, _pid: ["chairlift"])
    m.no_setup_is_showing(_context())
    assert slept == [m.QUIET_SECONDS]
    assert "showed no setup" in capsys.readouterr().out


def test_no_setup_fails_when_the_wizard_came_back(monkeypatch):
    monkeypatch.setattr(m.base, "_window", lambda: _welcome_window())
    with pytest.raises(AssertionError, match="appeared again after 'completed'"):
        m.no_setup_is_showing(_context())


def test_no_setup_fails_when_the_relaunch_asked_for_it(monkeypatch):
    monkeypatch.setattr(m.base, "_window", lambda: _window(Node("label", "Updates")))
    monkeypatch.setattr(m.base, "gui_pid", lambda _context: 123)
    monkeypatch.setattr(m.base, "process_arguments", lambda _context, _pid: ["chairlift", "--first-run"])
    with pytest.raises(AssertionError, match="asked for the setup"):
        m.no_setup_is_showing(_context())

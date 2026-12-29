"""Unit tests for gnome_calculator_steps.py pure helper functions."""
import sys
import types
from unittest.mock import MagicMock, patch

import pytest


# ---------------------------------------------------------------------------
# Import helper
# ---------------------------------------------------------------------------

def _import_calculator_steps(tree_available: bool = True):
    behave_stub = types.ModuleType("behave")
    behave_stub.step = lambda *a, **kw: (lambda f: f)
    sys.modules["behave"] = behave_stub

    dogtail_stub = types.ModuleType("dogtail")
    tree_stub = types.ModuleType("dogtail.tree")
    if tree_available:
        tree_stub.root = MagicMock()
    sys.modules["dogtail"] = dogtail_stub
    sys.modules["dogtail.tree"] = tree_stub

    qecore_stub = types.ModuleType("qecore")
    qecore_common_stub = types.ModuleType("qecore.common_steps")
    sys.modules["qecore"] = qecore_stub
    sys.modules["qecore.common_steps"] = qecore_common_stub

    app_support_stub = types.ModuleType("app_support")
    app_support_stub.atspi_click = MagicMock()
    app_support_stub.launch_background = MagicMock()
    from tests.shared import app_support as shared_app_support  # noqa: PLC0415
    app_support_stub.describe_subtree = shared_app_support.describe_subtree
    app_support_stub.newest_active_frame = shared_app_support.newest_active_frame
    app_support_stub.node_text = shared_app_support.node_text
    app_support_stub.stop_app_instances = MagicMock()
    sys.modules["app_support"] = app_support_stub

    for key in list(sys.modules):
        if "gnome_calculator_steps" in key:
            del sys.modules[key]

    import tests.smoke.features.steps.gnome_calculator_steps as m  # noqa: PLC0415
    return m


# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

class TestCalculatorConstants:
    def test_app_names_is_tuple(self):
        m = _import_calculator_steps()
        assert isinstance(m.CALCULATOR_APP_NAMES, tuple)
        assert "gnome-calculator" in m.CALCULATOR_APP_NAMES

    def test_button_roles_is_set(self):
        m = _import_calculator_steps()
        assert isinstance(m.BUTTON_ROLES, set)
        assert "push button" in m.BUTTON_ROLES

    def test_display_roles_is_set(self):
        m = _import_calculator_steps()
        assert isinstance(m.DISPLAY_ROLES, set)
        assert "text" in m.DISPLAY_ROLES

    def test_button_aliases_is_dict(self):
        m = _import_calculator_steps()
        assert isinstance(m.BUTTON_ALIASES, dict)
        assert "+" in m.BUTTON_ALIASES
        assert "=" in m.BUTTON_ALIASES
        assert "clear" in m.BUTTON_ALIASES

    def test_button_aliases_plus_has_plus_symbol(self):
        m = _import_calculator_steps()
        assert "+" in m.BUTTON_ALIASES["+"]

    def test_button_aliases_equals_has_equals_word(self):
        m = _import_calculator_steps()
        assert "equals" in m.BUTTON_ALIASES["="]


# ---------------------------------------------------------------------------
# _normalize
# ---------------------------------------------------------------------------

class TestNormalize:
    def test_strips_whitespace(self):
        m = _import_calculator_steps()
        assert m._normalize("  5  ") == "5"

    def test_casefolds(self):
        m = _import_calculator_steps()
        assert m._normalize("CLEAR") == "clear"

    def test_replaces_em_dash_with_hyphen(self):
        m = _import_calculator_steps()
        assert m._normalize("−") == "-"

    def test_replaces_en_dash_with_hyphen(self):
        m = _import_calculator_steps()
        assert m._normalize("–") == "-"

    def test_returns_empty_string_for_none(self):
        m = _import_calculator_steps()
        assert m._normalize(None) == ""  # type: ignore[arg-type]

    def test_returns_empty_string_for_empty(self):
        m = _import_calculator_steps()
        assert m._normalize("") == ""

    def test_leaves_digits_unchanged(self):
        m = _import_calculator_steps()
        assert m._normalize("42") == "42"

    def test_normalizes_combined(self):
        m = _import_calculator_steps()
        assert m._normalize("  AC  ") == "ac"


# ---------------------------------------------------------------------------
# _button_targets
# ---------------------------------------------------------------------------

class TestButtonTargets:
    def test_returns_set(self):
        m = _import_calculator_steps()
        result = m._button_targets("5")
        assert isinstance(result, set)

    def test_digit_maps_to_itself(self):
        m = _import_calculator_steps()
        result = m._button_targets("5")
        assert "5" in result

    def test_plus_maps_to_aliases(self):
        m = _import_calculator_steps()
        result = m._button_targets("+")
        assert "plus" in result or "+" in result

    def test_equals_maps_to_equals_word(self):
        m = _import_calculator_steps()
        result = m._button_targets("=")
        assert "equals" in result

    def test_clear_maps_to_ac(self):
        m = _import_calculator_steps()
        result = m._button_targets("clear")
        assert "ac" in result

    def test_normalized_alias_lookup(self):
        m = _import_calculator_steps()
        # "CLEAR" should also find clear's aliases
        result = m._button_targets("CLEAR")
        assert "ac" in result or "clear" in result

    def test_divide_slash_maps_to_divide(self):
        m = _import_calculator_steps()
        result = m._button_targets("÷")
        assert "divide" in result or "/" in result

    def test_subtract_maps_to_minus(self):
        m = _import_calculator_steps()
        result = m._button_targets("-")
        assert "minus" in result or "-" in result


# ---------------------------------------------------------------------------
# _skip_if_no_atspi
# ---------------------------------------------------------------------------

class TestSkipIfNoAtspi:
    def test_returns_false_when_tree_available(self):
        m = _import_calculator_steps()
        assert m._skip_if_no_atspi(MagicMock()) is False

    def test_returns_true_when_tree_is_none(self):
        m = _import_calculator_steps(tree_available=False)
        m.tree = None
        context = MagicMock()
        assert m._skip_if_no_atspi(context) is True

    def test_skip_message_contains_atspi(self):
        m = _import_calculator_steps(tree_available=False)
        m.tree = None
        context = MagicMock()
        m._skip_if_no_atspi(context)
        assert "AT-SPI" in context.scenario.skip.call_args[0][0]


# ---------------------------------------------------------------------------
# calculator_is_no_longer_running
# ---------------------------------------------------------------------------

class _RetryingRoot:
    """``tree.root`` whose per-name lookup costs dogtail's default retry wait."""

    def __init__(self, clock, apps=()):
        self.clock = clock
        self.apps = list(apps)
        self.application_calls = []

    def applications(self):
        return list(self.apps)

    def application(self, name):
        self.application_calls.append(name)
        self.clock.now += 10  # dogtail retries ~10s before raising
        raise LookupError(name)


class _Frame:
    roleName = "frame"
    showing = True


class _App:
    def __init__(self, name, frames=()):
        self.name = name
        self.frames = list(frames)

    def findChildren(self, predicate):  # noqa: N802 - dogtail API
        return [frame for frame in self.frames if predicate(frame)]


class TestCalculatorIsNoLongerRunning:
    def _run(self, monkeypatch, apps):
        m = _import_calculator_steps()
        clock = types.SimpleNamespace(now=0.0)
        root = _RetryingRoot(clock, apps)
        monkeypatch.setattr(m, "tree", types.SimpleNamespace(root=root))
        monkeypatch.setattr(m, "sleep", lambda s: setattr(clock, "now", clock.now + s))
        return m, clock, root

    def test_missing_app_returns_without_retrying_lookup(self, monkeypatch):
        m, clock, root = self._run(monkeypatch, [])
        m.calculator_is_no_longer_running(MagicMock())
        assert clock.now == 0.0
        assert root.application_calls == []

    def test_app_without_visible_frames_counts_as_closed(self, monkeypatch):
        m, clock, root = self._run(monkeypatch, [_App("Calculator")])
        m.calculator_is_no_longer_running(MagicMock())
        assert clock.now == 0.0

    def test_visible_app_fails_within_nominal_budget(self, monkeypatch):
        m, clock, root = self._run(monkeypatch, [_App("gnome-calculator", [_Frame()])])
        with pytest.raises(AssertionError, match="GNOME Calculator is still visible"):
            m.calculator_is_no_longer_running(MagicMock())
        assert clock.now == 10.0  # 20 polls x 0.5s, nothing multiplied
        assert root.application_calls == []


class TestCalculatorApp:
    def _run(self, monkeypatch, apps):
        m = _import_calculator_steps()
        clock = types.SimpleNamespace(now=0.0)
        root = _RetryingRoot(clock, apps)
        monkeypatch.setattr(m, "tree", types.SimpleNamespace(root=root))
        return m, clock, root

    def test_returns_app_matching_any_alias(self, monkeypatch):
        app = _App("Calculator")
        m, clock, root = self._run(monkeypatch, [_App("gnome-shell"), app])
        assert m._calculator_app() is app
        assert root.application_calls == []

    def test_missing_app_fails_without_retrying_lookup(self, monkeypatch):
        m, clock, root = self._run(monkeypatch, [])
        with pytest.raises(AssertionError, match="GNOME Calculator application was not found via AT-SPI: none of .* registered"):
            m._calculator_app()
        assert clock.now == 0.0
        assert root.application_calls == []


# ---------------------------------------------------------------------------
# Display lookup ignores keypad labels (#1211)
# ---------------------------------------------------------------------------

class _Node:
    """Minimal dogtail-like node: children, parent links and a recursive findChildren."""

    def __init__(self, role, name="", text="", children=(), showing=True):
        self.roleName = role
        self.name = name
        self.text = text
        self.showing = showing
        self.parent = None
        self.children = list(children)
        for child in self.children:
            child.parent = self

    def findChildren(self, predicate):  # noqa: N802 - dogtail API
        found = []
        for child in self.children:
            if predicate(child):
                found.append(child)
            found.extend(child.findChildren(predicate))
        return found


def _keypad(*labels):
    return [_Node("button", name=label, children=[_Node("label", name=label)]) for label in labels]


class TestDisplayLookupIgnoresKeypad:
    def setup_method(self):
        self.m = _import_calculator_steps()

    def test_window_of_only_buttons_does_not_show_three(self):
        window = _Node("frame", children=_keypad("1", "2", "3", "+", "="))
        with patch.object(self.m, "_calculator_window", return_value=window), \
             patch.object(self.m, "sleep"):
            with pytest.raises(AssertionError, match="Expected calculator display to show '3'"):
                self.m.calculator_display_shows(MagicMock(), "3")

    def test_menu_button_label_is_not_a_candidate(self):
        menu = _Node("toggle button", name="Basic", children=[_Node("label", name="Basic")])
        window = _Node("frame", children=[menu])
        assert self.m._display_candidates(window) == []

    def test_display_text_outside_buttons_matches(self):
        display = _Node("text", text="42")
        window = _Node("frame", children=[_Node("panel", children=[display]), *_keypad("4", "2")])
        with patch.object(self.m, "_calculator_window", return_value=window), \
             patch.object(self.m, "sleep"):
            self.m.calculator_display_shows(MagicMock(), "42")

    def test_failure_message_includes_window_tree(self):
        window = _Node("frame", children=_keypad("7"))
        with patch.object(self.m, "_calculator_window", return_value=window), \
             patch.object(self.m, "sleep"):
            with pytest.raises(AssertionError, match="(?s)Calculator window tree:.*button name='7'"):
                self.m.calculator_display_shows(MagicMock(), "42")


class TestCalculatorLaunchStopsRunningInstances:
    def test_launch_stops_previous_instances_first(self):
        m = _import_calculator_steps()
        calls = []
        m.stop_app_instances = lambda name, **kw: calls.append(("stop", name))
        m.launch_background = lambda targets: calls.append(("launch", targets[0][1])) or "command"
        m.launch_calculator_via_command(MagicMock())
        assert calls == [("stop", "gnome-calculator"), ("launch", "gnome-calculator")]


class TestCalculatorDisplayIsCleared:
    def setup_method(self):
        self.m = _import_calculator_steps()

    def _check(self, window):
        with patch.object(self.m, "_calculator_window", return_value=window), \
             patch.object(self.m, "sleep"):
            self.m.calculator_display_is_cleared(MagicMock())

    def test_empty_field_is_cleared(self):
        self._check(_Node("frame", children=[_Node("text", text=""), *_keypad("8", "1")]))

    def test_zero_field_is_cleared(self):
        self._check(_Node("frame", children=[_Node("entry", text="0")]))

    def test_leftover_expression_fails(self):
        with pytest.raises(AssertionError, match="empty or 0, found \\['8\\+1'\\]"):
            self._check(_Node("frame", children=[_Node("text", text="8+1")]))

    def test_window_without_input_field_fails(self):
        # Keypad labels alone must not read as a cleared display.
        with pytest.raises(AssertionError, match="empty or 0, found \\[\\]"):
            self._check(_Node("frame", children=_keypad("0", "1")))

    def test_history_label_is_ignored(self):
        self._check(_Node("frame", children=[_Node("list", children=[_Node("label", name="8+1")]), _Node("text", text="")]))


class TestCalculatorUsesAtspiClick:
    def test_click_button_uses_atspi_click(self):
        m = _import_calculator_steps()
        button = _Node("button", name="1")
        with patch.object(m, "_calculator_button", return_value=button), \
             patch.object(m, "atspi_click") as click, \
             patch.object(m, "sleep"):
            m.click_calculator_button(MagicMock(), "1")
        click.assert_called_once_with(button)

    def test_clear_display_uses_atspi_click(self):
        m = _import_calculator_steps()
        clear_btn = _Node("button", name="C")
        with patch.object(m, "_calculator_button", return_value=clear_btn), \
             patch.object(m, "atspi_click") as click, \
             patch.object(m, "sleep"):
            m.clear_calculator_display(MagicMock())
        click.assert_called_once_with(clear_btn)

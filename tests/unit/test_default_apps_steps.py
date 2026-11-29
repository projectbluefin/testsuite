"""Unit tests for tests/smoke/features/steps/default_apps_steps.py.

The module drives AT-SPI and the guest over SSH. These tests stub ``behave``,
``dogtail``, the smoke ``app_support`` shim and ``steps.steps``, then check the
pure logic: the app table against the feature file, the not-installed failure
(never a skip), process-id parsing, window and control matching, the close
request, and that a launched app is stopped even when the check fails.
"""
import re
import sys
import types
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

FEATURE = Path(__file__).resolve().parents[1] / "smoke" / "features" / "default_apps.feature"


def _import_default_apps(tree_available: bool = True):
    behave_stub = types.ModuleType("behave")
    behave_stub.step = lambda *a, **kw: (lambda f: f)
    sys.modules["behave"] = behave_stub

    dogtail_stub = types.ModuleType("dogtail")
    tree_stub = types.ModuleType("dogtail.tree")
    if tree_available:
        tree_stub.root = MagicMock()
        dogtail_stub.tree = tree_stub
        sys.modules["dogtail.tree"] = tree_stub
    else:
        sys.modules["dogtail.tree"] = None
    sys.modules["dogtail"] = dogtail_stub

    app_support_stub = types.ModuleType("app_support")
    app_support_stub.describe_subtree = MagicMock(return_value="(subtree)")
    app_support_stub.launch_background = MagicMock(return_value="command:x")
    app_support_stub.stop_app_instances = MagicMock()
    sys.modules["app_support"] = app_support_stub

    # The smoke steps directory is only on sys.path inside a behave run, so
    # provide a `steps` package stub with a __path__ for `steps.steps`.
    steps_pkg_stub = types.ModuleType("steps")
    steps_pkg_stub.__path__ = []
    steps_mod_stub = types.ModuleType("steps.steps")
    steps_mod_stub._run_host = MagicMock(return_value=("", 0, ""))
    steps_mod_stub._shell_eval = MagicMock(return_value="(true, '')")
    steps_pkg_stub.steps = steps_mod_stub
    sys.modules["steps"] = steps_pkg_stub
    sys.modules["steps.steps"] = steps_mod_stub

    for key in list(sys.modules):
        if "default_apps_steps" in key:
            del sys.modules[key]

    import tests.smoke.features.steps.default_apps_steps as m  # noqa: PLC0415
    return m


@pytest.fixture
def mod():
    return _import_default_apps()


class Node:
    """A minimal accessible node: role, name, showing, children, process id."""

    def __init__(self, role="", name="", showing=True, children=(), pid=-1):
        self.roleName = role
        self.name = name
        self.showing = showing
        self.children = list(children)
        self._pid = pid

    def get_process_id(self):
        return self._pid

    def findChildren(self, pred):  # noqa: N802 - dogtail's name
        found, queue = [], list(self.children)
        while queue:
            node = queue.pop(0)
            if pred(node):
                found.append(node)
            queue.extend(node.children)
        return found


def _window(app, name=None, controls=None, showing=True):
    controls = app.controls if controls is None else controls
    inner = [Node(role, cname) for role, cname in controls]
    return Node("frame", app.window_name if name is None else name, showing, [Node("panel", "", True, inner)])


def _ctx():
    ctx = MagicMock()
    ctx.scenario.skip = MagicMock()
    return ctx


class TestAppTable:
    def test_every_feature_label_is_in_the_table(self, mod):
        labels = re.findall(r'the "([^"]+)" app that the image ships', FEATURE.read_text(encoding="utf-8"))
        assert len(labels) == 4
        assert sorted(labels) == sorted(mod.SHIPPED_APPS)

    def test_each_app_has_a_command_a_desktop_file_and_two_controls(self, mod):
        for app in mod.SHIPPED_APPS.values():
            assert app.command and " " not in app.command
            assert app.desktop_id.endswith(".desktop")
            assert len(app.controls) == 2

    def test_values_read_from_the_probe_trees(self, mod):
        disks = mod.SHIPPED_APPS["Disks"]
        assert (disks.command, disks.app_names, disks.window_name) == ("gnome-disks", ("gnome-disks",), "Disks")
        assert mod.SHIPPED_APPS["Ghostty"].app_names == ()
        assert ("button", "Start") in mod.SHIPPED_APPS["Tour"].controls

    def test_flatpak_preinstalls_are_not_launched_as_shipped_apps(self, mod):
        # Dakota preinstalls these as Flatpaks (projectbluefin/dakota#1914).
        assert "Disk Usage Analyzer" not in mod.SHIPPED_APPS
        assert "Papers" not in mod.SHIPPED_APPS


class TestParsePids:
    def test_reads_one_pid_per_line(self, mod):
        assert mod.parse_pids("123\n456\n") == {123, 456}

    def test_ignores_non_numbers_and_empty_output(self, mod):
        assert mod.parse_pids("abc\n12x\n") == set()
        assert mod.parse_pids("") == set()
        assert mod.parse_pids(None) == set()

    def test_running_pids_runs_pgrep_exactly_on_the_15_character_name(self, mod):
        with patch.object(mod, "_run_host", return_value=("77\n", 0, "")) as run_host:
            assert mod.running_pids("a-very-long-command-name") == {77}
        cmd = run_host.call_args.args[0]
        assert cmd.startswith("pgrep -x a-very-long-com ")


class TestShipped:
    def test_nothing_missing(self, mod):
        assert mod.missing_parts(mod.SHIPPED_APPS["Disks"], 0, 0) == []

    def test_names_the_missing_desktop_file_and_command(self, mod):
        app = mod.SHIPPED_APPS["Tour"]
        assert mod.missing_parts(app, 1, 0) == ["/usr/share/applications/org.gnome.Tour.desktop"]
        assert mod.missing_parts(app, 0, 1) == ["the gnome-tour command"]
        assert len(mod.missing_parts(app, 1, 127)) == 2

    def test_assert_shipped_fails_when_the_desktop_file_is_absent(self, mod):
        with patch.object(mod, "_run_host", side_effect=[("", 1, ""), ("", 0, "")]):
            with pytest.raises(AssertionError, match="Tweaks is not installed.*org.gnome.tweaks.desktop"):
                mod._assert_shipped(mod.SHIPPED_APPS["Tweaks"])


class TestMatchWindow:
    def test_matches_name_and_controls(self, mod):
        app = mod.SHIPPED_APPS["Disks"]
        frame = _window(app)
        window, problems = mod.match_window(app, Node("application", "gnome-disks", children=[frame]))
        assert window is frame and problems == []

    def test_wrong_application_name(self, mod):
        app = mod.SHIPPED_APPS["Disks"]
        window, problems = mod.match_window(app, Node("application", "papers", children=[_window(app)]))
        assert window is None and "accessible application name 'papers'" in problems[0]

    def test_wrong_window_name(self, mod):
        app = mod.SHIPPED_APPS["Disks"]
        window, problems = mod.match_window(app, Node("application", "gnome-disks", children=[_window(app, name="Scanning")]))
        assert window is None and "window 'Scanning', expected 'Disks'" in problems[0]

    def test_missing_control(self, mod):
        app = mod.SHIPPED_APPS["Tour"]
        frame = _window(app, controls=(("button", "Start"),))
        window, problems = mod.match_window(app, Node("application", "gnome-tour", children=[frame]))
        assert window is None and "[('label', \"Let's Begin\")]" in problems[0]

    def test_a_hidden_control_does_not_count(self, mod):
        app = mod.SHIPPED_APPS["Tour"]
        frame = _window(app)
        frame.children[0].children[1].showing = False
        window, _problems = mod.match_window(app, Node("application", "gnome-tour", children=[frame]))
        assert window is None

    def test_hidden_window_is_not_a_window(self, mod):
        app = mod.SHIPPED_APPS["Tour"]
        window, problems = mod.match_window(app, Node("application", "gnome-tour", children=[_window(app, showing=False)]))
        assert window is None and problems == ["'gnome-tour' has no showing window"]

    def test_ghostty_accepts_any_application_and_window_name(self, mod):
        app = mod.SHIPPED_APPS["Ghostty"]
        frame = _window(app, name="~")
        window, _problems = mod.match_window(app, Node("application", "Unnamed", children=[frame]))
        assert window is frame


class TestWindowPoll:
    def test_no_process(self, mod):
        window, _pids, problems, _frame = mod.window_poll(mod.SHIPPED_APPS["Disks"], set(), [])
        assert window is None and problems == ["no gnome-disks process is running"]

    def test_process_not_on_the_bus(self, mod):
        _window_, _pids, problems, _frame = mod.window_poll(mod.SHIPPED_APPS["Disks"], {5}, [])
        assert problems == ["gnome-disks processes [5] are not on the accessibility bus"]


class TestCloseJs:
    def test_targets_only_the_given_pids(self, mod):
        js = mod.close_windows_js({42, 7})
        assert "const pids = [7, 42];" in js
        assert "pids.includes(w.get_pid())" in js
        assert "w.delete(global.get_current_time())" in js


class TestStep:
    def test_unknown_label_fails(self, mod):
        with pytest.raises(AssertionError, match="Unknown app 'Nope'"):
            mod.shipped_app_opens_and_closes(_ctx(), "Nope")

    def test_skips_only_when_atspi_is_unavailable(self):
        m = _import_default_apps(tree_available=False)
        ctx = _ctx()
        m.shipped_app_opens_and_closes(ctx, "Disks")
        ctx.scenario.skip.assert_called_once()

    def test_missing_app_fails_and_is_not_launched(self, mod):
        ctx = _ctx()
        with patch.object(mod, "_run_host", return_value=("", 1, "")), \
             patch.object(mod, "launch_background") as launch:
            with pytest.raises(AssertionError, match="Ghostty is not installed"):
                mod.shipped_app_opens_and_closes(ctx, "Ghostty")
        launch.assert_not_called()
        ctx.scenario.skip.assert_not_called()

    def _guest(self, state):
        def run_host(cmd, timeout=30):
            if cmd.startswith("pgrep"):
                return ("\n".join(str(p) for p in state["pids"]), 0, "")
            return ("", 0, "")
        return run_host

    def test_launches_by_command_closes_and_waits_until_gone(self, mod):
        app = mod.SHIPPED_APPS["Disks"]
        atspi_app = Node("application", "gnome-disks", pid=42)
        state = {"pids": [99]}  # a leftover copy before the launch

        def stop(command):
            state["pids"] = []

        def launch(targets):
            state["pids"] = [42]
            atspi_app.children = [_window(app)]
            return "command:gnome-disks"

        def close(js):
            state["pids"] = []
            atspi_app.children = []
            return "(true, 'Disks pid=42')"

        mod.tree.root.applications = MagicMock(return_value=[atspi_app])
        with patch.object(mod, "_run_host", side_effect=self._guest(state)), \
             patch.object(mod, "stop_app_instances", side_effect=stop) as stopper, \
             patch.object(mod, "launch_background", side_effect=launch) as launcher, \
             patch.object(mod, "_shell_eval", side_effect=close) as shell_eval, \
             patch.object(mod, "sleep"):
            mod.shipped_app_opens_and_closes(_ctx(), "Disks")
        launcher.assert_called_once_with((("command", "gnome-disks"),))
        stopper.assert_called_once_with("gnome-disks")
        assert "const pids = [42];" in shell_eval.call_args.args[0]

    def test_window_that_never_appears_fails_and_the_app_is_stopped(self, mod):
        state = {"pids": []}

        def launch(targets):
            state["pids"] = [42]
            return "command:gnome-disks"

        mod.tree.root.applications = MagicMock(return_value=[Node("application", "gnome-disks", pid=42)])
        with patch.object(mod, "_run_host", side_effect=self._guest(state)), \
             patch.object(mod, "stop_app_instances") as stopper, \
             patch.object(mod, "launch_background", side_effect=launch), \
             patch.object(mod, "WINDOW_TIMEOUT", 0), \
             patch.object(mod, "sleep"):
            with pytest.raises(AssertionError, match="Disks did not show its window.*no showing window"):
                mod.shipped_app_opens_and_closes(_ctx(), "Disks")
        stopper.assert_called_once_with("gnome-disks")

    def test_app_that_keeps_running_after_close_fails_and_is_stopped(self, mod):
        app = mod.SHIPPED_APPS["Tweaks"]
        atspi_app = Node("application", "gnome-tweaks", pid=42, children=[_window(app)])
        state = {"pids": []}

        def launch(targets):
            state["pids"] = [42]
            return "command:gnome-tweaks"

        mod.tree.root.applications = MagicMock(return_value=[atspi_app])
        with patch.object(mod, "_run_host", side_effect=self._guest(state)), \
             patch.object(mod, "stop_app_instances") as stopper, \
             patch.object(mod, "launch_background", side_effect=launch), \
             patch.object(mod, "_shell_eval", return_value="(true, '')"), \
             patch.object(mod, "CLOSE_TIMEOUT", 0), \
             patch.object(mod, "sleep"):
            with pytest.raises(AssertionError, match=r"Tweaks is not gone.*processes still running \[42\]"):
                mod.shipped_app_opens_and_closes(_ctx(), "Tweaks")
        stopper.assert_called_once_with("gnome-tweaks")


class TestDefensiveBranches:
    """The tree can change while it is read, so every read has a fallback."""

    def test_attr_falls_back_when_the_node_raises(self, mod):
        class Exploding:
            @property
            def name(self):
                raise RuntimeError("tree changed")

        assert mod._attr(Exploding(), "name", "fallback") == "fallback"
        assert mod._name(Exploding()) == ""
        assert mod._role(Exploding()) == ""

    def test_pid_falls_back_to_minus_one(self, mod):
        class Exploding:
            def get_process_id(self):
                raise RuntimeError("tree changed")

        assert mod._pid(Exploding()) == -1

    def test_find_reports_a_missing_control_when_the_tree_raises(self, mod):
        class Exploding:
            def findChildren(self, pred):  # noqa: N802 - dogtail's name
                raise RuntimeError("tree changed")

        assert mod._find(Exploding(), "label", "Tweaks") is False
        app = mod.SHIPPED_APPS["Tweaks"]
        assert mod.missing_controls(app, Exploding()) == list(app.controls)

    def test_apps_of_is_empty_when_the_bus_cannot_be_read(self, mod):
        assert mod._apps_of(set()) == []
        with patch.object(mod.tree.root, "applications", side_effect=RuntimeError("bus gone")):
            assert mod._apps_of({42}) == []

    def test_skip_that_itself_raises_does_not_escape_the_step(self):
        m = _import_default_apps(tree_available=False)
        ctx = _ctx()
        ctx.scenario.skip.side_effect = RuntimeError("no scenario")
        m.shipped_app_opens_and_closes(ctx, "Disks")

    def test_the_wait_loops_sleep_between_polls(self, mod):
        # Both wait loops poll until a deadline. The clock is patched so the
        # deadline is crossed on the second poll, and the sleep between the
        # polls is what this covers.
        app = mod.SHIPPED_APPS["Disks"]

        with patch.object(mod, "_run_host", return_value=("", 0, "")), \
             patch.object(mod, "monotonic", side_effect=[0, 0, 100]), \
             patch.object(mod, "WINDOW_TIMEOUT", 50), \
             patch.object(mod, "sleep") as sleeper:
            with pytest.raises(AssertionError, match="Disks did not show its window"):
                mod._wait_for_window(app)
        sleeper.assert_called_once_with(mod.POLL)

        with patch.object(mod, "_run_host", return_value=("42\n", 0, "")), \
             patch.object(mod, "_apps_of", return_value=[]), \
             patch.object(mod, "monotonic", side_effect=[0, 0, 100]), \
             patch.object(mod, "CLOSE_TIMEOUT", 50), \
             patch.object(mod, "sleep") as sleeper:
            with pytest.raises(AssertionError, match="Disks is not gone"):
                mod._wait_until_gone(app, {42})
        sleeper.assert_called_once_with(mod.POLL)

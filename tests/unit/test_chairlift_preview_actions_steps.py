"""Unit tests for tests/chairlift/features/steps/preview_actions_steps.py.

The AT-SPI tree, the SSH hop and the action journal are fakes, so these
check the preview-mode guard, the journal reading and the failure messages,
not what Control Center does on a booted image.
"""
import json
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
        if "chairlift.features.steps" in key or key == "steps" or key.startswith("steps."):
            del sys.modules[key]
    import tests.chairlift.features.steps.preview_actions_steps as m  # noqa: PLC0415
    return m


with patch.dict(sys.modules):
    m = _import_module()
nav = m.nav
base = m.base


class Node:
    def __init__(self, role, name="", children=(), actions=(), checked=False, sensitive=True, showing=True):
        self.roleName = role
        self.name = name
        self.children = list(children)
        self.showing = showing
        self.actions = {action: object() for action in actions}
        self.checked = checked
        self.sensitive = sensitive
        self.done = []
        self.parent = None
        for child in self.children:
            child.parent = self

    def findChildren(self, predicate):
        found = []
        for child in self.children:
            if predicate(child):
                found.append(child)
            found.extend(child.findChildren(predicate))
        return found

    def do_action_named(self, action):
        self.done.append(action)


def _install(monkeypatch, extra=()):
    switch = Node("switch", "Get Updates Early", actions=("toggle",), checked=True)
    button = Node("button", "Clean Up", [Node("label", "Clean Up")], actions=("click",))
    window = Node("frame", "Control Center", [
        Node("list", "Navigation", [Node("list item", "Updates", [Node("label", "Updates")])]),
        Node("list item", "Get Updates Early", [Node("label", "Get Updates Early"), switch]),
        Node("list item", "Free Up Space", [Node("label", "Free Up Space"), button]),
        *extra,
    ])
    app = Node("application", "chairlift", [window])
    monkeypatch.setattr(base, "tree", SimpleNamespace(root=SimpleNamespace(applications=lambda: [app])))
    return app, window, switch, button


def _ssh(monkeypatch, responses):
    calls = []

    def fake(context, cmd, timeout=60):
        calls.append(cmd)
        for needle, answer in responses.items():
            if needle in cmd:
                if isinstance(answer, list):
                    answer = answer.pop(0) if len(answer) > 1 else answer[0]
                return answer
        return "", 0

    monkeypatch.setattr(base, "run_ssh", fake)
    return calls


PREVIEW = {"pgrep": ("4242", 0), "/proc/4242/cmdline": ("chairlift\n--dry-run", 0)}
LIVE = {"pgrep": ("4242", 0), "/proc/4242/cmdline": ("chairlift", 0)}


def _context(tmp_path, name="Turning Get Updates Early off in preview mode"):
    context = SimpleNamespace(config=SimpleNamespace(userdata={"results_dir": str(tmp_path)}),
                              scenario=SimpleNamespace(name=name))
    context.chairlift_preview_journal = m.preview_journal_path(context)
    context.chairlift_preview_switches = {}
    return context


@pytest.fixture(autouse=True)
def _fast(monkeypatch):
    monkeypatch.setattr(base, "sleep", lambda _seconds: None)
    for name in ("ROW_TIMEOUT", "ACTION_TIMEOUT"):
        monkeypatch.setattr(base, name, 0)
    monkeypatch.setattr(m, "MESSAGE_TIMEOUT", 0)


def _journal(*entries):
    return "\n".join(json.dumps(entry) for entry in entries) + "\n{\"partial", 0


DRY = {"seq": 1, "action": "channel-switch", "args": {"args": "stable"}, "suppressed": "dry-run",
       "would_run": ["pkexec", "/usr/bin/chairlift-helper", "channel-switch", "stable", "--dry-run"]}


def test_journal_path_is_per_scenario_in_the_results(tmp_path):
    context = _context(tmp_path, name="Free Up Space, in preview mode!")
    assert context.chairlift_preview_journal == str(tmp_path / "chairlift-preview-journal-free-up-space-in-preview-mode.jsonl")


def test_launch_clears_the_journal_and_passes_dry_run_and_the_journal(monkeypatch, tmp_path):
    calls = _ssh(monkeypatch, {})
    launch = MagicMock()
    monkeypatch.setattr(base, "_launch", launch)
    context = _context(tmp_path)
    context.chairlift_preview_switches = {"x": True}
    m.launch_in_preview_mode_with_the_journal(context)
    path = m.preview_journal_path(context)
    assert calls == [f"rm -f {path}"]
    launch.assert_called_once_with(context, "--dry-run", env={"CHAIRLIFT_ACTION_JOURNAL": path})
    assert context.chairlift_preview_switches == {}


def test_nothing_is_pressed_outside_preview_mode(monkeypatch, tmp_path):
    _, _, switch, button = _install(monkeypatch)
    _ssh(monkeypatch, LIVE)
    context = _context(tmp_path)
    for press in (lambda: m.flip_the_switch_in_preview_mode(context, "Get Updates Early"),
                  lambda: m.press_the_button_in_the_row(context, "Clean Up", "Free Up Space"),
                  lambda: m.confirm_in_the_dialog(context, "Switch to Game Mode")):
        with pytest.raises(AssertionError, match="not in preview mode"):
            press()
    assert switch.done == [] and button.done == []


def test_flip_records_the_state_and_waits_for_it_to_come_back(monkeypatch, tmp_path, capsys):
    _, _, switch, _ = _install(monkeypatch)
    _ssh(monkeypatch, PREVIEW)
    context = _context(tmp_path)
    m.flip_the_switch_in_preview_mode(context, "Get Updates Early")
    assert switch.done == ["toggle"] and context.chairlift_preview_switches == {"Get Updates Early": True}
    assert "flipped 'Get Updates Early' from on" in capsys.readouterr().out
    m.switch_is_back_as_it_was(context, "Get Updates Early")
    switch.checked = False
    with pytest.raises(AssertionError, match="back on and sensitive"):
        m.switch_is_back_as_it_was(context, "Get Updates Early")


def test_an_insensitive_switch_is_not_flipped(monkeypatch, tmp_path):
    _, _, switch, _ = _install(monkeypatch)
    switch.sensitive = False
    _ssh(monkeypatch, PREVIEW)
    with pytest.raises(AssertionError, match="sensitive 'Get Updates Early' switch"):
        m.flip_the_switch_in_preview_mode(_context(tmp_path), "Get Updates Early")
    assert switch.done == []


def test_press_and_confirm_use_the_named_buttons(monkeypatch, tmp_path):
    dialog_button = Node("button", "Switch to Game Mode", actions=("click",))
    dialog = Node("frame", "", [Node("alert", "Switch to Game Mode?", [Node("button", "Cancel", actions=("click",)),
                                                                       dialog_button])])
    app, _, _, button = _install(monkeypatch)
    app.children.append(dialog)
    _ssh(monkeypatch, PREVIEW)
    context = _context(tmp_path)
    m.press_the_button_in_the_row(context, "Clean Up", "Free Up Space")
    assert button.done == ["click"]
    m.confirm_in_the_dialog(context, "Switch to Game Mode")
    assert dialog_button.done == ["click"]
    with pytest.raises(AssertionError, match="a dialog button 'Restart'"):
        m.confirm_in_the_dialog(context, "Restart")


def test_journal_previews_the_exact_command(monkeypatch, tmp_path, capsys):
    _ssh(monkeypatch, {"cat ": _journal(DRY)})
    context = _context(tmp_path)
    m.the_journal_previews(context, "pkexec /usr/bin/chairlift-helper channel-switch stable --dry-run")
    assert "channel-switch would run 'pkexec /usr/bin/chairlift-helper channel-switch stable --dry-run'" in \
        capsys.readouterr().out
    m.nothing_ran(context)
    with pytest.raises(AssertionError, match="the journal holds"):
        m.the_journal_previews(context, "pkexec /usr/bin/chairlift-helper channel-switch testing --dry-run")


def test_journal_previews_the_absolute_pkexec_path(monkeypatch, tmp_path, capsys):
    # ChairLift journals /usr/bin/pkexec; the feature text keeps bare pkexec,
    # so the step must normalise the journal's first element before comparing.
    absolute = {**DRY, "would_run": ["/usr/bin/pkexec", "/usr/bin/chairlift-helper",
                                     "channel-switch", "stable", "--dry-run"]}
    _ssh(monkeypatch, {"cat ": _journal(absolute)})
    context = _context(tmp_path)
    m.the_journal_previews(context, "pkexec /usr/bin/chairlift-helper channel-switch stable --dry-run")
    # Compared against the bare-pkexec feature text and passed, so it printed
    # the journal's own absolute path without raising.
    assert "channel-switch would run '/usr/bin/pkexec /usr/bin/chairlift-helper channel-switch stable --dry-run'" in \
        capsys.readouterr().out


@pytest.mark.parametrize("entry", [
    {**DRY, "suppressed": "no", "would_run": DRY["would_run"][:-1]},
    {"seq": 2, "action": "channel-switch", "outcome": "succeeded", "exit_code": 0},
    {**DRY, "suppressed": "refused"},
])
def test_nothing_ran_fails_on_any_real_attempt(monkeypatch, tmp_path, entry):
    _ssh(monkeypatch, {"cat ": _journal(DRY, entry)})
    with pytest.raises(AssertionError, match="preview mode ran or tried to run"):
        m.nothing_ran(_context(tmp_path))


def test_no_journal_means_nothing_ran(monkeypatch, tmp_path):
    _ssh(monkeypatch, {"cat ": ("", 1)})
    m.nothing_ran(_context(tmp_path))


def test_message_is_found_anywhere_in_the_app(monkeypatch, tmp_path, capsys):
    text = "[DRY-RUN] Preview: nothing was removed — no changes made"
    toast = Node("alert", "", [Node("label", text), Node("button", "Dismiss", actions=("click",))])
    _install(monkeypatch, extra=(toast,))
    m.shows_the_message(_context(tmp_path), text)
    assert "([label])" in capsys.readouterr().out
    toast.children[0].showing = False
    with pytest.raises(AssertionError, match="the message"):
        m.shows_the_message(_context(tmp_path), text)


def test_system_state_steps(monkeypatch, tmp_path):
    _ssh(monkeypatch, {"is-enabled uupd.timer": ("enabled=enabled\nactive=active", 0)})
    m.the_system_has_automatic_updates(_context(tmp_path), "on")
    with pytest.raises(AssertionError, match="uupd.timer is not off"):
        m.the_system_has_automatic_updates(_context(tmp_path), "off")
    with pytest.raises(AssertionError, match="on or off"):
        m.the_system_has_automatic_updates(_context(tmp_path), "maybe")
    _ssh(monkeypatch, {"bootc status": (json.dumps({"status": {"staged": None}}), 0)})
    m.no_system_update_is_staged(_context(tmp_path))
    _ssh(monkeypatch, {"bootc status": (json.dumps({"status": {"staged": {"image": {}}}}), 0)})
    with pytest.raises(AssertionError, match="staged deployment"):
        m.no_system_update_is_staged(_context(tmp_path))


def test_brewfile_check(monkeypatch, tmp_path):
    calls = _ssh(monkeypatch, {"Brewfile": ("", 0)})
    m.no_brewfile_in_the_home_folder(_context(tmp_path))
    assert calls == ['test ! -e "$HOME/Brewfile" || ls -l "$HOME/Brewfile"']
    _ssh(monkeypatch, {"Brewfile": ("-rw-r--r--. 1 u u 120 Nov 28 /var/home/u/Brewfile", 0)})
    with pytest.raises(AssertionError, match="Brewfile exists"):
        m.no_brewfile_in_the_home_folder(_context(tmp_path))

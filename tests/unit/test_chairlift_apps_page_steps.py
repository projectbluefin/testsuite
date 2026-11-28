"""Unit tests for tests/chairlift/features/steps/apps_page_steps.py.

The AT-SPI tree and the SSH hop are fakes, so these check how Homebrew's
answers are read and compared, not what a booted image shows.
"""
import json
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
    import tests.chairlift.features.steps.apps_page_steps as m  # noqa: PLC0415
    return m


with patch.dict(sys.modules):
    m = _import_module()
nav = m.nav
base = m.base


class Node:
    def __init__(self, role, name="", children=(), actions=()):
        self.roleName = role
        self.name = name
        self.children = list(children)
        self.showing = True
        self.actions = {action: object() for action in actions}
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


def _package_row(name, buttons=()):
    return Node("list item", name, [Node("label", name), Node("label", "1.0"),
                                    *(Node("button", b, actions=("click",)) for b in buttons)])


def _install(monkeypatch, casks=("chairlift",), formulae=(("fzf", ("Pin fzf", "Uninstall fzf")),), counts=None):
    casks_count, formulae_count = counts or (len(casks), len(formulae))
    window = Node("frame", "Control Center", [
        Node("list", "Navigation", [Node("list item", "Apps", [Node("label", "Apps")])]),
        Node("grouping", "Apps", [
            Node("grouping", "Installed Apps", [Node("label", "Installed Apps"), Node("label", f"{casks_count} installed"),
                                                *(_package_row(c) for c in casks)]),
            Node("grouping", "Command-Line Tools", [Node("label", "Command-Line Tools"),
                                                    Node("label", f"{formulae_count} installed"),
                                                    *(_package_row(n, b) for n, b in formulae)]),
        ]),
    ])
    app = Node("application", "chairlift", [window])
    monkeypatch.setattr(base, "tree", SimpleNamespace(root=SimpleNamespace(applications=lambda: [app])))


def _ssh(monkeypatch, responses):
    calls = []

    def fake(context, cmd, timeout=60):
        calls.append(cmd)
        for needle, answer in responses.items():
            if needle in cmd:
                return answer
        return "", 0

    monkeypatch.setattr(base, "run_ssh", fake)
    return calls


@pytest.fixture(autouse=True)
def _fast(monkeypatch):
    monkeypatch.setattr(base, "sleep", lambda _seconds: None)
    monkeypatch.setattr(nav, "CONTENT_TIMEOUT", 0)


def _formulae(*entries):
    return json.dumps({"formulae": [
        {"name": name, "pinned": pinned, "installed": [{"installed_on_request": on_request}] if installed else []}
        for name, on_request, pinned, installed in entries
    ], "casks": []}), 0


def test_requested_formulae_keeps_only_those_installed_on_request():
    context = SimpleNamespace()
    with patch.object(base, "run_ssh", lambda c, cmd, timeout=60: _formulae(
        ("fzf", True, False, True), ("gh", True, True, True), ("openssl@3", False, False, True), ("gone", True, False, False),
    )):
        assert m.requested_formulae(context) == {"fzf": False, "gh": True}


@pytest.mark.parametrize("answer,message", [(("boom", 1), r"failed \(rc=1\)"), (("Warning: x", 0), "printed no JSON")])
def test_requested_formulae_fails_closed(monkeypatch, answer, message):
    _ssh(monkeypatch, {"brew info": answer})
    with pytest.raises(AssertionError, match=message):
        m.requested_formulae(SimpleNamespace())


def test_installed_apps_matches_the_caskroom(monkeypatch, capsys):
    _install(monkeypatch, casks=("bluefin-report", "chairlift"))
    calls = _ssh(monkeypatch, {"ls -1 /home/linuxbrew/.linuxbrew/Caskroom": ("chairlift\nbluefin-report\n", 0)})
    m.installed_apps_lists_every_cask(SimpleNamespace())
    assert calls == ["ls -1 /home/linuxbrew/.linuxbrew/Caskroom"]
    assert "lists the casks Homebrew holds: ['bluefin-report', 'chairlift']" in capsys.readouterr().out


@pytest.mark.parametrize("casks,counts,answer", [
    (("chairlift",), None, ("chairlift\nbluefin-report", 0)),
    (("chairlift", "bluefin-report"), None, ("chairlift", 0)),
    (("chairlift",), (2, 1), ("chairlift", 0)),
])
def test_installed_apps_disagreeing_with_the_caskroom_fails(monkeypatch, casks, counts, answer):
    _install(monkeypatch, casks=casks, counts=counts)
    _ssh(monkeypatch, {"Caskroom": answer})
    with pytest.raises(AssertionError, match="group 'Installed Apps' lists"):
        m.installed_apps_lists_every_cask(SimpleNamespace())


@pytest.mark.parametrize("answer,message", [(("", 2), "could not list"), (("", 0), "is empty")])
def test_installed_apps_fails_closed_on_the_caskroom(monkeypatch, answer, message):
    _install(monkeypatch)
    _ssh(monkeypatch, {"Caskroom": answer})
    with pytest.raises(AssertionError, match=message):
        m.installed_apps_lists_every_cask(SimpleNamespace())


def test_command_line_tools_match_and_carry_their_buttons(monkeypatch, capsys):
    _install(monkeypatch, formulae=(("fzf", ("Pin fzf", "Uninstall fzf")), ("gh", ("Unpin gh", "Uninstall gh"))))
    _ssh(monkeypatch, {"brew info": _formulae(("fzf", True, False, True), ("gh", True, True, True),
                                               ("openssl@3", False, False, True))})
    m.command_line_tools_lists_every_requested_formula(SimpleNamespace())
    assert "lists the 2 formulae installed on request: ['fzf', 'gh']" in capsys.readouterr().out


def test_command_line_tools_missing_a_button_or_a_tool_fails(monkeypatch):
    _install(monkeypatch, formulae=(("fzf", ("Pin fzf",)),))
    _ssh(monkeypatch, {"brew info": _formulae(("fzf", True, False, True))})
    with pytest.raises(AssertionError, match=r"miss the buttons \['Uninstall fzf'\]"):
        m.command_line_tools_lists_every_requested_formula(SimpleNamespace())
    _install(monkeypatch)
    _ssh(monkeypatch, {"brew info": _formulae(("fzf", True, False, True), ("gh", True, False, True))})
    with pytest.raises(AssertionError, match="group 'Command-Line Tools' lists"):
        m.command_line_tools_lists_every_requested_formula(SimpleNamespace())


def test_image_ships_the_collection_files(monkeypatch, capsys):
    calls = _ssh(monkeypatch, {"test -f": ("", 0)})
    m.image_ships_the_collection_files(SimpleNamespace(), "fonts, ai-tools")
    assert calls == ["test -f /usr/share/ublue-os/homebrew/fonts.Brewfile && "
                     "test -f /usr/share/ublue-os/homebrew/ai-tools.Brewfile"]
    _ssh(monkeypatch, {"test -f": ("", 1), "ls -1": ("fonts.Brewfile", 0)})
    with pytest.raises(AssertionError, match="holds:\nfonts.Brewfile"):
        m.image_ships_the_collection_files(SimpleNamespace(), "fonts, ai-tools")

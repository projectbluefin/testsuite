"""Unit tests for tests/chairlift/features/steps/updates_page_steps.py.

The AT-SPI tree and the SSH hop are fakes, so these check the comparisons
and their failure messages, not what a booted image shows.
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
    import tests.chairlift.features.steps.updates_page_steps as m  # noqa: PLC0415
    return m


with patch.dict(sys.modules):
    m = _import_module()
nav = m.nav
base = m.base


class Node:
    def __init__(self, role, name="", children=(), checked=False, actions=()):
        self.roleName = role
        self.name = name
        self.children = list(children)
        self.showing = True
        self.checked = checked
        self.sensitive = True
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


def _install(monkeypatch, switch_on=True, version_label="Version 20261125."):
    switch = Node("switch", "Automatic Updates", checked=switch_on, actions=("toggle",))
    window = Node("frame", "Control Center", [
        Node("list", "Navigation", [Node("list item", "Updates", [Node("label", "Updates")])]),
        Node("grouping", "Updates", [
            Node("grouping", "", [Node("list item", "Automatic Updates", [Node("label", "Automatic Updates"), switch])]),
            Node("grouping", "Your System", [
                Node("list item", "System Version", [Node("label", "System Version"), Node("label", version_label)]),
            ]),
        ]),
    ])
    app = Node("application", "chairlift", [window])
    monkeypatch.setattr(base, "tree", SimpleNamespace(root=SimpleNamespace(applications=lambda: [app])))
    return switch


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


TIMER_ON = ("enabled=enabled\nactive=active\nresume=enabled", 0)
TIMER_OFF = ("enabled=masked\nactive=inactive\nresume=masked", 0)


def _bootc(version="20261125"):
    return json.dumps({"status": {"booted": {"image": {"version": version}}}}), 0


def test_switch_matches_the_timer_either_way(monkeypatch, capsys):
    _install(monkeypatch, switch_on=True)
    _ssh(monkeypatch, {"is-enabled uupd.timer": TIMER_ON})
    m.automatic_updates_switch_matches_the_timer(SimpleNamespace())
    assert "CHAIRLIFT updates: the Automatic Updates switch shows on" in capsys.readouterr().out
    _install(monkeypatch, switch_on=False)
    _ssh(monkeypatch, {"is-enabled uupd.timer": TIMER_OFF})
    m.automatic_updates_switch_matches_the_timer(SimpleNamespace())


def test_switch_disagreeing_with_the_timer_fails_with_both_readings(monkeypatch):
    _install(monkeypatch, switch_on=True)
    _ssh(monkeypatch, {"is-enabled uupd.timer": TIMER_OFF})
    with pytest.raises(AssertionError, match=r"'Automatic Updates' switch showing off.*systemd says"):
        m.automatic_updates_switch_matches_the_timer(SimpleNamespace())


@pytest.mark.parametrize("answer,message", [
    (("", 255), "could not read uupd.timer"),
    (("enabled=not-found\nactive=inactive", 0), "not installed"),
])
def test_switch_step_fails_closed_on_the_timer_reading(monkeypatch, answer, message):
    _install(monkeypatch)
    _ssh(monkeypatch, {"is-enabled uupd.timer": answer})
    with pytest.raises(AssertionError, match=message):
        m.automatic_updates_switch_matches_the_timer(SimpleNamespace())


@pytest.mark.parametrize("name,ok", [
    ("Version 20261125.", True),
    ("Version 20261125, released November 25, 2026.", True),
    ("Version 2026112.", False),
    ("Version 20261125.1.", False),
    ("20261125", False),
])
def test_names_version(name, ok):
    assert m.names_version(name, "20261125") is ok


def test_system_version_names_the_booted_version(monkeypatch, capsys):
    _install(monkeypatch)
    calls = _ssh(monkeypatch, {"bootc status": _bootc()})
    m.system_version_names_the_booted_version(SimpleNamespace())
    assert calls == ["sudo -n bootc status --format=json"]
    assert "names 20261125, the version bootc reports as booted" in capsys.readouterr().out


def test_system_version_showing_another_version_fails(monkeypatch):
    _install(monkeypatch, version_label="Version 20261120.")
    _ssh(monkeypatch, {"bootc status": _bootc()})
    with pytest.raises(AssertionError, match=r"naming version 20261125.*the row says \['System Version', 'Version 20261120.'\]"):
        m.system_version_names_the_booted_version(SimpleNamespace())


def test_system_version_needs_a_version_from_bootc(monkeypatch):
    _install(monkeypatch)
    _ssh(monkeypatch, {"bootc status": _bootc(version="")})
    with pytest.raises(AssertionError, match="reports no version"):
        m.system_version_names_the_booted_version(SimpleNamespace())

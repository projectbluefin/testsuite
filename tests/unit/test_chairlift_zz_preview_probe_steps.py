"""Unit tests for the throwaway probe tests/chairlift/features/steps/zz_preview_probe_steps.py.

Only its pure helpers: the line dump and the message watch, on fakes.
"""
import sys
import types
from types import SimpleNamespace
from unittest.mock import patch


def _import_module():
    behave_stub = types.ModuleType("behave")
    behave_stub.step = lambda *a, **kw: (lambda f: f)
    sys.modules["behave"] = behave_stub
    for key in list(sys.modules):
        if "chairlift.features.steps" in key or key == "steps" or key.startswith("steps."):
            del sys.modules[key]
    import tests.chairlift.features.steps.zz_preview_probe_steps as m  # noqa: PLC0415
    return m


with patch.dict(sys.modules):
    m = _import_module()


class Node:
    def __init__(self, role, name="", children=(), showing=True, states=(), actions=()):
        self.roleName = role
        self.name = name
        self.description = ""
        self.children = list(children)
        self.showing = showing
        self.state_set = [SimpleNamespace(value_nick=s) for s in states]
        self.actions = {a: object() for a in actions}

    def findChildren(self, predicate):
        found = []
        for child in self.children:
            if predicate(child):
                found.append(child)
            found.extend(child.findChildren(predicate))
        return found


def test_dump_lines_names_roles_states_and_actions_and_stops_at_its_cap():
    tree = Node("frame", "Control Center", [Node("button", "Close", states=("showing", "sensitive"), actions=("click",))])
    lines = m.dump_lines(tree)
    assert lines[1] == "01   [button] name='Close' states=[sensitive,showing] actions=[click]"
    assert m.dump_lines(tree, max_lines=1)[-1] == "(stopped at 1 lines)"


def test_watch_messages_records_alerts_and_their_texts(monkeypatch):
    toast = Node("alert", "", [Node("label", "[DRY-RUN] Preview: x"), Node("button", "Dismiss")])
    app = Node("application", "chairlift", [Node("frame", "Control Center", [toast])])
    monkeypatch.setattr(m.base, "tree", SimpleNamespace(root=SimpleNamespace(applications=lambda: [app])))
    monkeypatch.setattr(m, "sleep", lambda _s: None)
    seen = m.watch_messages(0.01)
    assert seen and "texts=[['[DRY-RUN] Preview: x', 'Dismiss']]" in seen[0]
    assert m.named_showing(app) == [("frame", "Control Center"), ("label", "[DRY-RUN] Preview: x"), ("button", "Dismiss")]

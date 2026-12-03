"""Unit tests for tests/chairlift/features/steps/navigation_steps.py.

The AT-SPI tree and the SSH hop are fakes shaped like the dakota:testing
tree probe's dump (spike/tree-probe), so these check lookups, polling and
assertion messages. They are logic checks, not proof of what a booted image
shows.
"""
import json
import sys
import types
from types import SimpleNamespace
from unittest.mock import patch

import pytest


def _import_modules():
    behave_stub = types.ModuleType("behave")
    behave_stub.step = lambda *a, **kw: (lambda f: f)
    sys.modules["behave"] = behave_stub
    for key in list(sys.modules):
        if "chairlift.features.steps" in key or key == "steps" or key.startswith("steps."):
            del sys.modules[key]
    import tests.chairlift.features.steps.navigation_steps as nav  # noqa: PLC0415
    return nav, nav.base


# patch.dict restores sys.modules afterwards so the stub cannot leak into
# other test modules collected later in the same run.
with patch.dict(sys.modules):
    nav, base = _import_modules()


class Node:
    """A stand-in for a dogtail node: role, name, states, actions, children."""

    def __init__(self, role, name="", children=(), showing=True, actions=(), states=(), checked=False,
                 description="", on_action=None):
        self.roleName = role
        self.name = name
        self.children = list(children)
        self.showing = showing
        self.actions = {action: object() for action in actions}
        self.state_set = [SimpleNamespace(value_nick=state) for state in states]
        self.checked = checked
        self.sensitive = True
        self.description = description
        self.on_action = on_action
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
        if self.on_action:
            self.on_action(action)
        return True


def row(title, *children, role="list item"):
    return Node(role, title, [Node("label", title), *children])


def page_content(page):
    """Fresh nodes for one page, shaped like the probe's dump of it."""
    if page == "Updates":
        return [
            Node("button", "Check Again", [Node("label", "Check Again")], actions=("click",)),
            Node("label", "Up to date · checked at 21:56", description="Update status"),
            Node("grouping", "System Updates", [Node("label", "System Updates"), row("Operating System")]),
            Node("grouping", "Apps and Tools", [
                row("Applications"),
                row("Developer Tools", Node("button", "Check", [Node("label", "Check")], actions=("click",))),
                row("Printer Drivers"),
            ]),
            Node("grouping", "", [row("Automatic Updates", Node("switch", "Automatic Updates", actions=("toggle",),
                                                                checked=True))]),
            Node("grouping", "Advanced", [row("Get Updates Early")]),
        ]
    if page == "Help":
        return [
            Node("grouping", "Help & Resources", [
                Node("list item", "Browse Documentation", [Node("label", "Browse Documentation"),
                                                           Node("label", "https://projectbluefin.io/")]),
            ]),
            Node("grouping", "Diagnostics", [
                Node("list item", "", [Node("panel", "", [Node("label", "System Diagnostics")]),
                                       Node("button", "Copy", actions=("click",)),
                                       Node("button", "Hidden", actions=("click",), showing=False)]),
            ]),
        ]
    return [Node("grouping", f"{page} group")]


class FakeControlCenter:
    """A window whose content follows its win.navigate-<route> actions."""

    def __init__(self, pages=("Updates", "Apps", "Agents", "Features", "Livery", "Maintenance", "Help"),
                 actions=None, select=True):
        self.labels = list(pages)
        self.select = select
        routes = actions if actions is not None else [nav.NAVIGATE_PREFIX + nav.PAGE_ROUTES[p] for p in pages]
        self.window = Node("frame", "Control Center", actions=routes + ["win.show-about"], on_action=self.navigate)
        self.app = Node("application", "chairlift", [self.window])
        self.show("Updates")

    def show(self, page):
        rows = [Node("list item", label, [Node("label", label)],
                     states=("selectable", "selected") if label == page and self.select else ("selectable",))
                for label in self.labels]
        sidebar = Node("list", "Navigation", rows)
        content = Node("grouping", page, page_content(page))
        self.window.children = [Node("grouping", "Control Center", [sidebar]), content]
        for child in self.window.children:
            child.parent = self.window

    def navigate(self, action):
        for page, route in nav.PAGE_ROUTES.items():
            if action == nav.NAVIGATE_PREFIX + route:
                self.show(page)


@pytest.fixture
def cc(monkeypatch):
    fake = FakeControlCenter()
    monkeypatch.setattr(base, "tree", SimpleNamespace(root=SimpleNamespace(applications=lambda: [fake.app])))
    return fake


@pytest.fixture(autouse=True)
def _fast(monkeypatch):
    monkeypatch.setattr(base, "sleep", lambda _seconds: None)
    for name in ("PAGE_TIMEOUT", "CONTENT_TIMEOUT", "CHECK_TIMEOUT"):
        monkeypatch.setattr(nav, name, 0)


def _context():
    return SimpleNamespace(config=SimpleNamespace(userdata={}))


def test_items_and_order():
    assert nav._items(" Updates, Apps ,, Help ") == ["Updates", "Apps", "Help"]
    assert nav.in_order(["A", "C"], ["A", "B", "C"])
    assert not nav.in_order(["C", "A"], ["A", "B", "C"])
    assert not nav.in_order(["A", "D"], ["A", "B", "C"])


def test_state_names_reads_state_set_then_older_apis():
    assert nav.state_names(Node("list item", states=("selectable", "selected"))) == {"selectable", "selected"}

    class Older:
        state_set = property(lambda self: (_ for _ in ()).throw(AttributeError("no state_set")))

        def get_state_set(self):
            return SimpleNamespace(get_states=lambda: [SimpleNamespace(value_nick="SELECTED")])

    assert nav.state_names(Older()) == {"selected"}
    assert nav.state_names(SimpleNamespace(state_set=[])) == set()


def test_sidebar_lists_the_pages(cc, capsys):
    nav.sidebar_lists_the_pages(_context(), "Updates, Apps, Agents, Features, Livery, Maintenance, Help")
    assert "sidebar pages" in capsys.readouterr().out
    with pytest.raises(AssertionError, match=r"the sidebar lists \['Updates', 'Apps'"):
        nav.sidebar_lists_the_pages(_context(), "Apps, Updates, Agents, Features, Livery, Maintenance, Help")


def test_window_has_navigation_actions(cc, monkeypatch):
    nav.window_has_navigation_actions(_context())
    partial = FakeControlCenter(actions=["win.navigate-updates"])
    monkeypatch.setattr(base, "tree", SimpleNamespace(root=SimpleNamespace(applications=lambda: [partial.app])))
    with pytest.raises(AssertionError, match=r"no win.navigate-<page> action for \['Apps'"):
        nav.window_has_navigation_actions(_context())


def test_show_page_uses_the_window_action_and_waits_for_the_page(cc, capsys):
    nav.show_the_page(_context(), "Apps")
    assert cc.window.done == ["win.navigate-applications"]
    assert nav.page_is_showing(cc.window, "Apps")
    assert "win.navigate-applications: the 'Apps' page shows after" in capsys.readouterr().out
    nav.the_page_is_showing(_context(), "Apps")
    with pytest.raises(AssertionError, match=r"pages showing \['Apps'\]"):
        nav.the_page_is_showing(_context(), "Help")


def test_show_page_refuses_an_unknown_page_and_a_missing_action(cc, monkeypatch):
    with pytest.raises(AssertionError, match="'Settings' is not a Control Center page"):
        nav.show_the_page(_context(), "Settings")
    with pytest.raises(AssertionError, match="is not a Control Center page"):
        nav.the_page_is_showing(_context(), "Settings")
    partial = FakeControlCenter(actions=["win.navigate-updates"])
    monkeypatch.setattr(base, "tree", SimpleNamespace(root=SimpleNamespace(applications=lambda: [partial.app])))
    with pytest.raises(AssertionError, match="publishes no win.navigate-help action"):
        nav.show_the_page(_context(), "Help")


def test_a_page_is_not_showing_until_its_row_is_selected(monkeypatch):
    unselected = FakeControlCenter(select=False)
    monkeypatch.setattr(base, "tree", SimpleNamespace(root=SimpleNamespace(applications=lambda: [unselected.app])))
    assert nav.shown_pages(unselected.window) == ["Updates"]
    assert not nav.page_is_showing(unselected.window, "Updates")
    with pytest.raises(AssertionError, match=r"sidebar rows selected \[\]"):
        nav.the_page_is_showing(_context(), "Updates")


def test_groups_are_read_in_order_without_page_titles(cc):
    assert nav.content_groups(cc.window) == ["System Updates", "Apps and Tools", "Advanced"]
    nav.page_shows_the_groups(_context(), "System Updates, Advanced")
    with pytest.raises(AssertionError, match="the page shows the groups"):
        nav.page_shows_the_groups(_context(), "Advanced, System Updates")


def test_group_rows_buttons_and_text(cc):
    nav.group_lists_the_rows(_context(), "Apps and Tools", "Applications, Developer Tools, Printer Drivers")
    with pytest.raises(AssertionError, match=r"group 'Apps and Tools' lists \['Applications'"):
        nav.group_lists_the_rows(_context(), "Apps and Tools", "Printer Drivers, Applications")
    with pytest.raises(AssertionError, match="no showing group 'Storage'"):
        nav.group_lists_the_rows(_context(), "Storage", "Free Up Space")
    nav.row_has_a_button(_context(), "Developer Tools", "Check")
    with pytest.raises(AssertionError, match="row 'Operating System' has no showing button 'Check'"):
        nav.row_has_a_button(_context(), "Operating System", "Check")


def test_row_found_from_its_label_and_hidden_buttons_ignored(cc):
    nav.show_the_page(_context(), "Help")
    nav.row_says(_context(), "Browse Documentation", "https://projectbluefin.io/")
    with pytest.raises(AssertionError, match=r"says \['Browse Documentation', 'https://projectbluefin.io/'\]"):
        nav.row_says(_context(), "Browse Documentation", "https://example.org/")
    nav.row_has_a_button(_context(), "System Diagnostics", "Copy")
    with pytest.raises(AssertionError, match="no showing button 'Hidden'"):
        nav.row_has_a_button(_context(), "System Diagnostics", "Hidden")
    with pytest.raises(AssertionError, match="no showing row 'Nothing'"):
        nav.row_says(_context(), "Nothing", "x")


def test_a_button_without_an_action_does_not_count(cc):
    developer = nav.row_node(cc.window, "Developer Tools")
    developer.findChildren(lambda n: n.name == "Check")[0].actions = {}
    with pytest.raises(AssertionError, match="no showing button 'Check' with an action"):
        nav.row_has_a_button(_context(), "Developer Tools", "Check")


def test_switch_is_turned(cc):
    nav.switch_is_turned(_context(), "Automatic Updates", "on")
    with pytest.raises(AssertionError, match="switch 'Automatic Updates' turned off"):
        nav.switch_is_turned(_context(), "Automatic Updates", "off")
    with pytest.raises(AssertionError, match="on or off"):
        nav.switch_is_turned(_context(), "Automatic Updates", "up")


def test_update_check_finishes_on_the_updates_page(cc, capsys):
    nav.show_the_page(_context(), "Help")
    nav.the_update_check_finishes(_context())
    assert cc.window.done[-1] == "win.navigate-updates"
    out = capsys.readouterr().out
    assert "CHAIRLIFT update check:" in out and "offers 'Check Again' and says 'Up to date · checked at 21:56'" in out


def test_update_check_still_running_or_without_a_status_line_fails(cc):
    updates = cc.window.children[1]
    check = updates.children[0]
    status = updates.children[1]
    updates.children = [Node("progress bar", "")] + updates.children[2:]
    with pytest.raises(AssertionError, match="buttons on the page"):
        nav.the_update_check_finishes(_context())
    updates.children = [check] + updates.children[1:]
    for child in updates.children:
        child.parent = updates
    assert status not in updates.children
    with pytest.raises(AssertionError, match="no 'Update status' line under its 'Check Again' button"):
        nav.the_update_check_finishes(_context())


def _ssh(answer):
    calls = []

    def fake(context, cmd, timeout=60):
        calls.append(cmd)
        return answer

    return fake, calls


def test_bootc_status(monkeypatch):
    payload = {"status": {"booted": {"image": {"version": "20261125"}}, "staged": None, "rollback": None}}
    fake, calls = _ssh((json.dumps(payload), 0))
    monkeypatch.setattr(base, "run_ssh", fake)
    assert nav.bootc_status(_context())["booted"]["image"]["version"] == "20261125"
    assert calls == ["sudo -n bootc status --format=json"]


@pytest.mark.parametrize("answer,message", [
    (("error: not root", 1), r"failed \(rc=1\)"),
    (("not json", 0), "printed no JSON"),
    (("[]", 0), "has no status object"),
    (('{"status": null}', 0), "has no status object"),
])
def test_bootc_status_fails_closed(monkeypatch, answer, message):
    monkeypatch.setattr(base, "run_ssh", _ssh(answer)[0])
    with pytest.raises(AssertionError, match=message):
        nav.bootc_status(_context())

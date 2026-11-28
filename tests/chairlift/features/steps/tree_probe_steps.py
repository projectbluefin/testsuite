"""Throwaway read-only probe step (spike/tree-probe, never merged).

Control Center is already open in preview mode (the suite's own steps opened
it). This step shows every sidebar page in turn and writes each page's
accessibility tree to chairlift-tree.txt in the results directory, then prints
the file to the job log between BEGIN/END marker lines.

What the first run (46189341306) showed, and what changed:

- Every state read failed (``states=[?(AttributeError)]`` on every line):
  dogtail 2.0.3 has no ``Node.getState()``. States are now read from
  ``Node.state_set``, so the "selected" and "focused" checks work.
- The sidebar rows ([list item] under [list] 'Navigation') carry no AT-SPI
  action at all, and ``Selection.select_child(i)`` on the list changed
  nothing. The window frame, though, publishes the app's own navigation
  actions (``win.navigate-updates``, ``win.navigate-applications``, ...).

Navigation now tries, in order: that window action (an AT-SPI action, the
same mechanism the admin scenario uses on its switch), a pointer click at the
row's centre (dogtail ``Node.click``, as the smoke steps click), and the
keyboard (focus a sidebar row, Up/Down, Return). A page counts as shown when
its title appears outside the sidebar, or its row becomes selected while the
content changes. Before/after values are logged for every attempt.

Only sidebar rows, page tabs, a "Back" button (when the split view is
collapsed and hides the sidebar) and ``win.navigate-*`` actions are ever
activated. Return is pressed only while the target sidebar row has focus.
Nothing is typed into a field. A page that cannot be reached is recorded,
never fatal. The step fails only when not one tree could be dumped.
"""

import os
import shutil
import time
from time import sleep

from behave import step

try:
    from steps.steps import FRAME_ROLES, LIST_ROLES, WINDOW_TIMEOUT, _app, _label, _name, _poll, _window
except ImportError:
    from tests.chairlift.features.steps.steps import (
        FRAME_ROLES,
        LIST_ROLES,
        WINDOW_TIMEOUT,
        _app,
        _label,
        _name,
        _poll,
        _window,
    )
from tests.shared.app_support import node_text
from tests.shared.results_dir import resolve_results_dir

OUTPUT_NAME = "chairlift-tree.txt"
SIDEBAR_NAME = "Navigation"
EXPECTED_PAGES = ("Updates", "Apps", "Agents", "Features", "Livery", "Maintenance", "Help")
# The window frame's own navigation actions, seen in the first run's dump.
# Only actions with this prefix are ever activated on the frame.
NAVIGATE_PREFIX = "win.navigate-"
NAVIGATE_SUFFIX = {"Apps": "applications"}
# The suite's after_scenario hook rewrites this file for every preview_mode
# scenario; keep the preview scenario's copy before this one overwrites it.
PREVIEW_TREE = "chairlift_atspi_tree_preview.txt"
PREVIEW_TREE_KEPT = "chairlift_atspi_tree_preview.from-preview-scenario.txt"

MAX_DEPTH = 60
MAX_LINES = 5000
WALK_BUDGET = 120.0
SIGNATURE_DEPTH = 40
SIGNATURE_NODES = 1500
# libadwaita navigation pages ([grouping] 'Control Center', [grouping]
# 'Updates') sat at depth 10 below the window in the first run's dump.
PAGE_DEPTH = 14
SETTLE_TIMEOUT = 10.0
KEY_REACT = 2.0
POLL = 0.25
MAX_TABS = 8
MAX_TAB_PRESSES = 15

ROW_ACTIONS = ("activate", "click", "press")
TAB_ACTIONS = ("activate", "click", "press", "select")
TITLE_ROLES = {"grouping", "label", "heading", "panel", "page tab"}
STATE_NAMES = (
    "showing", "visible", "sensitive", "enabled", "focusable", "focused",
    "checkable", "checked", "indeterminate", "selectable", "selected",
    "editable", "read-only", "expandable", "expanded", "pressed", "active", "modal",
)
TEXT_ROLES = {"text", "entry", "password text", "terminal", "spin button", "document text", "paragraph"}
VALUE_ROLES = {"slider", "spin button", "progress bar", "scroll bar", "level bar"}

METHOD_ACTION = "window action win.navigate-<page>"
METHOD_CLICK = "pointer click on the row"
METHOD_KEYS = "keyboard (focus a sidebar row, Up/Down, Return)"


# --- Generic AT-SPI line dump -------------------------------------------------


def _safe(fn, default=None):
    try:
        return fn()
    except Exception:  # noqa: BLE001 - the tree changes while it is read
        return default


def _state_names(node):
    """The node's AT-SPI state nicks, or None when no API answers.

    dogtail 2.x (the runner pins 2.0.3) exposes ``state_set``, a list of
    Atspi.StateType; it has no ``getState()``, which is why every line of the
    first run read ``?(AttributeError)``.
    """
    getters = (
        lambda: node.state_set,
        lambda: node.get_state_set().get_states(),
        lambda: node.getState().getStates(),
    )
    for get in getters:
        try:
            states = get()
        except Exception:  # noqa: BLE001
            continue
        if states is None or states is False:
            continue
        names = set()
        for state in states:
            nick = getattr(state, "value_nick", None) or getattr(state, "value_name", None) or str(state)
            names.add(str(nick).lower().replace("atspi_state_", "").replace("_", "-"))
        return names
    return None


def _states(node) -> str:
    names = _state_names(node)
    if names is None:
        return "?(no state API answered)"
    return ",".join(s for s in STATE_NAMES if s in names)


def _flag(node, state: str) -> bool:
    names = _state_names(node)
    if names is not None:
        return state in names
    return bool(_safe(lambda: getattr(node, state.replace("-", "_")), False))


def _actions(node) -> list[str]:
    try:
        return list((node.actions or {}).keys())
    except Exception:  # noqa: BLE001
        pass
    try:
        from gi.repository import Atspi

        return [Atspi.Action.get_action_name(node, i) for i in range(Atspi.Action.get_n_actions(node))]
    except Exception:  # noqa: BLE001
        return []


def node_line(node, depth: int) -> str:
    role = _safe(lambda: node.roleName, "?") or "?"
    name = (_safe(lambda: node.name, "") or "").strip()
    parts = [f"{depth:02d} {'  ' * depth}[{role}] name={name!r}"]
    desc = (_safe(lambda: node.description, "") or "").strip()
    if desc:
        parts.append(f"desc={desc!r}")
    if role in TEXT_ROLES:
        text = node_text(node)
        if text and text != name:
            parts.append(f"text={text[:160]!r}")
    if role in VALUE_ROLES:
        value = _safe(lambda: node.value)
        if value is not None:
            parts.append(f"value={value!r}")
    parts.append(f"states=[{_states(node)}]")
    actions = _actions(node)
    if actions:
        parts.append(f"actions=[{','.join(actions)}]")
    return " ".join(parts)


def dump_lines(root, max_depth: int = MAX_DEPTH, max_lines: int = MAX_LINES, budget: float = WALK_BUDGET) -> list[str]:
    """One line per node under ``root``, depth first, within a line cap and a time budget."""
    lines: list[str] = []
    deadline = time.monotonic() + budget
    stopped: list[str] = []

    def visit(node, depth: int) -> None:
        if stopped:
            return
        if len(lines) >= max_lines:
            stopped.append(f"line cap {max_lines}")
            return
        if time.monotonic() > deadline:
            stopped.append(f"time budget {budget:.0f}s")
            return
        lines.append(node_line(node, depth))
        try:
            children = list(node.children or [])
        except Exception as exc:  # noqa: BLE001
            lines.append(f"{depth + 1:02d} {'  ' * (depth + 1)}(children unreadable: {type(exc).__name__}: {exc})")
            return
        if depth >= max_depth:
            if children:
                lines.append(f"{depth + 1:02d} {'  ' * (depth + 1)}({len(children)} children below depth cap {max_depth})")
            return
        for child in children:
            visit(child, depth + 1)

    try:
        visit(root, 0)
    except Exception as exc:  # noqa: BLE001
        stopped.append(f"{type(exc).__name__}: {exc}")
    if stopped:
        lines.append(f"(walk stopped early: {stopped[0]})")
    return lines


# --- Control Center navigation ------------------------------------------------


def _win():
    """The suite's window lookup, else the app's first showing frame (a title may follow the page)."""
    try:
        return _window()
    except LookupError:
        frames = [n for n in _app().children if n.roleName in FRAME_ROLES and n.showing]
        if frames:
            return frames[0]
        raise


def _sidebar(window):
    for node in window.findChildren(lambda n: n.roleName in LIST_ROLES and _name(n) == SIDEBAR_NAME):
        return node
    return None


def _is_sidebar(node) -> bool:
    return _safe(lambda: node.roleName in LIST_ROLES and _name(node) == SIDEBAR_NAME, False)


def _rows() -> list:
    sidebar = _safe(lambda: _sidebar(_win()))
    return _safe(lambda: list(sidebar.children), []) if sidebar is not None else []


def _has_focus(row) -> bool:
    return _flag(row, "focused") or bool(_safe(lambda: row.findChildren(lambda n: _flag(n, "focused")), []))


def page_state(labels: list[str]) -> dict:
    """What shows which page is up, read without changing anything.

    titles: showing nodes outside the sidebar named exactly like a sidebar
    page (the content page's title and its header label);
    pages: named [grouping] nodes near the top (libadwaita navigation pages);
    selected / focused: sidebar rows in that state;
    signature: (role, name) of every showing node outside the sidebar.
    """
    window = _win()
    wanted = {label for label in labels if label}
    titles: set[str] = set()
    pages: list[str] = []
    seen: list[tuple[str, str]] = []

    def visit(node, depth: int) -> None:
        if len(seen) >= SIGNATURE_NODES or depth > SIGNATURE_DEPTH or _is_sidebar(node):
            return
        if not _safe(lambda: node.showing, False):
            return
        role = _safe(lambda: node.roleName, "?") or "?"
        name = _safe(lambda: _name(node), "") or ""
        seen.append((role, name))
        if name in wanted and role in TITLE_ROLES:
            titles.add(name)
        if role == "grouping" and name and depth <= PAGE_DEPTH:
            pages.append(name)
        for child in _safe(lambda: list(node.children or []), []):
            visit(child, depth + 1)

    visit(window, 0)
    selected: list[str] = []
    focused: list[str] = []
    for row in _rows():
        label = _safe(lambda: _label(row), "") or "?"
        if _flag(row, "selected"):
            selected.append(label)
        if _has_focus(row):
            focused.append(label)
    return {
        "titles": sorted(titles),
        "pages": pages,
        "selected": selected,
        "focused": focused,
        "nodes": len(seen),
        "signature": hash(tuple(seen)) & 0xFFFFFFFF,
        "window_active": _flag(window, "active"),
    }


def describe_state(state: dict | None) -> str:
    if not state:
        return "(unreadable)"
    return (
        f"titles={state['titles']} pages={state['pages']} selected={state['selected']} "
        f"focused={state['focused']} showing_nodes={state['nodes']} signature={state['signature']:08x} "
        f"window_active={state['window_active']}"
    )


def is_showing(label: str, state: dict) -> bool:
    """The page is up already: a navigation page carries its name, or its title shows and no other row is selected."""
    return label in state["pages"] or (label in state["titles"] and state["selected"] in ([], [label]))


def reached(label: str, before: dict, after: dict) -> tuple[bool, str]:
    """Did the page change to ``label``? A reason either way, for the log."""
    content_changed = after["signature"] != before["signature"]
    if label in after["titles"] and (label not in before["titles"] or content_changed):
        return True, f"title {label!r} now shows outside the sidebar"
    if after["selected"] == [label] and before["selected"] != [label] and content_changed:
        return True, f"row {label!r} became selected and the content changed (no title named {label!r} found)"
    if content_changed and after["pages"] != before["pages"]:
        return True, f"the content page changed from {before['pages']} to {after['pages']} (title not matched)"
    if content_changed:
        return False, "content changed, but no title, selection or page name moved to the target"
    return False, "nothing changed"


def wait_for_page(label: str, before: dict, labels: list[str], timeout: float = SETTLE_TIMEOUT):
    """Poll until ``label`` is shown and two reads agree, or the timeout. (ok, reason, after, waited)."""
    started = time.monotonic()
    after = before
    ok, reason = False, "no read"
    previous = None
    while True:
        current = _safe(lambda: page_state(labels))
        if current is not None:
            after = current
            ok, reason = reached(label, before, current)
            if ok and previous is not None and previous["signature"] == current["signature"]:
                break
            previous = current
        if time.monotonic() - started >= timeout:
            break
        sleep(POLL)
    return ok, reason, after, time.monotonic() - started


def _show_sidebar(record: list[str]) -> None:
    """A collapsed split view hides the sidebar after a page is picked: go back once."""
    window = _win()
    sidebar = _sidebar(window)
    if sidebar is not None and _safe(lambda: sidebar.showing, False):
        return
    backs = window.findChildren(
        lambda n: n.roleName in {"push button", "button"} and _name(n) == "Back" and n.showing
    )
    if not backs:
        record.append("  sidebar not showing and no showing 'Back' button")
        return
    used = None
    for action in ROW_ACTIONS:
        if action in _actions(backs[0]):
            backs[0].do_action_named(action)
            used = action
            break
    record.append(f"  sidebar not showing: pressed {node_line(backs[0], 0)} with {used}")
    _safe(lambda: _poll("sidebar showing again", SETTLE_TIMEOUT,
                        lambda: _safe(lambda: _sidebar(_win()).showing, False)))


def _row_by_label(label: str):
    for index, row in enumerate(_rows()):
        if _label(row) == label:
            return index, row
    raise LookupError(f"sidebar {SIDEBAR_NAME!r} has no row {label!r}")


def navigate_action_for(window, label: str) -> str | None:
    available = [a for a in _actions(window) if a.startswith(NAVIGATE_PREFIX)]
    exact = NAVIGATE_PREFIX + NAVIGATE_SUFFIX.get(label, label.casefold())
    if exact in available:
        return exact
    stem = label.casefold()[:3]
    close = [a for a in available if a[len(NAVIGATE_PREFIX):].startswith(stem)]
    return close[0] if len(close) == 1 else None


def via_window_action(label: str, record: list[str], check) -> str | None:
    window = _win()
    action = navigate_action_for(window, label)
    if action is None:
        record.append(f"    no {NAVIGATE_PREFIX}* action on the window matches {label!r}; window has "
                      f"{[a for a in _actions(window) if a.startswith(NAVIGATE_PREFIX)]}")
        return None
    result = window.do_action_named(action)
    return f"AT-SPI action {action!r} on [{window.roleName}] {_name(window)!r} (do_action returned {result!r})"


def via_pointer_click(label: str, record: list[str], check) -> str | None:
    index, row = _row_by_label(label)
    position = _safe(lambda: tuple(row.position))
    size = _safe(lambda: tuple(row.size))
    record.append(f"    row {label!r} (index {index}) position={position} size={size} "
                  f"showing={_flag(row, 'showing')} window_id={_safe(lambda: row.window_id, '?')}")
    if not position or not size or size[0] <= 0 or size[1] <= 0 or not _flag(row, "showing"):
        record.append("    pointer click skipped: the row has no usable on-screen extents")
        return None
    row.click()
    centre = (int(position[0] + size[0] / 2), int(position[1] + size[1] / 2))
    return f"pointer click (dogtail Node.click, left button) at the row centre {centre}"


def _uinput_press():
    """A key press helper on qecore's uinput device, as the smoke suite's key patch uses it."""
    import qecore.utility as qu
    import uinput

    qu.check_uinput_availability()
    device = qu._get_uinput_device()  # the smoke suite's environment.py uses the same device

    def press(key: str) -> None:
        device.emit_click(getattr(uinput, f"KEY_{key}"))
        sleep(0.25)

    return press


def _focused_index():
    for index, row in enumerate(_rows()):
        if _has_focus(row):
            return index
    return None


def via_keyboard(label: str, record: list[str], check) -> str | None:
    window = _win()
    if not _flag(window, "active"):
        record.append(f"    keyboard skipped: the window is not active (states [{_states(window)}]), "
                      "so keys would go to another window")
        return None
    target, row = _row_by_label(label)
    press = _uinput_press()
    keys: list[str] = []
    grabbed = _safe(lambda: row.grab_focus(), "raised")
    focus = _focused_index()
    record.append(f"    keyboard: Component.grab_focus on the row returned {grabbed!r}; focused row now {focus}")
    while focus is None and len(keys) < MAX_TAB_PRESSES:
        press("TAB")  # moves focus only; Tab activates nothing
        keys.append("Tab")
        focus = _focused_index()
    if focus is None:
        record.append(f"    keyboard: no sidebar row took focus after {len(keys)} Tab presses")
        return None
    record.append(f"    keyboard: sidebar row {focus} has focus after {keys or 'no keys'}")
    step_key = "DOWN" if target > focus else "UP"
    for _ in range(abs(target - focus)):
        press(step_key)
        keys.append(step_key.capitalize())
    now = _focused_index()
    if now != target:
        record.append(f"    keyboard: focus is on row {now}, not the target row {target}, after {keys}; Return not pressed")
        return None
    deadline = time.monotonic() + KEY_REACT
    while time.monotonic() < deadline:
        if _safe(check, False):
            return f"keyboard {keys} (the arrow keys alone showed the page)"
        sleep(POLL)
    if _focused_index() != target:
        record.append(f"    keyboard: focus left the target row before Return; keys so far {keys}")
        return None
    press("ENTER")  # only while the target sidebar row has focus
    keys.append("Return")
    return f"keyboard {keys}"


METHODS = (
    (METHOD_ACTION, via_window_action),
    (METHOD_CLICK, via_pointer_click),
    (METHOD_KEYS, via_keyboard),
)


def try_method(name: str, method, label: str, labels: list[str], record: list[str]) -> bool:
    before = page_state(labels)
    record.append(f"  -- {name}")
    record.append(f"    before: {describe_state(before)}")

    def check() -> bool:
        return reached(label, before, page_state(labels))[0]

    try:
        used = method(label, record, check)
    except Exception as exc:  # noqa: BLE001
        record.append(f"    raised {type(exc).__name__}: {exc}")
        return False
    if not used:
        record.append("    not attempted (see above)")
        return False
    ok, reason, after, waited = wait_for_page(label, before, labels)
    record.append(f"    used: {used}")
    record.append(f"    after ({waited:.1f}s): {describe_state(after)}")
    record.append(f"    page {label!r} reached: {ok} ({reason})")
    return ok


def show_page(label: str, labels: list[str], order: list[str], record: list[str]) -> str | None:
    """Show one sidebar page. The method that worked, 'already showing', or None."""
    _show_sidebar(record)
    index, row = _row_by_label(label)
    record.append(f"  row node (index {index} in {SIDEBAR_NAME!r}): {node_line(row, 0)}")
    state = page_state(labels)
    if is_showing(label, state):
        record.append(f"  already showing: {describe_state(state)}")
        return "already showing"
    methods = dict(METHODS)
    for name in order:
        if try_method(name, methods[name], label, labels, record):
            return name
    return None


def page_tabs(window) -> list:
    tabs = window.findChildren(lambda n: n.roleName == "page tab" and n.showing)
    return tabs[:MAX_TABS]


def _tab_named(tab_name: str):
    for tab in page_tabs(_win()):
        if _name(tab) == tab_name:
            return tab
    return None


def select_tab(tab_name: str, index: int, labels: list[str], record: list[str]) -> bool:
    tabs = page_tabs(_win())
    if index >= len(tabs):
        record.append(f"    tab {tab_name!r} no longer showing")
        return False
    tab = tabs[index]
    record.append(f"    tab node: {node_line(tab, 0)}")
    before = page_state(labels)
    used = None
    for action in TAB_ACTIONS:
        if action in _actions(tab):
            tab.do_action_named(action)
            used = f"AT-SPI action {action!r}"
            break
    if used is None:
        tab.click()
        used = "pointer click at the tab centre"
    started = time.monotonic()
    selected = changed = False
    while time.monotonic() - started < SETTLE_TIMEOUT:
        selected = _flag(_tab_named(tab_name), "selected")
        changed = _safe(lambda: page_state(labels)["signature"], before["signature"]) != before["signature"]
        if selected or changed:
            break
        sleep(POLL)
    record.append(f"    selected with {used}; tab selected={selected}, content changed={changed}, "
                  f"waited {time.monotonic() - started:.1f}s")
    return selected or changed


def _dump_section(sections: list[str], title: str) -> int:
    lines = dump_lines(_app())
    sections.append(f"\n----- {title} ({len(lines)} lines) -----")
    sections.extend(lines)
    return len(lines)


def _keep_preview_tree(results: str) -> None:
    source = os.path.join(results, PREVIEW_TREE)
    if os.path.isfile(source):
        _safe(lambda: shutil.copyfile(source, os.path.join(results, PREVIEW_TREE_KEPT)))


def method_trial(labels: list[str], out: list[str]) -> list[str]:
    """Each method once on its own, toward a page that is not showing, so every method's result is known."""
    results = []
    out.append("\n===== method trial (each navigation method once, on its own) =====")
    for name, method in METHODS:
        state = _safe(lambda: page_state(labels))
        target = next((label for label in labels if label and state and not is_showing(label, state)), None)
        if target is None:
            results.append(f"{name}: no page to try it on")
            continue
        record = [f"\n  trial: {name} -> {target!r}"]
        try:
            _show_sidebar(record)
            ok = try_method(name, method, target, labels, record)
        except Exception as exc:  # noqa: BLE001
            ok = False
            record.append(f"    trial raised {type(exc).__name__}: {exc}")
        out.extend(record)
        results.append(f"{name}: {'WORKED' if ok else 'did not work'} (to {target!r})")
    return results


@step("Dump the accessibility tree of every Control Center page")
def dump_every_control_center_page(context) -> None:
    results = resolve_results_dir(context)
    os.makedirs(results, exist_ok=True)
    _keep_preview_tree(results)
    header: list[str] = [
        "# chairlift tree probe (spike/tree-probe, not for merge)",
        f"# image={os.environ.get('BASE_IMAGE') or os.environ.get('IMAGE') or 'unknown'} "
        f"composed_image={os.environ.get('IMAGE', '')}",
        f"# launch target: {getattr(context, 'chairlift_launch_target', '?')}",
        f"# window report: {getattr(context, 'chairlift_window_report', '?')}",
        "# line format: depth [role] name='...' desc='...' text='...' value=... states=[...] actions=[...]",
    ]
    diagnostics: list[str] = [
        "lookup: steps._app() (AT-SPI application named one of steps.A11Y_NAMES in tree.root.applications()), "
        "steps._window() (showing frame 'Control Center' with content); sidebar = [list] named "
        f"{SIDEBAR_NAME!r}, rows labelled by steps._label()",
        "states: dogtail Node.state_set (dogtail 2.x has no getState(); the first run read none)",
        f"navigation methods, in the order first tried: 1 {METHOD_ACTION}; 2 {METHOD_CLICK} "
        f"(dogtail Node.click through gnome-ponytail-daemon); 3 {METHOD_KEYS} (qecore uinput device). "
        "After one works it is tried first on the next page",
        "page shown when: its title shows outside the sidebar, or its row becomes selected while the content "
        "changes, or the content's navigation page changes; before/after values are in each page's section",
    ]
    summary: list[str] = []
    out: list[str] = []
    used_by_page: list[str] = []
    dumped = 0
    try:
        window = _poll("Visible Control Center window", WINDOW_TIMEOUT, _window)
        app = _app()
        out.append(
            f"# AT-SPI application {_name(app)!r} pid={_safe(app.get_process_id, '?')}; "
            f"window {_name(window)!r} role {window.roleName!r} states [{_states(window)}]"
        )
        out.append(f"# application top-level children: {[(c.roleName, _name(c)) for c in app.children]}")
        diagnostics.append(f"window navigation actions: {[a for a in _actions(window) if a.startswith(NAVIGATE_PREFIX)]}")
        if _dump_section(out, "as opened, before any selection"):
            dumped += 1
        sidebar = _sidebar(window)
        if sidebar is None:
            summary.append(f"no list named {SIDEBAR_NAME!r} in the window; no page could be selected")
            labels = []
        else:
            out.append(f"\n# sidebar node: {node_line(sidebar, 0)}")
            labels = [_safe(lambda: _label(row), "") for row in _rows()]
            out.append(f"# sidebar rows in order: {labels}")
            out.append(f"# page state at launch: {describe_state(_safe(lambda: page_state(labels)))}")
            missing = [page for page in EXPECTED_PAGES if page not in labels]
            if missing:
                summary.append(f"expected pages not in the sidebar: {missing}")
        order = [name for name, _ in METHODS]
        done: set[str] = set()
        for label in labels:
            if not label:
                summary.append("a sidebar row has no label: skipped")
                continue
            if label in done:
                summary.append(f"a second sidebar row is labelled {label!r}: skipped")
                continue
            done.add(label)
            record = [f"\n===== page {label!r} ====="]
            try:
                method = show_page(label, labels, order, record)
            except Exception as exc:  # noqa: BLE001
                method = None
                record.append(f"  selecting raised {type(exc).__name__}: {exc}")
            out.extend(record)
            used_by_page.append(f"{label}={method or 'NOT REACHED'}")
            if method in order:
                order.remove(method)
                order.insert(0, method)
            if method is None:
                summary.append(f"page {label!r}: NOT REACHED (see its section)")
                out.append(f"  page {label!r} could not be reached; dumping the tree as it is anyway")
            try:
                title = f"page {label!r}" + ("" if method else " (NOT REACHED)")
                if _dump_section(out, title) and method:
                    dumped += 1
                    summary.append(f"page {label!r}: dumped ({method})")
            except Exception as exc:  # noqa: BLE001
                summary.append(f"page {label!r}: dump failed: {type(exc).__name__}: {exc}")
                continue
            if not method:
                continue
            tabs = _safe(lambda: [(_name(t), _flag(t, "selected")) for t in page_tabs(_win())], [])
            if tabs:
                out.append(f"  page tabs showing: {tabs}")
            for index, (tab_name, was_selected) in enumerate(tabs):
                if was_selected:
                    continue
                tab_record = [f"\n  --- page {label!r}, tab {tab_name!r} ---"]
                try:
                    tab_ok = select_tab(tab_name, index, labels, tab_record)
                except Exception as exc:  # noqa: BLE001
                    tab_ok = False
                    tab_record.append(f"    selecting the tab raised {type(exc).__name__}: {exc}")
                out.extend(tab_record)
                if tab_ok:
                    _safe(lambda: _dump_section(out, f"page {label!r}, tab {tab_name!r}"))
                    summary.append(f"page {label!r} tab {tab_name!r}: dumped")
        diagnostics.append(f"method that showed each page: {', '.join(used_by_page) or 'none'}")
        if labels:
            diagnostics.append("method trial: " + "; ".join(method_trial(labels, out)))
    except Exception as exc:  # noqa: BLE001
        summary.append(f"probe stopped: {type(exc).__name__}: {exc}")
    finally:
        text = "\n".join(
            header
            + ["# diagnostics:"] + [f"#   {line}" for line in diagnostics]
            + ["# summary:"] + [f"#   {line}" for line in summary]
            + out
        ) + "\n"
        path = os.path.join(results, OUTPUT_NAME)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text)
        print(f"===== BEGIN {OUTPUT_NAME} =====", flush=True)
        print(text, flush=True)
        print(f"===== END {OUTPUT_NAME} =====", flush=True)
    assert dumped >= 1, f"no Control Center tree could be dumped: {summary}"

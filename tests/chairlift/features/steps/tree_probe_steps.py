"""Throwaway read-only probe step (spike/tree-probe, never merged).

Control Center is already open in preview mode (the suite's own steps opened
it). This step selects every sidebar page in turn and writes each page's
accessibility tree to chairlift-tree.txt in the results directory, then prints
the file to the job log between BEGIN/END marker lines.

Only the sidebar rows, a "Back" button (when the split view is collapsed and
hides the sidebar) and page tabs are ever activated: no other button, switch
or row, and nothing is typed. A page that cannot be reached is recorded, never
fatal. The step fails only when not one tree could be dumped.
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
# The suite's after_scenario hook rewrites this file for every preview_mode
# scenario; keep the preview scenario's copy before this one overwrites it.
PREVIEW_TREE = "chairlift_atspi_tree_preview.txt"
PREVIEW_TREE_KEPT = "chairlift_atspi_tree_preview.from-preview-scenario.txt"

MAX_DEPTH = 60
MAX_LINES = 5000
WALK_BUDGET = 120.0
SIGNATURE_DEPTH = 30
SIGNATURE_NODES = 600
SETTLE_TIMEOUT = 10.0
POLL = 0.25
MAX_TABS = 8

ROW_ACTIONS = ("activate", "click", "press")
TAB_ACTIONS = ("activate", "click", "press", "select")
STATE_NAMES = (
    "showing", "visible", "sensitive", "enabled", "focusable", "focused",
    "checkable", "checked", "indeterminate", "selectable", "selected",
    "editable", "read-only", "expandable", "expanded", "pressed", "active", "modal",
)
TEXT_ROLES = {"text", "entry", "password text", "terminal", "spin button", "document text", "paragraph"}
VALUE_ROLES = {"slider", "spin button", "progress bar", "scroll bar", "level bar"}


# --- Generic AT-SPI line dump -------------------------------------------------


def _safe(fn, default=None):
    try:
        return fn()
    except Exception:  # noqa: BLE001 - the tree changes while it is read
        return default


def _states(node) -> str:
    try:
        present = {s.value_nick for s in node.getState().get_states()}
    except Exception as exc:  # noqa: BLE001
        return f"?({type(exc).__name__})"
    return ",".join(s for s in STATE_NAMES if s in present)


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


def content_signature(window) -> tuple:
    """(role, name) of showing nodes outside the sidebar, to see a page change."""
    seen: list[tuple[str, str]] = []

    def visit(node, depth: int) -> None:
        if len(seen) >= SIGNATURE_NODES or depth > SIGNATURE_DEPTH or _is_sidebar(node):
            return
        if not _safe(lambda: node.showing, False):
            return
        seen.append((_safe(lambda: node.roleName, "?"), _safe(lambda: _name(node), "")))
        for child in _safe(lambda: list(node.children or []), []):
            visit(child, depth + 1)

    visit(window, 0)
    return tuple(seen)


def _selected(node) -> bool:
    return "selected" in _states(node).split(",")


def _do_action(node, names: tuple[str, ...]) -> str | None:
    available = _actions(node)
    for action in names:
        if action in available:
            node.do_action_named(action)
            return f"AT-SPI action {action!r}"
    return None


def _select_in_parent(parent, index: int) -> str | None:
    """AT-SPI Selection.select_child on the container (GtkListBox, tab list)."""
    try:
        from gi.repository import Atspi

        if Atspi.Selection.select_child(parent, index):
            return f"Selection.select_child({index}) on [{parent.roleName}] {_name(parent)!r}"
    except Exception as exc:  # noqa: BLE001
        print(f"[tree-probe] Selection.select_child failed: {type(exc).__name__}: {exc}", flush=True)
    return None


def wait_for_change(before: tuple, already_selected, node_selected) -> tuple[bool, float]:
    """Poll until the content differs from ``before`` and reads the same twice.

    When the entry was already selected (the page shown at launch) nothing is
    expected to change: two equal reads with the entry selected end the wait.
    """
    started = time.monotonic()
    previous = None
    changed = False
    while True:
        current = _safe(lambda: content_signature(_win()), None)
        if current is not None:
            if current != before:
                changed = True
            if current == previous and (changed or (already_selected and node_selected())):
                break
            previous = current
        if time.monotonic() - started >= SETTLE_TIMEOUT:
            break
        sleep(POLL)
    return changed, time.monotonic() - started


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
    used = _do_action(backs[0], ROW_ACTIONS)
    record.append(f"  sidebar not showing: pressed {node_line(backs[0], 0)} with {used}")
    _safe(lambda: _poll("sidebar showing again", SETTLE_TIMEOUT,
                        lambda: _safe(lambda: _sidebar(_win()).showing, False)))


def _row_by_label(label: str, occurrence: int):
    sidebar = _sidebar(_win())
    if sidebar is None:
        raise LookupError(f"no list named {SIDEBAR_NAME!r}")
    matches = [(i, row) for i, row in enumerate(sidebar.children) if _label(row) == label]
    if len(matches) <= occurrence:
        raise LookupError(f"sidebar has no row {label!r} (occurrence {occurrence})")
    index, row = matches[occurrence]
    return sidebar, index, row


def select_row(label: str, occurrence: int, record: list[str]) -> bool:
    """Select one sidebar page; record the node and method. True if the page was reached."""
    _show_sidebar(record)
    sidebar, index, row = _row_by_label(label, occurrence)
    record.append(f"  row node (index {index} in {SIDEBAR_NAME!r}): {node_line(row, 0)}")
    before = content_signature(_win())
    already = _selected(row)

    def row_selected() -> bool:
        return _safe(lambda: _selected(_row_by_label(label, occurrence)[2]), False)

    attempts = [("row action", lambda: _do_action(row, ROW_ACTIONS)),
                ("list selection", lambda: _select_in_parent(sidebar, index))]
    for kind, attempt in attempts:
        try:
            used = attempt()
        except Exception as exc:  # noqa: BLE001
            record.append(f"  {kind} raised {type(exc).__name__}: {exc}")
            continue
        if not used:
            record.append(f"  {kind}: not available")
            continue
        changed, waited = wait_for_change(before, already, row_selected)
        selected = row_selected()
        record.append(
            f"  selected with {used}; content changed={changed}, row selected={selected}, "
            f"was selected before={already}, waited {waited:.1f}s"
        )
        if changed or (already and selected):
            return True
        if selected:
            record.append("  row is selected but the content did not change")
    return False


def page_tabs(window) -> list:
    tabs = window.findChildren(lambda n: n.roleName == "page tab" and n.showing)
    return tabs[:MAX_TABS]


def select_tab(tab_name: str, index: int, record: list[str]) -> bool:
    window = _win()
    tabs = page_tabs(window)
    if index >= len(tabs):
        record.append(f"    tab {tab_name!r} no longer showing")
        return False
    tab = tabs[index]
    record.append(f"    tab node: {node_line(tab, 0)}")
    before = content_signature(window)
    used = _safe(lambda: _do_action(tab, TAB_ACTIONS))
    if not used:
        parent = _safe(lambda: tab.parent)
        siblings = _safe(lambda: list(parent.children), []) if parent is not None else []
        position = next((i for i, node in enumerate(siblings) if _safe(lambda: _name(node)) == tab_name), None)
        if parent is not None and position is not None:
            used = _select_in_parent(parent, position)
    if not used:
        record.append(f"    tab {tab_name!r}: no action and no selection available")
        return False
    changed, waited = wait_for_change(before, False, lambda: False)
    record.append(f"    selected with {used}; content changed={changed}, waited {waited:.1f}s")
    return True


def _dump_section(sections: list[str], title: str) -> int:
    lines = dump_lines(_app())
    sections.append(f"\n----- {title} ({len(lines)} lines) -----")
    sections.extend(lines)
    return len(lines)


def _keep_preview_tree(results: str) -> None:
    source = os.path.join(results, PREVIEW_TREE)
    if os.path.isfile(source):
        _safe(lambda: shutil.copyfile(source, os.path.join(results, PREVIEW_TREE_KEPT)))


@step("Dump the accessibility tree of every Control Center page")
def dump_every_control_center_page(context) -> None:
    results = resolve_results_dir(context)
    os.makedirs(results, exist_ok=True)
    _keep_preview_tree(results)
    out: list[str] = [
        "# chairlift tree probe (spike/tree-probe, not for merge)",
        f"# image={os.environ.get('BASE_IMAGE') or os.environ.get('IMAGE') or 'unknown'} "
        f"composed_image={os.environ.get('IMAGE', '')}",
        f"# launch target: {getattr(context, 'chairlift_launch_target', '?')}",
        f"# window report: {getattr(context, 'chairlift_window_report', '?')}",
        "# line format: depth [role] name='...' desc='...' text='...' value=... states=[...] actions=[...]",
    ]
    summary: list[str] = []
    dumped = 0
    try:
        window = _poll("Visible Control Center window", WINDOW_TIMEOUT, _window)
        app = _app()
        out.append(
            f"# AT-SPI application {_name(app)!r} pid={_safe(app.get_process_id, '?')}; "
            f"window {_name(window)!r} role {window.roleName!r}"
        )
        out.append(f"# application top-level children: {[(c.roleName, _name(c)) for c in app.children]}")
        if _dump_section(out, "as opened, before any selection"):
            dumped += 1
        sidebar = _sidebar(window)
        if sidebar is None:
            summary.append(f"no list named {SIDEBAR_NAME!r} in the window; no page could be selected")
            labels = []
        else:
            out.append(f"\n# sidebar node: {node_line(sidebar, 0)}")
            labels = [_label(row) for row in sidebar.children]
            out.append(f"# sidebar rows in order: {labels}")
            missing = [page for page in EXPECTED_PAGES if page not in labels]
            if missing:
                summary.append(f"expected pages not in the sidebar: {missing}")
        seen: dict[str, int] = {}
        for label in labels:
            occurrence = seen.get(label, 0)
            seen[label] = occurrence + 1
            if not label:
                summary.append("a sidebar row has no label: skipped")
                continue
            record = [f"\n===== page {label!r} ====="]
            try:
                reached = select_row(label, occurrence, record)
            except Exception as exc:  # noqa: BLE001
                reached = False
                record.append(f"  selecting raised {type(exc).__name__}: {exc}")
            out.extend(record)
            if not reached:
                summary.append(f"page {label!r}: NOT REACHED (see its section)")
                out.append(f"  page {label!r} could not be reached; dumping the tree as it is anyway")
            try:
                if _dump_section(out, f"page {label!r}{'' if reached else ' (NOT REACHED)'}") and reached:
                    dumped += 1
                    summary.append(f"page {label!r}: dumped")
            except Exception as exc:  # noqa: BLE001
                summary.append(f"page {label!r}: dump failed: {type(exc).__name__}: {exc}")
                continue
            if not reached:
                continue
            tabs = _safe(lambda: [(_name(t), _selected(t)) for t in page_tabs(_win())], [])
            if tabs:
                out.append(f"  page tabs showing: {tabs}")
            for index, (tab_name, was_selected) in enumerate(tabs):
                if was_selected:
                    continue
                tab_record = [f"\n  --- page {label!r}, tab {tab_name!r} ---"]
                try:
                    tab_ok = select_tab(tab_name, index, tab_record)
                except Exception as exc:  # noqa: BLE001
                    tab_ok = False
                    tab_record.append(f"    selecting the tab raised {type(exc).__name__}: {exc}")
                out.extend(tab_record)
                if tab_ok:
                    _safe(lambda: _dump_section(out, f"page {label!r}, tab {tab_name!r}"))
                    summary.append(f"page {label!r} tab {tab_name!r}: dumped")
    except Exception as exc:  # noqa: BLE001
        summary.append(f"probe stopped: {type(exc).__name__}: {exc}")
    finally:
        text = "\n".join(out[:5] + ["# summary:"] + [f"#   {line}" for line in summary] + out[5:]) + "\n"
        path = os.path.join(results, OUTPUT_NAME)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text)
        print(f"===== BEGIN {OUTPUT_NAME} =====", flush=True)
        print(text, flush=True)
        print(f"===== END {OUTPUT_NAME} =====", flush=True)
    assert dumped >= 1, f"no Control Center tree could be dumped: {summary}"

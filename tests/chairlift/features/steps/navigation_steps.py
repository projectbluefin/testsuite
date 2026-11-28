"""Shared steps for the chairlift page features: show a Control Center page and
read what it shows (projectbluefin/testsuite#1326).

Pages are shown only through the window's own navigation actions,
``win.navigate-<route>``. ChairLift registers one per sidebar page
(internal/window/window.go), named after the routes in
internal/navigation/navigation.go. On dakota:testing, calling those actions
over AT-SPI showed every page, while a pointer click on a sidebar row and the
keyboard did not: the rows publish no AT-SPI action, and the Control Center
window is never the active window in the test session.

A page counts as shown when its libadwaita navigation page (a [grouping]
named like the page) is showing and its sidebar row is the one selected row.
Everything else reads the shown page by role and accessible name and polls to
a deadline. Nothing is typed and nothing is pressed here except the
navigation actions.

Also here, because several page features need them: the wait for the Updates
page's first check, and one read of ``bootc status``.
"""

import json
import time

from behave import step

try:
    from steps import steps as base
except ImportError:
    from tests.chairlift.features.steps import steps as base

SIDEBAR = "Navigation"
# Sidebar title -> route name, in sidebar order (internal/navigation/navigation.go).
PAGE_ROUTES = {
    "Updates": "updates",
    "Apps": "applications",
    "Agents": "agents",
    "Features": "features",
    "Livery": "livery",
    "Maintenance": "maintenance",
    "Help": "help",
}
NAVIGATE_PREFIX = "win.navigate-"
PAGE_TIMEOUT = 30
CONTENT_TIMEOUT = base.ROW_TIMEOUT
GROUP_ROLES = {"grouping"}
BUTTON_ROLES = {"push button", "button"}
LABEL_ROLES = {"label"}
# The Updates page's one button once a check has ended
# (internal/views/updatepresent/updatepresent.go). While a check runs, an
# activity bar takes its place.
CHECK_IDLE_LABELS = ("Check Again", "Update All", "Retry Failed")
# The status line under that button (internal/ui/update-shell.blp).
STATUS_DESCRIPTION = "Update status"
# A first check on a fresh guest asks bootc, Flatpak and Homebrew over the network.
CHECK_TIMEOUT = 300
BOOTC_STATUS = "sudo -n bootc status --format=json"


def _items(text: str) -> list[str]:
    """``"A, B, C"`` -> ``["A", "B", "C"]``; feature files list names this way."""
    return [item.strip() for item in text.split(",") if item.strip()]


def in_order(wanted: list[str], found: list[str]) -> bool:
    """True when every name in ``wanted`` appears in ``found``, in that order."""
    rest = iter(found)
    return all(name in rest for name in wanted)


def state_names(node) -> set[str]:
    """The node's AT-SPI state names (``selected``, ``checked``, ...), or an empty set.

    dogtail 2.x, which the runner uses, has ``Node.state_set`` and no
    ``getState()``; the tree probe on dakota:testing read states this way.
    """
    getters = (
        lambda: node.state_set,
        lambda: node.get_state_set().get_states(),
        lambda: node.getState().getStates(),
    )
    for get in getters:
        try:
            states = get()
        except Exception:  # noqa: BLE001 - the next getter may answer
            continue
        if not states:
            continue
        names = set()
        for state in states:
            nick = getattr(state, "value_nick", None) or getattr(state, "value_name", None) or str(state)
            names.add(str(nick).lower().replace("atspi_state_", "").replace("_", "-"))
        return names
    return set()


def action_names(node) -> list[str]:
    try:
        return list((node.actions or {}).keys())
    except Exception:  # noqa: BLE001
        return []


def _showing_named(root, roles: set[str], name: str | None = None) -> list:
    """Showing descendants of ``root`` with one of ``roles`` (and exactly ``name``), in tree order."""
    def match(node) -> bool:
        if node.roleName not in roles or not node.showing:
            return False
        own = base._name(node)
        return bool(own) and (name is None or own == name)

    return root.findChildren(match)


# --- Pages ----------------------------------------------------------------------


def sidebar(window):
    for node in window.findChildren(lambda n: n.roleName in base.LIST_ROLES and base._name(n) == SIDEBAR):
        return node
    raise LookupError(f"no list named {SIDEBAR!r} in the window")


def sidebar_labels(window) -> list[str]:
    return [base._label(row) for row in sidebar(window).children]


def selected_pages(window) -> list[str]:
    return [base._label(row) for row in sidebar(window).children if "selected" in state_names(row)]


def shown_pages(window) -> list[str]:
    """Titles of the showing navigation pages named like a sidebar page."""
    return [base._name(node) for node in _showing_named(window, GROUP_ROLES) if base._name(node) in PAGE_ROUTES]


def page_is_showing(window, page: str) -> bool:
    return page in shown_pages(window) and selected_pages(window) == [page]


def describe_pages() -> str:
    try:
        window = base._window()
        return f"pages showing {shown_pages(window)}, sidebar rows selected {selected_pages(window)}"
    except Exception as exc:  # noqa: BLE001
        return f"(pages not readable: {type(exc).__name__}: {exc})"


def navigate_action(page: str) -> str:
    if page not in PAGE_ROUTES:
        raise AssertionError(f"{page!r} is not a Control Center page; the pages are {list(PAGE_ROUTES)}")
    return NAVIGATE_PREFIX + PAGE_ROUTES[page]


def wait_for_page(page: str) -> None:
    try:
        base._poll(f"the {page!r} page showing", PAGE_TIMEOUT, lambda: page_is_showing(base._window(), page))
    except AssertionError as error:
        raise AssertionError(f"{error}; {describe_pages()}") from None


def show_page(page: str) -> None:
    """Call the window's own navigation action for ``page`` and wait until it shows."""
    action = navigate_action(page)
    window = base._poll(f"Visible {base.WINDOW_TITLE} window", base.WINDOW_TIMEOUT, base._window)
    available = action_names(window)
    assert action in available, (
        f"the window publishes no {action} action; its navigation actions are "
        f"{[name for name in available if name.startswith(NAVIGATE_PREFIX)]}"
    )
    started = time.monotonic()
    window.do_action_named(action)
    wait_for_page(page)
    print(f"[chairlift] {action}: the {page!r} page shows after {time.monotonic() - started:.1f}s", flush=True)


@step('The sidebar lists the pages "{pages}"')
def sidebar_lists_the_pages(context, pages: str) -> None:
    wanted = _items(pages)

    def listed():
        labels = sidebar_labels(base._window())
        return labels if labels == wanted else None

    _poll_content(f"sidebar rows {wanted}", listed, lambda: f"the sidebar lists {sidebar_labels(base._window())}")
    print(f"[chairlift] sidebar pages: {wanted}", flush=True)


@step("The window has a navigation action for every sidebar page")
def window_has_navigation_actions(context) -> None:
    window = base._window()
    available = action_names(window)
    labels = sidebar_labels(window)
    missing = [label for label in labels if navigate_action(label) not in available]
    assert not missing, (
        f"no {NAVIGATE_PREFIX}<page> action for {missing}; the window's actions are {sorted(available)}"
    )
    print(f"[chairlift] navigation actions: {[navigate_action(label) for label in labels]}", flush=True)


@step('Show the "{page}" page')
def show_the_page(context, page: str) -> None:
    show_page(page)


@step('The "{page}" page is showing')
def the_page_is_showing(context, page: str) -> None:
    navigate_action(page)  # an unknown page name fails here, not as a timeout
    wait_for_page(page)
    print(f"[chairlift] {describe_pages()}", flush=True)


# --- What the shown page holds ---------------------------------------------------


def content_groups(window) -> list[str]:
    """Titles of the showing groups on the shown page, in tree order."""
    skip = set(PAGE_ROUTES) | {base.WINDOW_TITLE}
    return [base._name(node) for node in _showing_named(window, GROUP_ROLES) if base._name(node) not in skip]


def group_node(window, title: str):
    for node in _showing_named(window, GROUP_ROLES, title):
        return node
    raise LookupError(f"no showing group {title!r}; groups: {content_groups(window)}")


def row_titles(root) -> list[str]:
    return [base._name(node) for node in _showing_named(root, base.ROW_ROLES)]


def row_node(root, title: str):
    """The showing row named ``title``, else the row around a label named ``title``."""
    for node in _showing_named(root, base.ROW_ROLES, title):
        return node
    for label in _showing_named(root, LABEL_ROLES, title):
        node = label.parent
        for _ in range(8):  # a title label sits a few levels below its row
            if node is None:
                break
            if node.roleName in base.ROW_ROLES:
                return node
            node = node.parent
    raise LookupError(f"no showing row {title!r}")


def row_button(root, row: str, button: str):
    for node in _showing_named(row_node(root, row), BUTTON_ROLES, button):
        if action_names(node):
            return node
    raise LookupError(f"row {row!r} has no showing button {button!r} with an action")


def _poll_content(what: str, probe, describe, timeout: float | None = None) -> object:
    try:
        return base._poll(what, CONTENT_TIMEOUT if timeout is None else timeout, probe)
    except AssertionError as error:
        try:
            seen = describe()
        except Exception as exc:  # noqa: BLE001 - the description must not hide the failure
            seen = f"{type(exc).__name__}: {exc}"
        raise AssertionError(f"{error}; {seen}") from None


@step('The page shows the groups "{groups}"')
def page_shows_the_groups(context, groups: str) -> None:
    wanted = _items(groups)
    _poll_content(
        f"groups {wanted} in this order",
        lambda: in_order(wanted, content_groups(base._window())),
        lambda: f"the page shows the groups {content_groups(base._window())}",
    )
    print(f"[chairlift] groups: {content_groups(base._window())}", flush=True)


@step('The "{group}" group lists the rows "{rows}"')
def group_lists_the_rows(context, group: str, rows: str) -> None:
    wanted = _items(rows)

    def found() -> list[str]:
        return row_titles(group_node(base._window(), group))

    _poll_content(f"rows {wanted} in group {group!r}", lambda: in_order(wanted, found()),
                  lambda: f"group {group!r} lists {found()}")
    print(f"[chairlift] group {group!r} rows: {found()}", flush=True)


@step('The "{row}" row has a "{button}" button')
def row_has_a_button(context, row: str, button: str) -> None:
    node = _poll_content(f"button {button!r} in row {row!r}", lambda: row_button(base._window(), row, button),
                         lambda: f"row titles on the page: {row_titles(base._window())}")
    print(f"[chairlift] row {row!r} has the button {button!r} (actions {action_names(node)})", flush=True)


@step('The "{row}" row says "{text}"')
def row_says(context, row: str, text: str) -> None:
    def says():
        return bool(_showing_named(row_node(base._window(), row), LABEL_ROLES, text))

    def labels() -> str:
        try:
            return f"row {row!r} says {[base._name(n) for n in _showing_named(row_node(base._window(), row), LABEL_ROLES)]}"
        except LookupError as exc:
            return str(exc)

    _poll_content(f"row {row!r} saying {text!r}", says, labels)
    print(f"[chairlift] row {row!r} says {text!r}", flush=True)


@step('The "{row}" switch is turned {state:w}')
def switch_is_turned(context, row: str, state: str) -> None:
    assert state in ("on", "off"), f"a switch is turned on or off, not {state!r}"
    want = state == "on"
    _poll_content(f"switch {row!r} turned {state}",
                  lambda: bool(base._row_switch(base._window(), row).checked) == want,
                  lambda: f"row titles on the page: {row_titles(base._window())}")
    print(f"[chairlift] switch {row!r} is {state}", flush=True)


# --- The Updates page's first check ----------------------------------------------


def idle_check_button(window):
    for label in CHECK_IDLE_LABELS:
        for node in _showing_named(window, BUTTON_ROLES, label):
            if action_names(node):
                return node
    return None


def update_status(window) -> str:
    for node in _showing_named(window, LABEL_ROLES):
        if (getattr(node, "description", "") or "").strip() == STATUS_DESCRIPTION:
            return base._name(node)
    return ""


@step("The update check finishes")
def the_update_check_finishes(context) -> None:
    """Wait until the Updates page offers its one button again, whatever the check found.

    A check, an update run and every system switch take turns: ChairLift
    refuses a switch while a check runs. Shows the Updates page first.
    """
    if not page_is_showing(base._window(), "Updates"):
        show_page("Updates")
    started = time.monotonic()
    button = _poll_content(
        f"one of the buttons {list(CHECK_IDLE_LABELS)} on the Updates page",
        lambda: idle_check_button(base._window()),
        lambda: f"buttons on the page: {[base._name(n) for n in _showing_named(base._window(), BUTTON_ROLES)]}",
        timeout=CHECK_TIMEOUT,
    )
    status = update_status(base._window())
    assert status, f"the Updates page shows no {STATUS_DESCRIPTION!r} line under its {base._name(button)!r} button"
    print(
        f"CHAIRLIFT update check: ended {time.monotonic() - started:.0f}s into this step; the page offers "
        f"{base._name(button)!r} and says {status!r}",
        flush=True,
    )


# --- System readings ---------------------------------------------------------------


def bootc_status(context) -> dict:
    """The ``status`` object of ``bootc status --format=json``, read as root over SSH."""
    out, rc = base.run_ssh(context, BOOTC_STATUS, timeout=90)
    assert rc == 0, f"{BOOTC_STATUS} failed (rc={rc}): {out[-1000:]}"
    try:
        data = json.loads(out)
    except ValueError:
        raise AssertionError(f"{BOOTC_STATUS} printed no JSON: {out[-1000:]}") from None
    status = data.get("status") if isinstance(data, dict) else None
    assert isinstance(status, dict), f"{BOOTC_STATUS} has no status object: {out[-1000:]}"
    return status

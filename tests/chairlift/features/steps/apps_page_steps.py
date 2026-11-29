"""Steps for chairlift_apps_page.feature: the Apps page against what Homebrew
and the image hold (projectbluefin/testsuite#1326).

The package lists are compared with the guest's own Homebrew, read the way
ChairLift reads it (internal/homebrew): installed casks from their Caskroom
receipts, and formulae from ``brew info --installed --json=v2 --formula``,
keeping only those installed on request. Nothing is installed or removed.
"""

import json
import shlex

from behave import step

try:
    from steps import navigation_steps as nav
except ImportError:
    from tests.chairlift.features.steps import navigation_steps as nav

base = nav.base

INSTALLED_APPS = "Installed Apps"
COMMAND_LINE_TOOLS = "Command-Line Tools"
CASKROOM = f"{base.BREW_PREFIX}/Caskroom"
# The collection directory the image's ChairLift configuration names
# (applications_page.brew_bundles_group.bundles_paths); one <id>.Brewfile each.
COLLECTION_DIR = "/usr/share/ublue-os/homebrew"
BREW_ENV = "HOMEBREW_NO_AUTO_UPDATE=1 HOMEBREW_NO_ENV_HINTS=1 HOMEBREW_NO_ANALYTICS=1"
FORMULAE = f"{BREW_ENV} {base.BREW} info --installed --json=v2 --formula"


def installed_casks(context) -> list[str]:
    out, rc = base.run_ssh(context, f"ls -1 {CASKROOM}")
    assert rc == 0, f"could not list {CASKROOM} (rc={rc}): {out[-500:]}"
    return sorted(line.strip() for line in out.splitlines() if line.strip())


def requested_formulae(context) -> dict[str, bool]:
    """Formula name -> pinned, for formulae installed on request (ChairLift's Command-Line Tools)."""
    out, rc = base.run_ssh(context, FORMULAE, timeout=120)
    assert rc == 0, f"{FORMULAE} failed (rc={rc}): {out[-1000:]}"
    try:
        data = json.loads(out)
    except ValueError:
        raise AssertionError(f"{FORMULAE} printed no JSON: {out[-1000:]}") from None
    formulae = {}
    for formula in data.get("formulae") or []:
        installed = formula.get("installed") or []
        if installed and installed[0].get("installed_on_request"):
            formulae[formula["name"]] = bool(formula.get("pinned"))
    return formulae


def _group_rows(title: str) -> list[str]:
    return nav.row_titles(nav.group_node(base._window(), title))


def _count_shown(title: str, count: int) -> bool:
    return bool(nav._showing_named(nav.group_node(base._window(), title), nav.LABEL_ROLES, f"{count} installed"))


def _assert_group_lists(title: str, wanted: list[str]) -> None:
    nav._poll_content(
        f"group {title!r} listing exactly {wanted} and saying {len(wanted)} installed",
        lambda: sorted(_group_rows(title)) == sorted(wanted) and _count_shown(title, len(wanted)),
        lambda: f"group {title!r} lists {_group_rows(title)}",
    )


@step('The image ships the collection files "{names}"')
def image_ships_the_collection_files(context, names: str) -> None:
    paths = [f"{COLLECTION_DIR}/{name}.Brewfile" for name in nav._items(names)]
    out, rc = base.run_ssh(context, " && ".join(f"test -f {shlex.quote(path)}" for path in paths))
    if rc != 0:
        listing, _ = base.run_ssh(context, f"ls -1 {COLLECTION_DIR} 2>&1")
        raise AssertionError(f"the image is missing one of {paths}; {COLLECTION_DIR} holds:\n{listing}")
    print(f"[chairlift] the image ships {paths}", flush=True)


@step("The Installed Apps group lists every app Homebrew installed")
def installed_apps_lists_every_cask(context) -> None:
    casks = installed_casks(context)
    assert casks, f"{CASKROOM} is empty, yet Control Center itself is a cask"
    _assert_group_lists(INSTALLED_APPS, casks)
    print(f"CHAIRLIFT apps: {INSTALLED_APPS} lists the casks Homebrew holds: {casks}", flush=True)


@step("The Command-Line Tools group lists every tool installed on request, each with Pin and Uninstall")
def command_line_tools_lists_every_requested_formula(context) -> None:
    formulae = requested_formulae(context)
    names = sorted(formulae)
    _assert_group_lists(COMMAND_LINE_TOOLS, names)
    group = nav.group_node(base._window(), COMMAND_LINE_TOOLS)
    missing = []
    for name, pinned in formulae.items():
        for button in (f"{'Unpin' if pinned else 'Pin'} {name}", f"Uninstall {name}"):
            try:
                nav.row_button(group, name, button)
            except LookupError:
                missing.append(button)
    assert not missing, f"rows in {COMMAND_LINE_TOOLS!r} miss the buttons {missing}"
    print(f"CHAIRLIFT apps: {COMMAND_LINE_TOOLS} lists the {len(names)} formulae installed on request: {names}",
          flush=True)

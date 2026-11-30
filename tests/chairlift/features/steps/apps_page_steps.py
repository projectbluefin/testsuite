"""Steps for chairlift_apps_page.feature: the Apps page against what Homebrew
and the image hold (projectbluefin/testsuite#1326).

The package lists are compared with the guest's own Homebrew, read the way
ChairLift reads it (internal/homebrew): installed casks from their Caskroom
receipts, and formulae from ``brew info --installed --json=v2 --formula``,
keeping only those installed on request. Nothing is installed or removed,
except by the one scenario that installs a collection for real.
"""

import json
import os
import re
import shlex
import time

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
FLATPAK_APPS = "flatpak list --app --columns=application 2>/dev/null"
# A Brewfile line: "brew \"jq\"", "cask \"font-arial\", ...", "flatpak \"id\"".
BREWFILE_ENTRY = re.compile(
    r'^\s*(brew|cask|flatpak|mas|vscode)\s+(?:"([^"]+)"|([^\s#,]+))', re.MULTILINE
)
VERIFIABLE_KINDS = {"brew", "cask", "flatpak"}
# The Install Selected button goes insensitive for the whole run and back
# when ChairLift's worker has reported. Starting takes a second; the fonts
# collection is 14 casks over the network, so finishing gets its own bound.
# The page also refuses an install while the startup update check runs, so
# becoming ready gets the same bound as the Updates page's own check step.
INSTALL_READY_TIMEOUT = 300
INSTALL_START_TIMEOUT = 90
INSTALL_TIMEOUT = 1200
INSTALL_VERIFY_TIMEOUT = 120
INSTALL_VERIFY_POLL = 5


def installed_casks(context) -> list[str]:
    out, rc = base.run_ssh(context, f"ls -1 {CASKROOM}")
    assert rc == 0, f"could not list {CASKROOM} (rc={rc}): {out[-500:]}"
    return sorted(line.strip() for line in out.splitlines() if line.strip())


def installed_formula_records(context) -> list[dict]:
    """The formulae ``brew info`` reports, with their installed records."""
    out, rc = base.run_ssh(context, FORMULAE, timeout=120)
    assert rc == 0, f"{FORMULAE} failed (rc={rc}): {out[-1000:]}"
    try:
        data = json.loads(out)
    except ValueError:
        raise AssertionError(f"{FORMULAE} printed no JSON: {out[-1000:]}") from None
    return data.get("formulae") or []


def requested_formulae(context) -> dict[str, bool]:
    """Formula name -> pinned, for formulae installed on request (ChairLift's Command-Line Tools)."""
    formulae = {}
    for formula in installed_formula_records(context):
        installed = formula.get("installed") or []
        if installed and installed[0].get("installed_on_request"):
            formulae[formula["name"]] = bool(formula.get("pinned"))
    return formulae


def installed_formulae(context) -> set[str]:
    """Every installed formula, dependencies included: what a Brewfile entry must satisfy."""
    return {formula["name"] for formula in installed_formula_records(context) if formula.get("installed")}


def installed_flatpaks(context) -> set[str] | None:
    """Installed application ids, or None when Flatpak cannot be listed."""
    out, rc = base.run_ssh(context, FLATPAK_APPS)
    return set(out.split()) if rc == 0 else None


def installed_packages(context) -> dict[str, set[str] | None]:
    """Installed names per package manager, read the way ChairLift reads them."""
    return {
        "brew": installed_formulae(context),
        "cask": set(installed_casks(context)),
        "flatpak": installed_flatpaks(context),
    }


def parse_collection_entries(text: str, path: str) -> list[tuple[str, str]]:
    """``[(kind, bare token)]`` for the Brewfile at ``path``, in file order.

    A tap-qualified entry (``colindean/fonts-nonfree/font-microsoft-aptos``)
    installs and lists under its bare name, so matching uses the last path
    segment. Kinds this suite cannot read over SSH fail here rather than
    counting as installed.
    """
    entries: list[tuple[str, str]] = []
    seen: set[tuple[str, str]] = set()
    for match in BREWFILE_ENTRY.finditer(text):
        kind = match.group(1)
        token = match.group(2) or match.group(3)
        if kind not in VERIFIABLE_KINDS:
            raise AssertionError(
                f"{path} names a {kind} entry ({token!r}), which this suite cannot verify over SSH"
            )
        name = token.rsplit("/", 1)[-1]
        if (kind, name) not in seen:
            seen.add((kind, name))
            entries.append((kind, name))
    return entries


def collection_entries(context, collection: str) -> list[tuple[str, str]]:
    path = f"{COLLECTION_DIR}/{collection}.Brewfile"
    out, rc = base.run_ssh(context, f"cat {shlex.quote(path)}")
    assert rc == 0, f"could not read {path} (rc={rc}): {out[-500:]}"
    entries = parse_collection_entries(out, path)
    assert entries, f"{path} names no brew, cask or flatpak entry"
    return entries


def missing_entries(entries: list[tuple[str, str]], installed: dict[str, set[str] | None]) -> list[str]:
    """``["cask font-arial", ...]`` for entries the guest's package managers do not list."""
    missing = []
    for kind, name in entries:
        names = installed.get(kind)
        if names is None:
            missing.append(f"{kind} {name} (listing {kind}s failed)")
        elif name not in names:
            missing.append(f"{kind} {name}")
    return missing


def _describe_packages(installed: dict[str, set[str] | None]) -> str:
    return "; ".join(
        f"{kind}: {'unreadable' if names is None else ', '.join(sorted(names)) or '(none)'}"
        for kind, names in installed.items()
    )


def _collection_report(context, collection: str, entries: list[tuple[str, str]],
                       installed: dict[str, set[str] | None], missing: list[str], heading: str) -> str:
    """Write what the guest holds and can reach to the results, and name the file.

    A Homebrew or GitHub outage ends as a failed step with this evidence, not
    as a pass: the daily run's alert issue points a maintainer at the file.
    """
    results = base.resolve_results_dir(context)
    os.makedirs(results, exist_ok=True)
    slug = re.sub(r"[^a-z0-9]+", "-", collection.casefold()).strip("-") or "collection"
    path = os.path.join(results, f"chairlift-collection-install-{slug}.txt")
    lines = [
        heading,
        f"collection: {collection} ({COLLECTION_DIR}/{collection}.Brewfile)",
        f"expected ({len(entries)}): " + ", ".join(f"{kind} {name}" for kind, name in entries),
        f"installed: {_describe_packages(installed)}",
        f"missing ({len(missing)}): " + (", ".join(missing) or "(none)"),
    ]
    probes = (
        ("brew --version", f"{BREW_ENV} {base.BREW} --version 2>&1"),
        ("brew list --formula", f"{BREW_ENV} {base.BREW} list --formula 2>&1"),
        ("cask receipts", f"ls -1 {CASKROOM} 2>&1"),
        ("network", "curl -sS -o /dev/null -m 20 -w 'github.com %{http_code}\\n' https://github.com 2>&1; "
                    "curl -sS -o /dev/null -m 20 -w 'formulae.brew.sh %{http_code}\\n' "
                    "https://formulae.brew.sh 2>&1"),
        ("recent Homebrew logs", 'logs="${XDG_CACHE_HOME:-$HOME/.cache}/Homebrew/Logs"; '
                                 'find "$logs" -maxdepth 4 -type f 2>/dev/null | sort | tail -n 12 | '
                                 'while IFS= read -r f; do echo "== $f"; tail -n 15 "$f"; done 2>&1'),
    )
    for label, command in probes:
        out, rc = base.run_ssh(context, command, timeout=90)
        lines += ["", f"== {label} (rc={rc})", out.rstrip()[-3000:]]
    with open(path, "w", encoding="utf-8") as handle:
        handle.write("\n".join(lines) + "\n")
    return f"the install evidence is in {path}"


def _install_button(window):
    return nav.row_button(window, "Install Selected", "Install")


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


@step('Install the "{collection}" app collection from the "{source}" Brewfile')
def install_the_app_collection(context, collection: str, source: str) -> None:
    """Select every app in ``collection`` and press Install Selected, live.

    A retry runs in the same guest, so a collection the previous attempt
    already completed is accepted without pressing anything. Any other
    partial state is installed entry by entry by ChairLift itself.
    """
    entries = collection_entries(context, source)
    installed = installed_packages(context)
    missing = missing_entries(entries, installed)
    print(
        f"CHAIRLIFT apps: {collection} before installing holds {len(entries)} entries, {len(missing)} missing: "
        f"{missing}",
        flush=True,
    )
    if not missing:
        print(f"CHAIRLIFT apps: {collection} is already installed on this guest; nothing to press", flush=True)
        return

    def sensitive(finder):
        button = finder()
        return button if button.sensitive else None

    try:
        select_all = base._poll(
            f"sensitive 'Select All in {collection}' on the Apps page",
            base.ROW_TIMEOUT,
            lambda: sensitive(
                lambda: nav.row_button(base._window(), collection, f"Select All in {collection}")
            ),
        )
    except AssertionError as error:
        now = installed_packages(context)
        report = _collection_report(
            context, source, entries, now, missing_entries(entries, now),
            f"'Select All in {collection}' was not offered within {base.ROW_TIMEOUT}s",
        )
        raise AssertionError(
            f"{error}; {collection!r} still misses {missing} after {base.ROW_TIMEOUT}s, so the page "
            f"does not offer every entry as selectable. {report}"
        ) from None
    used = base.activate(select_all)
    print(f"[chairlift] pressed {f'Select All in {collection}'!r} with {used!r}", flush=True)

    # The startup update check, or the selection just made, leaves Install
    # Selected insensitive for a while. Press it only once the page offers it.
    try:
        button = base._poll(
            "sensitive 'Install Selected' once the page stops checking",
            INSTALL_READY_TIMEOUT,
            lambda: sensitive(lambda: _install_button(base._window())),
        )
    except AssertionError as error:
        now = installed_packages(context)
        report = _collection_report(
            context, source, entries, now, missing_entries(entries, now),
            f"'Install Selected' did not become sensitive within {INSTALL_READY_TIMEOUT}s",
        )
        raise AssertionError(
            f"{error}; the startup update check may still be holding the install gate. {report}"
        ) from None
    started = time.monotonic()
    used = base.activate(button)
    try:
        base._poll(
            f"the {collection!r} install to start",
            INSTALL_START_TIMEOUT,
            lambda: not _install_button(base._window()).sensitive,
        )
    except AssertionError as error:
        now = installed_packages(context)
        report = _collection_report(
            context, source, entries, now, missing_entries(entries, now),
            f"the install never started within {INSTALL_START_TIMEOUT}s",
        )
        raise AssertionError(f"the install never started: {error}. {report}") from None

    try:
        base._poll(
            f"the {collection!r} install to finish",
            INSTALL_TIMEOUT,
            lambda: _install_button(base._window()).sensitive,
        )
    except AssertionError as error:
        now = installed_packages(context)
        report = _collection_report(
            context, source, entries, now, missing_entries(entries, now),
            f"the install did not finish within {INSTALL_TIMEOUT}s",
        )
        raise AssertionError(f"the install did not finish: {error}. {report}") from None

    print(
        f"CHAIRLIFT apps: pressed 'Install' in 'Install Selected' with {used!r}; {collection} finished after "
        f"{time.monotonic() - started:.0f}s ({len(missing)} entries were missing before the press)",
        flush=True,
    )


@step('Every app in the "{source}" Brewfile is installed')
def every_app_in_the_collection_is_installed(context, source: str) -> None:
    """Check over SSH that the guest's own Homebrew now lists every Brewfile entry."""
    entries = collection_entries(context, source)
    deadline = time.monotonic() + INSTALL_VERIFY_TIMEOUT
    while True:
        installed = installed_packages(context)
        missing = missing_entries(entries, installed)
        if not missing:
            break
        if time.monotonic() >= deadline:
            report = _collection_report(
                context, source, entries, installed, missing,
                f"{source} is missing entries {INSTALL_VERIFY_TIMEOUT}s after its install finished",
            )
            raise AssertionError(f"{source!r} is missing {missing}. {report}")
        time.sleep(INSTALL_VERIFY_POLL)
    print(
        f"CHAIRLIFT apps: {source} installed all {len(entries)} entries: "
        + ", ".join(f"{kind} {name}" for kind, name in entries),
        flush=True,
    )

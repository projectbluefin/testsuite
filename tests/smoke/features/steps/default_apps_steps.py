"""Launch checks for the desktop apps that the Dakota and Utah images ship themselves.

Each check starts the app by its command, waits for its window and for two of
the app's own controls inside it, closes the window and waits until the window
and the process are gone. The app, window and control names come from the
accessibility trees an app-tree probe recorded on ``dakota:testing`` and
``utah:testing`` (branch ``spike/tree-probe``).

Why it does not reuse ``gnome_apps_steps._launch_targets_assert_and_close``:

- That helper skips the scenario when the app is missing. These apps are part
  of the image, so a missing app must fail the scenario.
- On Dakota, Disks, Disk Usage Analyzer, Ghostty and Tour are D-Bus-activatable,
  and launching their desktop file activated them without mapping a window (the
  case ``FILES_LAUNCH_TARGETS`` already works around for Files). Started by
  their command they all opened a window. So the command is the only launch
  target for native apps.
- Dakota ships Papers and Disk Usage Analyzer as Flathub apps, not native
  builds (projectbluefin/dakota#1914). Apps with a ``flatpak_id`` are launched
  through ``flatpak run`` and found through ``flatpak ps`` as well as
  ``pgrep``, because the sandboxed process name is not guaranteed to match the
  launcher command. CI masks the image's first-boot installers
  (``flatpak-preinstall.service`` and ``brew-setup.service``) and installs its
  own copy of those apps, so an installed Flatpak counts as shipped only when
  the image's own defaults also list it: ``preinstall.d`` or
  ``system-flatpaks.Brewfile``.
- The app is found by process id, not by name. Ghostty 1.4 registers on the
  accessibility bus as ``Unnamed``, so a name match would be unreliable.
- The window is closed with ``Shell.Eval`` ``delete()`` aimed at that process
  only, the same polite close request as Alt+F4 and the close the probe used.
"""

import json
import shlex
from dataclasses import dataclass
from time import monotonic, sleep

from behave import step

try:
    from dogtail import tree
except Exception:  # noqa: BLE001
    tree = None  # type: ignore[assignment]

from app_support import describe_subtree, launch_background, stop_app_instances
from steps.steps import _run_host, _shell_eval
from tests.shared.startup_evidence import (
    declared_default_flatpaks,
    declared_preinstalls,
    parse_sections,
)

FRAME_ROLES = {"frame", "filler"}
WINDOW_TIMEOUT = 20.0
CLOSE_TIMEOUT = 15.0
POLL = 0.2
# The image's default system-wide Flatpaks, installed by `ujust
# install-system-flatpaks` (Brewfile syntax, `flatpak "<app id>"`).
DEFAULT_FLATPAKS_BREWFILE = "/usr/share/ublue-os/homebrew/system-flatpaks.Brewfile"


@dataclass(frozen=True)
class ShippedApp:
    """One desktop app as the image ships it, with names read from its accessibility tree."""

    label: str
    command: str
    desktop_id: str
    # Accessible application names the app may register as; empty means not checked.
    app_names: tuple[str, ...]
    # Accessible name of the main window; None means any name.
    window_name: str | None
    # (role, name) pairs that must be showing inside that window.
    controls: tuple[tuple[str, str], ...]
    # Flathub app id when the image delivers the app as a Flatpak.
    flatpak_id: str | None = None


SHIPPED_APPS = {
    app.label: app
    for app in (
        ShippedApp(
            "Disks", "gnome-disks", "org.gnome.DiskUtility.desktop",
            ("gnome-disks",), "Disks",
            (("toggle button", "Menu"), ("tree table", "")),
        ),
        ShippedApp(
            "Disk Usage Analyzer", "baobab", "org.gnome.baobab.desktop",
            ("baobab",), "Devices & Locations",
            (("toggle button", "Main Menu"), ("grouping", "This Device")),
            flatpak_id="org.gnome.baobab",
        ),
        # Papers', Tour's and Tweaks' main windows have no accessible name in
        # the probe's trees, so their controls identify them instead.
        ShippedApp(
            "Papers", "papers", "org.gnome.Papers.desktop",
            ("papers",), None,
            (("grouping", "Open a Document"), ("button", "Open…")),
            flatpak_id="org.gnome.Papers",
        ),
        # Ghostty registers as "Unnamed", and its window title is the shell's
        # working directory, so neither name is checked.
        ShippedApp(
            "Ghostty", "ghostty", "com.mitchellh.ghostty.desktop",
            (), None,
            (("button", "New Split"), ("toggle button", "View Open Tabs")),
        ),
        ShippedApp(
            "Tour", "gnome-tour", "org.gnome.Tour.desktop",
            ("gnome-tour",), None,
            (("button", "Start"), ("label", "Let's Begin")),
        ),
        ShippedApp(
            "Tweaks", "gnome-tweaks", "org.gnome.tweaks.desktop",
            ("gnome-tweaks",), None,
            (("label", "Tweaks"), ("label", "Appearance")),
        ),
    )
}


def _attr(node, name: str, default=None):
    try:
        return getattr(node, name)
    except Exception:  # noqa: BLE001 - the tree changes while it is read
        return default


def _name(node) -> str:
    return (_attr(node, "name", "") or "").strip()


def _role(node) -> str:
    return _attr(node, "roleName", "") or ""


def _pid(node) -> int:
    try:
        return int(node.get_process_id())
    except Exception:  # noqa: BLE001
        return -1


def parse_pids(output: str) -> set[int]:
    """Process ids from ``pgrep`` output, one per line; anything else is ignored."""
    return {int(word) for word in (output or "").split() if word.isdigit()}


def parse_flatpak_ps(output: str, app_id: str) -> set[int]:
    """Process ids of ``app_id`` from ``flatpak ps --columns=application,pid``."""
    pids = set()
    for line in (output or "").splitlines():
        fields = line.split()
        if len(fields) >= 2 and fields[0] == app_id and fields[1].isdigit():
            pids.add(int(fields[1]))
    return pids


def running_pids(command: str, flatpak_id: str | None = None) -> set[int]:
    """Ids of the guest processes named ``command`` (cut to the kernel's 15 characters).

    A Flatpak's sandboxed process name is not guaranteed to match its launcher,
    so also ask ``flatpak ps`` for the app id when one is set.
    """
    out, _rc, _err = _run_host(f"pgrep -x {shlex.quote(command[:15])} 2>/dev/null || true", timeout=10)
    pids = parse_pids(out)
    if flatpak_id:
        out, _rc, _err = _run_host(
            "flatpak ps --columns=application,pid 2>/dev/null || true", timeout=10
        )
        pids |= parse_flatpak_ps(out, flatpak_id)
    return pids


def missing_parts(app: ShippedApp, desktop_rc: int, command_rc: int) -> list[str]:
    """What of the shipped app is absent, from the two ``test`` return codes."""
    missing = []
    if desktop_rc != 0:
        missing.append(f"/usr/share/applications/{app.desktop_id}")
    if command_rc != 0:
        missing.append(f"the {app.command} command")
    return missing


PREINSTALL_DUMP = """for dir in /usr/share/flatpak/preinstall.d /etc/flatpak/preinstall.d; do
  for f in "$dir"/*.preinstall; do
    [ -f "$f" ] || continue
    printf '@@ preinstall-file %s\\n' "$f"
    cat "$f"
  done
done"""


def image_preinstalls() -> dict[str, str]:
    """{ref: branch} the refs the image's own preinstall.d asks flatpak to install.

    The guest reads the files the way ``scripts/startup_lane_collect.sh`` does,
    so ``/etc`` files override ``/usr`` ones of the same name as
    flatpak-preinstall(5) specifies.
    """
    out, _rc, _err = _run_host(PREINSTALL_DUMP, timeout=15)
    return declared_preinstalls(parse_sections(out))


def image_default_flatpaks() -> set[str]:
    """App ids the image lists as its default system-wide Flatpaks.

    ``brew-setup.service`` installs these at first boot and is masked in CI,
    exactly like ``flatpak-preinstall.service``.
    """
    out, _rc, _err = _run_host(
        f"cat {shlex.quote(DEFAULT_FLATPAKS_BREWFILE)} 2>/dev/null || true", timeout=15
    )
    return declared_default_flatpaks(out)


def _assert_shipped(app: ShippedApp) -> None:
    declared: set[str] = set()
    if app.flatpak_id:
        declared = set(image_preinstalls()) | image_default_flatpaks()
        _out, flatpak_rc, _err = _run_host(
            f"flatpak info {shlex.quote(app.flatpak_id)}", timeout=10
        )
        # CI masks the image's first-boot installers and installs its own copy
        # of the app, so an installed Flatpak alone proves nothing about the
        # image. Accept it only when the image's own defaults list it too.
        if app.flatpak_id in declared and flatpak_rc == 0:
            return
    _out, desktop_rc, _err = _run_host(f"test -f /usr/share/applications/{shlex.quote(app.desktop_id)}", timeout=10)
    _out, command_rc, _err = _run_host(f"command -v {shlex.quote(app.command)} >/dev/null", timeout=10)
    missing = missing_parts(app, desktop_rc, command_rc)
    if app.flatpak_id and missing:
        # An older image still ships the native build, which the checks above
        # already accept; only say what is wrong with the Flatpak delivery.
        if app.flatpak_id in declared:
            missing.append(f"the {app.flatpak_id} Flatpak")
        else:
            missing.append(
                f"an entry for {app.flatpak_id} in the image's preinstall.d or "
                "system-flatpaks.Brewfile"
            )
    assert not missing, (
        f"{app.label} is not installed as the image ships it: missing {' and '.join(missing)}"
    )


def launch_targets(app: ShippedApp) -> tuple[tuple[str, str], ...]:
    """Launch candidates for an app, preferring its Flatpak when it has one."""
    if app.flatpak_id:
        return (("flatpak", app.flatpak_id), ("command", app.command))
    return (("command", app.command),)


def _stop_app(app: ShippedApp) -> None:
    """Stop a running app, including a Flatpak instance with a renamed process."""
    if app.flatpak_id:
        _run_host(f"flatpak kill {shlex.quote(app.flatpak_id)} 2>/dev/null || true", timeout=10)
    stop_app_instances(app.command)


def _frames(node) -> list:
    """Showing top-level windows of an application (frame or filler role)."""
    children = _attr(node, "children", []) or []
    return [c for c in children if _role(c) in FRAME_ROLES and _attr(c, "showing", False)]


def _find(frame, role: str, name: str) -> bool:
    try:
        return bool(frame.findChildren(
            lambda n: _role(n) == role and _name(n) == name and _attr(n, "showing", False)
        ))
    except Exception:  # noqa: BLE001
        return False


def missing_controls(app: ShippedApp, frame) -> list[tuple[str, str]]:
    """The app's (role, name) controls that are not showing inside ``frame``."""
    return [(role, name) for role, name in app.controls if not _find(frame, role, name)]


def match_window(app: ShippedApp, atspi_app):
    """(window, problems) for one accessible application of the launched process.

    The window is a showing frame with the expected name (when one is set) and
    every control showing inside it; otherwise it is None and ``problems``
    says what was seen instead.
    """
    problems = []
    app_name = _name(atspi_app)
    if app.app_names and app_name not in app.app_names:
        problems.append(f"accessible application name {app_name!r}, expected one of {list(app.app_names)}")
        return None, problems
    frames = _frames(atspi_app)
    if not frames:
        problems.append(f"{app_name!r} has no showing window")
    for frame in frames:
        if app.window_name is not None and _name(frame) != app.window_name:
            problems.append(f"window {_name(frame)!r}, expected {app.window_name!r}")
            continue
        missing = missing_controls(app, frame)
        if not missing:
            return frame, []
        problems.append(f"window {_name(frame)!r} is missing {missing}")
    return None, problems


def _apps_of(pids: set[int], app: ShippedApp | None = None) -> list:
    """AT-SPI applications for these process ids.

    A Flatpak's AT-SPI process id can be its sandbox id rather than its host
    id, so match its known application names as a fallback.
    """
    try:
        apps = tree.root.applications()
    except Exception:  # noqa: BLE001
        return []
    matches = [a for a in apps if _pid(a) in pids]
    if app is not None and app.flatpak_id:
        for atspi_app in apps:
            if atspi_app in matches:
                continue
            # Only a known name may claim a second tree; with no names at all
            # every application would match and any window would be accepted.
            if app.app_names and _name(atspi_app) in app.app_names:
                matches.append(atspi_app)
    return matches


def window_poll(app: ShippedApp, pids: set[int], atspi_apps: list):
    """One poll: (window, pids, problems, a frame to describe on failure)."""
    if not pids:
        return None, pids, [f"no {app.command} process is running"], None
    if not atspi_apps:
        return None, pids, [f"{app.command} processes {sorted(pids)} are not on the accessibility bus"], None
    problems: list[str] = []
    last_frame = None
    for atspi_app in atspi_apps:
        frame, seen = match_window(app, atspi_app)
        if frame is not None:
            return frame, pids, [], frame
        problems.extend(seen)
        last_frame = next(iter(_frames(atspi_app)), last_frame)
    return None, pids, problems, last_frame


def _wait_for_window(app: ShippedApp):
    deadline = monotonic() + WINDOW_TIMEOUT
    while True:
        pids = running_pids(app.command, app.flatpak_id)
        window, pids, problems, last_frame = window_poll(app, pids, _apps_of(pids, app))
        if window is not None:
            return window, pids
        if monotonic() >= deadline:
            break
        sleep(POLL)
    detail = f"\n{describe_subtree(last_frame, max_lines=80)}" if last_frame is not None else ""
    raise AssertionError(
        f"{app.label} did not show its window within {WINDOW_TIMEOUT:.0f}s: {problems}{detail}"
    )


def close_windows_js(pids: set[int], wm_classes: tuple[str, ...] = ()) -> str:
    """Shell JS that asks these processes' windows to close, and lists them.

    ``wm_classes`` lets a Flatpak app close by window class when its AT-SPI
    process id is a sandbox id that does not match the host process id.
    """
    return (
        "(() => { const pids = " + json.dumps(sorted(pids))
        + "; const names = " + json.dumps(sorted(wm_classes)) + "; const out = []; "
        "global.get_window_actors().forEach(a => { try { const w = a.meta_window; "
        "const wc = (w.get_wm_class() || '').toLowerCase(); "
        "if (pids.includes(w.get_pid()) || names.some(n => wc.includes(n))) { "
        "out.push(`${w.get_title()} pid=${w.get_pid()}`); "
        "w.delete(global.get_current_time()); } } catch (e) { out.push(`error ${e}`); } }); "
        "return out.join(' ;; '); })()"
    )


def _wait_until_gone(app: ShippedApp, pids: set[int]) -> None:
    deadline = monotonic() + CLOSE_TIMEOUT
    while True:
        windows = [_name(f) for a in _apps_of(pids, app) for f in _frames(a)]
        left = running_pids(app.command, app.flatpak_id)
        if not windows and not left:
            return
        if monotonic() >= deadline:
            raise AssertionError(
                f"{app.label} is not gone {CLOSE_TIMEOUT:.0f}s after its window was asked to close: "
                f"windows still showing {windows}, processes still running {sorted(left)}"
            )
        sleep(POLL)


@step('the "{label}" app that the image ships opens its window and closes')
def shipped_app_opens_and_closes(context, label: str) -> None:
    app = SHIPPED_APPS.get(label)
    assert app is not None, f"Unknown app {label!r}; known: {sorted(SHIPPED_APPS)}"
    if tree is None:
        try:
            context.scenario.skip("AT-SPI unavailable: dogtail not imported in this environment")
        except Exception:  # noqa: BLE001
            pass
        return
    _assert_shipped(app)
    if running_pids(app.command, app.flatpak_id):
        # A copy left by an earlier scenario or a retry would answer the launch
        # with its own window and state.
        _stop_app(app)
    context.last_launch_target = launch_background(launch_targets(app))
    try:
        window, pids = _wait_for_window(app)
        context.last_launched_app_window = window
        wm_classes = app.app_names if app.flatpak_id else ()
        print(
            f"{app.label}: close request -> "
            f"{_shell_eval(close_windows_js(pids, wm_classes)).strip()}",
            flush=True,
        )
        _wait_until_gone(app, pids)
    finally:
        if running_pids(app.command, app.flatpak_id):
            _stop_app(app)

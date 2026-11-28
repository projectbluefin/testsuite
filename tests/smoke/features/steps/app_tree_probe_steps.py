"""Throwaway read-only probe step (spike/tree-probe, never merged).

For each listed desktop application the image ships, launch it the way the
suite's passing scenarios do, find its window the way they do, write its
accessibility tree to app-trees.txt in the results directory, then close it
and confirm it is gone before the next one. The file is printed to the job log
between BEGIN/END marker lines.

What the first run (46189344037 Dakota, 46189346862 Utah) showed, and what
changed:

- "EMPTY subtree" on every window, and every window "found" only at the 20 s
  deadline: the populated check read ``frame.childCount``, which dogtail
  2.0.3 does not have, so it was always 0 and the loop never stopped early.
  The trees dumped at the deadline were in fact populated. The check is now
  the chairlift suite's ``_window`` rule: a showing frame with a descendant
  in a content role.
- ``states=[?(AttributeError)]`` on every line: dogtail 2.0.3 has no
  ``getState()``. States are now read from ``Node.state_set``.
- On Dakota, Disks, Disk Usage Analyzer, Ghostty and Tour (D-Bus-activatable
  desktop files, launched with ``gio launch``) were activated but mapped no
  window: neither AT-SPI nor the Shell's window list had one. That is the
  case gnome_apps_steps.FILES_LAUNCH_TARGETS already works around for
  Nautilus. Launches now use the suite's own targets where it has them, and
  otherwise the Exec command first and the desktop file second, as those
  targets do.

Lookup: one ``tree.root.applications()`` snapshot per poll (dogtail runs in
the runner container and reaches the VM's accessibility bus through
AT_SPI_BUS_ADDRESS and the mounted /run/user/<uid>), matched with the rule of
gnome_apps_steps._matching_apps against the suite's own names for that app.
When no name matches, the application that is new on the bus since the
launch is taken, and every new application is listed.

Nothing inside an application is activated and nothing is typed. Windows are
closed with a Shell.Eval ``delete()`` (the same polite close request as
Alt+F4), aimed at the launched application's windows only. One application's
failure never stops the loop; the step fails only if the loop itself did not
complete.
"""

import json
import os
import shlex
import time
from time import sleep

from behave import step

try:
    from dogtail import tree
except Exception:  # noqa: BLE001
    tree = None  # type: ignore[assignment]

from steps.steps import _run_host, _shell_eval
from tests.shared.app_support import (
    DESKTOP_DIRS,
    _desktop_path,
    launch_background,
    launch_target_available,
    node_text,
    stop_app_instances,
)
from tests.shared.results_dir import resolve_results_dir

OUTPUT_NAME = "app-trees.txt"
APP_IDS = (
    "org.gnome.DiskUtility",
    "org.gnome.baobab",
    "org.gnome.Papers",
    "com.mitchellh.ghostty",
    "org.gnome.Tour",
    "org.gnome.tweaks",
    "org.gnome.Ptyxis",
    "org.gnome.Nautilus",
    "org.gnome.Settings",
    "io.github.kolunmi.Bazaar",
    "org.mozilla.firefox",
    "org.gnome.Loupe",
    "org.gnome.Showtime",
    "org.gnome.TextEditor",
    "org.gnome.Calculator",
    "io.missioncenter.MissionCenter",
    "com.mattjakeman.ExtensionManager",
)

# Copied from the suite's passing step modules (importing those modules here
# would register their steps a second time). "source" says where from.
SETTINGS_A11Y_ENV = {
    "XDG_CURRENT_DESKTOP": "GNOME",
    "GNOME_ACCESSIBILITY": "1",
    "AT_SPI_BUS_ADDRESS": os.environ.get(
        "AT_SPI_BUS_ADDRESS", f"unix:path=/run/user/{os.getuid()}/at-spi/bus"
    ),
}
FIREFOX_A11Y_ENV = {
    "GNOME_ACCESSIBILITY": "1",
    "ACCESSIBILITY_ENABLED": "1",
    "GTK_A11Y": "atk-bridge",
    "ATSPI_DISABLE_P2P": "1",
}
SUITE_APPS = {
    "org.gnome.Nautilus": {
        "source": "gnome_apps_steps FILES_APP_NAMES / FILES_LAUNCH_TARGETS",
        "names": ("org.gnome.Nautilus", "Files", "nautilus"),
        "targets": (("command", "nautilus"), ("desktop", "org.gnome.Nautilus.desktop")),
    },
    "org.gnome.Settings": {
        "source": "gnome_settings_steps SETTINGS_APP_NAMES / SETTINGS_LAUNCH_TARGETS / SETTINGS_A11Y_ENV",
        "names": ("gnome-control-center", "Settings"),
        "targets": (("command", "gnome-control-center"), ("desktop", "org.gnome.Settings.desktop")),
        "env": SETTINGS_A11Y_ENV,
        # "Launch Settings via command" stops a running instance first: one that
        # started before toolkit-accessibility was set never registers.
        "stop_first": "pkill -TERM -x gnome-control-c 2>/dev/null; sleep 0.5; true",
    },
    "org.gnome.Ptyxis": {
        "source": "gnome_apps_steps PTYXIS_APP_NAMES",
        "names": ("ptyxis", "Ptyxis"),
    },
    "org.mozilla.firefox": {
        "source": "firefox_steps FIREFOX_APP_NAMES / FIREFOX_LAUNCH_TARGETS / FIREFOX_A11Y_ENV",
        "names": ("Firefox", "firefox", "Mozilla Firefox"),
        "targets": (
            ("command", "firefox"),
            ("desktop", "firefox.desktop"),
            ("flatpak", "org.mozilla.firefox"),
            ("desktop", "org.mozilla.firefox.desktop"),
        ),
        "env": FIREFOX_A11Y_ENV,
    },
    "org.gnome.Calculator": {
        "source": "gnome_calculator_steps CALCULATOR_APP_NAMES / CALCULATOR_LAUNCH_TARGETS",
        "names": ("gnome-calculator", "Calculator"),
        "targets": (("command", "gnome-calculator"), ("desktop", "org.gnome.Calculator.desktop")),
    },
    "org.gnome.TextEditor": {
        "source": "gnome_text_editor_steps TEXT_EDITOR_APP_NAMES / TEXT_EDITOR_LAUNCH_TARGETS",
        "names": ("gnome-text-editor", "Text Editor"),
        "targets": (
            ("command", "gnome-text-editor"),
            ("desktop", "org.gnome.TextEditor.desktop"),
            ("desktop", "org.gnome.TextEditor.Devel.desktop"),
        ),
    },
    "io.missioncenter.MissionCenter": {
        "source": "gnome_apps_steps MISSION_CENTER_APP_NAMES / MISSION_CENTER_LAUNCH_TARGETS",
        "names": ("Mission Center", "MissionCenter", "io.missioncenter.MissionCenter"),
        "targets": (("desktop", "io.missioncenter.MissionCenter.desktop"), ("flatpak", "io.missioncenter.MissionCenter")),
    },
    "com.mattjakeman.ExtensionManager": {
        "source": "gnome_apps_steps EXTENSION_MANAGER_APP_NAMES / EXTENSION_MANAGER_LAUNCH_TARGETS",
        "names": ("Extension Manager", "ExtensionManager", "com.mattjakeman.ExtensionManager"),
        "targets": (
            ("desktop", "com.mattjakeman.ExtensionManager.desktop"),
            ("flatpak", "com.mattjakeman.ExtensionManager"),
        ),
    },
    "io.github.kolunmi.Bazaar": {
        "source": "docs/skills/test-authoring/gnome/SKILL.md (GTK4 publishes the prgname 'bazaar')",
        "names": ("bazaar",),
    },
}
GUEST_DIRS = (
    "/usr/share/applications",
    "/var/lib/flatpak/exports/share/applications",
    "$HOME/.local/share/flatpak/exports/share/applications",
)

WINDOW_WAIT = 30.0
SETTLE_MAX = 6.0
SETTLE_POLL = 1.0
COUNT_CAP = 3000
CONTENT_SCAN_CAP = 600
CLOSE_WAIT = 10.0
GONE_WAIT = 15.0
POLL = 0.5
MAX_DEPTH = 60
MAX_LINES = 4000
WALK_BUDGET = 120.0

# gnome_apps_steps.FRAME_ROLES; dialogs and windows are listed but never preferred.
FRAME_ROLES = {"frame", "filler"}
OTHER_WINDOW_ROLES = {"window", "dialog"}
# chairlift steps.CONTENT_ROLES plus the roles the smoke steps read in
# terminals, browsers and editors.
CONTENT_ROLES = {
    "list", "list box", "list item", "push button", "button", "label", "toggle button",
    "entry", "text", "terminal", "page tab", "page tab list", "combo box", "tool bar",
    "menu item", "check box", "radio button", "table cell", "tree table", "heading",
    "document frame", "document web", "image", "slider", "switch", "scroll pane",
}
# Never pkill these, whatever the AT-SPI pid resolves to.
NEVER_KILL = {
    "gnome-shell", "xdg-dbus-proxy", "bwrap", "dbus-daemon", "dbus-broker", "dbus-broker-lau",
    "at-spi-bus-laun", "at-spi2-registr", "systemd", "flatpak", "flatpak-session", "flatpak-portal",
    "python", "python3", "gjs", "gjs-console", "bash", "sh", "gio", "Xwayland", "gnome-session-b",
    "pipewire", "wireplumber", "sshd", "podman", "conmon",
}

STATE_NAMES = (
    "showing", "visible", "sensitive", "enabled", "focusable", "focused",
    "checkable", "checked", "indeterminate", "selectable", "selected",
    "editable", "read-only", "expandable", "expanded", "pressed", "active", "modal",
)
TEXT_ROLES = {"text", "entry", "password text", "terminal", "spin button", "document text", "paragraph"}
VALUE_ROLES = {"slider", "spin button", "progress bar", "scroll bar", "level bar"}


# --- Generic AT-SPI line dump (same format as the chairlift tree probe) -------


def _safe(fn, default=None):
    try:
        return fn()
    except Exception:  # noqa: BLE001 - the tree changes while it is read
        return default


def _name(node) -> str:
    return (_safe(lambda: node.name, "") or "").strip()


def _role(node) -> str:
    return _safe(lambda: node.roleName, "?") or "?"


def _state_names(node):
    """State nicks from dogtail 2.x ``state_set`` (it has no ``getState()``), or None."""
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
    role = _role(node)
    name = _name(node)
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


# --- Guest helpers ------------------------------------------------------------


def _guest(cmd: str, timeout: int = 30) -> str:
    """Run a read-only command on the guest; output and rc as one string, never raises."""
    try:
        out, rc, err = _run_host(cmd, timeout=timeout)
    except Exception as exc:  # noqa: BLE001
        return f"(command failed: {type(exc).__name__}: {exc})"
    text = (out or "").rstrip()
    if rc != 0 and (err or "").strip():
        text += f"\n(rc={rc}; stderr: {err.strip()[-400:]})"
    return text


def _guest_check(desktop: str, app_id: str) -> str:
    q = shlex.quote(desktop)
    dirs = " ".join(f'"{d}"' for d in GUEST_DIRS)
    return _guest(
        f'for d in {dirs}; do if [ -f "$d"/{q} ]; then echo "found $d/{desktop}"; '
        f'else echo "absent $d/{desktop}"; fi; done; '
        f"flatpak info --show-ref {shlex.quote(app_id)} 2>/dev/null || echo 'flatpak info: not installed'"
    )


def _desktop_keys(path: str) -> dict[str, str]:
    out = _guest(
        f"sed -n '/^\\[Desktop Entry\\]/,/^\\[/p' {shlex.quote(path)} "
        "| grep -E '^(Name|Exec|TryExec|StartupWMClass|DBusActivatable|X-Flatpak)='"
    )
    keys: dict[str, str] = {}
    for line in out.splitlines():
        key, sep, value = line.partition("=")
        if sep and key not in keys:
            keys[key] = value.strip()
    return keys


def _exec_command(exec_line: str) -> str:
    """The program an Exec= line runs: the --command= of a flatpak run, else argv[0]'s basename."""
    try:
        argv = shlex.split(exec_line)
    except ValueError:
        argv = exec_line.split()
    for arg in argv:
        if arg.startswith("--command="):
            return arg.split("=", 1)[1]
    return os.path.basename(argv[0]) if argv else ""


def _pid_info(pid) -> tuple[str, str]:
    if not isinstance(pid, int) or pid <= 0:
        return "", ""
    out = _guest(f"cat /proc/{pid}/comm 2>/dev/null; echo '---'; tr '\\0' ' ' < /proc/{pid}/cmdline 2>/dev/null")
    comm, _, cmdline = out.partition("---")
    return comm.strip(), cmdline.strip()


def _pgrep(name: str) -> list[str]:
    if not name:
        return []
    out = _guest(f"pgrep -x {shlex.quote(name[:15])} 2>/dev/null || true")
    return [p for p in out.split() if p.isdigit()]


def _flatpak_running(app_id: str) -> bool:
    out = _guest("flatpak ps --columns=application 2>/dev/null || true")
    return app_id in out.split()


def bus_diagnostics() -> list[str]:
    """How this container reaches the VM's accessibility bus, and what the VM's session says."""
    env_address = os.environ.get("AT_SPI_BUS_ADDRESS", "")
    guest_address = _guest(
        "source /tmp/session.env 2>/dev/null; gdbus call --session --dest org.a11y.Bus "
        "--object-path /org/a11y/bus --method org.a11y.Bus.GetAddress 2>&1"
    ).replace("\n", " ")
    same = bool(env_address) and env_address.split(",")[0] in guest_address
    user_env = _guest(
        "systemctl --user show-environment 2>/dev/null "
        "| grep -E '^(WAYLAND_DISPLAY|DISPLAY|XDG_SESSION_TYPE|GNOME_ACCESSIBILITY|AT_SPI_BUS_ADDRESS)=' "
        "| tr '\\n' ' '"
    )
    return [
        f"container AT_SPI_BUS_ADDRESS={env_address or '(unset)'}; DBUS_SESSION_BUS_ADDRESS="
        f"{os.environ.get('DBUS_SESSION_BUS_ADDRESS', '(unset)')}; XDG_RUNTIME_DIR={os.environ.get('XDG_RUNTIME_DIR', '(unset)')}",
        f"VM org.a11y.Bus.GetAddress: {guest_address or '(no answer)'} (same socket as the container's: {same})",
        f"VM user manager environment (what D-Bus-activated apps inherit): {user_env.strip() or '(none of the display/a11y keys)'}",
    ]


# --- AT-SPI lookup (gnome_apps_steps._matching_apps / _wait_for_window) -------


def _apps() -> list:
    return list(tree.root.applications())


def _app_key(app) -> tuple[str, int]:
    return _name(app), _safe(app.get_process_id, -1)


def _matches(app, app_names: tuple[str, ...]) -> bool:
    """gnome_apps_steps._matching_apps: exact name, or any listed name inside the app's name."""
    name = _safe(lambda: app.name, None) or _safe(app.get_name, None)
    if not isinstance(name, str):
        return False
    clean = name.strip("'\" ")
    return clean in app_names or any(a.lower() in clean.lower() for a in app_names if a)


def _windows(app) -> list:
    """Showing top-level windows, frame/filler first (gnome_apps_steps FRAME_ROLES), then dialogs."""
    children = _safe(lambda: list(app.children), []) or []
    showing = [c for c in children if _safe(lambda: c.showing, False)]
    frames = [c for c in showing if _role(c) in FRAME_ROLES]
    others = [c for c in showing if _role(c) in OTHER_WINDOW_ROLES]
    if not frames and not others:
        # gnome_apps_steps searches the whole application for a showing frame.
        frames = _safe(lambda: app.findChildren(lambda n: n.roleName in FRAME_ROLES and n.showing), []) or []
    return frames + others


def _has_content(frame) -> bool:
    """A descendant in a content role (chairlift steps._window; skill: prove the subtree is populated)."""
    queue = list(_safe(lambda: list(frame.children), []) or [])
    scanned = 0
    while queue and scanned < CONTENT_SCAN_CAP:
        node = queue.pop(0)
        scanned += 1
        if _role(node) in CONTENT_ROLES:
            return True
        queue.extend(_safe(lambda: list(node.children), []) or [])
    return False


def _count(node, cap: int = COUNT_CAP) -> int:
    queue, seen = [node], 0
    while queue and seen < cap:
        current = queue.pop()
        seen += 1
        queue.extend(_safe(lambda: list(current.children), []) or [])
    return seen


def find_window(baseline: set, app_names: tuple[str, ...], accept_empty: bool):
    """(app, window, how) for the launched app, else None.

    First the suite's name match; when no name matches, an application that
    is new on the bus since the launch.
    """
    apps = _apps()
    for label, candidates in (
        ("name match", [a for a in apps if _matches(a, app_names)]),
        ("new on the bus since launch", [a for a in apps if _app_key(a) not in baseline]),
    ):
        fallback = None
        for app in candidates:
            for window in _windows(app):
                if _has_content(window):
                    return app, window, label
                if fallback is None:
                    fallback = (app, window, f"{label}, window has no content-role descendant")
        if fallback is not None:
            # A name-matched window that is still filling in: wait for it rather
            # than take some other new application.
            return fallback if accept_empty else None
    return None


def _new_apps(baseline: set) -> list[str]:
    out = []
    for app in _safe(_apps, []) or []:
        if _app_key(app) not in baseline:
            out.append(f"{_name(app)!r} pid {_safe(app.get_process_id, -1)} windows "
                       f"{[(_role(w), _name(w)) for w in _windows(app)]}")
    return out


def _visible_for(app_names: tuple[str, ...], pids: set[int]) -> list[str]:
    left = []
    for app in _safe(_apps, []) or []:
        if _matches(app, app_names) or _safe(app.get_process_id, -1) in pids:
            for window in _windows(app):
                left.append(f"{_name(app)!r}: [{_role(window)}] {_name(window)!r}")
    return left


def _close_windows(pids: set[int], wm_names: set[str]) -> str:
    """Shell.Eval: delete() (a polite close, as Alt+F4) the windows of this app only."""
    js = (
        "(() => { const pids = " + json.dumps(sorted(p for p in pids if p > 0)) + "; "
        "const names = " + json.dumps(sorted(wm_names)) + "; const out = []; "
        "global.get_window_actors().forEach(a => { try { const w = a.meta_window; "
        "const wc = (w.get_wm_class() || '').toLowerCase(); "
        "const gid = ((w.get_gtk_application_id && w.get_gtk_application_id()) || '').toLowerCase(); "
        "const sid = ((w.get_sandboxed_app_id && w.get_sandboxed_app_id()) || '').toLowerCase(); "
        "const pid = w.get_pid ? w.get_pid() : -1; "
        "if (pids.includes(pid) || names.includes(wc) || names.includes(gid) || names.includes(sid)) { "
        "out.push(`title=${w.get_title()} wm_class=${wc} gtk_app_id=${gid} sandboxed_app_id=${sid} pid=${pid}`); "
        "w.delete(global.get_current_time()); } } catch (e) { out.push(`error ${e}`); } }); "
        "return out.join(' ;; '); })()"
    )
    try:
        return _shell_eval(js).strip()
    except Exception as exc:  # noqa: BLE001
        return f"(Shell.Eval failed: {type(exc).__name__}: {exc})"


def _wait(timeout: float, done) -> bool:
    deadline = time.monotonic() + timeout
    while True:
        if _safe(done, False):
            return True
        if time.monotonic() >= deadline:
            return False
        sleep(POLL)


def _lookup_plan(app_id: str, keys: dict[str, str], command: str, is_flatpak: bool, desktop: str):
    """(names, targets, env, stop_first, where the plan comes from)."""
    suite = SUITE_APPS.get(app_id, {})
    seg = app_id.rsplit(".", 1)[-1]
    derived = tuple(dict.fromkeys(
        n for n in (app_id, seg if len(seg) >= 4 else "", command, keys.get("StartupWMClass", "")) if n
    ))
    names = tuple(dict.fromkeys((*suite.get("names", ()), *derived)))
    if "targets" in suite:
        targets = suite["targets"]
    elif command and not is_flatpak:
        # Command first, desktop file second: the order of FILES_LAUNCH_TARGETS,
        # SETTINGS_LAUNCH_TARGETS, CALCULATOR_LAUNCH_TARGETS and TEXT_EDITOR_LAUNCH_TARGETS.
        targets = (("command", command), ("desktop", desktop))
    else:
        targets = (("desktop", desktop),)
    source = suite.get("source", "not driven by the suite: names from the desktop entry")
    return names, targets, suite.get("env"), suite.get("stop_first"), source


def probe_app(app_id: str) -> list[str]:
    desktop = f"{app_id}.desktop"
    rec = [f"\n===== {app_id} ====="]
    installed = launch_target_available((("desktop", desktop),))
    path = _desktop_path(desktop) if installed else None
    rec.append(f"suite probe (launch_target_available, dirs {list(DESKTOP_DIRS)}): "
               f"{'installed at ' + str(path) if installed else 'not found'}")
    rec.append("guest check with the guest's own $HOME:")
    rec.extend(f"  {line}" for line in _guest_check(desktop, app_id).splitlines())
    if not installed:
        rec.append("RESULT: not installed")
        return rec

    keys = _desktop_keys(path)
    rec.append(f"desktop entry keys: {keys}")
    command = _exec_command(keys.get("Exec", ""))
    is_flatpak = "/flatpak/exports/" in str(path)
    names, targets, env, stop_first, source = _lookup_plan(app_id, keys, command, is_flatpak, desktop)
    wm_names = {n.casefold() for n in (app_id, command, keys.get("StartupWMClass", "")) if n}
    rec.append(f"lookup names ({source}): {list(names)}")
    if stop_first:
        rec.append(f"before launch, as the suite's own launch step does: {stop_first!r} -> "
                   f"{_guest(stop_first) or 'ok'}")
    running_before = _pgrep(command) if command and not is_flatpak else []
    if is_flatpak:
        running_before = ["flatpak"] if _flatpak_running(app_id) else []
    rec.append(f"exec command {command!r}; flatpak={is_flatpak}; already running before launch: {running_before or 'no'}")

    baseline = {_app_key(a) for a in _apps()}
    since = (_guest("date +%s").strip().splitlines() or ["0"])[-1]
    since = since if since.isdigit() else "0"
    try:
        target = launch_background(targets, env=env)
    except Exception as exc:  # noqa: BLE001
        rec.append(f"RESULT: launch failed: {type(exc).__name__}: {exc}")
        return rec
    launched = time.monotonic()
    rec.append(f"launched with launch_background({targets}, env={sorted(env) if env else None}) -> {target}")

    found = None
    deadline = launched + WINDOW_WAIT
    while time.monotonic() < deadline:
        found = _safe(lambda: find_window(baseline, names, accept_empty=False))
        if found:
            break
        sleep(POLL)
    if not found:
        found = _safe(lambda: find_window(baseline, names, accept_empty=True))
    waited = time.monotonic() - launched
    rec.append(f"new on the accessibility bus since launch: {_new_apps(baseline) or 'none'}")
    pids: set[int] = set()
    if found:
        app, window, how = found
        counts = [_count(app)]
        settle_end = time.monotonic() + SETTLE_MAX
        while time.monotonic() < settle_end:
            sleep(SETTLE_POLL)
            counts.append(_count(app))
            if counts[-1] == counts[-2]:
                break
        pid = _safe(app.get_process_id, -1)
        pids.add(pid)
        comm, cmdline = _pid_info(pid)
        rec.append(f"RESULT: launched and dumped (window after {waited:.1f}s, matched by {how})")
        rec.append(f"AT-SPI application name: {_name(app)!r}; pid {pid}; process comm {comm!r}; cmdline {cmdline!r}")
        rec.append(f"window: name {_name(window)!r} role {_role(window)!r} states [{_states(window)}]; "
                   f"all showing top-level windows: {[(_name(w), _role(w)) for w in _windows(app)]}; "
                   f"node counts while settling: {counts}")
        if is_flatpak:
            rec.append("flatpak ps: " + _guest(
                f"flatpak ps --columns=instance,pid,child-pid,application 2>/dev/null | grep -F {shlex.quote(app_id)} || true"
            ).replace("\n", " | "))
        lines = dump_lines(app)
        rec.append(f"----- tree of {_name(app)!r} ({len(lines)} lines) -----")
        rec.extend(lines)
    else:
        rec.append(f"RESULT: launched but no window within {WINDOW_WAIT:.0f}s (no name match, nothing new on the bus "
                   "with a showing window)")
        for app in _safe(_apps, []) or []:
            if _app_key(app) not in baseline or _matches(app, names):
                pid = _safe(app.get_process_id, -1)
                pids.add(pid)
                children = [(_role(c), _name(c), _safe(lambda: c.showing, None)) for c in _safe(lambda: list(app.children), []) or []]
                rec.append(f"  on the bus: {_name(app)!r} pid {pid} {_pid_info(pid)} children {children[:10]}")
        rec.append("  user journal since launch (last 25 lines):")
        rec.extend("    " + line for line in _guest(
            f"journalctl --user --no-pager -o cat --since @{since} 2>/dev/null | tail -n 25"
        ).splitlines())

    # Close, then confirm gone.
    for p in _pgrep(command) if command and not is_flatpak else []:
        pids.add(int(p))
    rec.append(f"close: Shell.Eval delete() -> {_close_windows(pids, wm_names)}")
    if app_id == "org.gnome.Nautilus":
        rec.append("close: nautilus --quit -> " + (_guest("source /tmp/session.env 2>/dev/null; nautilus --quit 2>&1 || true") or "ok"))
    closed = _wait(CLOSE_WAIT, lambda: not _visible_for(names, pids))
    rec.append(f"close: windows gone within {CLOSE_WAIT:.0f}s of the close request: {closed}")
    # Stop what this launch left running (a background service, or a window
    # that ignored the close request). A process that was already running
    # before the launch is left as it was found.
    comm_ok = bool(command) and command[:15] not in NEVER_KILL
    if not running_before:
        if is_flatpak and _flatpak_running(app_id):
            rec.append("close: flatpak kill -> " + (_guest(f"flatpak kill {shlex.quote(app_id)} 2>&1 || true") or "ok"))
        elif not is_flatpak and comm_ok and _pgrep(command):
            stop_app_instances(command)
            rec.append(f"close: stop_app_instances({command!r}) (pkill -TERM, then -KILL)")
    gone = _wait(GONE_WAIT, lambda: not _visible_for(names, pids))
    left_windows = _visible_for(names, pids)
    left_process = (["flatpak instance"] if is_flatpak and _flatpak_running(app_id) else
                    (_pgrep(command) if command and not is_flatpak else []))
    rec.append(f"gone: windows={'none' if gone else left_windows}; process still running: "
               f"{left_process or 'no'}{' (was running before launch, left as found)' if running_before else ''}")
    return rec


@step("the app tree probe records the accessibility tree of each default application")
def app_tree_probe(context) -> None:
    results = resolve_results_dir(context)
    os.makedirs(results, exist_ok=True)
    path = os.path.join(results, OUTPUT_NAME)
    header = [
        "# app tree probe (spike/tree-probe, not for merge)",
        f"# image={os.environ.get('BASE_IMAGE') or os.environ.get('IMAGE') or 'unknown'} "
        f"composed_image={os.environ.get('IMAGE', '')}",
        "# line format: depth [role] name='...' desc='...' text='...' value=... states=[...] actions=[...]",
    ]
    diagnostics = [
        "lookup: one tree.root.applications() snapshot per poll, matched with the rule of "
        "gnome_apps_steps._matching_apps (exact name, or a listed name inside the app's name) against the "
        "suite's own names for the app (see each app's 'lookup names'); when no name matches, the application "
        "new on the bus since the launch",
        "window: a showing top-level frame/filler (gnome_apps_steps.FRAME_ROLES) with a descendant in a content "
        f"role (chairlift steps._window rule), polled every {POLL}s for {WINDOW_WAIT:.0f}s; then the tree settles "
        "(node count read until two agree) before the dump; states from dogtail Node.state_set",
        "launch: the suite's own launch targets and environment where it has them (Files, Settings, Firefox, "
        "Calculator, Text Editor, Mission Center, Extension Manager); otherwise the Exec command first and the "
        "desktop file second, the order those targets use",
    ]
    summary: list[str] = []
    body: list[str] = []
    completed = False

    def write() -> str:
        text = "\n".join(
            header
            + ["# diagnostics:"] + [f"#   {line}" for line in diagnostics]
            + ["# summary:"] + [f"#   {s}" for s in summary]
            + body
        ) + "\n"
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text)
        return text

    try:
        if tree is None:
            summary.append("AT-SPI unavailable: dogtail is not importable here")
        else:
            diagnostics.extend(_safe(bus_diagnostics, ["bus diagnostics failed"]))
            diagnostics.append(f"applications on the bus before the first launch: "
                               f"{sorted({_name(a) for a in _safe(_apps, []) or []})}")
            for app_id in APP_IDS:
                try:
                    rec = probe_app(app_id)
                except Exception as exc:  # noqa: BLE001 - one app never stops the loop
                    rec = [f"\n===== {app_id} =====", f"RESULT: probe error: {type(exc).__name__}: {exc}"]
                result = next((line for line in rec if line.startswith("RESULT:")), "RESULT: ?")
                gone = next((line for line in rec if line.startswith("gone:")), "")
                summary.append(f"{app_id}: {result[8:]}{' | ' + gone if gone else ''}")
                body.extend(rec)
                write()  # partial results survive a killed job
                print(f"[app-tree-probe] {app_id}: {result[8:]}", flush=True)
        completed = True
    finally:
        text = write()
        print(f"===== BEGIN {OUTPUT_NAME} =====", flush=True)
        print(text, flush=True)
        print(f"===== END {OUTPUT_NAME} =====", flush=True)
    assert completed and tree is not None, f"app tree probe did not complete: {summary}"

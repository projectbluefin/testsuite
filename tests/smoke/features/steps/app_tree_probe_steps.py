"""Throwaway read-only probe step (spike/tree-probe, never merged).

For each listed desktop application the image ships, launch it with the
suite's launch helper, poll for its window on the accessibility bus, write its
accessibility tree to app-trees.txt in the results directory, then close it
and confirm it is gone before the next one. The file is printed to the job log
between BEGIN/END marker lines.

Nothing inside an application is activated and nothing is typed. Windows are
closed with a Shell.Eval ``delete()`` (the same polite close request as
Alt+F4, which the app scenarios also send through Shell.Eval), aimed at the
launched application's windows only, rather than with the app scenarios'
``window.click()``, which clicks the middle of the window. One application's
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
# gnome_apps_steps.FILES_LAUNCH_TARGETS: Dakota's Nautilus D-Bus-activates
# from `gio launch` of its desktop file but never maps a window.
LAUNCH_TARGETS = {
    "org.gnome.Nautilus": (("command", "nautilus"), ("desktop", "org.gnome.Nautilus.desktop")),
}
# firefox_steps.FIREFOX_A11Y_ENV: Firefox builds no AT-SPI tree without these.
LAUNCH_ENV = {
    "org.mozilla.firefox": {
        "GNOME_ACCESSIBILITY": "1",
        "ACCESSIBILITY_ENABLED": "1",
        "GTK_A11Y": "atk-bridge",
        "ATSPI_DISABLE_P2P": "1",
    },
}
GUEST_DIRS = (
    "/usr/share/applications",
    "/var/lib/flatpak/exports/share/applications",
    "$HOME/.local/share/flatpak/exports/share/applications",
)

WINDOW_WAIT = 20.0
CLOSE_WAIT = 10.0
GONE_WAIT = 15.0
POLL = 0.5
MAX_DEPTH = 60
MAX_LINES = 4000
WALK_BUDGET = 120.0

FRAME_ROLES = {"frame", "filler", "window", "dialog"}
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


# --- AT-SPI helpers -----------------------------------------------------------


def _apps() -> list:
    return list(tree.root.applications())


def _app_key(app) -> tuple[str, int]:
    return _name(app), _safe(app.get_process_id, -1)


def _frames(app) -> list:
    return [c for c in _safe(lambda: list(app.children), []) if _role(c) in FRAME_ROLES and _safe(lambda: c.showing, False)]


def _populated(frame) -> bool:
    return bool(_safe(lambda: frame.childCount, 0))


def _matches(app, names: set[str], seg: str) -> bool:
    name = _name(app).strip("'\" ").casefold()
    return bool(name) and (name in names or (len(seg) >= 4 and seg in name))


def find_window(baseline: set, names: set[str], seg: str):
    """(app, frame, how) for the launched app's best showing window, else None."""
    best = None
    best_rank = 99
    for app in _apps():
        matched = _matches(app, names, seg)
        new = _app_key(app) not in baseline
        if not (matched or new):
            continue
        for frame in _frames(app):
            rank = (0 if matched else 1) + (0 if _populated(frame) else 2)
            if rank < best_rank:
                how = ("name match" if matched else "new on the bus") + ("" if _populated(frame) else ", EMPTY subtree")
                best, best_rank = (app, frame, how), rank
    return best


def _visible_for(names: set[str], seg: str, pids: set[int]) -> list[str]:
    left = []
    for app in _safe(_apps, []):
        if _matches(app, names, seg) or _safe(app.get_process_id, -1) in pids:
            for frame in _frames(app):
                left.append(f"{_name(app)!r}: [{_role(frame)}] {_name(frame)!r}")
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


def probe_app(app_id: str, baseline_before: set) -> list[str]:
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
    seg = app_id.rsplit(".", 1)[-1].casefold()
    names = {n.casefold() for n in (app_id, seg, keys.get("Name", ""), command, keys.get("StartupWMClass", "")) if n}
    wm_names = {n.casefold() for n in (app_id, command, keys.get("StartupWMClass", "")) if n}
    is_flatpak = "/flatpak/exports/" in str(path)
    running_before = _pgrep(command) if command and not is_flatpak else []
    if is_flatpak:
        running_before = ["flatpak"] if _flatpak_running(app_id) else []
    rec.append(f"exec command {command!r}; flatpak={is_flatpak}; already running before launch: {running_before or 'no'}")

    baseline = set(baseline_before)
    since = (_guest("date +%s").strip().splitlines() or ["0"])[-1]
    since = since if since.isdigit() else "0"
    targets = LAUNCH_TARGETS.get(app_id, (("desktop", desktop),))
    env = LAUNCH_ENV.get(app_id)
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
        found = _safe(lambda: find_window(baseline, names, seg))
        if found and "EMPTY" not in found[2]:
            break
        sleep(POLL)
    pids: set[int] = set()
    if found:
        app, frame, how = found
        pid = _safe(app.get_process_id, -1)
        pids.add(pid)
        comm, cmdline = _pid_info(pid)
        rec.append(f"RESULT: launched and dumped (window after {time.monotonic() - launched:.1f}s, matched by {how})")
        rec.append(f"AT-SPI application name: {_name(app)!r}; pid {pid}; process comm {comm!r}; cmdline {cmdline!r}")
        rec.append(f"window: name {_name(frame)!r} role {_role(frame)!r}; all showing top-level windows: "
                   f"{[(_name(f), _role(f)) for f in _frames(app)]}")
        if is_flatpak:
            rec.append("flatpak ps: " + _guest(
                f"flatpak ps --columns=instance,pid,child-pid,application 2>/dev/null | grep -F {shlex.quote(app_id)} || true"
            ).replace("\n", " | "))
        lines = dump_lines(app)
        rec.append(f"----- tree of {_name(app)!r} ({len(lines)} lines) -----")
        rec.extend(lines)
    else:
        rec.append(f"RESULT: launched but no window within {WINDOW_WAIT:.0f}s")
        for app in _safe(_apps, []):
            if _app_key(app) not in baseline or _matches(app, names, seg):
                pid = _safe(app.get_process_id, -1)
                pids.add(pid)
                children = [(_role(c), _name(c), _safe(lambda: c.showing, None)) for c in _safe(lambda: list(app.children), [])]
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
    closed = _wait(CLOSE_WAIT, lambda: not _visible_for(names, seg, pids))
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
    gone = _wait(GONE_WAIT, lambda: not _visible_for(names, seg, pids))
    left_windows = _visible_for(names, seg, pids)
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
    summary: list[str] = []
    body: list[str] = []
    completed = False

    def write() -> str:
        text = "\n".join(header + ["# summary:"] + [f"#   {s}" for s in summary] + body) + "\n"
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text)
        return text

    try:
        if tree is None:
            summary.append("AT-SPI unavailable: dogtail is not importable here")
        else:
            for app_id in APP_IDS:
                try:
                    baseline = {_app_key(a) for a in _apps()}
                    rec = probe_app(app_id, baseline)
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

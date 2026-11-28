"""Throwaway preview-mode probe (spike/chairlift-scenarios, never merged).

Answers what the recorded tree could not show, for the scenario drafts:

1. The window's own actions (About, Activity, Keyboard Shortcuts,
   Preferences): what each one opens, where it sits in the AT-SPI tree
   (in the window or a frame of its own) and which buttons it has.
   Control Center is restarted in preview mode after each, so nothing has
   to be closed by guesswork.
2. Each preview-mode press the drafts use (Automatic Updates, Get Updates
   Early, Game Mode and its dialog, Clean Up, Export): the action journal,
   every message node seen in the 8 s after the press with how long one
   tree read takes (ChairLift's toasts last 3 s), the app's own "[DRY-RUN]"
   log lines in the guest journal, and whether ~/Brewfile exists.
3. The guest readings the drafts compare with: bootc status, the Caskroom,
   formulae installed on request, the Control Center configuration's help
   links, the collection files.

Everything goes to chairlift-preview-probe.txt in the results and to the
job log between BEGIN/END lines. Every press checks for --dry-run first.
Nothing is typed. A part that fails is recorded, never fatal.
"""

import json
import os
import time
from time import sleep

from behave import step

try:
    from steps import navigation_steps as nav
    from steps import preview_actions_steps as pv
except ImportError:
    from tests.chairlift.features.steps import navigation_steps as nav
    from tests.chairlift.features.steps import preview_actions_steps as pv

base = nav.base

OUTPUT_NAME = "chairlift-preview-probe.txt"
WINDOW_ACTIONS = ("win.show-about", "win.show-activity", "win.show-shortcuts", "win.show-preferences")
WATCH_SECONDS = 8.0
DUMP_LINES = 400
DIALOG_ROLES = {"dialog", "alert", "frame", "window", "file chooser"}


def _safe(fn, default=None):
    try:
        return fn()
    except Exception:  # noqa: BLE001 - the tree changes while it is read
        return default


def node_line(node, depth: int) -> str:
    role = _safe(lambda: node.roleName, "?")
    name = (_safe(lambda: node.name, "") or "").strip()
    desc = (_safe(lambda: node.description, "") or "").strip()
    states = ",".join(sorted(nav.state_names(node) & {"showing", "sensitive", "checked", "selected", "modal", "active"}))
    actions = nav.action_names(node)
    return (f"{depth:02d} {'  ' * depth}[{role}] name={name!r}" + (f" desc={desc!r}" if desc else "")
            + f" states=[{states}]" + (f" actions=[{','.join(actions)}]" if actions else ""))


def dump_lines(root, max_lines: int = DUMP_LINES) -> list[str]:
    lines: list[str] = []

    def visit(node, depth: int) -> None:
        if len(lines) >= max_lines:
            return
        lines.append(node_line(node, depth))
        for child in _safe(lambda: list(node.children or []), []):
            visit(child, depth + 1)

    _safe(lambda: visit(root, 0))
    if len(lines) >= max_lines:
        lines.append(f"(stopped at {max_lines} lines)")
    return lines


def named_showing(root) -> list[tuple[str, str]]:
    return [(n.roleName, base._name(n)) for n in _safe(lambda: root.findChildren(lambda n: bool(base._name(n))), [])
            if _safe(lambda: n.showing, False)]


def watch_messages(seconds: float = WATCH_SECONDS) -> list[str]:
    """Every read of the app for ``seconds``: alerts and their texts, with the read's own duration."""
    seen: list[str] = []
    started = time.monotonic()
    while time.monotonic() - started < seconds:
        read_start = time.monotonic()
        alerts = _safe(lambda: [n for n in base._app().findChildren(lambda n: n.roleName == "alert") if n.showing], [])
        texts = [[base._name(n) for n in _safe(lambda a=a: a.findChildren(lambda n: bool(base._name(n))), [])]
                 for a in alerts]
        seen.append(f"    t={read_start - started:4.1f}s read={time.monotonic() - read_start:.2f}s "
                    f"alerts={[base._name(a) for a in alerts]} texts={texts}")
        sleep(0.05)
    return seen


class Recorder:
    def __init__(self, context):
        self.context = context
        self.lines: list[str] = []
        self.since = ""

    def add(self, *lines: str) -> None:
        self.lines.extend(lines)

    def ssh(self, title: str, command: str, timeout: int = 90) -> str:
        out, rc = _safe(lambda: base.run_ssh(self.context, command, timeout=timeout), ("(ssh raised)", -1))
        self.add(f"\n----- {title} (rc={rc}) $ {command}", out[-6000:])
        return out

    def section(self, title: str, fn) -> None:
        self.add(f"\n===== {title} =====")
        try:
            fn()
        except Exception as exc:  # noqa: BLE001 - recorded, never fatal
            self.add(f"  {title} raised {type(exc).__name__}: {exc}")

    def relaunch(self) -> None:
        out, _ = base.run_ssh(self.context, "date +%s")
        self.since = out.strip() or self.since
        pv.launch_in_preview_mode_with_the_journal(self.context)
        base.control_center_window_is_accessible(self.context)
        pv.assert_preview_mode(self.context)

    def evidence(self, label: str) -> None:
        self.add(f"  journal after {label}: {pv.read_preview_journal(self.context)}")
        if self.since:
            self.ssh(f"app log lines with DRY-RUN since launch ({label})",
                     f'sudo -n journalctl -b --no-pager -o cat _UID="$(id -u)" --since "@{self.since}" 2>&1 '
                     "| grep -F 'DRY-RUN' | tail -20")
            self.ssh(f"app log, any 20 lines since launch ({label})",
                     f'sudo -n journalctl -b --no-pager -o short-monotonic _UID="$(id -u)" --since "@{self.since}" 2>&1 '
                     "| grep -i chairlift | tail -20")


@step("Probe Control Center's window actions and preview presses")
def probe_control_center(context) -> None:
    results = base.resolve_results_dir(context)
    os.makedirs(results, exist_ok=True)
    rec = Recorder(context)
    rec.add("# chairlift preview probe (spike/chairlift-scenarios, not for merge)",
            f"# image={os.environ.get('BASE_IMAGE') or os.environ.get('IMAGE') or 'unknown'}")

    def window_action(action: str) -> None:
        rec.relaunch()
        before = [(c.roleName, base._name(c)) for c in base._app().children]
        window = base._window()
        rec.add(f"  frames before: {before}; window has the action: {action in nav.action_names(window)}")
        result = window.do_action_named(action)
        rec.add(f"  do_action_named({action!r}) returned {result!r}")

        def opened():
            frames = [(c.roleName, base._name(c)) for c in base._app().children]
            dialogs = base._app().findChildren(lambda n: n.roleName in {"dialog", "alert"} and n.showing)
            return frames != before or bool(dialogs)

        started = time.monotonic()
        try:
            base._poll(f"something opened by {action}", 10, opened)
            rec.add(f"  something opened after {time.monotonic() - started:.1f}s")
        except AssertionError as error:
            rec.add(f"  {error}")
        after = [(c.roleName, base._name(c)) for c in base._app().children]
        rec.add(f"  frames after: {after}")
        dialogs = _safe(lambda: [n for n in base._app().findChildren(lambda n: n.roleName in {"dialog", "alert"})], [])
        rec.add(f"  dialog/alert nodes: {[(n.roleName, base._name(n), _safe(lambda n=n: n.showing)) for n in dialogs]}")
        rec.add("  named showing nodes:", *(f"    {pair}" for pair in named_showing(base._app())[:200]))
        rec.add("  tree:", *dump_lines(base._app()))

    for action in WINDOW_ACTIONS:
        rec.section(f"window action {action}", lambda action=action: window_action(action))

    def flip(row: str, page: str, confirm: str | None = None) -> None:
        rec.relaunch()
        nav.the_update_check_finishes(context)
        if page != "Updates":
            nav.show_page(page)
        pv.flip_the_switch_in_preview_mode(context, row)
        if confirm:
            _safe(lambda: base._poll(f"dialog button {confirm!r}", 15, lambda: nav._showing_named(
                base._app(), nav.BUTTON_ROLES, confirm)))
            rec.add(f"  frames with the dialog up: {[(c.roleName, base._name(c)) for c in base._app().children]}")
            rec.add("  tree with the dialog up:", *dump_lines(base._app()))
            pv.confirm_in_the_dialog(context, confirm)
        rec.add(f"  messages after {row!r}:", *watch_messages())
        switch = _safe(lambda: base._poll(f"{row!r} switch sensitive again", 30, lambda: (
            lambda found: found if found.sensitive else None)(base._row_switch(base._window(), row))))
        switch = switch or base._row_switch(base._window(), row)
        rec.add(f"  {row!r} switch now checked={bool(switch.checked)} sensitive={bool(switch.sensitive)}; "
                f"was {context.chairlift_preview_switches.get(row)}")
        rec.evidence(row)

    rec.section("flip Automatic Updates", lambda: flip("Automatic Updates", "Updates"))
    rec.section("flip Get Updates Early", lambda: flip("Get Updates Early", "Updates"))
    rec.section("flip Game Mode", lambda: flip("Game Mode", "Features", confirm="Switch to Game Mode"))

    def press(button: str, row: str, page: str) -> None:
        rec.relaunch()
        nav.the_update_check_finishes(context)
        nav.show_page(page)
        rec.ssh("Brewfile before", 'ls -l "$HOME/Brewfile" 2>&1')
        pv.press_the_button_in_the_row(context, button, row)
        rec.add(f"  messages after {button!r}:", *watch_messages())
        rec.ssh("Brewfile after", 'ls -l "$HOME/Brewfile" 2>&1')
        rec.add(f"  row {row!r} now: {[(n.roleName, base._name(n)) for n in nav.row_node(base._window(), row).findChildren(lambda n: bool(base._name(n)))]}")
        rec.evidence(button)

    rec.section("press Clean Up", lambda: press("Clean Up", "Free Up Space", "Maintenance"))
    rec.section("press Export", lambda: press("Export", "Export Package List", "Apps"))

    def readings() -> None:
        out = rec.ssh("bootc status", nav.BOOTC_STATUS)
        status = _safe(lambda: json.loads(out).get("status") or {}, {})
        booted = status.get("booted") or {}
        rec.add(f"  booted image: {(booted.get('image') or {}).get('image')}; version: "
                f"{(booted.get('image') or {}).get('version')}; staged: {status.get('staged') is not None}; "
                f"rollback: {status.get('rollback') is not None}")
        rec.ssh("Caskroom", f"ls -1 {base.BREW_PREFIX}/Caskroom")
        rec.ssh("formulae installed on request",
                f"{base.BREW} info --installed --json=v2 --formula | python3 -c "
                "'import json,sys; d=json.load(sys.stdin); print([f[\"name\"] for f in d[\"formulae\"] "
                "if f[\"installed\"] and f[\"installed\"][0].get(\"installed_on_request\")])'", timeout=120)
        rec.ssh("Control Center configuration", "ls -l /etc/chairlift/config.yml /usr/share/chairlift/config.yml 2>&1; "
                "grep -nE '^[[:space:]]+(website|issues|chat|enabled):|^[a-z_]+:' /usr/share/chairlift/config.yml 2>&1")
        rec.ssh("collection files", "ls -1 /usr/share/ublue-os/homebrew 2>&1")
        rec.ssh("uupd.timer", "systemctl is-enabled uupd.timer; systemctl is-active uupd.timer")

    rec.section("guest readings", readings)

    text = "\n".join(rec.lines) + "\n"
    with open(os.path.join(results, OUTPUT_NAME), "w", encoding="utf-8") as handle:
        handle.write(text)
    print(f"===== BEGIN {OUTPUT_NAME} =====", flush=True)
    print(text, flush=True)
    print(f"===== END {OUTPUT_NAME} =====", flush=True)
    assert len(rec.lines) > 2, "the probe recorded nothing"

"""Steps for copilot_app.feature (projectbluefin/testsuite#1834).

Homebrew runs over SSH as the unprivileged test user. The app menu, the launch
and the windows are read from GNOME Shell itself, which is what the app grid
uses. Nothing signs in.
"""

import json
import os
import shlex
import time

from behave import step

from tests.shared.extension_session import parse_shell_json
from tests.shared.gnome_shell_steps import _shell_eval
from tests.shared.results_dir import resolve_results_dir
from tests.shared.screenshot import take_screenshot
from tests.shared.ssh_steps import run_ssh

CASK = "github-copilot-app"
BREW = "/home/linuxbrew/.linuxbrew/bin/brew"
BREW_ENV = "HOMEBREW_NO_ANALYTICS=1 HOMEBREW_NO_ENV_HINTS=1 NONINTERACTIVE=1"
APPIMAGE = '"$HOME/Applications/GitHub Copilot.AppImage"'
# The kernel command line CI boots with masks brew-setup.service. Running the
# image's own unit under another name unpacks Homebrew exactly as it would.
BREW_SETUP_UNIT = "/usr/lib/systemd/system/brew-setup.service"
BREW_SETUP_COPY = "copilot-brew-setup.service"

INSTALL_TIMEOUT = 900
MENU_TIMEOUT = 60
WINDOW_TIMEOUT = 90
# "Still running a short while later".
SETTLE_SECONDS = 30


def _run(context, cmd: str, what: str, timeout: int = 60) -> str:
    """Run ``cmd`` as the test user; fail with the end of its output."""
    output, rc = run_ssh(context, f"{{ {cmd}; }} 2>&1", timeout=timeout)
    assert rc == 0, f"{what} failed (rc={rc}):\n{output[-4000:]}"
    return output


def _brew(context, args: str, what: str, timeout: int = 60) -> str:
    return _run(context, f"{BREW_ENV} {BREW} {args}", what, timeout)


def _line(output: str, prefix: str) -> str:
    """The first line starting with ``prefix``; Homebrew may warn around it."""
    lines = [line for line in output.splitlines() if line.startswith(prefix)]
    assert lines, f"no line starting {prefix!r} in:\n{output}"
    return lines[0]


def _shell(expression: str):
    return parse_shell_json(_shell_eval(f"({expression})", timeout=30))


def _poll(probe, timeout: float, interval: float = 2):
    """Return the first truthy ``probe()``, or its last value at the deadline."""
    deadline = time.monotonic() + timeout
    while True:
        value = probe()
        if value or time.monotonic() >= deadline:
            return value
        time.sleep(interval)


def _app_info(desktop_id: str):
    """What the app menu knows about ``desktop_id``, or None."""
    return _shell(
        "(() => {"
        " const app = imports.gi.Shell.AppSystem.get_default()"
        f".lookup_app({json.dumps(desktop_id)});"
        " if (!app) return null;"
        " const info = app.get_app_info();"
        " const icon = info.get_icon() ? info.get_icon().to_string() : '';"
        " return {name: app.get_name(), shown: info.should_show(), icon: icon,"
        "  themed: icon !== '' && !icon.startsWith('/')"
        "   && new imports.gi.St.IconTheme().has_icon(icon)};"
        "})()"
    )


def _menu_entries() -> list[dict]:
    """Every visible app menu entry that belongs to the Copilot app."""
    return _shell(
        "imports.gi.Shell.AppSystem.get_default().get_installed()"
        ".filter(i => i.should_show())"
        ".map(i => ({id: i.get_id() || '', name: i.get_name() || ''}))"
        ".filter(a => /copilot|com\\.github\\.githubapp/i.test(a.id + ' ' + a.name))"
    )


def _windows() -> list[dict]:
    return _shell(
        "global.get_window_actors().map(a => a.meta_window)"
        ".filter(w => w.get_window_type() === 0 || w.get_window_type() === 3)"
        ".map(w => { const app = imports.gi.Shell.WindowTracker.get_default().get_window_app(w);"
        " return {seq: w.get_stable_sequence(), pid: w.get_pid(),"
        "  wm_class: w.get_wm_class() || '', title: w.get_title() || '',"
        "  app: app ? app.get_id() : ''}; })"
    )


def is_copilot_window(window: dict, desktop_id: str) -> bool:
    if window["app"] == desktop_id:
        return True
    text = f"{window['app']} {window['wm_class']} {window['title']}".lower()
    return "copilot" in text or window["wm_class"].lower() == "github"


def _diagnostics(context) -> str:
    output, _ = run_ssh(
        context,
        "echo '== FUSE'; ls -l /dev/fuse; command -v fusermount fusermount3; "
        "echo '== processes'; pgrep -af '[G]itHub Copilot|[.]mount_GitHub'; "
        "echo '== crashes'; sudo -n coredumpctl list --no-pager 2>&1 | tail -n 5; "
        "echo '== user journal'; journalctl --user -b --no-pager 2>&1 | "
        "grep -iE 'copilot|githubapp|appimage|fuse|segfault|dumped core' | tail -n 60",
        timeout=60,
    )
    return output


def _record(context, line: str) -> None:
    """Print ``line`` and keep it with the run's artifacts."""
    print(f"COPILOT {line}", flush=True)
    results = resolve_results_dir(context)
    os.makedirs(results, exist_ok=True)
    with open(os.path.join(results, "copilot_versions.txt"), "a", encoding="utf-8") as fh:
        fh.write(line + "\n")


@step("Homebrew is ready for the ordinary test user")
def homebrew_ready(context):
    _, rc = run_ssh(context, f"test -x {BREW}", timeout=30)
    if rc != 0:
        copy = f"/run/systemd/system/{BREW_SETUP_COPY}"
        _run(
            context,
            f"sudo -n cp {BREW_SETUP_UNIT} {copy} && sudo -n systemctl daemon-reload && "
            f"{{ sudo -n systemctl start {BREW_SETUP_COPY} || "
            f"{{ sudo -n journalctl -b -u {BREW_SETUP_COPY} --no-pager -n 30; false; }}; }}",
            "the image's Homebrew setup",
            timeout=300,
        )
    # The image hands Homebrew to uid 1000, the first account of a real
    # install; the test user is uid 1001.
    _run(
        context,
        'sudo -n chown -R "$(id -u):$(id -g)" /home/linuxbrew',
        "handing Homebrew to the test user",
        timeout=300,
    )
    _brew(context, "--version", "brew --version", timeout=120)


@step("I install the Copilot app cask with Homebrew")
def install_cask(context):
    # A retried scenario starts from a clean state.
    run_ssh(context, f"{BREW_ENV} {BREW} uninstall --cask --force {CASK}", timeout=300)
    assert not _menu_entries(), "a Copilot menu entry exists before the install"
    print(_brew(context, f"install --cask {CASK}", "brew install", INSTALL_TIMEOUT), flush=True)
    version = _brew(context, f"list --cask --versions {CASK}", "reading the app version")
    brew_version = _brew(context, "--version", "brew --version", timeout=120)
    _record(context, f"app: {_line(version, CASK + ' ')}")
    _record(context, f"homebrew: {_line(brew_version, 'Homebrew ')}")
    # The cask links each menu entry it wrote from its own staging directory.
    links = _brew(context, "--caskroom", "brew --caskroom").splitlines()[-1]
    entries = _run(
        context,
        f"find {shlex.quote(links)}/{CASK} -name '*.desktop' -type l -printf '%f\\n'",
        "finding the installed menu entry",
    ).splitlines()
    assert entries, "the cask installed no menu entry"
    context.copilot_desktop_ids = entries


@step("The Copilot app is in the app menu with its name and icon")
def in_app_menu(context):
    def shown():
        for desktop_id in context.copilot_desktop_ids:
            info = _app_info(desktop_id)
            if info and info["shown"]:
                return desktop_id, info
        return None

    found = _poll(shown, MENU_TIMEOUT)
    assert found, f"no visible app menu entry for {context.copilot_desktop_ids}"
    context.copilot_desktop_id, info = found
    assert "copilot" in info["name"].lower(), f"unexpected app menu name: {info['name']!r}"
    icon = info["icon"]
    assert icon, "the app menu entry has no icon"
    if icon.startswith("/"):
        _run(context, f"test -s {shlex.quote(icon)}", f"reading the icon file {icon}")
    else:
        assert info["themed"], f"the icon theme has no icon named {icon!r}"
    _record(context, f"menu entry: {info['name']} ({context.copilot_desktop_id}), icon {icon}")


@step("I open the Copilot app from the app menu")
def open_from_menu(context):
    context.copilot_windows_before = {w["seq"] for w in _windows()}
    _shell(
        "(() => { Main.welcomeDialog?.close(); Main.overview.hide();"
        " imports.gi.Shell.AppSystem.get_default()"
        f".lookup_app({json.dumps(context.copilot_desktop_id)}).activate();"
        " return true; })()"
    )


def _new_app_windows(context) -> list[dict]:
    return [
        w for w in _windows()
        if w["seq"] not in context.copilot_windows_before
        and is_copilot_window(w, context.copilot_desktop_id)
    ]


@step("The Copilot app shows a window and keeps running")
def window_stays(context):
    opened = _poll(lambda: _new_app_windows(context), WINDOW_TIMEOUT)
    assert opened, (
        f"the app showed no window within {WINDOW_TIMEOUT}s of opening it. "
        f"Windows now: {_windows()}\n{_diagnostics(context)}"
    )
    time.sleep(SETTLE_SECONDS)
    still = _new_app_windows(context)
    take_screenshot("window", context)
    assert still, (
        f"the app's window was gone {SETTLE_SECONDS}s after it appeared "
        f"(first seen: {opened})\n{_diagnostics(context)}"
    )
    _run(context, f"kill -0 {int(still[0]['pid'])}", "checking the app is still running")
    context.copilot_pids = sorted({int(w["pid"]) for w in still})
    _record(context, f"window: {still[0]['wm_class']!r} titled {still[0]['title']!r}")
    assert take_screenshot("running", context), "could not save a screenshot of the app"


@step("I quit the Copilot app and uninstall its cask")
def quit_and_uninstall(context):
    pids = " ".join(str(pid) for pid in context.copilot_pids)
    run_ssh(context, f"kill {pids}; pkill -f '[G]itHub Copilot.AppImage'; true", timeout=30)
    print(_brew(context, f"uninstall --cask {CASK}", "brew uninstall", 300), flush=True)


@step("The Copilot app and its menu entry are gone")
def app_gone(context):
    _run(context, f"test ! -e {APPIMAGE}", "checking the AppImage was removed")
    listed = _brew(context, "list --cask -1", "brew list", timeout=120).split()
    assert CASK not in listed, f"Homebrew still lists {CASK}"

    def gone():
        return not _app_info(context.copilot_desktop_id) and not _menu_entries()

    assert _poll(gone, MENU_TIMEOUT), (
        f"still in the app menu after uninstall: {_menu_entries()} "
        f"({context.copilot_desktop_id}: {_app_info(context.copilot_desktop_id)})"
    )

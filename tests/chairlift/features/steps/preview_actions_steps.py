"""Steps for chairlift_preview_actions.feature: controls pressed in preview
mode report what they would do and change nothing (projectbluefin/testsuite#1326).

Control Center started with ``--dry-run`` never reaches pkexec: each
privileged action is written to the action journal (CHAIRLIFT_ACTION_JOURNAL,
the one test hook in the released binary) with ``suppressed: dry-run`` and
the exact argv a real run would execute (internal/helperexec). Brew and
Flatpak changes are skipped the same way (internal/homebrew,
internal/flatpak) and say so in a message. Every step that presses or flips
something first checks that the running Control Center has ``--dry-run``.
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

JOURNAL_ENV = "CHAIRLIFT_ACTION_JOURNAL"
MESSAGE_TIMEOUT = 30
BREWFILE = "$HOME/Brewfile"


def preview_journal_path(context) -> str:
    """One journal per scenario in the results directory, so each run's evidence is uploaded."""
    name = getattr(getattr(context, "scenario", None), "name", "") or "preview"
    slug = re.sub(r"[^a-z0-9]+", "-", name.casefold()).strip("-")[:60] or "preview"
    return os.path.join(base.resolve_results_dir(context), f"chairlift-preview-journal-{slug}.jsonl")


def read_preview_journal(context) -> list[dict]:
    out, _ = base.run_ssh(context, f"cat {shlex.quote(context.chairlift_preview_journal)} 2>/dev/null")
    entries = []
    for line in out.splitlines():
        try:
            entry = json.loads(line)
        except ValueError:
            continue  # a line still being written; the next read has it
        if isinstance(entry, dict):
            entries.append(entry)
    return entries


def assert_preview_mode(context) -> None:
    arguments = base.process_arguments(context, base.gui_pid(context))
    assert "--dry-run" in arguments, f"Control Center is not in preview mode, so nothing is pressed: {arguments}"


@step("Launch Control Center in preview mode with the action journal")
def launch_in_preview_mode_with_the_journal(context) -> None:
    path = preview_journal_path(context)
    base.run_ssh(context, f"rm -f {shlex.quote(path)}")
    context.chairlift_preview_journal = path
    context.chairlift_preview_switches = {}
    base._launch(context, "--dry-run", env={JOURNAL_ENV: path})


@step('In preview mode, flip the "{row}" switch')
def flip_the_switch_in_preview_mode(context, row: str) -> None:
    assert_preview_mode(context)

    def ready():
        switch = base._row_switch(base._window(), row)
        return switch if switch.sensitive else None

    switch = base._poll(f"sensitive {row!r} switch", base.ROW_TIMEOUT, ready)
    was = bool(switch.checked)
    context.chairlift_preview_switches[row] = was
    used = base.activate(switch)
    print(f"[chairlift] flipped {row!r} from {'on' if was else 'off'} with the AT-SPI action {used!r}", flush=True)


@step('The "{row}" switch is back as it was')
def switch_is_back_as_it_was(context, row: str) -> None:
    was = context.chairlift_preview_switches[row]

    def back():
        switch = base._row_switch(base._window(), row)
        return switch.sensitive and bool(switch.checked) == was

    base._poll(f"{row!r} switch back {'on' if was else 'off'} and sensitive", base.ROW_TIMEOUT, back)
    print(f"[chairlift] {row!r} is back {'on' if was else 'off'}", flush=True)


@step('Confirm "{button}" in the dialog')
def confirm_in_the_dialog(context, button: str) -> None:
    """Press a dialog's response button, in the window or in a dialog of its own."""
    assert_preview_mode(context)

    def found():
        for node in nav._showing_named(base._app(), nav.BUTTON_ROLES, button):
            if nav.action_names(node) and node.sensitive:
                return node
        return None

    node = base._poll(f"a dialog button {button!r}", base.ROW_TIMEOUT, found)
    used = base.activate(node)
    print(f"[chairlift] pressed the dialog button {button!r} with {used!r}", flush=True)


@step('Press the "{button}" button in the "{row}" row')
def press_the_button_in_the_row(context, button: str, row: str) -> None:
    assert_preview_mode(context)

    def ready():
        node = nav.row_button(base._window(), row, button)
        return node if node.sensitive else None

    node = base._poll(f"sensitive button {button!r} in row {row!r}", base.ROW_TIMEOUT, ready)
    used = base.activate(node)
    print(f"[chairlift] pressed {button!r} in {row!r} with {used!r}", flush=True)


@step('The action journal previews "{command}"')
def the_journal_previews(context, command: str) -> None:
    def previews():
        return [entry for entry in read_preview_journal(context)
                if entry.get("suppressed") == "dry-run" and " ".join(base.pkexec_first(entry.get("would_run") or [])) == command]

    try:
        entry = base._poll(f"a dry-run journal entry for {command!r}", base.ACTION_TIMEOUT, previews)[-1]
    except AssertionError as error:
        raise AssertionError(f"{error}; the journal holds {read_preview_journal(context)}") from None
    print(f"CHAIRLIFT preview: {entry.get('action')} would run {' '.join(entry['would_run'])!r} "
          f"(suppressed={entry.get('suppressed')})", flush=True)


@step("The action journal shows that nothing ran")
def nothing_ran(context) -> None:
    entries = read_preview_journal(context)
    ran = [entry for entry in entries if entry.get("suppressed") != "dry-run" or "outcome" in entry]
    assert not ran, f"preview mode ran or tried to run: {ran}"
    print(f"[chairlift] the action journal holds {len(entries)} dry-run entries and nothing that ran", flush=True)


@step('Control Center shows the message "{text}"')
def shows_the_message(context, text: str) -> None:
    """A toast: ChairLift's ShowToast keeps one up for three seconds, so this polls without pause."""
    started = time.monotonic()

    def shown():
        return [node for node in base._app().findChildren(lambda n: base._name(n) == text) if node.showing]

    node = base._poll(f"the message {text!r}", MESSAGE_TIMEOUT, shown)[0]
    print(f"CHAIRLIFT preview message: {text!r} ([{node.roleName}]) {time.monotonic() - started:.1f}s into this step",
          flush=True)


@step("The system has automatic updates turned {state:w}")
def the_system_has_automatic_updates(context, state: str) -> None:
    assert state in ("on", "off"), f"automatic updates are on or off, not {state!r}"
    readings = base.timer_readings(context)
    assert base.classify_timer(readings.get("enabled", ""), readings.get("active", "")) == state, (
        f"{base.TIMER} is not {state}: {readings}"
    )
    print(f"[chairlift] system state: automatic updates {state}: {readings}", flush=True)


@step("No system update is staged")
def no_system_update_is_staged(context) -> None:
    status = nav.bootc_status(context)
    assert status.get("staged") is None, f"bootc has a staged deployment: {status.get('staged')}"
    print("[chairlift] bootc status: nothing staged", flush=True)


@step("There is no Brewfile in the home folder")
def no_brewfile_in_the_home_folder(context) -> None:
    out, rc = base.run_ssh(context, f'test ! -e "{BREWFILE}" || ls -l "{BREWFILE}"')
    assert rc == 0 and not out, f"{BREWFILE} exists: {out}"

"""Steps for chairlift_first_run.feature: Control Center's first-run tour
(projectbluefin/testsuite#1456).

The tour is reached only by a plain launch: ``--dry-run`` suppresses the
automatic presentation (``firstrun.ShouldPresent``), so every other chairlift
scenario, which launches in preview mode, never sees it. These steps drive the
dialog the way a person does, through the buttons it publishes over AT-SPI,
with every choice left at its default.

The only state the scenario writes is the disposition the application records
when Finish is pressed. The first step resets that state first, both because
the issue specifies a fresh test user and so a retried scenario starts from
the same place. GSettings is read and reset over SSH as the test user with the
guest's session bus; the window is read by role and accessible name, never by
coordinates.
"""

import time

from behave import step

try:
    from steps import steps as base
    from steps import navigation_steps as nav
except ImportError:
    from tests.chairlift.features.steps import steps as base
    from tests.chairlift.features.steps import navigation_steps as nav

SCHEMA = "io.projectbluefin.chairlift.firstrun"
DISPOSITION_KEY = "disposition"
COMPLETED_VERSION_KEY = "completed-version"
NOT_ADDRESSED = "not-addressed"
COMPLETED = "completed"
WELCOME_TITLE = "Welcome to Bluefin"
WELCOME_BUTTONS = ("Configure Everything", "Get Moving")
TOUR_TIMEOUT = base.WINDOW_TIMEOUT
DISPOSITION_TIMEOUT = 30
# A relaunch that means to skip the tour still needs a moment to prove it:
# the dialog is presented from window startup, before the window settles.
QUIET_SECONDS = 3
DIALOG_ROLES = {"dialog", "alert"}
TOAST_DISMISS = "Dismiss"
FORWARD_LABELS = ("Next", "Finish")

RESET = (
    f"{base.SESSION}gsettings reset {SCHEMA} {COMPLETED_VERSION_KEY} && "
    f"gsettings reset {SCHEMA} {DISPOSITION_KEY}"
)
READ = f"{base.SESSION}gsettings list-recursively {SCHEMA} 2>&1"


def _node_text(node) -> str:
    try:
        text = node.text
    except Exception:  # noqa: BLE001 - not every role carries text
        return ""
    return text.strip() if isinstance(text, str) else ""


def _texts(root) -> list[str]:
    """Every showing accessible name and text under ``root``."""
    values = []
    for node in [root, *root.findChildren(lambda n: n.showing)]:
        for value in (base._name(node), _node_text(node)):
            if value:
                values.append(value)
    return values


def _is_toast(node) -> bool:
    """An AdwToast is an "alert" holding a Dismiss button; a dialog is not."""
    if node.roleName != "alert":
        return False
    return any(
        base._name(button) == TOAST_DISMISS
        for button in node.findChildren(
            lambda n: n.roleName in nav.BUTTON_ROLES and n.showing
        )
    )


def _current_dialog():
    """The most recently presented dialog, skipping toasts and closed windows."""
    dialogs = [
        node
        for node in base._app().findChildren(
            lambda n: n.roleName in DIALOG_ROLES and n.showing
        )
        if not _is_toast(node)
    ]
    return dialogs[-1] if dialogs else None


def _wait_dialog(what: str, predicate, timeout: float = TOUR_TIMEOUT):
    def probe():
        dialog = _current_dialog()
        return dialog if dialog is not None and predicate(dialog) else None

    return base._poll(what, timeout, probe)


def _button(root, label: str):
    for node in nav._showing_named(root, nav.BUTTON_ROLES, label):
        if node.sensitive and nav.action_names(node):
            return node
    return None


def _press(root, label: str) -> str:
    def ready():
        return _button(root, label)

    node = base._poll(f"button {label!r} in the first-run tour", base.ROW_TIMEOUT, ready)
    return base.activate(node)


def parse_gsettings(text: str) -> dict[str, str]:
    """Parse ``gsettings list-recursively <schema>`` into ``{key: value}``."""
    values = {}
    for line in text.splitlines():
        fields = line.split(None, 2)
        if len(fields) == 3 and fields[0] == SCHEMA:
            values[fields[1]] = fields[2].strip().strip("'\"")
    return values


def read_disposition(context) -> dict[str, str]:
    out, rc = base.run_ssh(context, READ, timeout=30)
    values = parse_gsettings(out)
    assert rc == 0 and DISPOSITION_KEY in values, (
        f"could not read {SCHEMA} over SSH (rc={rc}); the ChairLift cask's GSettings schema "
        f"is missing or the session bus is unavailable:\n{out}"
    )
    return values


@step("The first-run tour has not run yet")
def first_run_has_not_run(context) -> None:
    # Stop any instance that is holding the old model, then put the user-scoped
    # keys back at their defaults. This is the scenario's fresh-user setup.
    base.stop_app_instances(base.PROCESS)
    base._poll(
        "Control Center process exited before arming the tour",
        15,
        lambda: base._closed(context),
    )
    out, rc = base.run_ssh(context, RESET, timeout=30)
    assert rc == 0, (
        f"could not reset {SCHEMA} over SSH (rc={rc}); the ChairLift cask's GSettings schema "
        f"is missing or the session bus is unavailable:\n{out}"
    )
    values = read_disposition(context)
    disposition = values.get(DISPOSITION_KEY, "")
    completed = values.get(COMPLETED_VERSION_KEY, "")
    assert disposition == NOT_ADDRESSED, (
        f"{SCHEMA} {DISPOSITION_KEY} is {disposition!r} after a reset, not {NOT_ADDRESSED!r}; "
        f"the tour would not present uninvited"
    )
    assert completed == "", (
        f"{SCHEMA} {COMPLETED_VERSION_KEY} is {completed!r} after a reset; "
        f"GetDisposition would report the tour as completed"
    )
    print(
        f"CHAIRLIFT first-run: armed the tour: {DISPOSITION_KEY}={disposition!r} "
        f"{COMPLETED_VERSION_KEY}={completed!r}",
        flush=True,
    )


@step("Launch Control Center for the first run")
def launch_for_the_first_run(context) -> None:
    base._launch(context)
    print(
        "CHAIRLIFT first-run: launched Control Center with no --dry-run and no --setup, "
        "so the automatic first-run presentation is what opens",
        flush=True,
    )


@step("The first-run tour is showing on the welcome screen")
def tour_is_showing_on_the_welcome_screen(context) -> None:
    def welcome(dialog):
        texts = _texts(dialog)
        return WELCOME_TITLE in texts and all(label in texts for label in WELCOME_BUTTONS)

    _wait_dialog("the first-run welcome screen", welcome)
    arguments = base.process_arguments(context, base.gui_pid(context))
    assert "--dry-run" not in arguments, (
        f"the tour was reached in preview mode, which persists nothing: {arguments}"
    )
    assert "--setup" not in arguments, (
        f"the tour was requested explicitly instead of being presented on a first run: {arguments}"
    )
    print(
        f"CHAIRLIFT first-run: welcome screen {WELCOME_TITLE!r} with {list(WELCOME_BUTTONS)} "
        f"from an automatic presentation ({' '.join(arguments)})",
        flush=True,
    )


@step('I choose "{label}" in the first-run tour')
def choose_in_the_first_run_tour(context, label: str) -> None:
    dialog = _wait_dialog("the first-run tour dialog", lambda _dialog: True)
    used = _press(dialog, label)
    print(f"CHAIRLIFT first-run: pressed {label!r} with the AT-SPI action {used!r}", flush=True)


@step('The first-run tour shows the "{title}" step')
def tour_shows_the_step(context, title: str) -> None:
    def shows(dialog):
        headings = nav._showing_named(dialog, nav.LABEL_ROLES, title)
        back = nav._showing_named(dialog, nav.BUTTON_ROLES, "Back")
        return dialog if len(headings) >= 2 and back else None

    dialog = _wait_dialog(f"the {title!r} step of the first-run tour", shows)
    forward = [
        base._name(node)
        for node in dialog.findChildren(
            lambda n: n.roleName in nav.BUTTON_ROLES and n.showing
        )
        if base._name(node) in FORWARD_LABELS
    ]
    print(
        f"CHAIRLIFT first-run: {title!r} step showing as dialog {base._name(dialog)!r}; "
        f"forward button(s) on screen: {forward}",
        flush=True,
    )


@step("The first-run tour closes")
def tour_closes(context) -> None:
    base._poll(
        "the first-run tour dialog to close",
        base.STATE_TIMEOUT,
        lambda: _current_dialog() is None,
    )
    print("CHAIRLIFT first-run: the tour closed and left the Control Center window", flush=True)


@step("The first-run tour records that it was completed")
def tour_records_completed(context) -> None:
    started = time.monotonic()

    def settled():
        values = read_disposition(context)
        return values if values.get(DISPOSITION_KEY) == COMPLETED else None

    values = base._poll(
        f"{SCHEMA} {DISPOSITION_KEY} to be {COMPLETED!r}",
        DISPOSITION_TIMEOUT,
        settled,
    )
    completed = values.get(COMPLETED_VERSION_KEY, "")
    assert completed, (
        f"the tour recorded {DISPOSITION_KEY}={COMPLETED!r} but no {COMPLETED_VERSION_KEY}; "
        f"it did not record which version finished setup"
    )
    print(
        f"CHAIRLIFT first-run: recorded {DISPOSITION_KEY}={COMPLETED!r} "
        f"{COMPLETED_VERSION_KEY}={completed!r} {time.monotonic() - started:.1f}s after Finish",
        flush=True,
    )


@step("Launch Control Center again")
def launch_again(context) -> None:
    base._launch(context)
    print("CHAIRLIFT first-run: relaunched Control Center after the tour completed", flush=True)


@step("No first-run tour is showing")
def no_first_run_tour_is_showing(context) -> None:
    # Let a presentation that the window starts asynchronously arrive before
    # declaring it absent: a completed disposition must withhold it entirely.
    base.sleep(QUIET_SECONDS)
    dialog = _current_dialog()
    assert dialog is None, (
        f"the first-run tour appeared again after {COMPLETED!r}: "
        f"{base._name(dialog)!r} holds {_texts(dialog)[:12]}"
    )
    arguments = base.process_arguments(context, base.gui_pid(context))
    assert "--dry-run" not in arguments, (
        f"the relaunch used preview mode, which suppresses presentation regardless: {arguments}"
    )
    print(
        f"CHAIRLIFT first-run: relaunch after completion showed no tour for {QUIET_SECONDS}s "
        f"({' '.join(arguments)})",
        flush=True,
    )

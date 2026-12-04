"""Steps for chairlift_first_run.feature: Control Center's explicit setup
(projectbluefin/testsuite#1456).

The setup is reached only when asked for: in the ChairLift the image installs
(v26.11.9), ``firstrun.ShouldPresent`` returns the explicit flag and an
ordinary activation never reads the disposition. ``--first-run`` opens the
wizard on the window's own pages, ``--dry-run`` suppresses the disposition
writes. These steps drive the flow the way a person does, through the buttons
the window publishes over AT-SPI, with every choice left at its default.

Next on Features applies the default-on Bluefin CLI, which installs its Homebrew
bundle and edits .bashrc; that is the only guest change the flow itself makes.
The scenario's own state changes are the disposition the application records
when Finish is pressed and the reset of that state in the first step, which
arms a fresh setup both because the issue specifies a fresh test user and so a
retried scenario starts from the same place. GSettings is read and reset over
SSH as the test user with the guest's session bus; the window is read by role
and accessible name, never by coordinates.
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
WELCOME_TEXT = "Welcome to"
READY_TEXT = "You Are Ready"
SETUP_DISMISS = "Dismiss Setup"
FORWARD_LABELS = ("Next", "Finish")
TOUR_TIMEOUT = base.WINDOW_TIMEOUT
# Next on the Features step applies the default-on Bluefin CLI, which installs
# its Homebrew bundle and edits .bashrc before the flow advances. That shares
# Homebrew's install clock, not the row clock.
SETUP_STEP_TIMEOUT = base.INSTALL_DEADLINE
DISPOSITION_TIMEOUT = 30
# A relaunch that means to skip the setup still needs a moment to prove it:
# the flow is revealed from window startup, before the window settles.
QUIET_SECONDS = 3
# Let the window answer a press before judging whether it was refused.
REPRESS_SECONDS = 5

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


def _button(root, label: str):
    for node in nav._showing_named(root, nav.BUTTON_ROLES, label):
        if node.sensitive and nav.action_names(node):
            return node
    return None


def _setup_showing(window) -> bool:
    """The setup owns the window while its footer publishes Dismiss Setup."""
    return _button(window, SETUP_DISMISS) is not None


def _wait_setup(what: str, predicate, timeout: float = SETUP_STEP_TIMEOUT):
    def probe():
        window = base._window()
        return window if predicate(window) else None

    return base._poll(what, timeout, probe)


def _welcome_showing(window) -> bool:
    texts = _texts(window)
    return (
        WELCOME_TEXT in texts
        and _button(window, SETUP_DISMISS) is not None
        and _button(window, "Next") is not None
    )


def _page_showing(window, title: str) -> bool:
    """A setup page is the real destination with the wizard footer revealed."""
    if not _setup_showing(window):
        return False
    texts = _texts(window)
    if title not in texts:
        return False
    # "Features" also names the sidebar row; its page carries Developer Mode.
    if title == "Features" and "Developer Mode" not in texts:
        return False
    # The setup collapses the split view, so the sidebar's selected row is not
    # a reliable read; the destination page's own grouping is.
    return title in nav.shown_pages(window)


def _conclusion_showing(window) -> bool:
    texts = _texts(window)
    return (
        READY_TEXT in texts
        and _button(window, SETUP_DISMISS) is not None
        and _button(window, "Finish") is not None
    )


def _press(root, label: str) -> str:
    def ready():
        return _button(root, label)

    node = base._poll(f"button {label!r} in the setup", base.ROW_TIMEOUT, ready)
    return base.activate(node)


def _assert_requested_launch(context) -> list[str]:
    arguments = base.process_arguments(context, base.gui_pid(context))
    assert "--first-run" in arguments, (
        f"the setup was not requested explicitly, so this is not the flow the scenario means "
        f"to drive: {arguments}"
    )
    assert "--dry-run" not in arguments, (
        f"the setup ran in preview mode, which persists nothing: {arguments}"
    )
    return arguments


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


@step("The setup has not run yet")
def setup_has_not_run(context) -> None:
    # Stop any instance that is holding the old model, then put the user-scoped
    # keys back at their defaults. This is the scenario's fresh-user setup.
    base.stop_app_instances(base.PROCESS)
    base._poll(
        "Control Center process exited before arming the setup",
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
        f"{SCHEMA} {DISPOSITION_KEY} is {disposition!r} after a reset, not {NOT_ADDRESSED!r}"
    )
    assert completed == "", (
        f"{SCHEMA} {COMPLETED_VERSION_KEY} is {completed!r} after a reset; "
        f"a completed version would report the setup as finished"
    )
    print(
        f"CHAIRLIFT first-run: armed the setup: {DISPOSITION_KEY}={disposition!r} "
        f"{COMPLETED_VERSION_KEY}={completed!r}",
        flush=True,
    )


@step("Launch Control Center's setup")
def launch_control_centers_setup(context) -> None:
    base._launch(context, "--first-run")
    print(
        "CHAIRLIFT first-run: launched Control Center with --first-run, the explicit request "
        "the current setup requires",
        flush=True,
    )


@step('The setup shows "{title}"')
def setup_shows(context, title: str) -> None:
    if title == "Welcome":
        window = _wait_setup("the setup welcome screen", _welcome_showing, TOUR_TIMEOUT)
        arguments = _assert_requested_launch(context)
        print(
            f"CHAIRLIFT first-run: welcome screen {WELCOME_TEXT!r} from an explicit request "
            f"({' '.join(arguments)})",
            flush=True,
        )
        return
    if title == "Conclusion":
        window = _wait_setup("the setup conclusion", _conclusion_showing, TOUR_TIMEOUT)
        print(
            f"CHAIRLIFT first-run: conclusion {READY_TEXT!r} with a Finish button",
            flush=True,
        )
        return
    window = _wait_setup(f"the {title!r} setup page", lambda w: _page_showing(w, title))
    forward = [
        base._name(node)
        for node in window.findChildren(
            lambda n: n.roleName in nav.BUTTON_ROLES and n.showing
        )
        if base._name(node) in FORWARD_LABELS
    ]
    print(
        f"CHAIRLIFT first-run: {title!r} page showing; forward button(s) on screen: {forward}",
        flush=True,
    )


@step('I press "{label}" in the setup')
def press_in_the_setup(context, label: str) -> None:
    window = _wait_setup("the setup window", _setup_showing)
    started = time.monotonic()
    used = _press(window, label)
    print(
        f"CHAIRLIFT first-run: pressed {label!r} with the AT-SPI action {used!r} "
        f"after {time.monotonic() - started:.1f}s",
        flush=True,
    )


@step('I press "{label}" on "{page}" until the setup shows "{title}"')
def press_until_the_setup_shows(context, label: str, page: str, title: str) -> None:
    # ChairLift refuses Next on Features while its startup update check runs
    # (internal/views/update_shell.go: beginMutation returns false until the
    # check publishes) and while its Bash status probe is unfinished, and stays
    # on the page. While the Bluefin CLI install runs, Next is insensitive.
    # Press again rather than waiting on a press that was turned down.
    started = time.monotonic()
    presses = 0

    def advanced():
        nonlocal presses
        window = base._window()
        if _page_showing(window, title):
            return True
        # Read the button before the page: the install ends by making Next
        # sensitive and showing the next page in one callback, so a page read
        # first can pair this page with that page's Next and press on, skipping
        # the page this step waits for. A sensitive Next read before a page
        # that still shows this one means the install has not started, so only
        # this step's press can start it.
        button = _button(window, label)
        if button is not None and _page_showing(window, page):
            base.activate(button)
            presses += 1
            base.sleep(REPRESS_SECONDS)
        return False

    base._poll(
        f"the {title!r} setup page",
        nav.CHECK_TIMEOUT + SETUP_STEP_TIMEOUT,
        advanced,
    )
    print(
        f"CHAIRLIFT first-run: {title!r} showed after {presses} press(es) of {label!r} "
        f"from {page!r}, {time.monotonic() - started:.0f}s",
        flush=True,
    )


@step("The setup closes")
def setup_closes(context) -> None:
    # Finish records completion and then quits ChairLift (v26.12.3) rather
    # than revealing the control panel, so "closed" means the process is gone.
    base._poll(
        "Control Center to exit after Finish",
        SETUP_STEP_TIMEOUT,
        lambda: base._closed(context),
    )
    print("CHAIRLIFT first-run: the setup closed and Control Center exited", flush=True)


@step("The setup records that it was completed")
def setup_records_completed(context) -> None:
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
        f"the setup recorded {DISPOSITION_KEY}={COMPLETED!r} but no {COMPLETED_VERSION_KEY}; "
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
    print("CHAIRLIFT first-run: relaunched Control Center after the setup completed", flush=True)


@step("No setup is showing")
def no_setup_is_showing(context) -> None:
    # Let a presentation that the window starts asynchronously arrive before
    # declaring it absent: a completed disposition must withhold it entirely.
    base.sleep(QUIET_SECONDS)
    window = base._window()
    assert not _setup_showing(window), (
        f"the setup appeared again after {COMPLETED!r}: "
        f"{base._name(window)!r} holds {_texts(window)[:12]}"
    )
    arguments = base.process_arguments(context, base.gui_pid(context))
    assert "--dry-run" not in arguments, (
        f"the relaunch used preview mode, which suppresses presentation regardless: {arguments}"
    )
    assert "--first-run" not in arguments and "--setup" not in arguments, (
        f"the relaunch asked for the setup, so this proves nothing about a completed state: {arguments}"
    )
    print(
        f"CHAIRLIFT first-run: relaunch after completion showed no setup for {QUIET_SECONDS}s "
        f"({' '.join(arguments)})",
        flush=True,
    )

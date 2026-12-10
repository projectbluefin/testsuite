"""Steps for chairlift_developer_docker.feature: turn Docker on and off from
Control Center's Developer Mode page (projectbluefin/testsuite#1454).

The switch is ChairLift's "Docker" row (internal/views/developer_tools.go).
Turning it on runs the privileged helper's docker-enable, which installs the
daemon from verified Homebrew bottles when the image ships none, creates the
docker group, grants this account, and starts the units
(internal/ubluehelper). Turning it off runs docker-disable, which stops and
disables the units but keeps the runtime, its data, and the group grant.

The page is a detail reached from Features. Its entry row has no stable pointer
target in this session, so the scenario uses the released --dx-mode launch
intent, which opens the same route from the command line
(internal/navigation DXModeRoute).

Each step prints its evidence on a line that starts with "CHAIRLIFT".
"""

import shlex
import time

from behave import step

try:
    from steps import navigation_steps as nav
except ImportError:
    from tests.chairlift.features.steps import navigation_steps as nav

base = nav.base

DOCKER_ROW = "Docker"
DOCKER_DEVELOPER_ROW = "Developer Mode"
DOCKER_SERVICE = "docker.service"
DOCKER_SOCKET = "docker.socket"
DOCKER_UNITS = (DOCKER_SERVICE, DOCKER_SOCKET)
DOCKER_CLI = f"{base.BREW_PREFIX}/bin/docker"
DOCKER_ACTION_TIMEOUT = 2100
DOCKER_STATE_TIMEOUT = 90
# The helper runs as root under pkexec, and its kernel process name is cut to
# 15 characters, hence "chairlift-helpe". docker-enable gets a 30-minute
# budget, so cleanup stops it instead of waiting it out.
DOCKER_HELPER_COMM = "chairlift-helpe"
HELPER_STOP_GRACE = 20
HELPER_KILL_GRACE = 5
# Seconds the units get to stay off before cleanup believes them: a helper
# killed between writing its units and starting them can leave a start that
# lands a moment after the first read.
CLEANUP_SETTLE = 3
CLEANUP_POLL = 1
CONTAINER_TIMEOUT = 300
HELLO_IMAGE = "hello-world"
HELLO_MESSAGE = "Hello from Docker!"
BACK_TO_FEATURES = "Back to Features"
RUNNING_STATES = {"active", "activating", "reloading", "refreshing"}
# Subtitles that mean this image does not offer the Docker switch, not that it
# is broken (internal/views/pageview pageview.go and internal/views).
UNSUPPORTED_MESSAGES = (
    "Turning on Docker needs a newer system version.",
    "Docker controls aren't available on this computer.",
    "Docker's system units are unavailable.",
    "Developer Mode must be enabled first, but its administrator action isn't installed.",
)
DOCKER_STATE_PROBE = "; ".join(
    [f'echo "{unit}.load=$(systemctl show {unit} -p LoadState --value 2>&1)"; '
     f'echo "{unit}.active=$(systemctl show {unit} -p ActiveState --value 2>&1)"'
     for unit in DOCKER_UNITS]
    + ['echo "groups=$(id -nG)"']
)
DOCKER_DIAGNOSTICS = (
    "echo '== docker units'; "
    "systemctl status docker.service docker.socket --no-pager -l -n 0 2>&1; "
    "echo '== docker journal'; "
    "sudo -n journalctl -u docker.service -u docker.socket --no-pager -n 80 2>&1; "
    "echo '== docker CLI'; "
    f"if [ -x {DOCKER_CLI} ]; then {DOCKER_CLI} version 2>&1; {DOCKER_CLI} info 2>&1; "
    "else command -v docker 2>&1 || echo no-docker-cli; fi; "
    "echo '== account groups'; id"
)
# Stops a docker-enable still running, as root because the helper is root: the
# test user's own pkill cannot signal it. One `sudo -n sh -c` keeps a failed
# auth in the exit status; separate `if sudo -n pgrep` lines would read "a
# password is required" as "no helper". TERM lets a bottle download unwind,
# KILL follows, and the probe ends only once the name is gone, so the units
# cannot be enabled after cleanup returns.
DOCKER_HELPER_STOP = "sudo -n sh -c " + shlex.quote(
    f"if pgrep -x {DOCKER_HELPER_COMM} >/dev/null; "
    "then echo helper_running=yes; else echo helper_running=no; fi; "
    f"pkill -TERM -x {DOCKER_HELPER_COMM} 2>/dev/null; "
    f"for _ in $(seq 1 {HELPER_STOP_GRACE}); do "
    f"pgrep -x {DOCKER_HELPER_COMM} >/dev/null || break; sleep 1; done; "
    f"pkill -KILL -x {DOCKER_HELPER_COMM} 2>/dev/null; "
    f"for _ in $(seq 1 {HELPER_KILL_GRACE}); do "
    f"pgrep -x {DOCKER_HELPER_COMM} >/dev/null || break; sleep 1; done; "
    f"if pgrep -x {DOCKER_HELPER_COMM} >/dev/null; "
    "then echo helper_left=yes; else echo helper_left=no; fi"
)


def docker_system_state(context) -> dict[str, str]:
    """The two units' load/active states and this login's groups."""
    out, rc = base.run_ssh(context, DOCKER_STATE_PROBE, timeout=60)
    state = base._key_values(out)
    missing = [f"{unit}.{key}" for unit in DOCKER_UNITS for key in ("load", "active")
               if f"{unit}.{key}" not in state]
    assert rc == 0 and not missing, f"could not read Docker's units over SSH (rc={rc}): {out[-2000:]}"
    return state


def docker_running(state: dict[str, str]) -> bool:
    return any(state.get(f"{unit}.active") in RUNNING_STATES for unit in DOCKER_UNITS)


def docker_off(state: dict[str, str]) -> bool:
    """Both units are stopped, even if an earlier install is still on disk."""
    return all(state.get(f"{unit}.active") == "inactive" for unit in DOCKER_UNITS)


def describe_docker_state(state: dict[str, str]) -> str:
    return "; ".join(
        f"{unit}={state.get(f'{unit}.load', '?')}/{state.get(f'{unit}.active', '?')}"
        for unit in DOCKER_UNITS
    ) + f"; groups={state.get('groups', '?')}"


def docker_evidence(context) -> str:
    """Unit states, the daemon journal and the CLI, for a failure message."""
    out, _ = base.run_ssh(context, DOCKER_DIAGNOSTICS, timeout=60)
    return out[-6000:]


def row_text(row) -> str:
    """Every accessible name under a row, in tree order, without repeats."""
    names = []

    def walk(node) -> None:
        name = base._name(node)
        if name and name not in names:
            names.append(name)
        for child in node.children:
            walk(child)

    walk(row)
    return " | ".join(names)


def capability_skip(text: str) -> str:
    """The image-capability sentence in a row's text, or an empty string."""
    for message in UNSUPPORTED_MESSAGES:
        if message in text:
            return message
    return ""


def docker_switch():
    return base._row_switch(base._window(), DOCKER_ROW)


def docker_switch_ready(context, want_on: bool):
    """The switch once it is sensitive and shows the state the step expects."""
    switch = docker_switch()
    return switch if switch.sensitive and bool(switch.checked) != want_on else None


def developer_mode_switch():
    return base._row_switch(base._window(), DOCKER_DEVELOPER_ROW)


def developer_mode_is_off(context) -> bool:
    """Whether this launch started with Developer Mode off.

    The WSL scenario uses it to expect the ``dx-enable`` grant in its journal
    proof; the Docker scenario only logs it, because since chairlift#991 the
    Docker switch never runs that grant.

    The switch may be insensitive on an image that cannot grant developer
    access; the Docker row reports that gap with a clearer message, so only
    the switch's state is read here.
    """
    switch = base._poll("the Developer Mode switch", base.ROW_TIMEOUT, developer_mode_switch)
    return not bool(switch.checked)


def docker_cli(context) -> str:
    """The docker command this login can run, or an empty string."""
    probe = (
        "if command -v docker >/dev/null 2>&1; then command -v docker; "
        f"elif [ -x {DOCKER_CLI} ]; then echo {DOCKER_CLI}; fi"
    )
    out, _ = base.run_ssh(context, probe)
    return out.strip().splitlines()[-1] if out.strip() else ""


@step("Docker is off on the system")
def docker_is_off_on_the_system(context) -> None:
    state = docker_system_state(context)
    summary = describe_docker_state(state)
    if docker_running(state):
        context.scenario.skip(f"Docker is already running, so this scenario cannot test turning it on: {summary}")
        return
    assert docker_off(state), f"Docker is neither running nor cleanly stopped: {summary}"
    context.chairlift_docker_initial = "off"
    print(f"CHAIRLIFT docker: before the scenario Docker is off: {summary}", flush=True)


@step("Launch Control Center on the Developer page with the action journal")
def launch_on_the_developer_page(context) -> None:
    path = base.journal_path(context)
    base.run_ssh(context, f"rm -f {shlex.quote(path)}")
    base._launch(context, "--dx-mode", env={"CHAIRLIFT_ACTION_JOURNAL": path})
    print(f"[chairlift] launched Control Center with --dx-mode and journal {path}", flush=True)


@step("Control Center is on the Developer page")
def control_center_is_on_the_developer_page(context) -> None:
    arguments = base.process_arguments(context, base.gui_pid(context))
    assert "--dx-mode" in arguments, f"Control Center was not started with --dx-mode: {arguments}"
    assert "--dry-run" not in arguments, f"the live scenario started in preview mode: {arguments}"

    def ready():
        window = base._window()
        if not nav._showing_named(window, nav.BUTTON_ROLES, BACK_TO_FEATURES):
            return None
        return nav.row_node(window, DOCKER_ROW)

    row = base._poll(f"the {DOCKER_ROW!r} row on the Developer page", base.WINDOW_TIMEOUT, ready)
    context.chairlift_developer_was_off = developer_mode_is_off(context)
    print(
        f"CHAIRLIFT docker: Developer page shown ({' '.join(arguments)}); "
        f"Developer Mode started {'off' if context.chairlift_developer_was_off else 'on'}; "
        f"row says {row_text(row)!r}",
        flush=True,
    )


def _clean_up_before_skip(context) -> None:
    """Release what this scenario started before behave skips the rest.

    A skipped scenario returns from ``after_scenario`` before the suite's GUI
    cleanup, so a capability skip after the app and agent started must stop
    them itself, and a Docker switch that was already flipped on must be put
    back.
    """
    if getattr(context, "chairlift_agent_started", False):
        try:
            base.stop_password_agent(context)
        except Exception as exc:  # noqa: BLE001 - a skip must still happen
            print(f"WARNING: [chairlift] stopping the password agent for the skip failed: {exc}", flush=True)
    if getattr(context, "chairlift_docker_initial", None) == "off":
        try:
            restore_docker_state(context)
        except Exception as exc:  # noqa: BLE001
            print(f"WARNING: [chairlift] restoring Docker for the skip failed: {exc}", flush=True)
    if getattr(context, "chairlift_launched", None):
        try:
            base.stop_app_instances(base.PROCESS)
        except Exception as exc:  # noqa: BLE001
            print(f"WARNING: [chairlift] stopping Control Center for the skip failed: {exc}", flush=True)


def _flip_docker(context, want_on: bool) -> None:
    action = "docker-enable" if want_on else "docker-disable"
    what = f"sensitive {DOCKER_ROW!r} switch showing {'off' if want_on else 'on'}"
    try:
        switch = base._poll(what, base.ROW_TIMEOUT, lambda: docker_switch_ready(context, want_on))
    except AssertionError as error:
        try:
            text = row_text(nav.row_node(base._window(), DOCKER_ROW))
        except Exception as exc:  # noqa: BLE001 - the failure below still names the original error
            text = f"(row not readable: {exc})"
        unsupported = capability_skip(text)
        if unsupported:
            _clean_up_before_skip(context)
            context.scenario.skip(f"this image does not offer the Docker switch: {unsupported}")
            return
        raise AssertionError(f"{error}; {DOCKER_ROW!r} row says {text!r}") from None
    context.chairlift_docker_flips = getattr(context, "chairlift_docker_flips", []) + [{
        "action": action,
        "prompts_before": base.agent_prompts(context),
        "started": time.monotonic(),
    }]
    used = base.activate(switch)
    print(
        f"[chairlift] flipped {DOCKER_ROW!r} {'on' if want_on else 'off'} with the AT-SPI action {used!r}; "
        f"{action} should run",
        flush=True,
    )


@step('Turn on the "Docker" switch')
def turn_on_the_docker_switch(context) -> None:
    _flip_docker(context, want_on=True)


@step('Turn off the "Docker" switch')
def turn_off_the_docker_switch(context) -> None:
    _flip_docker(context, want_on=False)


def _wait_for_switch_state(context, want_on: bool, timeout: float, what: str) -> None:
    try:
        switch = base._poll(what, timeout, lambda: docker_switch_ready(context, not want_on))
    except AssertionError as error:
        try:
            text = row_text(nav.row_node(base._window(), DOCKER_ROW))
        except Exception as exc:  # noqa: BLE001
            text = f"(row not readable: {exc})"
        raise AssertionError(f"{error}; {DOCKER_ROW!r} row says {text!r}") from None
    state = "on" if bool(switch.checked) else "off"
    text = row_text(switch.parent)
    print(f"CHAIRLIFT docker: Control Center shows {DOCKER_ROW!r} {state}; row says {text!r}", flush=True)
    if "Log out and back in" in text:
        print(
            "CHAIRLIFT docker: Control Center keeps its launch-time groups, so it asks for a new login; "
            "the system checks below use a fresh SSH login, which needs no restart",
            flush=True,
        )


@step("Control Center shows Docker turned on")
def control_center_shows_docker_on(context) -> None:
    _wait_for_switch_state(context, True, DOCKER_ACTION_TIMEOUT,
                           "Control Center showing Docker on and sensitive")


@step("Control Center shows Docker turned off")
def control_center_shows_docker_off(context) -> None:
    _wait_for_switch_state(context, False, DOCKER_STATE_TIMEOUT,
                           "Control Center showing Docker off and sensitive")


def _flip_record(context, index: int) -> dict:
    flips = getattr(context, "chairlift_docker_flips", [])
    assert len(flips) > index, f"no recorded switch flip at index {index}: {flips}"
    return flips[index]


def _assert_docker_action(context, action: str, index: int, label: str) -> None:
    flip = _flip_record(context, index)
    try:
        settled = base._poll(
            f"action journal outcome for {action}", DOCKER_ACTION_TIMEOUT,
            lambda: base.outcomes(base.read_journal(context), action),
        )
    except AssertionError as error:
        raise AssertionError(f"{error}\n{base.auth_evidence(context)}\n{docker_evidence(context)}") from None
    outcome = settled[-1]
    attempts = base.attempts(base.read_journal(context), action)
    prompts = base.agent_prompts(context) - flip["prompts_before"]
    print(
        f"CHAIRLIFT docker: {label} {action} outcome={outcome.get('outcome')} "
        f"exit_code={outcome.get('exit_code')} {time.monotonic() - flip['started']:.1f}s after the click; "
        f"password prompts pkttyagent answered for it: {prompts}; "
        f"executed={outcome.get('executed')}",
        flush=True,
    )
    assert outcome.get("outcome") == "succeeded", f"{action} did not succeed: {outcome}\n{base.auth_evidence(context)}"
    assert attempts and base.pkexec_first(attempts[-1].get("would_run")) == ["pkexec", base.HELPER, action] and \
        attempts[-1].get("suppressed") == "no", (
        f"{action} was not journalled as a real pkexec run of {base.HELPER}: {attempts}"
    )
    if action != "docker-enable":
        return
    assert prompts >= 1, (
        f"{action} succeeded but pkttyagent answered no password prompt, so something else authorized it.\n"
        f"{base.auth_evidence(context)}"
    )
    transcript, _ = base.run_ssh(context, f"cat {shlex.quote(base.agent_paths(context)[1])} 2>/dev/null")
    banner = f"{base.POLKIT_ACTION_PREFIX}docker-enable"
    assert f"AUTHENTICATING FOR {banner}" in transcript, (
        "pkttyagent answered a prompt, but not the one for Docker.\n"
        f"{base.auth_evidence(context)}"
    )
    # Since chairlift#991 the Docker switch is its own single action: it must
    # not run the Developer Mode grant (dx-enable). The journal is deleted
    # before each launch, so any dx-enable here came from this scenario.
    promoted = base.outcomes(base.read_journal(context), "dx-enable")
    assert not promoted, (
        "the Docker switch also ran the Developer Mode grant (dx-enable); "
        f"since chairlift#991 Docker must not turn on Developer Mode: {promoted}"
    )


@step("The action journal records Docker enable as succeeded")
def journal_records_docker_enable(context) -> None:
    _assert_docker_action(context, "docker-enable", 0, "enable")


@step("The action journal records Docker disable as succeeded")
def journal_records_docker_disable(context) -> None:
    _assert_docker_action(context, "docker-disable", 1, "disable")


@step("Docker is active on the system")
def docker_is_active_on_the_system(context) -> None:
    def running():
        state = docker_system_state(context)
        return state if state.get(f"{DOCKER_SERVICE}.active") == "active" else None

    try:
        state = base._poll(f"{DOCKER_SERVICE} active", DOCKER_STATE_TIMEOUT, running)
    except AssertionError as error:
        raise AssertionError(f"{error}; {describe_docker_state(docker_system_state(context))}\n"
                             f"{docker_evidence(context)}") from None
    enabled, _ = base.run_ssh(context, f"systemctl is-enabled {DOCKER_SOCKET} 2>/dev/null")
    assert enabled.strip() == "enabled", (
        f"{DOCKER_SOCKET} is {enabled.strip() or 'unreadable'}, so Docker would not start at boot: "
        f"{describe_docker_state(state)}"
    )
    print(f"CHAIRLIFT docker: Docker is active and enabled: {describe_docker_state(state)}", flush=True)


@step("The test user can run a Docker container")
def the_test_user_can_run_a_container(context) -> None:
    state = docker_system_state(context)
    groups = state.get("groups", "").split()
    assert "docker" in groups, (
        f"this fresh SSH login does not carry the docker group, so docker-enable did not grant it: "
        f"groups={groups}; {describe_docker_state(state)}\n{docker_evidence(context)}"
    )
    cli = docker_cli(context)
    assert cli, f"no docker command is installed for this account (looked for {DOCKER_CLI})"
    version, rc = base.run_ssh(context, f"{shlex.quote(cli)} version --format {{{{.Server.Version}}}}", timeout=60)
    assert rc == 0 and version.strip(), (
        f"{cli} could not reach the system daemon (rc={rc}): {version[-1000:]}\n{docker_evidence(context)}"
    )
    out, rc = base.run_ssh(context, f"{shlex.quote(cli)} run --rm {HELLO_IMAGE}", timeout=CONTAINER_TIMEOUT)
    assert rc == 0 and HELLO_MESSAGE in out, (
        f"{cli} run --rm {HELLO_IMAGE} failed (rc={rc}):\n{out[-3000:]}\n{docker_evidence(context)}"
    )
    first = next((line.strip() for line in out.splitlines() if line.strip()), "")
    print(
        f"CHAIRLIFT docker: groups={groups}; {cli} client and server {version.strip()} agree; "
        f"{HELLO_IMAGE} ran and was removed: {first!r}",
        flush=True,
    )


@step("Docker is off again on the system")
def docker_is_off_again(context) -> None:
    def stopped():
        state = docker_system_state(context)
        return state if docker_off(state) else None

    try:
        state = base._poll("Docker's units stopped", DOCKER_STATE_TIMEOUT, stopped)
    except AssertionError as error:
        raise AssertionError(f"{error}; {describe_docker_state(docker_system_state(context))}\n"
                             f"{docker_evidence(context)}") from None
    _wait_for_switch_state(context, False, DOCKER_STATE_TIMEOUT,
                           "Control Center showing Docker off after the disable")
    print(
        f"CHAIRLIFT docker: Docker is off again after the disable, with the install kept: "
        f"{describe_docker_state(state)}",
        flush=True,
    )


def stop_docker_helper(context) -> dict[str, str]:
    """Stop a docker-enable still running, before it can start the units.

    The helper is root under pkexec, so it takes sudo to signal it. TERM lets
    a download unwind; KILL follows, and the probe ends only once its process
    name is gone.
    """
    out, rc = base.run_ssh(context, DOCKER_HELPER_STOP,
                           timeout=HELPER_STOP_GRACE + HELPER_KILL_GRACE + 30)
    state = base._key_values(out)
    if rc != 0 or "helper_left" not in state:
        raise AssertionError(f"could not check for a running Docker helper (rc={rc}): {out[-1000:]}")
    return state


def wait_for_docker_off(context, timeout: float) -> dict[str, str]:
    """The unit states once they have stayed off across ``timeout`` seconds.

    A helper killed between writing its units and starting them leaves a start
    that lands after the first read, so one read is not proof the scenario
    left nothing running. Returns the first off-by-the-end read; a read that
    finds the units up returns at once, because the caller stops them.
    """
    state = docker_system_state(context)
    if not docker_off(state):
        return state
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        time.sleep(CLEANUP_POLL)
        state = docker_system_state(context)
        if not docker_off(state):
            return state
    return state


def restore_docker_state(context) -> None:
    """Cleanup: stop an in-flight docker-enable, then any Docker it started.

    Reading the units is not enough: a helper that is still installing leaves
    them inactive and enables them only when it finishes, after this hook and
    the app are gone, so the next attempt would skip. Stopping the helper
    first keeps that from happening; the units then only need stopping when
    the helper had already started them.
    """
    initial = getattr(context, "chairlift_docker_initial", None)
    if initial != "off":
        return
    helper = stop_docker_helper(context)
    if helper.get("helper_left") != "no":
        raise AssertionError(
            f"a Docker helper survived cleanup, so it can still enable Docker after this hook: {helper}"
        )
    if helper.get("helper_running") == "yes":
        print("WARNING: [chairlift] the scenario left docker-enable running; "
              "stopped the helper before it could start the units", flush=True)
    settle = CLEANUP_SETTLE if helper.get("helper_running") == "yes" else 0
    state = wait_for_docker_off(context, settle)
    if docker_off(state):
        return
    out, rc = base.run_ssh(context, "sudo -n systemctl disable --now docker.socket docker.service")
    after = wait_for_docker_off(context, settle)
    if not docker_off(after):
        raise AssertionError(
            f"could not restore Docker to off (rc={rc}): {out[-1000:]} {describe_docker_state(after)}"
        )
    print(f"WARNING: [chairlift] the scenario left Docker running; stopped it with sudo: "
          f"{describe_docker_state(after)}", flush=True)

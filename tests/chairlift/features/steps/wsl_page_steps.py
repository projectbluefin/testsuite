"""Steps for chairlift_developer_wsl.feature: turn WSL Mode on and off from
Control Center's Developer Mode page (projectbluefin/testsuite#1525).

The switch is ChairLift's "WSL Mode" row (internal/views/developer_tools.go),
backed by the built-in ``nsl`` engine by default (internal/devtools/devtools.go).
Turning it on enables Developer Mode (``dx-enable``) if it is off, grants
hardware virtualization access (``kvm-enable``) if ``/dev/kvm`` is inaccessible
or this account is not yet in the ``kvm`` group, installs ``nsl`` from
``frostyard/tap`` through Homebrew when absent, runs ``nsl doctor``, creates
and starts the managed ``ubuntu`` machine, and probes its shell. Turning it off
runs unprivileged ``nsl stop <machine>`` on the ChairLift-managed machine only,
keeping it on disk and leaving any other ``nsl`` machine untouched.

Control Center's action journal records only privileged helper invocations
(``dx-enable`` and ``kvm-enable``), not unprivileged ``nsl`` commands. These
steps assert the real privileged grants recorded when admin rights are needed,
and separately prove machine startup and shutdown over fresh SSH logins with
``nsl list`` and ``nsl run``.

Each step prints its evidence on a line that starts with "CHAIRLIFT wsl:".
"""

from __future__ import annotations

import os
import shlex
import time

from behave import step

try:
    from steps import developer_page_steps as dev
except ImportError:
    from tests.chairlift.features.steps import developer_page_steps as dev

nav = dev.nav
base = dev.base

WSL_ROW = "WSL Mode"
# ChairLift's WSL Mode Details button and AdwAlertDialog (internal/views/developer_tools.go).
WSL_DETAILS_BUTTON = "Details"
WSL_DETAILS_DIALOG = "WSL Mode Details"
WSL_DETAILS_CLOSE = "Close"
WSL_DETAILS_DIALOG_ROLES = {"alert", "dialog"}
WSL_DETAILS_TIMEOUT = 10
# ChairLift's managed machine preference order (internal/devtools/devtools.go).
MANAGED_MACHINES = ("ubuntu", "debian")
NEW_MANAGED_MACHINE = "ubuntu"
WSL_GRANT_ACTIONS = ("dx-enable", "kvm-enable")

# Helper grants share ubluehelper.DefaultTimeout (10 min); mutating nsl
# commands (Homebrew install, image pull, first VM boot) get a 30-minute
# budget in ChairLift (internal/devtools/devtools.go command()).
WSL_GRANT_TIMEOUT = 600
WSL_ACTION_TIMEOUT = 2100
WSL_DISABLE_TIMEOUT = 180
WSL_STATE_TIMEOUT = 90
NSL_LIST_TIMEOUT = 60
NSL_COMMAND_TIMEOUT = 120
NSL_DOCTOR_TIMEOUT = 30
NSL_STOP_TIMEOUT = 120
NSL_STOP_GRACE = 10
NSL_KILL_GRACE = 5

# Only an architecture mismatch skips; missing /dev/kvm, missing Homebrew, or
# missing nsl prerequisites fail loudly on x86_64 test images.
WSL_UNSUPPORTED_MESSAGES = (
    "The built-in engine requires x86_64. Try Lima.",
)

# nsl's VM readiness limit is fixed at 90 s (frostyard/nsl vm.go vmReadyTimeout).
# A nested VM on the CI runner takes minutes to boot, so this one error means
# "this host is too slow", not a ChairLift or image bug (projectbluefin/testsuite#1599).
# The skip below is gated on a host-side nested-virtualization probe: the same
# message is what a real failure looks like when the guest never boots, so on a
# host that is not itself a guest VM the timeout fails the scenario
# (projectbluefin/testsuite#1606).
NSL_READINESS_TIMEOUT_MARKER = "VM readiness timed out"

# Terminal failure or awaiting-login subtitles from ChairLift's
# internal/views/developer_tools.go, internal/devtools/devtools.go, and
# internal/views/pageview/developertools.go. Detecting these while polling lets
# the step fail immediately with diagnostics instead of waiting out the full
# 35-minute action timeout, and guarantees "awaiting login" is never treated as
# ready.
WSL_ENABLE_FAILURE_MESSAGES = (
    "Virtualization access granted. Log out and back in, then turn on WSL Mode again.",
    "Couldn't turn on WSL Mode. Try again.",
    "Couldn't check your Linux virtual machine.",
    "Not available on this computer.",
    "Turn on virtualization in your computer's firmware settings.",
    "The built-in engine requires x86_64. Try Lima.",
    "Built-in engine requires Homebrew.",
    "Requires Developer Mode, which isn't available on this computer.",
)
WSL_DISABLE_FAILURE_MESSAGES = (
    "Couldn't turn off WSL Mode. Try again.",
    "Couldn't check your Linux virtual machine.",
)

_NSL_LIST_BEGIN = "__NSL_LIST_BEGIN__"
_NSL_LIST_RC = "__NSL_LIST_RC__="
_PROBE_DONE = "__PROBE_DONE__=yes"

_BREW_PATH_EXPORT = f'export PATH="$PATH:{base.BREW_PREFIX}/bin:{base.BREW_PREFIX}/sbin"; '

WSL_STATE_PROBE = (
    _BREW_PATH_EXPORT
    + 'if [ -e /dev/kvm ]; then echo "kvm_exists=yes"; else echo "kvm_exists=no"; fi; '
    'if [ -r /dev/kvm ] && [ -w /dev/kvm ]; then echo "kvm_rw=yes"; else echo "kvm_rw=no"; fi; '
    'kvm_gid=$(getent group kvm 2>/dev/null | awk -F: \'{print $3}\'); '
    'echo "kvm_gid=$kvm_gid"; '
    'user_gids=$(id -G -- "$(id -un)" 2>/dev/null || true); '
    'if [ -n "$kvm_gid" ] && printf "%s\\n" $user_gids | grep -qx "$kvm_gid"; then '
    'echo "kvm_group_member=yes"; else echo "kvm_group_member=no"; fi; '
    'echo "groups=$(id -nG 2>/dev/null || true)"; '
    'echo "account_groups=$(id -nG "$(id -un)" 2>/dev/null || true)"; '
    'nsl_bin=$(command -v nsl 2>/dev/null || true); '
    'echo "nsl_bin=$nsl_bin"; '
    f'printf "%s\\n" "{_NSL_LIST_BEGIN}"; '
    'if [ -n "$nsl_bin" ]; then '
    'if command -v timeout >/dev/null 2>&1; then '
    f'timeout {NSL_LIST_TIMEOUT} "$nsl_bin" list 2>&1; '
    'else "$nsl_bin" list 2>&1; fi; '
    'nsl_list_rc=$?; '
    f'printf "\\n{_NSL_LIST_RC}%s\\n" "$nsl_list_rc"; '
    f'else printf "{_NSL_LIST_RC}absent\\n"; fi; '
    f'printf "%s\\n" "{_PROBE_DONE}"'
)

WSL_DIAGNOSTICS = (
    _BREW_PATH_EXPORT
    + "echo '== /dev/kvm and account groups'; ls -l /dev/kvm 2>&1; getent group kvm 2>&1; id 2>&1; "
    "echo '== nsl processes (before the harness stops them)'; "
    'pgrep -a -u "$(id -u)" nsl 2>&1 || true; '
    # Control Center runs in a transient ``systemd-run --user`` unit; its stderr
    # lands in the journal under the identifier ``bash`` with no app name, so
    # select by unit rather than grepping the message text. systemd 256+ names
    # these units run-p<pid>-i<n>.service (older releases used run-u<n>), and
    # journalctl fails only when no pattern matches, so pass both.
    "echo '== Control Center user journal (run-p*/run-u* units, tail)'; "
    "journalctl --user --no-pager -u 'run-p*' -u 'run-u*' -n 120 2>&1; "
    # nsl runs each machine as a user unit (nsl-<uid>-vm-<id>.service) and
    # its readiness errors say to read that unit's journal, so save it.
    "echo '== nsl VM unit journal (nsl-* units, tail)'; "
    "journalctl --user --no-pager -u 'nsl-*' -n 200 2>&1; "
    "echo '== nsl per-machine logs'; "
    'for f in "$HOME"/.local/share/nsl/*.log "$HOME"/.local/share/nsl/*/*.log '
    '"$HOME"/.local/state/nsl/*.log "$HOME"/.local/state/nsl/*/*.log; do '
    '[ -f "$f" ] && { echo "-- $f"; tail -n 40 "$f" 2>&1; }; done; '
    "nsl_bin=$(command -v nsl 2>/dev/null || true); "
    "echo \"== nsl binary: ${nsl_bin:-not installed}\"; "
    'if [ -n "$nsl_bin" ]; then '
    "echo '== nsl doctor'; "
    f'timeout {NSL_DOCTOR_TIMEOUT} "$nsl_bin" doctor 2>&1 || true; '
    "echo '== nsl list'; "
    f'timeout {NSL_LIST_TIMEOUT} "$nsl_bin" list 2>&1 || true; '
    "fi"
)

WSL_CLI_STOP = (
    'uid="$(id -u)"; '
    'if pgrep -u "$uid" -x nsl >/dev/null 2>&1; '
    'then echo nsl_cli_running=yes; else echo nsl_cli_running=no; fi; '
    'pkill -TERM -u "$uid" -x nsl 2>/dev/null || true; '
    f'for _ in $(seq 1 {NSL_STOP_GRACE}); do '
    'pgrep -u "$uid" -x nsl >/dev/null 2>&1 || break; sleep 1; done; '
    'pkill -KILL -u "$uid" -x nsl 2>/dev/null || true; '
    f'for _ in $(seq 1 {NSL_KILL_GRACE}); do '
    'pgrep -u "$uid" -x nsl >/dev/null 2>&1 || break; sleep 1; done; '
    'if pgrep -u "$uid" -x nsl >/dev/null 2>&1; '
    'then echo nsl_cli_left=yes; else echo nsl_cli_left=no; fi'
)


def parse_nsl_list(output: str) -> dict[str, object]:
    """Parse ``nsl list`` matching ChairLift's ``devtools.ParseNSLList``."""
    machines: dict[str, str] = {}
    in_machines = False
    for raw_line in output.splitlines():
        fields = raw_line.split()
        if not fields or fields[0] in {"No", "Pending"}:
            continue
        if fields[0] == "MACHINE":
            in_machines = True
            continue
        if fields[0] == "VM":
            in_machines = False
            continue
        if in_machines:
            machines[fields[0]] = fields[1] if len(fields) >= 2 else "unknown"

    managed_name = ""
    managed_exists = False
    managed_running = False
    for name in MANAGED_MACHINES:
        if name in machines:
            managed_name = name
            managed_exists = True
            managed_running = machines[name] == "running"
            break

    other_machines = {name: state for name, state in machines.items() if name != managed_name}
    return {
        "machines": machines,
        "exists": managed_exists,
        "running": managed_running,
        "machine": managed_name,
        "other_machines": other_machines,
    }


def parse_wsl_state_probe(output: str) -> dict[str, object]:
    """Parse structured output from ``WSL_STATE_PROBE``."""
    lines = output.splitlines()
    if _PROBE_DONE not in {line.strip() for line in lines}:
        raise AssertionError(
            f"WSL state probe output was incomplete (missing {_PROBE_DONE}): {output[-1000:]}"
        )

    kv_lines: list[str] = []
    list_lines: list[str] = []
    nsl_list_rc = ""
    in_list = False
    for raw in lines:
        stripped = raw.strip()
        if stripped == _NSL_LIST_BEGIN:
            in_list = True
            continue
        if stripped.startswith(_NSL_LIST_RC):
            in_list = False
            nsl_list_rc = stripped[len(_NSL_LIST_RC):]
            continue
        if stripped == _PROBE_DONE:
            in_list = False
            continue
        if in_list:
            list_lines.append(raw)
        else:
            kv_lines.append(raw)

    kv = base._key_values("\n".join(kv_lines))
    missing = [key for key in ("kvm_exists", "kvm_rw", "kvm_group_member", "nsl_bin") if key not in kv]
    assert not missing, f"WSL state probe missing fields {missing}: {output[-1000:]}"

    nsl_bin = kv["nsl_bin"]
    list_raw = "\n".join(list_lines).strip()
    if nsl_bin:
        assert nsl_list_rc == "0", (
            f"{nsl_bin} list failed (rc={nsl_list_rc or 'unknown'}): {list_raw[-1000:]}"
        )
        parsed = parse_nsl_list(list_raw)
    else:
        parsed = parse_nsl_list("")

    return {
        "kvm_exists": kv["kvm_exists"],
        "kvm_rw": kv["kvm_rw"],
        "kvm_gid": kv.get("kvm_gid", ""),
        "kvm_group_member": kv["kvm_group_member"],
        "groups": kv.get("groups", ""),
        "account_groups": kv.get("account_groups", ""),
        "nsl_bin": nsl_bin,
        "nsl_list_rc": nsl_list_rc or "unknown",
        "nsl_list_raw": list_raw,
        **parsed,
    }


def describe_wsl_state(state: dict[str, object]) -> str:
    """One-line summary of the guest's KVM and nsl state."""
    nsl_desc = state["nsl_bin"] or "not installed"
    machines = state["machines"] or {}
    managed = state["machine"] or "none"
    managed_state = (
        "running" if state["running"]
        else "stopped" if state["exists"]
        else "absent"
    )
    return (
        f"kvm_exists={state['kvm_exists']} kvm_rw={state['kvm_rw']} "
        f"kvm_group_member={state['kvm_group_member']}; "
        f"nsl={nsl_desc}; managed={managed}({managed_state}); "
        f"machines={machines}; groups={state.get('groups', '?')}"
    )


def wsl_system_state(context) -> dict[str, object]:
    """Read KVM access, account groups, nsl installation, and ``nsl list`` over SSH."""
    out, rc = base.run_ssh(context, WSL_STATE_PROBE, timeout=NSL_LIST_TIMEOUT + 30)
    assert rc == 0, f"could not read WSL Mode state over SSH (rc={rc}): {out[-2000:]}"
    return parse_wsl_state_probe(out)


def _node_attr_text(node, attr: str) -> str:
    try:
        value = getattr(node, attr, "")
    except Exception:  # noqa: BLE001 - not every AT-SPI role exposes every text property
        return ""
    return value.strip() if isinstance(value, str) else ""


def _details_dialog(app):
    """The showing 'WSL Mode Details' dialog under ``app``, or None."""
    named = nav._showing_named(app, WSL_DETAILS_DIALOG_ROLES, WSL_DETAILS_DIALOG)
    if named:
        return named[0]
    for node in app.findChildren(lambda n: n.roleName in WSL_DETAILS_DIALOG_ROLES and n.showing):
        if node.findChildren(lambda c: c.showing and base._name(c) == WSL_DETAILS_DIALOG):
            return node
    framed = nav._showing_named(app, base.FRAME_ROLES | {"window"}, WSL_DETAILS_DIALOG)
    return framed[0] if framed else None


def _dialog_text(dialog) -> str:
    """Readable body text inside the Details dialog, excluding its response buttons."""
    parts: list[str] = []

    def add(value: str) -> None:
        if value and value not in parts:
            parts.append(value)

    def walk(node) -> None:
        if node is not dialog and not getattr(node, "showing", True):
            return
        if node.roleName in nav.BUTTON_ROLES:
            return
        add(base._name(node))
        add(_node_attr_text(node, "text"))
        add(_node_attr_text(node, "description"))
        for child in getattr(node, "children", ()):
            walk(child)

    walk(dialog)
    body = [part for part in parts if part != WSL_DETAILS_DIALOG]
    return "\n".join(body)


def _close_details_dialog(dialog) -> None:
    """Best-effort close so after_scenario's screenshot and tree dump still see the page."""
    try:
        for button in nav._showing_named(dialog, nav.BUTTON_ROLES, WSL_DETAILS_CLOSE):
            if getattr(button, "sensitive", True) and nav.action_names(button):
                base.activate(button)
                return
    except Exception:  # noqa: BLE001 - closing must never mask the captured text
        return


def wsl_details_text(timeout: float | None = None) -> str:
    """Activate the WSL Mode row's Details button over AT-SPI and return its dialog text.

    Never raises: a missing window, missing or insensitive Details button, or
    unopened dialog is recorded as text so failure diagnostics still complete.
    """
    wait = WSL_DETAILS_TIMEOUT if timeout is None else timeout
    try:
        window = base._window()
        button = nav.row_button(window, WSL_ROW, WSL_DETAILS_BUTTON)
        if not getattr(button, "sensitive", True):
            return (
                f"(could not open {WSL_DETAILS_DIALOG!r}: "
                f"{WSL_DETAILS_BUTTON!r} button in {WSL_ROW!r} row is insensitive)"
            )
        used = base.activate(button)
        dialog = base._poll(
            f"{WSL_DETAILS_DIALOG!r} dialog after activating {WSL_DETAILS_BUTTON!r} ({used})",
            wait,
            lambda: _details_dialog(base._app()),
        )
        try:
            text = _dialog_text(dialog)
        finally:
            _close_details_dialog(dialog)
        return text or f"({WSL_DETAILS_DIALOG!r} dialog opened, but showed no body text)"
    except Exception as exc:  # noqa: BLE001 - diagnostics must never fail the step
        return f"(could not open {WSL_DETAILS_DIALOG!r}: {type(exc).__name__}: {exc})"


def wsl_evidence(context) -> str:
    """KVM device, account groups, logs, ``nsl doctor``, ``nsl list``, and Details dialog text."""
    out, _ = base.run_ssh(context, WSL_DIAGNOSTICS, timeout=NSL_LIST_TIMEOUT + NSL_DOCTOR_TIMEOUT + 30)
    details = wsl_details_text()
    sections = [section for section in (out.rstrip(), f"== {WSL_DETAILS_DIALOG}\n{details}") if section]
    combined = "\n".join(sections) + "\n"
    try:
        path = os.path.join(base.resolve_results_dir(context), "chairlift_wsl_diagnostics.txt")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(combined)
        print(f"CHAIRLIFT wsl: saved failure diagnostics to {path}", flush=True)
    except Exception as exc:  # noqa: BLE001 - the failure message still carries the evidence
        print(f"CHAIRLIFT wsl: could not save failure diagnostics: {exc}", flush=True)
    # Return the full evidence: the readiness-timeout skip greps it for a
    # marker that sits mid-stream in the nsl journal section. Slicing a tail
    # here loses the marker whenever later sections run long (#1461).
    # Failure messages slice to [-6000:] at their raise sites instead.
    return combined


def wsl_capability_skip(text: str) -> str:
    """Return the unsupported-architecture sentence in ``text``, or an empty string."""
    for message in WSL_UNSUPPORTED_MESSAGES:
        if message in text:
            return message
    return ""


def wsl_failure_message(text: str, want_on: bool) -> str:
    """Return the terminal ChairLift failure subtitle in ``text``, or an empty string."""
    messages = WSL_ENABLE_FAILURE_MESSAGES if want_on else WSL_DISABLE_FAILURE_MESSAGES
    for message in messages:
        if message in text:
            return message
    return ""


def expected_wsl_grants(developer_was_off: bool, needs_kvm_grant: bool) -> list[str]:
    """Ordered privileged helper actions ChairLift runs when turning WSL Mode on."""
    grants: list[str] = []
    if developer_was_off:
        grants.append("dx-enable")
    if needs_kvm_grant:
        grants.append("kvm-enable")
    return grants


def parse_os_release_pretty_name(output: str) -> str:
    """Extract ``PRETTY_NAME`` from ``/etc/os-release`` output."""
    for line in output.splitlines():
        stripped = line.strip()
        if stripped.startswith("PRETTY_NAME="):
            value = stripped.partition("=")[2].strip()
            if len(value) >= 2 and value[0] == value[-1] and value[0] in {'"', "'"}:
                value = value[1:-1]
            return value
    return ""


def wsl_switch():
    return base._row_switch(base._window(), WSL_ROW)


def wsl_switch_ready(context, want_on: bool):
    """The switch once it is sensitive and shows the state the step expects."""
    switch = wsl_switch()
    return switch if switch.sensitive and bool(switch.checked) != want_on else None


def _clean_up_before_skip(context) -> None:
    """Release what this scenario started before behave skips the rest."""
    if getattr(context, "chairlift_agent_started", False):
        try:
            base.stop_password_agent(context)
        except Exception as exc:  # noqa: BLE001 - a skip must still happen
            print(f"WARNING: [chairlift] stopping the password agent for the skip failed: {exc}", flush=True)
    if getattr(context, "chairlift_launched", None):
        try:
            base.stop_app_instances(base.PROCESS)
        except Exception as exc:  # noqa: BLE001
            print(f"WARNING: [chairlift] stopping Control Center for the skip failed: {exc}", flush=True)
    if getattr(context, "chairlift_wsl_initial", None) == "off":
        try:
            restore_wsl_state(context, remove_on_failure=False)
        except Exception as exc:  # noqa: BLE001
            print(f"WARNING: [chairlift] restoring WSL Mode for the skip failed: {exc}", flush=True)


@step("WSL Mode is off on the system")
def wsl_is_off_on_the_system(context) -> None:
    state = wsl_system_state(context)
    summary = describe_wsl_state(state)
    assert state["kvm_exists"] == "yes", (
        f"/dev/kvm is missing on this guest, so WSL Mode cannot run: {summary}"
    )
    if state["running"]:
        context.scenario.skip(
            f"WSL Mode is already running, so this scenario cannot test turning it on: {summary}"
        )
        return
    assert not state["exists"], (
        "a ChairLift-managed nsl machine already exists before the scenario "
        f"({state['machine']}): {summary}"
    )
    context.chairlift_wsl_initial = "off"
    context.chairlift_wsl_needs_kvm_grant = (
        state["kvm_rw"] != "yes" or state["kvm_group_member"] != "yes"
    )
    context.chairlift_wsl_other_machines = dict(state["other_machines"])
    context.chairlift_wsl_flips = []
    print(
        f"CHAIRLIFT wsl: before the scenario WSL Mode is off (no managed nsl machine): {summary}",
        flush=True,
    )


def _flip_wsl(context, want_on: bool) -> None:
    what = f"sensitive {WSL_ROW!r} switch showing {'off' if want_on else 'on'}"
    try:
        switch = base._poll(what, base.ROW_TIMEOUT, lambda: wsl_switch_ready(context, want_on))
    except AssertionError as error:
        try:
            text = dev.row_text(nav.row_node(base._window(), WSL_ROW))
        except Exception as exc:  # noqa: BLE001 - the failure below still names the original error
            text = f"(row not readable: {exc})"
        unsupported = wsl_capability_skip(text)
        if unsupported:
            _clean_up_before_skip(context)
            context.scenario.skip(f"this host does not support the built-in WSL Mode engine: {unsupported}")
            return
        raise AssertionError(f"{error}; {WSL_ROW!r} row says {text!r}\n{wsl_evidence(context)[-6000:]}") from None

    if not want_on:
        pre_off = wsl_system_state(context)
        context.chairlift_wsl_other_machines_before_off = dict(pre_off["other_machines"])

    grants = (
        expected_wsl_grants(
            bool(getattr(context, "chairlift_developer_was_off", False)),
            bool(getattr(context, "chairlift_wsl_needs_kvm_grant", False)),
        )
        if want_on
        else []
    )
    context.chairlift_wsl_flips = getattr(context, "chairlift_wsl_flips", []) + [{
        "want_on": want_on,
        "expected_grants": grants,
        "prompts_before": base.agent_prompts(context),
        "started": time.monotonic(),
    }]
    row_before = dev.row_text(switch.parent)
    used = base.activate(switch)
    print(
        f"CHAIRLIFT wsl: flipped {WSL_ROW!r} {'on' if want_on else 'off'} with AT-SPI action {used!r}; "
        f"expected_grants={grants}; row was {row_before!r}",
        flush=True,
    )


@step('Turn on the "WSL Mode" switch')
def turn_on_the_wsl_switch(context) -> None:
    _flip_wsl(context, want_on=True)


@step('Turn off the "WSL Mode" switch')
def turn_off_the_wsl_switch(context) -> None:
    _flip_wsl(context, want_on=False)


def _wsl_flip_record(context, index: int) -> dict:
    flips = getattr(context, "chairlift_wsl_flips", [])
    assert len(flips) > index, f"no recorded WSL Mode switch flip at index {index}: {flips}"
    return flips[index]


def _assert_grant_entry(context, entries: list[dict], action: str, flip: dict) -> None:
    settled = base.outcomes(entries, action)
    assert settled, f"no action journal outcome recorded for {action}\n{base.auth_evidence(context)}"
    outcome = settled[-1]
    attempts = base.attempts(entries, action)
    prompts = base.agent_prompts(context) - flip["prompts_before"]
    print(
        f"CHAIRLIFT wsl: grant {action} outcome={outcome.get('outcome')} "
        f"exit_code={outcome.get('exit_code')} {time.monotonic() - flip['started']:.1f}s after the click; "
        f"password prompts pkttyagent answered so far: {prompts}; "
        f"executed={outcome.get('executed')}",
        flush=True,
    )
    assert outcome.get("outcome") == "succeeded", (
        f"{action} did not succeed: {outcome}\n{base.auth_evidence(context)}"
    )
    assert attempts and base.pkexec_first(attempts[-1].get("would_run")) == ["pkexec", base.HELPER, action] and \
        attempts[-1].get("suppressed") == "no", (
        f"{action} was not journalled as a real pkexec run of {base.HELPER}: {attempts}"
    )


@step("The action journal records any WSL Mode privilege grants as succeeded")
def journal_records_wsl_grants(context) -> None:
    flip = _wsl_flip_record(context, 0)
    grants = list(flip["expected_grants"])
    if not grants:
        entries = base.read_journal(context)
        recorded = [
            action for action in WSL_GRANT_ACTIONS
            if base.outcomes(entries, action) or base.attempts(entries, action)
        ]
        for action in recorded:
            _assert_grant_entry(context, entries, action, flip)
        print(
            "CHAIRLIFT wsl: no privileged grant was required before enabling WSL Mode "
            "(Developer Mode and kvm access were already present); "
            f"recorded_grants={recorded}",
            flush=True,
        )
        return

    for action in grants:
        try:
            base._poll(
                f"action journal outcome for {action}",
                WSL_GRANT_TIMEOUT,
                lambda action=action: base.outcomes(base.read_journal(context), action),
            )
        except AssertionError as error:
            raise AssertionError(
                f"{error}\n{base.auth_evidence(context)}\n{wsl_evidence(context)[-6000:]}"
            ) from None
        _assert_grant_entry(context, base.read_journal(context), action, flip)

    prompts = base.agent_prompts(context) - flip["prompts_before"]
    assert prompts >= 1, (
        f"WSL Mode grants {grants} succeeded but pkttyagent answered no password prompt, "
        f"so something else authorized them.\n{base.auth_evidence(context)}"
    )
    transcript, _ = base.run_ssh(context, f"cat {shlex.quote(base.agent_paths(context)[1])} 2>/dev/null")
    banners = [f"{base.POLKIT_ACTION_PREFIX}{action}" for action in grants]
    assert any(f"AUTHENTICATING FOR {banner}" in transcript for banner in banners), (
        f"pkttyagent answered a prompt, but not one for WSL Mode's grants ({grants}).\n"
        f"{base.auth_evidence(context)}"
    )


def wsl_host_is_nested_vm(context) -> bool:
    """True only when the DUT reports it is itself running inside a VM.

    The readiness-timeout skip is legitimate only on nested-virtualization
    hosts, where nsl's VM boots slowly through a second hypervisor layer
    (projectbluefin/testsuite#1599). On bare metal the same timeout means the
    guest never booted — a real failure (projectbluefin/testsuite#1606).
    ``--vm`` makes the probe report only VM hypervisors: container runtimes
    (docker, podman, systemd-nspawn, ...) print ``none``, so they count as
    "not nested". Fails closed: any probe error or unexpected output counts
    as "not nested".
    """
    try:
        out, rc = base.run_ssh(context, "systemd-detect-virt --vm 2>/dev/null || true", timeout=30)
        if rc != 0:
            return False
        virt = out.strip().splitlines()[-1].strip() if out.strip() else ""
    except Exception:  # noqa: BLE001
        return False
    return virt not in ("", "none", "unknown")


def _skip_if_nsl_readiness_timeout(context, evidence: str) -> bool:
    """Skip when nsl's fixed readiness limit expired on a nested-VM host.

    Returns True when the scenario was skipped (behave's skip raises in a real
    run; the return covers test doubles). The 90 s timeout means "host too
    slow" only on a nested guest; elsewhere it is a real failure (#1599/#1606).
    """
    if NSL_READINESS_TIMEOUT_MARKER not in evidence:
        return False
    if not wsl_host_is_nested_vm(context):
        print(
            "CHAIRLIFT wsl: not skipping: nsl's VM readiness limit expired on a host that is not a "
            "nested-virtualization guest, so this is a real failure (projectbluefin/testsuite#1606)",
            flush=True,
        )
        return False
    print(
        "CHAIRLIFT wsl: skipping: nsl's 90 s VM readiness limit expired before the nested VM "
        "booted on this host; see chairlift_wsl_diagnostics.txt",
        flush=True,
    )
    _clean_up_before_skip(context)
    context.scenario.skip(
        "this host's nested virtualization is too slow for nsl's 90 s VM readiness limit "
        "(projectbluefin/testsuite#1599)"
    )
    return True


def _wait_for_wsl_switch_state(context, want_on: bool, timeout: float, what: str) -> str:
    def probe():
        window = base._window()
        row = nav.row_node(window, WSL_ROW)
        text = dev.row_text(row)
        switch = base._row_switch(window, WSL_ROW)
        if switch.sensitive and bool(switch.checked) == want_on:
            return ("ready", switch, text)
        failure = wsl_failure_message(text, want_on)
        if failure:
            return ("failed", failure, text)
        return None

    try:
        status, detail, text = base._poll(what, timeout, probe)
    except AssertionError as error:
        try:
            text = dev.row_text(nav.row_node(base._window(), WSL_ROW))
        except Exception as exc:  # noqa: BLE001
            text = f"(row not readable: {exc})"
        evidence = wsl_evidence(context)
        if want_on and _skip_if_nsl_readiness_timeout(context, evidence):
            return text
        raise AssertionError(
            f"{error}; {WSL_ROW!r} row says {text!r}\n{base.auth_evidence(context)}\n{evidence[-6000:]}"
        ) from None

    if status == "failed":
        evidence = wsl_evidence(context)
        if want_on and _skip_if_nsl_readiness_timeout(context, evidence):
            return text
        raise AssertionError(
            f"{WSL_ROW!r} reported a failure instead of turning {'on' if want_on else 'off'}: "
            f"{detail!r}; row says {text!r}\n{base.auth_evidence(context)}\n{evidence[-6000:]}"
        )

    if want_on:
        assert "Log out and back in" not in text and "not ready yet" not in text, (
            f"{WSL_ROW!r} is not ready (must not treat awaiting-login or unready state as ready): "
            f"{text!r}\n{wsl_evidence(context)[-6000:]}"
        )

    state = "on" if want_on else "off"
    print(f"CHAIRLIFT wsl: Control Center shows {WSL_ROW!r} {state}; row says {text!r}", flush=True)
    return text


@step("Control Center shows WSL Mode turned on")
def control_center_shows_wsl_on(context) -> None:
    _wait_for_wsl_switch_state(
        context,
        True,
        WSL_ACTION_TIMEOUT,
        "Control Center showing WSL Mode on and sensitive",
    )


@step("Control Center shows WSL Mode turned off")
def control_center_shows_wsl_off(context) -> None:
    _wait_for_wsl_switch_state(
        context,
        False,
        WSL_DISABLE_TIMEOUT,
        "Control Center showing WSL Mode off and sensitive",
    )


@step("The managed WSL Mode machine is running and answers commands")
def managed_wsl_machine_is_running(context) -> None:
    def running():
        state = wsl_system_state(context)
        return state if state["nsl_bin"] and state["running"] else None

    try:
        state = base._poll("managed nsl machine listed as running", WSL_STATE_TIMEOUT, running)
    except AssertionError as error:
        raise AssertionError(f"{error}\n{wsl_evidence(context)[-6000:]}") from None

    machine = str(state["machine"])
    cli = str(state["nsl_bin"])
    assert machine == NEW_MANAGED_MACHINE, (
        f"expected ChairLift to start the {NEW_MANAGED_MACHINE!r} machine, got {machine!r}: "
        f"{describe_wsl_state(state)}"
    )
    assert state["kvm_group_member"] == "yes", (
        "the test user is still not in the kvm group after enabling WSL Mode: "
        f"{describe_wsl_state(state)}\n{wsl_evidence(context)[-6000:]}"
    )

    context.chairlift_wsl_machine = machine
    print(
        f"CHAIRLIFT wsl: fresh SSH login sees {cli} and managed machine {machine!r} running: "
        f"{describe_wsl_state(state)}",
        flush=True,
    )

    # Exact readiness command ChairLift's devtools.nslProbe uses (--cd / keeps
    # it independent of host working directory translation).
    probe_cmd = f"{_BREW_PATH_EXPORT}{shlex.quote(cli)} run -m {shlex.quote(machine)} --cd / true"
    out, rc = base.run_ssh(context, probe_cmd, timeout=NSL_COMMAND_TIMEOUT)
    assert rc == 0, (
        f"{cli} run -m {machine} --cd / true failed (rc={rc}): {out[-2000:]}\n{wsl_evidence(context)[-6000:]}"
    )

    os_cmd = f"{_BREW_PATH_EXPORT}{shlex.quote(cli)} run -m {shlex.quote(machine)} --cd / cat /etc/os-release"
    os_out, os_rc = base.run_ssh(context, os_cmd, timeout=NSL_COMMAND_TIMEOUT)
    pretty = parse_os_release_pretty_name(os_out)
    assert os_rc == 0 and pretty, (
        f"{cli} run -m {machine} --cd / cat /etc/os-release failed (rc={os_rc}): "
        f"{os_out[-2000:]}\n{wsl_evidence(context)[-6000:]}"
    )
    print(
        f"CHAIRLIFT wsl: {cli} run -m {machine} --cd / true succeeded (rc=0); "
        f"guest os-release={pretty!r}",
        flush=True,
    )


@step("The managed WSL Mode machine is stopped and still exists")
def managed_wsl_machine_is_stopped(context) -> None:
    expected_machine = getattr(context, "chairlift_wsl_machine", NEW_MANAGED_MACHINE)
    expected_others = getattr(
        context,
        "chairlift_wsl_other_machines_before_off",
        getattr(context, "chairlift_wsl_other_machines", {}),
    )

    def stopped():
        state = wsl_system_state(context)
        return state if state["exists"] and not state["running"] else None

    try:
        state = base._poll("managed nsl machine stopped and still existing", WSL_STATE_TIMEOUT, stopped)
    except AssertionError as error:
        raise AssertionError(
            f"{error}; current state: {describe_wsl_state(wsl_system_state(context))}\n"
            f"{wsl_evidence(context)[-6000:]}"
        ) from None

    assert state["machine"] == expected_machine, (
        f"managed machine changed from {expected_machine!r} to {state['machine']!r}: "
        f"{describe_wsl_state(state)}"
    )
    assert state["exists"] and not state["running"], (
        f"managed machine must be stopped and still exist: {describe_wsl_state(state)}"
    )
    assert state["other_machines"] == expected_others, (
        "turning WSL Mode off changed other nsl machines: "
        f"before={expected_others}, after={state['other_machines']}; {describe_wsl_state(state)}"
    )
    _wait_for_wsl_switch_state(
        context,
        False,
        WSL_STATE_TIMEOUT,
        "Control Center showing WSL Mode off after the disable",
    )
    print(
        f"CHAIRLIFT wsl: managed machine {state['machine']!r} is stopped and still exists; "
        f"other machines untouched ({state['other_machines']}); {describe_wsl_state(state)}",
        flush=True,
    )


def stop_wsl_cli(context) -> dict[str, str]:
    """Stop any in-flight user ``nsl`` CLI command so it cannot finish after cleanup."""
    out, rc = base.run_ssh(context, WSL_CLI_STOP, timeout=NSL_STOP_GRACE + NSL_KILL_GRACE + 30)
    state = base._key_values(out)
    if rc != 0 or "nsl_cli_left" not in state:
        raise AssertionError(f"could not check for a running nsl CLI (rc={rc}): {out[-1000:]}")
    return state


def restore_wsl_state(context, remove_on_failure: bool = False) -> None:
    """Cleanup: stop any in-flight helper or ``nsl`` CLI, then stop the managed machine.

    Only touches the ChairLift-managed machine when the initial check proved
    none existed before this scenario started. Never runs ``nsl shutdown`` and
    never touches user-owned machines. When ``remove_on_failure`` is True, also
    removes the stopped managed machine this scenario created so a ``@retry``
    starts from the same clean state ("no ChairLift-managed nsl machine exists").
    """
    if getattr(context, "chairlift_wsl_initial", None) != "off":
        return

    helper = dev.stop_docker_helper(context)
    if helper.get("helper_left") != "no":
        raise AssertionError(
            f"a ChairLift helper survived WSL cleanup: {helper}"
        )
    if helper.get("helper_running") == "yes":
        print(
            "WARNING: [chairlift] the WSL scenario left chairlift-helper running; stopped it",
            flush=True,
        )

    cli_state = stop_wsl_cli(context)
    if cli_state.get("nsl_cli_left") != "no":
        raise AssertionError(f"an nsl CLI process survived cleanup: {cli_state}")
    if cli_state.get("nsl_cli_running") == "yes":
        print(
            "WARNING: [chairlift] the WSL scenario left an nsl CLI command running; stopped it",
            flush=True,
        )

    state = wsl_system_state(context)
    cli = str(state["nsl_bin"])
    machine = str(state["machine"])
    if not cli or not state["exists"]:
        return

    if state["running"]:
        out, rc = base.run_ssh(
            context,
            f"{_BREW_PATH_EXPORT}{shlex.quote(cli)} stop {shlex.quote(machine)}",
            timeout=NSL_STOP_TIMEOUT,
        )
        after = wsl_system_state(context)
        if rc != 0 or after["running"]:
            raise AssertionError(
                f"could not stop managed nsl machine {machine!r} (rc={rc}): "
                f"{out[-1000:]} {describe_wsl_state(after)}"
            )
        print(
            f"WARNING: [chairlift] the scenario left managed nsl machine {machine!r} running; "
            f"stopped it: {describe_wsl_state(after)}",
            flush=True,
        )
        state = after

    if remove_on_failure and state["exists"]:
        out, rc = base.run_ssh(
            context,
            f"{_BREW_PATH_EXPORT}{shlex.quote(cli)} remove {shlex.quote(machine)} --yes",
            timeout=NSL_STOP_TIMEOUT,
        )
        after = wsl_system_state(context)
        if rc != 0 or after["exists"]:
            raise AssertionError(
                f"could not remove failed-attempt managed nsl machine {machine!r} (rc={rc}): "
                f"{out[-1000:]} {describe_wsl_state(after)}"
            )
        print(
            f"WARNING: [chairlift] removed managed nsl machine {machine!r} after failed attempt "
            f"so a retry starts clean: {describe_wsl_state(after)}",
            flush=True,
        )

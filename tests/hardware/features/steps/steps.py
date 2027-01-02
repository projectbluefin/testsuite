"""Hardware emulation step definitions.

Generic SSH steps (Run SSH command, SSH command return code is, etc.) come from
tests/shared/ssh_steps.py via environment.py.

Only hardware-specific custom steps are defined here.
"""

from behave import step

from tests.shared.ssh_steps import run_ssh


@step("Audio output sink is detected")
def audio_output_sink_is_detected(context) -> None:
    stdout, rc = run_ssh(
        context,
        r"pactl list sinks short 2>/dev/null | grep -v 'auto_null\|dummy'",
    )
    # grep rc=0 → at least one real sink line found; rc=1 → no matches (no real sinks)
    assert rc == 0 and stdout.strip(), (
        f"No real audio sinks detected (pactl rc={rc})\n"
        f"pactl output: {stdout!r}"
    )


@step("PipeWire reports no startup errors")
def pipewire_reports_no_startup_errors(context) -> None:
    active_stdout, active_rc = run_ssh(
        context, "systemctl --user is-active pipewire.service"
    )
    assert active_rc == 0 and active_stdout.strip() == "active", (
        f"pipewire.service is not active: rc={active_rc}, output={active_stdout!r}"
    )
    journal_stdout, journal_rc = run_ssh(
        context,
        "journalctl --user -u pipewire -b --no-pager -p err 2>/dev/null",
    )
    assert journal_rc == 0, (
        f"journalctl for pipewire failed: rc={journal_rc}\n{journal_stdout}"
    )
    matches = [line for line in journal_stdout.splitlines() if "pipewire" in line.lower()]
    assert not matches, (
        "PipeWire startup errors found:\n" + "\n".join(matches)
    )


@step("TPM 2.0 capabilities can be queried")
def tpm_capabilities_can_be_queried(context) -> None:
    """Query the live TPM 2.0 chip via tpm2_getcap or systemd's TSS2 stack."""
    _, has_tpm2_getcap_rc = run_ssh(context, "command -v tpm2_getcap >/dev/null 2>&1")
    if has_tpm2_getcap_rc == 0:
        # /dev/tpmrm0 is typically 0660 root:tss; bluefin-test is not in tss.
        stdout, rc = run_ssh(context, "sudo -n tpm2_getcap properties-fixed 2>&1")
        assert rc == 0 and "TPM2_PT_FAMILY_INDICATOR" in stdout, (
            f"tpm2_getcap failed (rc={rc})\noutput: {stdout!r}"
        )
        return

    # Images without tpm2-tools (e.g. Dakota / GNOME OS) still ship libtss2 +
    # systemd's TPM2 stack: verify the kernel reports TPM 2.0 and query live
    # PCR banks over /dev/tpmrm0 via systemd-analyze.
    version_out, version_rc = run_ssh(
        context, "cat /sys/class/tpm/tpm0/tpm_version_major 2>&1"
    )
    assert version_rc == 0 and version_out.strip() == "2", (
        f"Expected TPM major version 2 in sysfs (rc={version_rc}): {version_out!r}"
    )
    pcrs_out, pcrs_rc = run_ssh(context, "sudo -n systemd-analyze pcrs 2>&1")
    has_pcr_row = any(
        len(line.split()) >= 3 and line.split()[0] == "0"
        for line in pcrs_out.splitlines()
    )
    assert pcrs_rc == 0 and has_pcr_row, (
        f"systemd-analyze pcrs failed to query TPM 2.0 (rc={pcrs_rc})\n"
        f"output: {pcrs_out!r}"
    )


@step("Watchdog device is configured")
def watchdog_device_is_configured(context) -> None:
    """Verify the hardware watchdog is configured via wdctl or kernel sysfs."""
    # /dev/watchdog is 0600 root:root; unprivileged wdctl fails with EACCES.
    stdout, rc = run_ssh(context, "sudo -n wdctl 2>&1")
    if rc == 0 and "Device:" in stdout:
        return

    lower = stdout.lower()
    fallback_allowed = (
        rc == 127
        or "command not found" in lower
        or "already in use" in lower
        or "device or resource busy" in lower
    )
    assert fallback_allowed, (
        f"wdctl failed without reporting a busy/missing-binary state (rc={rc})\n"
        f"output: {stdout!r}"
    )

    sysfs_out, sysfs_rc = run_ssh(
        context,
        'for d in /sys/class/watchdog/watchdog*; do '
        '[ -d "$d" ] || continue; '
        'id=$(cat "$d/identity" 2>/dev/null); '
        'to=$(cat "$d/timeout" 2>/dev/null); '
        "printf '%s\\t%s\\t%s\\n' \"$d\" \"$id\" \"$to\"; "
        'done',
    )
    assert sysfs_rc == 0, (
        f"Failed to inspect /sys/class/watchdog (rc={sysfs_rc}): {sysfs_out!r}"
    )
    for line in sysfs_out.splitlines():
        parts = line.split("\t")
        if (
            len(parts) == 3
            and parts[1].strip()
            and parts[2].strip().isdigit()
            and int(parts[2].strip()) > 0
        ):
            return
    raise AssertionError(
        f"No configured hardware watchdog found in wdctl (rc={rc}, output={stdout!r}) "
        f"or /sys/class/watchdog ({sysfs_out!r})"
    )


def _parse_loginctl_sessions(text: str) -> list[dict[str, str]]:
    """Parse blank-line-separated Key=value blocks from `loginctl show-session`."""
    sessions: list[dict[str, str]] = []
    current: dict[str, str] = {}
    for line in text.splitlines() + [""]:
        key, sep, value = line.partition("=")
        if sep:
            current[key.strip()] = value.strip()
        elif current:
            sessions.append(current)
            current = {}
    return sessions


@step("Wayland session is active")
def wayland_session_is_active(context) -> None:
    """Verify at least one active non-greeter logind session runs Wayland."""
    # Check every session: SSH (tty) and user@1001 manager (unspecified) sessions
    # appear ahead of GDM's graphical Wayland session in `loginctl list-sessions`.
    stdout, rc = run_ssh(
        context,
        "for s in $(loginctl list-sessions --no-legend 2>/dev/null | awk '{print $1}'); do "
        'loginctl show-session "$s" -p Id -p Type -p State -p Class 2>/dev/null; echo; '
        "done",
    )
    assert rc == 0, f"Failed to query loginctl sessions (rc={rc}): {stdout!r}"
    sessions = _parse_loginctl_sessions(stdout)
    wayland_sessions = [
        s
        for s in sessions
        if s.get("Type") == "wayland"
        and not s.get("Class", "").startswith("greeter")
        and s.get("State", "active") in ("active", "online")
    ]
    assert wayland_sessions, (
        "No active Wayland user session found in loginctl.\n"
        f"Observed sessions: {sessions!r}"
    )

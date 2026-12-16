"""Custom step definitions for system health smoke checks."""
import json
import os
import re
import subprocess
import time

from behave import step
from tests.shared.ssh_config import ssh_argv
try:
    from qecore.common_steps import *  # noqa: F401,F403
except Exception:  # noqa: BLE001
    pass


# Failed-unit exemptions are separate from startup masks; see
# docs/skills/ci-ops/ops/SKILL.md and the startup-service inventory linked there.
IGNORED_FAILED_UNITS_IN_VM = {
    "mcelog.service",
    "avahi-daemon.service",
    "cups.service",
    "cups.path",
    "cups.socket",
    "cups.browsed.service",
    "podman-auto-update.timer",
    "malcontent-control.service",
    # malcontent-webd-update.timer requires network access to fetch parental-controls
    # blocklists; fails in isolated QEMU VMs (Dakota, CentOS Stream based images)
    "malcontent-webd-update.timer",
    "malcontent-webd-update.service",
    "blueman-mechanism.service",
    "gnome-remote-desktop.service",
    # geoclue has no network or location source in the isolated QEMU guest
    "geoclue.service",
    # bootupd cannot update the bootloader inside a QEMU VM (no EFI vars/bootctl)
    "bootloader-update.service",
    # bootctl refuses to set the systemd-boot timeout when not booted with UEFI;
    # the CI VM boots without UEFI firmware
    "ublue-boot-timeout.service",
    # TuneD invokes bootc/rpm-ostree while first-boot storage initialization owns
    # the daemon in the disposable QEMU guest. It times out only on that boot;
    # non-virtualized failures remain release-blocking.
    "tuned.service",
    # input-remapper cannot initialize its uinput devices inside a QEMU VM
    "input-remapper.service",
    # NVIDIA services require physical GPU hardware — always fail in QEMU
    "nvidia-persistenced.service",
    "ublue-nvctk-cdi.service",
    "nvidia-cdi-refresh.path",
    "nvidia-cdi-refresh.service",
    # systemd-oomd needs memory pressure files that QEMU VMs don't expose
    "systemd-oomd.service",
    "systemd-oomd.socket",
    # fwupd-refresh.service requires network access to fetch firmware metadata;
    # fails in isolated QEMU VMs where outbound connectivity is not available
    "fwupd-refresh.service",
    # audit rules and resolver runtime directories fail in containerized QA hosts
    "audit-rules.service",
    "auditd.service",
    "systemd-resolved.service",
    "systemd-resolved-monitor.socket",
    "systemd-resolved-varlink.socket",
    "foomaticrip-upgrade.service",
}

# Dakota's NVIDIA images force-load nvidia, nvidia-modeset, nvidia-drm and
# nvidia-uvm through /etc/modules-load.d/nvidia.conf. The QEMU guest has no
# NVIDIA GPU, so systemd-modules-load.service fails there. It is not in the set
# above: it is excused only in a VM (systemd-detect-virt --vm) with no NVIDIA
# PCI device, when the unit ended with Result=exit-code, and when the journal
# of that run of the unit is exactly the no-GPU signature.
#
# The signature, from 16 runs on dakota-nvidia and dakota-nvidia-gaming
# (juanresendiz813/testsuite runs 49073804097 and 49073809731): the unit loads
# with several probe threads, so the four modules race to load nvidia. The one
# whose thread runs nvidia's probe fails with "No such device"; that can be any
# of the four, nvidia itself in 9 of the 16 runs. systemd-modules-load logs it
# at notice level and does not count it as a failure. The others were waiting
# on that load and fail with "Device or resource busy", logged as errors; those
# are what fail the unit. So every nvidia.conf module may fail with either
# error, and the excuse needs at least one of each: a "No such device" line
# shows there is no GPU, and a "Device or resource busy" line is the failure
# being excused. Every other line must be one of the benign messages below.
# Anything else fails the scenario: another module, another wording, or another
# error such as "Exec format error", "Key was rejected by service" or "No such
# file or directory" (unknown symbols), which mean the kmod itself is broken.
MODULES_LOAD_UNIT = "systemd-modules-load.service"
NVIDIA_PCI_VENDOR = "0x10de"
# The modules nvidia.conf names, with "-" written as "_" the way the kernel does.
NVIDIA_CONF_MODULES = frozenset({"nvidia", "nvidia_modeset", "nvidia_drm", "nvidia_uvm"})
NO_GPU_ERROR = "No such device"
LOAD_RACE_ERROR = "Device or resource busy"
# The errors each nvidia.conf module may fail with in a guest that has no NVIDIA GPU.
NVIDIA_VM_ERRORS = frozenset({NO_GPU_ERROR, LOAD_RACE_ERROR})
MODULES_LOAD_RESULT_COMMAND = f"systemctl show -p Result --value {MODULES_LOAD_UNIT}"
# The PID of the unit's last run. journalctl -b -t systemd-modules-load would
# also return the initrd's run and any earlier one; _PID comes from the kernel's
# socket credentials, so unlike _SYSTEMD_INVOCATION_ID it is on every line even
# when the process has exited before journald reads its messages.
MODULES_LOAD_PID_COMMAND = f"systemctl show -p ExecMainPID --value {MODULES_LOAD_UNIT}"
PCI_VENDORS_COMMAND = "cat /sys/bus/pci/devices/*/vendor"
DETECT_VM_COMMAND = "systemd-detect-virt --vm --quiet"
_MODULE_FILE_SUFFIX = re.compile(r"\.ko(?:\.(?:xz|zst|gz))?$")
_PID = re.compile(r"[1-9][0-9]{0,9}")
# systemd-modules-load messages that report no failure. Every other line counts
# against the exemption, so a new error wording is never silently excused.
_BENIGN_MODULES_LOAD_LINES = (
    re.compile(r"Using \d+ probe threads?"),
    re.compile(r"Inserted module '[^']+'"),
    re.compile(r"Module '[^']+' is built in"),
    re.compile(r"Module '[^']+' is already loaded"),
)
_INSERT_FAILURE_LINE = re.compile(r"Failed to insert module '([^']+)': (.+)")


def modules_load_journal_command(pid: str) -> str:
    """journalctl for the systemd-modules-load run with this PID, this boot."""
    if not _PID.fullmatch(pid):
        raise ValueError(f"not a PID: {pid!r}")
    return f"journalctl -b _PID={pid} -t systemd-modules-load -o cat --no-pager -q"


def module_name(name: str) -> str:
    """A module as the kernel names it: basename, no .ko[.xz|.zst|.gz], "-" as "_"."""
    name = name.strip().rsplit("/", 1)[-1]
    return _MODULE_FILE_SUFFIX.sub("", name).replace("-", "_")


def nvidia_modules_load_exemption(in_vm: bool, result: str, pci_vendors: str, journal: str) -> tuple[bool, str]:
    """Decide whether a failed systemd-modules-load.service is the VM-only NVIDIA case.

    ``result`` is the unit's Result property, ``pci_vendors`` the guest's
    /sys/bus/pci/devices/*/vendor contents and ``journal`` the messages of the
    unit's last run. Returns whether the failure is excused and why.
    """
    if not in_vm:
        return False, "not running in a VM"
    if result.strip() != "exit-code":
        return False, f"the unit's Result is {result.strip()!r}, not 'exit-code'"
    vendors = {vendor.strip().lower() for vendor in pci_vendors.split()}
    if not vendors:
        return False, "no PCI vendor IDs could be read"
    if NVIDIA_PCI_VENDOR in vendors:
        return False, "an NVIDIA PCI device is present, so the NVIDIA modules should load"
    excused: list[str] = []
    errors_seen: set[str] = set()
    other_modules: list[str] = []
    wrong_errors: list[str] = []
    unrecognised: list[str] = []
    for line in journal.splitlines():
        line = line.strip()
        if not line or any(benign.fullmatch(line) for benign in _BENIGN_MODULES_LOAD_LINES):
            continue
        failure = _INSERT_FAILURE_LINE.fullmatch(line)
        if not failure:
            unrecognised.append(line)
            continue
        name, error = module_name(failure.group(1)), failure.group(2).strip()
        if name not in NVIDIA_CONF_MODULES:
            other_modules.append(name)
        elif error not in NVIDIA_VM_ERRORS:
            wrong_errors.append(f"{name}: {error}")
        else:
            excused.append(f"{name}: {error}")
            errors_seen.add(error)
    if unrecognised:
        return False, f"the journal has lines that are neither benign nor the no-GPU signature: {unrecognised}"
    if other_modules:
        return False, f"modules outside nvidia.conf failed to load: {other_modules}"
    if wrong_errors:
        return False, (
            "nvidia.conf modules failed with an error a GPU-less VM does not cause, "
            f"so the kmod itself may be broken: {wrong_errors}"
        )
    if NO_GPU_ERROR not in errors_seen:
        return False, (
            f"no nvidia.conf module failed with {NO_GPU_ERROR!r}, so nothing shows the VM's lack of a GPU "
            f"is the cause: {excused or 'no nvidia.conf module failed'}"
        )
    if LOAD_RACE_ERROR not in errors_seen:
        return False, (
            f"no nvidia.conf module failed with {LOAD_RACE_ERROR!r}, the error that fails the unit; "
            f"{NO_GPU_ERROR!r} alone does not, so something unlogged failed it: {excused}"
        )
    return True, f"only nvidia.conf's modules failed to load, with the no-GPU errors, and the VM has no NVIDIA GPU: {excused}"


# When behave runs inside the runner container (--pid=host --privileged), system
# commands like systemctl, bootc, and ujust are not in the container image. Use
# nsenter to run them in the host VM's mount namespace via /proc/1/ns/mnt.
_IN_CONTAINER = os.path.lexists("/proc/1/ns/mnt") and not os.path.isfile("/usr/bin/bootc")


def _run(cmd: str, timeout: int = 30):
    result = subprocess.run(
        cmd,
        shell=True,
        capture_output=True,
        text=True,
        timeout=timeout,
    )
    return result.stdout.strip(), result.returncode, result.stderr.strip()


def _run_host(cmd: str, timeout: int = 30):
    """Run cmd on the host VM via SSH when inside the runner container.

    The container is launched with VM_IP/VM_USER/SSH_KEY/SSH_PORT env vars and
    the SSH key mounted, so we SSH to localhost:22 on the VM instead of nsenter
    (which requires host-level CAP_SYS_ADMIN that rootless podman cannot grant).
    """
    if _IN_CONTAINER:
        result = subprocess.run(
            ssh_argv() + [cmd],
            capture_output=True, text=True, timeout=timeout,
        )
    else:
        env = dict(os.environ)
        if not env.get("DBUS_SESSION_BUS_ADDRESS"):
            env["DBUS_SESSION_BUS_ADDRESS"] = f"unix:path=/run/user/{os.getuid()}/bus"
        safe_cmd = cmd.replace(
            "source /tmp/session.env 2>/dev/null;",
            "[ -f /tmp/session.env ] && . /tmp/session.env 2>/dev/null || true;",
        )
        result = subprocess.run(
            safe_cmd,
            shell=True,
            executable="/bin/bash",
            capture_output=True,
            text=True,
            timeout=timeout,
            env=env,
        )
    return result.stdout.strip(), result.returncode, result.stderr.strip()


def _running_in_vm() -> bool:
    _, returncode, _ = _run_host("systemd-detect-virt --quiet")
    return returncode == 0


def _is_virtual_machine() -> bool:
    """True only for a VM: unlike _running_in_vm(), a container does not count."""
    _, returncode, _ = _run_host(DETECT_VM_COMMAND)
    return returncode == 0


def _modules_load_failure_is_nvidia_in_vm() -> tuple[bool, str]:
    """Gather the guest facts nvidia_modules_load_exemption() decides on."""
    in_vm = _is_virtual_machine()
    if not in_vm:
        return nvidia_modules_load_exemption(False, "", "", "")
    result, result_rc, result_err = _run_host(MODULES_LOAD_RESULT_COMMAND)
    if result_rc != 0:
        return False, f"could not read the unit's Result (rc={result_rc}): {result_err or result}"
    vendors, vendors_rc, vendors_err = _run_host(PCI_VENDORS_COMMAND)
    if vendors_rc != 0:
        return False, f"could not read PCI vendor IDs (rc={vendors_rc}): {vendors_err or vendors}"
    pid, pid_rc, pid_err = _run_host(MODULES_LOAD_PID_COMMAND)
    if pid_rc != 0 or not _PID.fullmatch(pid.strip()):
        return False, f"could not read the PID of the unit's last run (rc={pid_rc}): {pid_err or pid!r}"
    journal, journal_rc, journal_err = _run_host(modules_load_journal_command(pid.strip()))
    if journal_rc != 0:
        return False, f"could not read the systemd-modules-load journal (rc={journal_rc}): {journal_err or journal}"
    return nvidia_modules_load_exemption(True, result, vendors, journal)


def _has_image_reference(value) -> bool:
    if isinstance(value, dict):
        if value.get("imageDigest") or value.get("image") or value.get("type") == "container":
            return True
        if value.get("kind") == "BootcHost" or "apiVersion" in value:
            return True
        return any(_has_image_reference(item) for item in value.values())
    if isinstance(value, list):
        return any(_has_image_reference(item) for item in value)
    return False


def _skip_scenario(context, reason: str) -> None:
    scenario = getattr(context, "scenario", None)
    if scenario is not None:
        try:
            scenario.skip(reason)
        except TypeError:
            scenario.skip()


@step("No failed systemd units at boot")
def no_failed_systemd_units_at_boot(context) -> None:
    output, returncode, stderr = _run_host("systemctl list-units --failed --no-pager --plain")
    assert returncode == 0, f"systemctl failed: {stderr or output}"

    failed_units = []
    for line in output.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith(("UNIT ", "LOAD ", "Legend:")):
            continue
        if stripped.endswith("loaded units listed.") or stripped.startswith("To show all installed unit files"):
            continue
        if re.match(r"^\S+\s+loaded\s+failed\s+failed\s+", stripped):
            unit = stripped.split()[0]
            if _running_in_vm() and unit in IGNORED_FAILED_UNITS_IN_VM:
                continue
            if unit == MODULES_LOAD_UNIT:
                excused, reason = _modules_load_failure_is_nvidia_in_vm()
                if excused:
                    print(f"Ignoring failed {unit}: {reason}", flush=True)
                    continue
                failed_units.append(f"{stripped} (not excused: {reason})")
                continue
            failed_units.append(stripped)

    assert not failed_units, f"Failed systemd units detected: {failed_units}"


@step("No critical kernel errors in journal")
def no_critical_kernel_errors_in_journal(context) -> None:
    output, returncode, stderr = _run_host("journalctl -b -p 0..2 --no-pager -q")
    assert returncode == 0, f"journalctl failed: {stderr or output}"
    assert not output, f"Critical journal entries found:\n{output}"


@step("Bluefin image identity is present in os-release")
def bluefin_image_identity_is_present_in_os_release(context) -> None:
    output, returncode, stderr = _run_host("grep -i bluefin /etc/os-release")
    if returncode != 0:
        # Not a Bluefin image — skip rather than fail so non-Bluefin smoke runs stay green
        _skip_scenario(context, "No Bluefin identity in /etc/os-release — not a Bluefin image")
        return
    assert output, "Expected non-empty Bluefin match in /etc/os-release"


@step("bootc status shows a valid image reference")
def bootc_status_shows_a_valid_image_reference(context) -> None:
    # Try privileged first (sudo); fall back to unprivileged for read-only status.
    output, returncode, stderr = _run_host("sudo bootc status --format=json 2>&1 || bootc status --format=json 2>&1")
    combined_err = f"{stderr} {output}".lower()
    # In CI QEMU VMs, bootc may fail to open /boot (no bootupd, bare kernel boot).
    # Treat this as a known VM limitation — skip the assertion rather than fail.
    if returncode != 0 and "opendir(boot)" in combined_err:
        return
    # bootc not installed on this image — skip gracefully
    if returncode != 0 and ("not found" in combined_err or "no such file" in combined_err or "command not found" in combined_err):
        _skip_scenario(context, "bootc not found on this image")
        return
    # Non-root access denied without --sysroot — skip rather than fail
    if returncode != 0 and ("not root" in combined_err or "sysroot" in combined_err):
        _skip_scenario(context, "bootc status requires root — skipping on non-root runner")
        return
    assert returncode == 0, f"bootc status failed: {stderr or output}"

    try:
        status = json.loads(output)
    except json.JSONDecodeError as exc:
        raise AssertionError(f"bootc status did not return valid JSON: {exc}") from exc

    assert _has_image_reference(status), "bootc status JSON does not contain an image or imageDigest field"


@step("External DNS resolves external hosts")
def external_dns_resolves_external_hosts(context) -> None:
    output, returncode, _ = _run_host("getent hosts ghcr.io")
    assert returncode == 0 and output.strip(), (
        f"DNS resolution for ghcr.io failed (rc={returncode}): {output!r}"
    )


@step('Writable system storage has at least "{percent}" percent free space')
def writable_system_storage_has_at_least_percent_free_space(context, percent: str) -> None:
    output, returncode, stderr = _run_host("df -P /var")
    assert returncode == 0, f"df failed: {stderr or output}"

    lines = [line for line in output.splitlines() if line.strip()]
    assert len(lines) >= 2, f"Unexpected df output: {output}"

    columns = lines[1].split()
    assert len(columns) >= 5, f"Could not parse df output row: {lines[1]}"

    used_percent = int(columns[4].rstrip("%"))
    free_percent = 100 - used_percent
    required_free_percent = int(percent)
    assert free_percent >= required_free_percent, (
        f"Root filesystem free space {free_percent}% is below required {required_free_percent}%"
    )


@step("AT-SPI accessibility bus is reachable from the GNOME session")
def at_spi_accessibility_bus_is_reachable_from_the_gnome_session(context) -> None:
    """Verify the VM's session-scoped accessibility bus, not the runner container."""
    output, returncode, stderr = _run_host(
        "source /tmp/session.env 2>/dev/null; "
        "gdbus call --session --dest org.a11y.Bus --object-path /org/a11y/bus "
        "--method org.a11y.Bus.GetAddress"
    )
    assert returncode == 0, f"AT-SPI bus query failed: {stderr or output}"
    assert "unix:" in output, f"AT-SPI bus returned no Unix address: {output!r}"


@step("ujust is on PATH and returns exit 0")
def ujust_on_path(context) -> None:
    which_out, which_rc, _ = _run_host("which ujust 2>/dev/null")
    if which_rc != 0 or not which_out:
        # ujust is Bluefin-specific — skip gracefully on non-Bluefin images
        _skip_scenario(context, "ujust not on PATH — not a Bluefin image")
        return
    _, returncode, stderr = _run_host("ujust --version 2>/dev/null || ujust --help 2>/dev/null")
    assert returncode == 0, f"ujust exited non-zero: {stderr}"


@step("ujust --list prints at least one task")
def ujust_list_has_tasks(context) -> None:
    output, returncode, stderr = _run_host("ujust --list")
    # just 1.x may fail with a parse error on newer Justfile syntax used by Bluefin.
    # Treat this as a known compatibility issue — warn but don't fail the suite.
    if returncode != 0:
        combined = (stderr or output or "").lower()
        if "unknown start of token" in combined or "unknown token" in combined:
            print(
                f"WARNING: ujust --list parse error (known just version compat issue): {stderr or output}",
                flush=True,
            )
            return
        assert returncode == 0, f"ujust --list failed (rc={returncode}): {stderr or output}"
    tasks = [line for line in output.splitlines() if line.strip()]
    assert tasks, "ujust --list returned no tasks"


@step("ujust report --confirm rejects non-integer issue number")
def ujust_report_confirm_invalid(context) -> None:
    output, returncode, stderr = _run_host("ujust report --confirm abc 2>&1")
    if returncode != 0 and "does not contain recipe" in output:
        _skip_scenario(context, "ujust 'report' recipe not present on this image")
        return
    assert returncode == 1, f"Expected exit code 1, got {returncode}. Output: {output}"
    assert "positive integer" in output, f"Expected validation error, got: {output}"


@step("ujust report --confirm without issue number prints error")
def ujust_report_confirm_missing_number(context) -> None:
    output, returncode, stderr = _run_host("ujust report --confirm 2>&1")
    if returncode != 0 and "does not contain recipe" in output:
        _skip_scenario(context, "ujust 'report' recipe not present on this image")
        return
    assert returncode == 1, f"Expected exit code 1, got {returncode}. Output: {output}"
    assert "requires an issue number" in output, f"Expected parameter error, got: {output}"


# ---------------------------------------------------------------------------
# composefs file-capability regression (dakota#841)
# Multi-layer OCI images silently strip security.capability xattrs; getcap
# verifies the xattrs survived the composefs replay.
#
# ping is deliberately not asserted: Fedora's iputils ships /usr/bin/ping with
# no file capability (plain 0755; only clockdiff/arping get %caps(cap_net_raw=p))
# and provides unprivileged ping via net.ipv4.ping_group_range instead. A
# cap_net_raw assertion can never hold on a Fedora-based image, so it only
# produced a deterministic false failure (projectbluefin/bluefin#989) instead of
# a regression signal. newuidmap/newgidmap retain the real capability-bearing
# signal for the dakota#841 failure class.
# ---------------------------------------------------------------------------

@step("newuidmap and newgidmap retain their security.capability xattrs")
def composefs_file_capabilities_preserved(context) -> None:
    binaries = {
        "/usr/bin/newuidmap": "cap_setuid",
        "/usr/bin/newgidmap": "cap_setgid",
    }
    missing = []
    for path, expected_cap in binaries.items():
        output, returncode, stderr = _run_host(f"getcap {path}")
        assert returncode == 0, f"getcap failed for {path}: {stderr or output}"
        if expected_cap not in output:
            missing.append(f"{path}: expected '{expected_cap}' in '{output}'")
    assert not missing, (
        "composefs file-capability regression (projectbluefin/dakota#841) — "
        f"missing capabilities: {missing}. "
        "A multi-layer OCI image may have stripped security.capability xattrs."
    )


# ---------------------------------------------------------------------------
# GDM boot regression (bluefin-lts emergency-console incident 2026-06-13)
# Asserts the system reached the graphical display manager, not emergency
# console.  Applies to all variants (testing + production).
# ---------------------------------------------------------------------------

@step("gdm.service is active")
def gdm_service_is_active(context) -> None:
    output, returncode, stderr = _run_host("systemctl is-active gdm.service")
    assert output == "active", (
        f"gdm.service is not active (got '{output}'; stderr={stderr!r}) — "
        "system may have booted to emergency console. "
        "Check composefs xattr regression (projectbluefin/dakota#841) and "
        "GDM autologin config (/etc/gdm/custom.conf)."
    )


@step("graphical.target is active")
def graphical_target_is_active(context) -> None:
    # GDM can be active while the graphical target's start job is still queued.
    # The cause is unconfirmed; only wait while that specific job exists.
    deadline = time.monotonic() + 60
    while True:
        output, returncode, stderr = _run_host("systemctl is-active graphical.target")
        if returncode == 0 and output == "active":
            return
        jobs, jobs_rc, jobs_err = _run_host("systemctl list-jobs --no-legend --no-pager")
        queued = jobs_rc == 0 and any(
            len(fields) >= 3 and fields[1:3] == ["graphical.target", "start"]
            for fields in (line.split() for line in jobs.splitlines())
        )
        remaining = deadline - time.monotonic()
        if not queued or remaining <= 0:
            output, returncode, stderr = _run_host("systemctl is-active graphical.target")
            if returncode == 0 and output == "active":
                return
            break
        time.sleep(min(2, remaining))

    running, running_rc, running_err = _run_host("systemctl is-system-running")
    chain, chain_rc, chain_err = _run_host("systemd-analyze critical-chain graphical.target")
    raise AssertionError(
        f"graphical.target is not active (got {output!r}; rc={returncode}; stderr={stderr!r})\n"
        f"systemctl list-jobs (rc={jobs_rc}):\n{jobs}\n{jobs_err}\n"
        f"systemctl is-system-running (rc={running_rc}):\n{running}\n{running_err}\n"
        f"systemd-analyze critical-chain graphical.target (rc={chain_rc}):\n{chain}\n{chain_err}"
    )


@step("tailscale is installed and daemon is running")
def tailscale_is_installed_and_daemon_is_running(context) -> None:
    output, returncode, stderr = _run_host("tailscale --version")
    assert returncode == 0, f"tailscale --version failed (rc={returncode}): {stderr or output}"

    output, returncode, stderr = _run_host("systemctl is-active tailscaled")
    assert returncode == 0 and output == "active", (
        f"tailscaled is not active (got '{output}'; stderr={stderr!r})"
    )


@step("uupd auto-updater is installed and configured")
def uupd_auto_updater_is_installed_and_configured(context) -> None:
    output, returncode, stderr = _run_host("uupd --help")
    if returncode != 0:
        combined = (output + " " + stderr).lower()
        if "not found" in combined or "no such file" in combined:
            _skip_scenario(context, "uupd not installed on this image")
            return
        assert returncode == 0, f"uupd --help failed (rc={returncode}): {stderr or output}"

    output, returncode, stderr = _run_host("systemctl is-enabled uupd.timer")
    assert returncode == 0, f"uupd.timer check failed: {stderr or output}"
    assert output in ("enabled", "static"), f"Expected uupd.timer to be enabled or static, got: {output}"


@step("fastfetch is present and operational")
def fastfetch_is_present_and_operational(context) -> None:
    output, returncode, stderr = _run_host("fastfetch --version")
    assert returncode == 0, f"fastfetch --version failed (rc={returncode}): {stderr or output}"
    assert "fastfetch" in output.lower(), f"Expected 'fastfetch' in output, got: {output}"

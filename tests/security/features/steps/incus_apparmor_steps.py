"""
AppArmor confinement steps for Dakota, Incus containers, networks and LXC.

Profile names follow Incus's internal/server/apparmor package.
"""
import json
import shlex

from behave import step

from tests.shared.ssh_steps import run_ssh

INCUS_DIR = "/var/lib/incus"
CONTAINER_IMAGE = "images:alpine/edge"
LOADED_PROFILES = "/sys/kernel/security/apparmor/profiles"
LXC_PROFILES = ("/usr/bin/lxc-start", "/usr/bin/lxc-copy", "lxc-container-default")
DAKOTA_PROFILES = (
    *LXC_PROFILES,
    "unix-chkpwd",
    "avahi-daemon",
    "dnsmasq",
    "dnsmasq//libvirt_leaseshelper",
    "libvirtd",
    "libvirtd//qemu_bridge_helper",
    "virt-aa-helper",
    "virtqemud",
    "virtqemud//qemu_bridge_helper",
    "virtxend",
)


def _sudo(context, command, timeout=60):
    """Run a command as root on the VM and return its output; fail if it fails."""
    out, rc = run_ssh(context, f"sudo -n {command}", timeout=timeout)
    stderr = getattr(context.last_ssh_result, "stderr", "")
    assert rc == 0, f"'{command}' exited {rc}\nstdout: {out}\nstderr: {stderr}"
    return out


def _instance_profile(name):
    return f"incus-{name}_<{INCUS_DIR}>"


def _loaded_profiles(context):
    """Return ``{profile name: mode}`` for every profile loaded in the kernel."""
    profiles = {}
    for line in _sudo(context, f"cat {LOADED_PROFILES}").splitlines():
        name, _, mode = line.rpartition(" (")
        profiles[name] = mode.rstrip(")")
    return profiles


def _apparmor_records(context, command):
    """Return the AppArmor audit lines printed by a journalctl command."""
    script = f"set -o pipefail; {command} | {{ grep -F 'apparmor=' || test $? -eq 1; }}"
    return _sudo(context, f"bash -c {shlex.quote(script)}", timeout=120).splitlines()


@step("AppArmor audit position is recorded")
def record_audit_position(context):
    out = _sudo(context, "journalctl -b -n 0 --show-cursor --no-pager")
    _, found, cursor = out.partition("-- cursor: ")
    assert found, f"journalctl printed no cursor: {out!r}"
    context.apparmor_cursor = cursor.strip()


@step("No AppArmor denials were logged since the recorded position")
def no_denials_since_position(context):
    _check_denials(context, context.apparmor_cursor)


@step("No AppArmor denials were logged since boot")
def no_denials_since_boot(context):
    _sudo(context, "journalctl --sync")
    _check_denials(context)


def _check_denials(context, cursor=None):
    # Boot-time profile loads prove AppArmor records reach the journal at all;
    # without them an empty result below would mean nothing.
    loads = _apparmor_records(context, "journalctl -b --no-pager")
    assert any('apparmor="STATUS"' in line for line in loads), (
        "The journal holds no AppArmor records for this boot, so denials cannot be checked"
    )
    records = loads
    if cursor is not None:
        since = shlex.quote(cursor)
        records = _apparmor_records(context, f"journalctl -b --no-pager --after-cursor={since}")
    denials = [line for line in records if 'apparmor="DENIED"' in line]
    assert not denials, "AppArmor denials:\n" + "\n".join(denials)


@step("Incus service is restarted")
def restart_incus(context):
    # The unit's ExecStartPost runs `incusd waitready`, so a restart that
    # returns means the daemon answers.
    _sudo(context, "systemctl restart incus.service", timeout=660)
    _sudo(context, "systemctl is-active incus.service")


@step("Incus is initialized with default settings")
def initialize_incus(context):
    """Start Incus and run ``admin init --auto``, which is safe to repeat."""
    _sudo(context, "systemctl start incus.service", timeout=660)
    _sudo(context, "incus admin init --auto", timeout=180)


@step('The dnsmasq serving "{bridge}" is confined by its Incus AppArmor profile')
def dnsmasq_is_confined(context, bridge):
    # The bracket keeps pgrep from matching the shell that runs it.
    pids = _sudo(context, f"pgrep -f -- '[-]-interface={bridge}( |$)'").split()
    assert len(pids) == 1, f"Expected one dnsmasq for {bridge}, found PIDs {pids}"
    label = _sudo(context, f"cat /proc/{pids[0]}/attr/current")
    expected = f"incus_dnsmasq-{bridge}_<{INCUS_DIR}> (enforce)"
    assert label == expected, f"dnsmasq runs as '{label}', expected '{expected}'"


def _delete_container(context, name):
    """Remove a test container, including one left behind by an earlier attempt."""
    run_ssh(context, f"sudo -n incus delete --force {name}", timeout=180)


def _launch(context, name, options=""):
    _delete_container(context, name)
    context.add_cleanup(_delete_container, context, name)
    # The first launch downloads the image. `incus launch` reads YAML from a
    # stdin that is not a terminal, hence </dev/null.
    _sudo(context, f"incus launch {CONTAINER_IMAGE} {name}{options} </dev/null", timeout=600)


@step('Incus container "{name}" is launched')
def launch_container(context, name):
    _launch(context, name)


@step('Incus container "{name}" is launched with nesting enabled')
def launch_nesting_container(context, name):
    _launch(context, name, " -c security.nesting=true")
    value = _sudo(context, f"incus config get {name} security.nesting")
    assert value == "true", f"security.nesting is '{value}', expected 'true'"


@step('AppArmor enforces the profile of Incus container "{name}"')
def container_profile_enforced(context, name):
    profile = _instance_profile(name)
    mode = _loaded_profiles(context).get(profile)
    assert mode == "enforce", f"Profile {profile} is {mode or 'not loaded'}, expected enforce"
    # A loaded profile proves little unless the container runs in it. Read the
    # label from the host: inside its AppArmor namespace it shows "unconfined".
    host_label = _sudo(
        context,
        f"""sh -c 'cat /proc/$(incus list {name} --format csv --columns p)/attr/current'""",
    )
    assert host_label.startswith(profile) and host_label.endswith("(enforce)"), (
        f"Init of container {name} runs as '{host_label}', expected {profile} in enforce mode"
    )


@step('Incus container "{name}" can create nested namespaces')
def container_can_nest(context, name):
    _sudo(context, f"incus exec {name} -- unshare -m -p -f --mount-proc true")


@step('Incus container "{name}" is deleted')
def delete_container(context, name):
    _sudo(context, f"test -f {INCUS_DIR}/security/apparmor/profiles/incus-{name}")
    _sudo(context, f"incus delete --force {name}", timeout=180)


@step('AppArmor has removed the profile of Incus container "{name}"')
def container_profile_removed(context, name):
    profile = _instance_profile(name)
    assert profile not in _loaded_profiles(context), f"Profile {profile} is still loaded"
    _sudo(context, f"test ! -e {INCUS_DIR}/security/apparmor/profiles/incus-{name}")


@step("The LXC AppArmor profiles are enforced")
def lxc_profiles_enforced(context):
    _require_profiles(context, LXC_PROFILES)


@step("The Dakota AppArmor profiles are enforced")
def dakota_profiles_enforced(context):
    _require_profiles(context, DAKOTA_PROFILES)


def _require_profiles(context, required):
    loaded = _loaded_profiles(context)
    # Include every lxc-container-default* variant the image loads.
    names = set(required) | {n for n in loaded if n.startswith("lxc-container-default")}
    wrong = {n: loaded.get(n, "not loaded") for n in sorted(names) if loaded.get(n) != "enforce"}
    assert not wrong, f"AppArmor profiles not enforced: {wrong}"


@step("AppArmor reloads Dakota's local override on composefs")
def reload_on_composefs(context):
    status = json.loads(_sudo(context, "bootc status --format=json"))
    assert status["status"]["booted"].get("composefs"), "Expected a composefs deployment"
    options = _sudo(context, "findmnt -n -o OPTIONS /")
    assert "ro" in options.split(","), f"Root mount is not read-only: {options}"
    # Dakota ships this override for libvirt's access to /var-backed paths.
    _sudo(context, "test -s /etc/apparmor.d/local/usr.lib.libvirt.virt-aa-helper")
    _sudo(context, "systemctl reload apparmor.service")
    _sudo(context, "systemctl is-active apparmor.service")

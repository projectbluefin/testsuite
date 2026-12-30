"""Exercise Dakota's Podman profiles and precreate hook on the guest."""

import re
import shlex
from uuid import uuid4

from behave import step

from tests.shared.image_cache import skip_when_image_not_cached
from tests.shared.image_family import image_under_test, is_dakota_image
from tests.shared.runtime_env import in_container_lane
from tests.shared.ssh_steps import run_ssh


def _checked(context, command, timeout=60):
    output, rc = run_ssh(context, command, timeout=timeout)
    assert rc == 0, f"{command} exited {rc}: {output}\n{context.last_ssh_result.stderr}"
    return output


def _check_denials(context, cursor):
    log = _checked(
        context,
        f"sudo journalctl --sync && sudo journalctl -b --no-pager -o cat --after-cursor={shlex.quote(cursor)}",
    )
    denials = [line for line in log.splitlines() if 'apparmor="DENIED"' in line]
    assert not denials, "AppArmor denials during scenario:\n" + "\n".join(denials)


@step("Require a Dakota VM for the container checks")
def require_dakota(context):
    image = image_under_test(context.config.userdata)
    if in_container_lane() or (image and not is_dakota_image(image)):
        context.scenario.skip("Requires a Dakota VM")


@step("Monitor AppArmor denials through container cleanup")
def monitor_denials(context):
    if skip_when_image_not_cached(context, context.scenario):
        return

    # A quiet interval is meaningful only if the journal records AppArmor events.
    status = _checked(
        context, """sudo journalctl -b --no-pager -n 1 --grep='apparmor="STATUS"'"""
    )
    assert 'apparmor="STATUS"' in status, (
        "No AppArmor status record in the boot journal"
    )
    tail = _checked(context, "sudo journalctl -b --no-pager -n 1 --show-cursor")
    cursor = tail.rpartition("-- cursor: ")[2]
    assert cursor and not any(c.isspace() for c in cursor), f"No journal cursor: {tail}"
    # Behave runs cleanups in reverse order, including after a failed step.
    context.add_cleanup(_check_denials, context, cursor)
    context.probe_name = f"apparmor-{uuid4().hex}"


@step("Rootful Podman reports the Dakota security settings")
def podman_security(context):
    flags = _checked(
        context,
        "sudo podman info --format '{{.Host.Security.AppArmorEnabled}} {{.Host.Security.SELinuxEnabled}}'",
    )
    assert flags == "true false", (
        f"Expected AppArmor enabled and SELinux disabled, got {flags}"
    )


@step("Build a local probe with Dakota's Podman hooks installed")
def build_probe(context):
    _checked(
        context,
        "test -s /usr/share/containers/containers.conf.d/50-dakota-hooks.conf && "
        "test -s /usr/share/containers/dakota-hooks.d/50-drop-selinuxfs-mount.json",
    )
    context.probe_image = f"localhost/{context.probe_name}:latest"
    context.add_cleanup(
        _checked, context, f"sudo podman rmi --ignore {context.probe_image}"
    )
    # Package only cat and its loader/libraries. No registry or rootful cache needed.
    _checked(
        context,
        f"""
        set -eu
        work=$(mktemp -d)
        trap 'rm -rf "$work"' EXIT
        catbin=$(command -v cat)
        libs=$(ldd "$catbin" | awk '{{for (i=1; i<=NF; i++) if ($i ~ /^\\//) print $i}}')
        cp -L --parents "$catbin" $libs "$work"
        printf 'FROM scratch\\nCOPY . /\\n' > "$work/Containerfile"
        sudo podman build --pull=never --layers=false -t {context.probe_image} "$work"
    """,
        timeout=180,
    )


def _rootful_profile(context, option=""):
    name = context.probe_name + ("-optout" if option else "-default")
    context.add_cleanup(_checked, context, f"sudo podman rm -f --ignore {name}")
    return _checked(
        context,
        f"sudo podman run --pull=never --rm --name {name} {option} "
        f"{context.probe_image} /usr/bin/cat /proc/self/attr/current",
    )


@step("Rootful Podman runs the probe under an enforced containers-default profile")
def confined(context):
    profile = _rootful_profile(context)
    assert re.fullmatch(r"containers-default-\S+ \(enforce\)", profile), profile


@step("Rootful Podman honors the explicit AppArmor opt-out")
def opt_out(context):
    profile = _rootful_profile(context, "--security-opt apparmor=unconfined")
    assert profile == "unconfined", profile


@step("A legacy container starts without its saved SELinux mount")
def legacy_start(context):
    name = context.probe_name
    # The old source no longer exists. Use a real source and the exact legacy
    # destination so Podman can save the bind before the hook runs.
    context.add_cleanup(_checked, context, f"sudo podman rm -f --ignore {name}")
    _checked(
        context,
        f"test ! -e /sys/fs/selinux && sudo podman create --pull=never --name {name} "
        f"-v /sys/fs:/sys/fs/selinux:ro {context.probe_image} /usr/bin/cat /proc/self/mountinfo",
    )
    inspect = f"sudo podman inspect --format '{{{{range .Mounts}}}}{{{{println .Destination}}}}{{{{end}}}}' {name}"
    assert "/sys/fs/selinux" in _checked(context, inspect).splitlines(), (
        "Missing saved SELinux bind"
    )
    mounts = _checked(context, f"sudo podman start -a {name}")
    destinations = {line.split()[4] for line in mounts.splitlines()}
    assert "/sys" in destinations, mounts
    assert "/sys/fs/selinux" not in destinations, mounts
    assert "/sys/fs/selinux" in _checked(context, inspect).splitlines(), (
        "Missing saved SELinux bind"
    )


@step('Rootless Podman runs "{image}" unconfined')
def rootless(context, image):
    name = context.probe_name
    context.add_cleanup(_checked, context, f"podman rm -f --ignore {name}")
    profile = _checked(
        context,
        f"podman run --rm --pull=never --name {name} "
        f"--entrypoint /usr/bin/cat {shlex.quote(image)} /proc/self/attr/current",
    )
    assert profile == "unconfined", profile


@step('Distrobox runs "{image}" unconfined')
def distrobox(context, image):
    name = context.probe_name
    context.add_cleanup(_checked, context, f"podman rm -f --ignore {name}")
    _checked(
        context,
        f"distrobox create --yes --name {name} --image {shlex.quote(image)}",
        timeout=180,
    )
    # Distrobox can print initialization progress before the command output.
    output = _checked(
        context,
        f"distrobox enter --name {name} -- sh -c 'printf profile=; cat /proc/self/attr/current'",
        timeout=300,
    )
    assert output.splitlines()[-1:] == ["profile=unconfined"], output

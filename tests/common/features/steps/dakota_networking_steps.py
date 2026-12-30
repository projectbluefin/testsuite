"""Networking service checks for the common suite (Dakota only).

The hosted VM lanes boot with ``systemd.mask=`` kernel arguments for
avahi-daemon and firewalld (``.github/workflows/e2e.yml``). To check those
daemons, the script below lifts such a mask for the length of one SSH command:
it copies the shipped unit into ``/run/systemd/system.control``, which outranks
the generator that applies the mask. An exit trap stops whatever the script
started and removes the copy. A unit masked any other way stays masked and
fails the check.

Start, probe and stop share one SSH connection, so a firewall that refused new
connections could not strand the VM with firewalld running.
"""

import shlex

from behave import step

from tests.shared.ssh_steps import run_ssh

# $1 is the service, the rest are its companion units. $probe is set by the caller.
_RUN_AND_PROBE = r"""
set -eu
service=$1
lifted=()
started=()
restore() {
    set +e
    if [ ${#started[@]} -gt 0 ]; then systemctl stop "${started[@]}"; fi
    if [ ${#lifted[@]} -gt 0 ]; then
        for unit in "${lifted[@]}"; do rm -f "/run/systemd/system.control/$unit"; done
        systemctl daemon-reload
        systemctl reset-failed "${lifted[@]}" 2>/dev/null || true
    fi
}
trap restore EXIT

enabled=
for unit in "$@"; do
    for link in /etc/systemd/system/*.{wants,requires}/"$unit" /usr/lib/systemd/system/*.{wants,requires}/"$unit"; do
        if [ -L "$link" ]; then enabled=$link; fi
    done
done
test -n "$enabled" || { echo "nothing starts $* at boot"; exit 1; }

for unit in "$@"; do
    if grep -qwF "systemd.mask=$unit" /proc/cmdline; then
        mkdir -p /run/systemd/system.control
        lifted+=("$unit")
        cp "/usr/lib/systemd/system/$unit" "/run/systemd/system.control/$unit"
    fi
done
if [ ${#lifted[@]} -gt 0 ]; then
    systemctl daemon-reload
    for unit in "$@"; do
        systemctl is-active --quiet "$unit" || started+=("$unit")
    done
    timeout 60 systemctl start "$service"
fi
systemctl is-active --quiet "$service" || { systemctl status --no-pager "$service"; exit 1; }

for _ in $(seq 30); do
    if probe; then exit 0; fi
    sleep 1
done
echo "$service is active but its probe never succeeded"
journalctl -b --no-pager -n 30 -u "$service"
exit 1
"""

_AVAHI_PROBE = r"""
probe() {
    local bus="timeout 5 busctl call org.freedesktop.Avahi / org.freedesktop.Avahi.Server"
    local name
    name=$($bus GetHostNameFqdn | cut -d'"' -f2)
    case $name in *.local) ;; *) return 1 ;; esac
    # interface any, protocol any, name, IPv4 answer, no flags
    $bus ResolveHostName iisiu -- -1 -1 "$name" 0 0 | grep -F "\"$name\""
}
"""

_FIREWALLD_PROBE = r"""
probe() {
    test "$(timeout 10 firewall-cmd --state)" = running && timeout 30 firewall-cmd --check-config
}
"""


def _run_and_probe(context, probe: str, *units: str) -> None:
    script = probe + _RUN_AND_PROBE
    command = f"sudo -n bash -c {shlex.quote(script)} probe {shlex.join(units)}"
    stdout, rc = run_ssh(context, command, timeout=180)
    stderr = getattr(context.last_ssh_result, "stderr", "")
    assert rc == 0, f"{units[0]} check failed (rc={rc})\nstdout: {stdout}\nstderr: {stderr}"


@step("Dakota networking: avahi-daemon runs and resolves this guest's own .local name")
def avahi_resolves_own_name(context) -> None:
    _run_and_probe(context, _AVAHI_PROBE, "avahi-daemon.service", "avahi-daemon.socket")


@step("Dakota networking: firewalld runs with a valid configuration")
def firewalld_is_healthy(context) -> None:
    _run_and_probe(context, _FIREWALLD_PROBE, "firewalld.service")


@step("Dakota networking: firewalld has the libvirt zone when virtualization is installed")
def firewalld_has_libvirt_zone(context) -> None:
    stdout, rc = run_ssh(
        context,
        "if command -v libvirtd || command -v virtqemud; then echo VIRT=yes; else echo VIRT=no; fi",
    )
    lines = stdout.splitlines()
    assert rc == 0 and lines and lines[-1] in ("VIRT=yes", "VIRT=no"), (
        f"Could not tell whether virtualization is installed (rc={rc}): {stdout!r}"
    )
    if lines[-1] == "VIRT=no":
        context.scenario.skip("Virtualization (libvirtd or virtqemud) is not installed")
        return
    # The offline client reads the shipped zones without starting firewalld.
    zones, rc = run_ssh(context, "sudo -n firewall-offline-cmd --get-zones")
    assert rc == 0 and "libvirt" in zones.split(), (
        f"firewalld has no libvirt zone (rc={rc}): {zones!r}"
    )

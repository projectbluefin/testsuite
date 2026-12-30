"""Virtualization checks for the dx suite (Dakota only).

Dakota disables every libvirt unit by preset, so a check has to start what it
needs. Each step sends one bash script over SSH: ``_PRELUDE`` records which
libvirt units run, and its exit trap undoes the check, stops the units that
were not running before and fails the step if anything is left behind.

Starting virtnetworkd also autostarts libvirt's ``default`` network, and its
bridge outlives the daemon. The trap removes that network too.
"""

import shlex
import subprocess

from behave import step

from tests.shared.image_family import image_under_test, is_dakota_image
from tests.shared.ssh_config import ssh_argv

# Only Dakota's modular (sysext) builds ship the catalog manager. They keep
# libvirt's units and policy in the OS and deliver the programs as an optional
# extension. A native image without the programs is a defect and must fail.
_SKIP_WITHOUT_EXTENSION = r"""
if [ -x /usr/libexec/dakota-catalog ] &&
    ! { command -v virtqemud && command -v qemu-img; } >/dev/null; then
    echo "SKIP: modular Dakota host without the virtualization extension"
    exit 0
fi
"""

# A check defines undo() to remove what it creates; undo() must return non-zero
# when it could not.
_PRELUDE = r"""
set -euo pipefail
export LC_ALL=C
cd /
fail() { echo "FAIL: $*"; exit 1; }
vsh() { timeout 30 virsh -c qemu:///system "$@" </dev/null; }
running_units() {
    systemctl list-units --plain --no-legend --state=active 'virt*d*.socket' 'virt*d*.service' |
        awk '{print $1}' | sort
}
new_units() { comm -13 <(echo "$units_before") <(running_units); }
has_bridge() { ip link show virbr0 >/dev/null 2>&1; }
start_daemon() {
    systemctl start "$1.socket" "$1.service" || {
        systemctl status --no-pager "$1.service" || true
        journalctl -b --no-pager -n 30 -u "$1.service" || true
        fail "$1 did not start"
    }
    for unit in "$1.service" "$1.socket" "$1-ro.socket" "$1-admin.socket"; do
        systemctl is-active --quiet "$unit" || fail "$unit is not active"
    done
}
undo() { :; }
restore() {
    rc=$?
    set +e
    undo || { echo "FAIL: the check could not undo its changes"; rc=1; }
    if [ "$bridge_before" = no ] && has_bridge; then
        vsh net-destroy default
        if has_bridge; then echo "FAIL: libvirt's default network is still up"; rc=1; fi
    fi
    new_units | xargs -r systemctl stop
    left=$(new_units)
    if [ -n "$left" ]; then echo "FAIL: units still running:" $left; rc=1; fi
    exit "$rc"
}
units_before=$(running_units)
if has_bridge; then bridge_before=yes; else bridge_before=no; fi
trap restore EXIT
"""

# Clients that only know the single libvirtd socket, such as Virtual Machine
# Manager's Flatpak, connect through virtproxyd, so it is queried by that path.
_DAEMONS = r"""
for name in qemu network storage nodedev nwfilter secret interface proxy; do
    start_daemon "virt${name}d"
done
for query in list net-list pool-list nodedev-list nwfilter-list secret-list iface-list; do
    vsh "$query" >/dev/null || fail "virsh $query failed"
done
timeout 30 virsh -c 'qemu+unix:///system?socket=/run/libvirt/libvirt-sock' list </dev/null >/dev/null ||
    fail "virtproxyd did not reach virtqemud"
"""

# Emulated (type='qemu'), so it needs no nested KVM. Paused and without a disk:
# only the owner of its process matters. A transient guest is gone once destroyed.
_GUEST = r"""
guest=testsuite-virtualization
undo() { if vsh dominfo "$guest" >/dev/null 2>&1; then vsh destroy "$guest"; fi; }
start_daemon virtqemud
xml="<domain type='qemu'><name>$guest</name><memory unit='MiB'>64</memory>
<os><type arch='$(uname -m)'>hvm</type></os></domain>"
timeout 90 virsh -c qemu:///system create /dev/stdin --paused <<<"$xml" || {
    journalctl -b --no-pager -n 30 -u virtqemud.service || true
    fail "the test virtual machine did not start"
}
owner=$(ps -o user=,group= -p "$(cat "/run/libvirt/qemu/$guest.pid")" | xargs)
[ "$owner" = "qemu qemu" ] || fail "the virtual machine runs as '$owner', not 'qemu qemu'"
"""

# polkit looks group membership up in the user database, so real accounts are
# needed. The outsider's read-only query proves that its refusal is about rights
# and not a broken connection.
_POLKIT = r"""
member=testsuite-virt-in
outsider=testsuite-virt-out
undo() {
    failed=0
    for user in "$member" "$outsider"; do
        if getent passwd "$user" >/dev/null; then userdel "$user" || failed=1; fi
    done
    return "$failed"
}
as() {
    user=$1
    shift
    timeout 30 setpriv --reuid "$user" --regid "$user" --init-groups \
        env -i PATH="$PATH" LC_ALL=C HOME=/ virsh -c qemu:///system "$@" </dev/null 2>&1
}
test -s /usr/share/polkit-1/rules.d/50-libvirt.rules || fail "50-libvirt.rules is missing"
useradd --system --user-group --no-create-home --groups libvirt "$member"
useradd --system --user-group --no-create-home "$outsider"
start_daemon virtqemud
as "$member" list || fail "a libvirt group member cannot manage virtual machines"
as "$outsider" --readonly list || fail "a user outside the libvirt group cannot connect read-only"
if out=$(as "$outsider" list); then
    fail "a user outside the libvirt group can manage virtual machines"
fi
grep -qE 'org\.libvirt\.unix\.manage|access denied by policy' <<<"$out" ||
    fail "the outsider was refused, but not by polkit: $out"
"""

# libvirt finds virtiofsd through the vhost-user descriptor, so follow it.
_HELPERS = r"""
descriptor=/usr/share/qemu/vhost-user/50-virtiofsd.json
virtiofsd=$(sed -n 's/^ *"binary": *"\([^"]*\)".*/\1/p' "$descriptor")
[ -n "$virtiofsd" ] || fail "$descriptor names no binary"
timeout 30 "$virtiofsd" --version || fail "$virtiofsd does not run"
timeout 30 swtpm --version || fail "swtpm does not run"
timeout 30 swtpm socket --tpm2 --print-capabilities | grep '"tpm-2.0"' >/dev/null ||
    fail "swtpm does not offer TPM 2.0"
"""

# The key is made on the first start of virtsecretd and then kept, so the
# helper unit is skipped by its own condition on later starts. Only virtsecretd
# runs here, so ask it directly: qemu:///system would need virtqemud.
_SECRETS = r"""
helper=virt-secret-init-encryption.service
key=/var/lib/libvirt/secrets/secrets-encryption-key
systemctl show -p Requires --value virtsecretd.service | grep -wF "$helper" >/dev/null ||
    fail "virtsecretd does not require $helper"
start_daemon virtsecretd
result=$(systemctl show -p Result --value "$helper")
[ "$result" = success ] || fail "$helper finished with '$result'"
[ -s "$key" ] || fail "$key is missing or empty"
mode=$(stat -c '%U %a' "$key")
[ "$mode" = "root 600" ] || fail "$key is '$mode', not 'root 600'"
timeout 30 virsh -c secret:///system secret-list </dev/null >/dev/null ||
    fail "virtsecretd does not answer"
"""


def _check(context, body: str) -> None:
    """Run one check as root on the VM; fail with its output."""
    image = image_under_test(context.config.userdata)
    if not is_dakota_image(image):
        context.scenario.skip(f"not a Dakota image ({image or 'unknown'})")
        return
    command = f"sudo -n bash -c {shlex.quote(_SKIP_WITHOUT_EXTENSION + _PRELUDE + body)}"
    result = subprocess.run(
        ssh_argv(context, quiet=True) + [command],
        capture_output=True,
        text=True,
        timeout=600,
    )
    assert result.returncode == 0, (
        f"Virtualization check failed (rc={result.returncode})\n"
        f"stdout: {result.stdout}\nstderr: {result.stderr}"
    )
    if result.stdout.startswith("SKIP: "):
        context.scenario.skip(result.stdout.strip())


@step("Dakota virtualization: the modular libvirt daemons start and answer queries")
def libvirt_daemons_answer(context) -> None:
    _check(context, _DAEMONS)


@step("Dakota virtualization: a test virtual machine runs as qemu:qemu")
def guest_runs_as_qemu(context) -> None:
    _check(context, _GUEST)


@step("Dakota virtualization: polkit lets only libvirt group members manage virtual machines")
def polkit_grants_libvirt_group(context) -> None:
    _check(context, _POLKIT)


@step("Dakota virtualization: virtiofsd and swtpm run")
def helpers_run(context) -> None:
    _check(context, _HELPERS)


@step("Dakota virtualization: the secret daemon starts with its encryption key")
def secret_daemon_has_key(context) -> None:
    _check(context, _SECRETS)

"""Guest-side probes executed as root on a disposable Dakota test host."""
import os
import subprocess
import sys
import tempfile
import time
import uuid
from contextlib import ExitStack
from pathlib import Path
from xml.etree import ElementTree

PROC = Path("/proc")
PROFILES = Path("/sys/kernel/security/apparmor/profiles")
VIRSH = ("virsh", "-c", "qemu:///system")
NETWORK = ("virsh", "-c", "network:///system")
RUNTIME = Path("/run/libvirt")
POLICY = Path("/etc/apparmor.d/libvirt")
IMAGES = Path("/var/lib/libvirt/images")
ROOTS = ("/var/home", "/var/mnt", "/var/opt", "/var/srv")


def run(*args):
    return subprocess.check_output(args, text=True, timeout=25).strip()


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def wait_for(predicate, message):
    deadline = time.monotonic() + 15
    while not predicate():
        require(time.monotonic() < deadline, message)
        time.sleep(0.1)


def check_label(pid, name):
    label = (PROC / pid / "attr/current").read_text().strip()
    require(label == f"{name} (enforce)", f"PID {pid}: expected {name} (enforce), got {label}")


def prepare_daemon(stack, daemon):
    for unit in (f"{daemon}.socket", f"{daemon}.service"):
        if run("systemctl", "show", "-p", "ActiveState", "--value", unit) == "inactive":
            stack.callback(run, "systemctl", "stop", unit)
            if unit.endswith(".socket"):
                run("systemctl", "start", unit)


def observe_helper(existing):
    # dnsmasq invokes the helper with "init" before it serves leases. Watch
    # locally while libvirt starts the network, since the process is short-lived.
    for pid in os.listdir(PROC):
        if not pid.isdecimal() or pid in existing:
            continue
        proc = PROC / pid
        try:
            args = (proc / "cmdline").read_bytes().split(b"\0")
            if not args[0].endswith(b"/libvirt_leaseshelper") or args[1:2] != [b"init"]:
                continue
            env = (proc / "environ").read_bytes().split(b"\0")
            for entry in env:
                if entry.startswith(b"VIR_BRIDGE_NAME="):
                    check_label(pid, "dnsmasq//libvirt_leaseshelper")
                    return entry.partition(b"=")[2].decode()
        except (FileNotFoundError, ProcessLookupError):
            continue
    return None


def watch_start(*command):
    existing = set(os.listdir(PROC))
    deadline = time.monotonic() + 25
    with subprocess.Popen(command, stdout=subprocess.DEVNULL) as process:
        try:
            while process.poll() is None and time.monotonic() < deadline:
                bridge = observe_helper(existing)
                if bridge:
                    require(process.wait(timeout=25) == 0, f"Failed: {command}")
                    return bridge
            require(process.wait(timeout=1) == 0, f"Failed: {command}")
            return None
        finally:
            if process.poll() is None:
                process.kill()


def network(stack):
    pid_file = RUNTIME / "network/default.pid"
    require(not pid_file.exists(), "Use a fresh host with the default network stopped")
    prepare_daemon(stack, "virtnetworkd")
    # The packaged default network autostarts with virtnetworkd. Watch
    # that activation as well as an explicit start when autostart is off.
    try:
        bridge = watch_start("systemctl", "start", "virtnetworkd.service")
        if not pid_file.exists():
            bridge = watch_start(*NETWORK, "net-start", "default")
    finally:
        if pid_file.exists():
            stack.callback(run, *NETWORK, "net-destroy", "default")
    require(bridge, "Did not observe the default network's confined lease helper")
    xml = ElementTree.fromstring(run(*NETWORK, "net-dumpxml", "default"))
    require(xml.find("forward").get("mode") == "nat", "Default network is not NAT")
    require(xml.find("bridge").get("name") == bridge, f"Lease helper ran for {bridge}")
    pid = pid_file.read_text().strip()
    check_label(pid, "dnsmasq")


def boot_sector():
    # 16-bit x86: write BOOTED to COM1, then halt in a loop.
    code = bytes.fromhex("ba f8 03")
    for byte in b"BOOTED":
        code += bytes((0xb0, byte, 0xee))
    return (code + bytes.fromhex("fa f4 eb fd")).ljust(510, b"\0") + b"\x55\xaa"


def domain_xml(identifier, disks, serial):
    devices = "".join(f"""
        <disk type="file" device="disk">
          <driver name="qemu" type="raw"/>
          <source file="{path}"/>
          <target dev="vd{letter}" bus="virtio"/>
          <readonly/>
        </disk>""" for letter, path in zip("abcd", disks))
    return f"""<domain type="kvm">
      <name>libvirt-test-{identifier}</name>
      <uuid>{identifier}</uuid>
      <memory unit="MiB">128</memory>
      <vcpu>1</vcpu>
      <os><type arch="x86_64">hvm</type><boot dev="hd"/></os>
      <devices>
        {devices}
        <serial type="file"><source path="{serial}"/><target port="0"/></serial>
      </devices>
    </domain>"""


def guest(stack):
    prepare_daemon(stack, "virtqemud")
    run(*VIRSH, "list")
    daemon = run("systemctl", "show", "-p", "MainPID", "--value", "virtqemud.service")
    check_label(daemon, "virtqemud")
    identifier = uuid.uuid4()
    name = f"libvirt-test-{identifier}"
    profile = f"libvirt-{identifier}"
    require("virt-aa-helper (enforce)" in PROFILES.read_text().splitlines(),
            "virt-aa-helper is not enforced")
    disks = []
    for root in ROOTS:
        directory = Path(root)
        if root == "/var/home":
            directory /= name
            directory.mkdir(mode=0o755)
            stack.callback(directory.rmdir)
        disk = directory / f"libvirt-test-{identifier}"
        # No extension or disk.* basename that would match a generic rule.
        with disk.open("xb") as handle:
            stack.callback(disk.unlink)
            handle.write(boot_sector())
        disk.chmod(0o644)
        disks.append(disk)
    temp = stack.enter_context(tempfile.TemporaryDirectory())
    xml = Path(temp, "domain.xml")
    serial = IMAGES / f"{name}.log"
    stack.callback(serial.unlink, missing_ok=True)
    xml.write_text(domain_xml(identifier, disks, serial))
    run(*VIRSH, "create", str(xml))
    try:
        pid = (RUNTIME / f"qemu/{name}.pid").read_text().strip()
        check_label(pid, profile)
        require(f"{profile} (enforce)" in PROFILES.read_text().splitlines(), f"Missing {profile}")
        rules = (POLICY / f"{profile}.files").read_text()
        for disk in disks:
            require(f'"{disk}" rk,' in rules, f"Missing read rule for {disk}")
        wait_for(lambda: serial.exists() and b"BOOTED" in serial.read_bytes(), "Guest did not boot")
    finally:
        run(*VIRSH, "destroy", str(identifier))
        wait_for(
            lambda: not any(line.startswith(profile + " ") for line in PROFILES.read_text().splitlines()),
            f"Profile still loaded after destroy: {profile}",
        )


def main(operation):
    journal = ("journalctl", "-b", "--no-pager", "-o", "cat")
    require('apparmor="STATUS"' in run(*journal, "--grep", 'apparmor="STATUS"'),
            "No AppArmor audit evidence in this boot")
    _, marker, cursor = run(*journal, "-n", "1", "--show-cursor").rpartition("-- cursor: ")
    require(marker and cursor, "Missing journal cursor")
    try:
        with ExitStack() as stack:
            {"network": network, "guest": guest}[operation](stack)
    finally:
        run("journalctl", "--sync")
        records = run(*journal, "--after-cursor", cursor)
        for line in records.splitlines():
            if 'apparmor="DENIED"' in line:
                print(line)


if __name__ == "__main__":
    main(sys.argv[1])

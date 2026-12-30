"""Run on the Dakota guest as root, keeping the probe and its cleanup together."""

import json
import re
import subprocess
from uuid import uuid4


def incus(*args):
    return subprocess.check_output(["incus", *args], text=True, timeout=30).strip()


def query(path):
    return json.loads(incus("query", "/1.0/" + path))


def populate(name):
    # An empty instance needs no registry access or cached image. Copy only
    # the two executables and their loader dependencies, following symlinks.
    binaries = ["/usr/bin/sleep", "/usr/bin/id"]
    dependencies = subprocess.check_output(["ldd", *binaries], text=True)
    paths = set(re.findall(r"(?:=> |^\s*)(/\S+) \(0x", dependencies, re.MULTILINE))
    for path in [*binaries, *sorted(paths)]:
        incus("file", "push", "-p", "-L", "--mode=0755", path, name + path)


def exercise_container():
    name = f"testsuite-{uuid4().hex}"
    try:
        incus("create", "--empty", name, "--no-profiles", "--storage", "default",
              "-c", "raw.lxc=lxc.init.cmd = /usr/bin/sleep infinity")
        populate(name)
        incus("start", name)
        uid = incus("exec", name, "--", "/usr/bin/id", "-u")
        if uid != "0":
            raise RuntimeError(f"Unexpected container UID {uid!r}")
        incus("stop", name, "--force")
        incus("delete", name)
    finally:
        if f"/1.0/instances/{name}" in query("instances"):
            incus("delete", name, "--force")
        if f"/1.0/instances/{name}" in query("instances"):
            raise RuntimeError(f"Instance {name} survived deletion")


def main():
    # Auto-init edits the default profile and creates a pool and bridge.
    # Refuse to touch a configured host, even if its instances are stopped.
    profile = query("profiles/default")
    networks = query("networks?recursion=1")
    if (
        profile["devices"] or profile["config"] or profile["used_by"]
        or query("storage-pools") or any(n["managed"] for n in networks)
    ):
        raise RuntimeError("Incus lifecycle requires a fresh test guest")

    try:
        incus("admin", "init", "--auto", "--storage-backend=dir")
        exercise_container()
    finally:
        for device in query("profiles/default")["devices"]:
            incus("profile", "device", "remove", "default", device)
        for network in query("networks?recursion=1"):
            if network["managed"] and re.fullmatch(r"incusbr[0-9]+", network["name"]):
                incus("network", "delete", network["name"])
        if "/1.0/storage-pools/default" in query("storage-pools"):
            incus("storage", "delete", "default")


if __name__ == "__main__":
    main()

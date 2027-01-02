"""Tests for tests/server_installer: the harness wrapper and its strict verdict.

A stub harness stands in for Server's script and lays down sample logs, so the
feature runs end to end without a VM. That proves this suite's own wiring; it
says nothing about the installer.
"""

from __future__ import annotations

import copy
import importlib.util
import json
import os
import re
import struct
import subprocess
import sys
import time
import types
import zlib
from pathlib import Path
from types import SimpleNamespace

import pytest

from tests.server_installer import evidence
from tests.shared.qemu_screendump import _ppm_to_png

SUITE = Path(evidence.__file__).parent
FEATURE = SUITE / "features/server_installer.feature"
INVENTORY = evidence.load_inventory()

INSTALLED = "PROBE sysinstall=success installed-slot-b=0 installed-parts=3 decoy-parts=0\n"
BOOTED = (
    "PROBE secureboot=enabled (user)\nPROBE root=xfs@bluefin-target\nPROBE boots=1\n"
    "PROBE home-server=PASS\nPROBE root-password={password}\nPROBE failed=0 \n"
)
DISK_QUESTION = "Disk number (1-2), or q to cancel:"
# One snapshot of the monitor once the disk question has had all its answers.
DISK_SCREEN = (
    "=== screen 42.00 rows 25 cols 80 x 0 cursor 12\n"
    f"{DISK_QUESTION} 9\nThere is no disk 9.\n"
    f"{DISK_QUESTION} disk\nNot a disk number: disk\n"
    f"{DISK_QUESTION}\n"
    f"{DISK_QUESTION} 1\n"
)
HOME_QUESTION = "Enable Podman host engine? [yes], yes/no or q to cancel:"
# One snapshot of the monitor after a wrong answer and then a cancel.
HOME_SCREEN = (
    "=== screen 42.00 rows 25 cols 80 x 0 cursor 12\n"
    f"{HOME_QUESTION} maybe\nChoose yes or no (Enter accepts the displayed default).\n\n"
    f"{HOME_QUESTION} q\n\nInstallation cancelled. No disk was changed.\n"
)
MISMATCH = "Entered passwords did not match, please try again."
REFUSAL = "would lock root for good, so it is not accepted here.\n"
# One snapshot of the monitor once an empty root password was refused twice.
REFUSED_SCREEN = "=== screen 90.00 rows 25 cols 80 x 0 cursor 3\n" + REFUSAL * 2
CONSOLE = {
    "2-install.screen.log": DISK_SCREEN + "Enable Podman host engine? [yes], yes/no or q to cancel:\n",
    "2-install.ttyS1.log": INSTALLED
    + "PROBE-LOG disk-choice BLUEFIN_INSTALL_TARGET=/dev/disk/by-id/virtio-bluefin-target\n",
    "3-first-boot.screen.log": f"{REFUSED_SCREEN}{MISMATCH}\nLogin incorrect\nuid=0(root) gid=0(root)\n",
    "3-first-boot.ttyS1.log": BOOTED.format(password="set"),
    "4-with-installer.ttyS1.log": "PROBE boots=2\n",
}
SAMPLES = {
    "usb-minimal": {**CONSOLE, "2-install.console-proof.log": "PROBE boot-menu entry=0 keys=end\n"},
    "usb-home-server": {**CONSOLE, "2-install.console-proof.log": "PROBE boot-menu entry=1 keys=end\n"},
    "usb-failed-install": {
        "2-install.failure.screen.txt": "Failed to open kernel image\n",
        "2-install.console-proof.log": "PROBE failure-alive=no-reboot-or-halt\n",
        "2-install.ttyS1.log": "PROBE failure-parts=0 decoy-parts=0\n",
        "2-install.screen.log": "Failed to open kernel image\n",
    },
    "usb-declined-install": {
        "2-install.failure.screen.txt": "Installation not confirmed, cancelling\n",
        "2-install.console-proof.log": "PROBE failure-alive=no-reboot-or-halt\n",
        "2-install.ttyS1.log": "PROBE failure-parts=0 decoy-parts=0\n",
        "2-install.screen.log": "Invalid input 'maybe'\nInstallation not confirmed, cancelling\n",
    },
    "usb-unanswered-install": {
        "2-install.failure.screen.txt": "Installation cancelled.\n",
        "2-install.console-proof.log": "PROBE failure-alive=no-reboot-or-halt\n",
        "2-install.ttyS1.log": "PROBE failure-parts=0 decoy-parts=0\n",
        "2-install.screen.log": "Invalid input 'maybe'\nInstallation cancelled.\n",
    },
    "usb-cancelled-install": {
        "2-install.failure.screen.txt": "Installation cancelled: no disk was chosen.\nNo disk was changed.\n",
        "2-install.console-proof.log": "PROBE failure-alive=no-reboot-or-halt\n",
        "2-install.ttyS1.log": "PROBE cancel-sysinstall-state=inactive invocation=\nPROBE cancel-disks=2\n"
        "PROBE failure-parts=0 decoy-parts=0\n",
        "2-install.screen.log": "Installation cancelled: no disk was chosen.\n",
    },
    "usb-home-server-cancelled": {
        "2-install.failure.screen.txt": "Installation cancelled. No disk was changed.\n",
        "2-install.console-proof.log": "PROBE failure-alive=no-reboot-or-halt\n",
        "2-install.ttyS1.log": "PROBE cancel-sysinstall-state=inactive invocation=\nPROBE cancel-disks=2\n"
        "PROBE failure-parts=0 decoy-parts=0\n",
        "2-install.screen.log": HOME_SCREEN,
    },
    "usb-no-disk": {
        "2-install.failure.screen.txt": "Installation cancelled: no disk to install to was found "
        "(the USB stick itself is never offered).\nNo disk was changed.\n",
        "2-install.console-proof.log": "PROBE failure-alive=no-reboot-or-halt\n",
        "2-install.ttyS1.log": "PROBE cancel-sysinstall-state=inactive invocation=\nPROBE cancel-disks=0\n",
        "2-install.screen.log": "Installation cancelled: no disk to install to was found\n",
    },
    "usb-too-small-disk": {
        "2-install.failure.screen.txt": "The selected disk is not large enough for an OS installation\n",
        "2-install.console-proof.log": "PROBE failure-alive=no-reboot-or-halt\n",
        "2-install.ttyS1.log": "PROBE failure-result=exit-code status=1 action=none\n"
        "PROBE failure-parts=0 decoy-parts=0\n",
        "2-install.screen.log": "The selected disk is not large enough for an OS installation\n",
    },
    "usb-only-disk-install": {
        "2-install.screen.log": "=== screen 42.00 rows 25 cols 80 x 0 cursor 12\n"
        "  1) 16G      virtio-bluefin-target\nDisk number [1], or q to cancel:\n",
        "2-install.ttyS1.log": "PROBE sysinstall=success installed-slot-b=0 installed-parts=3 decoy-parts=none\n"
        "PROBE-LOG disk-choice BLUEFIN_INSTALL_TARGET=/dev/disk/by-id/virtio-bluefin-target\n",
        "3-first-boot.ttyS1.log": BOOTED.format(password="set"),
    },
    "usb-secure-boot-off": {
        "2-refused.ttyS1.log": "PROBE secure-boot-check=exit-code 1\n",
        "2-install.ttyS1.log": "PROBE secure-boot-check=passed\nPROBE sysinstall=success 0\n",
        "2-install.screen.log": "Remove the USB stick when the screen goes blank.\n",
        "3-first-boot.ttyS1.log": BOOTED.format(password="locked"),
    },
    "diskless-console": {
        "2-install.screen.log": "2) /dev/disk/by-id/virtio-bluefin-decoy\n",
        "3-first-boot.ttyS1.log": BOOTED.format(password="locked"),
    },
    "diskless-declined": {
        "2-install.screen.log": "2) /dev/disk/by-id/virtio-bluefin-decoy\n"
        "Please type 'yes' to confirm the choices above and begin the installation: no\n"
        "Installation not confirmed, cancelling.\n",
    },
}
# The prompts Server's harness photographs; every case also has a boot menu.
SCREENS = {
    "usb-minimal": (
        "2-install.screen-disk-question", "2-install.screen-install-summary", "2-install.screen-install-done",
        "3-first-boot.screen-root-password", "3-first-boot.screen-login-prompt",
    ),
    "usb-home-server": ("2-install.screen-home-server-options",),
    "diskless-console": ("2-install.screen-diskless-install",),
}
# The stub finds its case by the settings it was given, as the real one does.
STUB_HARNESS = """#!/usr/bin/env bash
env > "${DOGFOOD_STATE}.env"
key="${DOGFOOD_INSTALL:-}-${DOGFOOD_PROFILE:-}-${DOGFOOD_CONSOLE_FAILURE:-}-${DOGFOOD_SECURE_BOOT:-}-${DOGFOOD_CONSOLE_DISKS:-}"
rm -rf "${DOGFOOD_STATE}" && cp -r "${STUB_SAMPLES}/${key}" "${DOGFOOD_STATE}" || exit 1
echo "PASS: stub"
"""


def _ppm(*pixels: bytes) -> bytes:
    return b"P6\n%d 1\n255\n" % len(pixels) + b"".join(pixels)


def _chunk(kind: bytes, body: bytes) -> bytes:
    return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))


def _png(*rows: bytes, colour: int = 2, packed: bytes | None = None) -> bytes:
    """A PNG two pixels wide and two high; each row starts with its filter byte."""
    return (
        b"\x89PNG\r\n\x1a\n"
        + _chunk(b"IHDR", struct.pack(">IIBBBBB", 2, 2, 8, colour, 0, 0, 0))
        + _chunk(b"IDAT", zlib.compress(b"".join(rows)) if packed is None else packed)
        + _chunk(b"IEND", b"")
    )


def _key(env: dict[str, str]) -> str:
    names = ("DOGFOOD_INSTALL", "DOGFOOD_PROFILE", "DOGFOOD_CONSOLE_FAILURE", "DOGFOOD_SECURE_BOOT",
             "DOGFOOD_CONSOLE_DISKS")
    return "-".join(env.get(name, "") for name in names)


def _script(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    path.chmod(0o755)


@pytest.fixture
def host(tmp_path, monkeypatch):
    """A stub Server checkout, image set and QEMU, wired up through the environment."""
    server, artifacts, samples = (tmp_path / n for n in ("server", "artifacts", "samples"))
    _script(server / evidence.HARNESS, STUB_HARNESS)
    firmware = tmp_path / "OVMF.fd"
    firmware.write_bytes(b"firmware")
    lookups = "".join(f"{n}() {{ echo '{firmware}'; }}\n" for n in ("ovmf_code", "ovmf_code_insecure", "ovmf_vars"))
    _script(server / "scripts/dogfood-firmware.sh", lookups)
    git = ["git", "-C", str(server), "-c", "user.name=t", "-c", "user.email=t@example.invalid",
           "-c", "commit.gpgsign=false"]
    for args in (["init", "-q"], ["add", "scripts"], ["commit", "-q", "-m", "stub"]):
        subprocess.run([*git, *args], check=True)

    artifacts.mkdir()
    for name in ("bluefin-server_26.12.1.raw", "bluefin-server-installer_26.12.1.raw",
                 "bluefin-server-netboot_26.12.1.esp.raw", "bluefin-server_26.12.1_0a-1b.usr.raw"):
        (artifacts / name).write_bytes(name.encode())
    for case, files in SAMPLES.items():
        state = samples / _key(INVENTORY["cases"][case]["env"])
        state.mkdir(parents=True)
        for name, text in files.items():
            (state / name).write_text(text, encoding="utf-8")
        for name in ("2-install.boot-menu-held", "2-install.boot-menu-selected", *SCREENS.get(case, ())):
            (state / f"{name}.ppm").write_bytes(_ppm(b"\0\0\0", case.encode()[:3]))
    _script(tmp_path / "bin/qemu-system-x86_64", "#!/bin/sh\necho 'QEMU emulator version 11.0'\n")

    results = tmp_path / "results"
    monkeypatch.setenv("PATH", f"{tmp_path / 'bin'}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("STUB_SAMPLES", str(samples))
    monkeypatch.setenv("SERVER_CHECKOUT", str(server))
    monkeypatch.setenv("SERVER_ARTIFACTS", str(artifacts))
    monkeypatch.setenv("TESTSUITE_RESULTS_DIR", str(results))
    return SimpleNamespace(server=server, artifacts=artifacts, samples=samples, results=results)


def _load(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _step_definitions(monkeypatch) -> list[tuple[re.Pattern, object]]:
    found: list[tuple[re.Pattern, object]] = []

    def register(pattern):
        regex = re.compile(re.sub(r"\\{(\w+)\\}", r"(?P<\1>.+)", re.escape(pattern)))
        return lambda function: found.append((regex, function)) or function

    stub = types.ModuleType("behave")
    stub.given = stub.when = stub.then = stub.step = register
    monkeypatch.setitem(sys.modules, "behave", stub)
    _load(SUITE / "features/steps/steps.py", "server_installer_steps")
    return found


def _scenarios() -> dict[str, list[str]]:
    scenarios: dict[str, list[str]] = {}
    for line in FEATURE.read_text(encoding="utf-8").splitlines():
        if match := re.match(r"\s*Scenario: (.+)", line):
            steps = scenarios.setdefault(match[1], [])
        elif match := re.match(r"\s*(?:Given|When|Then|And) (.+)", line):
            steps.append(match[1])
    return scenarios


def _run_feature(monkeypatch) -> list[dict]:
    """Run the feature as behave would and return its JSON report."""
    definitions = _step_definitions(monkeypatch)
    hooks = _load(SUITE / "features/environment.py", "server_installer_environment")
    context = SimpleNamespace()
    hooks.before_all(context)
    context.inventory = {**context.inventory, "reviewed_sources": {}}
    elements = []
    for name, steps in _scenarios().items():
        status = "passed"
        for step in steps:
            matches = [(m, f) for regex, f in definitions if (m := regex.fullmatch(step))]
            assert len(matches) == 1, f"{len(matches)} definitions for step: {step}"
            try:
                matches[0][1](context, **matches[0][0].groupdict())
            except AssertionError:
                status = "failed"
                break
        elements.append({"type": "scenario", "name": name, "status": status})
    hooks.after_all(context)
    return [{"elements": elements}]


@pytest.fixture
def finished(host, monkeypatch):
    """One complete stub run, plus an inventory in which nothing is a gap."""
    report = _run_feature(monkeypatch)
    run = json.loads((host.results / evidence.RUN_RECORD).read_text())
    run["provenance"]["testsuite_modified"] = []  # this checkout may be mid-edit
    closed = copy.deepcopy(INVENTORY)
    closed["choices"] = [c for c in closed["choices"] if "gap" not in c]
    closed["checkpoints"] = [c for c in closed["checkpoints"] if "gap" not in c]
    return SimpleNamespace(report=report, run=run, inventory=closed, results=host.results)


def _judge(f, complete=True):
    return evidence.judge(f.inventory, f.run, f.report, complete, f.results)


# ── Inventory and feature agree ─────────────────────────────────────────────


def test_inventory_matches_the_feature():
    cases = INVENTORY["cases"]
    assert list(_scenarios()) == [INVENTORY["preflight_scenario"], *(c["scenario"] for c in cases.values())]
    for case, spec in cases.items():
        assert any(f'"{case}" case' in step for step in _scenarios()[spec["scenario"]])


@pytest.mark.parametrize("kind", ["choices", "checkpoints"])
def test_every_inventory_entry_is_covered_or_names_its_gap(kind):
    entries = INVENTORY[kind]
    assert len({e["id"] for e in entries}) == len(entries)
    for entry in entries:
        covered = "case" in entry if kind == "choices" else "image" in entry
        assert covered != bool(entry.get("gap")), entry["id"]
        assert entry.get("case", "usb-minimal") in INVENTORY["cases"]


# ── Running the harness ─────────────────────────────────────────────────────


def test_a_complete_run_is_publishable_only_without_gaps(finished):
    assert [e["status"] for e in finished.report[0]["elements"]] == ["passed"] * 14
    good = _judge(finished)
    assert good["problems"] == [] and good["gaps"] == [] and good["publishable"] is True
    assert [s["image"] for s in good["steps"]] == [
        f"server-installer-{s['id']}.png" for s in finished.inventory["checkpoints"]
    ]
    assert good["provenance"]["image_version"] == "26.12.1"
    assert len(good["provenance"]["artifacts"]) == 3

    finished.inventory = INVENTORY
    today = _judge(finished)
    assert today["problems"] == [] and today["publishable"] is False
    assert any("disk-cancel-words" in gap for gap in today["gaps"])
    assert not any("no screenshot" in gap for gap in today["gaps"])


def test_a_server_that_saves_png_files_is_accepted(host, monkeypatch):
    for ppm in list(host.samples.rglob("*.ppm")):
        _ppm_to_png(str(ppm), str(ppm.with_suffix(".png")))
        ppm.unlink()
    assert [e["status"] for e in _run_feature(monkeypatch)[0]["elements"]] == ["passed"] * 14
    for checkpoint in INVENTORY["checkpoints"]:
        if "image" in checkpoint:
            state = host.samples / _key(INVENTORY["cases"][checkpoint["case"]]["env"])
            kept = (state / checkpoint["image"]).with_suffix(".png")
            saved = host.results / f"server-installer-{checkpoint['id']}.png"
            assert saved.read_bytes() == kept.read_bytes()


def test_a_picture_in_neither_format_is_an_error(host, tmp_path):
    state = host.samples / _key(INVENTORY["cases"]["diskless-console"]["env"])
    (state / "2-install.screen-diskless-install.ppm").unlink()
    with pytest.raises(FileNotFoundError, match=r"neither 2-install\.screen-diskless-install\.ppm nor .*\.png"):
        evidence.capture_checkpoints(INVENTORY, "diskless-console", state, tmp_path)


def test_a_blank_png_is_not_saved(host, tmp_path):
    state = host.samples / _key(INVENTORY["cases"]["diskless-console"]["env"])
    (state / "2-install.screen-diskless-install.ppm").unlink()
    (state / "2-install.screen-diskless-install.png").write_bytes(_png(b"\0abcabc", b"\0abcabc"))
    with pytest.raises(ValueError, match="blank"):
        evidence.capture_checkpoints(INVENTORY, "diskless-console", state, tmp_path)
    assert not (tmp_path / "server-installer-diskless-install.png").exists()


def test_harness_environment_comes_from_the_inventory():
    base = {"PATH": "/bin", "GITHUB_ACTIONS": "true", "DOGFOOD_INSTALL": "unattended",
            "DOGFOOD_CONSOLE_NOISE": "1", "DOGFOOD_MEM": "2048"}
    env = evidence.harness_env({"DOGFOOD_INSTALL": "console"}, Path("/state"), base)
    assert env == {"PATH": "/bin", "DOGFOOD_MEM": "2048", "DOGFOOD_INSTALL": "console",
                   "DOGFOOD_STATE": "/state"}


def test_a_missing_outcome_fails_its_scenario(host, monkeypatch):
    log = host.samples / _key(INVENTORY["cases"]["usb-minimal"]["env"]) / "2-install.ttyS1.log"
    log.write_text(log.read_text().replace("decoy-parts=0", "decoy-parts=1"))
    statuses = {e["name"]: e["status"] for e in _run_feature(monkeypatch)[0]["elements"]}
    assert statuses.pop(INVENTORY["cases"]["usb-minimal"]["scenario"]) == "failed"
    assert set(statuses.values()) == {"passed"}


@pytest.mark.parametrize("case, log, old, new", [
    ("usb-minimal", "2-install.screen.log", "Not a disk number: disk\n", ""),
    # Three questions is what a harness that never pressed Enter alone leaves,
    # however many times the monitor was read.
    ("usb-minimal", "2-install.screen.log", DISK_SCREEN, DISK_SCREEN.replace(f"{DISK_QUESTION}\n", "") * 2),
    # One refusal per snapshot is what a single empty answer leaves.
    ("usb-minimal", "3-first-boot.screen.log", REFUSED_SCREEN, REFUSED_SCREEN.replace(REFUSAL, "", 1) * 2),
    ("usb-minimal", "3-first-boot.screen.log", f"{MISMATCH}\n", ""),
    ("usb-declined-install", "2-install.screen.log", "Invalid input 'maybe'\n", ""),
    ("usb-declined-install", "2-install.failure.screen.txt", "Installation not confirmed, cancelling\n", ""),
    ("usb-declined-install", "2-install.console-proof.log", "PROBE failure-alive=no-reboot-or-halt\n", ""),
    ("usb-declined-install", "2-install.ttyS1.log", "decoy-parts=0", "decoy-parts=1"),
    ("usb-declined-install", "2-install.screen.log", "cancelling\n", "cancelling\nBluefin Server is installed.\n"),
    ("usb-unanswered-install", "2-install.screen.log", "Invalid input 'maybe'\n", ""),
    ("usb-unanswered-install", "2-install.failure.screen.txt", "Installation cancelled.\n", ""),
    ("usb-unanswered-install", "2-install.failure.screen.txt", "Installation cancelled.\n", "Installation cancelled: no disk was chosen.\n"),
    ("usb-unanswered-install", "2-install.console-proof.log", "PROBE failure-alive=no-reboot-or-halt\n", ""),
    ("usb-unanswered-install", "2-install.ttyS1.log", "decoy-parts=0", "decoy-parts=1"),
    ("usb-unanswered-install", "2-install.screen.log", "cancelled.\n", "cancelled.\nBluefin Server is installed.\n"),
    ("usb-cancelled-install", "2-install.failure.screen.txt", "Installation cancelled: no disk was chosen.\n", ""),
    ("usb-cancelled-install", "2-install.failure.screen.txt", "No disk was changed.\n", ""),
    ("usb-cancelled-install", "2-install.console-proof.log", "PROBE failure-alive=no-reboot-or-halt\n", ""),
    ("usb-cancelled-install", "2-install.ttyS1.log", "sysinstall-state=inactive", "sysinstall-state=failed"),
    ("usb-cancelled-install", "2-install.ttyS1.log", "cancel-disks=2", "cancel-disks=1"),
    ("usb-cancelled-install", "2-install.ttyS1.log", "decoy-parts=0", "decoy-parts=1"),
    ("usb-cancelled-install", "2-install.screen.log", "chosen.\n", "chosen.\nBluefin Server is installed.\n"),
    ("usb-home-server-cancelled", "2-install.screen.log", "Choose yes or no (Enter accepts the displayed default).\n", ""),
    # One question per snapshot is what a harness that never answered wrongly leaves.
    ("usb-home-server-cancelled", "2-install.screen.log", HOME_SCREEN, HOME_SCREEN.replace(f"{HOME_QUESTION} maybe\n", "") * 2),
    ("usb-home-server-cancelled", "2-install.failure.screen.txt", "No disk was changed.", ""),
    ("usb-home-server-cancelled", "2-install.screen.log", "changed.\n", "changed.\nDisk number (1-2), or q to cancel:\n"),
    ("usb-home-server-cancelled", "2-install.console-proof.log", "PROBE failure-alive=no-reboot-or-halt\n", ""),
    ("usb-home-server-cancelled", "2-install.ttyS1.log", "sysinstall-state=inactive", "sysinstall-state=failed"),
    ("usb-home-server-cancelled", "2-install.ttyS1.log", "cancel-disks=2", "cancel-disks=1"),
    ("usb-home-server-cancelled", "2-install.ttyS1.log", "decoy-parts=0", "decoy-parts=1"),
    ("usb-home-server-cancelled", "2-install.screen.log", "changed.\n", "changed.\nBluefin Server is installed.\n"),
    ("usb-no-disk", "2-install.failure.screen.txt", "Installation cancelled: no disk to install to was found", "Installation cancelled"),
    ("usb-no-disk", "2-install.failure.screen.txt", "No disk was changed.\n", ""),
    ("usb-no-disk", "2-install.screen.log", "found\n", "found\nDisk number [1], or q to cancel:\n"),
    ("usb-no-disk", "2-install.console-proof.log", "PROBE failure-alive=no-reboot-or-halt\n", ""),
    ("usb-no-disk", "2-install.ttyS1.log", "sysinstall-state=inactive", "sysinstall-state=failed"),
    ("usb-no-disk", "2-install.ttyS1.log", "cancel-disks=0", "cancel-disks=1"),
    ("usb-no-disk", "2-install.screen.log", "found\n", "found\nBluefin Server is installed.\n"),
    ("usb-too-small-disk", "2-install.failure.screen.txt", "not large enough", "large enough"),
    ("usb-too-small-disk", "2-install.screen.log", "installation\n", "installation\nPlease type 'yes' to confirm.\n"),
    ("usb-too-small-disk", "2-install.console-proof.log", "PROBE failure-alive=no-reboot-or-halt\n", ""),
    ("usb-too-small-disk", "2-install.ttyS1.log", "action=none", "action=reboot-force"),
    ("usb-too-small-disk", "2-install.ttyS1.log", "decoy-parts=0", "decoy-parts=1"),
    ("usb-too-small-disk", "2-install.screen.log", "installation\n", "installation\nBluefin Server is installed.\n"),
    ("usb-only-disk-install", "2-install.screen.log", "Disk number [1], or q", "Disk number (1-2), or q"),
    ("usb-only-disk-install", "2-install.screen.log", "cancel:\n", "cancel: 1\n"),
    ("usb-only-disk-install", "2-install.screen.log", "target\n", "target\n  2) 8G       virtio-bluefin-decoy\n"),
    ("usb-only-disk-install", "2-install.ttyS1.log", "virtio-bluefin-target\n", "virtio-bluefin-other\n"),
    ("usb-only-disk-install", "2-install.ttyS1.log", "decoy-parts=none", "decoy-parts=0"),
    ("usb-only-disk-install", "3-first-boot.ttyS1.log", "root=xfs@bluefin-target", "root=xfs@bluefin-installer"),
    ("usb-only-disk-install", "3-first-boot.ttyS1.log", "failed=0", "failed=1"),
    ("diskless-declined", "2-install.screen.log", "2) /dev/disk/by-id/virtio-bluefin-decoy\n", ""),
    ("diskless-declined", "2-install.screen.log", "type 'yes' to confirm", "type 'yes' to register"),
    ("diskless-declined", "2-install.screen.log", "Installation not confirmed, cancelling.\n", ""),
    ("diskless-declined", "2-install.screen.log", "cancelling.\n", "cancelling.\nInstallation succeeded.\n"),
])
def test_an_unchecked_wrong_answer_fails_its_scenario(host, monkeypatch, case, log, old, new):
    path = host.samples / _key(INVENTORY["cases"][case]["env"]) / log
    text = path.read_text()
    assert old in text
    path.write_text(text.replace(old, new))
    statuses = {e["name"]: e["status"] for e in _run_feature(monkeypatch)[0]["elements"]}
    assert statuses.pop(INVENTORY["cases"][case]["scenario"]) == "failed"
    assert set(statuses.values()) == {"passed"}


@pytest.mark.parametrize("choice, case", [
    ("disk-empty-answer-with-two", "usb-minimal"),
    ("disk-not-a-number", "usb-minimal"),
    ("root-password-mismatch", "usb-minimal"),
    ("root-password-repeated-empty", "usb-minimal"),
    ("confirm-no", "usb-declined-install"),
    ("confirm-empty-or-invalid", "usb-unanswered-install"),
    ("disk-cancel", "usb-cancelled-install"),
    ("home-server-options-invalid", "usb-home-server-cancelled"),
    ("home-server-options-cancel", "usb-home-server-cancelled"),
])
def test_wrong_and_declining_answers_are_covered(choice, case):
    assert {"id": choice, "case": case} in INVENTORY["choices"]


def test_the_only_disk_default_is_covered():
    assert {"id": "disk-single-enter-default", "case": "usb-only-disk-install"} in INVENTORY["choices"]


def test_having_no_disk_is_covered():
    assert {"id": "disk-none-available", "case": "usb-no-disk"} in INVENTORY["choices"]


def test_a_too_small_disk_is_covered():
    assert {"id": "disk-too-small", "case": "usb-too-small-disk"} in INVENTORY["choices"]


def test_declining_a_diskless_install_is_covered():
    assert {"id": "diskless-not-confirmed", "case": "diskless-declined"} in INVENTORY["choices"]


def test_a_hung_harness_is_stopped_with_its_children(host, tmp_path):
    marker = tmp_path / "child"
    _script(host.server / evidence.HARNESS, f'#!/bin/sh\nsleep 300 &\necho $! > "{marker}"\nwait\n')
    status, _ = evidence.run_harness(host.server, host.artifacts, tmp_path / "s/case", {}, 1)
    assert status == 124
    child = Path("/proc") / marker.read_text().strip() / "stat"
    for _ in range(50):
        # Gone, or a zombie waiting for whatever reaps orphans here.
        try:
            if child.read_text().rsplit(")", 1)[1].split()[0] == "Z":
                return
        except (FileNotFoundError, ProcessLookupError):
            return
        time.sleep(0.1)
    pytest.fail("the harness left a child process running")


def test_source_drift_names_changed_and_missing_files(tmp_path):
    (tmp_path / "same").write_bytes(b"")
    (tmp_path / "edited").write_bytes(b"new prompt\n")
    empty = "e69de29bb2d1d6434b8b29ae775ad8c2e48c5391"
    reviewed = {"reviewed_sources": {"same": empty, "edited": empty, "gone": empty}}
    assert evidence.source_drift(tmp_path, reviewed) == ["edited changed", "gone is gone"]


def test_mixed_image_versions_are_refused(host):
    (host.artifacts / "bluefin-server_26.12.2.raw").write_bytes(b"x")
    with pytest.raises(RuntimeError, match="one image version"):
        evidence.collect_provenance(host.server, host.artifacts)


def test_edited_and_uncommitted_server_files_are_recorded(host):
    def modified():
        return evidence.collect_provenance(host.server, host.artifacts)["server_modified"]

    assert modified() == []
    # A personal git setting must not hide new files from the record.
    subprocess.run(["git", "-C", str(host.server), "config", "status.showUntrackedFiles", "no"], check=True)
    _script(host.server / "files/new/extra.sh", "#!/bin/sh\n")
    _script(host.server / "dist/build-output", "")  # not a source path
    assert modified() == ["?? files/new/extra.sh"]
    _script(host.server / evidence.HARNESS, STUB_HARNESS + "# edited\n")
    assert len(modified()) == 2


def test_missing_inputs_and_reused_results_abort_the_run(host, monkeypatch):
    hooks = _load(SUITE / "features/environment.py", "server_installer_environment")
    host.results.mkdir()
    (host.results / evidence.RUN_RECORD).write_text("{}")
    with pytest.raises(RuntimeError, match="earlier run"):
        hooks.before_all(SimpleNamespace())
    monkeypatch.delenv("SERVER_ARTIFACTS")
    with pytest.raises(RuntimeError, match="SERVER_ARTIFACTS"):
        hooks.before_all(SimpleNamespace())


@pytest.mark.parametrize("data, reason", [
    (_ppm(b"abc", b"def")[:-1], "truncated"),
    (b"P6\n2 1\n255\n", "truncated"),
    (_ppm(b"abc", b"abc"), "blank"),
    (b"\x89PNG", "not an 8-bit P6"),
])
def test_unusable_framebuffer_dumps_are_refused(tmp_path, data, reason):
    path = tmp_path / "screen.ppm"
    path.write_bytes(data)
    with pytest.raises(ValueError, match=reason):
        evidence.check_ppm(path)


GOOD_PNG = _png(b"\0abcdef", b"\0ghijkl")


@pytest.mark.parametrize("data, reason", [
    (_ppm(b"abc", b"def"), "not a PNG"),
    (b"", "not a PNG"),
    (GOOD_PNG[:-1], "truncated"),
    (GOOD_PNG[:-12], "truncated"),  # no end chunk
    (GOOD_PNG[:40], "truncated"),
    (_png(b"\0abcdef"), "truncated"),  # one row of two
    (GOOD_PNG.replace(b"IDAT", b"IDAX"), "bad checksum"),
    (GOOD_PNG + b"x", "data after its end"),
    (_png(packed=b"not zlib"), "corrupt"),
    (_png(b"\0abcdef", b"\5ghijkl"), "unknown row filter 5"),
    (_png(b"\0abcdefgh", b"\0ijklmnop", colour=6), "not an 8-bit RGB"),
])
def test_unusable_png_files_are_refused(tmp_path, data, reason):
    path = tmp_path / "screen.png"
    path.write_bytes(data)
    with pytest.raises(ValueError, match=reason):
        evidence.check_png(path)


# Expected values are worked out by hand from the PNG specification. The Paeth
# row picks each of its three neighbours once.
@pytest.mark.parametrize("method, expected", [
    (0, (30, 0, 2, 1, 1, 255)),
    (1, (30, 0, 2, 31, 1, 1)),
    (2, (40, 10, 12, 21, 21, 7)),
    (3, (35, 5, 7, 28, 13, 6)),
    (4, (40, 10, 12, 41, 21, 9)),
])
def test_png_row_filters_are_undone(tmp_path, method, expected):
    first = bytes((10, 10, 10, 20, 20, 8))
    path = tmp_path / "screen.png"
    path.write_bytes(_png(b"\0" + first, bytes((method, 30, 0, 2, 1, 1, 255))))
    evidence.check_png(path)
    assert evidence._png_pixels(path) == first + bytes(expected)


@pytest.mark.parametrize("row", [
    (0, 10, 20, 30, 10, 20, 30),
    (1, 10, 20, 30, 0, 0, 0),
    (2, 0, 0, 0, 0, 0, 0),
    (3, 5, 10, 15, 0, 0, 0),
    (4, 0, 0, 0, 0, 0, 0),
])
def test_a_row_filter_cannot_hide_a_blank_png(tmp_path, row):
    path = tmp_path / "screen.png"
    path.write_bytes(_png(bytes((1, 10, 20, 30, 0, 0, 0)), bytes(row)))
    with pytest.raises(ValueError, match="blank"):
        evidence.check_png(path)


# ── Verdict fails closed ────────────────────────────────────────────────────


@pytest.mark.parametrize("status", ["skipped", "failed", "undefined", "untested", "error"])
def test_any_status_but_passed_blocks_publication(finished, status):
    finished.report[0]["elements"][2]["status"] = status
    assert any(status in p for p in _judge(finished)["problems"])


def _drop_scenario(f):
    f.report[0]["elements"].pop()


def _repeat_scenario(f):
    f.report[0]["elements"].append(f.report[0]["elements"][1])


def _drop_image(f):
    (f.results / f.run["checkpoints"][0]["image"]).unlink()


def _swap_image(f):
    (f.results / f.run["checkpoints"][0]["image"]).write_bytes(b"another picture")


@pytest.mark.parametrize("damage, message", [
    (_drop_scenario, "did not run"),
    (_repeat_scenario, "not a single pass"),
    (_drop_image, "picture is missing"),
    (_swap_image, "not the one this run captured"),
    (lambda f: f.run["checkpoints"].pop(), "not captured in this run"),
    (lambda f: f.run["provenance"].pop("qemu"), "provenance is missing: qemu"),
    (lambda f: f.run["provenance"].pop("server_modified"), "clean checkout: server_modified"),
    (lambda f: f.run["provenance"].update(inventory_sha256="0"), "different inventory"),
    (lambda f: f.run["provenance"].update(server_commit="0"), "moved during the run"),
    (lambda f: f.run["cases"]["usb-minimal"].update(DOGFOOD_INSTALL="unattended"), "fixture record"),
])
def test_damaged_evidence_blocks_publication(finished, damage, message):
    damage(finished)
    verdict = _judge(finished)
    assert any(message in p for p in verdict["problems"])
    assert verdict["publishable"] is False


def test_command_writes_the_verdict_and_fails_closed(finished, capsys):
    whole = json.dumps(finished.report)
    (finished.results / "results.json").write_text(whole)
    assert evidence.main([str(finished.results)]) == 1  # the real inventory has gaps
    written = json.loads((finished.results / evidence.EVIDENCE).read_text())
    assert written["publishable"] is False and written["gaps"]
    assert "GAP: choice not covered" in capsys.readouterr().out

    (finished.results / "results.json").write_text(whole[:-1])
    assert evidence.main([str(finished.results)]) == 1
    assert "PROBLEM: results.json is incomplete" in capsys.readouterr().out


def test_command_survives_an_empty_results_directory(tmp_path):
    assert evidence.main([str(tmp_path)]) == 1
    assert (tmp_path / evidence.EVIDENCE).is_file()

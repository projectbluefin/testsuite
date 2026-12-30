"""Exercise the guest probe without starting host services."""
from contextlib import ExitStack
from pathlib import Path
from xml.etree import ElementTree

import pytest

from tests.security import libvirt_probe as probe


def test_helper_must_be_new_and_enforced(tmp_path, monkeypatch):
    monkeypatch.setattr(probe, "PROC", tmp_path)
    pid = tmp_path / "42"
    (pid / "attr").mkdir(parents=True)
    (pid / "cmdline").write_bytes(b"/usr/lib/libvirt/libvirt_leaseshelper\0init\0")
    (pid / "environ").write_bytes(b"VIR_BRIDGE_NAME=virbr0\0")
    label = pid / "attr/current"
    label.write_text("dnsmasq//libvirt_leaseshelper (complain)")
    assert probe.observe_helper({"42"}) is None
    with pytest.raises(RuntimeError, match="complain"):
        probe.observe_helper(set())
    label.write_text("dnsmasq//libvirt_leaseshelper (enforce)")
    assert probe.observe_helper(set()) == "virbr0"


def test_journal_window_includes_teardown(monkeypatch, capsys):
    events = []

    def run(*args):
        if "--grep" in args:
            return 'apparmor="STATUS"'
        if "--show-cursor" in args:
            return '-- cursor: before'
        if "--after-cursor" in args:
            assert args[-1] == "before"
            assert events == ["start", "destroy", "sync"]
            return 'apparmor="STATUS"\napparmor="DENIED" profile="guest"'
        assert args == ("journalctl", "--sync")
        events.append("sync")

    def guest(stack):
        events.append("start")
        stack.callback(events.append, "destroy")

    monkeypatch.setattr(probe, "run", run)
    monkeypatch.setattr(probe, "guest", guest)
    probe.main("guest")
    assert capsys.readouterr().out == 'apparmor="DENIED" profile="guest"\n'


def test_missing_disk_rule_still_destroys_guest_and_removes_disks(tmp_path, monkeypatch):
    for key in ("RUNTIME", "POLICY", "IMAGES", "PROC"):
        monkeypatch.setattr(probe, key, tmp_path)
    roots = [tmp_path / Path(root).name for root in probe.ROOTS]
    for root in roots:
        root.mkdir()
    monkeypatch.setattr(probe, "ROOTS", roots)
    profiles = tmp_path / "profiles"
    profiles.write_text("virt-aa-helper (enforce)\n")
    monkeypatch.setattr(probe, "PROFILES", profiles)
    monkeypatch.setattr(probe, "prepare_daemon", lambda stack, daemon: None)
    monkeypatch.setattr(probe, "check_label", lambda pid, name: None)
    (tmp_path / "qemu").mkdir()
    destroyed = []

    def run(*args):
        if "create" in args:
            domain = ElementTree.parse(args[-1])
            identifier = domain.findtext("uuid")
            profile = f"libvirt-{identifier}"
            disks = [Path(source.get("file")) for source in domain.findall("./devices/disk/source")]
            assert len(disks) == 4
            assert all(root in disk.parents for root, disk in zip(roots, disks))
            assert all(disk.read_bytes().endswith(b"\x55\xaa") for disk in disks)
            (tmp_path / "qemu" / f"libvirt-test-{identifier}.pid").write_text("42")
            profiles.write_text(f"{profile} (enforce)\n")
            (tmp_path / f"{profile}.files").write_text(
                "".join(f'"{disk}" rk,\n' for disk in disks[:-1])
            )
        elif "destroy" in args:
            destroyed.append(args[-1])
            profiles.write_text("")
        return "42"

    monkeypatch.setattr(probe, "run", run)
    with pytest.raises(RuntimeError, match="Missing read rule.*srv"), ExitStack() as stack:
        probe.guest(stack)
    assert len(destroyed) == 1
    assert all(not list(root.iterdir()) for root in roots)

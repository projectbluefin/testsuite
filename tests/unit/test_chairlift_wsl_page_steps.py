"""Unit tests for tests/chairlift/features/steps/wsl_page_steps.py.

The AT-SPI tree and the SSH hop are fakes, so these verify nsl list parsing,
probe parsing and real bash execution, privilege-grant journal proofs, switch
fail-fast handling, guest nsl verification, and cleanup restoration.
"""
from __future__ import annotations

import subprocess
import sys
import types
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest


def _import_module():
    behave_stub = types.ModuleType("behave")
    behave_stub.step = lambda *a, **kw: (lambda f: f)
    sys.modules["behave"] = behave_stub
    for key in list(sys.modules):
        if "chairlift.features.steps" in key or key == "steps" or key.startswith("steps."):
            del sys.modules[key]
    import tests.chairlift.features.steps.wsl_page_steps as m  # noqa: PLC0415
    return m


with patch.dict(sys.modules):
    m = _import_module()
dev = m.dev
nav = m.nav
base = m.base


class Node:
    def __init__(
        self,
        role,
        name="",
        children=(),
        checked=False,
        sensitive=True,
        showing=True,
        text="",
        description="",
        on_action=None,
    ):
        self.roleName = role
        self.name = name
        self.children = list(children)
        self.checked = checked
        self.sensitive = sensitive
        self.showing = showing
        self.text = text
        self.description = description
        self.actions = {"click": object()}
        self.done = []
        self._on_action = on_action
        self.parent = None
        for child in self.children:
            child.parent = self

    def do_action_named(self, action):
        self.done.append(action)
        if self._on_action is not None:
            self._on_action(action)

    def findChildren(self, predicate):
        found = []
        for child in self.children:
            if predicate(child):
                found.append(child)
            found.extend(child.findChildren(predicate))
        return found


def _context(tmp_path=None):
    userdata = {"results_dir": str(tmp_path)} if tmp_path else {}
    return SimpleNamespace(config=SimpleNamespace(userdata=userdata), scenario=MagicMock())


def _state(
    *,
    kvm_exists="yes",
    kvm_rw="yes",
    kvm_group_member="no",
    nsl_bin="",
    machines=None,
    groups="bluefin-test wheel",
):
    machines = dict(machines or {})
    managed_name = ""
    managed_exists = False
    managed_running = False
    for name in m.MANAGED_MACHINES:
        if name in machines:
            managed_name = name
            managed_exists = True
            managed_running = machines[name] == "running"
            break
    other_machines = {k: v for k, v in machines.items() if k != managed_name}
    return {
        "kvm_exists": kvm_exists,
        "kvm_rw": kvm_rw,
        "kvm_gid": "36",
        "kvm_group_member": kvm_group_member,
        "groups": groups,
        "account_groups": groups,
        "nsl_bin": nsl_bin,
        "nsl_list_rc": "0" if nsl_bin else "absent",
        "nsl_list_raw": "",
        "machines": machines,
        "exists": managed_exists,
        "running": managed_running,
        "machine": managed_name,
        "other_machines": other_machines,
    }


def _ssh(monkeypatch, answers):
    """Fake base.run_ssh: the first matching needle wins; a list is consumed."""
    calls = []

    def fake(context, cmd, timeout=60):
        calls.append(cmd)
        for needle, answer in answers.items():
            if needle in cmd:
                if isinstance(answer, list):
                    answer = answer.pop(0) if len(answer) > 1 else answer[0]
                return answer
        return "", 0

    monkeypatch.setattr(base, "run_ssh", fake)
    return calls


# --- nsl list and state probe parsing ---------------------------------------


def test_parse_nsl_list_empty_and_no_machines():
    output = "No nsl VM yet\nNo machines; create one with nsl create NAME --distro DISTRO:RELEASE\n"
    parsed = m.parse_nsl_list(output)
    assert parsed == {
        "machines": {},
        "exists": False,
        "running": False,
        "machine": "",
        "other_machines": {},
    }


def test_parse_nsl_list_picks_managed_machine_and_preserves_other_machines():
    output = (
        "VM  STATE  IMAGE  RESOURCES  DATA DISK\n"
        "shared  running  ubuntu:26.04  4 CPUs, 8 GiB  20 GiB\n\n"
        "MACHINE  STATE  IMAGE  TIER  DEFAULT\n"
        "work  running  fedora:44  shared\n"
        "ubuntu  running  ubuntu:26.04  shared  *\n"
        "debian  stopped  debian:13  shared\n"
    )
    parsed = m.parse_nsl_list(output)
    assert parsed["exists"] is True
    assert parsed["running"] is True
    assert parsed["machine"] == "ubuntu"
    assert parsed["other_machines"] == {"work": "running", "debian": "stopped"}


def test_parse_nsl_list_ignores_user_only_machines_and_vm_section():
    output = (
        "VM  STATE  IMAGE\n"
        "shared  running  ubuntu:26.04\n\n"
        "MACHINE  STATE  IMAGE\n"
        "fedora  running  fedora:44\n"
    )
    parsed = m.parse_nsl_list(output)
    assert parsed["exists"] is False
    assert parsed["running"] is False
    assert parsed["machine"] == ""
    assert parsed["other_machines"] == {"fedora": "running"}


def test_parse_nsl_list_falls_back_to_legacy_debian():
    output = "MACHINE  STATE\ndebian  stopped  debian:13\n"
    parsed = m.parse_nsl_list(output)
    assert parsed["exists"] is True
    assert parsed["running"] is False
    assert parsed["machine"] == "debian"
    assert parsed["other_machines"] == {}


def test_parse_wsl_state_probe_without_nsl():
    raw = "\n".join([
        "kvm_exists=yes",
        "kvm_rw=yes",
        "kvm_gid=36",
        "kvm_group_member=no",
        "groups=bluefin-test wheel",
        "account_groups=bluefin-test wheel",
        "nsl_bin=",
        "__NSL_LIST_BEGIN__",
        "__NSL_LIST_RC__=absent",
        "__PROBE_DONE__=yes",
    ])
    state = m.parse_wsl_state_probe(raw)
    assert state["kvm_exists"] == "yes"
    assert state["kvm_rw"] == "yes"
    assert state["kvm_group_member"] == "no"
    assert state["nsl_bin"] == ""
    assert state["exists"] is False
    assert state["running"] is False


def test_parse_wsl_state_probe_with_nsl_and_rejects_failures():
    raw = "\n".join([
        "kvm_exists=yes",
        "kvm_rw=yes",
        "kvm_gid=36",
        "kvm_group_member=yes",
        "groups=bluefin-test wheel kvm",
        "account_groups=bluefin-test wheel kvm",
        "nsl_bin=/home/linuxbrew/.linuxbrew/bin/nsl",
        "__NSL_LIST_BEGIN__",
        "MACHINE  STATE  IMAGE",
        "ubuntu  running  ubuntu:26.04",
        "__NSL_LIST_RC__=0",
        "__PROBE_DONE__=yes",
    ])
    state = m.parse_wsl_state_probe(raw)
    assert state["machine"] == "ubuntu"
    assert state["running"] is True

    with pytest.raises(AssertionError, match="incomplete"):
        m.parse_wsl_state_probe("kvm_exists=yes\n")

    failed_list = raw.replace("__NSL_LIST_RC__=0", "__NSL_LIST_RC__=1")
    with pytest.raises(AssertionError, match="list failed"):
        m.parse_wsl_state_probe(failed_list)


def test_wsl_state_probe_executes_cleanly_in_bash(tmp_path):
    """Execute WSL_STATE_PROBE locally in bash with a stub nsl binary."""
    nsl = tmp_path / "nsl"
    nsl.write_text(
        "#!/bin/sh\n"
        "printf 'VM  STATE\\nshared  running\\n\\nMACHINE  STATE  IMAGE\\nubuntu  stopped  ubuntu:26.04\\nwork  running  fedora:44'\n",
        encoding="utf-8",
    )
    nsl.chmod(0o755)
    env = {"PATH": f"{tmp_path}:/usr/bin:/bin"}
    res = subprocess.run(
        ["bash", "-c", m.WSL_STATE_PROBE],
        capture_output=True,
        text=True,
        env=env,
        check=False,
        timeout=30,
    )
    assert res.returncode == 0, f"stderr={res.stderr}"
    state = m.parse_wsl_state_probe(res.stdout)
    assert state["nsl_bin"] == str(nsl)
    assert state["machine"] == "ubuntu"
    assert state["exists"] is True
    assert state["running"] is False
    assert state["other_machines"] == {"work": "running"}


# --- Initial state & flip steps ---------------------------------------------


def test_wsl_is_off_records_initial_state_and_kvm_grant_need(monkeypatch, capsys):
    monkeypatch.setattr(
        m,
        "wsl_system_state",
        lambda context: _state(kvm_rw="yes", kvm_group_member="no", machines={"work": "running"}),
    )
    context = _context()
    m.wsl_is_off_on_the_system(context)
    assert context.chairlift_wsl_initial == "off"
    assert context.chairlift_wsl_needs_kvm_grant is True
    assert context.chairlift_wsl_other_machines == {"work": "running"}
    context.scenario.skip.assert_not_called()
    assert capsys.readouterr().out.startswith("CHAIRLIFT wsl: before the scenario WSL Mode is off")


def test_wsl_is_off_skips_when_already_running_and_fails_on_existing_or_missing_kvm(monkeypatch):
    monkeypatch.setattr(
        m,
        "wsl_system_state",
        lambda context: _state(nsl_bin="/usr/bin/nsl", machines={"ubuntu": "running"}),
    )
    ctx_running = _context()
    m.wsl_is_off_on_the_system(ctx_running)
    ctx_running.scenario.skip.assert_called_once()
    assert "already running" in ctx_running.scenario.skip.call_args.args[0]
    assert not hasattr(ctx_running, "chairlift_wsl_initial")

    monkeypatch.setattr(
        m,
        "wsl_system_state",
        lambda context: _state(nsl_bin="/usr/bin/nsl", machines={"ubuntu": "stopped"}),
    )
    with pytest.raises(AssertionError, match="already exists"):
        m.wsl_is_off_on_the_system(_context())

    monkeypatch.setattr(m, "wsl_system_state", lambda context: _state(kvm_exists="no"))
    with pytest.raises(AssertionError, match="/dev/kvm is missing"):
        m.wsl_is_off_on_the_system(_context())


def test_expected_wsl_grants_combinations():
    assert m.expected_wsl_grants(True, True) == ["dx-enable", "kvm-enable"]
    assert m.expected_wsl_grants(False, True) == ["kvm-enable"]
    assert m.expected_wsl_grants(True, False) == ["dx-enable"]
    assert m.expected_wsl_grants(False, False) == []


def test_flip_wsl_records_expected_grants_and_activates(monkeypatch):
    switch = Node("switch", checked=False)
    row = Node("list item", "WSL Mode", [Node("label", "WSL Mode"), switch])
    assert switch.parent is row
    monkeypatch.setattr(base, "_window", lambda: Node("frame", "Control Center"))
    monkeypatch.setattr(base, "_row_switch", lambda window, title: switch)
    activated = []
    monkeypatch.setattr(base, "activate", lambda node: activated.append(node) or "click")
    monkeypatch.setattr(base, "agent_prompts", lambda context: 1)

    context = _context()
    context.chairlift_developer_was_off = True
    context.chairlift_wsl_needs_kvm_grant = True
    m.turn_on_the_wsl_switch(context)
    assert activated == [switch]
    assert context.chairlift_wsl_flips[0]["expected_grants"] == ["dx-enable", "kvm-enable"]
    assert context.chairlift_wsl_flips[0]["prompts_before"] == 1


def test_flip_wsl_skips_only_architecture_mismatch_and_fails_on_prerequisites(monkeypatch):
    arch_row = Node("list item", "", [Node("label", "The built-in engine requires x86_64. Try Lima.")])
    monkeypatch.setattr(base, "_poll", MagicMock(side_effect=AssertionError("never sensitive")))
    monkeypatch.setattr(base, "_window", lambda: Node("frame", "Control Center"))
    monkeypatch.setattr(nav, "row_node", lambda window, title: arch_row)
    stopped = []
    monkeypatch.setattr(base, "stop_password_agent", lambda context: stopped.append("agent"))
    monkeypatch.setattr(base, "stop_app_instances", lambda process: stopped.append("app"))
    monkeypatch.setattr(m, "restore_wsl_state", lambda context, remove_on_failure=False: stopped.append("wsl"))
    context = _context()
    context.chairlift_agent_started = True
    context.chairlift_launched = 1.0
    context.chairlift_wsl_initial = "off"
    m.turn_on_the_wsl_switch(context)
    assert stopped == ["agent", "app", "wsl"]
    context.scenario.skip.assert_called_once()

    prereq_row = Node("list item", "", [Node("label", "Not available on this computer.")])
    monkeypatch.setattr(nav, "row_node", lambda window, title: prereq_row)
    monkeypatch.setattr(m, "wsl_evidence", lambda context: "doctor evidence")
    with pytest.raises(AssertionError, match="Not available on this computer"):
        m.turn_on_the_wsl_switch(_context())


# --- Action journal privilege grant assertions ------------------------------


def test_journal_records_wsl_grants_accepts_absolute_and_bare_pkexec(monkeypatch):
    entries = [
        {"action": "dx-enable", "would_run": ["/usr/bin/pkexec", base.HELPER, "dx-enable"], "suppressed": "no"},
        {"action": "dx-enable", "outcome": "succeeded", "exit_code": 0, "executed": [["usermod"]]},
        {"action": "kvm-enable", "would_run": ["pkexec", base.HELPER, "kvm-enable"], "suppressed": "no"},
        {"action": "kvm-enable", "outcome": "succeeded", "exit_code": 0, "executed": [["usermod"]]},
    ]
    monkeypatch.setattr(base, "read_journal", lambda context: entries)
    monkeypatch.setattr(base, "agent_prompts", lambda context: 2)
    monkeypatch.setattr(
        base,
        "run_ssh",
        lambda *a, **kw: ("==== AUTHENTICATING FOR io.projectbluefin.chairlift.ublue.kvm-enable ====", 0),
    )
    context = _context()
    context.chairlift_wsl_flips = [{
        "want_on": True,
        "expected_grants": ["dx-enable", "kvm-enable"],
        "prompts_before": 0,
        "started": 0,
    }]
    m.journal_records_wsl_grants(context)


def test_journal_records_wsl_grants_handles_no_grants_needed(monkeypatch, capsys):
    monkeypatch.setattr(base, "read_journal", lambda context: [])
    context = _context()
    context.chairlift_wsl_flips = [{
        "want_on": True,
        "expected_grants": [],
        "prompts_before": 0,
        "started": 0,
    }]
    m.journal_records_wsl_grants(context)
    assert "no privileged grant was required" in capsys.readouterr().out


def test_journal_records_wsl_grants_rejects_failed_or_unprompted_or_wrong_action(monkeypatch):
    monkeypatch.setattr(base, "auth_evidence", lambda context: "auth-evidence")
    context = _context()
    context.chairlift_wsl_flips = [{
        "want_on": True,
        "expected_grants": ["kvm-enable"],
        "prompts_before": 0,
        "started": 0,
    }]

    # Failed outcome
    monkeypatch.setattr(base, "read_journal", lambda ctx: [
        {"action": "kvm-enable", "would_run": ["/usr/bin/pkexec", base.HELPER, "kvm-enable"], "suppressed": "no"},
        {"action": "kvm-enable", "outcome": "failed"},
    ])
    monkeypatch.setattr(base, "agent_prompts", lambda ctx: 1)
    with pytest.raises(AssertionError, match="did not succeed"):
        m.journal_records_wsl_grants(context)

    # Wrong helper path
    monkeypatch.setattr(base, "read_journal", lambda ctx: [
        {"action": "kvm-enable", "would_run": ["/usr/bin/pkexec", "/usr/bin/other", "kvm-enable"], "suppressed": "no"},
        {"action": "kvm-enable", "outcome": "succeeded"},
    ])
    with pytest.raises(AssertionError, match="not journalled as a real pkexec run"):
        m.journal_records_wsl_grants(context)

    # Zero prompts answered
    monkeypatch.setattr(base, "read_journal", lambda ctx: [
        {"action": "kvm-enable", "would_run": ["/usr/bin/pkexec", base.HELPER, "kvm-enable"], "suppressed": "no"},
        {"action": "kvm-enable", "outcome": "succeeded"},
    ])
    monkeypatch.setattr(base, "agent_prompts", lambda ctx: 0)
    with pytest.raises(AssertionError, match="answered no password prompt"):
        m.journal_records_wsl_grants(context)

    # Wrong polkit action banner in transcript
    monkeypatch.setattr(base, "agent_prompts", lambda ctx: 1)
    monkeypatch.setattr(
        base,
        "run_ssh",
        lambda *a, **kw: ("==== AUTHENTICATING FOR io.projectbluefin.chairlift.ublue.auto-updates-disable ====", 0),
    )
    with pytest.raises(AssertionError, match="not one for WSL Mode's grants"):
        m.journal_records_wsl_grants(context)


# --- Switch state wait & fail-fast handling ---------------------------------


def test_wait_for_wsl_switch_succeeds_when_ready(monkeypatch, capsys):
    switch = Node("switch", checked=True, sensitive=True)
    row = Node("list item", "WSL Mode", [
        Node("label", "WSL Mode"),
        Node("label", "Your Linux virtual machine is ready."),
        switch,
    ])
    window = Node("frame", "Control Center", [row])
    monkeypatch.setattr(base, "_window", lambda: window)
    monkeypatch.setattr(nav, "row_node", lambda win, title: row)
    monkeypatch.setattr(base, "_row_switch", lambda win, title: switch)
    m.control_center_shows_wsl_on(_context())
    assert "Control Center shows 'WSL Mode' on" in capsys.readouterr().out


@pytest.mark.parametrize("subtitle", [
    "Virtualization access granted. Log out and back in, then turn on WSL Mode again.",
    "Couldn't turn on WSL Mode. Try again.",
    "Not available on this computer.",
])
def test_wait_for_wsl_switch_fails_fast_on_terminal_enable_failure(monkeypatch, subtitle):
    switch = Node("switch", checked=False, sensitive=True)
    row = Node("list item", "WSL Mode", [Node("label", "WSL Mode"), Node("label", subtitle), switch])
    window = Node("frame", "Control Center", [row])
    monkeypatch.setattr(base, "_window", lambda: window)
    monkeypatch.setattr(nav, "row_node", lambda win, title: row)
    monkeypatch.setattr(base, "_row_switch", lambda win, title: switch)
    monkeypatch.setattr(base, "auth_evidence", lambda context: "auth-ev")
    monkeypatch.setattr(m, "wsl_evidence", lambda context, **_: "wsl-ev")

    with pytest.raises(AssertionError, match="reported a failure instead of turning on"):
        m._wait_for_wsl_switch_state(_context(), True, 30, "WSL Mode on")


def test_wait_for_wsl_switch_rejects_awaiting_login_even_if_checked(monkeypatch):
    switch = Node("switch", checked=True, sensitive=True)
    row = Node("list item", "WSL Mode", [
        Node("label", "WSL Mode"),
        Node("label", "Your Linux virtual machine is running but not ready yet."),
        switch,
    ])
    window = Node("frame", "Control Center", [row])
    monkeypatch.setattr(base, "_window", lambda: window)
    monkeypatch.setattr(nav, "row_node", lambda win, title: row)
    monkeypatch.setattr(base, "_row_switch", lambda win, title: switch)
    monkeypatch.setattr(m, "wsl_evidence", lambda context, **_: "wsl-ev")
    with pytest.raises(AssertionError, match="must not treat awaiting-login or unready state as ready"):
        m._wait_for_wsl_switch_state(_context(), True, 30, "WSL Mode on")


def test_wait_for_wsl_switch_fails_fast_on_disable_failure(monkeypatch):
    switch = Node("switch", checked=True, sensitive=True)
    row = Node("list item", "WSL Mode", [
        Node("label", "WSL Mode"),
        Node("label", "Couldn't turn off WSL Mode. Try again."),
        switch,
    ])
    window = Node("frame", "Control Center", [row])
    monkeypatch.setattr(base, "_window", lambda: window)
    monkeypatch.setattr(nav, "row_node", lambda win, title: row)
    monkeypatch.setattr(base, "_row_switch", lambda win, title: switch)
    monkeypatch.setattr(base, "auth_evidence", lambda context: "auth-ev")
    monkeypatch.setattr(m, "wsl_evidence", lambda context, **_: "wsl-ev")
    with pytest.raises(AssertionError, match="reported a failure instead of turning off"):
        m._wait_for_wsl_switch_state(_context(), False, 30, "WSL Mode off")


def _failed_switch_window(monkeypatch, checked):
    switch = Node("switch", checked=checked, sensitive=True)
    subtitle = "Couldn't turn on WSL Mode. Try again." if not checked else "Couldn't turn off WSL Mode. Try again."
    row = Node("list item", "WSL Mode", [Node("label", "WSL Mode"), Node("label", subtitle), switch])
    window = Node("frame", "Control Center", [row])
    monkeypatch.setattr(base, "_window", lambda: window)
    monkeypatch.setattr(nav, "row_node", lambda win, title: row)
    monkeypatch.setattr(base, "_row_switch", lambda win, title: switch)
    monkeypatch.setattr(base, "auth_evidence", lambda context: "auth-ev")


def test_wait_for_wsl_switch_skips_when_nsl_readiness_limit_expires(monkeypatch, capsys):
    _failed_switch_window(monkeypatch, checked=False)
    calls = []
    monkeypatch.setattr(m, "wsl_evidence", lambda context, **_: calls.append(1) or f"x {m.NSL_READINESS_TIMEOUT_MARKER}; disks retained")
    monkeypatch.setattr(m, "wsl_host_is_nested_vm", lambda context: True)
    cleaned = []
    monkeypatch.setattr(m, "_clean_up_before_skip", lambda context: cleaned.append(context))
    context = _context()

    m._wait_for_wsl_switch_state(context, True, 30, "WSL Mode on")

    context.scenario.skip.assert_called_once()
    message = context.scenario.skip.call_args.args[0]
    assert "nested virtualization is too slow" in message
    assert "projectbluefin/testsuite#1599" in message
    assert cleaned == [context]
    assert calls == [1]
    assert "skipping: nsl's 90 s VM readiness limit expired" in capsys.readouterr().out


def test_wait_for_wsl_switch_poll_timeout_skips_when_nsl_readiness_limit_expires_beyond_tail(monkeypatch, capsys):
    """The poll-timeout path (base._poll raises) routes through the same
    readiness skip as the failed-status path, and the marker is found even
    when it sits beyond the last 6000 characters of the evidence."""
    _failed_switch_window(monkeypatch, checked=False)

    def poll_raises(what, timeout, probe):
        raise AssertionError(f"{what} timed out")

    monkeypatch.setattr(base, "_poll", poll_raises)
    evidence = f"x {m.NSL_READINESS_TIMEOUT_MARKER}; disks retained\n" + ("journal line\n" * 800)
    assert m.NSL_READINESS_TIMEOUT_MARKER not in evidence[-6000:]
    monkeypatch.setattr(m, "wsl_evidence", lambda context, **_: evidence)
    monkeypatch.setattr(m, "wsl_host_is_nested_vm", lambda context: True)
    cleaned = []
    monkeypatch.setattr(m, "_clean_up_before_skip", lambda context: cleaned.append(context))
    context = _context()

    m._wait_for_wsl_switch_state(context, True, 30, "WSL Mode on")

    context.scenario.skip.assert_called_once()
    message = context.scenario.skip.call_args.args[0]
    assert "nested virtualization is too slow" in message
    assert "projectbluefin/testsuite#1599" in message
    assert cleaned == [context]
    assert "skipping: nsl's 90 s VM readiness limit expired" in capsys.readouterr().out


def test_wait_for_wsl_switch_fails_on_readiness_timeout_when_host_is_not_nested(monkeypatch, capsys):
    """A readiness timeout on a host that is not a nested-virtualization guest
    is a real failure (a guest that never boots looks identical), never a skip
    (projectbluefin/testsuite#1606)."""
    _failed_switch_window(monkeypatch, checked=False)
    monkeypatch.setattr(m, "wsl_evidence", lambda context, **_: f"x {m.NSL_READINESS_TIMEOUT_MARKER}")
    monkeypatch.setattr(m, "wsl_host_is_nested_vm", lambda context: False)
    cleaned = []
    monkeypatch.setattr(m, "_clean_up_before_skip", lambda context: cleaned.append(context))
    context = _context()

    with pytest.raises(AssertionError, match="reported a failure instead of turning on"):
        m._wait_for_wsl_switch_state(context, True, 30, "WSL Mode on")

    context.scenario.skip.assert_not_called()
    assert cleaned == []
    assert "not skipping" in capsys.readouterr().out


def test_wsl_host_is_nested_vm_accepts_only_virtualized_hosts(monkeypatch):
    for virt, expected in [("kvm\n", True), ("qemu\n", True), ("microsoft\n", True),
                           ("none\n", False), ("unknown\n", False), ("", False)]:
        calls = _ssh(monkeypatch, {"systemd-detect-virt": (virt, 0)})
        assert m.wsl_host_is_nested_vm(_context()) is expected, virt
        # --vm keeps container runtimes (docker, podman, ...) out of the probe:
        # they print "none" instead of their own virt type.
        assert "--vm" in calls[0]


def test_wsl_host_is_nested_vm_fails_closed_on_probe_error(monkeypatch):
    _ssh(monkeypatch, {"systemd-detect-virt": ("", 1)})
    assert m.wsl_host_is_nested_vm(_context()) is False

    def boom(*args, **kwargs):
        raise RuntimeError("ssh down")

    monkeypatch.setattr(base, "run_ssh", boom)
    assert m.wsl_host_is_nested_vm(_context()) is False


def test_wait_for_wsl_switch_still_fails_on_other_evidence(monkeypatch):
    _failed_switch_window(monkeypatch, checked=False)
    monkeypatch.setattr(m, "wsl_evidence", lambda context, **_: "nsl doctor: FAIL kvm")
    context = _context()

    with pytest.raises(AssertionError, match="nsl doctor: FAIL kvm"):
        m._wait_for_wsl_switch_state(context, True, 30, "WSL Mode on")

    context.scenario.skip.assert_not_called()


def test_wait_for_wsl_switch_off_with_readiness_marker_still_fails(monkeypatch):
    _failed_switch_window(monkeypatch, checked=True)
    monkeypatch.setattr(m, "wsl_evidence", lambda context, **_: f"x {m.NSL_READINESS_TIMEOUT_MARKER}")
    context = _context()

    with pytest.raises(AssertionError, match="reported a failure instead of turning off"):
        m._wait_for_wsl_switch_state(context, False, 30, "WSL Mode off")

    context.scenario.skip.assert_not_called()


# --- Guest verification: running and stopped --------------------------------


def test_managed_wsl_machine_is_running_proves_list_and_run(monkeypatch, capsys):
    monkeypatch.setattr(
        m,
        "wsl_system_state",
        lambda context: _state(
            kvm_group_member="yes",
            nsl_bin="/home/linuxbrew/.linuxbrew/bin/nsl",
            machines={"ubuntu": "running"},
            groups="bluefin-test wheel kvm",
        ),
    )
    calls = _ssh(monkeypatch, {
        "--cd / true": ("", 0),
        "cat /etc/os-release": ('NAME="Ubuntu"\nPRETTY_NAME="Ubuntu 26.04 LTS"\n', 0),
    })
    context = _context()
    m.managed_wsl_machine_is_running(context)
    assert context.chairlift_wsl_machine == "ubuntu"
    assert any("run -m ubuntu --cd / true" in cmd for cmd in calls)
    assert any("run -m ubuntu --cd / cat /etc/os-release" in cmd for cmd in calls)
    out = capsys.readouterr().out
    assert "CHAIRLIFT wsl: fresh SSH login sees" in out
    assert "Ubuntu 26.04 LTS" in out


def test_managed_wsl_machine_is_running_fails_when_nsl_run_fails(monkeypatch):
    monkeypatch.setattr(
        m,
        "wsl_system_state",
        lambda context: _state(
            kvm_group_member="yes",
            nsl_bin="/home/linuxbrew/.linuxbrew/bin/nsl",
            machines={"ubuntu": "running"},
        ),
    )
    monkeypatch.setattr(m, "wsl_evidence", lambda context, **_: "wsl-ev")
    _ssh(monkeypatch, {"--cd / true": ("vm unreachable", 1)})
    with pytest.raises(AssertionError, match="run -m ubuntu --cd / true failed"):
        m.managed_wsl_machine_is_running(_context())


def test_managed_wsl_machine_is_running_poll_timeout_reports_evidence_tail(monkeypatch, tmp_path):
    """When polling for the managed machine times out, the failure message
    carries the poll error plus only the last WSL_EVIDENCE_TAIL characters of
    WSL evidence."""

    def poll_raises(what, timeout, probe):
        raise AssertionError(f"{what} timed out")

    monkeypatch.setattr(base, "_poll", poll_raises)
    evidence = "HEADMARKER\n" + ("journal line\n" * 800) + "TAILMARKER\n"
    monkeypatch.setattr(base, "run_ssh", lambda context, cmd, timeout=0: (evidence, 0))

    with pytest.raises(AssertionError) as excinfo:
        m.managed_wsl_machine_is_running(_context(tmp_path))

    message = str(excinfo.value)
    assert "managed nsl machine listed as running timed out" in message
    assert "TAILMARKER" in message
    assert "HEADMARKER" not in message


def test_managed_wsl_machine_is_stopped_preserves_machine_and_other_machines(monkeypatch, capsys):
    monkeypatch.setattr(
        m,
        "wsl_system_state",
        lambda context: _state(
            kvm_group_member="yes",
            nsl_bin="/home/linuxbrew/.linuxbrew/bin/nsl",
            machines={"ubuntu": "stopped", "work": "running"},
        ),
    )
    waited = []
    monkeypatch.setattr(
        m,
        "_wait_for_wsl_switch_state",
        lambda context, want, timeout, what: waited.append((want, timeout, what)),
    )
    context = _context()
    context.chairlift_wsl_machine = "ubuntu"
    context.chairlift_wsl_other_machines_before_off = {"work": "running"}
    m.managed_wsl_machine_is_stopped(context)
    assert waited and waited[0][0] is False
    assert "other machines untouched ({'work': 'running'})" in capsys.readouterr().out


def test_managed_wsl_machine_is_stopped_fails_when_other_machine_changed(monkeypatch):
    monkeypatch.setattr(
        m,
        "wsl_system_state",
        lambda context: _state(
            kvm_group_member="yes",
            nsl_bin="/home/linuxbrew/.linuxbrew/bin/nsl",
            machines={"ubuntu": "stopped", "work": "stopped"},
        ),
    )
    context = _context()
    context.chairlift_wsl_machine = "ubuntu"
    context.chairlift_wsl_other_machines_before_off = {"work": "running"}
    with pytest.raises(AssertionError, match="changed other nsl machines"):
        m.managed_wsl_machine_is_stopped(context)


# --- Cleanup / restore_wsl_state --------------------------------------------


def test_restore_wsl_state_noop_without_initial_off(monkeypatch):
    calls = _ssh(monkeypatch, {})
    m.restore_wsl_state(_context(), remove_on_failure=True)
    assert calls == []


def test_restore_wsl_state_stops_running_managed_machine_and_keeps_on_pass(monkeypatch):
    monkeypatch.setattr(dev, "stop_docker_helper", lambda ctx: {"helper_running": "no", "helper_left": "no"})
    monkeypatch.setattr(m, "stop_wsl_cli", lambda ctx: {"nsl_cli_running": "no", "nsl_cli_left": "no"})
    states = [
        _state(nsl_bin="/home/linuxbrew/.linuxbrew/bin/nsl", machines={"ubuntu": "running", "work": "running"}),
        _state(nsl_bin="/home/linuxbrew/.linuxbrew/bin/nsl", machines={"ubuntu": "stopped", "work": "running"}),
    ]
    monkeypatch.setattr(m, "wsl_system_state", lambda ctx: states.pop(0))
    calls = _ssh(monkeypatch, {" stop ubuntu": ("", 0)})
    context = _context()
    context.chairlift_wsl_initial = "off"
    m.restore_wsl_state(context, remove_on_failure=False)
    assert len(calls) == 1
    assert " stop ubuntu" in calls[0]
    assert "shutdown" not in calls[0]
    assert "remove" not in calls[0]


def test_restore_wsl_state_stops_and_removes_on_failure_for_clean_retry(monkeypatch):
    monkeypatch.setattr(dev, "stop_docker_helper", lambda ctx: {"helper_running": "yes", "helper_left": "no"})
    monkeypatch.setattr(m, "stop_wsl_cli", lambda ctx: {"nsl_cli_running": "yes", "nsl_cli_left": "no"})
    states = [
        _state(nsl_bin="/home/linuxbrew/.linuxbrew/bin/nsl", machines={"ubuntu": "running", "work": "running"}),
        _state(nsl_bin="/home/linuxbrew/.linuxbrew/bin/nsl", machines={"ubuntu": "stopped", "work": "running"}),
        _state(nsl_bin="/home/linuxbrew/.linuxbrew/bin/nsl", machines={"work": "running"}),
    ]
    monkeypatch.setattr(m, "wsl_system_state", lambda ctx: states.pop(0))
    calls = _ssh(monkeypatch, {" stop ubuntu": ("", 0), " remove ubuntu --yes": ("", 0)})
    context = _context()
    context.chairlift_wsl_initial = "off"
    m.restore_wsl_state(context, remove_on_failure=True)
    assert len(calls) == 2
    assert " stop ubuntu" in calls[0]
    assert " remove ubuntu --yes" in calls[1]
    assert all("work" not in cmd and "shutdown" not in cmd for cmd in calls)


def test_restore_wsl_state_raises_if_helper_or_cli_survives(monkeypatch):
    context = _context()
    context.chairlift_wsl_initial = "off"
    monkeypatch.setattr(dev, "stop_docker_helper", lambda ctx: {"helper_running": "yes", "helper_left": "yes"})
    with pytest.raises(AssertionError, match="helper survived"):
        m.restore_wsl_state(context)

    monkeypatch.setattr(dev, "stop_docker_helper", lambda ctx: {"helper_running": "no", "helper_left": "no"})
    monkeypatch.setattr(m, "stop_wsl_cli", lambda ctx: {"nsl_cli_running": "yes", "nsl_cli_left": "yes"})
    with pytest.raises(AssertionError, match="nsl CLI process survived"):
        m.restore_wsl_state(context)


# --- Failure evidence includes Control Center's own error -------------------


def test_wsl_diagnostics_capture_control_center_journal_and_nsl_processes():
    text = m.WSL_DIAGNOSTICS
    assert "journalctl --user --no-pager -u 'run-p*' -u 'run-u*' -b -n 120" in text
    journal_cmd = text[text.index("journalctl --user") :].split(";", 1)[0]
    assert "grep" not in journal_cmd, "Control Center's stderr lines carry no app name; do not text-filter them"
    assert 'pgrep -a -u "$(id -u)" nsl' in text
    assert "nsl per-machine logs" in text
    assert text.index("pgrep -a") < text.index("nsl doctor")
    assert "journalctl --user --no-pager -u 'nsl-*' -b -n 200" in text
    assert text.index("-u 'nsl-*'") < text.index("nsl doctor")


def test_wsl_evidence_preserves_readiness_marker_beyond_the_tail_slice(monkeypatch, tmp_path):
    """Passing tail=None preserves the readiness-timeout marker even when it
    sits beyond the last WSL_EVIDENCE_TAIL chars, while default calls return
    only the tail slice (projectbluefin/testsuite#1461)."""
    long_journal = f"nsl: {m.NSL_READINESS_TIMEOUT_MARKER}; disks retained\n" + ("journal line\n" * 800)
    monkeypatch.setattr(base, "run_ssh", lambda context, cmd, timeout=0: (long_journal, 0))
    ctx = _context(tmp_path)
    full = m.wsl_evidence(ctx, tail=None)
    tailed = m.wsl_evidence(ctx)
    assert m.NSL_READINESS_TIMEOUT_MARKER in full
    assert len(tailed) <= m.WSL_EVIDENCE_TAIL
    assert m.NSL_READINESS_TIMEOUT_MARKER not in tailed


def test_wsl_evidence_saves_diagnostics_artifact(monkeypatch, tmp_path):
    monkeypatch.setattr(base, "run_ssh", lambda context, cmd, timeout=0: ("journal says boom", 0))
    out = m.wsl_evidence(_context(tmp_path))
    assert "journal says boom" in out
    saved = tmp_path / "chairlift_wsl_diagnostics.txt"
    content = saved.read_text(encoding="utf-8")
    assert "journal says boom" in content
    assert "== WSL Mode Details" in content
    assert "could not open 'WSL Mode Details'" in content


def test_wsl_evidence_reads_details_dialog_and_appends_to_artifact(monkeypatch, tmp_path):
    monkeypatch.setattr(base, "run_ssh", lambda context, cmd, timeout=0: ("== nsl list\nNo machines", 0))
    diagnostic = "nsl create ubuntu failed: exit status 1: image pull timed out"
    close_btn = Node("push button", "Close", [Node("label", "Close")])
    dialog = Node(
        "alert",
        "WSL Mode Details",
        [
            Node("label", "WSL Mode Details"),
            Node("label", diagnostic),
            close_btn,
        ],
        showing=False,
        description=diagnostic,
    )
    toast = Node("alert", "", [Node("label", "Unrelated toast"), Node("push button", "Dismiss")])

    def open_dialog(_action):
        dialog.showing = True

    def close_dialog(_action):
        dialog.showing = False

    close_btn._on_action = close_dialog
    details_btn = Node("push button", "Details", on_action=open_dialog)
    row = Node(
        "list item",
        "WSL Mode",
        [
            Node("label", "WSL Mode"),
            Node("label", "Couldn't turn on WSL Mode. Try again."),
            Node("push button", "Recheck"),
            details_btn,
        ],
    )
    window = Node("frame", "Control Center", [row, toast, dialog])
    app = Node("application", "chairlift", [window])
    monkeypatch.setattr(base, "_app", lambda: app)
    monkeypatch.setattr(base, "_window", lambda: window)

    out = m.wsl_evidence(_context(tmp_path))

    assert details_btn.done == ["click"]
    assert close_btn.done == ["click"]
    assert dialog.showing is False
    saved = (tmp_path / "chairlift_wsl_diagnostics.txt").read_text(encoding="utf-8")
    assert "== nsl list" in saved
    assert "== WSL Mode Details\n" + diagnostic in saved
    assert "Unrelated toast" not in saved
    assert "\nClose\n" not in saved
    assert diagnostic in out
    assert saved.index("== nsl list") < saved.index("== WSL Mode Details")


def test_wsl_details_text_reads_unnamed_dialog_and_text_property(monkeypatch):
    close_btn = Node("button", "Close")
    dialog = Node(
        "dialog",
        "",
        [
            Node("label", "WSL Mode Details"),
            Node("text", "", text="nsl run -m ubuntu --cd / true: timed out"),
            Node("label", "hidden stale text", showing=False),
            close_btn,
        ],
    )
    details_btn = Node("push button", "Details")
    row = Node("list item", "WSL Mode", [Node("label", "WSL Mode"), details_btn])
    window = Node("frame", "Control Center", [row])
    app = Node("application", "chairlift", [window, dialog])
    monkeypatch.setattr(base, "_app", lambda: app)
    monkeypatch.setattr(base, "_window", lambda: window)

    text = m.wsl_details_text(timeout=0)

    assert details_btn.done == ["click"]
    assert close_btn.done == ["click"]
    assert text == "nsl run -m ubuntu --cd / true: timed out"


def test_wsl_evidence_records_when_details_button_is_missing_or_insensitive(monkeypatch, tmp_path):
    monkeypatch.setattr(base, "run_ssh", lambda context, cmd, timeout=0: ("== nsl list\nNo machines", 0))
    row = Node("list item", "WSL Mode", [Node("label", "WSL Mode"), Node("push button", "Recheck")])
    window = Node("frame", "Control Center", [row])
    monkeypatch.setattr(base, "_window", lambda: window)

    out = m.wsl_evidence(_context(tmp_path))

    saved = (tmp_path / "chairlift_wsl_diagnostics.txt").read_text(encoding="utf-8")
    assert "== WSL Mode Details" in saved
    assert "could not open 'WSL Mode Details'" in saved
    assert "Details" in saved
    assert "could not open 'WSL Mode Details'" in out

    insensitive_btn = Node("push button", "Details", sensitive=False)
    row.children.append(insensitive_btn)
    insensitive_btn.parent = row
    note = m.wsl_details_text(timeout=0)
    assert insensitive_btn.done == []
    assert "insensitive" in note


def test_wsl_evidence_records_when_details_dialog_does_not_open_or_is_empty(monkeypatch, tmp_path):
    monkeypatch.setattr(base, "run_ssh", lambda context, cmd, timeout=0: ("== nsl doctor\nOK", 0))
    monkeypatch.setattr(m, "WSL_DETAILS_TIMEOUT", 0)
    details_btn = Node("push button", "Details")
    row = Node("list item", "WSL Mode", [Node("label", "WSL Mode"), details_btn])
    window = Node("frame", "Control Center", [row])
    app = Node("application", "chairlift", [window])
    monkeypatch.setattr(base, "_app", lambda: app)
    monkeypatch.setattr(base, "_window", lambda: window)

    out = m.wsl_evidence(_context(tmp_path))

    assert details_btn.done == ["click"]
    saved = (tmp_path / "chairlift_wsl_diagnostics.txt").read_text(encoding="utf-8")
    assert "== WSL Mode Details" in saved
    assert "could not open 'WSL Mode Details'" in saved
    assert "could not open 'WSL Mode Details'" in out

    close_btn = Node("push button", "Close")
    empty_dialog = Node("alert", "WSL Mode Details", [Node("label", "WSL Mode Details"), close_btn])
    app.children.append(empty_dialog)
    empty_note = m.wsl_details_text(timeout=0)
    assert "showed no body text" in empty_note
    assert close_btn.done == ["click"]

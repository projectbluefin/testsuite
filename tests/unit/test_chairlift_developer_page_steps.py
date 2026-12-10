"""Unit tests for tests/chairlift/features/steps/developer_page_steps.py.

The AT-SPI tree and the SSH hop are fakes, so these check the command shapes,
state parsing, journal proof and failure branches, not what a booted image
does.
"""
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
    import tests.chairlift.features.steps.developer_page_steps as m  # noqa: PLC0415
    return m


with patch.dict(sys.modules):
    m = _import_module()
nav = m.nav
base = m.base


class Node:
    def __init__(self, role, name="", children=(), checked=False, sensitive=True):
        self.roleName = role
        self.name = name
        self.children = list(children)
        self.checked = checked
        self.sensitive = sensitive
        self.showing = True
        self.actions = {"click": object()}
        self.parent = None
        for child in self.children:
            child.parent = self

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


def _state(service="inactive", socket="inactive", groups="bluefin-test wheel"):
    return {
        "docker.service.load": "not-found" if service == "inactive" else "loaded",
        "docker.service.active": service,
        "docker.socket.load": "not-found" if socket == "inactive" else "loaded",
        "docker.socket.active": socket,
        "groups": groups,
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


def test_docker_running_and_off_read_both_units():
    assert m.docker_running(_state(service="active"))
    assert m.docker_running(_state(socket="activating"))
    assert not m.docker_running(_state())
    assert m.docker_off(_state())
    assert not m.docker_off(_state(service="failed"))
    assert "docker.service=loaded/active" in m.describe_docker_state(_state(service="active"))


def test_docker_is_off_records_the_initial_state(monkeypatch):
    monkeypatch.setattr(m, "docker_system_state", lambda context: _state())
    context = _context()
    m.docker_is_off_on_the_system(context)
    assert context.chairlift_docker_initial == "off"
    context.scenario.skip.assert_not_called()


def test_docker_is_off_skips_when_docker_is_already_on(monkeypatch, capsys):
    monkeypatch.setattr(m, "docker_system_state", lambda context: _state(service="active"))
    context = _context()
    m.docker_is_off_on_the_system(context)
    context.scenario.skip.assert_called_once()
    assert "already running" in context.scenario.skip.call_args.args[0]
    assert not hasattr(context, "chairlift_docker_initial")


def test_docker_is_off_fails_a_failed_daemon(monkeypatch):
    monkeypatch.setattr(m, "docker_system_state", lambda context: _state(service="failed"))
    with pytest.raises(AssertionError, match="neither running nor cleanly stopped"):
        m.docker_is_off_on_the_system(_context())


def test_docker_system_state_rejects_partial_output(monkeypatch):
    _ssh(monkeypatch, {"systemctl show": ("docker.service.load=loaded\n", 0)})
    with pytest.raises(AssertionError, match="could not read Docker's units"):
        m.docker_system_state(_context())


def test_capability_skip_matches_only_the_known_image_gaps():
    assert m.capability_skip("Turning on Docker needs a newer system version. Update this computer") in \
        m.UNSUPPORTED_MESSAGES
    assert m.capability_skip("Docker controls aren't available on this computer.") in m.UNSUPPORTED_MESSAGES
    assert m.capability_skip("Couldn't check Docker's system service.") == ""


def test_row_text_lists_names_once():
    row = Node("list item", "", [Node("label", "Docker"), Node("label", "Homebrew formula"),
                                  Node("label", "Docker")])
    assert m.row_text(row) == "Docker | Homebrew formula"


def test_docker_switch_ready_requires_sensitivity_and_the_expected_state(monkeypatch):
    switch = Node("switch", checked=False, sensitive=True)
    monkeypatch.setattr(base, "_window", lambda: Node("frame", "Control Center"))
    monkeypatch.setattr(base, "_row_switch", lambda window, title: switch)
    assert m.docker_switch_ready(_context(), True) is switch
    assert m.docker_switch_ready(_context(), False) is None
    switch.sensitive = False
    assert m.docker_switch_ready(_context(), True) is None


def test_flip_docker_records_the_action_and_activates_the_switch(monkeypatch):
    switch = Node("switch", checked=False)
    monkeypatch.setattr(base, "_window", lambda: Node("frame", "Control Center"))
    monkeypatch.setattr(base, "_row_switch", lambda window, title: switch)
    activated = []
    monkeypatch.setattr(base, "activate", lambda node: activated.append(node) or "click")
    monkeypatch.setattr(base, "agent_prompts", lambda context: 3)
    context = _context()
    m._flip_docker(context, want_on=True)
    assert activated == [switch]
    assert context.chairlift_docker_flips[0]["action"] == "docker-enable"
    assert context.chairlift_docker_flips[0]["prompts_before"] == 3


def test_flip_docker_skips_a_switch_the_image_does_not_offer(monkeypatch):
    row = Node("list item", "", [Node("label", "Turning on Docker needs a newer system version.")])
    monkeypatch.setattr(base, "_poll", MagicMock(side_effect=AssertionError("never sensitive")))
    monkeypatch.setattr(base, "_window", lambda: Node("frame", "Control Center"))
    monkeypatch.setattr(nav, "row_node", lambda window, title: row)
    context = _context()
    m._flip_docker(context, want_on=True)
    context.scenario.skip.assert_called_once()
    assert "newer system version" in context.scenario.skip.call_args.args[0]


def test_flip_docker_releases_what_it_started_before_a_capability_skip(monkeypatch):
    row = Node("list item", "", [Node("label", "Docker controls aren't available on this computer.")])
    monkeypatch.setattr(base, "_poll", MagicMock(side_effect=AssertionError("never sensitive")))
    monkeypatch.setattr(base, "_window", lambda: Node("frame", "Control Center"))
    monkeypatch.setattr(nav, "row_node", lambda window, title: row)
    stopped = []
    monkeypatch.setattr(base, "stop_password_agent", lambda context: stopped.append("agent"))
    monkeypatch.setattr(base, "stop_app_instances", lambda process: stopped.append("app"))
    monkeypatch.setattr(m, "restore_docker_state", lambda context: stopped.append("docker"))
    context = _context()
    context.chairlift_agent_started = True
    context.chairlift_docker_initial = "off"
    context.chairlift_launched = 1.0
    m._flip_docker(context, want_on=True)
    assert stopped == ["agent", "docker", "app"]
    context.scenario.skip.assert_called_once()


def test_flip_docker_fails_for_an_unexplained_insensitive_switch(monkeypatch):
    row = Node("list item", "", [Node("label", "Couldn't check Docker's system service.")])
    monkeypatch.setattr(base, "_poll", MagicMock(side_effect=AssertionError("never sensitive")))
    monkeypatch.setattr(base, "_window", lambda: Node("frame", "Control Center"))
    monkeypatch.setattr(nav, "row_node", lambda window, title: row)
    with pytest.raises(AssertionError, match="never sensitive"):
        m._flip_docker(_context(), want_on=True)


def _journal(*records):
    return records


def test_assert_docker_enable_proves_the_prompt_and_the_journal(monkeypatch):
    dispatches = [
        {"action": "docker-enable", "would_run": ["pkexec", base.HELPER, "docker-enable"], "suppressed": "no"},
        {"action": "docker-enable", "outcome": "succeeded", "exit_code": 0, "executed": [["systemctl", "start"]]},
    ]
    monkeypatch.setattr(base, "read_journal", lambda context: dispatches)
    monkeypatch.setattr(base, "agent_prompts", lambda context: 2)
    monkeypatch.setattr(base, "run_ssh", lambda *a, **kw: (
        "==== AUTHENTICATING FOR io.projectbluefin.chairlift.ublue.docker-enable ====", 0))
    context = _context()
    context.chairlift_docker_flips = [{"action": "docker-enable", "prompts_before": 1, "started": 0}]
    context.chairlift_developer_was_off = True
    m._assert_docker_action(context, "docker-enable", 0, "enable")


def test_assert_docker_enable_proves_the_absolute_pkexec_path(monkeypatch):
    # ChairLift journals the escalation as /usr/bin/pkexec (internal/pkexec);
    # the docker step must accept it the same way it accepts the bare pkexec.
    dispatches = [
        {"action": "docker-enable", "would_run": ["/usr/bin/pkexec", base.HELPER, "docker-enable"], "suppressed": "no"},
        {"action": "docker-enable", "outcome": "succeeded", "exit_code": 0, "executed": [["systemctl", "start"]]},
    ]
    monkeypatch.setattr(base, "read_journal", lambda context: dispatches)
    monkeypatch.setattr(base, "agent_prompts", lambda context: 2)
    monkeypatch.setattr(base, "run_ssh", lambda *a, **kw: (
        "==== AUTHENTICATING FOR io.projectbluefin.chairlift.ublue.docker-enable ====", 0))
    context = _context()
    context.chairlift_docker_flips = [{"action": "docker-enable", "prompts_before": 1, "started": 0}]
    context.chairlift_developer_was_off = True
    m._assert_docker_action(context, "docker-enable", 0, "enable")


def test_assert_docker_enable_rejects_a_developer_mode_promotion(monkeypatch):
    dispatches = [
        {"action": "docker-enable", "would_run": ["pkexec", base.HELPER, "docker-enable"], "suppressed": "no"},
        {"action": "docker-enable", "outcome": "succeeded", "exit_code": 0, "executed": [["systemctl", "start"]]},
        {"action": "dx-enable", "outcome": "succeeded"},
    ]
    monkeypatch.setattr(base, "read_journal", lambda context: dispatches)
    monkeypatch.setattr(base, "agent_prompts", lambda context: 2)
    monkeypatch.setattr(base, "run_ssh", lambda *a, **kw: (
        "==== AUTHENTICATING FOR io.projectbluefin.chairlift.ublue.docker-enable ====", 0))
    context = _context()
    context.chairlift_docker_flips = [{"action": "docker-enable", "prompts_before": 1, "started": 0}]
    context.chairlift_developer_was_off = True
    with pytest.raises(AssertionError, match="must not turn on Developer Mode"):
        m._assert_docker_action(context, "docker-enable", 0, "enable")


def test_assert_docker_enable_rejects_a_developer_mode_only_prompt(monkeypatch):
    dispatches = [
        {"action": "docker-enable", "would_run": ["pkexec", base.HELPER, "docker-enable"], "suppressed": "no"},
        {"action": "docker-enable", "outcome": "succeeded", "exit_code": 0, "executed": [["systemctl", "start"]]},
    ]
    monkeypatch.setattr(base, "read_journal", lambda context: dispatches)
    monkeypatch.setattr(base, "agent_prompts", lambda context: 2)
    monkeypatch.setattr(base, "run_ssh", lambda *a, **kw: (
        "==== AUTHENTICATING FOR io.projectbluefin.chairlift.ublue.dx-enable ====", 0))
    monkeypatch.setattr(base, "auth_evidence", lambda context: "evidence")
    context = _context()
    context.chairlift_docker_flips = [{"action": "docker-enable", "prompts_before": 1, "started": 0}]
    context.chairlift_developer_was_off = True
    with pytest.raises(AssertionError, match="not the one for Docker"):
        m._assert_docker_action(context, "docker-enable", 0, "enable")


def test_assert_docker_enable_rejects_a_failed_outcome(monkeypatch):
    monkeypatch.setattr(base, "read_journal", lambda context: _journal(
        {"action": "docker-enable", "would_run": ["pkexec", base.HELPER, "docker-enable"], "suppressed": "no"},
        {"action": "docker-enable", "outcome": "failed"},
    ))
    monkeypatch.setattr(base, "agent_prompts", lambda context: 2)
    monkeypatch.setattr(base, "auth_evidence", lambda context: "evidence")
    context = _context()
    context.chairlift_docker_flips = [{"action": "docker-enable", "prompts_before": 1, "started": 0}]
    with pytest.raises(AssertionError, match="did not succeed"):
        m._assert_docker_action(context, "docker-enable", 0, "enable")


def test_assert_docker_enable_rejects_a_suppressed_or_wrong_dispatch(monkeypatch):
    monkeypatch.setattr(base, "read_journal", lambda context: _journal(
        {"action": "docker-enable", "would_run": ["pkexec", "/usr/bin/other", "docker-enable"],
         "suppressed": "no"},
        {"action": "docker-enable", "outcome": "succeeded"},
    ))
    monkeypatch.setattr(base, "agent_prompts", lambda context: 2)
    monkeypatch.setattr(base, "auth_evidence", lambda context: "evidence")
    context = _context()
    context.chairlift_docker_flips = [{"action": "docker-enable", "prompts_before": 1, "started": 0}]
    with pytest.raises(AssertionError, match="not journalled as a real pkexec run"):
        m._assert_docker_action(context, "docker-enable", 0, "enable")


def test_assert_docker_enable_rejects_an_answer_from_another_action(monkeypatch):
    monkeypatch.setattr(base, "read_journal", lambda context: _journal(
        {"action": "docker-enable", "would_run": ["pkexec", base.HELPER, "docker-enable"], "suppressed": "no"},
        {"action": "docker-enable", "outcome": "succeeded"},
    ))
    monkeypatch.setattr(base, "agent_prompts", lambda context: 2)
    monkeypatch.setattr(base, "run_ssh", lambda *a, **kw: (
        "==== AUTHENTICATING FOR io.projectbluefin.chairlift.ublue.auto-updates-disable ====", 0))
    monkeypatch.setattr(base, "auth_evidence", lambda context: "evidence")
    context = _context()
    context.chairlift_docker_flips = [{"action": "docker-enable", "prompts_before": 1, "started": 0}]
    with pytest.raises(AssertionError, match="not the one for Docker"):
        m._assert_docker_action(context, "docker-enable", 0, "enable")


def test_assert_docker_disable_needs_no_prompt(monkeypatch):
    monkeypatch.setattr(base, "read_journal", lambda context: _journal(
        {"action": "docker-disable", "would_run": ["pkexec", base.HELPER, "docker-disable"], "suppressed": "no"},
        {"action": "docker-disable", "outcome": "succeeded", "exit_code": 0},
    ))
    monkeypatch.setattr(base, "agent_prompts", lambda context: 0)
    context = _context()
    context.chairlift_docker_flips = [{"action": "docker-enable", "prompts_before": 1, "started": 0},
                                      {"action": "docker-disable", "prompts_before": 1, "started": 0}]
    m._assert_docker_action(context, "docker-disable", 1, "disable")


def test_docker_cli_uses_the_login_path_first(monkeypatch):
    _ssh(monkeypatch, {"command -v docker": ("/usr/bin/docker\n", 0)})
    assert m.docker_cli(_context()) == "/usr/bin/docker"
    _ssh(monkeypatch, {"command -v docker": ("", 0)})
    assert m.docker_cli(_context()) == ""


def test_run_container_needs_the_group_and_proves_a_container_ran(monkeypatch):
    monkeypatch.setattr(m, "docker_system_state", lambda context: _state(groups="bluefin-test wheel docker"))
    monkeypatch.setattr(m, "docker_cli", lambda context: "/home/linuxbrew/.linuxbrew/bin/docker")
    _ssh(monkeypatch, {
        "version --format": ("29.0.0\n", 0),
        "hello-world": ("Hello from Docker!\nThis message shows", 0),
    })
    m.the_test_user_can_run_a_container(_context())


def test_run_container_fails_without_the_docker_group(monkeypatch):
    monkeypatch.setattr(m, "docker_system_state", lambda context: _state(groups="bluefin-test wheel"))
    monkeypatch.setattr(m, "docker_evidence", lambda context: "evidence")
    with pytest.raises(AssertionError, match="does not carry the docker group"):
        m.the_test_user_can_run_a_container(_context())


def test_run_container_fails_when_the_daemon_does_not_serve(monkeypatch):
    monkeypatch.setattr(m, "docker_system_state", lambda context: _state(groups="bluefin-test docker"))
    monkeypatch.setattr(m, "docker_cli", lambda context: "/usr/bin/docker")
    monkeypatch.setattr(m, "docker_evidence", lambda context: "evidence")
    _ssh(monkeypatch, {"version --format": ("Cannot connect to the Docker daemon", 1)})
    with pytest.raises(AssertionError, match="could not reach the system daemon"):
        m.the_test_user_can_run_a_container(_context())


def test_active_step_requires_the_socket_enabled(monkeypatch):
    monkeypatch.setattr(m, "docker_system_state", lambda context: _state(service="active", socket="active"))
    _ssh(monkeypatch, {"is-enabled": ("enabled\n", 0)})
    m.docker_is_active_on_the_system(_context())
    _ssh(monkeypatch, {"is-enabled": ("disabled\n", 0)})
    with pytest.raises(AssertionError, match="would not start at boot"):
        m.docker_is_active_on_the_system(_context())


HELPER_NO = "helper_running=no\nhelper_left=no\n"
HELPER_YES = "helper_running=yes\nhelper_left=no\n"


def test_restore_docker_state_stops_an_in_flight_enable_before_the_units(monkeypatch):
    # The reported failure: the units still read off while docker-enable was
    # installing, so cleanup used to return and the helper enabled Docker
    # after the hook, making the next attempt skip.
    monkeypatch.setattr(m, "CLEANUP_SETTLE", 0)
    monkeypatch.setattr(m, "docker_system_state", lambda context: _state())
    calls = _ssh(monkeypatch, {"pkill": (HELPER_YES, 0)})
    context = _context()
    context.chairlift_docker_initial = "off"
    m.restore_docker_state(context)
    assert calls[0].startswith("sudo -n sh -c ")
    assert "pgrep -x chairlift-helpe" in calls[0]
    assert "pkill -TERM -x chairlift-helpe" in calls[0]
    assert "pkill -KILL -x chairlift-helpe" in calls[0]
    assert not any("systemctl disable" in call for call in calls)


def test_restore_docker_state_stops_the_units_a_finished_enable_started(monkeypatch):
    states = [_state(service="active", socket="active"), _state()]
    monkeypatch.setattr(m, "docker_system_state", lambda context: states.pop(0))
    calls = _ssh(monkeypatch, {"pkill": (HELPER_NO, 0), "systemctl disable": ("", 0)})
    context = _context()
    context.chairlift_docker_initial = "off"
    m.restore_docker_state(context)
    assert "sudo -n systemctl disable --now docker.socket docker.service" in calls[1]
    assert calls[0].startswith("sudo -n sh -c ")


def test_restore_docker_state_probes_the_helper_even_when_the_units_read_off(monkeypatch):
    calls = _ssh(monkeypatch, {"pkill": (HELPER_NO, 0)})
    context = _context()
    m.restore_docker_state(context)
    assert calls == []
    context.chairlift_docker_initial = "off"
    monkeypatch.setattr(m, "docker_system_state", lambda context: _state())
    m.restore_docker_state(context)
    assert len(calls) == 1 and "pgrep" in calls[0]
    assert not any("systemctl disable" in call for call in calls)


def test_restore_docker_state_fails_when_the_helper_survives(monkeypatch):
    _ssh(monkeypatch, {"pkill": ("helper_running=yes\nhelper_left=yes\n", 0)})
    context = _context()
    context.chairlift_docker_initial = "off"
    with pytest.raises(AssertionError, match="survived cleanup"):
        m.restore_docker_state(context)


def test_stop_docker_helper_needs_readable_counts(monkeypatch):
    _ssh(monkeypatch, {"pkill": ("sudo: a password is required\n", 1)})
    with pytest.raises(AssertionError, match="could not check for a running Docker helper"):
        m.stop_docker_helper(_context())
    _ssh(monkeypatch, {"pkill": ("", 0)})
    with pytest.raises(AssertionError, match="could not check for a running Docker helper"):
        m.stop_docker_helper(_context())


def test_wait_for_docker_off_catches_a_start_that_lands_after_the_first_read(monkeypatch):
    states = [_state(), _state(service="active", socket="active")]
    monkeypatch.setattr(m, "docker_system_state", lambda context: states.pop(0))
    monkeypatch.setattr(m.time, "sleep", lambda seconds: None)
    assert m.docker_running(m.wait_for_docker_off(_context(), 3))


def test_wait_for_docker_off_returns_a_running_read_at_once(monkeypatch):
    calls = []
    monkeypatch.setattr(m, "docker_system_state",
                        lambda context: calls.append(1) or _state(service="activating"))
    monkeypatch.setattr(m.time, "sleep", lambda seconds: pytest.fail("should not settle"))
    assert m.docker_running(m.wait_for_docker_off(_context(), 3))
    assert len(calls) == 1


def test_restore_docker_state_raises_when_the_stop_fails(monkeypatch):
    monkeypatch.setattr(m, "docker_system_state", lambda context: _state(service="active"))
    _ssh(monkeypatch, {"pkill": (HELPER_NO, 0), "systemctl disable": ("denied", 1)})
    context = _context()
    context.chairlift_docker_initial = "off"
    with pytest.raises(AssertionError, match="could not restore Docker to off"):
        m.restore_docker_state(context)


def test_off_again_polls_the_units_and_the_switch(monkeypatch):
    monkeypatch.setattr(m, "docker_system_state", lambda context: _state())
    waited = []
    monkeypatch.setattr(m, "_wait_for_switch_state",
                        lambda context, want, timeout, what: waited.append((want, timeout, what)))
    m.docker_is_off_again(_context())
    assert waited and waited[0][0] is False

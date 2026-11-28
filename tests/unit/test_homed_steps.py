"""Unit tests for tests/common/features/steps/homed_steps.py.

These are logic checks with a stubbed SSH transport, not proof on an image:
the PR VM check runs the homed feature files on dakota:testing.
"""
import sys
import types
from unittest.mock import MagicMock, patch

import pytest


def _import_module():
    behave_stub = types.ModuleType("behave")
    behave_stub.step = lambda *a, **kw: (lambda f: f)
    sys.modules["behave"] = behave_stub

    if not hasattr(sys.modules.get("tests.shared"), "__path__"):
        sys.modules.pop("tests.shared", None)
    import tests.shared  # noqa: F401,PLC0415 - real package for submodule imports

    ssh_steps_stub = types.ModuleType("tests.shared.ssh_steps")
    ssh_steps_stub.run_ssh = MagicMock()
    ssh_steps_stub._is_local_target = lambda context: False
    sys.modules["tests.shared.ssh_steps"] = ssh_steps_stub

    for key in list(sys.modules):
        if "common.features.steps.homed_steps" in key:
            del sys.modules[key]

    import tests.common.features.steps.homed_steps as m  # noqa: PLC0415
    return m


# patch.dict restores sys.modules afterwards so the stubs cannot leak into
# other test modules collected later in the same run.
with patch.dict(sys.modules):
    m = _import_module()

PASSWORD = "Hm-Unit-7Tq2-xb48"
ABSENT = ("Call failed: No home for user hm-unit known", 1)


def _state_reply(state):
    return ('{"type":"usussso","data":[60123,"%s",60123,"","/home/hm-unit","/bin/bash","/o"]}' % state, 0)


def _ssh(replies):
    """Fake run_ssh: answer by the first matching substring, record each command."""
    calls = []

    def fake(context, cmd, timeout=60):
        calls.append(cmd)
        for needle, reply in replies:
            if needle in cmd:
                out, rc = reply() if callable(reply) else reply
                return out, rc
        return "", 0

    return fake, calls


def _ctx():
    context = MagicMock()
    context.ssh_user = "bluefin-test"
    return context


# --- parsing and command building -------------------------------------------

def test_parse_state_reads_the_state_field():
    assert m.parse_homed_state(*_state_reply("active")) == "active"


def test_parse_state_no_such_home_is_empty():
    assert m.parse_homed_state(*ABSENT) == ""


@pytest.mark.parametrize("reply", [("Failed to connect to bus", 1), ("not json", 0)])
def test_parse_state_other_answers_raise(reply):
    with pytest.raises(AssertionError):
        m.parse_homed_state(*reply)


def test_state_command_quotes_the_name():
    assert m.homed_state_command("hm-unit").endswith("GetHomeByName s hm-unit 2>&1")


def test_homectl_command_never_contains_the_password():
    cmd = m.homectl_command("create", "hm-unit", ["--real-name=Unit Test"], ["NEWPASSWORD"])
    assert PASSWORD not in cmd
    assert "IFS= read -r NEWPASSWORD && export NEWPASSWORD" in cmd
    assert "timeout 240 homectl" in cmd
    assert cmd.endswith("homectl create hm-unit '--real-name=Unit Test'")


def test_homectl_command_refuses_other_variables():
    with pytest.raises(AssertionError):
        m.homectl_command("create", "hm-unit", [], ["PIN"])


@pytest.mark.parametrize("name", ["bluefin-test", "root", "hm-", "hm-Upper", "hm-x;id", "xhm-unit"])
def test_names_outside_the_hm_prefix_are_refused(name):
    with pytest.raises(AssertionError):
        m.check_test_user_name(_ctx(), name)


# --- steps that send a password ---------------------------------------------

def _run_capture(context, step, *args):
    proc = MagicMock(stdout="out\n", returncode=0)
    with patch.object(m, "ssh_argv", return_value=["ssh", "vm"]), \
            patch.object(m.subprocess, "run", return_value=proc) as run:
        step(context, *args)
    argv, kwargs = run.call_args.args[0], run.call_args.kwargs
    return argv, kwargs


def test_create_sends_the_password_on_stdin_only():
    context = _ctx()
    argv, kwargs = _run_capture(
        context, m.homed_test_user_created, "hm-unit", PASSWORD, "--storage=directory --shell=/bin/bash"
    )
    assert kwargs["input"] == PASSWORD + "\n"
    assert not any(PASSWORD in arg for arg in argv)
    assert "--enforce-password-policy=no" in argv[-1]
    assert context.ssh_rc == 0
    assert context.command_stdout == "out"


def test_passwd_sends_old_then_new_password():
    _, kwargs = _run_capture(_ctx(), m.homed_test_user_changes_password, "hm-unit", "old-pw", "new-pw")
    assert kwargs["input"] == "old-pw\nnew-pw\n"


def test_update_sends_the_current_password():
    argv, kwargs = _run_capture(_ctx(), m.homed_test_user_updated, "hm-unit", PASSWORD, "--member-of=wheel")
    assert kwargs["input"] == PASSWORD + "\n"
    assert argv[-1].endswith("homectl update hm-unit --member-of=wheel")


def test_only_known_verbs_take_a_password():
    with pytest.raises(AssertionError):
        m.homectl_verb_with_password(_ctx(), "remove", "hm-unit", PASSWORD)


def test_empty_password_is_refused():
    with pytest.raises(AssertionError):
        m.run_homectl(_ctx(), "authenticate", "hm-unit", passwords=[("PASSWORD", "")])


# --- cleanup ----------------------------------------------------------------

def test_cleanup_is_registered_before_anything_runs():
    context = _ctx()
    fake, calls = _ssh([("GetHomeByName", ABSENT)])
    with patch.object(m, "run_ssh", fake):
        m.homed_test_user_absent_with_cleanup(context, "hm-unit", PASSWORD)
    context.add_cleanup.assert_called_once_with(m.remove_homed_test_user, context, "hm-unit", PASSWORD)
    assert all("GetHomeByName" in c for c in calls)


def test_cleanup_refuses_the_ssh_user():
    context = _ctx()
    with pytest.raises(AssertionError):
        m.homed_test_user_absent_with_cleanup(context, "bluefin-test", PASSWORD)
    context.add_cleanup.assert_not_called()


def test_absent_home_needs_no_removal():
    fake, calls = _ssh([("GetHomeByName", ABSENT)])
    with patch.object(m, "run_ssh", fake):
        m.remove_homed_test_user(_ctx(), "hm-unit", PASSWORD)
    assert len(calls) == 1


def _states_then(states):
    """Fake run_ssh whose GetHomeByName answers walk through ``states``."""
    states = iter(states)
    calls = []

    def fake(context, cmd, timeout=60):
        calls.append(cmd)
        if "GetHomeByName" in cmd:
            state = next(states)
            return ABSENT if state == "" else _state_reply(state)
        return "", 0

    return fake, calls


def test_active_home_is_deactivated_then_removed():
    fake, calls = _states_then(["active", ""])
    with patch.object(m, "run_ssh", fake):
        m.remove_homed_test_user(_ctx(), "hm-unit", PASSWORD)
    verbs = [c for c in calls if "GetHomeByName" not in c]
    assert verbs == ["sudo -n homectl deactivate hm-unit 2>&1", "sudo -n homectl remove hm-unit 2>&1"]


def test_locked_home_is_unlocked_with_the_password_first():
    fake, calls = _states_then(["locked", ""])
    proc = MagicMock(stdout="", returncode=0)
    with patch.object(m, "run_ssh", fake), patch.object(m, "ssh_argv", return_value=["ssh", "vm"]), \
            patch.object(m.subprocess, "run", return_value=proc) as run:
        m.remove_homed_test_user(_ctx(), "hm-unit", PASSWORD)
    assert run.call_args.kwargs["input"] == PASSWORD + "\n"
    assert run.call_args.args[0][-1].endswith("homectl unlock hm-unit")
    assert [c for c in calls if "GetHomeByName" not in c] == [
        "sudo -n homectl deactivate hm-unit 2>&1", "sudo -n homectl remove hm-unit 2>&1",
    ]


def test_failed_removal_raises():
    def fake(context, cmd, timeout=60):
        if "GetHomeByName" in cmd:
            return _state_reply("inactive")
        if "homectl remove" in cmd:
            return "Operation on home hm-unit failed: busy", 1
        return "", 0

    with patch.object(m, "run_ssh", fake):
        with pytest.raises(AssertionError, match="could not remove"):
            m.remove_homed_test_user(_ctx(), "hm-unit", PASSWORD)


def test_transitional_state_is_waited_out(monkeypatch):
    monkeypatch.setattr(m, "sleep", lambda s: None)
    fake, calls = _states_then(["deactivating", "deactivating", "inactive", ""])
    with patch.object(m, "run_ssh", fake):
        m.remove_homed_test_user(_ctx(), "hm-unit", PASSWORD)
    assert [c for c in calls if "GetHomeByName" not in c] == ["sudo -n homectl remove hm-unit 2>&1"]

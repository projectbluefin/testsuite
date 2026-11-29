"""Unit tests for tests/common/features/steps/homed_pam_steps.py.

These are logic checks with a stubbed SSH transport, not proof on an image:
the PR VM check runs dakota_homed_login.feature on dakota:testing.
"""
import base64
import re
import shlex
import sys
import types
from unittest.mock import ANY, MagicMock, patch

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
        if "common.features.steps.homed_" in key:
            del sys.modules[key]

    import tests.common.features.steps.homed_pam_steps as m  # noqa: PLC0415
    return m


# patch.dict restores sys.modules afterwards so the stubs cannot leak into
# other test modules collected later in the same run.
with patch.dict(sys.modules):
    m = _import_module()

PASSWORD = "Hm-Unit-7Tq2-xb48"
RESULT = "home after authenticate: active, mounted\nhome after pam_end: inactive, not mounted\nresult: authenticate=0 acct_mgmt=0"


def _ctx():
    context = MagicMock()
    context.ssh_user = "bluefin-test"
    context.homed_pam_last_run = None
    return context


def _program():
    namespace = {"__name__": "pam_program"}
    exec(compile(m.PAM_PROGRAM, "pam_program", "exec"), namespace)  # noqa: S102
    return namespace


# --- the command ----------------------------------------------------------------

def test_command_carries_no_password_and_reads_it_from_stdin():
    cmd = m.pam_command("gdm-password", "hm-unit", "login")
    assert cmd.startswith("sudo -n bash -c ")
    argv = shlex.split(cmd)
    assert argv[:4] == ["sudo", "-n", "bash", "-c"]
    assert argv[4].startswith("IFS= read -r PAMPW && export PAMPW && exec timeout 120 python3 -c ")
    assert argv[5:] == ["pam", argv[6], "gdm-password", "hm-unit", "login"]
    assert PASSWORD not in cmd


def test_command_embeds_the_program_unchanged():
    one_liner = shlex.split(m.pam_command("sshd", "hm-unit", "session"))[6]
    encoded = re.fullmatch(r"import base64; exec\(base64\.b64decode\('([A-Za-z0-9+/=]+)'\)\)", one_liner).group(1)
    assert base64.b64decode(encoded).decode("utf-8") == m.PAM_PROGRAM


@pytest.mark.parametrize("service", ["", "Gdm-password", "../etc/shadow", "gdm password", "sshd;id", "-sshd"])
def test_odd_service_names_are_refused(service):
    with pytest.raises(AssertionError, match="refusing PAM service"):
        m.pam_command(service, "hm-unit", "login")


def test_unknown_mode_is_refused():
    with pytest.raises(AssertionError, match="is not one of"):
        m.pam_command("sshd", "hm-unit", "locked")


# --- running it -------------------------------------------------------------------

@pytest.mark.parametrize("name", ["bluefin-test", "root", "hm-", "xhm-unit"])
def test_accounts_outside_the_hm_prefix_are_refused(name):
    with patch.object(m, "run_ssh_with_stdin") as run:
        with pytest.raises(AssertionError, match="refusing to manage"):
            m.run_pam(_ctx(), "sshd", name, PASSWORD, "login")
    run.assert_not_called()


@pytest.mark.parametrize("password", ["", "two\nlines"])
def test_password_must_be_one_line(password):
    with patch.object(m, "run_ssh_with_stdin") as run:
        with pytest.raises(AssertionError, match="one non-empty line"):
            m.run_pam(_ctx(), "sshd", "hm-unit", password, "login")
    run.assert_not_called()


def test_password_goes_on_stdin_only():
    with patch.object(m, "run_ssh_with_stdin", return_value=(RESULT, 0)) as run:
        out = m.pam_service_logs_in(_ctx(), "gdm-password", "hm-unit", PASSWORD)
    assert out is None
    (context, cmd, stdin), kwargs = run.call_args
    assert stdin == PASSWORD + "\n"
    assert PASSWORD not in cmd
    assert cmd.endswith(" gdm-password hm-unit login")
    assert kwargs == {"timeout": 180}


def test_session_step_uses_session_mode():
    with patch.object(m, "run_ssh_with_stdin", return_value=(RESULT, 0)) as run:
        m.pam_service_opens_and_closes_session(_ctx(), "system-auth", "hm-unit", PASSWORD)
    assert run.call_args.args[1].endswith(" system-auth hm-unit session")


@pytest.mark.parametrize("reply", [("home after authenticate: active, mounted", 0), (RESULT, 124), ("", 0)])
def test_a_run_without_a_result_line_fails(reply):
    context = _ctx()
    context.last_ssh_result = None
    with patch.object(m, "run_ssh_with_stdin", return_value=reply):
        with pytest.raises(AssertionError, match="did not finish"):
            m.run_pam(context, "sshd", "hm-unit", PASSWORD, "login")


def test_runs_in_one_scenario_are_two_seconds_apart():
    context = _ctx()
    clock = iter([100.0, 100.5, 102.5])
    with patch.object(m, "run_ssh_with_stdin", return_value=(RESULT, 0)), \
            patch.object(m, "monotonic", side_effect=lambda: next(clock)), \
            patch.object(m, "sleep") as sleep:
        m.run_pam(context, "sshd", "hm-unit", PASSWORD, "login")  # first run: no wait; ends at 100.0
        m.run_pam(context, "sshd", "hm-unit", PASSWORD, "login")  # 0.5 s later: waits 1.5 s
    sleep.assert_called_once_with(1.5)
    assert context.homed_pam_last_run == 102.5


# --- the program's own helpers ----------------------------------------------------

def test_program_answers_two_password_prompts_and_never_a_retry():
    p = _program()
    assert "main" in p and "answer_prompt" in p
    assert p["answer_prompt"](p["PROMPT_ECHO_OFF"], "Password: ", 0) is True
    assert p["answer_prompt"](p["PROMPT_ECHO_OFF"], "Password: ", 1) is True
    assert p["answer_prompt"](p["PROMPT_ECHO_OFF"], "Password: ", 2) is False
    assert p["answer_prompt"](p["PROMPT_ECHO_OFF"], "Sorry, try again: ", 0) is False
    assert p["answer_prompt"](p["PROMPT_ECHO_ON"], "login: ", 0) is False


def test_program_reports_the_home_in_a_fixed_form():
    p = _program()
    assert p["home_line"]("authenticate", "active", True) == "home after authenticate: active, mounted"
    assert p["home_line"]("pam_end", "inactive", False) == "home after pam_end: inactive, not mounted"
    assert p["home_line"]("pam_end", "", False) == "home after pam_end: absent, not mounted"


# --- locking ----------------------------------------------------------------------

def test_lock_registers_the_unlock_before_it_locks():
    context = _ctx()
    order = []
    context.add_cleanup.side_effect = lambda *a: order.append("cleanup")
    with patch.object(m, "run_homectl", side_effect=lambda *a, **k: order.append("lock")) as homectl:
        m.homed_test_user_locked(context, "hm-unit", PASSWORD)
    assert order == ["cleanup", "lock"]
    context.add_cleanup.assert_called_once_with(m.unlock_if_locked, context, "hm-unit", PASSWORD)
    homectl.assert_called_once_with(context, "update", "hm-unit", ["--locked=yes"], [("PASSWORD", PASSWORD)])


@pytest.mark.parametrize("reply, unlocks", [(("true", 0), True), (("false", 0), False), (("", 1), False)])
def test_cleanup_unlocks_only_a_locked_record(reply, unlocks):
    with patch.object(m, "run_ssh", return_value=reply), patch.object(m, "run_homectl") as homectl:
        m.unlock_if_locked(_ctx(), "hm-unit", PASSWORD)
    if unlocks:
        homectl.assert_called_once_with(ANY, "update", "hm-unit", ["--locked=no"], [("PASSWORD", PASSWORD)])
    else:
        homectl.assert_not_called()


def test_cleanup_refuses_other_accounts():
    with patch.object(m, "run_ssh") as run, pytest.raises(AssertionError, match="refusing to manage"):
        m.unlock_if_locked(_ctx(), "bluefin-test", PASSWORD)
    run.assert_not_called()

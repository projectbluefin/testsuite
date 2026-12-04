"""Throwaway systemd-homed accounts for the common suite (Dakota only).

Every account these steps manage is a test account named ``hm-...``. The
steps refuse any other name, so they can never act on the SSH test user or
on an account the image or the harness created.

Passwords reach homectl through its ``PASSWORD`` and ``NEWPASSWORD``
environment variables (systemd v262.1 ``src/home/homectl.c``, where homectl
calls them testing hooks; its manual does not list them). The root shell in
the VM reads them from the SSH connection's standard input with the ``read``
builtin, so no password is ever part of a command line, in the VM or on the
runner.

When homed refuses a password, homectl asks again through a password agent
that waits forever, and over SSH nobody answers. So every homectl call here
runs under ``timeout`` (exit code 124 means homectl was left waiting for a
password), and scenarios send wrong passwords to homed's D-Bus API with
``busctl`` instead of homectl.
"""

import json
import re
import shlex
import subprocess
from time import monotonic, sleep

from behave import step

from tests.shared.ssh_config import ssh_argv
from tests.shared.ssh_steps import _is_local_target, run_ssh

_TEST_USER_RE = re.compile(r"hm-[a-z0-9][a-z0-9-]*")
# States a home stays in until something changes it (systemd v262.1
# src/home/homed-home.c, home_state_table). "" means homed knows no such home.
_SETTLED_STATES = frozenset(
    {"", "unfixated", "absent", "inactive", "dirty", "active", "lingering", "locked"}
)
_SETTLE_TIMEOUT_S = 60
_POLL_S = 0.2
_HOMECTL_TIMEOUT_S = 240  # inside the VM
_SSH_TIMEOUT_S = 300  # on the runner: longer, so the limit inside the VM fires first
_SECRET_VARIABLES = ("PASSWORD", "NEWPASSWORD")
_PASSWORD_VERBS = ("authenticate", "activate", "unlock")


def check_test_user_name(context, name: str) -> None:
    """Raise unless ``name`` is a homed test account these steps may manage."""
    if not _TEST_USER_RE.fullmatch(name) or name == getattr(context, "ssh_user", None):
        raise AssertionError(
            f"refusing to manage {name!r}: systemd-homed test users are named "
            "hm-<lowercase letters, digits and dashes>"
        )


def homed_state_command(name: str) -> str:
    return (
        "sudo -n busctl --json=short call org.freedesktop.home1 /org/freedesktop/home1 "
        f"org.freedesktop.home1.Manager GetHomeByName s {shlex.quote(name)} 2>&1"
    )


def parse_homed_state(output: str, rc: int) -> str:
    """Return the home's state, or "" when homed knows no such home; raise otherwise."""
    if rc == 0:
        try:
            return json.loads(output)["data"][1]
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            raise AssertionError(f"unreadable GetHomeByName reply: {output!r}") from exc
    if "No home for user" in output:
        return ""
    raise AssertionError(f"systemd-homed did not answer GetHomeByName (rc={rc}): {output}")


def homectl_command(verb: str, name: str, options=(), secrets=()) -> str:
    """Return the remote command that runs ``homectl VERB NAME OPTIONS...`` as root.

    ``secrets`` names the environment variables the root shell reads, one line
    each and in that order, from standard input before it runs homectl.
    """
    for variable in secrets:
        if variable not in _SECRET_VARIABLES:
            raise AssertionError(f"homectl reads no password from {variable!r}")
    reads = "".join(f"IFS= read -r {v} && export {v} && " for v in secrets)
    script = f'{reads}exec timeout {_HOMECTL_TIMEOUT_S} homectl "$@" </dev/null 2>&1'
    args = " ".join(shlex.quote(arg) for arg in (verb, name, *options))
    return f"sudo -n bash -c {shlex.quote(script)} homectl {args}"


def run_ssh_with_stdin(context, cmd: str, stdin_text: str, timeout: int = _SSH_TIMEOUT_S):
    """Like ``run_ssh``, and also send ``stdin_text`` to the command's standard input.

    The common suite's session prefix (``context.ssh_command_prefix``) is left
    out on purpose: homectl needs nothing from the desktop session, and without
    it nothing runs before the root shell reads standard input.
    """
    if _is_local_target(context):
        argv = ["bash", "-c", cmd]
    else:
        argv = ssh_argv(context, quiet=True) + [cmd]
    try:
        result = subprocess.run(
            argv, input=stdin_text, capture_output=True, text=True, timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        context.command_stdout = ""
        context.last_command_output = ""
        context.ssh_rc = -1
        context.last_ssh_result = None
        raise
    stdout = result.stdout.strip()
    context.command_stdout = stdout
    context.last_command_output = stdout
    context.ssh_rc = result.returncode
    context.last_ssh_result = result
    return stdout, result.returncode


def run_homectl(context, verb: str, name: str, options=(), passwords=()):
    """Run homectl as root; ``passwords`` is a list of (variable, value) pairs."""
    check_test_user_name(context, name)
    for _, value in passwords:
        if not value or "\n" in value:
            raise AssertionError("a test password must be one non-empty line")
    cmd = homectl_command(verb, name, options, [variable for variable, _ in passwords])
    stdin_text = "".join(f"{value}\n" for _, value in passwords)
    return run_ssh_with_stdin(context, cmd, stdin_text)


def _state(context, name: str) -> str:
    out, rc = run_ssh(context, homed_state_command(name), timeout=30)
    return parse_homed_state(out, rc)


def settled_homed_state(context, name: str) -> str:
    """Return the home's state once it is no longer changing (at most 60 s)."""
    deadline = monotonic() + _SETTLE_TIMEOUT_S
    state = _state(context, name)
    while state not in _SETTLED_STATES and monotonic() < deadline:
        sleep(_POLL_S)
        state = _state(context, name)
    return state


def remove_homed_test_user(context, name: str, password: str) -> None:
    """Remove the homed test account ``name`` if it exists; raise if it cannot."""
    check_test_user_name(context, name)
    state = settled_homed_state(context, name)
    if state == "":
        return
    if state == "locked":
        run_homectl(context, "unlock", name, passwords=[("PASSWORD", password)])
    if state in ("active", "lingering", "locked"):
        run_ssh(context, f"sudo -n homectl deactivate {shlex.quote(name)} 2>&1", timeout=_SSH_TIMEOUT_S)
    out, rc = run_ssh(context, f"sudo -n homectl remove {shlex.quote(name)} 2>&1", timeout=_SSH_TIMEOUT_S)
    final = settled_homed_state(context, name)
    if rc != 0 or final != "":
        raise AssertionError(
            f"could not remove systemd-homed test user {name!r} "
            f"(state before: {state!r}, after: {final!r}, rc={rc}): {out}"
        )


@step('systemd-homed test user "{name}" with password "{password}" is absent now and removed again when the scenario ends')
def homed_test_user_absent_with_cleanup(context, name: str, password: str) -> None:
    check_test_user_name(context, name)
    # Register first, so a leftover that cannot be removed now is tried again
    # when the scenario ends.
    context.add_cleanup(remove_homed_test_user, context, name, password)
    remove_homed_test_user(context, name, password)


@step('systemd-homed test user "{name}" is created with password "{password}" and homectl options "{options}"')
def homed_test_user_created(context, name: str, password: str, options: str) -> None:
    # --enforce-password-policy=no: otherwise homed may refuse a test password
    # as too weak, and homectl would then wait for a new one.
    run_homectl(
        context, "create", name,
        [*shlex.split(options), "--enforce-password-policy=no"],
        [("NEWPASSWORD", password)],
    )


@step('homectl "{verb}" runs for systemd-homed test user "{name}" with password "{password}"')
def homectl_verb_with_password(context, verb: str, name: str, password: str) -> None:
    if verb not in _PASSWORD_VERBS:
        raise AssertionError(f"homectl {verb!r} is not one of {_PASSWORD_VERBS}")
    run_homectl(context, verb, name, passwords=[("PASSWORD", password)])


@step('systemd-homed test user "{name}" is updated with password "{password}" and homectl options "{options}"')
def homed_test_user_updated(context, name: str, password: str, options: str) -> None:
    run_homectl(context, "update", name, shlex.split(options), [("PASSWORD", password)])


@step('systemd-homed test user "{name}" changes password from "{old}" to "{new}"')
def homed_test_user_changes_password(context, name: str, old: str, new: str) -> None:
    run_homectl(context, "passwd", name, passwords=[("PASSWORD", old), ("NEWPASSWORD", new)])

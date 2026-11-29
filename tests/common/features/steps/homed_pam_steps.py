"""Log a systemd-homed test account in through Dakota's real PAM stacks.

The steps run a small libpam program (Python ``ctypes``) as root in the VM.
It starts a PAM transaction for a shipped service such as ``gdm-password``
or ``sshd`` and prints what each phase returned and what state the account's
home was in, for the shared ``SSH command output contains`` steps to check.
Linux-PAM's return codes: 0 success, 7 authentication failure, 13 account
expired (what a locked homed account gets).

The password travels the way homed_steps.py sends homectl passwords: on
the SSH connection's standard input, read by a root shell into ``PAMPW`` with the
``read`` builtin, so it is never part of a command line. The program answers
at most two password prompts in a phase and refuses pam_systemd_home's
"Sorry, try again" re-prompt, so a wrong password can never loop. Every call
is bounded: ``timeout 120`` in the VM, 180 s on the runner, 20 s for each
state query, 15 s for the home to settle.

Each PAM run waits until 2 s have passed since the previous one in the same
scenario. With the account's own rate limit raised at creation
(``--rate-limit-burst=1000 --rate-limit-interval=60s``), homed's limiter
cannot answer in place of a password check. A probe of ``dakota:testing``
showed both together keep every answer a real check.
"""

import base64
import re
import shlex
from time import monotonic, sleep

from behave import step

from tests.common.features.steps.homed_steps import (
    check_test_user_name,
    run_homectl,
    run_ssh_with_stdin,
)
from tests.shared.ssh_steps import run_ssh

_SERVICE_RE = re.compile(r"[a-z0-9][a-z0-9-]*")
_MODES = ("login", "session")
_PAM_TIMEOUT_S = 120  # inside the VM
_SSH_TIMEOUT_S = 180  # on the runner: longer, so the limit inside the VM fires first
_SPACING_S = 2.0

# The program run in the VM. It only runs when executed as __main__ (python3 -c
# does that); the unit tests load it under another name to test its helpers.
PAM_PROGRAM = r'''
import ctypes, ctypes.util, json, os, subprocess, sys, time

PAM_SUCCESS, PAM_BUF_ERR, PAM_CONV_ERR = 0, 5, 19
PROMPT_ECHO_OFF, PROMPT_ECHO_ON, ERROR_MSG, TEXT_INFO = 1, 2, 3, 4
PAM_ESTABLISH_CRED, PAM_DELETE_CRED = 0x2, 0x4
MAX_ANSWERS = 2
END_STATES = ("inactive", "absent", "")


def answer_prompt(style, text, answered):
    """True to answer a prompt with the password, False to refuse it."""
    if style != PROMPT_ECHO_OFF:
        return False
    if "try again" in text.lower():
        return False
    return answered < MAX_ANSWERS


def home_line(label, state, mount):
    return "home after %s: %s, %s" % (label, state or "absent", "mounted" if mount else "not mounted")


def sh(argv):
    return subprocess.run(["timeout", "20", *argv], capture_output=True, text=True, stdin=subprocess.DEVNULL)


def home_state(user):
    r = sh(["busctl", "--json=short", "call", "org.freedesktop.home1", "/org/freedesktop/home1",
            "org.freedesktop.home1.Manager", "GetHomeByName", "s", user])
    if r.returncode != 0 and "No home for user" in r.stdout + r.stderr:
        return ""
    try:
        return json.loads(r.stdout)["data"][1]
    except (ValueError, KeyError, IndexError, TypeError):
        return "unknown(rc=%d)" % r.returncode


def mounted(user):
    r = sh(["findmnt", "-n", "-o", "TARGET", "--mountpoint", "/home/" + user])
    return bool(r.stdout.strip())


def observe(user, label, settle=False):
    state = home_state(user)
    if settle:
        t0 = time.monotonic()
        while state not in END_STATES and time.monotonic() - t0 < 15:
            time.sleep(0.2)
            state = home_state(user)
    print(home_line(label, state, mounted(user)), flush=True)


def main():
    service, user, mode = sys.argv[1:4]
    password = os.environ.pop("PAMPW", "")
    libc = ctypes.CDLL(ctypes.util.find_library("c") or "libc.so.6")
    libc.calloc.restype, libc.calloc.argtypes = ctypes.c_void_p, [ctypes.c_size_t, ctypes.c_size_t]
    libc.strdup.restype, libc.strdup.argtypes = ctypes.c_void_p, [ctypes.c_char_p]
    libc.free.restype, libc.free.argtypes = None, [ctypes.c_void_p]
    pam = ctypes.CDLL(ctypes.util.find_library("pam") or "libpam.so.0")

    class Message(ctypes.Structure):
        _fields_ = [("msg_style", ctypes.c_int), ("msg", ctypes.c_char_p)]

    class Response(ctypes.Structure):
        _fields_ = [("resp", ctypes.c_void_p), ("resp_retcode", ctypes.c_int)]

    conv_type = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.c_int, ctypes.POINTER(ctypes.POINTER(Message)),
                                 ctypes.POINTER(ctypes.POINTER(Response)), ctypes.c_void_p)

    class Conversation(ctypes.Structure):
        _fields_ = [("conv", conv_type), ("appdata_ptr", ctypes.c_void_p)]

    pam.pam_start.restype = ctypes.c_int
    pam.pam_start.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.POINTER(Conversation),
                              ctypes.POINTER(ctypes.c_void_p)]
    for fn in ("pam_authenticate", "pam_acct_mgmt", "pam_setcred", "pam_open_session",
               "pam_close_session", "pam_end"):
        getattr(pam, fn).restype = ctypes.c_int
        getattr(pam, fn).argtypes = [ctypes.c_void_p, ctypes.c_int]
    pam.pam_getenv.restype, pam.pam_getenv.argtypes = ctypes.c_char_p, [ctypes.c_void_p, ctypes.c_char_p]
    answered = [0]

    def converse(count, messages, responses, _appdata):
        block = libc.calloc(count, ctypes.sizeof(Response))
        if not block:
            return PAM_BUF_ERR
        replies = ctypes.cast(block, ctypes.POINTER(Response))
        for i in range(count):
            m = messages[i].contents
            text = m.msg.decode("utf-8", "replace") if m.msg else ""
            if m.msg_style in (ERROR_MSG, TEXT_INFO):
                print("message: %s" % text, flush=True)
                continue
            if not answer_prompt(m.msg_style, text, answered[0]):
                for j in range(i):
                    if replies[j].resp:
                        libc.free(replies[j].resp)
                libc.free(block)
                return PAM_CONV_ERR
            answered[0] += 1
            replies[i].resp = libc.strdup(password.encode())
        responses[0] = replies
        return PAM_SUCCESS

    callback = conv_type(converse)
    conversation = Conversation(callback, None)
    handle = ctypes.c_void_p()
    results = []

    def call(name, fn, flags=0):
        answered[0] = 0
        rc = fn(handle, flags)
        results.append("%s=%d" % (name, rc))
        return rc

    rc = pam.pam_start(service.encode(), user.encode(), ctypes.byref(conversation), ctypes.byref(handle))
    if rc != PAM_SUCCESS:
        print("result: pam_start=%d" % rc, flush=True)
        return
    last = call("authenticate", pam.pam_authenticate)
    observe(user, "authenticate")
    if last == PAM_SUCCESS:
        last = call("acct_mgmt", pam.pam_acct_mgmt)
    if mode == "session" and last == PAM_SUCCESS:
        call("setcred", pam.pam_setcred, PAM_ESTABLISH_CRED)
        last = call("open_session", pam.pam_open_session)
        value = pam.pam_getenv(handle, b"SYSTEMD_HOME")
        print("SYSTEMD_HOME=%s" % (value.decode("utf-8", "replace") if value else "(unset)"), flush=True)
        observe(user, "open_session")
        if last == PAM_SUCCESS:
            last = call("close_session", pam.pam_close_session)
            observe(user, "close_session", settle=True)
        call("delete_cred", pam.pam_setcred, PAM_DELETE_CRED)
    pam.pam_end(handle, last)
    observe(user, "pam_end", settle=True)
    print("result: " + " ".join(results), flush=True)


if __name__ == "__main__":
    main()
'''


def pam_command(service: str, name: str, mode: str) -> str:
    """Return the remote command that runs PAM_PROGRAM as root for SERVICE, NAME and MODE.

    The root shell reads the password from standard input into ``PAMPW``; the
    command line holds only the program, the service, the account and the mode.
    """
    if not _SERVICE_RE.fullmatch(service):
        raise AssertionError(f"refusing PAM service {service!r}: expected a plain service name")
    if mode not in _MODES:
        raise AssertionError(f"PAM mode {mode!r} is not one of {_MODES}")
    encoded = base64.b64encode(PAM_PROGRAM.encode("utf-8")).decode("ascii")
    one_liner = f"import base64; exec(base64.b64decode({encoded!r}))"
    script = (
        f'IFS= read -r PAMPW && export PAMPW && exec timeout {_PAM_TIMEOUT_S} '
        'python3 -c "$1" "$2" "$3" "$4" </dev/null 2>&1'
    )
    args = " ".join(shlex.quote(arg) for arg in (one_liner, service, name, mode))
    return f"sudo -n bash -c {shlex.quote(script)} pam {args}"


def _wait_for_spacing(context) -> None:
    last = getattr(context, "homed_pam_last_run", None)
    if last is not None:
        remaining = _SPACING_S - (monotonic() - last)
        if remaining > 0:
            sleep(remaining)


def run_pam(context, service: str, name: str, password: str, mode: str) -> str:
    """Run one PAM transaction in the VM; leave its output in context.command_stdout."""
    check_test_user_name(context, name)
    if not password or "\n" in password:
        raise AssertionError("a test password must be one non-empty line")
    cmd = pam_command(service, name, mode)
    _wait_for_spacing(context)
    try:
        out, rc = run_ssh_with_stdin(context, cmd, f"{password}\n", timeout=_SSH_TIMEOUT_S)
    finally:
        context.homed_pam_last_run = monotonic()
    if rc != 0 or not any(line.startswith("result: ") for line in out.splitlines()):
        stderr = getattr(context.last_ssh_result, "stderr", "") if context.last_ssh_result else ""
        raise AssertionError(f"the PAM program did not finish (rc={rc}; 124 = timed out):\n{out}\n{stderr}")
    return out


def unlock_if_locked(context, name: str, password: str) -> None:
    """Clean-up: unlock NAME's record if it exists and is still locked."""
    check_test_user_name(context, name)
    out, rc = run_ssh(
        context,
        f"sudo -n timeout 60 homectl inspect --json=short {shlex.quote(name)} </dev/null 2>/dev/null | jq -r .locked",
        timeout=90,
    )
    if rc == 0 and out.strip() == "true":
        run_homectl(context, "update", name, ["--locked=no"], [("PASSWORD", password)])


@step('PAM service "{service}" logs in systemd-homed test user "{name}" with password "{password}"')
def pam_service_logs_in(context, service: str, name: str, password: str) -> None:
    run_pam(context, service, name, password, "login")


@step('PAM service "{service}" opens and closes a session for systemd-homed test user "{name}" with password "{password}"')
def pam_service_opens_and_closes_session(context, service: str, name: str, password: str) -> None:
    run_pam(context, service, name, password, "session")


@step('systemd-homed test user "{name}" is locked with password "{password}" and unlocked again when the scenario ends')
def homed_test_user_locked(context, name: str, password: str) -> None:
    check_test_user_name(context, name)
    # Behave runs clean-ups last-in, first-out, so this unlock runs before the
    # Background step's removal of the account.
    context.add_cleanup(unlock_if_locked, context, name, password)
    run_homectl(context, "update", name, ["--locked=yes"], [("PASSWORD", password)])

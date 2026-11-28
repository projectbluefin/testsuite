"""Throwaway systemd-homed probe (spike/homed-dryrun, never merged).

Runs only on Dakota (``@dakota_only``), in the last feature file of the
common suite. It answers with real output the questions the homed drafts
HM-01 to HM-06 took from source only: encrypted (LUKS) homes (HM-02), the
login stacks driven through libpam (HM-04), and the facts the directory
drafts assume (HM-01, HM-03, HM-05, HM-06).

It changes the throwaway VM: it creates and removes accounts named
``hmprobe-*``, loads ``dm_crypt``, restarts systemd-homed once and adds two
PAM service files ``/etc/pam.d/hmprobe-*``. A final clean-up removes every
``hmprobe-*`` home, traditional account, group and PAM file, then reports
what ``homectl list`` shows. It never writes to ``bluefin-test``.

Every command is echoed as ``$ cmd``, followed by its output and
``[exit N] [seconds]``. A failing command is recorded and never stops the
rest; the step itself never raises, so the scenario passes whenever it ran.
Every homectl call runs under ``timeout``. The whole record is written to
``homed-probe2.txt`` in the results directory and printed to the job log
between ``===== BEGIN homed-probe2.txt =====`` and
``===== END homed-probe2.txt =====``.

Passwords are random per run and never printed. Calls that need one use
homed_steps.py's own ``homectl_command`` and ``run_ssh_with_stdin``, read
from its source and executed here (importing that module again would
register its steps a second time): the password travels on the SSH
connection's standard input and a root shell reads it with ``read``.
"""

import ast
import base64
import json
import os
import re
import secrets
import shlex
import subprocess
import time
import traceback

from behave import step

from tests.shared.results_dir import resolve_results_dir
from tests.shared.ssh_config import ssh_argv
from tests.shared.ssh_steps import _is_local_target, run_ssh

_OUTPUT_NAME = "homed-probe2.txt"
_PROBE_BUDGET_S = 25 * 60  # sections after this are skipped; clean-up always runs
_NAME_RE = re.compile(r"hmprobe-[a-z0-9][a-z0-9-]*")
_WRONG = "not-the-password"
_HOME1 = "org.freedesktop.home1 /org/freedesktop/home1 org.freedesktop.home1.Manager"
_STOCK_PAM_SERVICES = ("gdm-password", "sshd", "system-auth", "password-auth")
_PROBE_PAM_FILES = {
    # Only pam_unix: does root's pam_unix accept a homed password through
    # nss-systemd's shadow entry?
    "hmprobe-unix": "auth required pam_unix.so\naccount required pam_unix.so\n",
    # Only pam_systemd_home: what does homed's own module answer?
    "hmprobe-homed": "auth required pam_systemd_home.so\naccount required pam_systemd_home.so\n",
}

# HM-04's libpam program (homed.md, HM-04 "Step module homed_pam_steps.py"),
# with three probe-only changes: the password comes from $PAMPW (set by a
# root shell that read it from standard input) instead of argv, every
# conversation message and pam_strerror() text is printed, and a second
# handle runs the account phase alone.
_PAM_PROGRAM = r'''
import ctypes, ctypes.util, os, sys
service, user = sys.argv[1:3]
password = os.environ.pop("PAMPW", "")
PAM_SUCCESS, PAM_BUF_ERR, PAM_CONV_ERR, PAM_PROMPT_ECHO_OFF = 0, 5, 19, 1
STYLES = {1: "prompt_echo_off", 2: "prompt_echo_on", 3: "error_msg", 4: "text_info"}
print("find_library(pam)=%s find_library(c)=%s" % (ctypes.util.find_library("pam"), ctypes.util.find_library("c")))
libc = ctypes.CDLL(ctypes.util.find_library("c") or "libc.so.6")
libc.calloc.restype, libc.calloc.argtypes = ctypes.c_void_p, [ctypes.c_size_t, ctypes.c_size_t]
libc.strdup.restype, libc.strdup.argtypes = ctypes.c_void_p, [ctypes.c_char_p]
pam = ctypes.CDLL(ctypes.util.find_library("pam") or "libpam.so.0")
class Message(ctypes.Structure):
    _fields_ = [("msg_style", ctypes.c_int), ("msg", ctypes.c_char_p)]
class Response(ctypes.Structure):
    _fields_ = [("resp", ctypes.c_void_p), ("resp_retcode", ctypes.c_int)]
CONV = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.c_int, ctypes.POINTER(ctypes.POINTER(Message)),
                        ctypes.POINTER(ctypes.POINTER(Response)), ctypes.c_void_p)
class Conversation(ctypes.Structure):
    _fields_ = [("conv", CONV), ("appdata_ptr", ctypes.c_void_p)]
pam.pam_start.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.POINTER(Conversation), ctypes.POINTER(ctypes.c_void_p)]
for name in ("pam_authenticate", "pam_acct_mgmt", "pam_end"):
    getattr(pam, name).argtypes = [ctypes.c_void_p, ctypes.c_int]
pam.pam_strerror.restype, pam.pam_strerror.argtypes = ctypes.c_char_p, [ctypes.c_void_p, ctypes.c_int]
log = []
def make_conv(state):
    def converse(count, messages, responses, _appdata):
        block = libc.calloc(count, ctypes.sizeof(Response))
        if not block:
            return PAM_BUF_ERR
        replies = ctypes.cast(block, ctypes.POINTER(Response))
        for i in range(count):
            m = messages[i].contents
            text = m.msg.decode("utf-8", "replace") if m.msg else ""
            log.append("%s: %s" % (STYLES.get(m.msg_style, m.msg_style), text))
            if m.msg_style == PAM_PROMPT_ECHO_OFF:
                if state["answered"]:
                    log.append("(second password prompt: answered PAM_CONV_ERR, as HM-04 designs)")
                    return PAM_CONV_ERR
                state["answered"] = True
                replies[i].resp = libc.strdup(password.encode())
        responses[0] = replies
        return PAM_SUCCESS
    return CONV(converse)
def start():
    callback = make_conv({"answered": False})
    conversation = Conversation(callback, None)
    handle = ctypes.c_void_p()
    rc = pam.pam_start(service.encode(), user.encode(), ctypes.byref(conversation), ctypes.byref(handle))
    return rc, handle, (callback, conversation)
def text(handle, rc):
    s = pam.pam_strerror(handle, rc)
    return s.decode("utf-8", "replace") if s else ""
rc, handle, keep = start()
if rc != PAM_SUCCESS:
    print("start=%d" % rc)
    sys.exit(0)
auth = pam.pam_authenticate(handle, 0)
auth_msg = text(handle, auth)
acct = pam.pam_acct_mgmt(handle, 0) if auth == PAM_SUCCESS else -1
acct_msg = text(handle, acct) if auth == PAM_SUCCESS else "(not run: authentication failed)"
pam.pam_end(handle, acct if auth == PAM_SUCCESS else auth)
print("auth=%d acct=%d" % (auth, acct))
print("auth_msg=%s" % auth_msg)
print("acct_msg=%s" % acct_msg)
for line in log:
    print("conv " + line)
del log[:]
rc, handle, keep = start()
if rc != PAM_SUCCESS:
    print("acct_only start=%d" % rc)
    sys.exit(0)
only = pam.pam_acct_mgmt(handle, 0)
print("acct_only=%d acct_only_msg=%s" % (only, text(handle, only)))
pam.pam_end(handle, only)
for line in log:
    print("conv(acct_only) " + line)
'''


# --- HM-01's transport ------------------------------------------------------

_HM01_FUNCTIONS = ("homectl_command", "run_ssh_with_stdin")
_HM01_CONSTANTS = ("_HOMECTL_TIMEOUT_S", "_SSH_TIMEOUT_S", "_SECRET_VARIABLES")


def _homed_steps_path(context) -> str:
    candidates = []
    try:
        candidates.append(os.path.join(os.path.dirname(os.path.abspath(__file__)), "homed_steps.py"))
    except NameError:
        pass
    feature_file = getattr(getattr(context, "feature", None), "filename", "") or ""
    if feature_file:
        candidates.append(os.path.join(os.path.dirname(os.path.abspath(feature_file)), "steps", "homed_steps.py"))
    for path in candidates:
        if os.path.isfile(path):
            return path
    raise FileNotFoundError(f"homed_steps.py not found; looked in {candidates}")


def load_hm01_transport(context):
    """Return (namespace, path): HM-01's two transport functions, run from its source.

    Only the named functions and constants are executed, so none of
    homed_steps.py's ``@step`` decorators runs a second time.
    """
    path = _homed_steps_path(context)
    with open(path, encoding="utf-8") as fh:
        source = fh.read()
    pieces = []
    for node in ast.parse(source).body:
        if isinstance(node, ast.FunctionDef) and node.name in _HM01_FUNCTIONS:
            pieces.append(ast.get_source_segment(source, node))
        elif isinstance(node, ast.Assign) and any(
            isinstance(t, ast.Name) and t.id in _HM01_CONSTANTS for t in node.targets
        ):
            pieces.append(ast.get_source_segment(source, node))
    namespace = {
        "shlex": shlex,
        "subprocess": subprocess,
        "ssh_argv": ssh_argv,
        "_is_local_target": _is_local_target,
    }
    exec(compile("\n\n".join(pieces), path, "exec"), namespace)  # noqa: S102
    missing = [n for n in _HM01_FUNCTIONS if n not in namespace]
    if missing:
        raise RuntimeError(f"homed_steps.py has no {missing}")
    return namespace, path


# --- the probe --------------------------------------------------------------

def output_dirs(context) -> list:
    """Every directory homed-probe2.txt is written to.

    resolve_results_dir() is the suite contract, but the common suite runs
    behave on the runner with ``--outfile results/results.json`` and no
    TESTSUITE_RESULTS_DIR, so that contract gives /tmp/results, which the
    workflow never uploads. The directory of the JSON outfile is the one
    that becomes the ``e2e-results-...-common`` artifact.
    """
    dirs = []
    try:
        dirs.append(resolve_results_dir(context))
    except Exception:  # noqa: BLE001
        pass
    config = getattr(context, "config", None)
    for path in getattr(config, "outfiles", None) or []:
        if isinstance(path, str) and path.endswith(".json"):
            dirs.append(os.path.dirname(os.path.abspath(path)))
    if os.path.isdir("results"):
        dirs.append(os.path.abspath("results"))
    unique = []
    for d in dirs:
        if d and d not in unique:
            unique.append(d)
    return unique


def new_password() -> str:
    return "Hp-" + secrets.token_urlsafe(12)


class HomedProbe:
    def __init__(self, context):
        self.context = context
        self.lines = []
        self.started = time.monotonic()
        self.deadline = self.started + _PROBE_BUDGET_S
        self.passwords = {}  # account -> its current password (never printed)
        self.dirs = output_dirs(context)
        self.transport = None

    # -- recording --

    def out(self, text: str = "") -> None:
        self.lines.append(text)

    def redact(self, text: str) -> str:
        for name, value in self.passwords.items():
            if value:
                text = text.replace(value, f"<password of {name}>")
        return text

    def section(self, name: str) -> None:
        self.out("")
        self.out(f"=== {name}")
        print(f"homed-probe2: {name} (t+{time.monotonic() - self.started:.0f}s)", flush=True)
        self.save()

    def note(self, text: str) -> None:
        self.out(f"# {text}")

    def text(self) -> str:
        return "\n".join(self.lines) + "\n"

    def save(self) -> list:
        written = []
        for d in self.dirs:
            try:
                os.makedirs(d, exist_ok=True)
                path = os.path.join(d, _OUTPUT_NAME)
                with open(path, "w", encoding="utf-8") as fh:
                    fh.write(self.text())
                written.append(path)
            except OSError:
                pass
        return written

    # -- running --

    def run(self, cmd: str, timeout: int = 90, stdin=None, stdin_note: str = "", cleanup: bool = False,
            show: str = ""):
        """Run ``cmd`` in the VM and record it (as ``show`` if given). Never raises. Returns (stdout, rc)."""
        self.out(f"$ {self.redact(show or cmd)}")
        if stdin is not None:
            self.out(f"  (standard input: {stdin_note})")
        if not cleanup and time.monotonic() > self.deadline:
            self.out("[skipped: the probe's time budget is used up]")
            return "", None
        started = time.monotonic()
        out, rc, err = "", None, ""
        try:
            if stdin is None:
                out, rc = run_ssh(self.context, cmd, timeout=timeout)
            else:
                out, rc = self.transport["run_ssh_with_stdin"](self.context, cmd, stdin, timeout=timeout)
            result = getattr(self.context, "last_ssh_result", None)
            err = ((getattr(result, "stderr", "") or "") if result is not None else "").strip()
        except subprocess.TimeoutExpired:
            err = f"runner-side timeout after {timeout}s"
        except Exception as exc:  # noqa: BLE001
            err = f"probe error: {type(exc).__name__}: {exc}"
        if out:
            self.out(self.redact(out))
        if err:
            self.out("\n".join(f"[stderr] {line}" for line in self.redact(err).splitlines()))
        self.out(f"[exit {rc}] [{time.monotonic() - started:.2f}s]")
        return out or "", rc

    def homectl(self, verb: str, name: str, *options: str, timeout: int = 60, cleanup: bool = False):
        """homectl without a password, as root, bounded by ``timeout``."""
        args = " ".join(shlex.quote(a) for a in (verb, name, *options))
        return self.run(f"sudo -n timeout {timeout} homectl {args} </dev/null 2>&1",
                        timeout=timeout + 30, cleanup=cleanup)

    def homectl_pw(self, verb: str, name: str, options=(), pairs=(), cleanup: bool = False):
        """homectl with passwords, built and sent exactly as homed_steps.py does.

        ``pairs`` is a list of (variable, account whose password, value).
        """
        cmd = self.transport["homectl_command"](verb, name, list(options), [v for v, _, _ in pairs])
        stdin = "".join(f"{value}\n" for _, _, value in pairs)
        note = ", ".join(f"{v}=<password of {who}>" for v, who, _ in pairs)
        return self.run(cmd, timeout=self.transport.get("_SSH_TIMEOUT_S", 300), stdin=stdin,
                        stdin_note=note, cleanup=cleanup)

    def root_shell_pw(self, script: str, args, password: str, note: str, timeout: int = 90):
        """``sudo -n bash -c SCRIPT`` with ``$PW`` read from standard input first."""
        full = f"IFS= read -r PW && export PW && {script}"
        cmd = "sudo -n bash -c " + shlex.quote(full) + " probe " + " ".join(shlex.quote(a) for a in args)
        return self.run(cmd, timeout=timeout, stdin=f"{password}\n", stdin_note=f"PW=<{note}>")

    def state(self, name: str, cleanup: bool = False) -> str:
        out, rc = self.run(
            f"sudo -n busctl --json=short call {_HOME1} GetHomeByName s {shlex.quote(name)} 2>&1",
            timeout=30, cleanup=cleanup,
        )
        if rc == 0:
            try:
                return json.loads(out)["data"][1]
            except (ValueError, KeyError, IndexError, TypeError):
                return "?unreadable"
        if "No home for user" in out:
            return ""
        return f"?rc={rc}"

    def wait_settled(self, name: str, cleanup: bool = False) -> str:
        settled = {"", "unfixated", "absent", "inactive", "dirty", "active", "lingering", "locked"}
        end = time.monotonic() + 60
        state = self.state(name, cleanup=cleanup)
        while state not in settled and not state.startswith("?") and time.monotonic() < end:
            time.sleep(1)
            state = self.state(name, cleanup=cleanup)
        return state

    def create(self, name: str, *options: str) -> int:
        self.passwords[name] = new_password()
        _, rc = self.homectl_pw(
            "create", name, [*options, "--enforce-password-policy=no"],
            [("NEWPASSWORD", name, self.passwords[name])],
        )
        return rc

    def with_password(self, verb: str, name: str, *options: str):
        return self.homectl_pw(verb, name, list(options), [("PASSWORD", name, self.passwords.get(name, ""))])

    def authenticate_bus(self, name: str, secret_json: str, timeout: int = 120):
        """AuthenticateHome with a (wrong) password that may appear on a command line."""
        return self.run(
            f"sudo -n busctl --timeout={timeout} call {_HOME1} AuthenticateHome ss {shlex.quote(name)} "
            f"{shlex.quote(secret_json)} 2>&1",
            timeout=timeout + 30,
        )

    # -- sections --

    def run_all(self) -> None:
        for section in (
            self.header,
            self.directory_facts,
            self.admin_facts,
            self.service_facts,
            self.login_stacks,
            self.encrypted_homes,
        ):
            try:
                section()
            except Exception:  # noqa: BLE001
                self.out("[probe error in this section]")
                self.out(traceback.format_exc())
        try:
            self.cleanup()
        except Exception:  # noqa: BLE001
            self.out("[probe error in clean-up]")
            self.out(traceback.format_exc())

    def header(self) -> None:
        image = os.environ.get("BASE_IMAGE") or os.environ.get("IMAGE") or "unknown"
        self.out(f"# homed-probe2 image={image} composed_image={os.environ.get('IMAGE', '')}")
        self.out(f"# homed-probe2 written to: {', '.join(os.path.join(d, _OUTPUT_NAME) for d in self.dirs)}")
        self.out(f"# homed-probe2 time budget {_PROBE_BUDGET_S}s; every command: '$ cmd', output, '[exit N] [seconds]'")
        try:
            self.transport, path = load_hm01_transport(self.context)
            self.note(f"HM-01 transport: homectl_command and run_ssh_with_stdin executed from {path}")
        except Exception as exc:  # noqa: BLE001
            self.note(f"HM-01 transport could not be loaded ({type(exc).__name__}: {exc}); password steps will fail")
            self.transport = {
                "homectl_command": lambda *a, **k: "false",
                "run_ssh_with_stdin": lambda context, cmd, stdin, timeout=60: run_ssh(context, cmd, timeout=timeout),
            }
        self.section("environment")
        for cmd in (
            "date -u; uname -r; cat /proc/cmdline",
            "id; sudo -n true && echo sudo-ok",
            "homectl --version | head -1",
            "systemctl show -p MainPID -p Type -p BusName -p NRestarts -p ActiveState systemd-homed.service",
            "sudo -n timeout 30 homectl list --no-pager 2>&1",
            "sudo -n ls -la /var/lib/systemd/home /etc/systemd/home 2>&1",
            "findmnt -T /home; findmnt -T /var/home; ls -ld /home /var/home",
            "free -m; nproc; df -hT /var",
            f"sudo -n busctl --json=short call {_HOME1} ListHomes 2>&1",
            f"sudo -n busctl --json=short call {_HOME1} ListHomes | jq -r .type",
            "command -v busctl jq homectl userdbctl cryptsetup dmsetup losetup mkfs.btrfs mkfs.ext4 useradd userdel groupdel faillock pamtester python3 2>&1",
        ):
            self.run(cmd)

    def directory_facts(self) -> None:
        self.section("c. HM-01/HM-06 facts: a directory account (hmprobe-dir)")
        self.note("HM-01 creates with --storage=directory; this is also the answer to 'what does --storage=directory do here'")
        name = "hmprobe-dir"
        self.create(name, "--storage=directory", "--real-name=Homed Probe Directory", "--shell=/bin/bash")
        self.state(name)
        self.homectl("inspect", name)
        self.run(f"sudo -n timeout 60 homectl inspect --json=short {name} | jq -c '{{userName, realName, storage, imagePath, homeDirectory, shell, uid, gid, memberOf, disposition}}'")
        self.run(f"sudo -n timeout 60 homectl inspect --json=short {name} | jq -c '.status // {{}} | to_entries | map(.value | del(.goodAuthenticationCounter, .badAuthenticationCounter))'")
        self.run(f"sudo -n timeout 60 homectl inspect {name} | sed -n 's/^ *Storage: //p'")
        self.run(f"sudo -n timeout 60 homectl inspect --json=short {name} | jq -r .realName")
        self.run(f"sudo -n busctl --json=short call {_HOME1} GetHomeByName s {name} 2>&1")
        self.run(f"sudo -n busctl --json=short call {_HOME1} ListHomes | jq -r .type")
        self.run(f"sudo -n busctl --json=short call {_HOME1} ListHomes 2>&1")
        self.run(f"getent passwd {name}; echo rc=$?")
        self.run(f"getent passwd {name} | cut -d: -f1,6,7")
        self.nss_and_record(name, "inactive, right after creation")
        self.run(f"uid=$(getent passwd {name} | cut -d: -f3); echo uid=$uid; test \"$uid\" -ge 60001 && test \"$uid\" -le 60513 && echo in-homed-range")
        self.note("where the data, the record and the signing key live (HM-06)")
        self.run(f"sudo -n ls -la /home/{name}.homedir /var/home/{name}.homedir 2>&1 | head -20")
        self.run(f"sudo -n stat -c '%n %d:%i %U:%G %a' /home/{name}.homedir /var/home/{name}.homedir 2>&1")
        self.run(f"findmnt -n -o TARGET,SOURCE -T /var/home/{name}.homedir; findmnt -n -o TARGET,SOURCE -T /home/{name}.homedir")
        self.run("sudo -n ls -la /var/lib/systemd/home /etc/systemd/home 2>&1")
        self.run(f"sudo -n jq -c 'keys' /var/lib/systemd/home/{name}.identity 2>&1")
        self.run("sudo -n wc -c /var/lib/systemd/home/local.public /var/lib/systemd/home/local.private 2>&1")
        self.run(f"userdbctl user {name} --no-pager 2>&1")
        self.run(f"userdbctl user {name} | sed -n 's/^ *Service: //p'")
        self.run(f"getent -s files passwd {name}; echo rc=$?")
        self.run(f"getent -s systemd passwd {name}; echo rc=$?")
        self.run(f"sudo -n grep -qs '^{name}:' /etc/passwd /etc/shadow /etc/group; echo rc=$?")
        self.note("activation, the mount it makes, and data kept across deactivation (HM-01 scenarios 5, 6)")
        self.with_password("activate", name)
        self.state(name)
        self.nss_and_record(name, "active")
        self.run(f"findmnt -n -o TARGET,SOURCE,FSTYPE,OPTIONS --mountpoint /home/{name}; echo rc=$?")
        self.run(f"printf hmprobe-dir-marker | sudo -n tee /home/{name}/hmprobe-note.txt >/dev/null && sudo -n timeout 60 homectl deactivate {name} </dev/null 2>&1; echo rc=$?")
        self.state(name)
        self.run(f"findmnt -n --mountpoint /home/{name}; echo rc=$?")
        self.with_password("activate", name)
        self.run(f"sudo -n cat /home/{name}/hmprobe-note.txt; echo; echo rc=$?")
        self.homectl("deactivate", name)
        self.wait_settled(name)
        self.note("root 'homectl update' on an inactive home: with $PASSWORD (HM-01's step) and with none")
        self.homectl_pw("update", name, ["--real-name=Homed Probe Renamed"], [("PASSWORD", name, self.passwords[name])])
        self.run(f"getent passwd {name} | cut -d: -f5")
        self.state(name)
        self.homectl("update", name, "--real-name=Homed Probe No Password", timeout=30)
        self.run(f"getent passwd {name} | cut -d: -f5")
        self.note("root 'homectl passwd' on an inactive home with $PASSWORD and $NEWPASSWORD (HM-01 scenario 7)")
        old = self.passwords[name]
        new = new_password()
        self.passwords[f"{name} (old)"] = old
        _, rc = self.homectl_pw("passwd", name, [], [("PASSWORD", name, old), ("NEWPASSWORD", f"{name} (new)", new)])
        if rc == 0:
            self.passwords[name] = new
        else:
            self.passwords[f"{name} (new)"] = new
        self.with_password("authenticate", name)
        self.note("AuthenticateHome: which JSON shape carries the password? (HM-01 deviation)")
        self.root_shell_pw(
            'exec busctl call ' + _HOME1 + ' AuthenticateHome ss "$1" "{\\"password\\":[\\"$PW\\"]}" 2>&1',
            [name], self.passwords[name], f"current password of {name}",
        )
        self.root_shell_pw(
            'exec busctl call ' + _HOME1 + ' AuthenticateHome ss "$1" "{\\"secret\\":{\\"password\\":[\\"$PW\\"]}}" 2>&1',
            [name], self.passwords[name], f"current password of {name}",
        )
        self.root_shell_pw(
            'exec busctl call ' + _HOME1 + ' AuthenticateHome ss "$1" "{\\"password\\":[\\"$PW\\"]}" 2>&1',
            [name], old, f"old password of {name}",
        )
        self.authenticate_bus(name, '{"password":["' + _WRONG + '"]}')
        self.authenticate_bus(name, '{"secret":{"password":["' + _WRONG + '"]}}')
        self.note("a wrong password given to homectl itself: does it hang (exit 124) as HM-01 assumes?")
        self.run(
            "sudo -n bash -c " + shlex.quote(
                'IFS= read -r PASSWORD && export PASSWORD && exec timeout 20 homectl "$@" </dev/null 2>&1'
            ) + f" homectl authenticate {name}",
            timeout=60, stdin=f"{_WRONG}\n", stdin_note=f"PASSWORD={_WRONG}",
        )
        self.wait_settled(name)
        self.note("removal (HM-01 scenario 9, HM-06 scenario 4)")
        self.homectl("remove", name, timeout=120)
        self.state(name)
        self.run(f"getent passwd {name}; echo rc=$?")
        self.run(f"sudo -n test -e /home/{name}.homedir; echo rc=$?; sudo -n test -e /var/lib/systemd/home/{name}.identity; echo rc=$?")
        self.run(f"sudo -n busctl call {_HOME1} GetHomeByName s {name} 2>&1")
        self.run("sudo -n ls -la /var/lib/systemd/home 2>&1")

    def nss_and_record(self, name: str, when: str) -> None:
        """What NSS and homectl inspect say about the home and shell (the first real run
        found an inactive home resolving to '/' and the fallback shell)."""
        self.note(f"NSS and record for {name} while {when}")
        self.run(f"getent passwd {name}; echo rc=$?")
        self.run(f"sudo -n timeout 60 homectl inspect {name} 2>&1 | grep -E '^ *(State|Directory|Shell): '")
        self.run(f"sudo -n timeout 60 homectl inspect --json=short {name} | jq -c '{{homeDirectory, shell, status: (.status // {{}} | to_entries | map(.value | {{state, useFallback, fallbackShell, fallbackHomeDirectory}}))}}'")
        self.run(f"userdbctl user {name} --no-pager 2>&1 | grep -E '^ *(State|Directory|Shell): '")

    def admin_facts(self) -> None:
        self.section("c. HM-03 facts: wheel through nss-systemd, sudo-rs (hmprobe-adm, hmprobe-adm2)")
        self.run("getent -s files group wheel; getent group wheel; getent -s systemd group wheel; echo rc=$?")
        name = "hmprobe-adm"
        self.create(name, "--storage=directory")
        self.run(f"id {name}; id -nG {name}; id -u {name}; id -g {name}")
        self.run(f"getent group {name}; echo rc=$?")
        self.run(f"sudo -n sudo -l -U {name} 2>&1; echo rc=$?")
        self.note("promotion of an existing account (HM-03 scenario 6)")
        self.with_password("update", name, "--member-of=wheel")
        self.run(f"sudo -n timeout 60 homectl inspect --json=short {name} | jq -c .memberOf")
        self.run(f"id -nG {name}")
        self.run("getent -s files group wheel; getent group wheel; getent -s systemd group wheel; echo rc=$?")
        self.run(f"sudo -n sudo -l -U {name} 2>&1; echo rc=$?")
        name2 = "hmprobe-adm2"
        self.note("created as administrator (HM-03 scenarios 1-4)")
        self.create(name2, "--storage=directory", "--member-of=wheel")
        self.run(f"sudo -n timeout 60 homectl inspect --json=short {name2} | jq -r '.memberOf | join(\",\")'")
        self.run("files=$(getent -s files group wheel | cut -d: -f4); merged=$(getent group wheel | cut -d: -f4); echo \"files=$files merged=$merged\"")
        self.run(f"id -nG {name2}; sudo -n sudo -l -U {name2} 2>&1; echo rc=$?")
        self.run("id bluefin-test")

    def service_facts(self) -> None:
        self.section("c. HM-05 facts: restart, refused passwords, a name a traditional account uses")
        name = "hmprobe-adm"
        self.run("systemctl cat systemd-homed.service 2>&1 | grep -E '^(Type|BusName|Alias|Restart)='; systemctl show -p Type --value systemd-homed.service")
        self.run("ls -l /usr/share/dbus-1/system-services/org.freedesktop.home1.service 2>&1; cat /usr/share/dbus-1/system-services/org.freedesktop.home1.service 2>&1")
        self.run("before=$(systemctl show -p MainPID --value systemd-homed.service); sudo -n systemctl restart systemd-homed.service; rc=$?; after=$(systemctl show -p MainPID --value systemd-homed.service); echo \"before=$before after=$after restart_rc=$rc\"; systemctl is-active systemd-homed.service")
        self.state(name)
        self.with_password("authenticate", name)
        self.run("pid=$(systemctl show -p MainPID --value systemd-homed.service); for n in 1 2 3; do sudo -n busctl call " + _HOME1 + " AuthenticateHome ss " + name + " '{\"password\":[\"wrong-'$n'\"]}' 2>&1; echo \"try $n rc=$?\"; done; echo \"pid_before=$pid pid_after=$(systemctl show -p MainPID --value systemd-homed.service)\"")
        self.with_password("authenticate", name)
        self.note("useradd -M / userdel symmetry on Dakota, and homed's refusal of a used name")
        self.run("cat /etc/default/useradd 2>&1; grep -E '^(USERGROUPS_ENAB|UID_MIN|UID_MAX|GID_MIN|CREATE_HOME|USERDEL_CMD)' /etc/login.defs 2>&1")
        trad = "hmprobe-trad"
        self.run(f"sudo -n useradd -M -s /usr/bin/nologin {trad} 2>&1; echo rc=$?")
        self.run(f"getent passwd {trad}; getent group {trad}; echo group_rc=$?; id {trad}")
        self.run(
            "sudo -n bash -c " + shlex.quote(
                "NEWPASSWORD=$(head -c 18 /dev/urandom | base64) && export NEWPASSWORD && "
                f"exec timeout 60 homectl create {trad} --storage=directory --enforce-password-policy=no </dev/null 2>&1"
            ) + "; echo rc=$?",
            timeout=90,
        )
        self.run(f"sudo -n userdel {trad} 2>&1; echo rc=$?")
        self.run(f"getent passwd {trad}; echo passwd_rc=$?; getent group {trad}; echo group_rc=$?; sudo -n grep -c '^{trad}:' /etc/passwd /etc/shadow /etc/group /etc/gshadow 2>&1")
        trad2 = "hmprobe-trad2"
        self.note("HM-05 scenario 3's own command, with the name changed to hmprobe-trad2")
        self.run(
            f"sudo -n useradd -M -s /usr/bin/nologin {trad2} 2>&1 && trap 'sudo -n userdel {trad2}' EXIT && "
            "sudo -n bash -c 'NEWPASSWORD=$(head -c 18 /dev/urandom | base64) && export NEWPASSWORD && "
            f"exec timeout 120 homectl create {trad2} --storage=directory --enforce-password-policy=no </dev/null 2>&1'; echo rc=$?",
            timeout=150,
        )
        self.run(f"getent passwd {trad2}; echo rc=$?; getent group {trad2}; echo group_rc=$?")

    def pam(self, service: str, name: str, password: str, note: str):
        encoded = base64.b64encode(_PAM_PROGRAM.encode("utf-8")).decode("ascii")
        one_liner = f"import base64; exec(base64.b64decode({encoded!r}))"
        script = 'IFS= read -r PAMPW && export PAMPW && exec timeout 60 python3 -c "$1" "$2" "$3" </dev/null 2>&1'
        cmd = "sudo -n bash -c " + shlex.quote(script) + " pam " + shlex.quote(one_liner) + " " + shlex.quote(service) + " " + shlex.quote(name)
        self.out(f"# PAM service {service}, user {name}, {note}")
        show = cmd.replace(shlex.quote(one_liner), "<HM-04 libpam program, base64>")
        return self.run(cmd, timeout=90, stdin=f"{password}\n", stdin_note=f"PAMPW=<{note}>", show=show)

    def journal_since(self, since: str) -> None:
        self.run(f"sudo -n journalctl -b --no-pager -o short-precise --since @{since} 2>&1 | grep -iE 'pam|homed|hmprobe|home1' | tail -n 60")

    def login_stacks(self) -> None:
        self.section("b. HM-04: login stacks driven through libpam (hmprobe-pam)")
        self.run("ls -la /etc/pam.d /usr/lib/pam.d 2>&1")
        for svc in (*_STOCK_PAM_SERVICES, "login", "other", "systemd-user", "fingerprint-auth", "gdm-fingerprint"):
            self.run(f"for d in /etc/pam.d /usr/lib/pam.d; do if test -e $d/{svc}; then echo \"--- $d/{svc}\"; cat $d/{svc}; fi; done")
        self.run("find /usr/lib /usr/lib64 -maxdepth 4 \\( -name 'libpam.so*' -o -name pam_systemd_home.so -o -name pam_unix.so -o -name pam_fprintd.so -o -name pam_faillock.so \\) 2>/dev/null")
        self.run("python3 --version; python3 -c 'import ctypes.util; print(ctypes.util.find_library(\"pam\"), ctypes.util.find_library(\"c\"))'; command -v pamtester ldconfig 2>&1")
        name = "hmprobe-pam"
        self.create(name, "--storage=directory", "--shell=/bin/bash")
        self.run(f"sudo -n sudo -l -U {name} 2>&1; echo rc=$?")
        for fname, body in _PROBE_PAM_FILES.items():
            self.run(f"printf %s {shlex.quote(body)} | sudo -n tee /etc/pam.d/{fname} >/dev/null && cat /etc/pam.d/{fname}")
        services = (*_STOCK_PAM_SERVICES, *_PROBE_PAM_FILES)
        for phase, password, note in (
            ("right password", self.passwords[name], f"password of {name}"),
            ("wrong password", _WRONG, _WRONG),
        ):
            self.note(f"phase: {phase}")
            since, _ = self.run("date +%s")
            for svc in services:
                self.pam(svc, name, password, note)
                self.state(name)
            time.sleep(3)
            self.state(name)
            self.run(f"findmnt -n --mountpoint /home/{name}; echo rc=$?")
            self.journal_since(since.strip() or "0")
        self.run(f"sudo -n faillock --user {name} 2>&1; echo rc=$?")
        self.run(f"sudo -n faillock --user {name} --reset 2>&1; echo rc=$?")
        self.wait_settled(name)
        self.note("phase: account locked with 'homectl update --locked=yes' (HM-04 scenario 5), right password")
        self.with_password("update", name, "--locked=yes")
        self.run(f"sudo -n timeout 60 homectl inspect {name} 2>&1 | grep -iE 'lock|state'")
        since, _ = self.run("date +%s")
        for svc in services:
            self.pam(svc, name, self.passwords[name], f"password of {name}")
            self.state(name)
        self.journal_since(since.strip() or "0")
        self.wait_settled(name)

    def encrypted_homes(self) -> None:
        self.section("a. HM-02: kernel support for LUKS homes")
        for cmd in (
            "sudo -n modprobe -n -v dm_crypt 2>&1; echo rc=$?",
            "grep -E '^(dm_crypt|dm_mod|loop|btrfs|xts) ' /proc/modules; ls -d /sys/module/dm_crypt /sys/module/loop /sys/module/btrfs /sys/module/xts 2>&1",
            "sudo -n modprobe dm_crypt 2>&1; echo rc=$?",
            "lsmod | grep -E '^(dm_crypt|dm_mod|loop|btrfs|xts) '",
            "sudo -n modprobe -n -v xts 2>&1; echo xts_rc=$?; sudo -n modprobe -n -v algif_skcipher 2>&1; echo algif_rc=$?",
            "names=$(awk -F': *' '/^name/{print $2}' /proc/crypto | sort -u); for a in aes 'xts(aes)' 'ecb(aes)' sha256 sha512; do printf '%s: ' \"$a\"; printf '%s\\n' \"$names\" | grep -qxF \"$a\" && echo present || echo absent; done; printf '%s\\n' \"$names\" | tr '\\n' ' '",
            "cat /proc/filesystems",
            "cryptsetup --version 2>&1; sudo -n losetup -f 2>&1; ls /dev/loop-control /dev/mapper 2>&1",
            "sudo -n timeout 60 cryptsetup benchmark -c aes-xts-plain64 -s 512 2>&1 | tail -n 3",
        ):
            self.run(cmd)
        self.section("a. HM-02: a LUKS home (hmprobe-luks)")
        name = "hmprobe-luks"
        attempts = (
            ("--storage=luks", "--disk-size=256M"),
            ("--storage=luks", "--disk-size=512M"),
            ("--storage=luks", "--fs-type=ext4", "--disk-size=256M"),
        )
        created = False
        for options in attempts:
            self.note(f"create attempt: {' '.join(options)}")
            rc = self.create(name, *options)
            if rc == 0:
                created = True
                break
            self.wait_settled(name)
            if self.state(name) != "":
                self.homectl("remove", name, timeout=120)
        if created:
            self.luks_lifecycle(name)
        self.section("a. HM-02: the storage homed picks with no --storage (hmprobe-def)")
        name = "hmprobe-def"
        if self.create(name, "--disk-size=512M") == 0:
            out, _ = self.run(f"sudo -n timeout 60 homectl inspect --json=short {name} | jq -c '{{storage, imagePath, fileSystemType, diskSize, homeDirectory}}'")
            self.homectl("inspect", name)
            image = ""
            try:
                image = json.loads(out).get("imagePath") or ""
            except (ValueError, AttributeError):
                pass
            if image:
                self.run(f"sudo -n ls -las {shlex.quote(image)} 2>&1 | head -5; findmnt -n -o TARGET,SOURCE,FSTYPE -T {shlex.quote(image)}")
            self.with_password("activate", name)
            self.state(name)
            self.run(f"findmnt -n -o TARGET,SOURCE,FSTYPE,OPTIONS --mountpoint /home/{name}; echo rc=$?")
            self.homectl("deactivate", name, timeout=120)
            self.wait_settled(name)
            self.homectl("remove", name, timeout=120)
            self.state(name)
        self.section("a. HM-02: --storage=subvolume on this image (hmprobe-sub)")
        name = "hmprobe-sub"
        if self.create(name, "--storage=subvolume") == 0:
            self.homectl("inspect", name)
            self.homectl("remove", name, timeout=120)
        self.state(name)

    def luks_lifecycle(self, name: str) -> None:
        self.state(name)
        self.homectl("inspect", name)
        out, _ = self.run(f"sudo -n timeout 60 homectl inspect --json=short {name} | jq -c '{{storage, imagePath, diskSize, fileSystemType, luksCipher, luksCipherMode, luksPbkdfType}}'")
        image = f"/home/{name}.home"
        try:
            image = json.loads(out).get("imagePath") or image
        except (ValueError, AttributeError):
            pass
        q = shlex.quote(image)
        self.run(f"sudo -n ls -las {q} 2>&1; sudo -n du -h --apparent-size {q} 2>&1; sudo -n du -h {q} 2>&1")
        self.run(f"sudo -n cryptsetup isLuks --type luks2 {q}; echo rc=$?")
        self.run(f"sudo -n cryptsetup luksDump --dump-json-metadata {q} 2>&1 | jq -c '{{keyslots: (.keyslots | length), keyslot_types: [.keyslots[] | .type + \"/\" + (.kdf.type // \"\")], segments: [.segments[] | {{type, encryption, size}}], tokens: (.tokens | length)}}'")
        self.note("activate with the right password")
        self.with_password("activate", name)
        self.state(name)
        self.homectl("inspect", name)
        self.run(f"findmnt -n -o TARGET,SOURCE,FSTYPE,OPTIONS --mountpoint /home/{name}; echo rc=$?; findmnt -T /home/{name}")
        self.run("ls -la /dev/mapper; sudo -n dmsetup ls 2>&1; sudo -n losetup -a 2>&1")
        self.run("lsmod | grep -E '^(dm_crypt|loop|btrfs|xts) '; awk -F': *' '/^name/{print $2}' /proc/crypto | sort -u | grep -E 'xts|aes' | tr '\\n' ' '")
        self.run(f"printf hmprobe-luks-marker | sudo -n tee /home/{name}/hmprobe-note.txt >/dev/null && sudo -n sync && echo written")
        self.note("deactivate")
        self.homectl("deactivate", name, timeout=120)
        self.wait_settled(name)
        self.run(f"findmnt -n --mountpoint /home/{name}; echo rc=$?; ls /dev/mapper; sudo -n losetup -a 2>&1")
        self.run(f"sudo -n grep -c hmprobe-luks-marker {q}; echo rc=$?")
        self.note("wrong password through ActivateHome (both JSON shapes)")
        for secret in ('{"password":["' + _WRONG + '"]}', '{"secret":{"password":["' + _WRONG + '"]}}'):
            self.run(
                f"sudo -n busctl --timeout=180 call {_HOME1} ActivateHome ss {name} {shlex.quote(secret)} 2>&1",
                timeout=210,
            )
            self.wait_settled(name)
        self.note("activate again, read the marker, then lock and unlock")
        self.with_password("activate", name)
        if self.state(name) == "active":
            self.run(f"sudo -n cat /home/{name}/hmprobe-note.txt; echo; echo rc=$?")
        self.homectl("lock", name, timeout=60)
        self.state(name)
        self.run(f"grep ' /home/{name} ' /proc/self/mountinfo; sudo -n dmsetup info -c 2>&1")
        self.with_password("unlock", name)
        # Never read a home that is still locked: its device is suspended and
        # a read could block in uninterruptible sleep.
        if self.state(name) == "active":
            self.run(f"sudo -n timeout 20 cat /home/{name}/hmprobe-note.txt; echo; echo rc=$?")
        self.homectl("deactivate", name, timeout=120)
        self.wait_settled(name)
        self.note("remove")
        self.homectl("remove", name, timeout=120)
        self.state(name)
        self.run(f"sudo -n test -e {q}; echo rc=$?; ls /dev/mapper")

    def cleanup(self) -> None:
        self.section("clean-up: remove every hmprobe-* account, group and PAM file")
        names = {n for n in self.passwords if _NAME_RE.fullmatch(n)}
        out, rc = self.run(f"sudo -n busctl --json=short call {_HOME1} ListHomes 2>&1", timeout=30, cleanup=True)
        if rc == 0:
            try:
                names.update(entry[0] for entry in json.loads(out)["data"][0])
            except (ValueError, KeyError, IndexError, TypeError):
                pass
        for name in sorted(names):
            if not _NAME_RE.fullmatch(name):
                continue
            state = self.wait_settled(name, cleanup=True)
            if state == "":
                continue
            if state == "locked":
                self.homectl_pw("unlock", name, [], [("PASSWORD", name, self.passwords.get(name, ""))], cleanup=True)
            for _ in range(2):
                state = self.wait_settled(name, cleanup=True)
                if state in ("active", "lingering", "locked"):
                    self.homectl("deactivate", name, timeout=120, cleanup=True)
                    self.wait_settled(name, cleanup=True)
                self.homectl("remove", name, timeout=120, cleanup=True)
                if self.wait_settled(name, cleanup=True) == "":
                    break
        out, _ = self.run("getent passwd | cut -d: -f1 | grep '^hmprobe-'", cleanup=True)
        for user in out.split():
            if _NAME_RE.fullmatch(user):
                self.run(f"sudo -n userdel {user} 2>&1; echo rc=$?", cleanup=True)
        out, _ = self.run("getent -s files group | cut -d: -f1 | grep '^hmprobe-'", cleanup=True)
        for group in out.split():
            if _NAME_RE.fullmatch(group):
                self.run(f"sudo -n groupdel {group} 2>&1; echo rc=$?", cleanup=True)
        self.run("sudo -n rm -f " + " ".join(f"/etc/pam.d/{f}" for f in _PROBE_PAM_FILES) + "; echo rc=$?", cleanup=True)
        self.note("after clean-up")
        self.run("sudo -n timeout 30 homectl list --no-pager 2>&1", cleanup=True)
        self.run("getent passwd | grep '^hmprobe-'; getent group | grep '^hmprobe-'; ls /etc/pam.d | grep '^hmprobe-'; echo rc=$?", cleanup=True)
        self.run("sudo -n ls -la /var/lib/systemd/home /home 2>&1; grep hmprobe /proc/self/mountinfo; ls /dev/mapper", cleanup=True)
        self.run("id bluefin-test; getent group wheel", cleanup=True)


@step("the homed probe records encrypted homes, login stacks and homed facts")
def homed_probe_records(context) -> None:
    probe = None
    try:
        probe = HomedProbe(context)
        probe.run_all()
    except Exception:  # noqa: BLE001 - the scenario must pass whenever it ran
        if probe is None:
            print("homed-probe2: could not start:\n" + traceback.format_exc(), flush=True)
            return
        probe.out("[probe error]")
        probe.out(traceback.format_exc())
    try:
        probe.out("")
        probe.out(f"# homed-probe2 finished after {time.monotonic() - probe.started:.0f}s")
        written = probe.save()
        text = probe.text()
        print(f"homed-probe2: wrote {', '.join(written) or 'nothing'} ({len(text)} bytes)", flush=True)
        print(f"===== BEGIN {_OUTPUT_NAME} =====", flush=True)
        print(text, flush=True)
        print(f"===== END {_OUTPUT_NAME} =====", flush=True)
    except Exception:  # noqa: BLE001
        print("homed-probe2: could not report:\n" + traceback.format_exc(), flush=True)

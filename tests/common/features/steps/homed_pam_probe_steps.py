"""Throwaway login-stack probe for systemd-homed (spike/homed-dryrun, never merged).

Runs only on Dakota (``@dakota_only``), near the end of the common suite
(``zz_homed_pam_probe.feature``). It answers the questions that hold package
HM-04 (draft/b28/testsuite-hm04.md), avoiding the three faults of the first
probe's section "b. HM-04":

1. A ``pam_unix``-only stack also accepts a homed password (nss-systemd serves
   the shadow entry), so a pass on a stock stack does not show that
   ``pam_systemd_home`` did anything. This probe drives every stack whose auth
   phase reaches ``pam_systemd_home`` *and* two one-module stacks
   (``pam_systemd_home`` only, ``pam_unix`` only), and it opens and closes a PAM
   session, the part only ``pam_systemd_home`` acts on: whether the home
   becomes active and mounted, and what ``close_session`` and ``pam_end`` do.
2. homed's per-account rate limit (30 attempts per minute by default) answered
   the first probe's wrong-password round. This probe creates its account with
   ``--rate-limit-burst=1000 --rate-limit-interval=60s`` (homectl options since
   systemd 246); if homectl refuses them, it creates the account with the
   default limit instead. Either way it prints the remaining budget after every
   PAM run, pauses 2 s between runs and, when fewer than 10 attempts remain,
   waits for the window to reset (at most 75 s).
3. ``homectl update --locked=yes`` failed on the rate limit, so a locked
   account was never tested. Here it runs on a fresh budget with the password
   on standard input; a refusal is retried once after the window resets, then
   once without a password (bounded at 30 s).

The libpam program answers at most two password prompts per PAM call and
refuses pam_systemd_home's "Sorry, try again" re-prompt, so a wrong password
can never loop. It prints the return code and ``pam_strerror`` text of each
phase, every conversation message, and the home's state (homed's
GetHomeByName, ``homectl inspect``'s State line, ``findmnt``) after each phase.

The shared machinery (output files, the ``$ cmd`` / ``[exit N] [seconds]``
record, the password transport, account creation and the ``hmprobe-*``
clean-up) is homed_probe2_steps.py's ``HomedProbe``, executed from that file's
source without its ``@step`` function, so no step is registered twice. The
password transport inside it is homed_steps.py's own ``homectl_command`` and
``run_ssh_with_stdin``: passwords travel on the SSH connection's standard input
and a root shell reads them with ``read``; none is ever on a command line.
Passwords are random per run and never printed.

It changes the throwaway VM: it creates the homed account ``hmprobe-pam2`` and
the PAM files ``/etc/pam.d/hmprobe-pam2-homed`` and ``hmprobe-pam2-unix``. Its
clean-up runs even after a failed step: it unlocks the account if it is still
locked, removes every ``hmprobe-*`` home, traditional account, group and its
two PAM files, then prints ``homectl list``. The output file is
``pam-probe.txt`` in the results directory and beside ``results/results.json``,
printed between ``===== BEGIN pam-probe.txt =====`` and
``===== END pam-probe.txt =====``.
"""

import ast
import base64
import json
import os
import re
import shlex
import time
import traceback

from behave import step

_OUTPUT_NAME = "pam-probe.txt"
_LOG_PREFIX = "pam-probe"
_PROBE_BUDGET_S = 20 * 60  # sections after this are skipped; clean-up always runs
_ACCOUNT = "hmprobe-pam2"
_WRONG = "not-the-password"
_RATE_LIMIT_OPTIONS = ("--rate-limit-burst=1000", "--rate-limit-interval=60s")
_DEFAULT_BURST = 30  # systemd v262 user-record.c, when the record sets none
_DEFAULT_INTERVAL_USEC = 60 * 1000 * 1000
_LOW_BUDGET = 10
_PAUSE_S = 2
_MAX_WINDOW_WAIT_S = 75
_PRIMARY_SERVICES = ("gdm-password", "sshd", "login")
_MAX_SERVICES = 20
_PAM_FILES = {
    # Only pam_systemd_home: what homed's own module answers, in every phase.
    "hmprobe-pam2-homed": (
        "auth required pam_systemd_home.so\n"
        "account required pam_systemd_home.so\n"
        "session required pam_systemd_home.so\n"
    ),
    # Only pam_unix: what the stock stacks fall back to after pam_systemd_home.
    "hmprobe-pam2-unix": (
        "auth required pam_unix.so\n"
        "account required pam_unix.so\n"
        "session required pam_unix.so\n"
    ),
}
_HOMED_ONLY, _UNIX_ONLY = _PAM_FILES

_RULE_RE = re.compile(r"^-?(auth|account|session|password)\s+(\[[^\]]*\]|\S+)\s+(\S+)")

# Modes: "auth" = authenticate, then the account phase if it succeeded (what a
# login program does); "locked" = authenticate, then the account phase even if
# authentication failed (probe only, to see each module's account answer);
# "session" = authenticate, account, setcred, open_session, close_session,
# setcred(delete), with the home's state after each step.
_PAM_PROGRAM = r'''
import ctypes, ctypes.util, json, os, subprocess, sys, time
service, user, mode = sys.argv[1:4]
password = os.environ.pop("PAMPW", "")
print("start_epoch=%d service=%s user=%s mode=%s" % (int(time.time()), service, user, mode))
PAM_SUCCESS, PAM_BUF_ERR, PAM_CONV_ERR = 0, 5, 19
PROMPT_ECHO_OFF, PROMPT_ECHO_ON = 1, 2
PAM_ESTABLISH_CRED, PAM_DELETE_CRED = 0x2, 0x4
MAX_ANSWERS = 2
STYLES = {1: "prompt_echo_off", 2: "prompt_echo_on", 3: "error_msg", 4: "text_info"}
libc = ctypes.CDLL(ctypes.util.find_library("c") or "libc.so.6")
libc.calloc.restype, libc.calloc.argtypes = ctypes.c_void_p, [ctypes.c_size_t, ctypes.c_size_t]
libc.strdup.restype, libc.strdup.argtypes = ctypes.c_void_p, [ctypes.c_char_p]
libc.free.restype, libc.free.argtypes = None, [ctypes.c_void_p]
pam = ctypes.CDLL(ctypes.util.find_library("pam") or "libpam.so.0")
class Message(ctypes.Structure):
    _fields_ = [("msg_style", ctypes.c_int), ("msg", ctypes.c_char_p)]
class Response(ctypes.Structure):
    _fields_ = [("resp", ctypes.c_void_p), ("resp_retcode", ctypes.c_int)]
CONV = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.c_int, ctypes.POINTER(ctypes.POINTER(Message)),
                        ctypes.POINTER(ctypes.POINTER(Response)), ctypes.c_void_p)
class Conversation(ctypes.Structure):
    _fields_ = [("conv", CONV), ("appdata_ptr", ctypes.c_void_p)]
pam.pam_start.restype = ctypes.c_int
pam.pam_start.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.POINTER(Conversation), ctypes.POINTER(ctypes.c_void_p)]
for fn in ("pam_authenticate", "pam_acct_mgmt", "pam_setcred", "pam_open_session", "pam_close_session", "pam_end"):
    getattr(pam, fn).restype = ctypes.c_int
    getattr(pam, fn).argtypes = [ctypes.c_void_p, ctypes.c_int]
pam.pam_strerror.restype, pam.pam_strerror.argtypes = ctypes.c_char_p, [ctypes.c_void_p, ctypes.c_int]
pam.pam_getenv.restype, pam.pam_getenv.argtypes = ctypes.c_char_p, [ctypes.c_void_p, ctypes.c_char_p]
state = {"phase": "start", "answers": 0}
def converse(count, messages, responses, _appdata):
    block = libc.calloc(count, ctypes.sizeof(Response))
    if not block:
        return PAM_BUF_ERR
    replies = ctypes.cast(block, ctypes.POINTER(Response))
    for i in range(count):
        m = messages[i].contents
        text = m.msg.decode("utf-8", "replace") if m.msg else ""
        line = "conv[%s] %s: %r" % (state["phase"], STYLES.get(m.msg_style, m.msg_style), text)
        if m.msg_style in (PROMPT_ECHO_OFF, PROMPT_ECHO_ON):
            refuse = ""
            if m.msg_style == PROMPT_ECHO_ON:
                refuse = "echo-on prompt"
            elif "try again" in text.lower():
                refuse = "a re-prompt after a refused password"
            elif state["answers"] >= MAX_ANSWERS:
                refuse = "already answered %d prompts in this phase" % MAX_ANSWERS
            if refuse:
                print(line + " -> refused with PAM_CONV_ERR (%s)" % refuse, flush=True)
                for j in range(i):
                    if replies[j].resp:
                        libc.free(replies[j].resp)
                libc.free(block)
                return PAM_CONV_ERR
            state["answers"] += 1
            replies[i].resp = libc.strdup(password.encode())
            line += " -> answered with the password (answer %d of this phase)" % state["answers"]
        print(line, flush=True)
    responses[0] = replies
    return PAM_SUCCESS
callback = CONV(converse)
conversation = Conversation(callback, None)
handle = ctypes.c_void_p()
def strerror(rc):
    s = pam.pam_strerror(handle, rc)
    return s.decode("utf-8", "replace") if s else ""
def sh(argv):
    return subprocess.run(["timeout", "20", *argv], capture_output=True, text=True, stdin=subprocess.DEVNULL)
def home_state():
    r = sh(["busctl", "--json=short", "call", "org.freedesktop.home1", "/org/freedesktop/home1",
            "org.freedesktop.home1.Manager", "GetHomeByName", "s", user])
    try:
        return json.loads(r.stdout)["data"][1]
    except (ValueError, KeyError, IndexError, TypeError):
        return "?(rc=%d) %s" % (r.returncode, (r.stdout + r.stderr).strip()[:160])
def observe(label):
    st = home_state()
    i = sh(["homectl", "inspect", "--no-pager", user])
    found = [l.strip() for l in i.stdout.splitlines() if l.strip().startswith("State:")]
    inspect = found[0] if found else "State: ?(homectl rc=%d)" % i.returncode
    f = sh(["findmnt", "-n", "-o", "TARGET,SOURCE,FSTYPE", "--mountpoint", "/home/" + user])
    mount = f.stdout.strip().replace("\n", " | ") or "(nothing mounted on /home/%s)" % user
    print("observe[%s] GetHomeByName=%s; homectl inspect %s; findmnt: %s" % (label, st, inspect, mount), flush=True)
    return st
results = {}
def call(name, fn, flags=0, note=""):
    state["phase"], state["answers"] = name, 0
    t = time.monotonic()
    rc = fn(handle, flags)
    results[name] = rc
    print("%s rc=%d (%s)%s [%.2fs]" % (name, rc, strerror(rc), note, time.monotonic() - t), flush=True)
    return rc
print("find_library(pam)=%s find_library(c)=%s" % (ctypes.util.find_library("pam"), ctypes.util.find_library("c")))
observe("before pam_start")
rc = pam.pam_start(service.encode(), user.encode(), ctypes.byref(conversation), ctypes.byref(handle))
print("pam_start rc=%d" % rc)
if rc != PAM_SUCCESS:
    print("summary service=%s mode=%s pam_start=%d" % (service, mode, rc))
    sys.exit(0)
last = call("authenticate", pam.pam_authenticate)
observe("after authenticate")
if last == PAM_SUCCESS or mode == "locked":
    note = "" if last == PAM_SUCCESS else " (run although authentication failed: probe only)"
    last = call("acct_mgmt", pam.pam_acct_mgmt, note=note)
    observe("after acct_mgmt")
if mode == "session" and last == PAM_SUCCESS:
    call("setcred(ESTABLISH_CRED)", pam.pam_setcred, PAM_ESTABLISH_CRED)
    last = call("open_session", pam.pam_open_session)
    for var in ("SYSTEMD_HOME", "SYSTEMD_HOME_SUSPEND", "XDG_SESSION_ID"):
        v = pam.pam_getenv(handle, var.encode())
        print("pam_getenv(%s)=%s" % (var, v.decode("utf-8", "replace") if v else "(unset)"))
    observe("after open_session")
    time.sleep(2)
    observe("2 s after open_session")
    if last == PAM_SUCCESS:
        last = call("close_session", pam.pam_close_session)
        observe("after close_session (handle still open)")
        time.sleep(2)
        observe("2 s after close_session (handle still open)")
    call("setcred(DELETE_CRED)", pam.pam_setcred, PAM_DELETE_CRED)
end = pam.pam_end(handle, last)
print("pam_end rc=%d" % end)
seen, t0 = [home_state()], time.monotonic()
while seen[-1] not in ("inactive", "absent", "") and time.monotonic() - t0 < 15:
    time.sleep(0.5)
    s = home_state()
    if s != seen[-1]:
        seen.append(s)
print("states seen after pam_end (polled up to 15 s): %s [%.1fs]" % (" -> ".join(seen), time.monotonic() - t0))
final = observe("after pam_end")
print("summary service=%s mode=%s %s end_state=%s" % (
    service, mode, " ".join("%s=%d" % (k, v) for k, v in results.items()), final))
'''


# --- the shared probe machinery, executed from homed_probe2_steps.py --------

def _probe2_path(context) -> str:
    candidates = []
    try:
        candidates.append(os.path.join(os.path.dirname(os.path.abspath(__file__)), "homed_probe2_steps.py"))
    except NameError:
        pass
    feature_file = getattr(getattr(context, "feature", None), "filename", "") or ""
    if feature_file:
        candidates.append(os.path.join(os.path.dirname(os.path.abspath(feature_file)), "steps", "homed_probe2_steps.py"))
    for path in candidates:
        if os.path.isfile(path):
            return path
    raise FileNotFoundError(f"homed_probe2_steps.py not found; looked in {candidates}")


def load_probe2(context) -> dict:
    """Execute homed_probe2_steps.py without its behave import and its decorated
    (``@step``) functions, and point its settings at this probe."""
    path = _probe2_path(context)
    with open(path, encoding="utf-8") as fh:
        source = fh.read()
    body = [
        node for node in ast.parse(source).body
        if not (isinstance(node, ast.ImportFrom) and node.module == "behave")
        and not (isinstance(node, ast.FunctionDef) and node.decorator_list)
    ]
    namespace = {"__name__": "homed_probe2_shared", "__file__": path}
    exec(compile(ast.Module(body=body, type_ignores=[]), path, "exec"), namespace)  # noqa: S102
    # Globals the inherited methods read when they run: this probe's output
    # file, time budget and PAM files (the clean-up removes those files).
    namespace["_OUTPUT_NAME"] = _OUTPUT_NAME
    namespace["_PROBE_BUDGET_S"] = _PROBE_BUDGET_S
    namespace["_PROBE_PAM_FILES"] = dict(_PAM_FILES)
    return namespace


def pam_rules(services: dict, name: str, ptype: str, seen=frozenset()) -> list:
    """The (service, control, module) rules of type ``ptype`` that ``name`` runs,
    with include, substack and @include followed."""
    if name not in services or name in seen:
        return []
    seen = seen | {name}
    rules = []
    for raw in services[name][1]:
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        if line.startswith("@include"):
            parts = line.split()
            if len(parts) > 1:
                rules += pam_rules(services, parts[1], ptype, seen)
            continue
        m = _RULE_RE.match(line)
        if not m or m.group(1) != ptype:
            continue
        control, module = m.group(2), m.group(3)
        if control in ("include", "substack"):
            rules += pam_rules(services, module, ptype, seen)
        else:
            rules.append((name, control, os.path.basename(module)))
    return rules


def parse_pam_dump(text: str) -> dict:
    """Map service name -> (path, lines); /etc/pam.d wins over /usr/lib/pam.d."""
    files, current = {}, None
    for line in text.splitlines():
        if line.startswith("=== FILE "):
            current = line[len("=== FILE "):].strip()
            files[current] = []
        elif current is not None:
            files[current].append(line)
    services = {}
    for path in sorted(files, key=lambda p: (not p.startswith("/etc/"), p)):
        name = os.path.basename(path)
        if name.endswith(".license") or name in services:
            continue
        services[name] = (path, files[path])
    return services


class PamSections:
    """This probe's sections; mixed in before homed_probe2_steps.HomedProbe."""

    def section(self, name: str) -> None:
        self.out("")
        self.out(f"=== {name}")
        print(f"{_LOG_PREFIX}: {name} (t+{time.monotonic() - self.started:.0f}s)", flush=True)
        self.save()

    def setup(self, shared: dict) -> None:
        self.shared = shared
        self.summaries = []
        self.remaining = None
        self.window_end_usec = None
        self.stacks = []
        self.locked = False

    def run_all(self) -> None:
        for section in (self.header, self.list_stacks, self.create_account, self.password_rounds,
                        self.sessions, self.locked_account, self.unlocked_again, self.summary):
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

    # -- sections --

    def header(self) -> None:
        image = os.environ.get("BASE_IMAGE") or os.environ.get("IMAGE") or "unknown"
        self.out(f"# {_LOG_PREFIX} image={image} composed_image={os.environ.get('IMAGE', '')}")
        self.out(f"# {_LOG_PREFIX} written to: {', '.join(os.path.join(d, _OUTPUT_NAME) for d in self.dirs)}")
        self.out(f"# {_LOG_PREFIX} time budget {_PROBE_BUDGET_S}s; every command: '$ cmd', output, '[exit N] [seconds]'")
        self.note(f"spacing: {_PAUSE_S} s pause after every PAM run, so each run's journal lines stand apart and homed's "
                  f"attempts are spread out; when fewer than {_LOW_BUDGET} attempts remain in homed's rate-limit window, "
                  f"the probe waits for the window to end (at most {_MAX_WINDOW_WAIT_S} s)")
        self.note(f"PAM program: at most 2 password prompts answered per PAM call; pam_systemd_home's 'Sorry, try "
                  f"again' re-prompt is refused, so no call can loop; wrong password = {_WRONG!r}")
        try:
            self.transport, path = self.shared["load_hm01_transport"](self.context)
            self.note(f"HM-01 transport: homectl_command and run_ssh_with_stdin executed from {path}")
        except Exception as exc:  # noqa: BLE001
            self.note(f"HM-01 transport could not be loaded ({type(exc).__name__}: {exc}); password steps will fail")
            self.transport = {
                "homectl_command": lambda *a, **k: "false",
                "run_ssh_with_stdin": lambda context, cmd, stdin, timeout=60: self.shared["run_ssh"](context, cmd, timeout=timeout),
            }
        self.section("environment")
        for cmd in (
            "date -u; uname -r",
            "id; sudo -n true && echo sudo-ok",
            "homectl --version | head -1",
            "homectl --help 2>&1 | grep -iE 'rate-limit|locked|enforce-password'",
            "systemctl show -p MainPID -p ActiveState -p NRestarts systemd-homed.service",
            "sudo -n timeout 30 homectl list --no-pager 2>&1",
            "grep -E '^(passwd|group|shadow):' /etc/nsswitch.conf",
            "command -v python3 jq busctl findmnt journalctl; python3 --version",
        ):
            self.run(cmd)

    def list_stacks(self) -> None:
        self.section("1. the PAM stacks on the image that reach pam_systemd_home")
        out, _ = self.run(
            "for d in /etc/pam.d /usr/lib/pam.d; do for f in \"$d\"/*; do case \"$f\" in *.license) continue;; esac; "
            "test -f \"$f\" || continue; echo \"=== FILE $f\"; cat \"$f\"; done; done"
        )
        services = parse_pam_dump(out)
        rows, reaching = [], []
        for name in sorted(services):
            if name.startswith("hmprobe") or name == "other":
                continue
            reach = {t: [r for r in pam_rules(services, name, t) if r[2].startswith("pam_systemd_home")]
                     for t in ("auth", "account", "session")}
            auth_modules = [r[2] for r in pam_rules(services, name, "auth")]
            flags = [m for m in ("pam_rootok.so", "pam_permit.so") if m in auth_modules]
            rows.append(
                f"{name:24} {services[name][0]:32} auth:{'yes' if reach['auth'] else 'no':3} "
                f"account:{'yes' if reach['account'] else 'no':3} session:{'yes' if reach['session'] else 'no':3} "
                f"auth modules: {' '.join(auth_modules) or '-'}"
                + (f"  [NOTE: auth has {', '.join(flags)}: as root it may pass without checking a password]" if flags else "")
            )
            if reach["auth"]:
                reaching.append(name)
        self.note("parsed from the files above (include, substack and @include followed; /etc/pam.d wins over /usr/lib/pam.d)")
        for row in rows:
            self.out(row)
        primary = [s for s in _PRIMARY_SERVICES if s in reaching]
        others = [s for s in reaching if s not in primary]
        chosen = (primary + others)[:_MAX_SERVICES]
        if len(primary + others) > _MAX_SERVICES:
            self.note(f"only the first {_MAX_SERVICES} are driven: {chosen}")
        self.note(f"stacks whose auth phase reaches pam_systemd_home (primary login stacks first): {chosen}")
        self.note("one-module stacks written for this probe:")
        for fname, body in _PAM_FILES.items():
            self.run(f"printf %s {shlex.quote(body)} | sudo -n tee /etc/pam.d/{fname} >/dev/null && cat /etc/pam.d/{fname}")
        self.stacks = [_HOMED_ONLY, _UNIX_ONLY, *chosen]

    def create_account(self) -> None:
        self.section(f"2. a fresh directory-storage account {_ACCOUNT} and its rate-limit settings")
        name = _ACCOUNT
        if self.state(name) != "":
            self.note(f"{name} exists from an earlier run: removing it first")
            self.homectl("remove", name, timeout=120)
            self.wait_settled(name)
        rc = self.create(name, "--storage=directory", "--shell=/bin/bash", *_RATE_LIMIT_OPTIONS)
        if rc == 0:
            self.note(f"created with {' '.join(_RATE_LIMIT_OPTIONS)}")
        else:
            self.note(f"homectl refused {' '.join(_RATE_LIMIT_OPTIONS)} (exit {rc}); creating with the default limit, "
                      "relying on the spacing and the budget guard")
            self.wait_settled(name)
            if self.state(name) != "":
                self.homectl("remove", name, timeout=120)
                self.wait_settled(name)
            self.create(name, "--storage=directory", "--shell=/bin/bash")
        self.wait_settled(name)
        self.run(f"sudo -n timeout 60 homectl inspect --no-pager {name} </dev/null 2>&1")
        self.run(f"sudo -n timeout 60 homectl inspect --no-pager {name} </dev/null 2>&1 | grep -E '^ *(State|Auth\\. Limit|Login OK|Password OK|Locked):'")
        self.budget("creation")
        # Fields 1 and 3-9 only: field 2 is the password hash.
        self.run(f"sudo -n getent shadow {name} | cut -d: -f1,3-; echo rc=$?")
        self.run(f"getent passwd {name}; echo rc=$?")

    def password_rounds(self) -> None:
        self.section("3. right, then wrong password through each stack (separate, spaced runs)")
        name = _ACCOUNT
        for svc in self.stacks:
            self.pam_run(svc, "auth", self.passwords.get(name, ""), f"password of {name}", f"right password, {svc}")
            self.pam_run(svc, "auth", _WRONG, f"wrong password {_WRONG}", f"wrong password, {svc}")
        self.run(f"sudo -n timeout 60 homectl inspect --no-pager {name} </dev/null 2>&1 | grep -E '^ *(State|Auth\\. Limit|Login OK|Password OK|Locked|Bad Auth|Good Auth)'")
        self.run(f"findmnt -n --mountpoint /home/{name}; echo rc=$?")

    def sessions(self) -> None:
        self.section("4. a PAM session as root: authenticate, account, setcred, open_session, close_session")
        name = _ACCOUNT
        session_stacks = [_HOMED_ONLY]
        if "system-auth" in self.stacks:
            session_stacks.append("system-auth")
        session_stacks.append(_UNIX_ONLY)
        self.note(f"stacks: {session_stacks} (the pam_unix-only stack shows the difference)")
        for svc in session_stacks:
            self.wait_settled(name)
            self.pam_run(svc, "session", self.passwords.get(name, ""), f"password of {name}", f"session, {svc}")
            self.wait_settled(name)
            self.run(f"findmnt -n -o TARGET,SOURCE,FSTYPE --mountpoint /home/{name}; echo rc=$?; grep -c {name} /proc/self/mountinfo")
            self.run(f"loginctl list-sessions --no-legend 2>&1; loginctl show-user {name} 2>&1 | head -5")

    def lock_update(self, value: str) -> int:
        name = _ACCOUNT
        self.wait_settled(name)
        self.note(f"command: homectl update {name} --locked={value}, PASSWORD on standard input")
        _, rc = self.with_password("update", name, f"--locked={value}")
        if rc != 0:
            self.budget(f"after a refused --locked={value}")
            self.note("retrying once after homed's rate-limit window ends")
            self.wait_for_window(force=True)
            _, rc = self.with_password("update", name, f"--locked={value}")
        if rc != 0:
            self.note("both tries with the password failed; trying once without one (bounded at 30 s; exit 124 = homectl waited for a password)")
            _, rc = self.homectl("update", name, f"--locked={value}", timeout=30)
        self.run(f"sudo -n timeout 60 homectl inspect --json=short {name} </dev/null | jq -c '{{locked, userName}}'")
        self.run(f"sudo -n timeout 60 homectl inspect --no-pager {name} </dev/null 2>&1 | grep -E '^ *(State|Locked|Login OK|Password OK):'")
        self.run(f"sudo -n getent shadow {name} | cut -d: -f1,3-; echo rc=$?")
        self.budget(f"after --locked={value}")
        return rc

    def locked_account(self) -> None:
        self.section("5. a locked account: right password, and each stack's account-phase answer")
        name = _ACCOUNT
        rc = self.lock_update("yes")
        out, _ = self.run(f"sudo -n timeout 60 homectl inspect --json=short {name} </dev/null | jq -r .locked")
        self.locked = out.strip() == "true"
        self.note(f"lock command exit {rc}; record says locked={out.strip() or '?'}")
        if not self.locked:
            self.note("the account is not locked, so the locked-account runs below would test nothing: skipped")
            return
        for svc in self.stacks:
            self.pam_run(svc, "locked", self.passwords.get(name, ""), f"password of {name}", f"locked, right password, {svc}")

    def unlocked_again(self) -> None:
        self.section("6. unlocked again: right password through each stack")
        name = _ACCOUNT
        if not self.locked:
            self.note("the account was never locked; nothing to undo")
            return
        rc = self.lock_update("no")
        out, _ = self.run(f"sudo -n timeout 60 homectl inspect --json=short {name} </dev/null | jq -r .locked")
        self.locked = out.strip() == "true"
        self.note(f"unlock command exit {rc}; record says locked={out.strip() or '?'}")
        for svc in self.stacks:
            self.pam_run(svc, "auth", self.passwords.get(name, ""), f"password of {name}", f"unlocked, right password, {svc}")

    def summary(self) -> None:
        self.section("7. summary: one line per PAM run (return codes, then the home's state after pam_end)")
        self.note("Linux-PAM codes: 0 SUCCESS, 4 SYSTEM_ERR, 6 PERM_DENIED, 7 AUTH_ERR, 8 CRED_INSUFFICIENT, "
                  "9 AUTHINFO_UNAVAIL, 10 USER_UNKNOWN, 11 MAXTRIES, 12 NEW_AUTHTOK_REQD, 13 ACCT_EXPIRED, "
                  "14 SESSION_ERR, 19 CONV_ERR; the record above gives pam_strerror's text beside every code")
        for line in self.summaries:
            self.out(line)

    def cleanup(self) -> None:
        name = _ACCOUNT
        self.section(f"clean-up, part 1: unlock {name} if it is still locked, so its removal cannot trip over the lock")
        if self.state(name, cleanup=True) != "":
            out, _ = self.run(f"sudo -n timeout 60 homectl inspect --json=short {name} </dev/null | jq -r .locked",
                              cleanup=True)
            if out.strip() == "true":
                self.homectl_pw("update", name, ["--locked=no"], [("PASSWORD", name, self.passwords.get(name, ""))],
                                cleanup=True)
        # Part 2 is HomedProbe.cleanup: every hmprobe-* home, account, group and
        # this probe's PAM files, then homectl list.
        super().cleanup()

    # -- helpers --

    def pam_run(self, service: str, mode: str, password: str, password_note: str, label: str) -> str:
        encoded = base64.b64encode(_PAM_PROGRAM.encode("utf-8")).decode("ascii")
        one_liner = f"import base64; exec(base64.b64decode({encoded!r}))"
        script = 'IFS= read -r PAMPW && export PAMPW && exec timeout 120 python3 -c "$1" "$2" "$3" "$4" </dev/null 2>&1'
        cmd = "sudo -n bash -c " + shlex.quote(script) + " pam " + " ".join(
            shlex.quote(a) for a in (one_liner, service, _ACCOUNT, mode))
        show = cmd.replace(shlex.quote(one_liner), "<libpam program, base64>")
        self.out("")
        self.out(f"# PAM run: {label} (service {service}, mode {mode}, {password_note})")
        out, _ = self.run(cmd, timeout=180, stdin=f"{password}\n", stdin_note=f"PAMPW=<{password_note}>", show=show)
        for line in out.splitlines():
            if line.startswith("summary "):
                self.summaries.append(f"{label}: {line[len('summary '):]}")
        if not any(line.startswith("summary ") for line in out.splitlines()):
            self.summaries.append(f"{label}: (no summary line; see the record)")
        start = re.search(r"^start_epoch=(\d+)", out, re.M)
        if start:
            self.run(
                f"sudo -n journalctl -b --no-pager -o short-precise --since @{start.group(1)} 2>&1 "
                "| grep -E 'hmprobe|systemd-homed' | grep -v 'COMMAND=' | tail -n 40"
            )
        self.budget(label)
        self.pause()
        return out

    def budget(self, label: str) -> None:
        """Print homed's rate-limit settings and the attempts left in the current window."""
        name = _ACCOUNT
        out, rc = self.run(
            f"sudo -n timeout 30 homectl inspect --json=short {name} </dev/null | jq -c "
            "'{rateLimitIntervalUSec, rateLimitBurst, status: [(.status // {}) | to_entries[] | .value | "
            "{rateLimitBeginUSec, rateLimitCount, goodAuthenticationCounter, badAuthenticationCounter, "
            "lastGoodAuthenticationUSec, lastBadAuthenticationUSec}]}'; date +%s%6N"
        )
        lines = [line for line in out.splitlines() if line.strip()]
        self.remaining, self.window_end_usec = None, None
        try:
            record, now = json.loads(lines[0]), int(lines[-1])
        except (ValueError, IndexError):
            record, now = None, 0
        if not isinstance(record, dict):
            self.note(f"rate-limit budget after {label}: unreadable (exit {rc})")
            return
        burst = record.get("rateLimitBurst") or _DEFAULT_BURST
        interval = record.get("rateLimitIntervalUSec") or _DEFAULT_INTERVAL_USEC
        status = (record.get("status") or [{}])[0] or {}
        count, begin = status.get("rateLimitCount"), status.get("rateLimitBeginUSec")
        if count is None or begin is None:
            self.remaining = burst
            self.note(f"rate-limit budget after {label}: burst={burst} per {interval / 1e6:.0f}s; homed exposes no "
                      f"rateLimitCount/rateLimitBeginUSec yet, so the full {burst} remain")
            return
        end = begin + interval
        if now >= end:
            self.remaining = burst
            detail = f"the window that began {(now - begin) / 1e6:.0f}s ago has ended, so the next attempt starts a new one"
        else:
            self.remaining = burst - count
            self.window_end_usec = end
            detail = f"{count} attempts in the window that began {(now - begin) / 1e6:.0f}s ago (ends in {(end - now) / 1e6:.0f}s)"
        self.note(f"rate-limit budget after {label}: burst={burst} per {interval / 1e6:.0f}s; {detail}; "
                  f"remaining={self.remaining}")

    def wait_for_window(self, force: bool = False) -> None:
        if self.window_end_usec is None:
            return
        if not force and (self.remaining is None or self.remaining >= _LOW_BUDGET):
            return
        out, _ = self.run("date +%s%6N")
        try:
            wait = (self.window_end_usec - int(out.strip())) / 1e6 + 1
        except ValueError:
            wait = _MAX_WINDOW_WAIT_S
        wait = max(0.0, min(wait, _MAX_WINDOW_WAIT_S))
        self.note(f"waiting {wait:.0f}s for homed's rate-limit window to end (remaining={self.remaining})")
        time.sleep(wait)
        self.budget("the wait")

    def pause(self) -> None:
        time.sleep(_PAUSE_S)
        self.wait_for_window()


@step("the homed PAM probe records login stacks, sessions and a locked account")
def homed_pam_probe_records(context) -> None:
    probe = None
    try:
        shared = load_probe2(context)
        probe_class = type("PamProbe", (PamSections, shared["HomedProbe"]), {})
        probe = probe_class(context)
        probe.setup(shared)
        probe.run_all()
    except Exception:  # noqa: BLE001 - the scenario must pass whenever it ran
        if probe is None:
            print(f"{_LOG_PREFIX}: could not start:\n" + traceback.format_exc(), flush=True)
            return
        probe.out("[probe error]")
        probe.out(traceback.format_exc())
    try:
        probe.out("")
        probe.out(f"# {_LOG_PREFIX} finished after {time.monotonic() - probe.started:.0f}s")
        written = probe.save()
        text = probe.text()
        print(f"{_LOG_PREFIX}: wrote {', '.join(written) or 'nothing'} ({len(text)} bytes)", flush=True)
        print(f"===== BEGIN {_OUTPUT_NAME} =====", flush=True)
        print(text, flush=True)
        print(f"===== END {_OUTPUT_NAME} =====", flush=True)
    except Exception:  # noqa: BLE001
        print(f"{_LOG_PREFIX}: could not report:\n" + traceback.format_exc(), flush=True)

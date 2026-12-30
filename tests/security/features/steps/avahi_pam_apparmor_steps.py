"""AppArmor confinement of avahi-daemon and unix_chkpwd on Dakota (#1763).

Passwords are random and reach the VM on the SSH connection's standard input,
never on a command line.
"""
import base64
import ipaddress
import re
import secrets
import shlex
import subprocess

from behave import step

from tests.shared.image_family import image_under_test, is_dakota_image
from tests.shared.runtime_env import in_container_lane
from tests.shared.ssh_config import is_local_target, ssh_argv
from tests.shared.ssh_steps import run_ssh

LOCAL_USER = "aa-auth"
HOMED_USER = "hm-aa-auth"
MDNS_TYPE = "_aa-probe._tcp"
PAM_SUCCESS, PAM_AUTH_ERR = 0, 7

# Runs in the VM as the throwaway account: "pam" authenticates that account
# through libpam, "tty" runs a command on a new terminal and answers its first
# password prompt. A terminal is required because shadow's su refuses to start
# without one.
AUTH_PROBE = r'''
import ctypes, os, pty, pwd, select, sys, time


def pam(password):
    libc, libpam = ctypes.CDLL(None), ctypes.CDLL("libpam.so.0")
    libc.calloc.restype = libc.strdup.restype = ctypes.c_void_p
    libc.calloc.argtypes = [ctypes.c_size_t, ctypes.c_size_t]
    libc.strdup.argtypes = [ctypes.c_char_p]

    class Response(ctypes.Structure):
        _fields_ = [("resp", ctypes.c_void_p), ("retcode", ctypes.c_int)]

    conv_type = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.c_int, ctypes.c_void_p,
                                 ctypes.POINTER(ctypes.c_void_p), ctypes.c_void_p)

    class Conversation(ctypes.Structure):
        _fields_ = [("conv", conv_type), ("data", ctypes.c_void_p)]

    def converse(count, _messages, responses, _data):
        block = libc.calloc(count, ctypes.sizeof(Response))
        replies = ctypes.cast(block, ctypes.POINTER(Response))
        for i in range(count):
            replies[i].resp = libc.strdup(password.encode())
        responses[0] = block
        return 0

    libpam.pam_start.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_void_p,
                                 ctypes.POINTER(ctypes.c_void_p)]
    libpam.pam_authenticate.argtypes = [ctypes.c_void_p, ctypes.c_int]
    libpam.pam_end.argtypes = [ctypes.c_void_p, ctypes.c_int]
    conversation = Conversation(conv_type(converse), None)
    handle = ctypes.c_void_p()
    rc = libpam.pam_start(b"system-auth", pwd.getpwuid(os.getuid()).pw_name.encode(),
                          ctypes.byref(conversation), ctypes.byref(handle))
    if rc == 0:
        rc = libpam.pam_authenticate(handle, 0)
        libpam.pam_end(handle, rc)
    print("uid=%d pam=%d" % (os.getuid(), rc))


def tty(password, argv, limit=45):
    pid, fd = pty.fork()
    if pid == 0:
        try:
            os.execvp(argv[0], argv)
        finally:
            os._exit(127)
    output, prompted, deadline = b"", False, time.monotonic() + limit
    while True:
        if not select.select([fd], [], [], max(0, deadline - time.monotonic()))[0]:
            print("timed out; output: %r" % output)
            return  # closing the terminal on exit hangs up the command
        try:
            chunk = os.read(fd, 4096)
        except OSError:  # EIO: the command closed the terminal
            chunk = b""
        if not chunk:
            break
        output += chunk
        if not prompted and b"password" in output.lower():
            prompted = True
            time.sleep(0.5)  # the prompt may discard input typed ahead of it
            os.write(fd, password.encode() + b"\n")
    code = os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1])
    print(output.decode(errors="replace"))
    print("prompted=%s exit=%d" % (prompted, code))


if __name__ == "__main__":
    secret = sys.stdin.readline().rstrip("\n")
    if sys.argv[1] == "pam":
        pam(secret)
    else:
        tty(secret, sys.argv[2:])
'''


def _checked(context, command, timeout=60):
    out, rc = run_ssh(context, command, timeout=timeout)
    stderr = getattr(context.last_ssh_result, "stderr", "")
    assert rc == 0, f"{command} exited {rc}\nstdout: {out}\nstderr: {stderr}"
    return out


def _root(context, script, timeout=60):
    return _checked(context, f"sudo -n bash -c {shlex.quote(script)}", timeout)


def _with_password(context, command, password, timeout=120):
    """Run a command that reads the password as the first line of its input."""
    argv = ["bash", "-c", command]
    if not is_local_target(context):
        argv = ssh_argv(context, quiet=True) + [command]
    result = subprocess.run(
        argv, input=f"{password}\n", capture_output=True, text=True, timeout=timeout
    )
    assert result.returncode == 0, (
        f"Command exited {result.returncode}\nstdout: {result.stdout}\nstderr: {result.stderr}"
    )
    return result.stdout


def _probe(context, password, *args):
    """Run AUTH_PROBE in the VM as the throwaway account."""
    encoded = base64.b64encode(AUTH_PROBE.encode()).decode()
    loader = f"import base64; exec(base64.b64decode('{encoded}'))"
    command = shlex.join(["sudo", "-n", "-u", LOCAL_USER, "python3", "-I", "-c", loader, *args])
    return _with_password(context, f"cd / && {command}", password)


def _check_denials(context, cursor):
    log = _root(
        context,
        "journalctl --sync && journalctl -b --no-pager -o cat "
        f"--after-cursor={shlex.quote(cursor)}",
    )
    denials = [line for line in log.splitlines() if 'apparmor="DENIED"' in line]
    assert not denials, "AppArmor denials during the scenario:\n" + "\n".join(denials)


@step("Require a Dakota VM for the avahi and password checks")
def require_dakota_vm(context):
    if in_container_lane() or not is_dakota_image(image_under_test(context.config.userdata)):
        context.scenario.skip("Requires a Dakota VM")


@step("AppArmor denials are watched until this scenario has cleaned up")
def watch_denials(context):
    # Profile loads at boot are logged too. Without one, the journal gets no
    # AppArmor records and finding no denials would mean nothing.
    _root(context, """journalctl -b --no-pager -n 1 --grep='apparmor="STATUS"'""")
    tail = _root(context, "journalctl -b --no-pager -n 1 --show-cursor")
    cursor = tail.rpartition("-- cursor: ")[2]
    assert cursor and not re.search(r"\s", cursor), f"No journal cursor in: {tail}"
    # Behave runs cleanups last-in, first-out, so this one runs after all others.
    context.add_cleanup(_check_denials, context, cursor)


@step("avahi-daemon is restarted for this scenario")
def restart_avahi(context):
    units = ("avahi-daemon.socket", "avahi-daemon.service")
    state = {}
    for unit in units:
        shown = _checked(context, f"systemctl show -P LoadState -P ActiveState {unit}")
        load, state[unit] = shown.split()
        assert load == "loaded", (
            f"{unit} is {load}. e2e.yml masks avahi at boot; this check needs a VM without that mask"
        )
    stopped = [unit for unit in units if state[unit] != "active"]
    if stopped:
        context.add_cleanup(_root, context, f"systemctl stop {' '.join(stopped)}")
    _root(context, "systemctl restart avahi-daemon.service")


@step('Every avahi-daemon process runs as "{label}"')
def avahi_label(context, label):
    # The daemon keeps a second process as its chroot helper.
    labels = _root(
        context,
        "set -e; pids=$(pgrep -x avahi-daemon); for p in $pids; do cat /proc/$p/attr/current; done",
    ).splitlines()
    assert labels and set(labels) == {label}, f"Expected only '{label}', got {labels}"


@step("A service published over mDNS can be browsed and its host resolved")
def mdns_browse_and_resolve(context):
    name = f"aa-{secrets.token_hex(4)}"
    # Publishing is asynchronous, so browse until the service shows up.
    found = _checked(
        context,
        f"avahi-publish -s {name} {MDNS_TYPE} 4242 >/dev/null & pub=$!; trap 'kill $pub' EXIT; "
        "for i in 1 2 3 4 5 6 7 8 9 10; do "
        f"timeout 5 avahi-browse -rpt {MDNS_TYPE} | grep '^=;.*;{name};' && exit 0; sleep 1; "
        "done; exit 1",
        timeout=90,
    )
    # =;interface;protocol;name;type;domain;host;address;port;txt
    fields = found.splitlines()[0].split(";")
    host, address, port = fields[6:9]
    ipaddress.ip_address(address)
    assert port == "4242", f"Unexpected port in: {found}"
    # avahi-resolve exits 0 on failure too, so check what it printed.
    resolved = _checked(context, f"timeout 20 avahi-resolve -n {shlex.quote(host)}").split()
    assert len(resolved) == 2 and resolved[0] == host, f"Could not resolve {host}: {resolved}"
    ipaddress.ip_address(resolved[1].partition("%")[0])


@step('AppArmor profile "{name}" is loaded in enforce mode')
def profile_enforced(context, name):
    loaded = _root(context, "cat /sys/kernel/security/apparmor/profiles").splitlines()
    found = [line for line in loaded if line.rpartition(" (")[0] == name]
    assert found == [f"{name} (enforce)"], f"Expected {name} in enforce mode, found {found}"


def _remove_local_user(context):
    # su may have opened a login session, whose user manager lingers briefly.
    _root(
        context,
        f"getent -s files passwd {LOCAL_USER} >/dev/null || exit 0; "
        f"loginctl terminate-user {LOCAL_USER} 2>/dev/null; "
        f"for i in $(seq 20); do userdel {LOCAL_USER} && exit 0; sleep 1; done; exit 1",
    )


@step("A throwaway administrator account with a password exists")
def create_local_user(context):
    _remove_local_user(context)
    context.add_cleanup(_remove_local_user, context)
    context.auth_password = secrets.token_urlsafe(18)
    # Dakota's su and sudo both require the caller to be in wheel.
    _root(context, f"useradd --no-create-home --home-dir /nonexistent --groups wheel {LOCAL_USER}")
    script = f"IFS= read -r pw && printf '%s:%s\\n' {LOCAL_USER} \"$pw\" | chpasswd"
    _with_password(context, f"sudo -n bash -c {shlex.quote(script)}", context.auth_password)


@step('unix_chkpwd runs as "{label}"')
def unix_chkpwd_label(context, label):
    # Hold its input open so that it waits, and read its label meanwhile. Its
    # output must not be a file or socket the profile would deny.
    out = _root(
        context,
        f"sleep 5 | unix_chkpwd {LOCAL_USER} nonull >/dev/null 2>&1 & pid=$!; "
        "for i in $(seq 40); do "
        "[ \"$(cat /proc/$pid/comm)\" = unix_chkpwd ] && exec cat /proc/$pid/attr/current; "
        "sleep 0.1; done; exit 1",
    )
    assert out == label, f"unix_chkpwd runs as '{out}', expected '{label}'"


def _pam_result(context, password):
    out = _probe(context, password, "pam")
    match = re.fullmatch(r"uid=(\d+) pam=(\d+)", out.strip())
    assert match and match[1] != "0", f"Expected a PAM result from a non-root user, got: {out}"
    return int(match[2])


@step("pam_unix accepts the account's password without root")
def pam_accepts(context):
    # Only root can read /etc/shadow, so success proves unix_chkpwd did.
    rc = _pam_result(context, context.auth_password)
    assert rc == PAM_SUCCESS, f"pam_authenticate returned {rc} for the right password"


@step("pam_unix refuses a wrong password")
def pam_refuses(context):
    rc = _pam_result(context, secrets.token_urlsafe(18))
    assert rc == PAM_AUTH_ERR, f"pam_authenticate returned {rc} for a wrong password"


def _assert_password_command(context, *argv):
    lines = _probe(context, context.auth_password, "tty", *argv).split()
    assert "prompted=True" in lines and "exit=0" in lines, f"{argv[0]} failed: {lines}"
    return lines


@step("sudo-rs asks for the account's password and runs a command as root")
def sudo_with_password(context):
    version = _checked(context, "sudo --version 2>&1")
    assert "sudo-rs" in version, f"sudo is not sudo-rs: {version}"
    # -k ignores a cached login, so the password is always asked for.
    lines = _assert_password_command(context, "sudo", "-k", "/bin/sh", "-c", "echo ran-as=$(id -u)")
    assert "ran-as=0" in lines, f"sudo did not run the command as root: {lines}"


@step("su asks for the account's password and runs a command")
def su_with_password(context):
    lines = _assert_password_command(context, "su", LOCAL_USER, "-c", "echo ran-as=$(id -un)")
    assert f"ran-as={LOCAL_USER}" in lines, f"su did not run the command: {lines}"


def _homectl(context, verb, variable, password, options=""):
    # A refused password makes homectl wait for another one, hence the timeout.
    script = (
        f"IFS= read -r {variable} && export {variable} && "
        f"exec timeout 120 homectl {verb} {HOMED_USER} {options} </dev/null 2>&1"
    )
    _with_password(context, f"sudo -n bash -c {shlex.quote(script)}", password, timeout=150)


def _remove_homed_user(context):
    _root(
        context,
        f"userdbctl user {HOMED_USER} >/dev/null 2>&1 || exit 0; "
        f"for i in $(seq 10); do timeout 30 homectl remove {HOMED_USER} </dev/null && exit 0; "
        "sleep 1; done; exit 1",
        timeout=360,
    )


@step("A throwaway systemd-homed account accepts its password")
def homectl_authenticate(context):
    password = secrets.token_urlsafe(18)
    _remove_homed_user(context)
    context.add_cleanup(_remove_homed_user, context)
    _homectl(
        context, "create", "NEWPASSWORD", password,
        "--storage=directory --enforce-password-policy=no",
    )
    _homectl(context, "authenticate", "PASSWORD", password)

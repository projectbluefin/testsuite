"""Throwaway podman probe (spike/homed-dryrun, never merged).

Runs on Dakota and Utah (``@common @bluefin``, like common_container.feature),
in the last feature file of the common suite (``zz_podman_probe.feature``). It
answers the questions that hold package TS-05 (audit/gaps.md) with real output,
as the SSH test user and without any network use (no image pull; every
``podman run`` uses ``--network=none`` and a root filesystem already on the
machine):

- the user and system ``podman.socket`` / ``podman.service`` states, read
  first. common_portals.feature runs earlier and its "podman user socket"
  scenario makes environment.py run ``sudo loginctl enable-linger`` and
  ``systemctl --user start podman.socket``, so ``is-active`` may show the
  harness's start; the unit timestamps and the journal lines recorded beside
  it show who started the socket and when. ``is-enabled`` is not changed by a
  start;
- ``podman --version``; ``podman info`` as JSON, and from it the graph driver,
  graph root, run root, rootless, cgroup manager and version, OCI runtime and
  registries, plus the Go-template forms a corrected feature would use;
- the containers configuration files (system and user level);
- ``podman run --rm --network=none --rootfs ...`` in several forms: a minimal
  root filesystem copied from the machine's own ``true`` and ``echo`` with their
  libraries, one with a statically linked binary if the machine has one, the
  host root (TS-05's exact command), the host root read-only, and the host root
  as an overlay (``/:O``);
- ``podman --remote info`` with the user socket as found, with it stopped and
  with it started, then the units put back as found;
- ``podman images`` / ``ps -a`` / ``volume ls`` / ``pod ps`` before and after;
- ``distrobox --version`` and ``distrobox list``;
- how long each step took.

Every command is echoed as ``$ cmd``, followed by its output and
``[exit N] [seconds]``, and runs under a timeout. A failing command is
recorded and never stops the rest; the step never raises, so the scenario
passes whenever it ran. Whatever happens, a final clean-up removes the
probe's temporary directory under /var/tmp and puts the user units back in
the state the probe found them in. The record is written to
``podman-probe.txt`` in the results directory and beside
``results/results.json`` (the uploaded ``e2e-results-...-common`` artifact),
and printed between ``===== BEGIN podman-probe.txt =====`` and
``===== END podman-probe.txt =====``.
"""

import json
import os
import re
import shlex
import subprocess
import time
import traceback

from behave import step

from tests.shared.results_dir import resolve_results_dir
from tests.shared.ssh_steps import run_ssh

_OUTPUT_NAME = "podman-probe.txt"
_LOG_PREFIX = "podman-probe"
_PROBE_BUDGET_S = 15 * 60  # sections after this are skipped; clean-up always runs
_RUN_TIMEOUT_S = 90  # inside the VM, for each podman run
_MARK = "hmprobe-podman-ok"
_UNITS = ("podman.socket", "podman.service")
_TMPDIR_RE = re.compile(r"/var/tmp/podman-probe\.[A-Za-z0-9]{6,}")
_SKIP_FILES = r"*auth.json|*.key|*.pem|*credentials*|*token*"
_STATIC_ARGS = {"catatonit": "--version", "ldconfig": "--version", "busybox": f"echo {_MARK}",
                "toybox": f"echo {_MARK}"}
_INFO_FACTS = (
    ("podman version", ("version", "Version")),
    ("API version", ("version", "APIVersion")),
    ("graph driver", ("store", "graphDriverName")),
    ("graph root", ("store", "graphRoot")),
    ("run root", ("store", "runRoot")),
    ("graph options", ("store", "graphOptions")),
    ("graph status", ("store", "graphStatus")),
    ("storage config file", ("store", "configFile")),
    ("image store", ("store", "imageStore")),
    ("transient store", ("store", "transientStore")),
    ("rootless", ("host", "security", "rootless")),
    ("cgroup manager", ("host", "cgroupManager")),
    ("cgroup version", ("host", "cgroupVersion")),
    ("cgroup controllers", ("host", "cgroupControllers")),
    ("OCI runtime", ("host", "ociRuntime")),
    ("conmon", ("host", "conmon")),
    ("network backend", ("host", "networkBackend")),
    ("rootless network command", ("host", "rootlessNetworkCmd")),
    ("registries", ("registries",)),
    ("service is remote", ("host", "serviceIsRemote")),
    ("remote socket", ("host", "remoteSocket")),
    ("id mappings", ("host", "idMappings")),
    ("security", ("host", "security")),
    ("distribution", ("host", "distribution")),
    ("kernel", ("host", "kernel")),
)
_TEMPLATES = (
    "{{.Store.GraphDriverName}}",
    "{{.Store.GraphRoot}}",
    "{{.Store.RunRoot}}",
    "{{.Host.Security.Rootless}}",
    "{{.Host.CgroupManager}} {{.Host.CgroupsVersion}}",
    "{{.Host.OCIRuntime.Name}}",
    "{{.Host.RemoteSocket.Path}} {{.Host.RemoteSocket.Exists}}",
    "{{.Host.ServiceIsRemote}}",
    "{{.Version.Version}}",
)
_CONFIG_NAMES = ("storage.conf", "containers.conf", "registries.conf", "policy.json")
_CONFIG_DIRS = ("/etc/containers", "/usr/share/containers", "$HOME/.config/containers")
_DROPIN_DIRS = ("registries.conf.d", "containers.conf.d", "storage.conf.d", "registries.d")

# Prints each named file's non-comment lines; never prints a file that may hold credentials.
_SHOW_FILES = (
    "show() { for f in \"$@\"; do case \"$f\" in " + _SKIP_FILES + ") echo \"--- $f: skipped (may hold credentials)\"; "
    "continue;; esac; if [ -f \"$f\" ]; then echo \"--- $f ($(stat -c '%s bytes, %U:%G %a' \"$f\"); non-comment lines)\"; "
    "grep -vE '^[[:space:]]*(#|$)' \"$f\" | head -n 150; elif [ -e \"$f\" ]; then echo \"--- $f: not a regular file\"; "
    "else echo \"--- $f: absent\"; fi; done; }; "
)

# Builds the probe's root filesystems under a new /var/tmp/podman-probe.XXXXXX:
# dyn/ holds the machine's own true and echo with every library ldd names, at
# the same paths; static/ holds one statically linked binary, if one exists.
_BUILD_ROOTFS = r'''
D=$(mktemp -d /var/tmp/podman-probe.XXXXXX) || exit 1
echo "dir=$D"
R="$D/dyn"
mkdir -p "$R/dev" "$R/proc" "$R/sys" "$R/etc" "$R/tmp" "$R/run" || exit 1
libdirs=""
for b in true echo; do
  p=$(type -P "$b") || { echo "no $b binary"; continue; }
  mkdir -p "$R$(dirname "$p")" && cp -L "$p" "$R$p" && echo "binary $b=$p (real file $(readlink -f "$p"))"
  for lib in $(ldd "$(readlink -f "$p")" 2>/dev/null | grep -oE '/[^ ]+'); do
    mkdir -p "$R$(dirname "$lib")" && cp -Ln "$lib" "$R$lib" && libdirs="$libdirs:$(dirname "$lib")" && echo "  library $lib"
  done
done
echo "ldpath=$(printf '%s' "${libdirs#:}" | tr ':' '\n' | sort -u | paste -sd: -)"
S="$D/static"
mkdir -p "$S/dev" "$S/proc" "$S/sys" "$S/etc" "$S/tmp" "$S/run"
found=""
for c in /usr/libexec/podman/catatonit /usr/libexec/catatonit/catatonit /usr/bin/catatonit /usr/sbin/ldconfig /sbin/ldconfig /usr/bin/busybox /usr/sbin/busybox /usr/bin/toybox; do
  [ -x "$c" ] || continue
  out=$(ldd "$c" 2>&1)
  echo "static candidate $c: ldd says: $(printf '%s' "$out" | head -n 1)"
  case "$out" in *"not a dynamic executable"*|*"statically linked"*) found=$c; break;; esac
done
if [ -n "$found" ]; then cp -L "$found" "$S/$(basename "$found")" && echo "static=$(basename "$found")"; else echo "static=none"; fi
find "$D" -mindepth 1 \( -type f -o -type l \) -printf '%P %s bytes\n' | sort
du -sh "$D"
'''


def output_dirs(context) -> list:
    """Every directory podman-probe.txt is written to.

    The common suite runs behave on the runner with ``--outfile
    results/results.json`` and no TESTSUITE_RESULTS_DIR, so
    resolve_results_dir() gives /tmp/results, which the workflow never
    uploads. The directory of the JSON outfile is the uploaded one.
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


def dig(data, path):
    for key in path:
        if not isinstance(data, dict) or key not in data:
            return "(absent)"
        data = data[key]
    return data


class PodmanProbe:
    def __init__(self, context):
        self.context = context
        self.lines = []
        self.started = time.monotonic()
        self.deadline = self.started + _PROBE_BUDGET_S
        self.dirs = output_dirs(context)
        self.timings = []
        self.current = None
        self.tmpdir = None
        self.found = {}
        self.forms = []
        self.snapshots = {}
        self.facts = []

    # -- recording --

    def out(self, text: str = "") -> None:
        self.lines.append(text)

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

    def close_section(self) -> None:
        if self.current is not None:
            name, began = self.current
            self.timings.append((name, time.monotonic() - began))
            self.current = None

    def section(self, name: str) -> None:
        self.close_section()
        self.current = (name, time.monotonic())
        self.out("")
        self.out(f"=== {name}")
        print(f"{_LOG_PREFIX}: {name} (t+{time.monotonic() - self.started:.0f}s)", flush=True)
        self.save()

    # -- running --

    def run(self, cmd: str, timeout: int = 60, cleanup: bool = False):
        """Run ``cmd`` in the VM as the test user and record it. Never raises. Returns (stdout, rc)."""
        self.out(f"$ {cmd}")
        if not cleanup and time.monotonic() > self.deadline:
            self.out("[skipped: the probe's time budget is used up]")
            return "", None
        started = time.monotonic()
        out, rc, err = "", None, ""
        try:
            out, rc = run_ssh(self.context, cmd, timeout=timeout + 30)
            result = getattr(self.context, "last_ssh_result", None)
            err = ((getattr(result, "stderr", "") or "") if result is not None else "").strip()
        except subprocess.TimeoutExpired:
            err = f"runner-side timeout after {timeout + 30}s"
        except Exception as exc:  # noqa: BLE001
            err = f"probe error: {type(exc).__name__}: {exc}"
        if out:
            self.out(out)
        if err:
            self.out("\n".join(f"[stderr] {line}" for line in err.splitlines()))
        self.out(f"[exit {rc}] [{time.monotonic() - started:.2f}s]")
        return out or "", rc

    def unit_states(self, label: str, cleanup: bool = False) -> dict:
        states = {}
        for unit in _UNITS:
            out, _ = self.run(f"systemctl --user is-active {unit}", cleanup=cleanup)
            states[unit] = (out.strip().splitlines() or ["?"])[-1]
        self.note(f"user units {label}: " + ", ".join(f"{u}={s}" for u, s in states.items()))
        return states

    def remote_info(self, label: str) -> None:
        self.note(f"podman --remote info, {label}")
        self.run("timeout 60 podman --remote info --format '{{.Host.ServiceIsRemote}}'", timeout=60)
        self.run("timeout 60 podman --remote info --format '{{.Version.Version}} {{.Host.RemoteSocket.Path}}'", timeout=60)

    # -- sections --

    def run_all(self) -> None:
        for section in (self.header, self.units_as_found, self.version_and_info, self.config_files,
                        self.snapshot_before, self.rootfs_runs, self.user_socket, self.snapshot_after,
                        self.distrobox):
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
        try:
            self.summary()
        except Exception:  # noqa: BLE001
            self.out("[probe error in the summary]")
            self.out(traceback.format_exc())

    def header(self) -> None:
        image = os.environ.get("BASE_IMAGE") or os.environ.get("IMAGE") or "unknown"
        self.out(f"# {_LOG_PREFIX} image={image} composed_image={os.environ.get('IMAGE', '')}")
        self.out(f"# {_LOG_PREFIX} written to: {', '.join(os.path.join(d, _OUTPUT_NAME) for d in self.dirs)}")
        self.out(f"# {_LOG_PREFIX} time budget {_PROBE_BUDGET_S}s; every command: '$ cmd', output, '[exit N] [seconds]'")
        self.note("everything runs as the SSH test user with the common suite's session environment "
                  "(XDG_RUNTIME_DIR, DBUS_SESSION_BUS_ADDRESS); nothing pulls an image or uses the network")

    def units_as_found(self) -> None:
        self.section("1. podman units as found (read before this probe runs any podman command)")
        self.run("date -u; id; echo \"HOME=$HOME XDG_RUNTIME_DIR=$XDG_RUNTIME_DIR\"; "
                 ". /etc/os-release; echo \"ID=$ID IMAGE_ID=${IMAGE_ID:-} VERSION_ID=${VERSION_ID:-}\"; uname -r")
        for unit in _UNITS:
            self.run(f"systemctl --user is-enabled {unit}")
            out, _ = self.run(f"systemctl --user is-active {unit}")
            self.found[unit] = (out.strip().splitlines() or ["?"])[-1]
        for unit in _UNITS:
            self.run(f"systemctl is-enabled {unit}")
            self.run(f"systemctl is-active {unit}")
        self.note("as found: " + ", ".join(f"user {u}={s}" for u, s in self.found.items()))
        props = ("Id,LoadState,UnitFileState,UnitFilePreset,ActiveState,SubState,ActiveEnterTimestamp,"
                 "InactiveExitTimestamp,StateChangeTimestamp,FragmentPath,Listen,Triggers,TriggeredBy")
        self.run(f"systemctl --user show {' '.join(_UNITS)} -p {props}")
        self.run(f"systemctl show {' '.join(_UNITS)} -p {props}")
        self.note("who started the user socket, and when: the user manager's start, the socket's own journal, "
                  "and the harness's sudo lines (environment.py runs 'sudo loginctl enable-linger <user>; "
                  "systemctl --user start podman.socket' before common_portals' podman socket scenario)")
        self.run("systemctl show \"user@$(id -u).service\" -p ActiveEnterTimestamp; systemctl show -p UserspaceTimestamp")
        self.run("loginctl show-user \"$(id -un)\" -p Linger -p State -p Sessions 2>&1; ls -la /var/lib/systemd/linger 2>&1")
        self.run("journalctl --user -b --no-pager -o short-precise -u podman.socket -u podman.service 2>&1 | tail -n 30")
        self.run("journalctl --user -b --no-pager -o short-precise 2>&1 | grep -i podman | head -n 20")
        self.run("sudo -n journalctl -b --no-pager -o short-precise 2>&1 | grep -E 'COMMAND=.*(enable-linger|podman)' | tail -n 10")
        self.run("systemctl --user list-unit-files 'podman*' --no-pager 2>&1; systemctl list-unit-files 'podman*' --no-pager 2>&1")
        self.run("grep -rsn podman /usr/lib/systemd/user-preset /etc/systemd/user-preset /usr/lib/systemd/system-preset "
                 "/etc/systemd/system-preset; echo grep_rc=$?")
        self.run("ls -la /etc/systemd/user/sockets.target.wants /usr/lib/systemd/user/sockets.target.wants "
                 "\"$HOME/.config/systemd/user/sockets.target.wants\" 2>&1")
        self.run("systemctl --user cat podman.socket podman.service 2>&1 | head -n 60")

    def version_and_info(self) -> None:
        self.section("2. podman version, podman info and the facts a corrected feature would pin")
        self.run("for c in podman conmon crun runc fuse-overlayfs slirp4netns pasta netavark aardvark-dns catatonit "
                 "newuidmap newgidmap distrobox; do printf '%-16s %s\\n' \"$c\" \"$(command -v \"$c\" || echo '(not found)')\"; done")
        self.run("podman --version")
        out, rc = self.run("timeout 120 podman info --format json", timeout=120)
        try:
            info = json.loads(out)
        except ValueError:
            info = None
            self.note(f"podman info --format json did not give JSON (exit {rc})")
        if isinstance(info, dict):
            self.note("facts from podman info --format json:")
            for label, path in _INFO_FACTS:
                value = dig(info, path)
                line = f"{label:26} {json.dumps(value, sort_keys=True)}"
                self.out(line)
                self.facts.append(line)
        self.note("the Go-template forms a corrected feature would use")
        for template in _TEMPLATES:
            self.run(f"timeout 60 podman info --format {shlex.quote(template)}", timeout=60)
        self.run("grep -H \"^$(id -un):\" /etc/subuid /etc/subgid 2>&1; ls -l /usr/bin/newuidmap /usr/bin/newgidmap 2>&1; "
                 "getcap /usr/bin/newuidmap /usr/bin/newgidmap 2>&1")
        self.run("timeout 60 podman unshare cat /proc/self/uid_map /proc/self/gid_map", timeout=60)

    def config_files(self) -> None:
        self.section("3. containers configuration files (system and user level)")
        self.run("ls -la " + " ".join(f'"{d}"' for d in _CONFIG_DIRS) + " 2>&1")
        self.run("find " + " ".join(f'"{d}"' for d in _CONFIG_DIRS) + " -maxdepth 2 \\( -type f -o -type l \\) 2>/dev/null | sort")
        for d in _CONFIG_DIRS:
            self.run(_SHOW_FILES + "show " + " ".join(f'"{d}/{n}"' for n in _CONFIG_NAMES))
        for d in _CONFIG_DIRS:
            globs = " ".join(f'"{d}/{sub}"/*' for sub in _DROPIN_DIRS)
            self.run(_SHOW_FILES + f"for f in {globs}; do [ -e \"$f\" ] && show \"$f\"; done; true")
        self.run("set=$(env | grep -E '^(CONTAINERS_|CONTAINER_HOST=|DOCKER_HOST=|REGISTRIES_CONFIG_PATH=)' | sed 's/=.*/=<set>/'); "
                 "echo \"${set:-(none of CONTAINERS_*, CONTAINER_HOST, DOCKER_HOST, REGISTRIES_CONFIG_PATH set)}\"")

    def snapshot(self, label: str) -> dict:
        snap = {}
        for key, cmd in (
            ("images", "podman images -a --format '{{.ID}} {{.Repository}}:{{.Tag}}'"),
            ("containers", "podman ps -a --format '{{.ID}} {{.Names}} {{.Image}}'"),
            ("volumes", "podman volume ls --format '{{.Name}}'"),
            ("pods", "podman pod ps --format '{{.ID}} {{.Name}}'"),
        ):
            out, rc = self.run(f"timeout 60 {cmd}", timeout=60)
            snap[key] = (out.strip(), rc)
        self.run("timeout 60 podman images -a; timeout 60 podman ps -a", timeout=120)
        self.snapshots[label] = snap
        return snap

    def snapshot_before(self) -> None:
        self.section("4. images, containers, volumes and pods before the runs")
        self.snapshot("before")

    def host_marks(self) -> str:
        out, _ = self.run("stat -c '%n %s %Y' / /etc /etc/hosts /etc/hostname /etc/resolv.conf 2>&1; "
                          "ls -la /.containerenv /run/.containerenv /etc/.containerenv 2>&1")
        return out

    def rootfs_runs(self) -> None:
        self.section("5. podman run --rootfs with root filesystems already on the machine (no network)")
        self.run("timeout 60 podman unshare true", timeout=60)
        out, rc = self.run(_BUILD_ROOTFS)
        values = dict(re.findall(r"^(dir|ldpath|static)=(.*)$", out, re.M))
        binaries = dict(re.findall(r"^binary (true|echo)=(\S+)", out, re.M))
        tmpdir = values.get("dir", "").strip()
        if _TMPDIR_RE.fullmatch(tmpdir):
            self.tmpdir = tmpdir
        else:
            self.note(f"the root filesystems were not built (exit {rc}); only the host-root forms run")
        true_path = binaries.get("true", "/usr/bin/true")
        echo_path = binaries.get("echo", "/usr/bin/echo")
        base = f"timeout {_RUN_TIMEOUT_S} podman run --rm --network=none"
        forms = []
        if self.tmpdir and "true" in binaries:
            ld = shlex.quote(f"LD_LIBRARY_PATH={values.get('ldpath', '')}")
            dyn = shlex.quote(f"{self.tmpdir}/dyn")
            forms.append(("A. minimal root fs (own true + libraries)", f"{base} --env {ld} --rootfs {dyn} {true_path}", None))
            if "echo" in binaries:
                forms.append(("B. minimal root fs, print a line", f"{base} --env {ld} --rootfs {dyn} {echo_path} {_MARK}", _MARK))
        static = values.get("static", "none").strip()
        if self.tmpdir and static and static != "none":
            args = _STATIC_ARGS.get(static, "--version")
            forms.append((f"C. root fs with one static binary ({static} {args})",
                          f"{base} --rootfs {shlex.quote(self.tmpdir + '/static')} /{static} {args}",
                          _MARK if _MARK in args else None))
        forms += [
            ("D. host root, TS-05's exact command", f"{base} --rootfs / /usr/bin/true", None),
            ("E. host root, print a line", f"{base} --rootfs / {echo_path} {_MARK}", _MARK),
            ("F. host root read-only, print a line", f"{base} --read-only --rootfs / {echo_path} {_MARK}", _MARK),
            ("G. host root as an overlay (/:O), print a line", f"{base} --rootfs /:O {echo_path} {_MARK}", _MARK),
        ]
        before = self.host_marks()
        for label, cmd, mark in forms:
            self.note(f"form {label}")
            out, rc = self.run(cmd, timeout=_RUN_TIMEOUT_S)
            worked = rc == 0 and (mark is None or mark in out)
            self.forms.append(f"{label}: exit {rc}, {'WORKED' if worked else 'did not work'}  [{cmd}]")
        after = self.host_marks()
        self.note("host root, /etc and the files podman binds into a container: "
                  + ("unchanged by the runs" if before == after else "CHANGED during the runs (see the two records above)"))
        self.run("timeout 60 podman ps -a --format '{{.ID}} {{.Names}} {{.Status}}'", timeout=60)

    def user_socket(self) -> None:
        self.section("6. podman --remote with the user socket as found, stopped and started; then back as found")
        self.run("ls -la \"$XDG_RUNTIME_DIR/podman\" 2>&1")
        self.unit_states("now (start of this section)")
        self.remote_info("with the user socket as found")
        self.unit_states("after the first --remote call")
        if self.found.get("podman.socket") == "active":
            self.note("found active: stop it to see --remote without a socket, then start it again")
            self.run("systemctl --user stop podman.socket podman.service 2>&1")
            self.unit_states("after stop")
            self.remote_info("with the user socket stopped")
            self.run("systemctl --user start podman.socket 2>&1")
            self.unit_states("after start")
            self.remote_info("after systemctl --user start podman.socket")
        else:
            self.note("found not active: start it, call --remote, then stop it again")
            self.run("systemctl --user start podman.socket 2>&1")
            self.unit_states("after start")
            self.remote_info("after systemctl --user start podman.socket")
            self.run("systemctl --user stop podman.socket podman.service 2>&1")
            self.unit_states("after stop")
        self.restore_units()
        for unit in _UNITS:
            self.run(f"systemctl --user is-enabled {unit}")

    def restore_units(self, cleanup: bool = False) -> None:
        """Put the user units back as found; podman.service first gets 15 s to exit on its own."""
        if not self.found:
            return
        now = self.unit_states("before putting them back", cleanup=cleanup)
        want_socket = self.found.get("podman.socket")
        if want_socket == "active" and now.get("podman.socket") != "active":
            self.run("systemctl --user start podman.socket 2>&1", cleanup=cleanup)
        elif want_socket != "active" and now.get("podman.socket") == "active":
            self.run("systemctl --user stop podman.socket podman.service 2>&1", cleanup=cleanup)
        want_service = self.found.get("podman.service")
        if want_service != "active":
            self.run("for i in $(seq 1 15); do systemctl --user is-active -q podman.service || break; sleep 1; done; "
                     "systemctl --user is-active -q podman.service && systemctl --user stop podman.service 2>&1; "
                     "systemctl --user is-active podman.service", timeout=40, cleanup=cleanup)
        final = self.unit_states("after putting them back", cleanup=cleanup)
        same = all(final.get(u) == self.found.get(u) or (self.found.get(u) != "active" and final.get(u) != "active")
                   for u in _UNITS)
        self.note(f"back as found: {'yes' if same else 'NO'} (found {self.found}, now {final})")

    def snapshot_after(self) -> None:
        self.section("7. images, containers, volumes and pods after the runs")
        after = self.snapshot("after")
        before = self.snapshots.get("before", {})
        for key in after:
            self.note(f"{key}: {'same as before' if before.get(key) == after[key] else 'DIFFERENT from before'}")

    def distrobox(self) -> None:
        self.section("8. distrobox")
        self.run("command -v distrobox; distrobox --version 2>&1")
        self.run("timeout 60 distrobox list </dev/null 2>&1", timeout=60)

    def cleanup(self) -> None:
        self.section("clean-up: the probe's temporary root filesystems, and the user units back as found")
        if self.tmpdir and _TMPDIR_RE.fullmatch(self.tmpdir):
            q = shlex.quote(self.tmpdir)
            self.run(f"rm -rf -- {q} 2>&1 || timeout 60 podman unshare rm -rf -- {q} 2>&1; "
                     f"if test -e {q}; then echo still there: {q}; else echo removed: {q}; fi", timeout=90, cleanup=True)
        self.run("ls -d /var/tmp/podman-probe.* 2>&1", cleanup=True)
        self.restore_units(cleanup=True)

    def summary(self) -> None:
        self.close_section()
        self.out("")
        self.out("=== summary")
        self.note("time per section (seconds)")
        for name, seconds in self.timings:
            self.out(f"{seconds:8.1f}  {name}")
        self.note("podman info facts")
        for line in self.facts:
            self.out(line)
        self.note("podman run --rootfs forms")
        for line in self.forms:
            self.out(line)
        self.note(f"user units as found: {self.found}")


@step("the podman probe records podman, its storage, its user socket and distrobox")
def podman_probe_records(context) -> None:
    probe = None
    try:
        probe = PodmanProbe(context)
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

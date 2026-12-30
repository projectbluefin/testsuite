"""Distrobox 2 and Podman workflow checks for the dx suite (Dakota only).

Each step sends one bash script over SSH. A script that creates something
defines ``undo``, which its exit trap runs whether the check passed or not. No
script pulls an image: Podman builds from an empty one, and the Distrobox check
is gated on its image being cached already.
"""

import shlex
import subprocess
from uuid import uuid4

from behave import step

from tests.shared.ssh_config import ssh_argv

# Every slow command in a script has its own ``timeout``, and their sum stays
# below the SSH timeout, so a hang still ends with the teardown on the VM.
_PRELUDE = r"""
set -euo pipefail
export LC_ALL=C
fail() { echo "FAIL: $*"; exit 1; }
undo() { :; }
finish() {
    rc=$?
    set +e
    undo || { echo "FAIL: teardown left something behind"; rc=1; }
    exit "$rc"
}
trap finish EXIT
"""

# Upstream's `make install` layout, as built by Dakota's distrobox element: one
# binary, a link per version 1 command name, and three real helper scripts that
# boxes made by the shell version bind-mount from the host.
_CLI = r"""
binary=$(command -v distrobox) || fail "distrobox is not on PATH"
version=$(timeout 30 distrobox --version) || fail "distrobox --version failed"
[[ $version == "distrobox version 2."* ]] || fail "expected Distrobox 2, got: $version"
dir=$(dirname "$binary")
for sub in assemble create enter ephemeral generate-entry list ls rm stop upgrade; do
    link=$dir/distrobox-$sub
    [ -L "$link" ] || fail "$link is not a symlink"
    [ "$(readlink -f "$link")" = "$(readlink -f "$binary")" ] || fail "$link does not lead to $binary"
    help=$(timeout 30 "$link" --help 2>&1) || fail "$link --help failed: $help"
    command=$sub
    if [ "$sub" = ls ]; then command=list; fi
    grep -qF "distrobox $command" <<<"$help" || fail "$link does not run 'distrobox $command': $help"
done
for helper in init export host-exec; do
    file=$dir/distrobox-$helper
    [ -f "$file" ] && [ ! -L "$file" ] && [ -x "$file" ] || fail "$file is not an executable file"
done
"""

# The image holds only bash and its libraries, copied from the host. RUN makes
# the build start a container, and the run writes back through a bind mount.
_PODMAN = r"""
image=localhost/$name:latest
work=
undo() {
    failed=0
    podman rm -f --ignore "$name" >/dev/null || failed=1
    podman rmi --ignore "$image" >/dev/null || failed=1
    if podman container exists "$name"; then failed=1; fi
    if podman image exists "$image"; then failed=1; fi
    if [ -n "$work" ]; then rm -rf "$work" || failed=1; fi
    return "$failed"
}
cd /
store=$(timeout 60 podman info --format '{{.Store.GraphRoot}}')
# On Dakota /home is a bind mount of /var/home, which readlink cannot see through,
# so a path is also under /var when its /var twin is the same directory.
real=$(readlink -m "$store")
[[ $real == /var/* || $real -ef /var$real ]] || fail "Podman stores images in $store, not under /var"
work=$(mktemp -d /var/tmp/testsuite-podman.XXXXXX)
mkdir "$work/context" "$work/data"
shell=$(command -v bash)
libs=$(ldd "$shell" | awk '{for (i=1; i<=NF; i++) if ($i ~ /^\//) print $i}')
cp -L --parents "$shell" $libs "$work/context"
printf 'FROM scratch\nCOPY . /\nRUN ["%s", "-c", "echo built > /built"]\n' "$shell" >"$work/Containerfile"
timeout 180 podman build --pull=never --network=none --layers=false \
    -t "$image" -f "$work/Containerfile" "$work/context" || fail "podman build failed"
timeout 60 podman run --pull=never --rm --name "$name" --network=none -v "$work/data:/data" \
    "$image" "$shell" -c 'echo "$(</built) and ran" >/data/result' || fail "podman run failed"
result=$(cat "$work/data/result")
[ "$result" = "built and ran" ] || fail "the container wrote '$result'"
"""

# /run/.containerenv names the box and does not exist on the host, so reading it
# shows where a command really ran. The export goes to a throwaway directory in
# the home the box shares with the host, not to the user's ~/.local/bin.
_BOX = r"""
exports=
undo() {
    failed=0
    if podman container exists "$name"; then
        timeout 60 distrobox rm --force "$name" </dev/null
        podman rm -f --ignore "$name" >/dev/null || failed=1
    fi
    if podman container exists "$name"; then failed=1; fi
    if [ -n "$exports" ]; then rm -rf "$exports" || failed=1; fi
    return "$failed"
}
cd "$HOME"
in_box() { timeout "$1" distrobox enter --name "$name" -- "${@:2}" </dev/null; }
timeout 300 distrobox create --yes --no-entry --name "$name" --image "$image" </dev/null ||
    fail "distrobox create failed"
# The first entry also sets the box up.
out=$(in_box 600 cat /run/.containerenv) || fail "distrobox enter failed: $out"
grep -qF "name=\"$name\"" <<<"$out" || fail "the command did not run in the box: $out"
exports=$(mktemp -d "$HOME/testsuite-export.XXXXXX")
in_box 120 distrobox-export --bin /usr/bin/cat --export-path "$exports" ||
    fail "distrobox-export failed"
[ -x "$exports/cat" ] || fail "nothing was exported to $exports"
out=$(timeout 120 "$exports/cat" /run/.containerenv </dev/null) || fail "the exported program failed"
grep -qF "name=\"$name\"" <<<"$out" || fail "the exported program did not run in the box: $out"
in_box 120 distrobox-export --bin /usr/bin/cat --export-path "$exports" --delete ||
    fail "removing the export failed"
[ ! -e "$exports/cat" ] || fail "the export is still there after --delete"
"""


def _check(context, body: str, *, root: bool = False, timeout: int = 600, **variables) -> None:
    """Run one check on the VM, as the SSH user or as root; fail with its output."""
    assignments = "".join(f"{key}={shlex.quote(value)}\n" for key, value in variables.items())
    command = f"bash -c {shlex.quote(assignments + _PRELUDE + body)}"
    if root:
        command = f"sudo -n {command}"
    result = subprocess.run(
        ssh_argv(context, quiet=True) + [command],
        capture_output=True,
        text=True,
        timeout=timeout,
    )
    assert result.returncode == 0, (
        f"Container check failed (rc={result.returncode})\n"
        f"stdout: {result.stdout}\nstderr: {result.stderr}"
    )


def _name(kind: str) -> str:
    return f"testsuite-{kind}-{uuid4().hex[:8]}"


@step("Dakota containers: Distrobox 2 and its version 1 command names are installed")
def distrobox_is_installed(context) -> None:
    _check(context, _CLI)


@step("Dakota containers: rootless Podman builds an image and runs it")
def rootless_build_and_run(context) -> None:
    _check(context, _PODMAN, name=_name("rootless"))


@step("Dakota containers: rootful Podman builds an image and runs it")
def rootful_build_and_run(context) -> None:
    _check(context, _PODMAN, root=True, name=_name("rootful"))


@step('Dakota containers: a box from "{image}" can be entered and export a program')
def box_workflow(context, image: str) -> None:
    _check(context, _BOX, timeout=1500, name=_name("box"), image=image)

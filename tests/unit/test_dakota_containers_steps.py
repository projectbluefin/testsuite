"""Tests for the dx suite's Dakota Distrobox and Podman checks.

The check scripts run for real in bash, against fake ``podman`` and
``distrobox`` commands that keep their state in files, so the teardown is
exercised and not just read.
"""

import importlib
import os
import subprocess
import sys
import types
from types import SimpleNamespace
from unittest.mock import patch

import pytest

IMAGE = "registry.fedoraproject.org/fedora-toolbox:latest"

# $STATE/containers and $STATE/images list what exists. BREAK names one
# behaviour to break.
_FAKES = {
    "podman": r"""
forget() { sed -i "\|^$1\$|d" "$2"; }
case "$1 $2" in
  "info "*) echo "${GRAPHROOT:-/var/lib/containers/storage}" ;;
  "build "*)
    while [ "$1" != -t ]; do shift; done
    [ "$BREAK" != build ] || exit 1
    echo "$2" >>"$STATE/images" ;;
  "run "*)
    while [ "$1" != -v ]; do
      [ "$1" != --name ] || name=$2
      shift
    done
    # A failed run, or a failed removal, leaves the container behind.
    case $BREAK in run|rm) echo "$name" >>"$STATE/containers" ;; esac
    [ "$BREAK" != run ] || exit 1
    echo "built and ran" >"${2%:/data}/result" ;;
  "rm -f") [ "$BREAK" = rm ] || forget "$4" "$STATE/containers" ;;
  "rmi --ignore") forget "$3" "$STATE/images" ;;
  "container exists") grep -qxF "$3" "$STATE/containers" ;;
  "image exists") grep -qxF "$3" "$STATE/images" ;;
esac""",
    "distrobox": r"""
case ${0##*/} in
  distrobox-ls) echo "NAME: distrobox list - List distroboxes"; exit ;;
  distrobox-*) sub=${0##*/}; echo "NAME: distrobox ${sub#distrobox-}"; exit ;;
esac
case $1 in
  --version) echo "distrobox version ${VERSION:-2.0.0-rc.5}" ;;
  create)
    while [ "$1" != --name ]; do shift; done
    echo "$2" >>"$STATE/containers"
    [ "$BREAK" != create ] ;;
  rm) [ "$BREAK" = rm ] || sed -i "/^$3\$/d" "$STATE/containers" ;;
  enter)
    name=$3
    shift 4
    [ "$BREAK" != enter ] || exit 1
    if [ "$1" = cat ]; then echo "name=\"$name\""; exit; fi
    [ "$BREAK" != export ] || exit 1
    case " $* " in
      *" --delete "*) rm "$5/cat" ;;
      *) printf '#!/bin/sh\necho %s\n' "'name=\"$name\"'" >"$5/cat"; chmod +x "$5/cat" ;;
    esac ;;
esac""",
    "ldd": "exit 0",
}
_LINKS = ("assemble", "create", "enter", "ephemeral", "generate-entry", "list", "ls",
          "rm", "stop", "upgrade")
_HELPERS = ("init", "export", "host-exec")


def _steps():
    behave = types.ModuleType("behave")
    behave.step = lambda *_a, **_k: (lambda f: f)
    name = "tests.dx.features.steps.dakota_containers_steps"
    qecore = {"qecore": types.ModuleType("qecore"),
              "qecore.common_steps": types.ModuleType("qecore.common_steps")}
    with patch.dict(sys.modules, {"behave": behave, **qecore}):
        sys.modules.pop(name, None)
        return importlib.import_module(name)


@pytest.fixture
def run(tmp_path):
    bin_dir, state, home = tmp_path / "bin", tmp_path / "state", tmp_path / "home"
    for directory in (bin_dir, state, home):
        directory.mkdir()
    for name, body in _FAKES.items():
        path = bin_dir / name
        path.write_text(f"#!/bin/bash\n{body}\n")
        path.chmod(0o755)
    for sub in _LINKS:
        (bin_dir / f"distrobox-{sub}").symlink_to("distrobox")
    for helper in _HELPERS:
        path = bin_dir / f"distrobox-{helper}"
        path.write_text("#!/bin/sh\n")
        path.chmod(0o755)
    (state / "containers").touch()
    (state / "images").touch()

    def _run(body, broken="", **extra):
        steps = _steps()
        env = {"PATH": f"{bin_dir}:{os.environ['PATH']}", "STATE": str(state),
               "HOME": str(home), "BREAK": broken, **extra}
        script = f"name=probe\nimage={IMAGE}\n" + steps._PRELUDE + getattr(steps, body)
        script = script.replace("/var/tmp/", f"{tmp_path}/")
        return subprocess.run(["bash", "-c", script], env=env,
                              capture_output=True, text=True, timeout=60)

    def _left():
        return ((state / "containers").read_text() + (state / "images").read_text(),
                list(home.iterdir()) + list(tmp_path.glob("testsuite-podman.*")))

    _run.bin, _run.left = bin_dir, _left
    return _run


@pytest.mark.parametrize("body", ["_CLI", "_PODMAN", "_BOX"])
def test_a_working_host_passes_and_is_left_clean(run, body):
    result = run(body)
    assert result.returncode == 0, result.stdout + result.stderr
    assert run.left() == ("", [])


@pytest.mark.parametrize("broken, message", [
    ("build", "podman build failed"),
    ("run", "podman run failed"),
])
def test_podman_failures_are_reported_after_teardown(run, broken, message):
    result = run("_PODMAN", broken)
    assert result.returncode == 1
    assert message in result.stdout
    assert run.left() == ("", [])


def test_podman_storage_reached_through_another_path_to_var_passes(run):
    # Dakota bind-mounts /var/home on /home. /run and /var/run are the same kind
    # of pair on any Linux host: one directory whose shorter path hides /var.
    result = run("_PODMAN", GRAPHROOT="/run")
    assert result.returncode == 0, result.stdout + result.stderr


def test_podman_storage_outside_var_fails(run):
    result = run("_PODMAN", GRAPHROOT="/usr/share/containers/storage")
    assert result.returncode == 1
    assert "not under /var" in result.stdout


@pytest.mark.parametrize("broken, message", [
    ("create", "distrobox create failed"),
    ("enter", "distrobox enter failed"),
    ("export", "distrobox-export failed"),
])
def test_box_failures_are_reported_after_teardown(run, broken, message):
    result = run("_BOX", broken)
    assert result.returncode == 1
    assert message in result.stdout
    assert run.left() == ("", [])


@pytest.mark.parametrize("body", ["_PODMAN", "_BOX"])
def test_a_container_that_cannot_be_removed_is_reported(run, body):
    result = run(body, "rm")
    assert result.returncode == 1
    assert "teardown left something behind" in result.stdout


def test_distrobox_1_fails(run):
    result = run("_CLI", VERSION="1.8.2.5")
    assert result.returncode == 1
    assert "expected Distrobox 2" in result.stdout


@pytest.mark.parametrize("name, replacement, message", [
    ("distrobox-enter", None, "is not a symlink"),
    ("distrobox-enter", "distrobox-init", "does not lead to"),
    ("distrobox-init", None, "is not an executable file"),
    ("distrobox-export", "distrobox", "is not an executable file"),
])
def test_a_broken_install_layout_fails(run, name, replacement, message):
    path = run.bin / name
    path.unlink()
    if replacement:
        path.symlink_to(replacement)
    result = run("_CLI")
    assert result.returncode == 1
    assert message in result.stdout


# --- how a step reaches the VM ----------------------------------------------

def _step(name, *args, returncode=0):
    steps = _steps()
    calls = []

    def ssh(argv, **kwargs):
        calls.append((argv[-1], kwargs))
        return SimpleNamespace(returncode=returncode, stdout="FAIL: reason", stderr="")

    with patch.object(steps.subprocess, "run", side_effect=ssh):
        getattr(steps, name)(SimpleNamespace(), *args)
    return calls[0]


def test_only_the_rootful_check_uses_sudo():
    assert _step("rootful_build_and_run")[0].startswith("sudo -n bash -c ")
    assert _step("rootless_build_and_run")[0].startswith("bash -c ")


def test_the_box_check_names_the_cached_image_and_outlasts_its_commands():
    command, kwargs = _step("box_workflow", IMAGE)
    assert f"image={IMAGE}" in command
    assert kwargs["timeout"] == 1500


def test_a_failed_check_fails_the_step_with_its_output():
    with pytest.raises(AssertionError, match="FAIL: reason"):
        _step("distrobox_is_installed", returncode=1)

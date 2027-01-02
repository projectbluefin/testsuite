"""Regression checks for shared E2E workflow setup."""

import re
import stat
import subprocess
from pathlib import Path

import pytest
import yaml


def _workflow(name: str) -> str:
    return (
        Path(__file__).parents[2] / ".github" / "workflows" / name
    ).read_text()


def test_e2e_preserves_image_enabled_extensions():
    workflow = _workflow("e2e.yml")
    local_override = workflow.partition(
        'sudo mkdir -p "${DEP}/etc/dconf/db/local.d"'
    )[2].partition("sudo chroot")[0]

    assert "allow-extension-installation=true" in local_override
    assert "enabled-extensions" not in local_override
    assert "gnome-extensions enable unsafe-mode@bluefin-test" in workflow


def test_e2e_keeps_tailscale_running_with_sufficient_storage():
    workflow = _workflow("e2e.yml")

    assert "fallocate -l 40G disk.raw" in workflow
    assert "systemd.mask=tailscaled.service" not in workflow
    assert "idle-delay 0" in workflow
    assert "lock-enabled false" in workflow
    assert "pkill -x gnome-initial-setup" not in workflow


def test_e2e_disables_the_idle_lock_before_the_slow_setup_steps():
    workflow = _workflow("e2e.yml")
    step = workflow.partition("- name: Wait for desktop session")[2].partition(
        "- name: "
    )[0]

    assert "org.gnome.desktop.session idle-delay 0" in step
    assert "org.gnome.desktop.screensaver lock-enabled false" in step
    for slow_step in ("Install cached Flatpaks in VM", "Load runner container into VM"):
        assert workflow.index("idle-delay 0") < workflow.index(f"- name: {slow_step}")


def test_manual_runs_checkout_the_selected_fork_ref_without_changing_callers():
    reusable = _workflow("e2e.yml")
    manual = _workflow("manual.yml")

    assert 'default: "projectbluefin/testsuite"' in reusable
    assert "repository: ${{ inputs.test_repository }}" in reusable
    assert "test_repository: ${{ github.repository }}" in manual


def test_e2e_composefs_firmware_boot_branch_for_dakota():
    """Dakota is composefs-native with no bootupd, so its lifecycle reboots
    must go through the OVMF firmware path, not direct kernel boot (#1215,
    #1023). The install uses --composefs-backend and a detected composefs
    backend forces FIRMWARE_BOOT=true."""
    workflow = _workflow("e2e.yml")

    # Composefs is detected from the image's install config, and a detected
    # composefs backend forces the firmware-boot path (no bootupd to use). The
    # composefs branch is a fallback after the bootupctl probe, and it sets
    # FIRMWARE_BOOT=true.
    assert "grep -lq composefs-backend /usr/lib/bootc/install/*.toml" in workflow
    composefs_probe = workflow.index("grep -lq composefs-backend /usr/lib/bootc/install/*.toml")
    assert workflow.index("FIRMWARE_BOOT=true", composefs_probe) > composefs_probe
    # dakota's install config names no backend; it sets bootloader = "systemd",
    # which bootc's ostree backend cannot install without bootupd, so that
    # setting marks the image as composefs-only too (run 44928280119).
    probe_line = workflow[composefs_probe:workflow.index("\n", composefs_probe)]
    assert '|| grep -Eq "^[[:space:]]*bootloader[[:space:]]*=[[:space:]]*\\"systemd\\""' in probe_line

    # Composefs images install with --composefs-backend (the ostree backend
    # aborts without it, #1215) plus --bootloader systemd to install systemd-boot.
    assert "--composefs-backend --bootloader systemd" in workflow

    # Deployment discovery is backend-aware. /mnt/root is the physical root
    # (bootc's /sysroot), so composefs paths are relative to it: deployments
    # under state/deploy/<id>, the shared /var under state/os/default/var.
    assert 'DEPLOY_DIR="state/deploy"' in workflow
    assert 'STATE_DIR="state"' in workflow
    assert '="sysroot/' not in workflow
    assert 'DEPLOY_DIR="ostree/deploy/default/deploy"' in workflow
    assert 'D="/mnt/root/${DEPLOY_DIR}/${DEPLOY}"' in workflow
    assert 'VAR="/mnt/root/state/os/default/var"' in workflow

    # The ostree-only direct-boot prep (kernel copy, boot.N symlink) is skipped
    # for composefs only. Ostree firmware boot (utah) still runs it, so the
    # vmlinuz/initramfs.img listing after it keeps working.
    prep = workflow.index("Direct kernel boot prep")
    assert workflow.index('if [[ "${COMPOSEFS}" == "true" ]]; then', prep) < workflow.index("KVER=", prep)
    assert 'ls -lh disk.raw vmlinuz initramfs.img' in workflow
    listing = workflow.index("ls -lh disk.raw vmlinuz initramfs.img")
    assert workflow.rindex('if [[ "${COMPOSEFS}" == "true" ]]; then', 0, listing) > workflow.index("sudo umount /mnt/root", prep)

    # The boot partition is created before it is mounted, searched only for
    # composefs, and unmounted again before the loop device is released.
    loader = workflow.index("ENTRY_ROOTS=(/mnt/root/boot/loader/entries)")
    mkdir = workflow.index("sudo mkdir -p /mnt/boot", loader)
    mount = workflow.index('sudo mount "${LOOP}p2" /mnt/boot', loader)
    umount = workflow.index("sudo umount /mnt/boot", loader)
    assert mkdir < mount < umount < workflow.index('sudo losetup -d "${LOOP}"', loader)


def test_e2e_ci_user_tmpfiles_has_no_recursive_home_relabel():
    # A recursive `Z` on the test home walks the runner's Podman storage on
    # every later boot and trips systemd-tmpfiles SELinux denials (#1205).
    workflow = _workflow("e2e.yml")
    start = workflow.index('"${DEP}/etc/tmpfiles.d/"')
    block = workflow[start:workflow.index("ci-user.conf", start)]
    assert "'Z " not in block and "\\nZ " not in block
    assert "d /var/home/bluefin-test 0700" in block
    assert "d /var/home/bluefin-test/.ssh 0700" in block


def test_target_step_rewrites_the_composefs_origin_with_the_suite_script():
    # The workflow step and steps.py must point a composefs deployment's origin
    # the same way, since --mutate-in-place is ostree-only (run 44931663470).
    import re

    workflow = _workflow("e2e.yml")
    step = workflow[workflow.index("- name: Point the VM at the target image"):]
    step = step[:step.index("\n      - name:", 1)]
    assert 'if [[ "${COMPOSEFS:-false}" == "true" ]]; then' in step
    assert ".status.booted.composefs.verity // empty" in step
    assert "bootc switch --mutate-in-place" in step  # ostree keeps its path
    point = re.search(r"POINT='(.*)'\n", step).group(1)

    steps = (Path(__file__).resolve().parents[2] / "tests/lifecycle/features/steps/steps.py").read_text()
    body = re.search(r"COMPOSEFS_POINT_ORIGIN = \((.*?)\n\)", steps, re.S).group(1)
    assert point == "".join(re.findall(r"'((?:[^'\\]|\\.)*)'", body)).replace("\\\\", "\\")


def test_composefs_runs_mask_uupd_and_tell_the_runner_the_backend():
    # dakota's uupd staged the target before the suite ran, so every upgrade
    # found "Update already staged" (run 44934532807). Ostree keeps its args.
    workflow = _workflow("e2e.yml")
    guard = workflow.index('KERNEL_ARGS="${KERNEL_ARGS} systemd.mask=uupd.timer systemd.mask=uupd.service"')
    assert workflow.rindex('if [[ "${COMPOSEFS}" == "true" ]]; then', 0, guard) > workflow.index("KERNEL_ARGS=\"root=UUID=")
    assert guard < workflow.index('echo "KERNEL_ARGS=${KERNEL_ARGS}" >> "$GITHUB_ENV"')
    # Both behave invocations receive the backend.
    assert workflow.count('-e COMPOSEFS="${COMPOSEFS:-false}"') == 1
    assert workflow.count('-e COMPOSEFS=\\"${COMPOSEFS:-false}\\"') == 1


def test_chairlift_guest_prep_touches_no_other_suite():
    # #1326: Homebrew setup, a throwaway password and the Homebrew-folder
    # drop-in, for the chairlift suite only. Every added command sits inside
    # this guard, so every other suite's guest is prepared exactly as before.
    workflow = _workflow("e2e.yml")
    guard = 'if [[ "${SUITE_DIR}" == "chairlift" ]]; then'
    assert workflow.count(guard) == 4
    lines = workflow.splitlines()
    guarded = set()
    for start in (i for i, line in enumerate(lines) if line.strip() == guard):
        indent = lines[start][: len(lines[start]) - len(lines[start].lstrip())]
        end = next(i for i in range(start, len(lines)) if lines[i] == f"{indent}fi")
        guarded.update(range(start, end + 1))
    for number, line in enumerate(lines):
        if line.lstrip().startswith("#"):
            continue
        if "CHAIRLIFT_PW" in line or "brew-setup.service" in line.replace("systemd.mask=brew-setup.service ", "", 1):
            assert number in guarded, f"line {number + 1} is outside the chairlift guard: {line.strip()}"
        if "CHAIRLIFT_PW" in line and "tee " in line:
            assert line.rstrip().endswith("> /dev/null"), line
    assert 'echo "::add-mask::${CHAIRLIFT_PW}"' in workflow
    assert 'echo "::add-mask::${CHAIRLIFT_PW_HASH}"' in workflow
    assert workflow.index('echo "::add-mask::${CHAIRLIFT_PW_HASH}"') < workflow.index('${CHAIRLIFT_PW_HASH}:|"')
    # The plain text is for the test user alone, and the drop-in is the only
    # unit change.
    assert 'sudo chmod 600 "${VAR}/home/bluefin-test/.config/testsuite/chairlift-admin-password"' in workflow
    assert workflow.count("brew-setup.service.d") == 2
    assert "polkit-1/rules.d" not in workflow

    # The kernel arguments: unchanged for another suite, one mask fewer here.
    kernel_args = next(line.strip() for line in lines if 'KERNEL_ARGS="root=UUID=' in line)
    unmask = 'KERNEL_ARGS="${KERNEL_ARGS/systemd.mask=brew-setup.service /}"'
    assert workflow.index(kernel_args) < workflow.index(unmask) < workflow.index(
        'echo "KERNEL_ARGS=${KERNEL_ARGS}" >> "$GITHUB_ENV"'
    )
    script = (
        f'ROOT_UUID=u; OSTREE_PATH=/p; {kernel_args}; BEFORE="${{KERNEL_ARGS}}"; '
        f'{guard} {unmask}; fi; printf "%s\\n%s\\n" "${{BEFORE}}" "${{KERNEL_ARGS}}"'
    )

    def args_for(suite: str) -> list[str]:
        return subprocess.run(
            ["bash", "-c", script], env={"SUITE_DIR": suite, "PATH": "/usr/bin:/bin"},
            capture_output=True, text=True, check=True,
        ).stdout.splitlines()

    before, after = args_for("smoke")
    assert after == before and "systemd.mask=brew-setup.service" in before
    before, after = args_for("chairlift")
    assert after.split() == [arg for arg in before.split() if arg != "systemd.mask=brew-setup.service"]
    assert len(before.split()) - len(after.split()) == 1


def _step_if(workflow: str, name: str) -> str:
    lines = workflow.splitlines()
    start = next(i for i, line in enumerate(lines) if line.strip() == f"- name: {name}")
    body = []
    for line in lines[start + 1:]:
        if line.strip().startswith("- name:"):
            break
        body.append(line)
    text = "\n".join(body)
    return text[text.index("if:"):text.index("\n        run:") if "\n        run:" in text else None]


def test_chairlift_needs_a_passing_scenario():
    # #1326: behave exits 0 when before_all fails and every scenario is
    # skipped. The daily run reads job success as "passed again", so the
    # assert step must cover chairlift too.
    condition = _step_if(_workflow("e2e.yml"), "Assert suite has passing scenarios")
    assert "env.SUITE_DIR == 'common' || env.SUITE_DIR == 'chairlift') &&" in condition
    assert "steps.run.outputs.behave_rc == '0'" in condition


def test_chairlift_boots_without_the_flatpak_preload():
    # #1326: the suite tests the image as it boots, so the three Flatpak
    # preload steps skip it; every other suite keeps its old condition.
    workflow = _workflow("e2e.yml")
    image = "(contains(inputs.image, '/bluefin') || contains(inputs.image, '/utah') || contains(inputs.image, 'dakota'))"
    suites = "steps.shard.outputs.suite_dir != 'lifecycle' && steps.shard.outputs.suite_dir != 'chairlift'"
    for name in ("Restore Flatpak download cache", "Install cached Flatpaks in VM"):
        assert f"if: ${{{{ {image} && {suites} }}}}" in _step_if(workflow, name)
    prime = _step_if(workflow, "Prime Flatpak download cache")
    assert f"if: ${{{{ {image} && {suites} && steps.flatpak-cache.outputs.cache-hit != 'true' }}}}" in prime
    assert workflow.count("steps.shard.outputs.suite_dir != 'chairlift'") == 3


def _extract_ponytail_container_script(tmp_path: Path) -> str:
    """Render the `podman run ... bash -c "..."` inner script via real bash."""
    data = yaml.safe_load(_workflow("e2e.yml"))
    step = next(
        s
        for job in data["jobs"].values()
        for s in job.get("steps", [])
        if s.get("name") == "Install gnome-ponytail-daemon"
    )
    run_script = step["run"]

    # Validate outer step bash syntax first.
    subprocess.run(["bash", "-n"], input=run_script, text=True, check=True)

    lines = run_script.splitlines()
    start = next(i for i, line in enumerate(lines) if line.startswith("podman run "))
    end = next(i for i in range(start + 1, len(lines)) if lines[i] == '"')
    podman_cmd = "\n".join(lines[start:end + 1])

    bin_dir = tmp_path / "capture-bin"
    bin_dir.mkdir()
    capture_file = tmp_path / "inner.sh"
    fake_podman = bin_dir / "podman"
    fake_podman.write_text(
        "#!/usr/bin/env bash\n"
        "while [ $# -gt 0 ]; do\n"
        "  if [ \"$1\" = \"bash\" ] && [ \"$2\" = \"-c\" ]; then\n"
        "    printf '%s' \"$3\" > \"$CAPTURE_FILE\"\n"
        "    exit 0\n"
        "  fi\n"
        "  shift\n"
        "done\n"
        "exit 2\n"
    )
    fake_podman.chmod(fake_podman.stat().st_mode | stat.S_IEXEC)

    subprocess.run(
        ["bash", "-c", podman_cmd],
        env={"PATH": f"{bin_dir}:/usr/bin:/bin", "CAPTURE_FILE": str(capture_file)},
        check=True,
    )
    inner = capture_file.read_text()
    # Validate rendered inner script syntax after outer double-quote expansion.
    subprocess.run(["bash", "-n"], input=inner, text=True, check=True)
    return inner


def _run_ponytail_build_sandbox(
    tmp_path: Path,
    inner_script: str,
    *,
    fail_clones: dict[str, int] | None = None,
    wrong_sha_for: str | None = None,
) -> tuple[subprocess.CompletedProcess[str], list[str], list[str]]:
    """Run the rendered build script against fake git/build tools in tmp_path."""
    fail_clones = fail_clones or {}
    root = tmp_path / "rootfs"
    (root / "out").mkdir(parents=True)
    sandbox_script = re.sub(
        r"(?<![A-Za-z0-9_/-])/(src|wp|grim|out)(?=/|\s|$)",
        lambda m: f"{root}/{m.group(1)}",
        inner_script,
    )

    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    state_dir = tmp_path / "state"
    state_dir.mkdir()
    log_file = tmp_path / "events.log"
    sleep_log = tmp_path / "sleeps.log"

    expected_shas = {
        "gnome-ponytail-daemon": "72f222d912de8105208f6faa865b71480c189924",
        "wayland-protocols": "4878e025a5fb95d8d14a05088974af60cbafebd0",
        "grim": "b7a99854e46945db9f50ba8d2417ac42321173d1",
    }

    def write_exec(name: str, body: str) -> None:
        path = bin_dir / name
        path.write_text(body)
        path.chmod(path.stat().st_mode | stat.S_IEXEC)

    write_exec("apt-get", "#!/usr/bin/env bash\nexit 0\n")
    write_exec("sed", "#!/usr/bin/env bash\nexit 0\n")
    write_exec(
        "meson",
        f"#!/usr/bin/env bash\nprintf 'meson %s\\n' \"$*\" >> {log_file}\n",
    )
    write_exec(
        "ninja",
        f"#!/usr/bin/env bash\nprintf 'ninja %s\\n' \"$*\" >> {log_file}\n",
    )
    write_exec(
        "cp",
        f"#!/usr/bin/env bash\nprintf 'cp %s\\n' \"$*\" >> {log_file}\n",
    )
    write_exec(
        "sleep",
        f"#!/usr/bin/env bash\nprintf '%s\\n' \"$1\" >> {sleep_log}\n",
    )

    fail_cases = "\n".join(
        f'  *{repo}*) max_fail={count} ;;' for repo, count in fail_clones.items()
    )
    sha_cases = "\n".join(
        f'  *{name}*) echo "{("0" * 40) if wrong_sha_for == name else sha}" ;;'
        for name, sha in expected_shas.items()
    )

    write_exec(
        "git",
        f"""#!/usr/bin/env bash
if [ "$1" = "clone" ]; then
  url=""
  dest=""
  for arg in "$@"; do
    case "$arg" in
      https://*) url="$arg" ;;
    esac
    dest="$arg"
  done
  repo=$(basename "$url" .git)
  if [ -e "$dest" ]; then
    printf 'dirty-dest %s\\n' "$repo" >> {log_file}
    exit 99
  fi
  count_file="{state_dir}/$repo.count"
  count=0
  [ -f "$count_file" ] && count=$(cat "$count_file")
  count=$((count + 1))
  printf '%s' "$count" > "$count_file"
  printf 'clone %s attempt=%s\\n' "$repo" "$count" >> {log_file}
  max_fail=0
  case "$repo" in
{fail_cases}
  esac
  mkdir -p "$dest"
  if [ "$count" -le "$max_fail" ]; then
    # Simulate a partial checkout left behind by an interrupted clone.
    touch "$dest/partial"
    exit 128
  fi
  printf '%s' "$repo" > "$dest/.repo"
  exit 0
fi
if [ "$1" = "-C" ] && [ "$3" = "rev-parse" ] && [ "$4" = "HEAD" ]; then
  repo=$(cat "$2/.repo")
  case "$repo" in
{sha_cases}
  esac
  exit 0
fi
exit 1
""",
    )

    proc = subprocess.run(
        ["bash", "-c", sandbox_script],
        env={"PATH": f"{bin_dir}:/usr/bin:/bin"},
        capture_output=True,
        text=True,
    )
    events = log_file.read_text().splitlines() if log_file.exists() else []
    sleeps = sleep_log.read_text().splitlines() if sleep_log.exists() else []
    return proc, events, sleeps


def test_e2e_ponytail_clones_recover_from_transient_outage(tmp_path):
    """All three source clones in Install gnome-ponytail-daemon retry transient
    failures (cleaning up partial dirs and sleeping 15s) and pass on attempt 3
    (#1470)."""
    inner = _extract_ponytail_container_script(tmp_path)
    proc, events, sleeps = _run_ponytail_build_sandbox(
        tmp_path,
        inner,
        fail_clones={
            "gnome-ponytail-daemon": 2,
            "wayland-protocols": 2,
            "grim": 2,
        },
    )
    assert proc.returncode == 0, proc.stderr
    assert not any(e.startswith("dirty-dest") for e in events)
    for repo in ("gnome-ponytail-daemon", "wayland-protocols", "grim"):
        attempts = [e for e in events if e.startswith(f"clone {repo} ")]
        assert attempts == [
            f"clone {repo} attempt=1",
            f"clone {repo} attempt=2",
            f"clone {repo} attempt=3",
        ]
    assert sleeps == ["15"] * 6
    assert any("gnome-ponytail-daemon" in e and e.startswith("cp ") for e in events)
    assert any("grim" in e and e.startswith("cp ") for e in events)


_REPO_DIRS = {
    "gnome-ponytail-daemon": "/src/build",
    "wayland-protocols": "/wp/build",
    "grim": "/grim/build",
}


@pytest.mark.parametrize(
    "repo",
    ["gnome-ponytail-daemon", "wayland-protocols", "grim"],
)
def test_e2e_ponytail_clone_fails_after_three_outage_attempts(tmp_path, repo):
    """A persistent forge outage fails after 3 attempts and 2 sleeps without
    running meson for the failed source (#1470)."""
    inner = _extract_ponytail_container_script(tmp_path)
    proc, events, sleeps = _run_ponytail_build_sandbox(
        tmp_path,
        inner,
        fail_clones={repo: 3},
    )
    assert proc.returncode != 0
    attempts = [e for e in events if e.startswith(f"clone {repo} ")]
    assert attempts == [
        f"clone {repo} attempt=1",
        f"clone {repo} attempt=2",
        f"clone {repo} attempt=3",
    ]
    assert sleeps == ["15", "15"]
    assert not any(e.startswith("meson ") and _REPO_DIRS[repo] in e for e in events)


@pytest.mark.parametrize(
    "repo",
    ["gnome-ponytail-daemon", "wayland-protocols", "grim"],
)
def test_e2e_ponytail_clone_rejects_mismatched_commit_pin(tmp_path, repo):
    """A commit-pin mismatch cleans up, retries, and fails without building."""
    inner = _extract_ponytail_container_script(tmp_path)
    proc, events, sleeps = _run_ponytail_build_sandbox(
        tmp_path,
        inner,
        wrong_sha_for=repo,
    )
    assert proc.returncode != 0
    assert not any(e.startswith("dirty-dest") for e in events)
    attempts = [e for e in events if e.startswith(f"clone {repo} ")]
    assert len(attempts) == 3
    assert sleeps == ["15", "15"]
    assert not any(e.startswith("meson ") and _REPO_DIRS[repo] in e for e in events)


@pytest.mark.parametrize("runner", ["runner", "kde-runner"])
@pytest.mark.parametrize("changed", [True, False])
def test_pr_runner_load_or_pull(tmp_path, runner, changed):
    gate = yaml.safe_load(_workflow("runner-images-gate.yml"))["jobs"]["runner-images"]
    boot = yaml.safe_load(_workflow("pr-vm-check.yml"))["jobs"]["boot"]
    e2e = yaml.safe_load(_workflow("e2e.yml"))["jobs"]["e2e"]
    assert "runner-images" in boot["needs"]
    key = "kde" if runner == "kde-runner" else "runner"
    assert boot["with"][f"pr_{runner.replace('-', '_')}"] == (
        "${{ needs.runner-images.outputs." + key + " == 'true' }}"
    )
    artifact = f"pr-{runner}"
    tag = f"localhost/testsuite:{runner}"
    assert any(step.get("with", {}).get("tags") == tag for step in gate["steps"])
    assert any(step.get("with", {}).get("name") == artifact for step in gate["steps"])

    script = next(step["run"] for step in e2e["steps"] if step["name"] == "Pull OCI image")
    env_file = tmp_path / "env"
    env = {
        "RUNNER_ARTIFACT": artifact if changed else "",
        "RUNNER_IMAGE": "published",
        "RUNNER_TEMP": str(tmp_path),
        "GITHUB_ENV": str(env_file),
        "IMAGE": "os",
    }
    # Record both background commands and simulate a failed archive load.
    stub = 'sudo() { echo "$*"; [[ "$2" != load || -f "$4" ]]; }\n'
    if changed:
        failed = subprocess.run(["bash", "-e", "-c", stub + script], env=env, capture_output=True)
        assert failed.returncode != 0
        archive = tmp_path / "pr-runner" / f"{runner}.tar"
        archive.parent.mkdir()
        archive.touch()
    result = subprocess.run(
        ["bash", "-e", "-c", stub + script], env=env, capture_output=True, text=True, check=True
    )
    commands = set(result.stdout.splitlines())
    assert "podman pull os" in commands
    if changed:
        assert f"podman load -i {archive}" in commands
        assert "podman pull published" not in commands
        assert f"podman image exists {tag}" in commands
        assert env_file.read_text().splitlines()[-1] == f"RUNNER_IMAGE={tag}"
    else:
        assert "podman pull published" in commands
        assert not env_file.exists()

    run_step = next(step["run"] for step in e2e["steps"] if "behave_retry.py" in step.get("run", ""))
    assert r'\"${RUNNER_IMAGE}\"' in run_step
    assert "ghcr.io/projectbluefin/testsuite:runner" not in run_step

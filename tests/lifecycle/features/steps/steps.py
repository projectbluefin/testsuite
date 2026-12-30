"""
Lifecycle test step definitions — bootc upgrade, rollback, switch.

Runner: plain SSH behave (no qecore/AT-SPI needed).
All steps execute commands on the VM over SSH.

bootc status JSON schema (v1alpha1):
  .status.booted    — currently running deployment
  .status.staged    — staged deployment awaiting reboot (null if none)
  .status.rollback  — previous deployment available for rollback (null if none)
  .status.booted.image.imageDigest  — SHA256 digest of booted image
  .status.booted.image.image.image  — image reference string
"""
import json
import os
import re
import shlex
import subprocess
from time import sleep, time

from behave import step

from tests.shared.ssh_steps import *  # noqa: F401,F403
from tests.shared.ssh_steps import run_ssh


def _parse_bootc_status(context):
    """Return the .status dict from sudo bootc status --format=json output."""
    raw = getattr(context, "command_stdout", "")
    assert raw, "No bootc status output available — run 'sudo bootc status --format=json' first"
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise AssertionError(f"Invalid bootc status JSON: {exc}\n{raw}") from exc
    status = payload.get("status")
    assert isinstance(status, dict), (
        f"bootc status JSON missing 'status' dict. Top-level keys: {list(payload.keys())}"
    )
    return status


def _skip_current_scenario(context, reason):
    scenario = getattr(context, "scenario", None)
    if scenario is None:
        raise AssertionError(reason)
    try:
        scenario.skip(reason)
    except TypeError:
        scenario.skip()


def _parse_os_release(raw):
    """Parse /etc/os-release content into a dict with surrounding quotes removed."""
    assert raw, "No /etc/os-release output available"
    data = {}
    for line in raw.splitlines():
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        data[key] = value.strip().strip('"')
    return data


def _valid_fedora_version(version):
    return bool(re.fullmatch(r"\d+", version or ""))


SETTLED_DEPLOYMENT_TIMEOUT_S = 120
SETTLED_POLL_INTERVAL_S = 5


def _is_deployment_settled(raw_json: str) -> tuple[bool, str]:
    """Check whether bootc status JSON indicates a settled deployment.

    A deployment is considered settled when:
      1. The output is non-empty, valid JSON with a top-level 'status' mapping.
      2. A 'booted' deployment is present (.status.booted is a non-empty dict).
      3. No staged deployment is present (.status.staged is None or absent).
         If a staged deployment is present, staging or finalization is still
         in progress or awaiting reboot.

    Returns:
        (True, reason) if settled, (False, reason) if unsettled or invalid.
    """
    if not raw_json or not raw_json.strip():
        return False, "bootc status output was empty"
    try:
        payload = json.loads(raw_json)
    except json.JSONDecodeError as exc:
        return False, f"invalid bootc status JSON: {exc}"
    if not isinstance(payload, dict):
        return False, f"top-level JSON is {type(payload).__name__}, expected dict"
    status = payload.get("status")
    if not isinstance(status, dict):
        return False, f"missing 'status' dict in bootc status JSON (keys: {list(payload.keys())})"
    booted = status.get("booted")
    if not isinstance(booted, dict) or not booted:
        return False, "missing or empty 'booted' deployment in status"
    staged = status.get("staged")
    if staged is not None:
        return False, f"staged deployment is present (staging/finalization in progress or pending reboot): {staged}"
    return True, "deployment is settled (booted deployment active, no staged deployment in progress)"


@step("Deployment is settled")
@step("bootc deployment is settled")
def deployment_is_settled(context, timeout: int = SETTLED_DEPLOYMENT_TIMEOUT_S):
    """Barrier: poll bootc status over SSH until no staging/finalization is in progress.

    In fresh QEMU installs or following deployment changes, bootc may temporarily
    report a staged deployment or hold locks while the staged-deployment writer
    finalizes. This barrier polls until bootc status reports a valid booted deployment
    with no staged deployment, ensuring subsequent operations like `bootc pin`
    do not race the writer.
    """
    deadline = time() + timeout
    last_reason = "bootc status was not executed"

    while time() < deadline:
        try:
            stdout, rc = run_ssh(context, "sudo bootc status --format=json", timeout=15)
            if rc == 0:
                settled, reason = _is_deployment_settled(stdout)
                if settled:
                    print(f"Deployment settled: {reason}", flush=True)
                    return
                last_reason = reason
            else:
                last_reason = f"sudo bootc status --format=json exited {rc}: {stdout!r}"
        except subprocess.TimeoutExpired as exc:
            last_reason = f"SSH command timed out after {exc.timeout}s"
        except Exception as exc:
            last_reason = f"SSH execution failed: {exc}"

        sleep(SETTLED_POLL_INTERVAL_S)

    raise AssertionError(
        f"Deployment did not settle within {timeout}s: {last_reason}"
    )


@step("Deployment is settled within {timeout:d} seconds")
@step("bootc deployment is settled within {timeout:d} seconds")
def deployment_is_settled_with_timeout(context, timeout: int):
    deployment_is_settled(context, timeout=timeout)


@step("bootc status shows deployment is pinned")
def bootc_status_pinned(context):
    booted = _parse_bootc_status(context).get("booted") or {}
    assert booted.get("pinned") is True, f"Expected booted.pinned=true, got: {booted}"


@step("bootc status shows deployment is not pinned")
def bootc_status_not_pinned(context):
    booted = _parse_bootc_status(context).get("booted") or {}
    pinned = booted.get("pinned")
    assert pinned is not True, f"Expected booted.pinned to be absent/false, got: {booted}"


@step("Booted deployment is composefs-native")
def booted_deployment_is_composefs(context):
    """Assert bootc reports a composefs deployment id and no ostree deployment.

    ``composefs.verity`` is the fs-verity digest of the deployment's EROFS
    image (bootc spec.rs BootEntryComposefs): SHA-512, or SHA-256 on
    filesystems set up for it.
    """
    booted = _parse_bootc_status(context).get("booted") or {}
    verity = _composefs_id(booted)
    assert re.fullmatch(r"[a-f0-9]{64}|[a-f0-9]{128}", verity), (
        f"Expected booted.composefs.verity to be an fs-verity digest, got {verity!r}: {booted}"
    )
    assert not booted.get("ostree"), f"Expected no booted.ostree on composefs, got: {booted}"


@step("Capture booted image digest for rollback verification")
def capture_original_digest(context):
    """Store the currently booted image digest so rollback can be verified later."""
    status = _read_bootc_status(context)
    digest = _required_deployment_digest(status.get("booted"), "booted")
    context.original_digest = digest
    print(f"Captured original digest: {digest}", flush=True)


@step("Capture staged image digest as upgrade target")
def capture_staged_digest(context):
    """Store the staged image digest so the post-reboot deployment can be verified."""
    status = _read_bootc_status(context)
    staged = status.get("staged")
    assert staged is not None, (
        f"No staged deployment found — did 'bootc upgrade' succeed? status={status}"
    )
    digest = _required_deployment_digest(staged, "staged")
    original = getattr(context, "original_digest", None)
    assert original, "original_digest is not set — capture the booted digest before upgrading"
    assert digest != original, f"Staged digest {digest!r} is unchanged from original digest"
    context.expected_upgrade_digest = digest
    print(f"Captured upgrade target digest: {digest}", flush=True)


@step("Staged deployment is present in bootc status")
def staged_deployment_present(context):
    """Parse bootc status JSON and assert a staged deployment exists."""
    status = _parse_bootc_status(context)
    assert status.get("staged") is not None, (
        f"Expected a staged deployment in bootc status, got status={status}"
    )


@step("Active deployment matches upgrade target digest")
def active_matches_target(context):
    """Validate the running deployment's digest matches the captured staged digest."""
    expected_digest = getattr(context, "expected_upgrade_digest", None)
    assert expected_digest, (
        "expected_upgrade_digest is not set — add 'Capture staged image digest as upgrade target' before reboot"
    )
    active_digest = _parse_bootc_status(context).get("booted", {}).get("image", {}).get("imageDigest")
    assert active_digest == expected_digest, (
        f"Active digest {active_digest!r} != expected {expected_digest!r}"
    )


@step("Active deployment matches original image digest")
def active_matches_original(context):
    """After rollback, verify we're back on the deployment captured before upgrade."""
    original_digest = getattr(context, "original_digest", None)
    assert original_digest, (
        "original_digest is not set — add 'Capture booted image digest for rollback verification' before upgrade"
    )
    active_digest = _parse_bootc_status(context).get("booted", {}).get("image", {}).get("imageDigest")
    assert active_digest == original_digest, (
        f"Active digest {active_digest!r} != original {original_digest!r}"
    )


_UPGRADE_STAGED_MARKERS = ("Queued for next boot", "Staged update present")
# A composefs upgrade (bootc_composefs/update.rs) prints "Update already
# staged" when the fetched image is already staged and nothing when it stages a
# new one, so its outcome is read from bootc status instead.


def _upgrade_staged(context, output):
    """Whether the last ``bootc upgrade`` left a distinct candidate staged.

    Ostree answers from its output markers alone, unchanged. A composefs
    upgrade prints no "Queued for next boot", so on a composefs deployment
    (COMPOSEFS=true, exported by e2e.yml) read bootc status and require a
    staged deployment whose digest differs from the booted one (#1215). The
    status read must not replace the upgrade output.
    """
    if any(marker in output for marker in _UPGRADE_STAGED_MARKERS):
        return True
    if os.environ.get("COMPOSEFS", "").strip().lower() != "true":
        return False
    saved = (getattr(context, "command_stdout", ""), getattr(context, "ssh_rc", None),
             getattr(context, "last_ssh_result", None))
    try:
        status = _read_bootc_status(context)
    finally:
        context.command_stdout, context.ssh_rc, context.last_ssh_result = saved
    booted = status.get("booted") or {}
    if not booted.get("composefs"):
        return False
    staged_digest = _deployment_digest(status.get("staged"))
    return bool(staged_digest) and staged_digest != _deployment_digest(booted)


@step("bootc upgrade output indicates image was staged")
def upgrade_output_staged(context):
    """Verify bootc upgrade staged a distinct image for the next boot.

    ``bootc upgrade`` exits 0 in three distinct cases:
      - New image available: output contains "Queued for next boot: <ref>"
      - Staged deployment already matches the fetched image: output contains
        "Staged update present, not changed" (e.g. an earlier scenario on the
        same VM staged it without rebooting)
      - Already up-to-date: output contains "No update available."

    The first two both leave a staged candidate for the next boot and pass;
    digest identity is proven separately by "Capture staged image digest as
    upgrade target" and the post-reboot digest assertions.

    This step is a mandatory qualification gate. The upgrade lifecycle
    scenarios that call it prove a real upgrade and rollback: the booted
    digest must change to a staged candidate, and rollback must later restore
    the original. A no-op upgrade (already at latest) changes nothing, so it
    must fail here — otherwise the scenario reports a passing upgrade path
    while exercising neither upgrade nor rollback.

    A no-op is a real, expected condition only for the dedicated idempotency
    scenario (``@upgrade @idempotent``), which never calls this step and
    instead uses "If bootc upgrade output indicates image was staged, reboot
    VM and wait for SSH" to reboot only when something was actually staged.
    """
    output = getattr(context, "command_stdout", "")
    if not _upgrade_staged(context, output):
        raise AssertionError(
            "bootc upgrade did not stage a new image — this mandatory lifecycle "
            "qualification requires a real upgrade to a distinct candidate digest, "
            "but the upgrade was a no-op. Use a pinned older digest as the base "
            "image to exercise upgrade paths. bootc output: " + repr(output)
        )


def _deployment_digest(deployment):
    return ((deployment or {}).get("image") or {}).get("imageDigest", "")


def _required_deployment_digest(deployment, name):
    digest = _deployment_digest(deployment)
    assert isinstance(digest, str) and re.fullmatch(r"sha256:[a-f0-9]{64}", digest), (
        f"Expected {name} imageDigest to be sha256:<64 hex>, got {digest!r}"
    )
    return digest


def _read_bootc_status(context):
    stdout, rc = run_ssh(context, "sudo bootc status --format=json")
    assert rc == 0, f"sudo bootc status --format=json exited {rc}: {stdout!r}"
    return _parse_bootc_status(context)


@step("VM is restored to the pre-upgrade baseline deployment")
def restore_pre_upgrade_baseline(context):
    """Return the VM to the state it was in before the first upgrade scenario.

    Lifecycle scenarios share one VM and are not isolated: a scenario that
    reboots into the upgrade candidate leaves the VM already at latest, so the
    next scenario's ``bootc upgrade`` would be a no-op and fail the mandatory
    "bootc upgrade output indicates image was staged" gate. Every scenario
    that calls that gate starts with this step so each one gets a real upgrade.

    The first call records the booted digest as the baseline. Later calls
    roll back (and reboot) when the booted digest has moved off the baseline.

    Nothing is staged here. ``bootc upgrade`` follows the booted deployment's
    origin, and after a rollback that is the baseline's own digest ref, so the
    upgrade would be a no-op ("No update available"). In a targeted run
    (``TARGET_IMAGE``) the step points the booted origin back at the target
    with ``bootc switch --mutate-in-place``, which rewrites the origin without
    pulling or staging; the scenario's own ``bootc upgrade`` then fetches and
    stages the candidate.

    Recovery needs the baseline to be the booted or rollback deployment. A
    scenario that moves the VM to a third image (e.g. a migration
    ``bootc switch`` run in the same behave invocation) leaves it
    unreachable, and the step fails rather than guessing.
    """
    baseline = getattr(context, "lifecycle_baseline", None)
    if not isinstance(baseline, dict):
        baseline = {}
        context.lifecycle_baseline = baseline

    status = _read_bootc_status(context)
    booted_digest = _deployment_digest(status.get("booted"))
    assert booted_digest, f"Could not read booted imageDigest from bootc status: {status}"

    if not baseline.get("digest"):
        baseline["digest"] = booted_digest
        print(f"Recorded pre-upgrade baseline: booted={booted_digest}", flush=True)
    elif booted_digest != baseline["digest"]:
        rollback_digest = _deployment_digest(status.get("rollback"))
        assert rollback_digest == baseline["digest"], (
            "Cannot restore pre-upgrade baseline: booted digest "
            f"{booted_digest!r} and rollback digest {rollback_digest!r} both differ "
            f"from baseline {baseline['digest']!r}. Run this scenario on a fresh VM."
        )
        stdout, rc = run_ssh(context, "sudo bootc rollback")
        assert rc == 0, f"sudo bootc rollback exited {rc}: {stdout!r}"
        reboot_and_wait(context)
        status = _read_bootc_status(context)
        booted_digest = _deployment_digest(status.get("booted"))
        assert booted_digest == baseline["digest"], (
            f"Rollback did not restore baseline: booted {booted_digest!r} != "
            f"{baseline['digest']!r}"
        )
        print(f"Restored pre-upgrade baseline {booted_digest}", flush=True)

    status = _drop_composefs_candidate(context, status, baseline["digest"])
    _point_booted_origin_at_target(context, status)


def _drop_composefs_candidate(context, status, baseline_digest):
    """On composefs, delete the candidate left behind as the rollback deployment.

    After a rollback the candidate stays on disk as the rollback deployment.
    Ostree's ``bootc upgrade`` stages it again, but composefs skips any image
    whose fs-verity already matches a deployment, booted or not ("matching a
    non-booted deployment (staged/rollback) means skip", bootc
    bootc_composefs/update.rs validate_update), and answers "No changes in"
    (run 44935806454). Deleting that rollback deployment
    (``bootc delete-deployment``, composefs-only, refuses the booted one) lets
    the scenario's own upgrade stage the candidate for real (#1215). Ostree
    runs never reach this.
    """
    if os.environ.get("COMPOSEFS", "").strip().lower() != "true":
        return status
    rollback = status.get("rollback")
    rollback_id = _composefs_id(rollback)
    if not rollback_id or _deployment_digest(rollback) == baseline_digest:
        return status
    command = f"sudo bootc delete-deployment {shlex.quote(rollback_id)}"
    stdout, rc = run_ssh(context, command)
    assert rc == 0, f"{command} exited {rc}: {stdout!r}"
    print(f"Deleted composefs candidate deployment {rollback_id} "
          f"({_deployment_digest(rollback)}) so the next upgrade stages it again", flush=True)
    return _read_bootc_status(context)


def _deployment_ref(deployment):
    return (((deployment or {}).get("image") or {}).get("image") or {}).get("image", "")


# Composefs counterpart of ``bootc switch --mutate-in-place``, which only
# handles ostree (bootc cli.rs switch(): "for now this just assumes ostree";
# it opens /sysroot/ostree/deploy and fails with "No such file or directory"
# on composefs, run 44931663470). A composefs deployment's image comes from
# ``[origin] container-image-reference`` in
# /sysroot/state/deploy/<id>/<id>.origin (bootc_composefs/state.rs), so
# rewrite only the image after its transport prefix. ``cat >`` keeps the
# file's inode and SELinux label. $1 = target image, $2 = deployment id.
COMPOSEFS_POINT_ORIGIN = (
    'mount -o remount,rw /sysroot || exit 1; '
    'f="/sysroot/state/deploy/$2/$2.origin"; '
    '[ -f "$f" ] || { echo "no composefs origin at $f" >&2; exit 1; }; '
    'sed -E "s#^(container-image-reference[[:space:]]*=[[:space:]]*.*(docker://|registry:)).*\\$#\\1$1#" "$f" > /run/bootc-origin.new || exit 1; '
    'grep -qF "$1" /run/bootc-origin.new || { echo "origin has no container-image-reference to rewrite:" >&2; grep -n "image-reference" "$f" >&2; exit 1; }; '
    'cat /run/bootc-origin.new > "$f" && rm -f /run/bootc-origin.new && echo "Updated $2 to pull from $1"'
)


def point_origin_command(target, composefs_id=""):
    """Shell command that points the booted deployment's origin at ``target``.

    ``bootc switch --mutate-in-place`` rewrites the origin without pulling or
    staging, but it writes under /sysroot, which a booted system mounts
    read-only ("Writing origin: Read-only file system", run 43504555365). As
    ostree's own admin tools do, remount /sysroot read-write in a private
    mount namespace for that one command; the system's own mount is untouched.

    A composefs deployment (``composefs_id`` set, from bootc status
    ``composefs.verity``) gets the same origin rewrite done directly, because
    ``--mutate-in-place`` is ostree-only (#1215).
    """
    if composefs_id:
        return (f"sudo unshare -m -- sh -c {shlex.quote(COMPOSEFS_POINT_ORIGIN)} sh "
                f"{shlex.quote(target)} {shlex.quote(composefs_id)}")
    inner = 'mount -o remount,rw /sysroot && exec bootc switch --mutate-in-place "$1"'
    return f"sudo unshare -m -- sh -c {shlex.quote(inner)} sh {shlex.quote(target)}"


def _composefs_id(deployment):
    return (((deployment or {}).get("composefs") or {}).get("verity") or "")


def _point_booted_origin_at_target(context, status):
    """Make the booted deployment's origin track TARGET_IMAGE (targeted runs).

    Skipped when a deployment of the target is already staged: ``bootc
    upgrade`` then reports "Staged update present" and the gate accepts it.
    """
    target = os.environ.get("TARGET_IMAGE", "").strip()
    if not target:
        return
    if _deployment_ref(status.get("booted")) == target:
        return
    if _deployment_ref(status.get("staged")) == target:
        return
    command = point_origin_command(target, _composefs_id(status.get("booted")))
    stdout, rc = run_ssh(context, command)
    assert rc == 0, f"{command} exited {rc}: {stdout!r}"
    print(f"Pointed the booted deployment's origin at {target}", flush=True)


@step('Active image reference contains "{fragment}"')
def active_image_contains(context, fragment):
    """Verify the booted image reference string contains the expected fragment."""
    # bootc status JSON: .status.booted.image.image.image
    booted = _parse_bootc_status(context).get("booted", {})
    active_image = booted.get("image", {}).get("image", {}).get("image", "")
    assert fragment in active_image, (
        f"Expected {fragment!r} in active image reference {active_image!r}"
    )


@step('bootc status image reference starts with "{prefix}"')
def bootc_status_image_reference_starts_with(context, prefix):
    booted = _parse_bootc_status(context).get("booted", {})
    active_image = booted.get("image", {}).get("image", {}).get("image", "")
    assert active_image.startswith(prefix), (
        f"Expected active image reference {active_image!r} to start with {prefix!r}"
    )


@step("bootc status image digest is a valid sha256")
def bootc_status_image_digest_valid(context):
    booted = _parse_bootc_status(context).get("booted", {})
    digest = booted.get("image", {}).get("imageDigest", "")
    assert re.fullmatch(r"sha256:[a-f0-9]{64}", digest), (
        f"Expected booted image digest to match sha256:<64 hex>, got {digest!r}"
    )


@step("Capture current os-release VERSION_ID via SSH")
def capture_current_version_id(context):
    run_ssh(context, "cat /etc/os-release")
    data = _parse_os_release(getattr(context, "command_stdout", ""))
    version_id = data.get("VERSION_ID", "")
    assert version_id, f"VERSION_ID missing from /etc/os-release: {data}"
    if getattr(context, "initial_version_id", None) is None:
        context.initial_version_id = version_id
    context.current_version_id = version_id
    print(f"Captured VERSION_ID: {version_id}", flush=True)


@step("Captured VERSION_ID is a valid Fedora version number")
def captured_version_id_is_valid(context):
    version_id = getattr(context, "current_version_id", None)
    assert version_id is not None, "No VERSION_ID captured yet"
    assert _valid_fedora_version(version_id), (
        f"Expected VERSION_ID to be a Fedora version number, got {version_id!r}"
    )


@step("os-release VERSION_ID is tracked across upgrade")
def os_release_version_is_tracked_across_upgrade(context):
    before = getattr(context, "initial_version_id", None)
    after = getattr(context, "current_version_id", None)
    assert before is not None, "Initial VERSION_ID was not captured before upgrade"
    assert after is not None, "Current VERSION_ID was not captured after upgrade"
    assert _valid_fedora_version(before), f"Initial VERSION_ID is invalid: {before!r}"
    assert _valid_fedora_version(after), f"Current VERSION_ID is invalid: {after!r}"
    if before != after:
        print(f"VERSION_ID changed across upgrade: {before} -> {after}", flush=True)
    else:
        print(
            f"VERSION_ID remained {after} across upgrade; valid when image content changes within the same Fedora release",
            flush=True,
        )


@step("os-release reports Bluefin identity")
def os_release_reports_bluefin_identity(context):
    """Bluefin images: Fedora-based (ID=fedora/bluefin, ID_LIKE=fedora) or the
    GNOME OS-based dakota (ID=bluefin-dakota, ID_LIKE=org.gnome.os)."""
    data = _parse_os_release(getattr(context, "command_stdout", ""))
    id_val = data.get("ID", "")
    id_like = data.get("ID_LIKE", "")
    # Ohio (tuna-os/ohio) runs this suite under its own identity.
    if id_val == "ohio":
        image_id = data.get("IMAGE_ID", "")
        assert image_id == "ohio" or image_id.startswith("ohio-"), (
            f"Expected IMAGE_ID=ohio or ohio-<flavor>, got: {data}"
        )
        return
    assert (
        id_val in ("fedora", "bluefin")
        or id_val.startswith("bluefin-")
        or "fedora" in id_like
    ), (
        "Expected a Bluefin os-release identity (ID=fedora, ID=bluefin or "
        f"ID=bluefin-<flavour>, or ID_LIKE containing fedora), got: {data}"
    )
    variant_id = data.get("VARIANT_ID")
    pretty_name = data.get("PRETTY_NAME", "")
    assert variant_id == "bluefin" or "bluefin" in pretty_name.lower(), (
        "Expected VARIANT_ID=bluefin or PRETTY_NAME containing 'Bluefin' in /etc/os-release, "
        f"got: {data}"
    )


@step("If bootc upgrade output indicates image was staged, reboot VM and wait for SSH")
def maybe_reboot_after_upgrade(context):
    output = getattr(context, "command_stdout", "")
    if _upgrade_staged(context, output):
        reboot_and_wait(context)


@step("Cancel the staged deployment before reboot")
def cancel_staged_deployment(context):
    """Discard the staged deployment without rebooting.

    Ostree: ``bootc rollback`` drops the staged deployment, unchanged. On
    composefs ``bootc rollback`` needs a rollback deployment ("No rollback
    available", run 44937664089), which the baseline restore deletes so the
    upgrade can stage again; composefs cancels a staged deployment with
    ``bootc delete-deployment <staged verity>`` instead (bootc
    bootc_composefs/delete.rs, present in dakota's bootc v1.17.3) (#1215).
    """
    if os.environ.get("COMPOSEFS", "").strip().lower() == "true":
        status = _read_bootc_status(context)
        staged_id = _composefs_id(status.get("staged"))
        assert staged_id, f"No staged composefs deployment to cancel: {status}"
        command = f"sudo bootc delete-deployment {shlex.quote(staged_id)}"
    else:
        command = "sudo bootc rollback"
    stdout, rc = run_ssh(context, command)
    assert rc == 0, f"{command} exited {rc}: {stdout!r}"


@step("No staged deployment is present in bootc status")
def no_staged_deployment_present(context):
    status = _parse_bootc_status(context)
    assert status.get("staged") is None, (
        f"Expected no staged deployment in bootc status, got status={status}"
    )


# The lifecycle VM boots through OVMF and the image's own loader (#1023), and
# shutdown finalizes the staged deployment first, so a reboot takes longer
# than the old direct-kernel boot did.
REBOOT_DEADLINE_S = 300


@step("Reboot VM and wait for SSH")
def reboot_and_wait(context):
    """Trigger VM reboot via SSH and wait for the SSH port to come back."""
    try:
        run_ssh(context, "sudo reboot")
    except subprocess.TimeoutExpired:
        pass

    deadline = time() + REBOOT_DEADLINE_S
    last_error = "SSH never became reachable after reboot"
    sleep(10)
    while time() < deadline:
        try:
            stdout, returncode = run_ssh(context, "echo ok", timeout=10)
            if returncode == 0 and stdout == "ok":
                return
            last_error = f"rc={returncode}, stdout={stdout!r}"
        except subprocess.TimeoutExpired as exc:
            last_error = f"timeout after {exc.timeout}s"
        sleep(5)

    raise AssertionError(
        f"VM at {context.vm_ip} did not come back over SSH within {REBOOT_DEADLINE_S}s: {last_error}"
    )


DEFAULT_MIGRATION_TARGET = "ghcr.io/projectbluefin/dakota:next"


def _migration_target():
    """Return the migration target image ref from MIGRATION_TARGET env var.

    e2e.yml always exports MIGRATION_TARGET, empty when unset, so an empty
    value falls back to the default too (it used to run ``bootc switch ""``).
    """
    return os.environ.get("MIGRATION_TARGET", "").strip() or DEFAULT_MIGRATION_TARGET


MIGRATION_SWITCH_TIMEOUT_S = 900
MIGRATION_REBOOT_DEADLINE_S = 300


@step("Switch to migration target")
def switch_to_migration_target(context):
    """Run bootc switch to the parameterized migration target image."""
    target = _migration_target()
    run_ssh(context, f"sudo bootc switch {shlex.quote(target)}", timeout=MIGRATION_SWITCH_TIMEOUT_S)


def _assert_tracks_migration_target(context, slot):
    target = _migration_target()
    ref = _deployment_ref(_parse_bootc_status(context).get(slot))
    assert ref == target, (
        f"Expected the {slot} deployment to track {target!r}, got {ref!r}"
    )


@step("Staged deployment tracks the migration target")
def staged_tracks_migration_target(context):
    """Assert bootc switch staged the requested image, not just any image."""
    _assert_tracks_migration_target(context, "staged")


@step("Active deployment tracks the migration target")
def active_tracks_migration_target(context):
    """Assert the booted deployment follows the image bootc switch was given."""
    _assert_tracks_migration_target(context, "booted")


@step("Discard the switched deployment left by the rollback")
def discard_switched_deployment(context):
    """Leave the VM able to switch to the same image again.

    After the rollback the alternate image stays as the rollback deployment.
    Composefs refuses a ``bootc switch`` to an image that matches any existing
    deployment ("Target image has the same fs-verity digest as the existing",
    bootc bootc_composefs/update.rs validate_update), which would fail the
    homed migration scenarios that follow with the same target. Ostree allows
    it, so nothing is deleted there.
    """
    original = getattr(context, "original_digest", None)
    assert original, "original_digest is not set: capture the booted digest before switching"
    _drop_composefs_candidate(context, _read_bootc_status(context), original)


@step("Reboot VM and wait for SSH after migration")
def reboot_and_wait_migration(context):
    """Trigger VM reboot and wait up to 300s for SSH — handles rechunker-group-fix."""
    try:
        run_ssh(context, "sudo reboot")
    except subprocess.TimeoutExpired:
        pass

    deadline = time() + MIGRATION_REBOOT_DEADLINE_S
    last_error = "SSH never became reachable after migration reboot"
    sleep(10)
    while time() < deadline:
        try:
            stdout, returncode = run_ssh(context, "echo ok", timeout=10)
            if returncode == 0 and stdout == "ok":
                return
            last_error = f"rc={returncode}, stdout={stdout!r}"
        except subprocess.TimeoutExpired as exc:
            last_error = f"timeout after {exc.timeout}s"
        sleep(5)

    raise AssertionError(
        f"VM at {context.vm_ip} did not come back over SSH within "
        f"{MIGRATION_REBOOT_DEADLINE_S}s: {last_error}"
    )


@step("bootc status shows rollback deployment is available")
def bootc_status_rollback_available(context):
    """Verify bootc status reports a rollback deployment (.status.rollback is not null).

    After a migration switch + reboot, bootc should retain the previous deployment
    as the rollback target. This is stronger than counting ostree deployments because
    it tests the exact field bootc rollback uses.
    """
    status = _parse_bootc_status(context)
    rollback = status.get("rollback")
    assert rollback is not None, (
        f"Expected .status.rollback to be present after migration, got null. "
        f"status keys: {list(status.keys())}"
    )
    rollback_ref = rollback.get("image", {}).get("image", {}).get("image", "")
    print(f"Rollback deployment available: {rollback_ref!r}", flush=True)


@step("ostree status shows two deployments")
def ostree_two_deployments(context):
    """Verify ostree admin status reports at least 2 deployments.

    ostree admin status output format:
      * <ref>              ← booted deployment (starts with "* ")
          Version: ...
        <ref>              ← previous deployment (starts with 2 spaces + non-space)
          Version: ...

    We count deployment header lines: "* " lines and "  <non-space>" lines.
    """
    output = getattr(context, "command_stdout", "")
    # Each deployment header starts a new block:
    # - active: "* <deployment-ref>"
    # - previous: "  <deployment-ref>" (exactly 2 spaces, then non-space/non-digit metadata marker)
    deployment_headers = re.findall(r'^(?:\* |\s{2}(?!\s))(?=[a-zA-Z0-9])', output, re.MULTILINE)
    deployment_count = len(deployment_headers)
    assert deployment_count >= 2, (
        f"Expected at least 2 ostree deployments, found {deployment_count}\n{output}"
    )


# ---------------------------------------------------------------------------
# systemd-homed migration steps (dakota:testing → dakota:next)
# MIGRATION_TARGET env var — defaults to ghcr.io/projectbluefin/dakota:next
# ---------------------------------------------------------------------------

def _is_homed_active(context):
    """Return True if systemd-homed is active on the booted VM."""
    stdout, rc = run_ssh(context, "systemctl is-active systemd-homed", timeout=15)
    return rc == 0 and stdout.strip() == "active"


@step("systemd-homed service is active after migration")
def homed_service_active(context):
    """Assert systemd-homed.service is active; skip gracefully if not present."""
    stdout, rc = run_ssh(context, "systemctl is-active systemd-homed", timeout=15)
    state = stdout.strip()
    if state in ("inactive", "unknown", "not-found"):
        _skip_current_scenario(
            context,
            f"systemd-homed is not present on this image (state: {state!r}). "
            "Skipping homed migration scenario.",
        )
        return
    assert rc == 0 and state == "active", (
        f"Expected systemd-homed to be active, got {state!r} (rc={rc})"
    )


@step("Traditional user is resolvable via id after homed migration")
def traditional_user_resolvable(context):
    """Assert the SSH user (a traditional /etc/passwd user) resolves via id."""
    user = getattr(context, "ssh_user", "user")
    stdout, rc = run_ssh(context, f"id {shlex.quote(user)}", timeout=15)
    assert rc == 0, (
        f"id {user!r} failed (rc={rc}). "
        "Traditional /etc/passwd user not resolvable after homed migration."
    )
    assert user in stdout, (
        f"Expected {user!r} in id output, got: {stdout!r}"
    )


@step("pam_systemd_home is present in system-auth PAM config")
def pam_systemd_home_in_system_auth(context):
    """Assert pam_systemd_home.so appears in /etc/pam.d/system-auth; skip if homed absent."""
    if not _is_homed_active(context):
        _skip_current_scenario(
            context,
            "systemd-homed is not active; PAM system-auth check skipped.",
        )
        return
    stdout, rc = run_ssh(context, "grep pam_systemd_home /etc/pam.d/system-auth", timeout=15)
    assert rc == 0 and "pam_systemd_home" in stdout, (
        "pam_systemd_home.so not found in /etc/pam.d/system-auth. "
        f"grep rc={rc}, output={stdout!r}"
    )


@step("No PAM authentication failures in journal for traditional user")
def no_pam_auth_failures(context):
    """Assert the journal has no PAM authentication failures for the traditional user."""
    user = getattr(context, "ssh_user", "user")
    stdout, rc = run_ssh(
        context,
        "journalctl --no-pager -n 200 -g 'authentication failure'",
        timeout=30,
    )
    failures = [
        line for line in stdout.splitlines()
        if "authentication failure" in line and user in line
    ]
    assert not failures, (
        f"PAM authentication failures found in journal for user {user!r}:\n"
        + "\n".join(failures)
    )


@step("GDM journal shows no authentication failures after homed migration")
def gdm_no_auth_failures(context):
    """Assert GDM journal has no authentication failure entries after homed migration."""
    stdout, rc = run_ssh(
        context,
        "journalctl --no-pager -u gdm -n 200 -g 'authentication failure'",
        timeout=30,
    )
    failures = [line for line in stdout.splitlines() if "authentication failure" in line]
    assert not failures, (
        "GDM journal shows authentication failures after homed migration:\n"
        + "\n".join(failures)
    )


@step("homectl list does not contain traditional user entry")
def homectl_no_traditional_user(context):
    """Assert homectl list has no record for the traditional /etc/passwd user."""
    if not _is_homed_active(context):
        _skip_current_scenario(
            context,
            "systemd-homed is not active; homectl list check skipped.",
        )
        return
    user = getattr(context, "ssh_user", "user")
    stdout, rc = run_ssh(context, "sudo homectl list", timeout=15)
    assert user not in stdout, (
        f"homectl list unexpectedly contains an entry for traditional user {user!r}.\n"
        f"Output:\n{stdout}"
    )

"""
Common layer test environment — plain SSH, no qecore.

This suite validates the projectbluefin/common OCI layer by running CLI- and
GSettings-focused checks over SSH against a live Bluefin session.
"""
import os
import shlex
import sys
import traceback

from tests.shared.image_family import (
    image_name,
    image_under_test,
    is_bluefin_image as _is_bluefin_image,
    is_composed_common_image as _is_composed_common_image,
    is_dakota_image as _is_dakota_image,
    is_utah_image as _is_utah_image,
)
from tests.shared.runtime_env import in_container_lane
from tests.shared.ssh_config import _first_value
from tests.shared.ssh_steps import *  # noqa: F401,F403
from tests.shared.ssh_steps import run_ssh

try:
    from tests.shared.timing import record_end, record_start
except Exception:  # noqa: BLE001
    def record_start(context):
        return None

    def record_end(context, scenario):
        return None


def _is_projectbluefin_image(image: str) -> bool:
    """Return True if the image reference is published under the projectbluefin org.

    Matches the org path segment only (e.g. "projectbluefin" in
    "ghcr.io/projectbluefin/bluefin-lts@sha256:..."), so Classic under
    ghcr.io/ublue-os, a bare image name and an empty ref all return False.
    """
    parts = image.lower().split("/")
    return len(parts) >= 2 and parts[-2] == "projectbluefin"


def _scenario_tags(scenario) -> set[str]:
    return set(getattr(scenario, "effective_tags", scenario.tags))


def _has_brew(context) -> bool:
    cached = getattr(context, "has_brew", None)
    if cached is not None:
        return cached
    _, returncode = run_ssh(
        context, "test -x /home/linuxbrew/.linuxbrew/bin/brew && test -x /home/linuxbrew/.linuxbrew/bin/fzf"
    )
    context.has_brew = returncode == 0
    return context.has_brew


def _is_container_target(context) -> bool:
    cached = getattr(context, "is_container_target", None)
    if cached is not None:
        return cached
    _, rc = run_ssh(context, "test -e /run/systemd/container")
    context.is_container_target = (rc == 0)
    return context.is_container_target


def _has_rpm_ostree(context) -> bool:
    """Return True when the image ships the ``rpm-ostree`` binary.

    Dakota is not RPM-based and has no rpm-ostree, so a "no layered RPM
    packages" check cannot run there (projectbluefin/common#1688). Utah is
    RPM-based but updates with bootc and ships no rpm-ostree on purpose
    (projectbluefin/utah#1329). Scenarios tagged ``@requires_rpm_ostree`` skip
    on Dakota and Utah images that lack it. Every other image runs the check
    unchanged, so a missing rpm-ostree there fails.
    """
    cached = getattr(context, "has_rpm_ostree", None)
    if cached is not None:
        return cached
    _, returncode = run_ssh(context, "command -v rpm-ostree >/dev/null 2>&1")
    context.has_rpm_ostree = returncode == 0
    return context.has_rpm_ostree


def _has_toggle_action(context) -> bool:
    """Return True when the image ships a non-interactive toggle-updates recipe.

    ``projectbluefin/common#1753`` removed ``ujust toggle-updates`` (ChairLift
    owns the update controls), so current images have no recipe to probe and
    this returns False; scenarios tagged ``@requires_toggle_action`` skip on
    every image without it. Images older than the removal shipped
    ``ACTION=enable|disable|cancel`` support (projectbluefin/testsuite#499),
    and the probe keeps that scenario checkable there: it looks for
    ``ACTION_VALUE`` in ``ujust --show toggle-updates``, which the
    non-interactive recipe interpolated from ``ACTION``. The interactive
    recipe declared ``ACTION="prompt":`` but fell through to ``gum choose``,
    which fails without a TTY and exits 0 on an empty selection, so running
    ``ujust toggle-updates cancel`` would falsely pass on those old images.
    """
    cached = getattr(context, "has_toggle_action", None)
    if cached is not None:
        return cached
    _, returncode = run_ssh(
        context, "ujust --show toggle-updates 2>/dev/null | grep -q 'ACTION_VALUE'"
    )
    context.has_toggle_action = returncode == 0
    return context.has_toggle_action


def _has_custom_command_list(context) -> bool:
    """Return True when the effective enabled-extensions lists custom-command-list.

    projectbluefin/common replaced Logo Menu with ``custom-command-list``
    (``zz0-bluefin-modifications.gschema.override`` + the distro dconf default
    in ``04-bluefin-custom-command-menu``). Images that build on an older
    common layer, e.g. ``ghcr.io/ublue-os/bluefin`` (Classic), still ship
    Logo Menu and carry no custom-command-list dconf keys, so the scenarios
    asserting that swap fail there for a product reason rather than a defect.
    Probe the image's effective ``enabled-extensions`` value (``gsettings
    get``, which a user override can change): scenarios tagged
    ``@requires_custom_command_list`` skip until the image ships the
    contract, then activate automatically. A failing ``gsettings`` (missing
    schema, broken dconf/D-Bus, no binary) is a defect rather than a product
    gap, so it does not skip — the scenarios run and report it. Images under
    ``ghcr.io/projectbluefin/*`` own the contract, so ``before_scenario`` never
    consults this probe for them: dropping the extension there fails loudly.
    An unknown image ref falls back to the probe.
    """
    cached = getattr(context, "has_custom_command_list", None)
    if cached is not None:
        return cached
    stdout, returncode = run_ssh(context, "gsettings get org.gnome.shell enabled-extensions")
    if returncode != 0:
        context.has_custom_command_list = True
    else:
        context.has_custom_command_list = (
            "custom-command-list@storageb.github.com" in (stdout or "")
        )
    return context.has_custom_command_list


def before_all(context):
    userdata = context.config.userdata
    # Auto-detect the image family so @bluefin scenarios skip on non-Bluefin
    # images. image_under_test() prefers BASE_IMAGE: on composed runs IMAGE is
    # the derived ghcr.io/<owner>/testsuite-e2e:run-<id> ref, which carries
    # neither the family nor the org of the image under test (#907).
    image_ref = image_under_test(userdata)
    context.image_under_test = image_ref
    context.is_bluefin_image = _is_bluefin_image(image_ref) if image_ref else True
    context.is_dakota_image = _is_dakota_image(image_ref) if image_ref else False
    context.is_projectbluefin_image = _is_projectbluefin_image(image_ref)
    context.is_utah_image = _is_utah_image(image_ref) if image_ref else False
    # Common's own PR/post-merge image overlays its system_files on dakota:testing,
    # so Common's timer and config files win there (projectbluefin/testsuite#1404).
    context.is_composed_common_image = (
        _is_composed_common_image(image_ref) if image_ref else False
    )
    context.vm_ip = _first_value(
        userdata.get("vm_ip", ""),
        userdata.get("host", ""),
        os.environ.get("VM_IP", ""),
        os.environ.get("TMT_SSH_HOST", ""),
    )
    context.ssh_user = _first_value(
        userdata.get("vm_user", ""),
        userdata.get("user", ""),
        os.environ.get("VM_USER", ""),
        os.environ.get("SSH_USER", ""),
        os.environ.get("TMT_SSH_USER", "bluefin-test"),
    )
    context.ssh_key = _first_value(
        userdata.get("ssh_key", ""),
        userdata.get("key", ""),
        os.environ.get("SSH_KEY", ""),
        os.environ.get("SSH_KEY_PATH", ""),
        os.environ.get("TMT_SSH_KEY", "/etc/ssh/test-key/id_ed25519"),
    )
    session_env = _first_value(
        userdata.get("session_env", ""),
        os.environ.get("COMMON_SESSION_ENV_FILE", ""),
    )
    session_prefix = ""
    if session_env:
        quoted = shlex.quote(session_env)
        session_prefix = f"if [ -f {quoted} ]; then . {quoted}; fi; "
    # Set up Homebrew PATH so brew-installed tools (bat, eza, fd, rg, etc.) are
    # accessible in non-interactive SSH sessions.
    brew_prefix = (
        'export PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin:$PATH; '
        '[ -x /home/linuxbrew/.linuxbrew/bin/brew ] '
        '&& eval "$(/home/linuxbrew/.linuxbrew/bin/brew shellenv 2>/dev/null)" '
        '|| true; '
    )
    context.ssh_command_prefix = (
        session_prefix
        + brew_prefix
        + 'XDG_RUNTIME_DIR=${XDG_RUNTIME_DIR:-/run/user/$(id -u)}; '
        + 'export XDG_RUNTIME_DIR; '
        + 'SESSION_BUS=$(systemctl --user show-environment 2>/dev/null '
        + '| sed -n "s/^DBUS_SESSION_BUS_ADDRESS=//p" | head -1); '
        + '[ -z "$SESSION_BUS" ] && [ -S "$XDG_RUNTIME_DIR/bus" ] '
        + '&& SESSION_BUS="unix:path=$XDG_RUNTIME_DIR/bus"; '
        + '[ -n "$SESSION_BUS" ] && export DBUS_SESSION_BUS_ADDRESS="$SESSION_BUS"; '
        + 'WAYLAND_DISPLAY=${WAYLAND_DISPLAY:-$(ls "$XDG_RUNTIME_DIR"/wayland-* 2>/dev/null '
        + '| head -1 | xargs -r basename 2>/dev/null || true)}; '
        + '[ -n "$WAYLAND_DISPLAY" ] && export WAYLAND_DISPLAY="$WAYLAND_DISPLAY"'
    )
    context.ssh_port = _first_value(
        userdata.get("ssh_port", ""),
        os.environ.get("SSH_PORT", ""),
        os.environ.get("VM_PORT", ""),
        os.environ.get("TMT_SSH_PORT", ""),
    ) or None
    context.command_stdout = ""
    context.last_command_output = ""
    context.last_ssh_result = None
    context.ssh_rc = 0
    context.has_brew = None


def before_scenario(context, scenario):
    from tests.shared.quarantine import skip_quarantine

    if skip_quarantine(scenario):
        return
    scenario_tags = _scenario_tags(scenario)
    if "dakota_gaming" in scenario_tags:
        image = getattr(context, "image_under_test", "")
        if image_name(image) not in {"dakota-gaming", "dakota-nvidia-gaming"}:
            scenario.skip(f"Skipping @dakota_gaming on {image or 'unknown image'}")
            return
    # Skip @vm_only scenarios in container targets (no booted deployment, swap,
    # or SSH host).
    if "vm_only" in scenario_tags and (
        in_container_lane() or _is_container_target(context)
    ):
        scenario.skip("Skipping @vm_only scenario in a container target")
        return
    # Skip @bluefin scenarios when running against an image outside the Common contract.
    # Both Bluefin-family images and Dakota run Common's @bluefin scenarios.
    is_bluefin = getattr(context, "is_bluefin_image", True)
    is_dakota = getattr(context, "is_dakota_image", False)
    detected_image = getattr(context, "image_under_test", "") or os.environ.get("IMAGE", "unknown")
    if not is_bluefin and not is_dakota and "bluefin" in scenario_tags:
        scenario.skip(
            f"Skipping @bluefin scenario on non-Bluefin image "
            f"(IMAGE={detected_image})"
        )
        return
    if is_dakota and "bluefin_classic" in scenario_tags:
        scenario.skip(
            "Skipping @bluefin_classic scenario on a Dakota image"
        )
        return
    # Skip @dakota_only scenarios when running against a non-Dakota image.
    if not getattr(context, "is_dakota_image", False) and "dakota_only" in scenario_tags:
        scenario.skip(
            f"Skipping @dakota_only scenario on non-Dakota image "
            f"(IMAGE={detected_image})"
        )
        return
    # Common's composed image copies Common's own uupd timer and config over the
    # base image's, so assertions on the shipped files cannot pass there (#1404).
    if "skip_common_composed" in scenario_tags and getattr(
        context, "is_composed_common_image", False
    ):
        scenario.skip(
            "Skipping the shipped-image check on Common's composed candidate "
            "image: Common's own files win there"
        )
        return
    if "requires_brew" in scenario_tags and not _has_brew(context):
        scenario.skip("Homebrew not present on this image")
        return
    # Only Dakota and Utah may skip: they ship no rpm-ostree by design. On
    # the other images a failed probe is a defect the "no layered packages"
    # check must report, not a gap to skip.
    if (
        "requires_rpm_ostree" in scenario_tags
        and (
            getattr(context, "is_dakota_image", False)
            or getattr(context, "is_utah_image", False)
        )
        and not _has_rpm_ostree(context)
    ):
        scenario.skip("rpm-ostree not present on this image (no rpm-ostree by design)")
        return
    if "requires_toggle_action" in scenario_tags and not _has_toggle_action(context):
        scenario.skip("ujust toggle-updates ACTION support not present on this image")
        return
    if (
        "requires_custom_command_list" in scenario_tags
        and not getattr(context, "is_projectbluefin_image", False)
        and not _has_custom_command_list(context)
    ):
        scenario.skip("custom-command-list extension not enabled on this image")
        return
    feature_name = getattr(getattr(scenario, "feature", None), "name", "")
    if _is_container_target(context):
        if "portal" in feature_name.lower():
            scenario.skip("XDG desktop portals require full VM session")
            return
        if "read-only" in getattr(scenario, "name", "").lower():
            scenario.skip("Read-only /usr mount check requires booted ostree VM")
            return
    if "bootc unified storage" in getattr(scenario, "name", "").lower():
        out, _ = run_ssh(
            context,
            "systemctl show bootc-unified-storage.service --property=Result --value 2>/dev/null",
        )
        if out.strip() != "success":
            run_ssh(
                context,
                "sudo systemctl restart bootc-unified-storage.service --no-block 2>/dev/null || true",
            )
    if "podman user socket" in getattr(scenario, "name", "").lower():
        user = getattr(context, "ssh_user", None) or os.environ.get("SSH_USER", "bluefin-test")
        run_ssh(
            context,
            f"sudo loginctl enable-linger {shlex.quote(user)} 2>/dev/null || true; "
            "systemctl --user start podman.socket 2>/dev/null || true",
        )
    context.command_stdout = ""
    context.last_command_output = ""
    context.last_ssh_result = None
    context.ssh_rc = 0
    record_start(context)


def after_step(context, step):
    """Print full traceback for errored steps in Argo/CI logs."""
    if step.status.name in ("error", "failed") and step.exception is not None:
        print(
            f"\nSTEP_ERROR [{step.name!r}]: "
            f"{type(step.exception).__name__}: {step.exception}",
            flush=True,
        )
        traceback.print_exception(
            type(step.exception),
            step.exception,
            step.exception.__traceback__,
            file=sys.stderr,
        )


def after_scenario(context, scenario):
    record_end(context, scenario)

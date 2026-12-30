"""
DX variant test environment -- qecore sandbox for GUI tests.
Sandbox is initialized eagerly in before_all so qecore can track session state.
SSH-only (@plain_ssh) scenarios still work -- sandbox is initialized but unused.
"""
import os
import time
import traceback

from tests.shared.failed_setup import write_failed_setup_marker

try:
    from tests.shared.timing import record_end, record_start
except Exception:  # noqa: BLE001
    def record_start(context):
        return None

    def record_end(context, scenario):
        return None

try:
    from tests.shared.screenshot import (
        configure_screenshot_context,
        take_fastfetch_screenshot,
        take_screenshot,
    )
except Exception as exc:  # noqa: BLE001
    print(f"WARNING: screenshot helpers unavailable: {exc}", flush=True)

    def configure_screenshot_context(context, suite_name, scenario_name=None):
        return None

    def take_screenshot(label):
        return None

    def take_fastfetch_screenshot():
        return None


try:
    from tests.shared.screenshot_steps import *  # noqa: F401,F403 -- registers screenshot steps
except Exception as exc:  # noqa: BLE001
    print(f"WARNING: screenshot steps unavailable: {exc}", flush=True)


SUITE_NAME = "dx"


def before_all(context):
    from qecore.sandbox import TestSandbox
    # qecore sandbox.py accesses context.html_formatter in reporting hooks;
    # set to None to avoid AttributeError when behave-html-formatter is absent.
    context.html_formatter = None

    context.vm_ip = (
        os.environ.get("VM_IP")
        or os.environ.get("TMT_SSH_HOST")
        or os.environ.get("FLATCAR_VM_IP", "")
    )
    context.ssh_user = (
        os.environ.get("VM_USER")
        or os.environ.get("SSH_USER")
        or os.environ.get("TMT_SSH_USER", "bluefin-test")
    )
    context.ssh_key = (
        os.environ.get("SSH_KEY")
        or os.environ.get("SSH_KEY_PATH")
        or os.environ.get("TMT_SSH_KEY", "/etc/ssh/test-key/id_ed25519")
    )
    context.command_stdout = ""
    context.last_command_output = ""
    context.last_ssh_result = None
    context.ssh_rc = 0
    # failed_setup must be falsy so qecore before_scenario does not call sys.exit(1)
    context.failed_setup = None
    # A developer-edition image (name ending in -dx, e.g. bluefin-dx) is the
    # only image that ships the DX tools this suite validates. Detect it here so
    # before_scenario can skip @dx_only scenarios on every other image. Reads
    # BASE_IMAGE before IMAGE, matching the other image-family skips.
    from tests.shared.dx_image import image_under_test, is_developer_edition_image

    from tests.shared.image_family import is_dakota_image

    image = image_under_test(context.config.userdata)
    context.is_developer_edition_image = is_developer_edition_image(image)
    context.is_dakota_image = is_dakota_image(image)
    context.sandbox = None
    context.shell = None

    time.sleep(5)
    try:
        context.sandbox = TestSandbox("gnome-shell", context=context)
        context.sandbox.attach_faf = False
        context.sandbox.production = False
        context.sandbox.set_keyring = False  # GNOME 50: GDM restart flushes PATH
        context.shell = context.sandbox.shell
        configure_screenshot_context(context, SUITE_NAME)
    except BaseException as error:  # noqa: BLE001 -- catch SystemExit too
        print(f"Environment error: before_all: {error}", flush=True)
        # Do NOT set context.failed_setup -- qecore calls sys.exit(1) when it is set.
        # The marker file alone fails the e2e gate: the GUI scenarios are
        # skipped, so a pass from the @plain_ssh ones must not turn the job green.
        write_failed_setup_marker(context, traceback.format_exc())


def before_scenario(context, scenario):
    from tests.shared.image_cache import skip_when_image_not_cached
    from tests.shared.quarantine import skip_quarantine

    if skip_quarantine(scenario):
        return
    # qecore only clears _scenario_skipped inside sandbox.before_scenario(), which
    # is never called for @plain_ssh scenarios, and the @dx_only / cached-image
    # gates below return before reaching it. Notify it here so after_all doesn't
    # assert "No scenario matched tags" when every scenario skips early (for
    # example all @dx_only scenarios on a non-developer-edition image).
    if getattr(context, "sandbox", None) is not None:
        context.sandbox._scenario_skipped = False
    # @dx_only scenarios (VS Code, devcontainer, distrobox, Node.js, …) only
    # exist on a developer-edition image. Skip them on every other image so an
    # image that ships no developer edition (for example Dakota) stays green
    # instead of failing on tools it was never meant to have.
    scenario_tags = set(getattr(scenario, "effective_tags", scenario.tags))
    if "dakota_only" in scenario_tags and not getattr(context, "is_dakota_image", False):
        scenario.skip("Skipping @dakota_only scenario on non-Dakota image")
        return
    if not getattr(context, "is_developer_edition_image", False) and "dx_only" in scenario_tags:
        from tests.shared.dx_image import image_under_test as _dx_image_under_test

        scenario.skip(f"not a developer-edition image ({_dx_image_under_test(context.config.userdata) or 'unknown'})")
        return
    # @requires_cached_image scenarios assume their image is already in the
    # VM's podman store; running one without it would pull from the registry
    # mid-scenario and hit the CI timeout instead of reporting a result.
    if skip_when_image_not_cached(context, scenario):
        return
    context.scenario = scenario
    context.command_stdout = ""
    context.last_command_output = ""
    context.last_ssh_result = None
    context.ssh_rc = 0
    record_start(context)

    if "plain_ssh" in scenario_tags:
        return

    configure_screenshot_context(context, SUITE_NAME, scenario.name)
    if context.sandbox is None:
        print("WARNING: sandbox not initialized for GUI scenario — skipping", flush=True)
        scenario.skip(reason="sandbox not initialized")
        return

    try:
        context.sandbox.before_scenario(context, scenario)
    except Exception:
        tb = traceback.format_exc()
        print(f"WARNING: before_scenario setup error — skipping scenario:\n{tb}", flush=True)
        scenario.skip(reason="before_scenario setup failed (environment not ready)")


def after_scenario(context, scenario):
    record_end(context, scenario)
    if "plain_ssh" in getattr(scenario, "effective_tags", scenario.tags):
        return
    if scenario.status.name in ('passed', 'failed'):
        configure_screenshot_context(context, SUITE_NAME, scenario.name)
        take_screenshot(scenario.status.name)
    if context.sandbox is not None:
        context.sandbox.after_scenario(context, scenario)


def after_all(context) -> None:
    """Take a fastfetch desktop screenshot as end-of-run evidence."""
    configure_screenshot_context(context, SUITE_NAME, "end_of_run")
    take_fastfetch_screenshot()

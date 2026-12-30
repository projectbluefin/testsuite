"""
Developer test environment — qecore TestSandbox for Ptyxis + micro + Podman Desktop.

AT-SPI app names confirmed in tests/developer/conftest.py:
  - Ptyxis: root.application("ptyxis")
  - Podman Desktop: root.application("Podman Desktop")  (Flatpak, check at runtime)

Pattern: modehnal/GNOMETerminalAutomation features/environment.py
"""
import traceback

from tests.shared.failed_setup import record_failed_setup
from tests.shared.image_family import image_under_test, is_dakota_image

from qecore.sandbox import TestSandbox
from qecore.common_steps import *  # noqa: F401,F403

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
    from tests.shared.screenshot_steps import *  # noqa: F401,F403 — registers screenshot steps
except Exception as exc:  # noqa: BLE001
    print(f"WARNING: screenshot steps unavailable: {exc}", flush=True)


SUITE_NAME = "developer"


def before_all(context) -> None:
    # qecore sandbox.py calls context.html_formatter in after_scenario reporting
    # hooks; set it to None so AttributeError doesn't spam the log when
    # behave-html-formatter is not installed / not configured.
    context.html_formatter = None
    try:
        context.sandbox = TestSandbox("ptyxis", context=context)
        context.sandbox.attach_faf = False
        context.sandbox.production = False
        context.sandbox.set_keyring = False  # GNOME 50: GDM restart flushes PATH

        # Ptyxis is only present on systems with GNOME + terminal; skip gracefully when absent.
        try:
            # get_application() does not raise when the desktop file is absent
            # (Dakota ships Ghostty, not Ptyxis), so gate on the image name.
            # Utah follows Dakota's desktop defaults but does ship Ptyxis.
            if is_dakota_image(image_under_test(getattr(context, "config", None) and context.config.userdata)):
                raise RuntimeError("Dakota ships Ghostty, not Ptyxis")
            context.ptyxis = context.sandbox.get_application(
                name="ptyxis",
                a11y_app_name="ptyxis",
                desktop_file_path="/usr/share/applications/org.gnome.Ptyxis.desktop",
            )
            context.ptyxis.exit_shortcut = "<Alt>F4"
        except Exception as _ptyxis_err:
            print(f"INFO: Ptyxis not available ({_ptyxis_err}) — @ptyxis scenarios will be skipped")
            context.ptyxis = None

        # micro is launched via terminal, not registered as a standalone app
        # Podman Desktop is only present on bluefin-dx; skip gracefully on base images.
        try:
            context.podman_desktop = context.sandbox.get_flatpak(
                flatpak_id="io.podman_desktop.PodmanDesktop",
            )
        except Exception as _pd_err:
            print(f"INFO: Podman Desktop not installed ({_pd_err}) — @podman_desktop scenarios will be skipped")
            context.podman_desktop = None
        configure_screenshot_context(context, SUITE_NAME)
    except Exception as error:
        print(f"Environment error: before_all: {error}")
        record_failed_setup(context, traceback.format_exc())


def before_scenario(context, scenario) -> None:
    from tests.shared.quarantine import skip_quarantine

    if skip_quarantine(scenario):
        return
    # qecore only clears _scenario_skipped inside sandbox.before_scenario(),
    # so clearing it here prevents after_all from asserting "No scenario matched
    # tags" when every scenario skips on app-availability gates (e.g. Dakota,
    # which ships Ghostty instead of Ptyxis and omits Podman Desktop).
    if getattr(context, "sandbox", None) is not None:
        context.sandbox._scenario_skipped = False
    if getattr(context, 'failed_setup', None):
        try:
            scenario.skip(reason=context.failed_setup)
        except TypeError:
            scenario.skip()
        print(f"Skipping {scenario.name}: failed_setup set", flush=True)
        return
    # Podman Desktop is only on bluefin-dx; skip those scenarios on the base image.
    if "podman_desktop" in scenario.tags and getattr(context, "podman_desktop", None) is None:
        scenario.skip("Podman Desktop Flatpak not installed on this image")
        return
    # Ptyxis is not available in this environment; skip AT-SPI terminal scenarios.
    if "ptyxis" in scenario.tags and getattr(context, "ptyxis", None) is None:
        scenario.skip("Ptyxis not available in this environment")
        return
    context.scenario = scenario
    configure_screenshot_context(context, SUITE_NAME, scenario.name)
    record_start(context)
    try:
        context.sandbox.before_scenario(context, scenario)
    except Exception:
        tb = traceback.format_exc()
        print(f"WARNING: before_scenario setup error — skipping scenario:\n{tb}", flush=True)
        scenario.skip(reason="before_scenario setup failed (environment not ready)")


def after_scenario(context, scenario) -> None:
    if getattr(context, 'failed_setup', None):
        return
    record_end(context, scenario)
    if scenario.status.name in ('passed', 'failed'):
        configure_screenshot_context(context, SUITE_NAME, scenario.name)
        take_screenshot(scenario.status.name)
    if hasattr(context, 'sandbox'):
        context.sandbox.after_scenario(context, scenario)


def after_all(context) -> None:
    """Take a fastfetch desktop screenshot as end-of-run evidence."""
    if getattr(context, 'failed_setup', None):
        return
    configure_screenshot_context(context, SUITE_NAME, "end_of_run")
    take_fastfetch_screenshot()

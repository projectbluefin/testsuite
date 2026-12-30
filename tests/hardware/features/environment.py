"""
Hardware emulation test environment — plain SSH, no qecore.
"""
import os

from tests.shared.image_family import image_under_test, is_dakota_image
from tests.shared.ssh_steps import *  # noqa: F401,F403

try:
    from tests.shared.timing import record_end, record_start
except Exception:  # noqa: BLE001
    def record_start(context):
        return None

    def record_end(context, scenario):
        return None


def before_all(context):
    context.vm_ip = os.environ.get("VM_IP") or os.environ.get("TMT_SSH_HOST", "")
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


def before_scenario(context, scenario):
    from tests.shared.quarantine import skip_quarantine

    if skip_quarantine(scenario):
        return
    if "dakota_only" in getattr(scenario, "effective_tags", []):
        image = image_under_test(context.config.userdata)
        # An unknown image runs the scenario rather than hide a missing tool.
        if image and not is_dakota_image(image):
            scenario.skip(f"Skipping @dakota_only scenario on non-Dakota image (IMAGE={image})")
            return
    context.command_stdout = ""
    context.last_command_output = ""
    context.last_ssh_result = None
    context.ssh_rc = 0
    record_start(context)


def after_scenario(context, scenario):
    record_end(context, scenario)

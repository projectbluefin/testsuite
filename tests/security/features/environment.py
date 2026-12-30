"""
Security test environment — minimal, no qecore.
Handles both preflight checks (cosign, run from runner pod)
and in-VM checks (SELinux, run over SSH).
"""
import os

from tests.shared.image_family import image_under_test, is_dakota_image
from tests.shared.ssh_steps import *  # noqa: F401,F403
from tests.shared.ssh_steps import run_ssh


def before_all(context):
    context.vm_ip = os.environ.get("VM_IP", "")
    context.ssh_user = os.environ.get("VM_USER", "bluefin-test")
    context.ssh_key = os.environ.get("SSH_KEY", "/etc/ssh/test-key/id_ed25519")
    context.command_stdout = ""
    context.cosign_issuer = None
    context.cosign_identity = None
    context.cosign_output = None
    context.cosign_error = None
    context.is_dakota_image = is_dakota_image(image_under_test(context.config.userdata))


def before_scenario(context, scenario):
    from tests.shared.quarantine import skip_quarantine

    if skip_quarantine(scenario):
        return
    tags = getattr(scenario, "effective_tags", scenario.tags)
    if "dakota_only" in tags and not context.is_dakota_image:
        scenario.skip("@dakota_only scenario on a non-Dakota image")
        return
    if "selinux" in tags:
        modules, rc = run_ssh(context, "sudo -n cat /sys/kernel/security/lsm")
        assert rc == 0 and modules, f"Cannot read active security modules (rc={rc}): {modules!r}"
        active = modules.split(",")
        if "apparmor" in active and "selinux" not in active:
            scenario.skip("AppArmor is active without SELinux")
            return
    context.command_stdout = ""
    context.ssh_rc = None
    context.last_ssh_result = None
    context.cosign_output = None
    context.cosign_error = None


def after_scenario(context, scenario):
    pass

"""Run the libvirt lifecycle on the target, including cleanup on failure."""
from pathlib import Path

from behave import step

from tests.shared.image_family import image_under_test, is_dakota_image
from tests.shared.ssh_steps import run_ssh


@step("The security target is Dakota")
def require_dakota(context):
    image = image_under_test(context.config.userdata)
    if not image:
        image, rc = run_ssh(context, '. /etc/os-release && echo "${IMAGE_ID:-${IMAGE_NAME:-$ID}}"')
        assert rc == 0 and image, "Cannot identify the security target"
    if not is_dakota_image(image):
        context.scenario.skip(reason=f"@dakota_only on {image}")


def run_probe(context, operation):
    source = Path(__file__).resolve().parents[2].joinpath("libvirt_probe.py").read_text()
    command = f"sudo -n python3 - {operation} <<'PYTHON'\n{source}\nPYTHON"
    output, rc = run_ssh(context, command, timeout=120)
    assert rc == 0, f"{operation} probe failed:\n{output}\n{context.last_ssh_result.stderr}"
    context.apparmor_denials = output


@step("Start the default libvirt network and check dnsmasq and its lease helper")
def check_network(context):
    run_probe(context, "network")


@step("Boot a system KVM guest with read-only disks under /var/home, /var/mnt, /var/opt and /var/srv")
def check_vm(context):
    run_probe(context, "guest")


@step("No AppArmor denials occurred during {operation} startup or teardown")
def check_denials(context, operation):
    assert not context.apparmor_denials, f"AppArmor denials during {operation}:\n{context.apparmor_denials}"

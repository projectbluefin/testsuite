"""Capability gates for Dakota's boot hardening checks (dakota_boot_hardening.feature)."""

from behave import step

from tests.shared.ssh_steps import run_ssh

# capability: (probe, why the scenario cannot run without it). A probe exits 0
# when the guest has the capability and 1 when it does not.
CAPABILITIES = {
    # Dakota's own loader needs UEFI. e2e.yml starts the kernel directly, so
    # the guest has no firmware and none of the image's kernel arguments.
    "UEFI boot": (
        "test -d /sys/firmware/efi",
        "the kernel was started directly, without the image's kernel arguments",
    ),
    # Only builds with `-o secure_boot_signing true` ship the certificate.
    "a signed image": (
        "test -e /usr/lib/dakota/secure-boot/dakota-secure-boot.der",
        "this build is not signed for Secure Boot",
    ),
    "Secure Boot": (
        "mokutil --sb-state 2>/dev/null | grep -q 'SecureBoot enabled'",
        "Secure Boot is off or the guest has no UEFI firmware",
    ),
    "an erofs loop device": (
        "for d in $(losetup --noheadings --output NAME); do "
        "sudo -n blkid -p -s TYPE -o value $d; done | grep -qx erofs",
        "this deployment mounts composefs without a loop device",
    ),
}


@step('This check needs "{capability}"')
def check_needs_capability(context, capability):
    probe, reason = CAPABILITIES[capability]
    output, rc = run_ssh(context, probe)
    # Anything but 0 or 1 (255 is a lost SSH connection) is a broken probe.
    assert rc in (0, 1), f"Probe for {capability} exited {rc}: {output}"
    if rc == 1:
        context.scenario.skip(f"Needs {capability}: {reason}")

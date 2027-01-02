---
name: firmware-gates
description: "Skipping checks that need UEFI, Secure Boot or the image's own kernel arguments in the common suite."
metadata:
  type: reference
  audience: agents
  maturity: stable
---
# Checks that depend on firmware or kernel arguments

`e2e.yml` starts the guest kernel directly for every suite except `lifecycle`.
The guest then has no UEFI firmware, no Secure Boot and **none of the kernel
arguments the image ships** in `/usr/lib/bootc/kargs.d`. On Dakota that means
`lockdown=integrity` and `zswap.*` are absent from `/proc/cmdline`. The one
exception is an image that turns AppArmor on: its `lsm=`, `security=`,
`apparmor=` and `selinux=` arguments are passed on (#1760).

- Split such a setting in two: check the shipped `kargs.d` file everywhere, and
  check the running kernel only behind `This check needs "UEFI boot"`.
- Gate on `/sys/firmware/efi`, never on the argument being missing from
  `/proc/cmdline`. The second gate would skip on the very bug the check exists for.
- Secure Boot signed Dakota builds ship
  `/usr/lib/dakota/secure-boot/dakota-secure-boot.der`. Unsigned builds have
  neither the certificate nor the lockdown argument (`"a signed image"`).
- `mokutil --test-key` also says "already" for keys that are only queued or are
  blocked. Match `already enrolled`, `already in db` or the built-in keyring.

The gates live in `CAPABILITIES` in
`tests/common/features/steps/dakota_boot_hardening_steps.py`. A probe exits 0 or
1; any other code fails the scenario, so a lost connection never reads as a skip.

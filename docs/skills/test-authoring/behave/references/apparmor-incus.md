---
name: apparmor-incus
description: "Checking AppArmor confinement of Incus and LXC: process labels, profile names and denial records."
metadata:
  type: reference
  audience: agents
  maturity: experimental
---
# AppArmor checks for Incus and LXC

Used by `tests/security/features/incus_apparmor.feature`. The scenarios are
`@dakota_only` and need a Dakota image with AppArmor enabled
(projectbluefin/dakota#2271). The `security` suite skips `@dakota_only` on
other images.

- Profile names (Incus `internal/server/apparmor`): containers are
  `incus-<name>_</var/lib/incus>`, the bridge's dnsmasq is
  `incus_dnsmasq-<bridge>_</var/lib/incus>`.
- A loaded profile does not show that a process runs in it. Read
  `/proc/<pid>/attr/current` from the host. Inside an Incus container's
  AppArmor namespace the label reads `unconfined`.
- `/sys/kernel/security/apparmor/profiles` is readable by root only.
- An empty search for `apparmor="DENIED"` passes on a journal that receives
  no audit records. Require an `apparmor="STATUS"` record from the same boot
  first.
- Limit denials to the scenario with a journal cursor
  (`journalctl --show-cursor`, then `--after-cursor`).

## Dakota boot checks

Run `behave tests/security/features/apparmor.feature -D image=ghcr.io/projectbluefin/dakota:testing`
on a Dakota VM with AppArmor enabled and a composefs deployment. For the
baseline, read the whole boot journal after reload. A cursor would miss
earlier denials. Use the shipped `local/usr.lib.libvirt.virt-aa-helper`
override and recheck enforcement after reload without editing guest policy.

The security hook skips `@selinux` only when the guest's
`/sys/kernel/security/lsm` lists AppArmor without SELinux. A missing
`getenforce` command or an SSH failure cannot establish that distinction.

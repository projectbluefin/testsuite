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

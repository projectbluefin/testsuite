---
name: dakota-virtualization
description: "Check libvirt and QEMU on Dakota over SSH and leave no trace."
metadata:
  type: reference
  audience: agents
  maturity: stable
---
# Dakota virtualization checks

`tests/dx/features/dakota_virtualization.feature` covers libvirt, QEMU, polkit,
virtiofsd and swtpm. Things to know before changing it:

- **Every libvirt unit is disabled by preset.** Start what a check needs, and
  stop only the units that were not running before.
- **Starting `virtnetworkd` autostarts the `default` network.** Its `virbr0`
  bridge outlives the daemon, so teardown has to destroy the network as well.
- **Each daemon has its own URI.** `qemu:///system` needs `virtqemud`. A check
  that starts only `virtsecretd` has to query `secret:///system`.
- **A unit file does not prove that virtualization is installed.** Modular
  Dakota hosts (`sysext_test != 'off'`) ship `/usr/libexec/dakota-catalog` and
  keep libvirt's units and policy, but get the programs from an optional
  extension. Skip only when the catalog is there and the programs are not. A
  native image without the programs is a defect and must fail.
- **polkit reads group membership from the user database.** Supplementary
  groups given to one process do not count, so the check needs real accounts.
- **The test guest is emulated, paused and has no disk,** so it runs without
  nested KVM.

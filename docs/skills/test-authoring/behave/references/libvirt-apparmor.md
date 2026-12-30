---
name: libvirt-apparmor
description: "Exercise Dakota's AppArmor profiles with the default libvirt network and a transient KVM guest."
metadata:
  type: reference
  audience: agents
  maturity: stable
---

# Libvirt AppArmor checks

Run `behave tests/security/features/libvirt_apparmor.feature -D image=ghcr.io/projectbluefin/dakota:testing`
against a disposable x86-64 Dakota host built with the AppArmor changes from
projectbluefin/dakota#2271. Set the image argument to the actual build under test.
The target needs passwordless sudo, system libvirt, a working KVM device, a
stopped default NAT network and AppArmor records in the boot journal.

The lease helper exits quickly. Watch for its `init` invocation on the target
while starting virtnetworkd, since the default network may start automatically.
Match its bridge to the network XML and read the process label while it exists.
A missed process fails the scenario. A loaded profile alone cannot prove that
dnsmasq used it.

Use extensionless disk names beneath the four `/var` roots. Generic rules in
`virt-aa-helper` already allow names ending in `.raw` or `.img` and names
beginning with `disk.`. Check the generated read rules while the VM runs.
The serial marker confirms that the guest executed the boot sector.

Save a journal cursor before starting services and read from it after cleanup.
Check the entire interval for denials, including those from other processes.
An empty boot journal cannot establish that AppArmor audit logging works.

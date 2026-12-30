---
name: dakota-incus
description: "Exercise Incus on a fresh Dakota guest over SSH."
metadata:
  type: reference
  audience: agents
  maturity: stable
---
# Dakota Incus coverage in DX

Use `@dakota_only @plain_ssh` on a separate feature from `@dx_only`. The DX
hooks check effective tags so feature-level SSH scenarios bypass GUI setup.
Dakota ships the Incus daemon even though its image name lacks the `-dx`
suffix. The `incus` group controls socket access. Dakota's build assigns
the subordinate ID range to root in both mapping files.

Run the lifecycle on a fresh guest. `incus admin init --auto` adds a pool,
a bridge and default profile devices. Check for existing configuration first
and remove the instance before undoing those changes. The empty container
in `tests/dx/incus_probe.py` uses guest binaries and their loader dependencies
to avoid pulling an image. Only the QEMU driver check requires KVM.

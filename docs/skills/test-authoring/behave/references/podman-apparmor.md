---
name: podman-apparmor
description: "Check Dakota's Podman profiles and legacy SELinux mount handling on a VM."
metadata:
  type: reference
  audience: agents
  maturity: stable
---
# Podman AppArmor checks

Run `behave --tags=apparmor tests/security/features` against an AppArmor-enabled
Dakota VM with passwordless sudo and an ordinary SSH user. Pre-cache
`registry.fedoraproject.org/fedora-toolbox:latest` in that user's Podman store
for the rootless and Distrobox cases. Rootful checks build a scratch image
from the guest's cat binary and libraries, independent of the user cache.

Dakota's precreate hook matches the **destination**. Use an existing source
such as `/sys/fs` because Podman validates the source at creation. Inspect the
saved destination before and after `podman start` and check the running process's
mount table for its absence. The saved bind must survive a rollback.

Register the journal cursor check before resource cleanups so Behave runs it
last, even after a failed assertion. Require a boot AppArmor status record
and a valid cursor before treating a quiet interval as evidence. A denial
from any process during that interval fails the scenario.

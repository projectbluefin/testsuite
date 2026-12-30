"""Runtime environment detection shared across suites.

Container lanes (Argo ``run-container-tests``) execute behave *inside* the
nested target container itself, so there is no separate device under test and
no sshd to reach. VM lanes run behave on a runner that talks to the device under
test over SSH. In ``e2e.yml`` that runner is itself a podman container inside
the VM, so being in a container does not mean being in a container lane.

Scenarios that can only be meaningful against a real VM — anything driving the
device over SSH, or asserting on boot-time/kernel state a container never has —
must be tagged ``@vm_only`` and are skipped by the suite hooks in a container
lane.
"""

import os

# Podman writes /run/.containerenv into every container it starts: the nested
# systemd target of a container lane, and also the runner container e2e.yml
# starts inside its VM.
CONTAINER_MARKER = "/run/.containerenv"

# Tells those two apart: a target is a bootc image and ships this binary, the
# runner image (container/Containerfile.runner) does not. It cannot be used
# alone, because a booted VM has it too.
TARGET_MARKER = "/usr/bin/bootc"


def in_container_lane() -> bool:
    """Return True when behave is running inside a container-lane target."""
    return os.path.exists(CONTAINER_MARKER) and os.path.isfile(TARGET_MARKER)

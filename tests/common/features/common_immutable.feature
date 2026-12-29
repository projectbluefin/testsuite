@common @bluefin
Feature: Immutable OS integrity
  Verifies Bluefin's immutable OS properties.
  Bluefin is image-based — no RPM packages should be layered
  via rpm-ostree/bootc. Layered packages indicate local mutations
  that break reproducibility and increase upgrade risk.

  Background:
    * Bluefin VM is booted and reachable over SSH

  # The SSH user (bluefin-test) is not root, so status queries use sudo like the
  # lifecycle suite does, and stderr is kept so a failure shows its cause.
  # Skips on Dakota and Utah when rpm-ostree is absent: Dakota is not
  # RPM-based, and Utah updates with bootc only.
  @requires_rpm_ostree
  Scenario: No RPM packages are layered on the base image
    * Run SSH command: "sudo rpm-ostree status --json | python3 -c $'import sys,json; d=json.load(sys.stdin); layers=[p for dep in d.get(\"deployments\",[]) for p in dep.get(\"requested-packages\",[])]; print(len(layers)); sys.exit(0 if not layers else 1)'"
    * SSH command return code is "0"

  # Containers have no booted ostree/bootc deployment (status.booted is null).
  @vm_only
  Scenario: bootc status shows a pinned image
    * Run SSH command: "sudo bootc status --format=json | python3 -c $'import sys,json; d=json.load(sys.stdin); img=d.get(\"status\",{}).get(\"booted\",{}).get(\"image\",{}); print(img.get(\"image\",{}).get(\"image\",\"none\")); sys.exit(0 if img else 1)'"
    * SSH command return code is "0"
    * SSH command output is not empty

  Scenario: /usr filesystem is mounted read-only
    * Run SSH command: "findmnt -T /usr --output OPTIONS -n 2>/dev/null | grep -qE '(^|,)ro(,|$)' && echo read-only"
    * SSH command return code is "0"
    * Last command output contains "read-only"

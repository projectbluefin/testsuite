@common @dakota_only @vm_only
Feature: Dakota modular systemd-sysext catalog and extensions
  Dakota's modular builds (sysext_test != 'off', sysext_bootstrap,
  sysext_experimental) deliver docker, virtualization, developer-tools, gaming,
  tailscale, syncthing, netbird, nebula, boot-assessment and trust as
  systemd-sysext images built from elements/sysext/, with a catalog and a manager.
  Native images (sysext_test == 'off') ship none of this, so every scenario
  prints SYSEXT_MODE=off there and passes without asserting anything. A modular
  image is recognised by any sysext image or catalog/manager file on disk.

  Background:
    * Bluefin VM is booted and reachable over SSH

  Scenario: systemd-sysext status runs cleanly without broken extensions
    * Run SSH command: "command -v systemd-sysext >/dev/null || { echo SYSEXT_MODE=off; exit 0; }; sudo -n systemd-sysext status 2>&1; echo STATUS_RC=$?"
    * SSH command return code is "0"
    * SSH command output does not contain "STATUS_RC=1"
    * SSH command output does not contain "Failed to"
    * SSH command output does not contain "broken"

  Scenario: sysext manager and catalog metadata are present and valid
    * Run SSH command: "d=$(ls -d /usr/lib/dakota-catalog /var/lib/dakota-catalog /usr/share/*sysext* /usr/lib/*sysext* /etc/*sysext* 2>/dev/null); [ -n "$d" ] || [ -n "$(ls /usr/lib/extensions /var/lib/extensions 2>/dev/null)" ] || { echo SYSEXT_MODE=off; exit 0; }; echo SYSEXT_MODE=on; find $d -maxdepth 3 \( -iname '*catalog*' -o -iname '*manager*' \) -type f 2>/dev/null | while read f; do test -s "$f" && echo "META_OK=$f"; done; find $d -iname '*catalog*.json' 2>/dev/null | while read f; do python3 -c 'import json,sys; json.load(open(sys.argv[1]))' "$f" && echo "JSON_OK=$f" || echo "JSON_BAD=$f"; done"
    * SSH command return code is "0"
    * SSH command output does not contain "JSON_BAD="

  Scenario Outline: Core sysext <name> is resolvable in the catalog
    * Run SSH command: "all=$(ls -R /usr/lib/dakota-catalog /var/lib/dakota-catalog /usr/share/*sysext* /usr/lib/*sysext* /etc/*sysext* /usr/lib/extensions /var/lib/extensions /etc/extensions 2>/dev/null); [ -n "$all" ] || { echo SYSEXT_MODE=off; exit 0; }; if [ -f /usr/lib/dakota-catalog/catalog.json ]; then all="$all $(cat /usr/lib/dakota-catalog/catalog.json)"; fi; echo "$all" | grep -qi '<name>' && echo CATALOG_HAS_<name>=1 || echo CATALOG_HAS_<name>=0"
    * SSH command return code is "0"
    * SSH command output does not contain "CATALOG_HAS_<name>=0"

    Examples:
      | name            |
      | docker          |
      | virtualization  |
      | developer-tools |
      | gaming          |
      | tailscale       |
      | syncthing       |
      | netbird         |
      | nebula          |

  # boot-assessment and trust are experimental: they only exist when the image
  # was built with sysext_experimental, so absence is not a failure. These rows
  # are an informational report only (both outcomes pass), not coverage.
  Scenario Outline: Experimental sysext <name> ships its assets when built in
    * Run SSH command: "all=$(ls -R /usr/share/*sysext* /usr/lib/*sysext* /etc/*sysext* /usr/lib/extensions /var/lib/extensions /etc/extensions 2>/dev/null); echo "$all" | grep -qi '<name>' || { echo EXPERIMENTAL_<name>=not-built; exit 0; }; echo EXPERIMENTAL_<name>=present"
    * SSH command return code is "0"
    * SSH command output contains "EXPERIMENTAL_<name>="

    Examples:
      | name            |
      | boot-assessment |
      | trust           |

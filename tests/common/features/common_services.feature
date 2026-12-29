@common @bluefin
Feature: Bluefin common systemd service health
  Validates high-risk custom Bluefin systemd services over SSH.

  Background:
    * Bluefin VM is booted and reachable over SSH

  # Dakota and Utah delete rechunker-group-fix.service, and systemctl reports
  # Result=success for a unit that does not exist, so there they check the
  # boot-time image record instead. Other images keep the rechunker check.
  # Containers have no booted deployment for ublue-booted-image.service.
  @vm_only
  Scenario: Boot-time image record service completed successfully
    * Run SSH command: ". /etc/os-release; case $IMAGE_ID in dakota*|utah) systemctl is-active --quiet ublue-booted-image.service && test -s /run/ublue-os/booted-image ;; *) test $(systemctl show rechunker-group-fix.service --property=Result --value) = success && ! systemctl list-units --state=failed --plain --no-legend | grep -qF rechunker-group-fix.service ;; esac"
    * SSH command return code is "0"

  Scenario: ublue-system-setup service completed successfully
    * Run SSH command: "systemctl show ublue-system-setup.service --property=Result --value"
    * SSH command return code is "0"
    * SSH command output stripped "is" "success"
    * Run SSH command: ". /etc/os-release; case $IMAGE_ID in dakota*|utah) test $(systemctl show ublue-system-setup.service --property=ExecMainStartTimestampMonotonic --value) -gt 0 ;; esac"
    * SSH command return code is "0"

  Scenario: ublue-user-setup user service completed successfully
    * Run SSH command: "systemctl --user show ublue-user-setup.service --property=Result --value"
    * SSH command return code is "0"
    * SSH command output stripped "is" "success"

  # Pending: flatpak-preinstall.service is masked in e2e.yml, so it never runs in CI.
  @pending
  Scenario: flatpak-preinstall installed required applications
    * Run SSH command: "systemctl show flatpak-preinstall.service --property=ActiveState --value"
    * SSH command return code is "0"
    * SSH command output stripped "is" "active"
    * Run SSH command: "flatpak list --system --app --columns=application"
    * SSH command output contains "io.github.kolunmi.Bazaar"

  # Pending: flatpak-preinstall.service is masked in e2e.yml and /var/lib/flatpak is
  # never seeded, so no remotes exist to check.
  @pending
  Scenario: flatpak remotes are flathub only
    * Run SSH command: "systemctl show flatpak-nuke-fedora.service --property=ActiveState --value"
    * SSH command return code is "0"
    * SSH command output stripped "is" "active"
    * Run SSH command: "flatpak remotes --columns=name"
    * SSH command output contains "flathub"
    * SSH command output does not contain "fedora"

  Scenario: dconf database is compiled
    * Run SSH command: "systemctl show dconf-update.service --property=Result --value"
    * SSH command return code is "0"
    * SSH command output stripped "is" "success"
    * Run SSH command: "dconf dump /"
    * SSH command output is not empty
    * Run SSH command: ". /etc/os-release; case $IMAGE_ID in dakota*|utah) test -s /etc/dconf/db/distro && test $(dconf read /org/gnome/shell/extensions/custom-command-list/menuoptions-setting) = 2 ;; esac"
    * SSH command return code is "0"

  @pending
  Scenario: bootc unified storage service completed successfully
    * Run SSH command: "systemctl show bootc-unified-storage.service --property=Result --value"
    * SSH command return code is "0"

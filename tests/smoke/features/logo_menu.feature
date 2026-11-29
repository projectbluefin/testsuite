@smoke_suite @dakota_family
Feature: Bluefin logo menu entries
  The logo menu is the custom-command-list extension. Its entries come from
  the distro dconf file 04-bluefin-custom-command-menu. Dakota takes
  projectbluefin/common's file and gives its Documentation entry, which runs
  the Papers Flatpak, read-only access to the offline PDF's directory
  (projectbluefin/dakota#1914). Utah ships its own file at the same path.

  # Tags: untagged scenarios run on Dakota and Utah. dakota_only runs on
  # Dakota only. bluefin plus the feature's dakota_family runs on Utah only:
  # bluefin skips Dakota and dakota_family skips Bluefin-classic images.
  # Utah's System Monitor entry (command3) now launches MissionCenter through
  # Flatpak, like Dakota. The Utah image was rebuilt with
  # projectbluefin/utah#1691, so the entry is checked below.

  Scenario: Logo menu starts with the host name header and About
    * Dconf path "/org/gnome/shell/extensions/custom-command-list/command1" has value "('---$(hostname)', '', '', true)"
    * Dconf path "/org/gnome/shell/extensions/custom-command-list/command2" has value "('About', 'gnome-control-center system about', '', true)"
    * Run command on VM: "command -v gnome-control-center"
    * VM command return code is "0"

  Scenario: Logo menu opens Settings and the Bazaar App Store
    * Dconf path "/org/gnome/shell/extensions/custom-command-list/command4" has value "('System Settings', 'gnome-control-center', '', true)"
    * Dconf path "/org/gnome/shell/extensions/custom-command-list/command5" has value "('---Applications', '', '', true)"
    * Dconf path "/org/gnome/shell/extensions/custom-command-list/command6" has value "('Bazaar App Store', '/usr/bin/flatpak run io.github.kolunmi.Bazaar', '', true)"
    * Run command on VM: "test -x /usr/bin/flatpak"
    * VM command return code is "0"

  Scenario: Logo menu Terminal entry runs the default terminal launcher
    * Dconf path "/org/gnome/shell/extensions/custom-command-list/command8" has value "('Terminal', 'xdg-terminal-exec', '', true)"
    * Dconf path "/org/gnome/shell/extensions/custom-command-list/command9" has value "('---Help', '', '', true)"
    * Run command on VM: "command -v xdg-terminal-exec"
    * VM command return code is "0"

  # Install checks: /usr/bin/flatpak is checked in the Settings scenario;
  # chairlift-wrapper is a Homebrew cask installed at first login, so it is
  # not checked on a fresh VM.
  Scenario: Logo menu System Monitor entry opens MissionCenter
    * Dconf path "/org/gnome/shell/extensions/custom-command-list/command3" has value "('System Monitor', '/usr/bin/flatpak run io.missioncenter.MissionCenter', '', true)"

  @dakota_only
  Scenario: Dakota's Extensions and Ask Bluefin entries
    * Dconf path "/org/gnome/shell/extensions/custom-command-list/command7" has value "('Extensions', '/usr/bin/flatpak run com.mattjakeman.ExtensionManager', '', true)"
    * Dconf path "/org/gnome/shell/extensions/custom-command-list/command11" has value "('Ask Bluefin', '/home/linuxbrew/.linuxbrew/bin/chairlift-wrapper --ask-bluefin', '', true)"

  # Papers is a Flatpak preinstall (projectbluefin/common#1720), so the check
  # is that the image declares it, not that it is installed: the test VM masks
  # flatpak-preinstall.service.
  @dakota_only
  Scenario: Dakota's Documentation entry opens the offline PDF in the Papers Flatpak
    * Dconf path "/org/gnome/shell/extensions/custom-command-list/command10" has value "('Documentation', 'flatpak run --filesystem=/usr/share/doc/bluefin:ro org.gnome.Papers /usr/share/doc/bluefin/bluefin.pdf', '', true)"
    * Run command on VM: "test -x /usr/bin/flatpak && grep -rqxF '[Flatpak Preinstall org.gnome.Papers]' /usr/share/flatpak/preinstall.d && test -s /usr/share/doc/bluefin/bluefin.pdf"
    * VM command return code is "0"

  @bluefin
  Scenario: Utah's Extensions, Documentation and Ask Bluefin entries
    * Dconf path "/org/gnome/shell/extensions/custom-command-list/command7" has value "('Extensions', 'flatpak run com.mattjakeman.ExtensionManager', '', true)"
    * Dconf path "/org/gnome/shell/extensions/custom-command-list/command10" has value "('Documentation', 'xdg-open https://docs.projectbluefin.io/', '', true)"
    * Dconf path "/org/gnome/shell/extensions/custom-command-list/command11" has value "('Ask Bluefin', 'xdg-open https://ask.projectbluefin.io', '', true)"
    * Run command on VM: "command -v xdg-open"
    * VM command return code is "0"

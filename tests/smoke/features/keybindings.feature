@smoke_suite @dakota_family
Feature: Bluefin custom keyboard shortcuts
  Bluefin's shortcuts are custom media-keys slots in the distro dconf
  database. The Ctrl+Alt+T slot (custom0) is checked in the common suite.

  # Mission Center, Goose and Compass are not installed in the test VM
  # (Flatpak preinstall and Homebrew setup are switched off there), so their
  # scenarios check the binding only.

  Scenario: Ctrl+Alt+Return opens a terminal
    * Dconf path "/org/gnome/settings-daemon/plugins/media-keys/custom-keybindings/custom1/binding" has value "'<Control><Alt>Return'"
    * Dconf path "/org/gnome/settings-daemon/plugins/media-keys/custom-keybindings/custom1/command" has value "'/usr/bin/xdg-terminal-exec'"
    * Run command on VM: "test -x /usr/bin/xdg-terminal-exec"
    * VM command return code is "0"

  Scenario: Ctrl+Shift+Escape is bound to Mission Center
    * Dconf path "/org/gnome/settings-daemon/plugins/media-keys/custom-keybindings/custom2/binding" has value "'<Control><Shift>Escape'"
    * Dconf path "/org/gnome/settings-daemon/plugins/media-keys/custom-keybindings/custom2/command" has value "'flatpak run io.missioncenter.MissionCenter'"

  Scenario: The two Goose shortcuts are bound to the Homebrew Goose launcher
    * Dconf path "/org/gnome/settings-daemon/plugins/media-keys/custom-keybindings/custom3/binding" has value "'<Control><Alt>BackSpace'"
    * Dconf path "/org/gnome/settings-daemon/plugins/media-keys/custom-keybindings/custom3/command" has value "'/home/linuxbrew/.linuxbrew/bin/goose-desktop'"
    * Dconf path "/org/gnome/settings-daemon/plugins/media-keys/custom-keybindings/custom5/binding" has value "'<Super><Shift>Return'"
    * Dconf path "/org/gnome/settings-daemon/plugins/media-keys/custom-keybindings/custom5/command" has value "'/home/linuxbrew/.linuxbrew/bin/goose-desktop'"

  Scenario: Super+E opens a new Files window
    * Dconf path "/org/gnome/settings-daemon/plugins/media-keys/custom-keybindings/custom4/binding" has value "'<Super>e'"
    * Dconf path "/org/gnome/settings-daemon/plugins/media-keys/custom-keybindings/custom4/command" has value "'nautilus --new-window'"
    * Run command on VM: "command -v nautilus"
    * VM command return code is "0"

  # Preserve Dakota's existing check until its testing image is verified.
  @dakota_only
  Scenario: Super+Space toggles Compass
    * Dconf path "/org/gnome/settings-daemon/plugins/media-keys/custom-keybindings/compass/binding" has value "'<Super>space'"
    * Dconf path "/org/gnome/settings-daemon/plugins/media-keys/custom-keybindings/compass/command" has value "'/home/linuxbrew/.linuxbrew/bin/compass toggle'"

  Scenario: Bluefin shortcut slots are registered and Home is unbound
    * Run command on VM: ". /etc/os-release; case $IMAGE_ID in dakota*) expected=custom0,custom1,custom2,custom3,custom4,custom5,compass ;; utah) expected=custom0,custom1,custom2,custom3,custom4,custom5 ;; *) exit 1 ;; esac; v=$(gsettings get org.gnome.settings-daemon.plugins.media-keys custom-keybindings | grep -o 'keybindings/[a-z0-9]*/' | cut -d/ -f2 | paste -sd, -); test x$v = x$expected && gsettings get org.gnome.settings-daemon.plugins.media-keys home | tr -d '\047' | grep -qx '\[\]'"
    * VM command return code is "0"

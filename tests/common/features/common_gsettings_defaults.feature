@common @bluefin
Feature: Bluefin GSettings defaults
  Reads the defaults Bluefin's zz0 GSettings override sets, from the desktop
  user's session, and checks the exact values Dakota and Utah ship.

  # Each command checks only on Dakota (IMAGE_ID dakota*) and Utah (IMAGE_ID
  # utah). Other images that run this suite, such as bluefin:lts-testing from
  # projectbluefin/common, print other-image (or take the true arm) instead.

  Background:
    * Bluefin VM is booted and reachable over SSH

  Scenario: Interface defaults
    * Run SSH command: ". /etc/os-release; case $IMAGE_ID in dakota*|utah) gsettings get org.gnome.desktop.interface enable-hot-corners ;; *) echo other-image ;; esac"
    * SSH command output stripped is "false" or "other-image"
    * Run SSH command: ". /etc/os-release; case $IMAGE_ID in dakota*|utah) gsettings get org.gnome.desktop.interface clock-show-weekday ;; *) echo other-image ;; esac"
    * SSH command output stripped is "true" or "other-image"
    * Run SSH command: ". /etc/os-release; case $IMAGE_ID in dakota*|utah) gsettings get org.gnome.desktop.interface font-antialiasing ;; *) echo other-image ;; esac"
    * SSH command output stripped is "'rgba'" or "other-image"
    * Run SSH command: ". /etc/os-release; case $IMAGE_ID in dakota*|utah) gsettings get org.gnome.desktop.interface document-font-name ;; *) echo other-image ;; esac"
    * SSH command output stripped is "'Adwaita Sans 12'" or "other-image"
    * Run SSH command: ". /etc/os-release; case $IMAGE_ID in dakota*|utah) gsettings get org.gnome.desktop.interface monospace-font-name ;; *) echo other-image ;; esac"
    * SSH command output stripped is "'Adwaita Mono 11'" or "other-image"

  Scenario: Window buttons and four workspaces
    * Run SSH command: ". /etc/os-release; case $IMAGE_ID in dakota*|utah) gsettings get org.gnome.desktop.wm.preferences button-layout ;; *) echo other-image ;; esac"
    * SSH command output stripped is "':minimize,maximize,close'" or "other-image"
    * Run SSH command: ". /etc/os-release; case $IMAGE_ID in dakota*|utah) gsettings get org.gnome.desktop.wm.preferences num-workspaces ;; *) echo other-image ;; esac"
    * SSH command output stripped is "4" or "other-image"

  Scenario: Window-switching and show-desktop shortcuts
    * Run SSH command: ". /etc/os-release; case $IMAGE_ID in dakota*|utah) gsettings get org.gnome.desktop.wm.keybindings show-desktop ;; *) echo other-image ;; esac"
    * SSH command output stripped is "['<Super>d']" or "other-image"
    * Run SSH command: ". /etc/os-release; case $IMAGE_ID in dakota*|utah) gsettings get org.gnome.desktop.wm.keybindings switch-applications ;; *) echo other-image ;; esac"
    * SSH command output stripped is "['<Super>Tab']" or "other-image"
    * Run SSH command: ". /etc/os-release; case $IMAGE_ID in dakota*|utah) gsettings get org.gnome.desktop.wm.keybindings switch-windows ;; *) echo other-image ;; esac"
    * SSH command output stripped is "['<Alt>Tab']" or "other-image"

  Scenario: Num Lock is on and the power button asks what to do
    * Run SSH command: ". /etc/os-release; case $IMAGE_ID in dakota*|utah) gsettings get org.gnome.desktop.peripherals.keyboard numlock-state ;; *) echo other-image ;; esac"
    * SSH command output stripped is "true" or "other-image"
    * Run SSH command: ". /etc/os-release; case $IMAGE_ID in dakota*|utah) gsettings get org.gnome.settings-daemon.plugins.power power-button-action ;; *) echo other-image ;; esac"
    * SSH command output stripped is "'interactive'" or "other-image"

  Scenario: Sound defaults
    * Run SSH command: ". /etc/os-release; case $IMAGE_ID in dakota*|utah) gsettings get org.gnome.desktop.sound allow-volume-above-100-percent ;; *) echo other-image ;; esac"
    * SSH command output stripped is "false" or "other-image"
    * Run SSH command: ". /etc/os-release; case $IMAGE_ID in dakota*|utah) gsettings get org.gnome.desktop.sound theme-name ;; *) echo other-image ;; esac"
    * SSH command output stripped is "'freedesktop'" or "other-image"

  Scenario: Mutter centres new windows and waits 20 seconds before calling an app unresponsive
    * Run SSH command: ". /etc/os-release; case $IMAGE_ID in dakota*|utah) gsettings get org.gnome.mutter center-new-windows ;; *) echo other-image ;; esac"
    * SSH command output stripped is "true" or "other-image"
    * Run SSH command: ". /etc/os-release; case $IMAGE_ID in dakota*|utah) gsettings get org.gnome.mutter check-alive-timeout ;; *) echo other-image ;; esac"
    * SSH command output stripped is "uint32 20000" or "other-image"

  Scenario: GTK3 and GTK4 file choosers sort folders first
    * Run SSH command: ". /etc/os-release; case $IMAGE_ID in dakota*|utah) gsettings get org.gtk.gtk4.Settings.FileChooser sort-directories-first ;; *) echo other-image ;; esac"
    * SSH command output stripped is "true" or "other-image"
    * Run SSH command: ". /etc/os-release; case $IMAGE_ID in dakota*|utah) gsettings get org.gtk.Settings.FileChooser sort-directories-first ;; *) echo other-image ;; esac"
    * SSH command output stripped is "true" or "other-image"

  # Dakota points picture-uri at /var/lib/bluefin/backgrounds/current-bluefin.xml
  # (maintained by bluefin-wallpaper-month.service since projectbluefin/dakota#2028);
  # Utah uses the direct /usr/share/backgrounds/bluefin/NN-bluefin.xml URI.
  # Either URI must resolve via readlink -f to a non-empty Bluefin monthly XML file.
  Scenario: The wallpaper is a Bluefin monthly wallpaper that exists on disk
    * Run SSH command: ". /etc/os-release; case $IMAGE_ID in dakota*|utah) u=$(gsettings get org.gnome.desktop.background picture-uri | tr -d '\047'); case $u in file:///usr/share/backgrounds/bluefin/[0-9][0-9]-bluefin.xml|file:///var/lib/bluefin/backgrounds/current-bluefin.xml) p=$(readlink -f ${u#file://}); echo picture-uri=$u target=$p; case $p in /usr/share/backgrounds/bluefin/[0-9][0-9]-bluefin.xml) test -s $p ;; *) false ;; esac ;; *) echo picture-uri=$u; false ;; esac ;; *) true ;; esac"
    * SSH command return code is "0"

  Scenario: Dock favourites and search providers
    * Run SSH command: ". /etc/os-release; case $IMAGE_ID in dakota*|utah) gsettings get org.gnome.shell favorite-apps | tr -d '[] \047' | grep -Eqx 'org\.mozilla\.firefox\.desktop,org\.mozilla\.[Tt]hunderbird\.desktop,org\.gnome\.Nautilus\.desktop,io\.github\.kolunmi\.Bazaar\.desktop,org\.gnome\.Software\.desktop,code\.desktop' ;; *) true ;; esac"
    * SSH command return code is "0"
    * Run SSH command: ". /etc/os-release; case $IMAGE_ID in dakota*|utah) gsettings get org.gnome.desktop.search-providers enabled ;; *) echo other-image ;; esac"
    * SSH command output stripped is "['io.github.kolunmi.Bazaar.desktop', 'org.gnome.Calculator.desktop']" or "other-image"

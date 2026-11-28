@smoke_suite @dakota_family
Feature: Dakota-family GNOME Shell extension set and settings
  Dakota and Utah enable the same eleven extensions by default and ship
  more that users turn on themselves. These scenarios check the exact
  default list, that the optional extensions are off, and the extension
  settings that shape the desktop.

  # Tags: untagged scenarios run on Dakota and Utah. bluefin plus the
  # feature's dakota_family runs on Utah only.
  # The harness enables its own unsafe-mode@bluefin-test extension before
  # the suite starts; the exact-list check removes that one name only.
  # Dakota's dock is not checked: Dakota moves Dash to Dock's schema into the
  # extension folder, so the shared dock defaults do not reach it there.

  Scenario: Only the eleven shipped extensions are enabled by default
    * Run command on VM: "v=$(gsettings get org.gnome.shell enabled-extensions | tr -d '[] \047' | tr ',' '\n' | grep -vx unsafe-mode@bluefin-test | LC_ALL=C sort | paste -sd, -); test x$v = xBudsLink-Companion@maniacx.github.com,appindicatorsupport@rgcjonas.gmail.com,bazaar-integration@kolunmi.github.io,blur-my-shell@aunetx,caffeine@patapon.info,custom-command-list@storageb.github.com,dash-to-dock@micxgx.gmail.com,fuzzy-application-search@mkhl.codeberg.page,gradia-integration@alexandervanhee.github.io,gsconnect@andyholmes.github.io,tilingshell@ferrarodomenico.com"
    * VM command return code is "0"

  Scenario: Optional extensions are installed but not enabled by default
    * Run command on VM: "en=$(gsettings get org.gnome.shell enabled-extensions); for u in tailscale-gnome-qs@tailscale-qs.github.io quicksettings-audio-devices-hider@marcinjahn.com quicksettings-audio-devices-renamer@marcinjahn.com power-status-color@projectbluefin.io syncthing-toggle@projectbluefin.io; do test -f /usr/share/gnome-shell/extensions/$u/metadata.json || { echo $u is not installed; exit 1; }; case $en in *$u*) echo $u is enabled by default; exit 2 ;; esac; done"
    * VM command return code is "0"

  @bluefin
  Scenario: Utah ships the Bluefin Light Style extension switched off
    * Run command on VM: "en=$(gsettings get org.gnome.shell enabled-extensions); test -f /usr/share/gnome-shell/extensions/light-style@projectbluefin.io/metadata.json && case $en in *light-style@projectbluefin.io*) false ;; *) true ;; esac"
    * VM command return code is "0"

  Scenario: Extension version validation is switched off
    * Run command on VM: "gsettings get org.gnome.shell disable-extension-version-validation | grep -qx true"
    * VM command return code is "0"

  Scenario: Tiling Shell ships its four layouts in order
    * Run command on VM: "ids=$(dconf read /org/gnome/shell/extensions/tilingshell/layouts-json | grep -o 'id.: .[A-Za-z]*' | sed 's/.* .//' | paste -sd, -); test x$ids = xHorizontal,Vertical,Quarters,Full"
    * VM command return code is "0"

  Scenario: Blur my Shell blurs the shell popups
    * Dconf path "/org/gnome/shell/extensions/blur-my-shell/popup/blur" has value "true"

  @bluefin
  Scenario: Utah's dock uses the shipped dock settings
    * Run command on VM: "gsettings get org.gnome.shell.extensions.dash-to-dock dock-fixed | grep -qx true && gsettings get org.gnome.shell.extensions.dash-to-dock running-indicator-style | tr -d '\047' | grep -qx DOTS && gsettings get org.gnome.shell.extensions.dash-to-dock transparency-mode | tr -d '\047' | grep -qx DYNAMIC"
    * VM command return code is "0"

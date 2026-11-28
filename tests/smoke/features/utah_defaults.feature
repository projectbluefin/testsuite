# Utah only: @bluefin skips Dakota and @dakota_family skips every image
# outside the Dakota family, so only Utah, which is in both, runs these.
@smoke_suite @bluefin @dakota_family
Feature: Utah system defaults
  Checks system choices Utah makes on purpose and Dakota does not.

  Scenario: SELinux is enforcing and Utah's two policy modules are installed
    * Run command on VM: "getenforce"
    * VM command output contains "Enforcing"
    * Run command on VM: "sudo -n semodule -l | awk '{print $1}' | grep -qx utah_bootc_probe"
    * VM command return code is "0"
    * Run command on VM: "sudo -n semodule -l | awk '{print $1}' | grep -qx utah-swapfile"
    * VM command return code is "0"

  Scenario: Utah's per-user desktop services are enabled for the user
    * Run command on VM: "source /tmp/session.env 2>/dev/null; bad=; for u in ublue-user-setup.service ublue-gtk3-theme-sync.service oo7-daemon.service; do systemctl --user is-enabled --quiet $u || bad=$bad$u,; done; echo not-enabled=$bad >&2; case $bad in '') true ;; *) false ;; esac"
    * VM command return code is "0"

  Scenario: oo7 replaces GNOME Keyring as the password store
    * Run command on VM: "test -x /usr/libexec/oo7-daemon && test ! -e /usr/bin/gnome-keyring-daemon"
    * VM command return code is "0"

  Scenario: GTK3 apps use the adw-gtk3 theme
    * Run command on VM: "rpm -q adw-gtk3-theme"
    * VM command return code is "0"
    * Run command on VM: "case $(gsettings get org.gnome.desktop.interface gtk-theme | tr -d '\047') in adw-gtk3|adw-gtk3-dark) true ;; *) false ;; esac"
    * VM command return code is "0"

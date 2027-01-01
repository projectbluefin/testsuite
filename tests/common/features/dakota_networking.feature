@common @dakota_only
Feature: Dakota networking, discovery, file sharing and proxy services
  Dakota ships network file system tools, local network discovery, a
  firewall, phone access, file syncing and a browser helper proxy. Each
  scenario checks that one of them is present and usable.

  Background:
    * Bluefin VM is booted and reachable over SSH

  Scenario: NFS client tools and rpcbind are installed
    * Run SSH command: "for c in mount.nfs exportfs rpcbind; do command -v $c >/dev/null || { echo missing $c; exit 1; }; done; systemctl cat rpcbind.socket rpcbind.service nfs-client.target >/dev/null"
    * SSH command return code is "0"

  @vm_only
  Scenario: Avahi answers an mDNS lookup of this machine
    * Dakota networking: avahi-daemon runs and resolves this guest's own .local name

  @vm_only
  Scenario: firewalld is healthy
    * Dakota networking: firewalld runs with a valid configuration

  @vm_only
  Scenario: firewalld has a zone for virtual machine networks
    * Dakota networking: firewalld has the libvirt zone when virtualization is installed

  # polkitd 128 logs "Started polkitd" at startup rather than "Finished loading,
  # compiling and executing". Confirm the actions and rule files exist, polkit
  # is active and logging to the journal, and no rule file logged an error.
  @vm_only
  Scenario: NetworkManager polkit rules are installed and load without errors
    * Run SSH command: "pkaction --action-id org.freedesktop.NetworkManager.settings.modify.system >/dev/null && pkaction --action-id org.freedesktop.NetworkManager.network-control >/dev/null || exit 1; files=$(sudo -n grep -rlF org.freedesktop.NetworkManager /usr/share/polkit-1/rules.d /etc/polkit-1/rules.d 2>/dev/null); [[ -n $files ]] || { echo 'missing NetworkManager polkit rules'; exit 1; }; systemctl is-active --quiet polkit.service || { echo 'polkit.service is not active'; exit 1; }; log=$(sudo -n journalctl -b --no-pager -u polkit.service) && grep -qF 'Started polkitd' <<<$log || { echo 'polkit startup record missing from journal'; exit 1; }; while IFS= read -r f; do base=${f##*/}; if grep -F -e "$f" -e "$base" <<<$log | grep -qiE 'error|exception|syntax'; then echo bad rule "$f"; grep -F -e "$f" -e "$base" <<<$log; exit 1; fi; done <<<"$files""
    * SSH command return code is "0"

  Scenario: iPhone and iPad access tools are installed
    * Run SSH command: "for c in usbmuxd ifuse; do command -v $c >/dev/null || { echo missing $c; exit 1; }; done; systemctl cat usbmuxd.service >/dev/null"
    * SSH command return code is "0"

  Scenario: Syncthing runs and has a user service for the toggle to control
    * Run SSH command: "syncthing --version >/dev/null && systemctl --user cat syncthing.service | grep -Eq '^ExecStart=.*syncthing'"
    * SSH command return code is "0"

  # Reads the activation files only, so the proxy is never started.
  Scenario: The native messaging proxy is wired for D-Bus activation
    * Run SSH command: "f=$(grep -lF xdg-native-messaging-proxy /usr/share/dbus-1/services/*.service | head -n1); [[ -n $f ]] || exit 1; unit=$(sed -n 's/^SystemdService=//p' $f); if [[ -n $unit ]]; then bin=$(systemctl --user cat $unit | sed -n 's/^ExecStart=[-@:+!]*//p' | tail -n1); else bin=$(sed -n 's/^Exec=//p' $f); fi; bin=${bin%% *}; case $bin in */xdg-native-messaging-proxy) test -x $bin ;; *) echo unexpected binary $bin from $f; exit 1 ;; esac"
    * SSH command return code is "0"

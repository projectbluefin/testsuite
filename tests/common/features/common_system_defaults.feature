@common @bluefin
Feature: Bluefin system defaults
  Reads, without changing anything, the system defaults Dakota and Utah
  apply on every boot: kernel settings, swap, services that ship off,
  password rules and shell defaults.

  # Each command checks only on Dakota (IMAGE_ID dakota*) and Utah (IMAGE_ID
  # utah). Other images that run this suite, such as bluefin:lts-testing from
  # projectbluefin/common, print other-image (or take the true arm) instead.

  Background:
    * Bluefin VM is booted and reachable over SSH

  Scenario: kexec is blocked and there is no zram swap device
    * Run SSH command: ". /etc/os-release; case $IMAGE_ID in dakota*|utah) cat /proc/sys/kernel/kexec_load_disabled ;; *) echo other-image ;; esac"
    * SSH command output stripped is "1" or "other-image"
    * Run SSH command: ". /etc/os-release; case $IMAGE_ID in dakota*|utah) test ! -e /sys/block/zram0 ;; *) true ;; esac"
    * SSH command return code is "0"

  # Containers do not mount /var/swap/swapfile.
  @vm_only
  Scenario: The disk swapfile is in use
    * Run SSH command: ". /etc/os-release; case $IMAGE_ID in dakota*|utah) grep -q '^/var/swap/swapfile[[:space:]]' /proc/swaps ;; *) true ;; esac"
    * SSH command return code is "0"

  Scenario: Services that ship turned off are installed and disabled
    * Run SSH command: ". /etc/os-release; case $IMAGE_ID in dakota*|utah) bad=; for u in libvirtd.socket virtqemud.socket rpcbind.socket sysstat-collect.timer lm_sensors.service kanata.service nfs-server.service; do case $(systemctl is-enabled $u 2>/dev/null) in disabled) ;; *) bad=$bad$u, ;; esac; done; echo not-disabled=$bad ;; *) echo other-image ;; esac"
    * SSH command output stripped is "not-disabled=" or "other-image"

  Scenario: The NFS client is on and the Syncthing user service is off
    * Run SSH command: ". /etc/os-release; case $IMAGE_ID in dakota*|utah) systemctl is-enabled nfs-client.target ;; *) echo other-image ;; esac"
    * SSH command output stripped is "enabled" or "other-image"
    * Run SSH command: ". /etc/os-release; case $IMAGE_ID in dakota*|utah) systemctl --user is-enabled syncthing.service ;; *) echo other-image ;; esac"
    * SSH command output stripped is "disabled" or "other-image"

  Scenario: The password quality rules are installed
    * Run SSH command: ". /etc/os-release; case $IMAGE_ID in dakota*|utah) f=/etc/security/pwquality.conf.d/10-pwquality.conf; grep -Eqx 'minlen *= *8' $f && grep -Eqx 'minclass *= *3' $f && grep -Eqx 'dictcheck *= *0' $f ;; *) true ;; esac"
    * SSH command return code is "0"

  Scenario: The shell message of the day is off by default and dconf reads the distro defaults
    * Run SSH command: ". /etc/os-release; case $IMAGE_ID in dakota*|utah) bash -lc 'echo MOTD=$BLUEFIN_SHELL_ENABLE_MOTD' | grep -qx MOTD=0 ;; *) true ;; esac"
    * SSH command return code is "0"
    * Run SSH command: ". /etc/os-release; case $IMAGE_ID in dakota*|utah) grep -qx system-db:distro /etc/dconf/profile/user ;; *) true ;; esac"
    * SSH command return code is "0"

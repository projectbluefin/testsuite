@smoke_suite
Feature: System health smoke checks
  Validates the booted image is healthy, identifiable as Bluefin, and has
  enough free root filesystem space for normal operation.

  # geoclue.service is VM-only and ignored in the step. Dakota's NFS units
  # (nfs-idmapd, rpc-statd) failed here until projectbluefin/dakota#1876.
  # systemd-modules-load.service fails on the Dakota NVIDIA images because
  # /etc/modules-load.d/nvidia.conf forces the NVIDIA modules and the VM has no
  # NVIDIA GPU; the step excuses it only in a VM without an NVIDIA PCI device,
  # when it exited with an error code, and only when the journal of its last
  # run is exactly the no-GPU signature: nvidia.conf's modules fail only with
  # "No such device" or "Device or resource busy", and at least one with each.
  @health @systemd @sla_10s
  Scenario: No failed systemd units at boot
    * No failed systemd units at boot

  @health @journal @sla_10s
  Scenario: No critical journal errors at boot
    * No critical kernel errors in journal

  @health @dakota_family
  Scenario: Bluefin image identity is present in /etc/os-release
    * Run command on VM: ". /etc/os-release; [ $NAME = Bluefin ] && [ $DEFAULT_HOSTNAME = bluefin ] && case $IMAGE_ID in dakota*) [ $VERSION_CODENAME = Dakotaraptor ] ;; utah) [ $VERSION_CODENAME = Utahraptor ] ;; *) false ;; esac"
    * VM command return code is "0"

  @health @dakota_family
  Scenario: bootc status shows a known image reference
    * bootc status shows a valid image reference

  @health @storage
  Scenario: Writable system storage has more than 15 percent free space
    * Writable system storage has at least "15" percent free space

  @health @network
  Scenario: External DNS resolves external hosts
    * External DNS resolves external hosts

  @system_health @ujust @sla_10s
  Scenario: ujust is available and lists at least one task
    * ujust is on PATH and returns exit 0
    * ujust --list prints at least one task
    * Run command on VM: ". /etc/os-release; case $IMAGE_ID in dakota*|utah) ujust --summary | xargs -n1 | grep -qx bios-info ;; esac"
    * VM command return code is "0"

  # Pending: `ujust report --confirm` validation ships in a `just` template change
  # that is not yet in the images CI boots; needs an image rebuild first.
  @system_health @ujust @ujust_report @pending
  Scenario: ujust report confirm validation rejects invalid inputs
    * ujust is on PATH and returns exit 0
    * ujust report --confirm rejects non-integer issue number
    * ujust report --confirm without issue number prints error

  # Re-activated: quarantined in #521 for projectbluefin/dakota#841. That
  # regression was composefs stripping security.capability xattrs from a
  # multi-layer OCI image; newuidmap/newgidmap (shadow-utils %caps) carry the
  # signal for that class and must stay active so a recurrence is caught.
  #
  # ping was dropped from this check: Fedora's iputils ships /usr/bin/ping
  # without a file capability (plain 0755; only clockdiff/arping get
  # %caps(cap_net_raw=p)) and relies on net.ipv4.ping_group_range for
  # unprivileged ping instead. A cap_net_raw assertion can never pass on a
  # Fedora-based image, so it only produced a deterministic false failure
  # (projectbluefin/bluefin#989 smoke-b) rather than a real regression signal.
  @health @composefs @regression @sla_10s
  Scenario: composefs preserves file capabilities on newuidmap and newgidmap
    * newuidmap and newgidmap retain their security.capability xattrs

  @health @gdm @regression @sla_10s
  Scenario: System boots to display manager, not emergency console
    * gdm.service is active
    * graphical.target is active

  @health @tailscale @sla_10s
  Scenario: tailscale is installed and daemon is running
    * tailscale is installed and daemon is running

  # Dakota ships Common's uupd.timer since projectbluefin/dakota#2002, which
  # fires four times a day (00,06,12,18:00, projectbluefin/testsuite#1557).
  # Utah still installs upstream's daily 04:00 timer over Common's.
  @health @uupd @sla_10s @skip_common_composed
  Scenario: uupd auto-updater is installed and configured
    * uupd auto-updater is installed and configured
    * Run command on VM: ". /etc/os-release; set -f; case $IMAGE_ID in dakota*) want='OnCalendar=*-*-*_00,06,12,18:00:00' ;; utah) want='OnCalendar=*-*-*_04:00:00' ;; *) exit 0 ;; esac; active=$(systemctl is-active uupd.timer | paste -sd, - | tr ' ' '_'); cal=$(systemctl show uupd.timer -p TimersCalendar --value | grep -o 'OnCalendar=[^;]*' | sed 's/ *$//' | paste -sd, - | tr ' ' '_'); [ x$active = xactive ] && [ x$cal = x$want ] || { echo uupd.timer active=$active cal=$cal want=$want >&2; exit 1; }"
    * VM command return code is "0"

  @health @fastfetch @sla_10s
  Scenario: fastfetch is present and operational
    * fastfetch is present and operational
    * Run command on VM: ". /etc/os-release; case $IMAGE_ID in dakota*|utah) grep -qx 'alias fastfetch=.ublue-fastfetch.' /etc/profile.d/ublue-fastfetch.sh && test -x /usr/bin/ublue-fastfetch ;; esac"
    * VM command return code is "0"

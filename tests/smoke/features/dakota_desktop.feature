@smoke_suite
Feature: Dakota desktop identity
  Validates Dakota-specific desktop components that differ from Bluefin and
  must remain present for basic usability. Each scenario carries its own image
  tag: @dakota_only for Dakota's own pieces, @dakota_family where Utah ships
  the same thing.

  @dakota_only
  Scenario: ghostty is available as Dakota's terminal
    * Run command on VM: "ghostty --version && test -f /usr/share/applications/com.mitchellh.ghostty.desktop"
    * VM command return code is "0"

  @dakota_only
  Scenario: uutils provides the coreutils commands
    * Run command on VM: "readlink -f /usr/bin/ls"
    * VM command output contains "uutils-coreutils"
    * Run command on VM: "test -x /usr/bin/env && ! readlink -f /usr/bin/env | grep -q uutils"
    * VM command return code is "0"

  # CI masks brew-setup.service at boot, so brew is never unpacked in this lane;
  # check the shipped payload and unit. The startup lane checks the unpacked brew.
  @dakota_only
  Scenario: Homebrew ships with its first-boot setup service
    * Run command on VM: "test -f /usr/share/homebrew.tar.zst && test -f /usr/lib/systemd/system/brew-setup.service"
    * VM command return code is "0"

  @dakota_family
  Scenario: distrobox is available
    * Run command on VM: "distrobox --version"
    * VM command return code is "0"

  @dakota_family
  Scenario: Tailscale Setup app ships with its helper
    * Run command on VM: "test -x /usr/libexec/dakota-tailscale-setup && grep -qx 'Exec=/usr/libexec/dakota-tailscale-setup' /usr/share/applications/org.projectbluefin.dakota.TailscaleSetup.desktop"
    * VM command return code is "0"

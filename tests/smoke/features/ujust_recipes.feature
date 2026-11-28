@smoke_suite @dakota_family
Feature: ujust recipes per Bluefin variant
  Dakota and Utah each ship their own ujust justfiles on top of
  projectbluefin/common's. These scenarios check the recipes each variant
  must offer, and that Utah's placeholder and banner recipes behave.

  # Tags: untagged scenarios run on Dakota and Utah. dakota_only runs on
  # Dakota only. bluefin plus the feature's dakota_family runs on Utah only.
  # ujust --show NAME prints a recipe without running it, and exits 0 only
  # when a recipe or alias with exactly that name exists.

  Scenario: Both variants ship the shared recipe set
    * Run command on VM: "for r in bios-info clean-system logs-this-boot logs-last-boot install-system-flatpaks setup-virtualization rebase-helper kargs update toggle-updates changelogs report powerwash toggle-tpm2; do ujust --show $r >/dev/null 2>&1 || { echo missing recipe $r; exit 1; }; done"
    * VM command return code is "0"

  @dakota_only
  Scenario: Dakota ships its Secure Boot and network-monitoring recipes and the helper they call
    * Run command on VM: "for r in enroll-secure-boot-key secure-boot-status check-anticheat reseal-tpm-unlock toggle-network-monitoring benchmark device-info; do ujust --show $r >/dev/null 2>&1 || { echo missing recipe $r; exit 1; }; done; test -x /usr/libexec/dakota-secure-boot || { echo missing /usr/libexec/dakota-secure-boot; exit 2; }"
    * VM command return code is "0"

  @bluefin
  Scenario: Utah's Secure Boot recipes are placeholders that explain and exit 1
    * Run command on VM: "for r in enroll-secure-boot-key secure-boot-status check-anticheat reseal-tpm-unlock; do out=$(ujust $r 2>&1) && { echo $r exited 0; exit 1; }; echo $out | grep -q Utah || { echo $r does not name Utah; exit 2; }; echo $out | grep -q 1225 || { echo $r does not name utah#1225; exit 3; }; done"
    * VM command return code is "0"

  @bluefin
  Scenario: Utah's toggle-user-motd turns the welcome banner off and back on
    * Run command on VM: "f=${XDG_CONFIG_HOME:-$HOME/.config}/uwelcome/disabled; before=$(test -e $f && echo off || echo on); ujust toggle-user-motd >/dev/null 2>&1; mid=$(test -e $f && echo off || echo on); ujust toggle-user-motd >/dev/null 2>&1; after=$(test -e $f && echo off || echo on); test $mid != $before && test $after = $before"
    * VM command return code is "0"

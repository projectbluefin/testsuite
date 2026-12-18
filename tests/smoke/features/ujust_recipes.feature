@smoke_suite @dakota_family
Feature: ujust recipes per Bluefin variant
  Dakota and Utah each ship their own ujust justfiles on top of
  projectbluefin/common's. These scenarios check the recipes each variant
  must offer, and Utah's Secure Boot and banner behavior.

  # Tags: untagged scenarios run on Dakota and Utah. dakota_only runs on
  # Dakota only. bluefin plus the feature's dakota_family runs on Utah only.
  # ujust --show NAME prints a recipe without running it, and exits 0 only
  # when a recipe or alias with exactly that name exists.

  # toggle-updates and powerwash left this list with projectbluefin/common#1753
  # (2026-12-06): both actions now belong to ChairLift, so neither variant
  # ships a ujust recipe for them any more.
  # Dakota dropped setup-virtualization in projectbluefin/dakota#2139;
  # Utah still ships it in its variant justfile.
  # Dakota dropped kargs in projectbluefin/dakota#2152; Utah still ships it
  # in its variant justfile.
  Scenario: Both variants ship the shared recipe set
    * Run command on VM: "for r in bios-info clean-system logs-this-boot logs-last-boot install-system-flatpaks rebase-helper update changelogs report toggle-tpm2; do ujust --show $r >/dev/null || { echo Could not show recipe $r >&2; exit 1; }; done"
    * VM command return code is "0"

  @bluefin
  Scenario: Utah ships its virtualization setup recipe
    * Run command on VM: "ujust --show setup-virtualization >/dev/null"
    * VM command return code is "0"

  @bluefin
  Scenario: Utah ships its kernel arguments recipe
    * Run command on VM: "ujust --show kargs >/dev/null"
    * VM command return code is "0"

  @dakota_only
  Scenario: Dakota ships its Secure Boot and network-monitoring recipes and the helper they call
    * Run command on VM: "for r in enroll-secure-boot-key secure-boot-status check-anticheat reseal-tpm-unlock toggle-network-monitoring benchmark device-info; do ujust --show $r >/dev/null 2>&1 || { echo missing recipe $r; exit 1; }; done; test -x /usr/libexec/dakota-secure-boot || { echo missing /usr/libexec/dakota-secure-boot; exit 2; }"
    * VM command return code is "0"

  @bluefin
  Scenario: Utah's Secure Boot recipes report state without changing disk unlock
    * Run command on VM: "out=$(ujust enroll-secure-boot-key 2>&1); rc=$?; test $rc -eq 1 && echo $out | grep -q Utah"
    * VM command return code is "0"
    * Run command on VM: "test -x /usr/libexec/utah-secure-boot || { echo missing /usr/libexec/utah-secure-boot >&2; exit 1; }; d=$(mktemp -d) || exit 1; trap 'rm -rf $d' EXIT; echo '#!/bin/sh' > $d/helper; echo 'echo helper-$1' >> $d/helper; chmod +x $d/helper; for pair in secure-boot-status:status check-anticheat:anticheat; do r=${pair%:*}; action=${pair#*:}; out=$(UTAH_SECURE_BOOT=$d/helper ujust $r 2>&1) || exit 2; echo $out | grep -qx helper-$action || exit 3; done"
    * VM command return code is "0"
    * Run command on VM: "ujust --show reseal-tpm-unlock >/dev/null 2>&1"
    * VM command return code is "0"

  @bluefin
  Scenario: Utah's toggle-user-motd turns the welcome banner off and back on
    * Run command on VM: "f=${XDG_CONFIG_HOME:-$HOME/.config}/uwelcome/disabled; before=$(test -e $f && echo off || echo on); ujust toggle-user-motd >/dev/null 2>&1; mid=$(test -e $f && echo off || echo on); ujust toggle-user-motd >/dev/null 2>&1; after=$(test -e $f && echo off || echo on); test $mid != $before && test $after = $before"
    * VM command return code is "0"

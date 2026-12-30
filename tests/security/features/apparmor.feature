@security @apparmor @dakota_only
Feature: Dakota AppArmor protection at boot
  Background:
    * Bluefin VM is booted and reachable over SSH

  Scenario: The kernel and service enable AppArmor without SELinux
    * Run SSH command: "sudo grep -Eq '(^|,)apparmor(,|$)' /sys/kernel/security/lsm"
    * SSH command return code is "0"
    * Run SSH command: "cat /sys/module/apparmor/parameters/enabled"
    * SSH command return code is "0"
    * SSH command output "is" "Y"
    * Run SSH command: "test ! -e /sys/fs/selinux"
    * SSH command return code is "0"
    * Run SSH command: "systemctl is-active apparmor.service"
    * SSH command return code is "0"

  @profiles
  Scenario: Dakota enforces its baseline profiles
    * The Dakota AppArmor profiles are enforced

  @profiles
  Scenario: AppArmor reloads the local libvirt rule on a read-only composefs root
    * AppArmor reloads Dakota's local override on composefs
    * The Dakota AppArmor profiles are enforced

  @no_denials
  Scenario: No AppArmor denials since boot
    * No AppArmor denials were logged since boot

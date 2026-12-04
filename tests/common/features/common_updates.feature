@common @bluefin
Feature: Bluefin automatic-update setup
  Dakota and Utah update through uupd, started by a daily timer. These
  scenarios read the timer, the service, its config, the polkit action
  Control Center uses to stage an update, and the countme timer. None of
  them starts, stops or changes a unit.

  # Each command asserts only on Dakota (IMAGE_ID dakota*) and Utah
  # (IMAGE_ID utah). Other images that run this suite take the true arm.
  # The timer and config scenarios read files the distro ships; Common's
  # composed candidate image replaces them with Common's own, so they carry
  # @skip_common_composed and the environment skips them there (#1404).

  Background:
    * Bluefin VM is booted and reachable over SSH

  @skip_common_composed
  Scenario: uupd.timer is enabled, active and fires once a day at 04:00
    * Run SSH command: ". /etc/os-release; set -f; case $IMAGE_ID in dakota*|utah) cal=$(systemctl show uupd.timer -p TimersCalendar --value | grep -o 'OnCalendar=[^;]*' | sed 's/ *$//' | paste -sd, -); test $(systemctl is-enabled uupd.timer) = enabled && test $(systemctl is-active uupd.timer) = active && [ x${cal// /_} = x'OnCalendar=*-*-*_04:00:00' ] ;; *) true ;; esac"
    * SSH command return code is "0"

  Scenario: uupd skips distrobox and only runs on mains power
    * Run SSH command: ". /etc/os-release; case $IMAGE_ID in dakota*|utah) systemctl show uupd.service -p ExecStart --value | grep -q -- --disable-module-distrobox && systemctl cat uupd.service | grep -qx ConditionACPower=true ;; *) true ;; esac"
    * SSH command return code is "0"

  @skip_common_composed
  Scenario: uupd's config turns the hardware checks on
    * Run SSH command: ". /etc/os-release; case $IMAGE_ID in dakota*|utah) jq -e '.checks.hardware.enable == true' /etc/uupd/config.json >/dev/null ;; *) true ;; esac"
    * SSH command return code is "0"

  Scenario: Control Center's bootc staging action asks for an administrator
    * Run SSH command: ". /etc/os-release; case $IMAGE_ID in dakota*|utah) pkaction --action-id io.projectbluefin.chairlift.bootc.stage --verbose | grep -Eq 'implicit active: +auth_admin_keep$' && pkaction --action-id io.projectbluefin.chairlift.bootc.stage --verbose | grep -Eq 'implicit any: +auth_admin$' ;; *) true ;; esac"
    * SSH command return code is "0"

  Scenario: The countme timer is enabled and active
    * Run SSH command: ". /etc/os-release; case $IMAGE_ID in dakota*|utah) test $(systemctl is-enabled projectbluefin-countme.timer) = enabled && test $(systemctl is-active projectbluefin-countme.timer) = active ;; *) true ;; esac"
    * SSH command return code is "0"

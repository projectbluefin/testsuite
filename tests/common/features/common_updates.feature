@common @bluefin
Feature: Bluefin automatic-update setup
  Dakota and Utah update through uupd, started by a timer. These
  scenarios read the timer, the service, its config, the polkit action
  Control Center uses to stage an update, and the countme timer. None of
  them starts, stops or changes a unit.

  # Each command asserts only on Dakota (IMAGE_ID dakota*) and Utah
  # (IMAGE_ID utah). Other images that run this suite take the true arm.
  # The timer scenario reads a file the distro ships; Common's composed
  # candidate image replaces it with Common's own, so it carries
  # @skip_common_composed and the environment skips it there (#1404).

  Background:
    * Bluefin VM is booted and reachable over SSH

  # Dakota ships Common's uupd.timer since projectbluefin/dakota#2002, which
  # fires four times a day (00,06,12,18:00, projectbluefin/testsuite#1551).
  # Utah still installs upstream's daily 04:00 timer over Common's.
  @skip_common_composed
  Scenario: uupd.timer is enabled, active and fires on the distro's schedule
    * Run SSH command: ". /etc/os-release; set -f; want=; case $IMAGE_ID in dakota*) want='OnCalendar=*-*-*_00,06,12,18:00:00' ;; utah) want='OnCalendar=*-*-*_04:00:00' ;; esac; [ -z "$want" ] || { cal=$(systemctl show uupd.timer -p TimersCalendar --value | grep -o 'OnCalendar=[^;]*' | sed 's/ *$//' | paste -sd, -); test $(systemctl is-enabled uupd.timer) = enabled && test $(systemctl is-active uupd.timer) = active && [ x${cal// /_} = x$want ]; }"
    * SSH command return code is "0"

  Scenario: uupd skips distrobox and only runs on mains power
    * Run SSH command: ". /etc/os-release; case $IMAGE_ID in dakota*|utah) systemctl show uupd.service -p ExecStart --value | grep -q -- --disable-module-distrobox && systemctl cat uupd.service | grep -qx ConditionACPower=true ;; *) true ;; esac"
    * SSH command return code is "0"

  # uupd reads /etc/uupd/config.json only as an override: a key it leaves
  # out keeps uupd's built-in default, and checks.hardware.enable defaults to
  # true. Dakota now ships Common's config, which has no checks key (#1550),
  # so ask uupd for the setting it applies instead of reading the file, and
  # make sure the timer's service does not switch the checks off on its
  # command line. Common ships the same config, so no composed-image skip.
  Scenario: uupd's config turns the hardware checks on
    * Run SSH command: ". /etc/os-release; case $IMAGE_ID in dakota*|utah) uupd config-dump | jq -e '.checks.hardware.enable == true' >/dev/null && ! systemctl show uupd.service -p ExecStart --value | grep -q -- --hw-check=false ;; *) true ;; esac"
    * SSH command return code is "0"

  Scenario: Control Center's bootc staging action asks for an administrator
    * Run SSH command: ". /etc/os-release; case $IMAGE_ID in dakota*|utah) pkaction --action-id io.projectbluefin.chairlift.bootc.stage --verbose | grep -Eq 'implicit active: +auth_admin_keep$' && pkaction --action-id io.projectbluefin.chairlift.bootc.stage --verbose | grep -Eq 'implicit any: +auth_admin$' ;; *) true ;; esac"
    * SSH command return code is "0"

  Scenario: The countme timer is enabled and active
    * Run SSH command: ". /etc/os-release; case $IMAGE_ID in dakota*|utah) test $(systemctl is-enabled projectbluefin-countme.timer) = enabled && test $(systemctl is-active projectbluefin-countme.timer) = active ;; *) true ;; esac"
    * SSH command return code is "0"

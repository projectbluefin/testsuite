# systemd-homed activation, LUKS, PAM, and separate /var storage require a
# booted VM; nested containers wedge systemd-homed in creating/inactive.
@common @dakota_only @vm_only
Feature: systemd-homed administrator accounts on Dakota
  On Dakota an administrator is a member of wheel, and the image's sudoers
  grants wheel "ALL=(ALL) ALL". A homed account's groups come from its own
  record through nss-systemd, merged with /etc/group. These scenarios prove
  that "administrator" means the same for a homed account: wheel lists it,
  sudo's policy covers it, a standard account gets neither, and a promotion
  takes effect at once. Each scenario removes its account when it ends.

  Background:
    * Bluefin VM is booted and reachable over SSH
    * systemd-homed test user "hm-adm" with password "Hm-Adm-3Js8-wd47" is absent now and removed again when the scenario ends

  Scenario: An account created as an administrator lists wheel in its record
    * systemd-homed test user "hm-adm" is created with password "Hm-Adm-3Js8-wd47" and homectl options "--storage=directory --member-of=wheel"
    * SSH command return code is "0"
    * Run SSH command: "sudo -n homectl inspect --json=short hm-adm | jq -r '.memberOf | join(",")'"
    * SSH command output stripped "is" "wheel"

  Scenario: The wheel group lists the homed administrator and keeps every member it already had
    * systemd-homed test user "hm-adm" is created with password "Hm-Adm-3Js8-wd47" and homectl options "--storage=directory --member-of=wheel"
    * SSH command return code is "0"
    * Run SSH command: "files=$(getent -s files group wheel | cut -d: -f4); merged=$(getent group wheel | cut -d: -f4); ok=merged; for u in $(echo $files | tr , ' ') hm-adm; do case ,$merged, in *,$u,*) ;; *) ok=missing-$u ;; esac; done; echo $ok"
    * SSH command output stripped "is" "merged"

  Scenario: id lists wheel among the homed administrator's groups
    * systemd-homed test user "hm-adm" is created with password "Hm-Adm-3Js8-wd47" and homectl options "--storage=directory --member-of=wheel"
    * SSH command return code is "0"
    * Run SSH command: "id -nG hm-adm | grep -qw wheel; echo rc=$?"
    * SSH command output stripped "is" "rc=0"

  Scenario: sudo's policy lets the homed administrator run any command
    * systemd-homed test user "hm-adm" is created with password "Hm-Adm-3Js8-wd47" and homectl options "--storage=directory --member-of=wheel"
    * SSH command return code is "0"
    * Run SSH command: "sudo -n sudo -l -U hm-adm 2>&1"
    * SSH command return code is "0"
    * SSH command output contains "User hm-adm may run the following commands on"
    * SSH command output contains "(ALL) ALL"

  Scenario: A standard homed account is not an administrator
    * systemd-homed test user "hm-adm" is created with password "Hm-Adm-3Js8-wd47" and homectl options "--storage=directory"
    * SSH command return code is "0"
    * Run SSH command: "id -nG hm-adm | grep -qw wheel; echo rc=$?"
    * SSH command output stripped "is" "rc=1"
    * Run SSH command: "sudo -n sudo -l -U hm-adm 2>&1"
    * SSH command return code is "0"
    * SSH command output does not contain "(ALL) ALL"

  Scenario: Promoting an existing account to administrator takes effect without a reboot
    * systemd-homed test user "hm-adm" is created with password "Hm-Adm-3Js8-wd47" and homectl options "--storage=directory"
    * SSH command return code is "0"
    * systemd-homed test user "hm-adm" is updated with password "Hm-Adm-3Js8-wd47" and homectl options "--member-of=wheel"
    * SSH command return code is "0"
    * Run SSH command: "id -nG hm-adm | grep -qw wheel; echo rc=$?"
    * SSH command output stripped "is" "rc=0"

  Scenario: Each homed account gets its own primary group with the same number as its UID
    * systemd-homed test user "hm-adm" is created with password "Hm-Adm-3Js8-wd47" and homectl options "--storage=directory"
    * SSH command return code is "0"
    * Run SSH command: "uid=$(id -u hm-adm); test "$(id -g hm-adm)" = "$uid" && test "$(getent group hm-adm | cut -d: -f3)" = "$uid" && echo same-id"
    * SSH command output stripped "is" "same-id"

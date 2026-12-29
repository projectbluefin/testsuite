# systemd-homed activation, LUKS, PAM, and separate /var storage require a
# booted VM; nested containers wedge systemd-homed in creating/inactive.
@common @dakota_only @vm_only
Feature: systemd-homed keeps working through a restart and refused requests on Dakota
  systemd-homed keeps each account's record in /var/lib/systemd/home and
  reads it again when it starts. These scenarios prove that a restart keeps
  accounts usable, that wrong passwords do not crash the service, and that
  homed refuses to create an account whose name a traditional account
  already uses. Every account is removed again when its scenario ends.

  Background:
    * Bluefin VM is booted and reachable over SSH
    * systemd-homed test user "hm-svc" with password "Hm-Svc-9Pb4-lx37" is absent now and removed again when the scenario ends

  Scenario: Accounts survive a restart of systemd-homed
    * systemd-homed test user "hm-svc" is created with password "Hm-Svc-9Pb4-lx37" and homectl options "--storage=directory"
    * SSH command return code is "0"
    * Run SSH command: "before=$(systemctl show -p MainPID --value systemd-homed.service); sudo -n systemctl restart systemd-homed.service && test "$(systemctl show -p MainPID --value systemd-homed.service)" != "$before" && systemctl is-active systemd-homed.service"
    * SSH command return code is "0"
    * SSH command output stripped "is" "active"
    * Run SSH command: "sudo -n busctl --json=short call org.freedesktop.home1 /org/freedesktop/home1 org.freedesktop.home1.Manager GetHomeByName s hm-svc | jq -r '.data[1]'"
    * SSH command output stripped "is" "inactive"
    * homectl "authenticate" runs for systemd-homed test user "hm-svc" with password "Hm-Svc-9Pb4-lx37"
    * SSH command return code is "0"

  Scenario: Refused passwords do not crash or restart systemd-homed
    * systemd-homed test user "hm-svc" is created with password "Hm-Svc-9Pb4-lx37" and homectl options "--storage=directory"
    * SSH command return code is "0"
    * Run SSH command: "pid=$(systemctl show -p MainPID --value systemd-homed.service); for n in 1 2 3; do sudo -n busctl call org.freedesktop.home1 /org/freedesktop/home1 org.freedesktop.home1.Manager AuthenticateHome ss hm-svc '{"password":["wrong-'$n'"]}' >/dev/null 2>&1 && echo accepted-$n; done; test "$pid" != 0 && test "$(systemctl show -p MainPID --value systemd-homed.service)" = "$pid" && echo same-pid"
    * SSH command output stripped "is" "same-pid"
    * Run SSH command: "sudo -n busctl call org.freedesktop.home1 /org/freedesktop/home1 org.freedesktop.home1.Manager AuthenticateHome ss hm-svc '{"password":["wrong-4"]}' 2>&1"
    * Last command exits with non-zero status
    * SSH command output contains "Password for home hm-svc is incorrect or not sufficient for authentication"
    * homectl "authenticate" runs for systemd-homed test user "hm-svc" with password "Hm-Svc-9Pb4-lx37"
    * SSH command return code is "0"

  Scenario: systemd-homed refuses an account name that a traditional account already uses
    * systemd-homed test user "hm-svc-trad" with password "Hm-Svc-9Pb4-lx37" is absent now and removed again when the scenario ends
    * Run SSH command: "sudo -n useradd -M -s /usr/bin/nologin hm-svc-trad 2>&1 && trap 'sudo -n userdel hm-svc-trad' EXIT && sudo -n bash -c 'NEWPASSWORD=$(head -c 18 /dev/urandom | base64) && export NEWPASSWORD && exec timeout 120 homectl create hm-svc-trad --storage=directory --enforce-password-policy=no </dev/null 2>&1'; echo rc=$?"
    * SSH command output contains "Specified user name hm-svc-trad exists in the NSS user database, refusing."
    * SSH command output does not contain "rc=0"
    * Run SSH command: "getent passwd hm-svc-trad; echo rc=$?"
    * SSH command output stripped "is" "rc=2"

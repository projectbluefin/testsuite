# systemd-homed activation, LUKS, PAM, and separate /var storage require a
# booted VM; nested containers wedge systemd-homed in creating/inactive.
@common @dakota_only @vm_only
Feature: systemd-homed directory accounts on Dakota
  Dakota runs systemd-homed (systemd 262.1, enabled by systemd's own preset)
  and lists pam_systemd_home in its login stacks. Each scenario creates a
  throwaway homed account with plain directory storage, which needs neither
  disk encryption nor btrfs, and removes it again when the scenario ends,
  pass or fail. The homed steps hand passwords to homectl on standard input,
  never on a command line. Wrong passwords go to homed's D-Bus API with
  busctl, because homectl asks again after a refused password and would wait
  for an answer that never comes over SSH.

  Background:
    * Bluefin VM is booted and reachable over SSH
    * systemd-homed test user "hm-dir" with password "Hm-Dir-4k7Q-pz92" is absent now and removed again when the scenario ends

  Scenario: systemd-homed is enabled, running and answering on the system bus
    * Run SSH command: "systemctl is-enabled systemd-homed.service"
    * SSH command return code is "0"
    * SSH command output stripped "is" "enabled"
    * Run SSH command: "systemctl is-active systemd-homed.service"
    * SSH command output stripped "is" "active"
    * Run SSH command: "sudo -n busctl --json=short call org.freedesktop.home1 /org/freedesktop/home1 org.freedesktop.home1.Manager ListHomes | jq -r .type"
    * SSH command return code is "0"
    * SSH command output stripped "is" "a(susussso)"

  Scenario: A new directory account records the storage and the name the administrator gave it
    * systemd-homed test user "hm-dir" is created with password "Hm-Dir-4k7Q-pz92" and homectl options "--storage=directory --real-name='Homed Directory Test' --shell=/bin/bash"
    * SSH command return code is "0"
    * Run SSH command: "sudo -n homectl inspect hm-dir | sed -n 's/^ *Storage: //p'"
    * SSH command output stripped "is" "directory (no encryption)"
    * Run SSH command: "sudo -n homectl inspect --json=short hm-dir | jq -r .realName"
    * SSH command output stripped "is" "Homed Directory Test"
    * Run SSH command: "sudo -n test -d /home/hm-dir.homedir && echo present"
    * SSH command output stripped "is" "present"

  Scenario: The account resolves through NSS with a UID from homed's range, and with its own home and shell only while the home is active
    * systemd-homed test user "hm-dir" is created with password "Hm-Dir-4k7Q-pz92" and homectl options "--storage=directory --shell=/bin/bash"
    * SSH command return code is "0"
    * Run SSH command: "getent passwd hm-dir | cut -d: -f1,6,7"
    * SSH command return code is "0"
    * SSH command output stripped "is" "hm-dir:/:/usr/bin/systemd-home-fallback-shell"
    * Run SSH command: "uid=$(getent passwd hm-dir | cut -d: -f3); test "$uid" = "$(sudo -n busctl --json=short call org.freedesktop.home1 /org/freedesktop/home1 org.freedesktop.home1.Manager GetHomeByName s hm-dir | jq -r '.data[0]')" && test "$uid" -ge 60001 && test "$uid" -le 60513 && echo uid-ok"
    * SSH command output stripped "is" "uid-ok"
    * homectl "activate" runs for systemd-homed test user "hm-dir" with password "Hm-Dir-4k7Q-pz92"
    * SSH command return code is "0"
    * Run SSH command: "rec=$(sudo -n timeout 60 homectl inspect hm-dir 2>&1); dir=$(printf '%s\n' "$rec" | sed -n 's/^ *Directory: //p'); sh=$(printf '%s\n' "$rec" | sed -n 's/^ *Shell: //p'); got=$(getent passwd hm-dir | cut -d: -f6,7); echo "record=$dir:$sh nss=$got"; test -n "$dir" && test "$got" = "$dir:$sh" && test "$sh" = /bin/bash && echo nss-follows-record"
    * SSH command output contains "nss-follows-record"

  Scenario: The right password authenticates the account and a wrong one is refused
    * systemd-homed test user "hm-dir" is created with password "Hm-Dir-4k7Q-pz92" and homectl options "--storage=directory"
    * SSH command return code is "0"
    * homectl "authenticate" runs for systemd-homed test user "hm-dir" with password "Hm-Dir-4k7Q-pz92"
    * SSH command return code is "0"
    * Run SSH command: "sudo -n busctl call org.freedesktop.home1 /org/freedesktop/home1 org.freedesktop.home1.Manager AuthenticateHome ss hm-dir '{"password":["not-the-password"]}' 2>&1"
    * Last command exits with non-zero status
    * SSH command output contains "Password for home hm-dir is incorrect or not sufficient for authentication"

  Scenario: Activating and deactivating the account change the state homed reports
    * systemd-homed test user "hm-dir" is created with password "Hm-Dir-4k7Q-pz92" and homectl options "--storage=directory"
    * SSH command return code is "0"
    * Run SSH command: "sudo -n busctl --json=short call org.freedesktop.home1 /org/freedesktop/home1 org.freedesktop.home1.Manager GetHomeByName s hm-dir | jq -r '.data[1]'"
    * SSH command output stripped "is" "inactive"
    * homectl "activate" runs for systemd-homed test user "hm-dir" with password "Hm-Dir-4k7Q-pz92"
    * SSH command return code is "0"
    * Run SSH command: "sudo -n busctl --json=short call org.freedesktop.home1 /org/freedesktop/home1 org.freedesktop.home1.Manager GetHomeByName s hm-dir | jq -r '.data[1]'"
    * SSH command output stripped "is" "active"
    * Run SSH command: "sudo -n homectl deactivate hm-dir 2>&1"
    * SSH command return code is "0"
    * Run SSH command: "sudo -n busctl --json=short call org.freedesktop.home1 /org/freedesktop/home1 org.freedesktop.home1.Manager GetHomeByName s hm-dir | jq -r '.data[1]'"
    * SSH command output stripped "is" "inactive"

  Scenario: A file written into the home is still there after the home is deactivated and activated again
    * systemd-homed test user "hm-dir" is created with password "Hm-Dir-4k7Q-pz92" and homectl options "--storage=directory"
    * SSH command return code is "0"
    * homectl "activate" runs for systemd-homed test user "hm-dir" with password "Hm-Dir-4k7Q-pz92"
    * SSH command return code is "0"
    * Run SSH command: "printf hm-dir-marker | sudo -n tee /home/hm-dir/hm-note.txt >/dev/null && sudo -n homectl deactivate hm-dir 2>&1"
    * SSH command return code is "0"
    * homectl "activate" runs for systemd-homed test user "hm-dir" with password "Hm-Dir-4k7Q-pz92"
    * SSH command return code is "0"
    * Run SSH command: "sudo -n cat /home/hm-dir/hm-note.txt"
    * SSH command return code is "0"
    * SSH command output stripped "is" "hm-dir-marker"

  Scenario: Changing the password makes the new one work and the old one stop working
    * systemd-homed test user "hm-dir" is created with password "Hm-Dir-4k7Q-pz92" and homectl options "--storage=directory"
    * SSH command return code is "0"
    * systemd-homed test user "hm-dir" changes password from "Hm-Dir-4k7Q-pz92" to "Hm-Dir-new-8Wc3-tf51"
    * SSH command return code is "0"
    * homectl "authenticate" runs for systemd-homed test user "hm-dir" with password "Hm-Dir-new-8Wc3-tf51"
    * SSH command return code is "0"
    * Run SSH command: "sudo -n busctl call org.freedesktop.home1 /org/freedesktop/home1 org.freedesktop.home1.Manager AuthenticateHome ss hm-dir '{"password":["Hm-Dir-4k7Q-pz92"]}' 2>&1"
    * Last command exits with non-zero status
    * SSH command output contains "Password for home hm-dir is incorrect or not sufficient for authentication"

  Scenario: A change an administrator makes to the account shows up in NSS at once
    * systemd-homed test user "hm-dir" is created with password "Hm-Dir-4k7Q-pz92" and homectl options "--storage=directory --real-name='Homed Directory Test'"
    * SSH command return code is "0"
    * systemd-homed test user "hm-dir" is updated with password "Hm-Dir-4k7Q-pz92" and homectl options "--real-name='Renamed Directory Test'"
    * SSH command return code is "0"
    * Run SSH command: "getent passwd hm-dir | cut -d: -f5"
    * SSH command output stripped "is" "Renamed Directory Test"

  Scenario: Removing the account removes its record, its NSS entry and its storage
    * systemd-homed test user "hm-dir" is created with password "Hm-Dir-4k7Q-pz92" and homectl options "--storage=directory"
    * SSH command return code is "0"
    * Run SSH command: "sudo -n homectl remove hm-dir 2>&1"
    * SSH command return code is "0"
    * Run SSH command: "getent passwd hm-dir; echo rc=$?"
    * SSH command output stripped "is" "rc=2"
    * Run SSH command: "sudo -n test -e /home/hm-dir.homedir; echo rc=$?"
    * SSH command output stripped "is" "rc=1"
    * Run SSH command: "sudo -n busctl call org.freedesktop.home1 /org/freedesktop/home1 org.freedesktop.home1.Manager GetHomeByName s hm-dir 2>&1"
    * Last command exits with non-zero status
    * SSH command output contains "No home for user hm-dir known"

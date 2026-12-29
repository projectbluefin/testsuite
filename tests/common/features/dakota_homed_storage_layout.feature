# systemd-homed activation, LUKS, PAM, and separate /var storage require a
# booted VM; nested containers wedge systemd-homed in creating/inactive.
@common @dakota_only @vm_only
Feature: systemd-homed account storage on a bootc Dakota system
  bootc replaces /usr and merges /etc on every upgrade and rollback, and it
  keeps /var. On Dakota /home is a bind mount of /var/home. A homed account
  must therefore keep its data, its record and homed's signing key under
  /var, and never be written into the image's account files in /etc. Each
  scenario removes its account when it ends.

  Background:
    * Bluefin VM is booted and reachable over SSH
    * systemd-homed test user "hm-lay" with password "Hm-Lay-2Vn5-hc64" is absent now and removed again when the scenario ends
    * systemd-homed test user "hm-lay" is created with password "Hm-Lay-2Vn5-hc64" and homectl options "--storage=directory"
    * SSH command return code is "0"

  Scenario: The account's data lives in /var/home on the persistent /var file system
    * Run SSH command: "sudo -n test -d /var/home/hm-lay.homedir && echo present"
    * SSH command output stripped "is" "present"
    * Run SSH command: "test "$(sudo -n stat -c %d:%i /home/hm-lay.homedir)" = "$(sudo -n stat -c %d:%i /var/home/hm-lay.homedir)" && echo same-directory"
    * SSH command output stripped "is" "same-directory"
    * Run SSH command: "findmnt -n -o TARGET -T /var/home/hm-lay.homedir"
    * SSH command output stripped "is" "/var"

  Scenario: The account's record and homed's signing key live in /var/lib/systemd/home
    * Run SSH command: "sudo -n test -f /var/lib/systemd/home/hm-lay.identity && echo present"
    * SSH command output stripped "is" "present"
    * Run SSH command: "sudo -n test -f /var/lib/systemd/home/local.public && echo present"
    * SSH command output stripped "is" "present"

  Scenario: The account comes from systemd-homed and is not written into /etc
    * Run SSH command: "userdbctl user hm-lay | sed -n 's/^ *Service: //p'"
    * SSH command output stripped "is" "io.systemd.Home"
    * Run SSH command: "getent -s files passwd hm-lay; echo rc=$?"
    * SSH command output stripped "is" "rc=2"
    * Run SSH command: "sudo -n grep -qs '^hm-lay:' /etc/passwd /etc/shadow /etc/group; echo rc=$?"
    * SSH command output stripped "is" "rc=1"

  Scenario: Removing the account removes its record and its data from /var
    * Run SSH command: "sudo -n homectl remove hm-lay 2>&1"
    * SSH command return code is "0"
    * Run SSH command: "sudo -n test -e /var/lib/systemd/home/hm-lay.identity; echo rc=$?"
    * SSH command output stripped "is" "rc=1"
    * Run SSH command: "sudo -n test -e /var/home/hm-lay.homedir; echo rc=$?"
    * SSH command output stripped "is" "rc=1"

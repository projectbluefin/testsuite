# systemd-homed activation, LUKS, PAM, and separate /var storage require a
# booted VM; nested containers wedge systemd-homed in creating/inactive.
@common @dakota_only @vm_only
Feature: Dakota's login stacks with a systemd-homed account
  GDM's password login and sshd go through password-auth, and Dakota's
  system-auth puts pam_fprintd before pam_systemd_home. These scenarios run
  those PAM services as root through libpam for a throwaway homed account
  and print each phase's return code (0 success, 7 authentication failure,
  13 account expired) and the home's state. pam_unix follows
  pam_systemd_home in these stacks and, as root, accepts a homed password
  too, so the checks that prove homed's own module did the work are the
  home's state and homed's own messages, not the return codes alone. The
  account is created with a raised login rate limit and each PAM run waits
  2 s after the one before, so homed's rate limiter never answers in place
  of a password check. Each scenario removes the account when it ends.

  Background:
    * Bluefin VM is booted and reachable over SSH
    * systemd-homed test user "hm-login" with password "Hm-Login-5Gx9-mk26" is absent now and removed again when the scenario ends
    * systemd-homed test user "hm-login" is created with password "Hm-Login-5Gx9-mk26" and homectl options "--storage=directory --shell=/bin/bash --rate-limit-burst=1000 --rate-limit-interval=60s"
    * SSH command return code is "0"

  Scenario: GDM's password login accepts the password and homed opens the home only while it checks
    * PAM service "gdm-password" logs in systemd-homed test user "hm-login" with password "Hm-Login-5Gx9-mk26"
    * SSH command output contains "result: authenticate=0 acct_mgmt=0"
    * SSH command output contains "home after authenticate: active, mounted"
    * SSH command output contains "home after pam_end: inactive, not mounted"

  Scenario: GDM's password login refuses a wrong password after homed's module refused it
    * PAM service "gdm-password" logs in systemd-homed test user "hm-login" with password "not-the-password"
    * SSH command output contains "result: authenticate=7"
    * SSH command output contains "message: Password incorrect or not sufficient for authentication of user hm-login."
    * SSH command output contains "home after authenticate: inactive, not mounted"

  Scenario: The SSH login stack accepts the password and homed opens the home only while it checks
    * PAM service "sshd" logs in systemd-homed test user "hm-login" with password "Hm-Login-5Gx9-mk26"
    * SSH command output contains "result: authenticate=0 acct_mgmt=0"
    * SSH command output contains "home after authenticate: active, mounted"
    * SSH command output contains "home after pam_end: inactive, not mounted"

  Scenario: The SSH login stack refuses a wrong password after homed's module refused it
    * PAM service "sshd" logs in systemd-homed test user "hm-login" with password "not-the-password"
    * SSH command output contains "result: authenticate=7"
    * SSH command output contains "message: Password incorrect or not sufficient for authentication of user hm-login."
    * SSH command output contains "home after authenticate: inactive, not mounted"

  Scenario: Dakota's fingerprint-first system-auth lets homed check the password on a machine with no reader
    * Run SSH command: "grep -E '^-?auth' /etc/pam.d/system-auth | awk '{print $3}' | sed -n 2,3p | tr '\n' ' '"
    * SSH command output stripped "is" "pam_fprintd.so pam_systemd_home.so"
    * PAM service "system-auth" logs in systemd-homed test user "hm-login" with password "Hm-Login-5Gx9-mk26"
    * SSH command output contains "result: authenticate=0 acct_mgmt=0"
    * SSH command output contains "home after authenticate: active, mounted"

  Scenario: A PAM session through system-auth keeps the home open until the session closes
    * PAM service "system-auth" opens and closes a session for systemd-homed test user "hm-login" with password "Hm-Login-5Gx9-mk26"
    * SSH command output contains "result: authenticate=0 acct_mgmt=0 setcred=0 open_session=0 close_session=0 delete_cred=0"
    * SSH command output contains "SYSTEMD_HOME=1"
    * SSH command output contains "home after open_session: active, mounted"
    * SSH command output contains "home after close_session: inactive, not mounted"

  Scenario: A locked account passes the password check but is refused at the account check, and logs in again once unlocked
    * systemd-homed test user "hm-login" is locked with password "Hm-Login-5Gx9-mk26" and unlocked again when the scenario ends
    * SSH command return code is "0"
    * Run SSH command: "sudo -n timeout 60 homectl inspect --json=short hm-login </dev/null | jq -r .locked"
    * SSH command output stripped "is" "true"
    * PAM service "gdm-password" logs in systemd-homed test user "hm-login" with password "Hm-Login-5Gx9-mk26"
    * SSH command output contains "result: authenticate=0 acct_mgmt=13"
    * SSH command output contains "message: User record is blocked, prohibiting access."
    * SSH command output contains "home after pam_end: inactive, not mounted"
    * PAM service "sshd" logs in systemd-homed test user "hm-login" with password "Hm-Login-5Gx9-mk26"
    * SSH command output contains "result: authenticate=0 acct_mgmt=13"
    * SSH command output contains "message: User record is blocked, prohibiting access."
    * systemd-homed test user "hm-login" is updated with password "Hm-Login-5Gx9-mk26" and homectl options "--locked=no"
    * SSH command return code is "0"
    * PAM service "gdm-password" logs in systemd-homed test user "hm-login" with password "Hm-Login-5Gx9-mk26"
    * SSH command output contains "result: authenticate=0 acct_mgmt=0"

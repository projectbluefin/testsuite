@security @apparmor @dakota_only @vm_only
Feature: AppArmor confinement of avahi-daemon and password checks
  Validates that Dakota enforces its avahi-daemon and unix-chkpwd profiles, and
  that network discovery and password logins still work under them (#1763).
  Runner: plain SSH behave. Accounts are throwaway, with a random password.
  Every scenario fails on any AppArmor denial logged up to the end of its cleanup.

  Background:
    * Require a Dakota VM for the avahi and password checks
    * Bluefin VM is booted and reachable over SSH
    * AppArmor denials are watched until this scenario has cleaned up

  @avahi @mdns
  Scenario: avahi-daemon is confined and mDNS browse and resolve work
    * avahi-daemon is restarted for this scenario
    * Every avahi-daemon process runs as "avahi-daemon (enforce)"
    * A service published over mDNS can be browsed and its host resolved

  @pam @unix_chkpwd
  Scenario: The password helper runs under its enforced profile
    * AppArmor profile "unix-chkpwd" is loaded in enforce mode
    * A throwaway administrator account with a password exists
    * unix_chkpwd runs as "unix-chkpwd (enforce)"

  @pam @unix_chkpwd
  Scenario: pam_unix accepts the right password and refuses a wrong one
    * AppArmor profile "unix-chkpwd" is loaded in enforce mode
    * A throwaway administrator account with a password exists
    * pam_unix accepts the account's password without root
    * pam_unix refuses a wrong password

  @pam @unix_chkpwd @sudo_rs
  Scenario: sudo-rs accepts a password
    * AppArmor profile "unix-chkpwd" is loaded in enforce mode
    * A throwaway administrator account with a password exists
    * sudo-rs asks for the account's password and runs a command as root

  @pam @unix_chkpwd @su
  Scenario: su accepts a password
    * AppArmor profile "unix-chkpwd" is loaded in enforce mode
    * A throwaway administrator account with a password exists
    * su asks for the account's password and runs a command

  @pam @homed
  Scenario: homectl authenticate accepts a password
    * AppArmor profile "unix-chkpwd" is loaded in enforce mode
    * A throwaway systemd-homed account accepts its password

@smoke_suite @dakota_family
Feature: sudo-rs execution and privilege escalation
  Validates that sudo-rs binary permissions, setuid bits, non-interactive execution,
  environment preservation, PAM configuration, and sudoedit behave correctly on
  Dakota and Utah, which both make sudo-rs /usr/bin/sudo. The sudoedit check
  stays @dakota_only: its step expects Dakota's exact 4755 mode.

  @sudo_rs @setuid @security @sla_10s
  Scenario: sudo binary is setuid root and is sudo-rs
    * Run command on VM: "find /usr/bin/sudo -maxdepth 0 -user root -group root -perm -4000 ! -perm /022 | grep -qx /usr/bin/sudo"
    * VM command return code is "0"
    * Run command on VM: "sudo --version"
    * VM command output contains "sudo-rs"

  @sudo_rs @escalation @sla_10s
  Scenario: sudo -n escalates privileges non-interactively for wheel users
    * sudo -n id -u returns user ID 0

  @sudo_rs @env @security @sla_10s
  Scenario: sudo-rs scrubs unflagged environment variables and preserves explicit flags
    * sudo --preserve-env preserves specified environment variables

  @sudo_rs @pam @sla_10s
  Scenario: sudo PAM configuration uses the system-auth stack
    * sudo PAM configuration references system-auth stack

  @sudo_rs @sudoedit @sla_10s @dakota_only
  Scenario: sudoedit binary exists and resolves to setuid binary
    * sudoedit binary is present and operational

@dakota_only @plain_ssh @incus
Feature: Incus on Dakota

  Scenario: The Incus daemon and user socket start cleanly
    * Run DX SSH command: "sudo -n systemctl start incus.service incus-user.socket && systemctl is-active --quiet incus.service && systemctl is-active --quiet incus-user.socket && sudo -n incus query /1.0 >/dev/null"
    * SSH command return code is "0"

  Scenario: Incus has subordinate user and group IDs for unprivileged containers
    * Run DX SSH command: "getent group incus && grep -Fxq root:1000000:1000000000 /etc/subuid && grep -Fxq root:1000000:1000000000 /etc/subgid"
    * SSH command return code is "0"

  Scenario: LXCFS serves virtual memory information
    * Run DX SSH command: "command -v lxcfs && sudo -n systemctl start lxcfs.service && systemctl is-active --quiet lxcfs.service && for _ in $(seq 30); do mountpoint -q /var/lib/lxcfs && break; sleep 0.2; done && mountpoint -q /var/lib/lxcfs && grep -Eq '^MemTotal: +[1-9][0-9]* kB$' /var/lib/lxcfs/proc/meminfo"
    * SSH command return code is "0"

  Scenario: Incus initializes and runs a minimal unprivileged container
    * Run DX SSH command: "sudo -n systemctl start lxcfs.service incus.service"
    * SSH command return code is "0"
    * Exercise the Incus container lifecycle

  Scenario: Incus reports its virtual machine driver when KVM is available
    * Check Incus virtual machine support on KVM hosts

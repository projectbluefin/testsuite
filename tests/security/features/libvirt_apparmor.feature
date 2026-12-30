@security @apparmor @dakota_only
Feature: AppArmor confinement of system virtual machines on Dakota

  Background:
    * The security target is Dakota

  Scenario: The default NAT network starts confined DNS and DHCP services
    * Start the default libvirt network and check dnsmasq and its lease helper
    * No AppArmor denials occurred during network startup or teardown

  Scenario: A KVM guest boots from a confined disk and releases its profile
    * Boot a system KVM guest with read-only disks under /var/home, /var/mnt, /var/opt and /var/srv
    * No AppArmor denials occurred during guest startup or teardown

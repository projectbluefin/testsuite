@security @apparmor @dakota_only
Feature: AppArmor confinement of Incus and LXC
  Validates that Incus, its bridge network and its containers run under
  AppArmor on Dakota, without any AppArmor denial (#1758).
  Runner: plain SSH behave (runs inside the VM after boot).
  Container scenarios download an Alpine image from images.linuxcontainers.org.

  Background:
    * Bluefin VM is booted and reachable over SSH
    * AppArmor audit position is recorded

  @incus @no_denials
  Scenario: Incus service starts without AppArmor denials
    * Incus service is restarted
    * No AppArmor denials were logged since the recorded position

  @incus @network @no_denials
  Scenario: Incus bridge network runs a confined dnsmasq
    * Incus is initialized with default settings
    * The dnsmasq serving "incusbr0" is confined by its Incus AppArmor profile
    * No AppArmor denials were logged since the recorded position

  @incus @container @no_denials
  Scenario: Incus container is confined and its profile is removed with it
    * Incus is initialized with default settings
    * Incus container "aa-basic" is launched
    * AppArmor enforces the profile of Incus container "aa-basic"
    * Incus container "aa-basic" is deleted
    * AppArmor has removed the profile of Incus container "aa-basic"
    * No AppArmor denials were logged since the recorded position

  @incus @nesting @no_denials
  Scenario: Nesting Incus container works under AppArmor
    * Incus is initialized with default settings
    * Incus container "aa-nesting" is launched with nesting enabled
    * AppArmor enforces the profile of Incus container "aa-nesting"
    * Incus container "aa-nesting" can create nested namespaces
    * Incus container "aa-nesting" is deleted
    * AppArmor has removed the profile of Incus container "aa-nesting"
    * No AppArmor denials were logged since the recorded position

  @lxc @profiles
  Scenario: Baseline LXC profiles are enforced
    * The LXC AppArmor profiles are enforced
    * No AppArmor denials were logged since the recorded position

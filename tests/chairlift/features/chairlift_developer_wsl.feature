@chairlift_suite
Feature: Turning WSL Mode on and off from Control Center
  Control Center's Developer Mode page carries a "WSL Mode" switch backed by
  the built-in nsl engine by default. On a freshly booted image nsl is not
  installed and no ChairLift-managed nsl machine exists: turning the switch on
  grants Developer Mode and hardware virtualization (kvm) access when needed
  through the real password prompt, installs nsl from Homebrew, runs nsl doctor,
  creates and starts the managed Ubuntu machine, and verifies its shell. Turning
  it off stops only the ChairLift-managed machine while keeping it on disk and
  leaving any other nsl machine untouched (projectbluefin/chairlift
  internal/devtools/devtools.go).

  Control Center's action journal records only privileged helper actions
  (dx-enable and kvm-enable when administrator rights are needed), not
  unprivileged nsl commands. This scenario asserts every privileged grant the
  switch needed, and separately proves machine startup and shutdown over fresh
  SSH logins with nsl list and nsl run.

  Opening the Developer Mode page uses the released --dx-mode launch intent,
  and each step prints its evidence on lines that start with "CHAIRLIFT wsl:"
  (projectbluefin/testsuite#1525).

  @chairlift @wsl_toggle @retry
  Scenario: WSL Mode installs nsl and starts the managed Ubuntu machine, then stops it without removing it
    * Control Center is installed
    * A password prompt, if one appears, can be answered
    * WSL Mode is off on the system
    * Launch Control Center on the Developer page with the action journal
    * Control Center window is accessible
    * Control Center is on the Developer page
    * Start the password agent for Control Center
    * Turn on the "WSL Mode" switch
    * The action journal records any WSL Mode privilege grants as succeeded
    * Control Center shows WSL Mode turned on
    * The managed WSL Mode machine is running and answers commands
    * Turn off the "WSL Mode" switch
    * Control Center shows WSL Mode turned off
    * The managed WSL Mode machine is stopped and still exists
    * Close Control Center

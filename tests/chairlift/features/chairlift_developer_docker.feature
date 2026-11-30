@chairlift_suite
Feature: Turning Docker on and off from Control Center
  Control Center's Developer Mode page carries an "Enable Docker" switch. On
  a freshly booted image Docker is not installed: turning the switch on
  installs the daemon from Homebrew's signed packages through the privileged
  helper, grants this account access, and starts it. Turning it off stops the
  daemon again and keeps the installation, as ChairLift's own live Docker test
  describes (projectbluefin/chairlift test/e2e/docker_system_integration.py).

  Both directions run through the real password prompt. The app's own session
  keeps the groups it started with, so it says "Log out and back in"; a fresh
  SSH login picks up the new group without a reboot, and that is where this
  scenario proves the test user can run a container.

  Opening the Developer Mode page uses the released --dx-mode launch intent,
  because the page is a detail reached from Features and its entry row has no
  stable pointer target in this session. Each step prints its evidence on
  lines that start with "CHAIRLIFT" (#1454).

  @chairlift @docker_toggle @retry
  Scenario: Docker installs and runs a container, then stops and stays installed
    * Control Center is installed
    * The admin password prompt can be answered
    * Docker is off on the system
    * Launch Control Center on the Developer page with the action journal
    * Control Center window is accessible
    * Control Center is on the Developer page
    * Start the password agent for Control Center
    * Turn on the "Enable Docker" switch
    * The action journal records Docker enable as succeeded
    * Control Center shows Docker turned on
    * Docker is active on the system
    * The test user can run a Docker container
    * Turn off the "Enable Docker" switch
    * The action journal records Docker disable as succeeded
    * Control Center shows Docker turned off
    * Docker is off again on the system
    * Close Control Center

@chairlift_suite
Feature: The Help and Maintenance pages show what this system offers
  The Help and Maintenance pages of Control Center, opened in preview mode
  on a freshly booted image. The help links are compared with the image's
  own Control Center configuration; the Powerwash entry with bootc status.
  Group, row and button names come from ChairLift's own source. Nothing is
  pressed and nothing is typed (#1326).

  @chairlift @preview_mode @retry
  Scenario: The Help page shows its resources and diagnostics
    * Control Center is installed
    * Launch Control Center in preview mode
    * Control Center window is accessible
    * Show the "Help" page
    * The page shows the groups "Help & Resources, Diagnostics"
    * Close Control Center

  @chairlift @preview_mode @retry
  Scenario: The help links are the ones the image configures
    * Control Center is installed
    * Launch Control Center in preview mode
    * Control Center window is accessible
    * Show the "Help" page
    * The help links are the ones this image's Control Center configuration names
    * Close Control Center

  @chairlift @preview_mode @retry
  Scenario: System Diagnostics offers to copy the details for a help request
    * Control Center is installed
    * Launch Control Center in preview mode
    * Control Center window is accessible
    * Show the "Help" page
    * The "Diagnostics" group lists the rows "System Diagnostics"
    * The "System Diagnostics" row has a "Copy" button
    * Close Control Center

  @chairlift @preview_mode @retry
  Scenario: The Maintenance page offers Free Up Space and Powerwash
    * Control Center is installed
    * Launch Control Center in preview mode
    * Control Center window is accessible
    * Show the "Maintenance" page
    * The page shows the groups "Storage, Powerwash"
    * The "Storage" group lists the rows "Free Up Space"
    * The "Free Up Space" row has a "Clean Up" button
    * Close Control Center

  # A freshly installed system has no previous version, and the image's
  # configuration leaves the reset actions off, so the entry offers nothing
  # (internal/views/pageview RecoveryEntrySubtitle).
  @chairlift @preview_mode @retry
  Scenario: Powerwash says there is nothing to roll back on a freshly installed system
    * Control Center is installed
    * This system has no previous version to roll back to
    * Launch Control Center in preview mode
    * Control Center window is accessible
    * Show the "Maintenance" page
    * The "Powerwash" row says "Nothing to roll back to or reset on this system right now."
    * Close Control Center

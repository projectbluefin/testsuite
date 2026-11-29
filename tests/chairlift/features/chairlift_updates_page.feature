@chairlift_suite
Feature: The Updates page shows this system's updates
  The Updates page of Control Center, opened in preview mode on a freshly
  booted image. The group and row names come from ChairLift's own source;
  the switch and the version are compared with what the guest itself
  reports (uupd.timer, bootc status), never with a fixed value. Nothing is
  pressed and nothing is typed (#1326).

  @chairlift @preview_mode @retry
  Scenario: The Updates page lists its update sources in their groups
    * Control Center is installed
    * Launch Control Center in preview mode
    * Control Center window is accessible
    * The "Updates" page is showing
    * The page shows the groups "System Updates, Apps and Tools, Your System, System Update Details, Advanced"
    * The "System Updates" group lists the rows "Operating System"
    * The "Apps and Tools" group lists the rows "Applications, Developer Tools, Printer Drivers"
    * The "Developer Tools" row has a "Check" button
    * Close Control Center

  @chairlift @preview_mode @retry
  Scenario: The first update check ends with the page's one button and a status line
    * Control Center is installed
    * Launch Control Center in preview mode
    * Control Center window is accessible
    * The update check finishes
    * Close Control Center

  @chairlift @preview_mode @retry
  Scenario: The Automatic Updates switch shows the system's own setting
    * Control Center is installed
    * Launch Control Center in preview mode
    * Control Center window is accessible
    * The Automatic Updates switch matches the system's update timer
    * Close Control Center

  @chairlift @preview_mode @retry
  Scenario: Your System names the version this system booted
    * Control Center is installed
    * Launch Control Center in preview mode
    * Control Center window is accessible
    * The "Your System" group lists the rows "System Version, Details"
    * The System Version row names the version this system booted
    * Close Control Center

  @chairlift @preview_mode @retry
  Scenario: System Update Details offers a comparison and a download
    * Control Center is installed
    * Launch Control Center in preview mode
    * Control Center window is accessible
    * The "System Update Details" group lists the rows "What's Changing, Download System Update"
    * The "What's Changing" row has a "Compare" button
    * The "Download System Update" row has a "Download" button
    * Close Control Center

  # dakota:testing follows the testing channel, so Control Center shows the
  # Get Updates Early switch on (internal/imageinfo channel table).
  @chairlift @preview_mode @retry @dakota_only
  Scenario: Get Updates Early is on for a system on the testing channel
    * Control Center is installed
    * Launch Control Center in preview mode
    * Control Center window is accessible
    * The "Advanced" group lists the rows "Get Updates Early, Graphics Driver"
    * The "Get Updates Early" switch is turned on
    * Close Control Center

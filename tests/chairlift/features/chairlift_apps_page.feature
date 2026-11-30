@chairlift_suite
Feature: The Apps page shows the image's collections and what Homebrew installed
  The Apps page of Control Center on a freshly booted image. The collection
  titles and button names come from ChairLift's own source; the package lists
  are compared with the guest's own Homebrew, read the way ChairLift reads it.
  The read-only scenarios run in preview mode and press nothing. One
  scenario leaves preview mode and installs a collection for real (#1326).

  @chairlift @preview_mode @retry
  Scenario: The Apps page shows its groups in order
    * Control Center is installed
    * Launch Control Center in preview mode
    * Control Center window is accessible
    * Show the "Apps" page
    * The page shows the groups "App Collections, Installed Apps, Command-Line Tools, Backup"
    * Close Control Center

  # Fonts, Agentic Tools and Full Desktop Suite are ChairLift's titles for the
  # fonts, ai-tools and full-desktop collections (internal/views/bundleview),
  # in its own order. The image's other collection files are retired from the
  # Apps page or belong to Developer Mode.
  @chairlift @preview_mode @retry
  Scenario: App Collections offers the image's collections, each with Select All
    * Control Center is installed
    * The image ships the collection files "fonts, ai-tools, full-desktop"
    * Launch Control Center in preview mode
    * Control Center window is accessible
    * Show the "Apps" page
    * The "App Collections" group lists the rows "Install Selected, Fonts, Agentic Tools, Full Desktop Suite"
    * The "Install Selected" row has a "Install" button
    * The "Fonts" row has a "Select All in Fonts" button
    * The "Agentic Tools" row has a "Select All in Agentic Tools" button
    * The "Full Desktop Suite" row has a "Select All in Full Desktop Suite" button
    * Close Control Center

  @chairlift @preview_mode @retry
  Scenario: Installed Apps lists every app Homebrew installed, Control Center included
    * Control Center is installed
    * Launch Control Center in preview mode
    * Control Center window is accessible
    * Show the "Apps" page
    * The Installed Apps group lists every app Homebrew installed
    * The "Installed Apps" group lists the rows "chairlift"
    * Close Control Center

  @chairlift @preview_mode @retry
  Scenario: Command-Line Tools lists every tool installed on request
    * Control Center is installed
    * Launch Control Center in preview mode
    * Control Center window is accessible
    * Show the "Apps" page
    * The Command-Line Tools group lists every tool installed on request, each with Pin and Uninstall
    * Close Control Center

  @chairlift @preview_mode @retry
  Scenario: Backup offers to export the package list
    * Control Center is installed
    * Launch Control Center in preview mode
    * Control Center window is accessible
    * Show the "Apps" page
    * The "Backup" group lists the rows "Export Package List"
    * The "Export Package List" row has a "Export" button
    * Close Control Center

  # The only scenario here that changes the guest. Fonts is the image's
  # smallest collection (14 casks); it installs through Homebrew as the test
  # user, so a password prompt is answered only if one appears. The startup
  # update check ends before the install, because ChairLift refuses an install
  # while a check runs. @app_install gets the GUI hooks and stops the password
  # agent afterwards.
  @chairlift @app_install @retry
  Scenario: Installing one app collection from the Apps page installs its apps
    * Control Center is installed
    * The image ships the collection files "fonts"
    * A password prompt, if one appears, can be answered
    * Launch Control Center with the action journal
    * Control Center window is accessible
    * The update check finishes
    * Start the password agent for Control Center
    * Show the "Apps" page
    * Install the "Fonts" app collection from the "fonts" Brewfile
    * Every app in the "fonts" Brewfile is installed
    * The Installed Apps group lists every app Homebrew installed
    * Close Control Center

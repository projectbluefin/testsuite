@chairlift_suite
Feature: Controls pressed in preview mode only report what they would do
  Control Center started in preview mode (--dry-run) never asks for a
  password and never runs a privileged helper: each admin action is written
  to the action journal with the exact command a real run would execute and
  "suppressed: dry-run", and Homebrew and Flatpak changes are skipped with a
  message saying so. Each scenario presses one control, checks that report
  and checks the system itself afterwards. Every press first checks that
  the running Control Center is in preview mode. The commands below are the
  ones ChairLift builds (internal/ublue, internal/helperexec). Nothing is
  typed (#1326).

  @chairlift @preview_mode @retry
  Scenario: Turning Automatic Updates off in preview mode only records the command
    * Control Center is installed
    * The system has automatic updates turned on
    * Launch Control Center in preview mode with the action journal
    * Control Center window is accessible
    * Control Center is running in preview mode
    * The "Automatic Updates" switch is turned on
    * In preview mode, flip the "Automatic Updates" switch
    * The action journal previews "pkexec /usr/bin/chairlift-helper auto-updates-disable --dry-run"
    * The action journal shows that nothing ran
    * The "Automatic Updates" switch is back as it was
    * The system has automatic updates turned on
    * Close Control Center

  # ChairLift refuses a system switch while an update check runs, so each
  # switch below waits for the first check to end.
  @chairlift @preview_mode @retry @dakota_only
  Scenario: Turning Get Updates Early off in preview mode only records the channel switch
    * Control Center is installed
    * Launch Control Center in preview mode with the action journal
    * Control Center window is accessible
    * Control Center is running in preview mode
    * The update check finishes
    * The "Get Updates Early" switch is turned on
    * In preview mode, flip the "Get Updates Early" switch
    * The action journal previews "pkexec /usr/bin/chairlift-helper channel-switch stable --dry-run"
    * The action journal shows that nothing ran
    * The "Get Updates Early" switch is back as it was
    * No system update is staged
    * Close Control Center

  @chairlift @preview_mode @retry @dakota_only
  Scenario: Turning Game Mode on in preview mode asks first and only records the switch
    * Control Center is installed
    * Launch Control Center in preview mode with the action journal
    * Control Center window is accessible
    * Control Center is running in preview mode
    * The update check finishes
    * Show the "Features" page
    * The "Game Mode" switch is turned off
    * In preview mode, flip the "Game Mode" switch
    * Confirm "Switch to Game Mode" in the dialog
    * The action journal previews "pkexec /usr/bin/chairlift-helper gaming-switch enable --dry-run"
    * The action journal shows that nothing ran
    * The "Game Mode" switch is back as it was
    * No system update is staged
    * Close Control Center

  @chairlift @preview_mode @retry
  Scenario: Free Up Space in preview mode removes nothing
    * Control Center is installed
    * Launch Control Center in preview mode with the action journal
    * Control Center window is accessible
    * Control Center is running in preview mode
    * The update check finishes
    * Show the "Maintenance" page
    * Press the "Clean Up" button in the "Free Up Space" row
    * Control Center shows the message "[DRY-RUN] Preview: nothing was removed — no changes made"
    * The "Free Up Space" row has a "Clean Up" button
    * The action journal shows that nothing ran
    * Close Control Center

  @chairlift @preview_mode @retry
  Scenario: Exporting the package list in preview mode writes no file
    * Control Center is installed
    * There is no Brewfile in the home folder
    * Launch Control Center in preview mode with the action journal
    * Control Center window is accessible
    * Control Center is running in preview mode
    * Show the "Apps" page
    * Press the "Export" button in the "Export Package List" row
    * Control Center shows the message "[DRY-RUN] Preview: your app list would be saved to your home folder — no changes made"
    * There is no Brewfile in the home folder
    * The action journal shows that nothing ran
    * Close Control Center

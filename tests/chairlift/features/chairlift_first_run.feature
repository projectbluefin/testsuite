@chairlift_suite
Feature: Control Center's first-run tour on a fresh image
  The first time Control Center opens for a user it shows a short setup tour
  over the control panel: a welcome screen, then the Appearance, Apps and
  Update Preferences steps, each carrying the real page's controls. The tour
  appears because the user-scoped io.projectbluefin.chairlift.firstrun
  disposition is not-addressed, and pressing Finish records it completed
  (ChairLift internal/firstrun; projectbluefin/testsuite#1456).

  This is the suite's one launch without --dry-run. --dry-run suppresses the
  automatic presentation, so every other chairlift scenario, which launches
  in preview mode, never sees the tour. The tour is walked with the default
  choices: no switch is flipped and no install is pressed, so nothing needs a
  restart. The first step resets the disposition, so the scenario can run on a
  used test user and can be retried.

  Each step prints its evidence on lines that start with "CHAIRLIFT".

  @chairlift @first_run @retry
  Scenario: The first-run tour walks every page and is not shown again
    * Control Center is installed
    * The first-run tour has not run yet
    * Launch Control Center for the first run
    * The first-run tour is showing on the welcome screen
    * I take a screenshot labeled "first_run_welcome"
    * I choose "Configure Everything" in the first-run tour
    * The first-run tour shows the "Appearance" step
    * I take a screenshot labeled "first_run_appearance"
    * I choose "Next" in the first-run tour
    * The first-run tour shows the "Apps" step
    * I take a screenshot labeled "first_run_apps"
    * I choose "Next" in the first-run tour
    * The first-run tour shows the "Update Preferences" step
    * I take a screenshot labeled "first_run_update_preferences"
    * I choose "Finish" in the first-run tour
    * The first-run tour closes
    * The first-run tour records that it was completed
    * Launch Control Center again
    * Control Center window is accessible
    * No first-run tour is showing
    * The "Updates" page is showing
    * Close Control Center

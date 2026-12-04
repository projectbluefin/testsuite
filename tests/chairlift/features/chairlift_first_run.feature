@chairlift_suite
Feature: Control Center's setup flow on a fresh image
  ChairLift opens its setup only when asked: an ordinary activation never
  presents it, and `--first-run` (or the menu's Setup Assistant…) starts the
  wizard on the window's own pages. The tour opens with a Welcome bookend,
  then walks the visible Livery, Features, Apps and Agents destinations, and
  ends on a You Are Ready conclusion with Finish. Finishing records the
  user-scoped io.projectbluefin.chairlift.firstrun disposition as completed
  (ChairLift internal/firstrun, v26.11.9; projectbluefin/testsuite#1456) and
  then quits ChairLift (v26.12.3), so the scenario waits for the process to
  exit and relaunches it to prove the setup is not shown again.

  This is the suite's only launch with `--first-run`; no other chairlift
  scenario opens the setup. The flow is walked with the default choices. Next
  on Features applies the default-on Bluefin CLI, which installs its Homebrew
  bundle and edits .bashrc; that step presses Next again while ChairLift's
  startup update check is still running, because the window turns a press down
  until the check publishes. Nothing restarts. The first step resets the
  disposition, so the scenario can run on a used test user and can be retried.

  Each step prints its evidence on lines that start with "CHAIRLIFT".

  @chairlift @first_run @retry
  Scenario: The setup walks every page and is not shown again
    * Control Center is installed
    * The setup has not run yet
    * Launch Control Center's setup
    * The setup shows "Welcome"
    * I take a screenshot labeled "first_run_welcome"
    * I press "Next" in the setup
    * The setup shows "Livery"
    * I take a screenshot labeled "first_run_livery"
    * I press "Next" in the setup
    * The setup shows "Features"
    * I take a screenshot labeled "first_run_features"
    * I press "Next" on "Features" until the setup shows "Apps"
    * The setup shows "Apps"
    * I take a screenshot labeled "first_run_apps"
    * I press "Next" in the setup
    * The setup shows "Agents"
    * I take a screenshot labeled "first_run_agents"
    * I press "Next" in the setup
    * The setup shows "Conclusion"
    * I take a screenshot labeled "first_run_conclusion"
    * I press "Finish" in the setup
    * The setup closes
    * The setup records that it was completed
    * Launch Control Center again
    * Control Center window is accessible
    * No setup is showing
    * The "Updates" page is showing
    * Close Control Center

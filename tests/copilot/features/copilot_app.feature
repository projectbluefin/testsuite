@copilot_suite
Feature: The GitHub Copilot desktop app installs, opens and uninstalls
  Homebrew's github-copilot-app cask installs GitHub's AppImage. This walks it
  the way an ordinary user would, before it is offered in Bluefin's optional
  AI tools (projectbluefin/testsuite#1834, projectbluefin/common#1968).

  Dispatch only: Manual Test Run with suites=copilot. The app is a third
  party's, so this suite gates nothing. No sign-in: a window is enough.

  The steps share one installed app, so this is a single scenario.

  @copilot
  Scenario: The Copilot app installs, opens from the app menu and uninstalls
    * Homebrew is ready for the ordinary test user
    * I install the Copilot app cask with Homebrew
    * The Copilot app is in the app menu with its name and icon
    * I open the Copilot app from the app menu
    * The Copilot app shows a window and keeps running
    * I quit the Copilot app and uninstall its cask
    * The Copilot app and its menu entry are gone

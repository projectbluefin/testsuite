@chairlift_suite
Feature: Control Center shows every page from its own navigation
  Control Center's sidebar has seven pages. Each scenario opens Control
  Center in preview mode (nothing runs with elevated rights) and shows pages
  only through the window's own navigation actions (win.navigate-<page>):
  on dakota:testing that worked for every page, while a click on a sidebar
  row and the keyboard did not. A page counts as shown when its own page
  title is up and its sidebar row is the selected one. Nothing is pressed
  except the navigation actions and nothing is typed (#1326).

  @chairlift @preview_mode @retry
  Scenario: The sidebar lists the seven pages in order
    * Control Center is installed
    * Launch Control Center in preview mode
    * Control Center window is accessible
    * The sidebar lists the pages "Updates, Apps, Agents, Features, Livery, Maintenance, Help"
    * The window has a navigation action for every sidebar page
    * Close Control Center

  @chairlift @preview_mode @retry
  Scenario: Control Center opens on the Updates page
    * Control Center is installed
    * Launch Control Center in preview mode
    * Control Center window is accessible
    * The "Updates" page is showing
    * Close Control Center

  @chairlift @preview_mode @retry
  Scenario: Every other page opens from its navigation action
    * Control Center is installed
    * Launch Control Center in preview mode
    * Control Center window is accessible
    * Show the "Apps" page
    * The "Apps" page is showing
    * Show the "Agents" page
    * The "Agents" page is showing
    * Show the "Features" page
    * The "Features" page is showing
    * Show the "Livery" page
    * The "Livery" page is showing
    * Show the "Maintenance" page
    * The "Maintenance" page is showing
    * Show the "Help" page
    * The "Help" page is showing
    * Close Control Center

  @chairlift @preview_mode @retry
  Scenario: The Updates page shows again after another page
    * Control Center is installed
    * Launch Control Center in preview mode
    * Control Center window is accessible
    * Show the "Help" page
    * The "Help" page is showing
    * Show the "Updates" page
    * The "Updates" page is showing
    * Close Control Center

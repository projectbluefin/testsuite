@chairlift_suite
Feature: Control Center accessibility tree probe (throwaway spike, not for merge)
  Opens Control Center in preview mode the way the preview scenario does,
  selects every sidebar page in turn and writes each page's accessibility
  tree to chairlift-tree.txt in the results artifact. Read-only: only the
  sidebar rows and page tabs are selected, nothing is typed, and preview
  mode runs nothing with elevated rights. The file name sorts last.

  @chairlift @preview_mode
  Scenario: Dump the accessibility tree of every Control Center page
    * Control Center is installed
    * Launch Control Center in preview mode
    * Control Center window is accessible
    * Control Center is running in preview mode
    * Dump the accessibility tree of every Control Center page
    * Close Control Center

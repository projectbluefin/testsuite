@chairlift_suite
Feature: Control Center preview-mode probe (throwaway spike, not for merge)
  Records what the scenario drafts could not read from the earlier tree
  probe: what About, Activity, Keyboard Shortcuts and Preferences open, what
  each preview-mode press shows (message nodes, how long one tree read
  takes, the action journal, the app's own DRY-RUN log lines), and the guest
  readings the drafts compare with. Everything stays in preview mode; every
  press checks for --dry-run first; nothing is typed. Output:
  chairlift-preview-probe.txt in the results and the job log. The file name
  sorts last.

  @chairlift @preview_mode
  Scenario: Probe Control Center's window actions and preview presses
    * Control Center is installed
    * Launch Control Center in preview mode with the action journal
    * Control Center window is accessible
    * Control Center is running in preview mode
    * Probe Control Center's window actions and preview presses
    * Close Control Center

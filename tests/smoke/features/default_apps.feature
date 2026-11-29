@native_app @smoke_suite
Feature: Desktop apps the image ships
  Starts each desktop app that the Dakota or Utah image ships itself, waits
  for its window and two of the app's own controls, closes it and checks that
  the window and the process are gone. A missing app fails its scenario.
  Files, Settings and Ptyxis have their own launch checks. Apps that arrive
  as Flatpaks (Firefox, Bazaar, Image Viewer, Video Player, and Papers on both
  images) are not checked here: their desktop files live in the Flatpak export
  directory, and CI masks flatpak-preinstall.service.

  # Dakota stopped building Papers and Baobab into the image in
  # projectbluefin/dakota#1914: both are Flathub apps now, preinstalled by
  # projectbluefin/common at first boot. Their native launch checks went with
  # the in-image copies. flatpak_permissions.feature audits the Flatpaks once
  # CI seeds the system installation, and common_desktop_entries.feature checks
  # the PDF default handler that the Papers Flatpak registers.

  @retry @apps @dakota_family @sla_15s
  Scenario: Disks opens its window and closes
    * the "Disks" app that the image ships opens its window and closes

  @retry @apps @dakota_family @sla_15s
  Scenario: Tour opens its window and closes
    * the "Tour" app that the image ships opens its window and closes

  @retry @apps @dakota_only @sla_15s
  Scenario: Ghostty opens its window and closes on Dakota
    * the "Ghostty" app that the image ships opens its window and closes

  @retry @apps @bluefin @dakota_family @sla_15s
  Scenario: Tweaks opens its window and closes on Utah
    * the "Tweaks" app that the image ships opens its window and closes

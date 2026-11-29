@native_app @smoke_suite
Feature: Desktop apps the image ships
  Starts each desktop app that the Dakota or Utah image ships itself, waits
  for its window and two of the app's own controls, closes it and checks that
  the window and the process are gone. A missing app fails its scenario.
  Files, Settings and Ptyxis have their own launch checks. Apps the test
  harness installs as Flatpaks (Firefox, Bazaar, Image Viewer, Video Player,
  and Papers on Utah) are not checked here. Dakota's Papers is now a Flathub
  preinstall instead of a native build (projectbluefin/dakota#1914), so its
  scenario below launches the Flatpak.

  @retry @apps @dakota_family @sla_15s
  Scenario: Disks opens its window and closes
    * the "Disks" app that the image ships opens its window and closes

  @retry @apps @dakota_family @sla_15s
  Scenario: Tour opens its window and closes
    * the "Tour" app that the image ships opens its window and closes

  @retry @apps @dakota_only @sla_15s
  Scenario: Disk Usage Analyzer opens its window and closes on Dakota
    * the "Disk Usage Analyzer" app that the image ships opens its window and closes

  # Dakota replaced its native Papers build with the org.gnome.Papers Flathub
  # app (projectbluefin/dakota#1914). flatpak-preinstall.service is masked in
  # CI, so the scenario uses the same system Flatpak the harness installs for
  # the MIME checks; on a real boot the image's preinstall provides it.
  @retry @apps @dakota_only @sla_15s
  Scenario: Papers opens its window and closes on Dakota
    * the "Papers" app that the image ships opens its window and closes

  @retry @apps @dakota_only @sla_15s
  Scenario: Ghostty opens its window and closes on Dakota
    * the "Ghostty" app that the image ships opens its window and closes

  @retry @apps @bluefin @dakota_family @sla_15s
  Scenario: Tweaks opens its window and closes on Utah
    * the "Tweaks" app that the image ships opens its window and closes

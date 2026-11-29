@native_app @smoke_suite
Feature: Desktop apps the image ships
  Starts each desktop app that the Dakota or Utah image ships itself, waits
  for its window and two of the app's own controls, closes it and checks that
  the window and the process are gone. A missing app fails its scenario.
  Files, Settings and Ptyxis have their own launch checks. Apps the test
  harness installs as Flatpaks (Firefox, Bazaar, Image Viewer, Video Player,
  and Papers on Utah) are not checked here. Dakota's Papers and Disk Usage
  Analyzer are Flathub apps instead of native builds
  (projectbluefin/dakota#1914), so their scenarios below launch the Flatpak.

  @retry @apps @dakota_family @sla_15s
  Scenario: Disks opens its window and closes
    * the "Disks" app that the image ships opens its window and closes

  @retry @apps @dakota_family @sla_15s
  Scenario: Tour opens its window and closes
    * the "Tour" app that the image ships opens its window and closes

  # Dakota replaced its native baobab build with the org.gnome.baobab Flathub
  # app (projectbluefin/dakota#1914). The check requires the image's own
  # default-app list to name the app, then launches the system Flatpak the
  # harness installs, because CI masks the image's first-boot installers.
  @retry @apps @dakota_only @sla_15s
  Scenario: Disk Usage Analyzer opens its window and closes on Dakota
    * the "Disk Usage Analyzer" app that the image ships opens its window and closes

  # Dakota replaced its native Papers build with the org.gnome.Papers Flathub
  # app (projectbluefin/dakota#1914). The check requires the image's own
  # default-app list (preinstall.d or system-flatpaks.Brewfile) to name the
  # app, then launches the system Flatpak the harness installs, because CI
  # masks those installers.
  @retry @apps @dakota_only @sla_15s
  Scenario: Papers opens its window and closes on Dakota
    * the "Papers" app that the image ships opens its window and closes

  @retry @apps @dakota_only @sla_15s
  Scenario: Ghostty opens its window and closes on Dakota
    * the "Ghostty" app that the image ships opens its window and closes

  @retry @apps @bluefin @dakota_family @sla_15s
  Scenario: Tweaks opens its window and closes on Utah
    * the "Tweaks" app that the image ships opens its window and closes

@native_app @smoke_suite
Feature: Desktop apps the image ships
  Starts each desktop app that the Dakota or Utah image ships itself, waits
  for its window and two of the app's own controls, closes it and checks that
  the window and the process are gone. A missing app fails its scenario.
  Files, Settings and Ptyxis have their own launch checks. Apps the test
  harness installs as Flatpaks (Firefox, Bazaar, Image Viewer, Video Player
  and Papers) are not launched here.

  Dakota stopped building Disk Usage Analyzer and Papers into the image in
  projectbluefin/dakota#1914. projectbluefin/common#1720 declares them as
  Flatpak preinstalls instead, which flatpak-preinstall.service installs at
  first boot. That service is masked in the test VM, so the scenario below
  checks the image's preinstall declarations rather than launching them.

  @retry @apps @dakota_family @sla_15s
  Scenario: Disks opens its window and closes
    * the "Disks" app that the image ships opens its window and closes

  @retry @apps @dakota_family @sla_15s
  Scenario: Tour opens its window and closes
    * the "Tour" app that the image ships opens its window and closes

  @apps @dakota_only
  Scenario: Dakota preinstalls Disk Usage Analyzer and Papers as Flatpaks
    * Run command on VM: "grep -rqxF '[Flatpak Preinstall org.gnome.baobab]' /usr/share/flatpak/preinstall.d && grep -rqxF '[Flatpak Preinstall org.gnome.Papers]' /usr/share/flatpak/preinstall.d"
    * VM command return code is "0"

  @retry @apps @dakota_only @sla_15s
  Scenario: Ghostty opens its window and closes on Dakota
    * the "Ghostty" app that the image ships opens its window and closes

  @retry @apps @bluefin @dakota_family @sla_15s
  Scenario: Tweaks opens its window and closes on Utah
    * the "Tweaks" app that the image ships opens its window and closes

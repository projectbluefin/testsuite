@common @dakota_only
Feature: Dakota Flatpak preinstalls
  Dakota delivers GNOME core apps and a curated set of third-party apps as
  Flathub preinstalls instead of building them into the image.

  The declaration checks read the image's preinstall.d files and always assert.
  The installed checks skip only when flatpak-preinstall.service is masked (as
  in e2e.yml) and the app was not seeded some other way.

  Background:
    * Bluefin VM is booted and reachable over SSH

  Scenario Outline: <app> is declared as a Flatpak preinstall
    * Dakota declares a Flatpak preinstall for "<app>"

    Examples: GNOME core apps
      | app                         |
      | org.gnome.Calendar          |
      | org.gnome.Characters        |
      | org.gnome.Connections       |
      | org.gnome.Contacts          |
      | org.gnome.Decibels          |
      | org.gnome.DejaDup           |
      | org.gnome.FileRoller        |
      | org.gnome.Firmware          |
      | org.gnome.Logs              |
      | org.gnome.Maps              |
      | org.gnome.NautilusPreviewer |
      | org.gnome.Snapshot          |
      | org.gnome.Weather           |
      | org.gnome.clocks            |
      | org.gnome.font-viewer       |

    Examples: Curated third-party apps
      | app                              |
      | com.ranfdev.DistroShelf          |
      | com.mattjakeman.ExtensionManager |
      | io.github.flattool.Ignition      |
      | io.missioncenter.MissionCenter   |
      | be.alexandervanhee.gradia        |
      | com.github.PintaProject.Pinta    |

  @vm_only
  Scenario Outline: <app> preinstall is installed when the lane seeds it
    * Dakota preinstalled Flatpak "<app>" is installed unless preinstalling is masked

    Examples: GNOME core apps
      | app                         |
      | org.gnome.Calendar          |
      | org.gnome.Characters        |
      | org.gnome.Connections       |
      | org.gnome.Contacts          |
      | org.gnome.Decibels          |
      | org.gnome.DejaDup           |
      | org.gnome.FileRoller        |
      | org.gnome.Firmware          |
      | org.gnome.Logs              |
      | org.gnome.Maps              |
      | org.gnome.NautilusPreviewer |
      | org.gnome.Snapshot          |
      | org.gnome.Weather           |
      | org.gnome.clocks            |
      | org.gnome.font-viewer       |

    Examples: Curated third-party apps
      | app                              |
      | com.ranfdev.DistroShelf          |
      | com.mattjakeman.ExtensionManager |
      | io.github.flattool.Ignition      |
      | io.missioncenter.MissionCenter   |
      | be.alexandervanhee.gradia        |
      | com.github.PintaProject.Pinta    |

  # GNOME Calendar is a Flatpak, but its Exchange and Microsoft 365 backends
  # are host modules of evolution-data-server, built from evolution-ews.
  Scenario Outline: Calendar host backend <module> is present
    * Dakota host ships the evolution-data-server calendar backend "<module>"

    Examples:
      | module                         |
      | libecalbackendews.so           |
      | libecalbackendmicrosoft365.so  |

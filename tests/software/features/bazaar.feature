@software_suite
Feature: Bazaar CLI validation
  Validates Bazaar (io.github.kolunmi.Bazaar) Flatpak presence and metadata
  without requiring AT-SPI GUI access. Dakota requires Bazaar. Elsewhere
  the environment skips these scenarios when Bazaar is absent.

  Replaces the @pending placeholder from issue #419. AT-SPI Bazaar GUI
  coverage lives in bazaar_ui.feature and bazaar_navigation.feature.

  @software @bazaar
  Scenario: Bazaar is installed
    * Flatpak app "io.github.kolunmi.Bazaar" is installed

  @software @bazaar
  Scenario: Bazaar app info is queryable
    * Flatpak app info is queryable for "io.github.kolunmi.Bazaar"

  @software @bazaar
  Scenario: Bazaar is sourced from Flathub
    * Flatpak app "io.github.kolunmi.Bazaar" is from remote "flathub"

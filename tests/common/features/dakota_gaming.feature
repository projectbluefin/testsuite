@common @dakota_gaming @vm_only
Feature: Dakota gaming images

  Scenario: The running OGC kernel exposes the ntsync device
    * Run SSH command: "uname -r | grep -E -- '-ogc[0-9]+$'"
    * SSH command return code is "0"
    * Run SSH command: "test -d /sys/module/ntsync && test -c /dev/ntsync"
    * SSH command return code is "0"

  Scenario: Native Steam and the Gamescope Steam session are available
    * Run SSH command: "test -x /usr/bin/steam && test -x /usr/bin/gamescope && test -x /usr/bin/gamescope-session-plus"
    * SSH command return code is "0"
    * Run SSH command: "grep -Fx 'Exec=gamescope-session-plus steam' /usr/share/wayland-sessions/gamescope-session-steam.desktop"
    * SSH command return code is "0"
    * Run SSH command: "test -s /usr/lib/systemd/user/gamescope-session-plus@.service"
    * SSH command return code is "0"

  Scenario: MangoHud and the vkBasalt Vulkan layer are installed
    * Run SSH command: "test -x /usr/bin/mangohud"
    * SSH command return code is "0"
    * Run SSH command: "test -s /usr/share/vulkan/implicit_layer.d/vkBasalt.json && for lib in /usr/lib*/vkbasalt/libvkbasalt.so; do test -s $lib || exit 1; done"
    * SSH command return code is "0"

  Scenario: InputPlumber ships its controller daemon and suspend hook
    * Run SSH command: "test -x /usr/bin/inputplumber"
    * SSH command return code is "0"
    * Run SSH command: "test -s /usr/lib/systemd/system/inputplumber.service && test -s /usr/lib/systemd/system/inputplumber-suspend.service"
    * SSH command return code is "0"

  Scenario: The running kernel uses Dakota's gaming sysctl values
    * Run SSH command: "sysctl -n kernel.split_lock_mitigate"
    * SSH command return code is "0"
    * SSH command output "is" "0"
    * Run SSH command: "sysctl -n vm.max_map_count"
    * SSH command return code is "0"
    * SSH command output "is" "2147483642"

  Scenario: The unused GameMode clients are absent
    * Run SSH command: "! command -v gamemoderun && test ! -L /usr/bin/gamemoderun && test ! -e /usr/bin/gamemoderun"
    * SSH command return code is "0"
    * Run SSH command: "for lib in /usr/lib*/libgamemode{,auto}.so*; do test ! -e $lib && test ! -L $lib || exit 1; done"
    * SSH command return code is "0"

  Scenario Outline: Dakota declares <app> for Flatpak preinstallation
    * Run SSH command: "grep -Fx '[Flatpak Preinstall <app>]' /usr/share/flatpak/preinstall.d/<app>.preinstall"
    * SSH command return code is "0"

    Examples:
      | app                              |
      | com.github.Matoking.protontricks |
      | com.heroicgameslauncher.hgl      |
      | com.usebottles.bottles           |
      | com.vysp3r.ProtonPlus            |
      | io.github.benjamimgois.goverlay  |
      | net.lutris.Lutris                |

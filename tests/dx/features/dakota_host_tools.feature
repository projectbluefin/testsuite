@dakota_only
Feature: Dakota host developer and Wayland command line tools
  Each tool is installed and answers a version or help request. No scenario
  records a profile, touches the clipboard or starts a container.

  nspawn, flatpak-builder and debuginfod are built into native images and are
  optional extensions on modular builds, so they are skipped only when they are
  missing and the system is a modular (sysext) build.

  # ── Native builds ──────────────────────────────────────────────────────────

  # The D-Bus and polkit checks follow the version check, so a skip there also
  # skips them. Neither one starts the nspawn service.
  @plain_ssh
  Scenario: nspawn is built into native Dakota with its D-Bus service and polkit actions
    * Native-build Dakota host tool "nspawn --version" prints "nspawn "
    * Dakota host tool "busctl --system --no-pager list --activatable | grep org.nspawn" prints "org.nspawn"
    * Dakota host tool "pkaction --action-id org.nspawn.manage" prints "org.nspawn.manage"

  @plain_ssh
  Scenario: flatpak-builder is built into native Dakota
    * Native-build Dakota host tool "flatpak-builder --version" prints "flatpak-builder "

  @plain_ssh
  Scenario: debuginfod is built into native Dakota
    * Native-build Dakota host tool "debuginfod --version" prints "debuginfod (elfutils)"

  # ── All Dakota builds ──────────────────────────────────────────────────────

  @plain_ssh
  Scenario: waypipe is available on Dakota
    * Dakota host tool "waypipe --version" prints "waypipe "

  @plain_ssh
  Scenario: The Wayland clipboard tools are available on Dakota
    * Dakota host tool "wl-copy --version" prints "wl-clipboard "
    * Dakota host tool "wl-paste --version" prints "wl-clipboard "

  @plain_ssh
  Scenario: The Sysprof command line profiler is available on Dakota
    * Dakota host tool "sysprof-cli --version" prints "Sysprof "

  # riscv64 is foreign to both Dakota architectures (x86_64 and aarch64).
  @plain_ssh
  Scenario: qemu-user runs foreign binaries through binfmt_misc on Dakota
    * Dakota host tool "qemu-riscv64 --version" prints "qemu-riscv64 version"
    * Dakota host tool "cat /proc/sys/fs/binfmt_misc/qemu-riscv64" prints "enabled"
    * Dakota host tool "cat /proc/sys/fs/binfmt_misc/qemu-riscv64" prints "interpreter /usr/bin/qemu-riscv64"

  @plain_ssh
  Scenario: Git LFS is available on Dakota
    * Dakota host tool "git lfs version" prints "git-lfs/"

  @plain_ssh
  Scenario: The tealdeer tldr client is available on Dakota
    * Dakota host tool "tldr --version" prints "tealdeer "

  @plain_ssh
  Scenario: gum is available on Dakota
    * Dakota host tool "gum --version" prints "gum version"

@server_installer
Feature: Native Bluefin Server installer
  The real systemd-sysinstall and systemd-repart run in QEMU, driven by the
  harness in projectbluefin/server. The log checks below read the evidence that
  harness keeps, so a harness that stops checking an outcome cannot pass alone.
  tests/server_installer/inventory.json maps each scenario to the installer
  choices it covers and names the choices nothing covers yet.

  Scenario: The installer still asks the questions this suite was reviewed against
    Then the reviewed installer sources are unchanged

  Scenario: Install the minimal profile from the USB stick at the console
    When Server's installer harness runs the "usb-minimal" case
    Then the "2-install.console-proof.log" log shows "PROBE boot-menu entry=0 "
    And the "2-install.screen.log" log shows "There is no disk 9."
    And the "2-install.screen.log" log shows "Not a disk number: disk"
    # Asked first, then again after 9, after a word and after Enter alone.
    And a snapshot in the "2-install.screen.log" log shows "Disk number (1-2), or q to cancel:" on at least 4 lines
    And the "2-install.ttyS1.log" log shows "PROBE-LOG disk-choice BLUEFIN_INSTALL_TARGET=/dev/disk/by-id/virtio-bluefin-target"
    And the "2-install.ttyS1.log" log shows "PROBE sysinstall=success installed-slot-b=0 installed-parts=3 decoy-parts=0"
    And the "3-first-boot.screen.log" log shows "so it is not accepted here."
    And a snapshot in the "3-first-boot.screen.log" log shows "would lock root for good, so it is not accepted here." on at least 2 lines
    And the "3-first-boot.screen.log" log shows "Entered passwords did not match, please try again."
    And the "3-first-boot.screen.log" log shows "Login incorrect"
    And the "3-first-boot.screen.log" log shows "uid=0(root) gid=0(root)"
    And the "3-first-boot.ttyS1.log" log shows "PROBE root-password=set"
    And the "3-first-boot.ttyS1.log" log shows "PROBE secureboot=enabled (user)"
    And the "3-first-boot.ttyS1.log" log shows "PROBE root=xfs@bluefin-target"
    And the "3-first-boot.ttyS1.log" log shows "PROBE failed=0"
    And the "4-with-installer.ttyS1.log" log shows "PROBE boots=2"
    And the screenshots of this case are saved

  Scenario: Install the Home Server profile from the USB stick at the console
    When Server's installer harness runs the "usb-home-server" case
    Then the "2-install.console-proof.log" log shows "PROBE boot-menu entry=1 "
    And the "2-install.screen.log" log shows "Enable Podman host engine?"
    And the "2-install.ttyS1.log" log shows "PROBE sysinstall=success installed-slot-b=0 installed-parts=3 decoy-parts=0"
    And the "3-first-boot.ttyS1.log" log shows "PROBE home-server=PASS"
    And the "3-first-boot.ttyS1.log" log shows "PROBE root-password=set"
    And the "3-first-boot.ttyS1.log" log shows "PROBE failed=0"
    And the screenshots of this case are saved

  Scenario: A failed install leaves its error on screen and both disks unchanged
    When Server's installer harness runs the "usb-failed-install" case
    Then the "2-install.failure.screen.txt" log shows "Failed to open kernel image"
    And the "2-install.console-proof.log" log shows "PROBE failure-alive=no-reboot-or-halt"
    And the "2-install.ttyS1.log" log shows "PROBE failure-parts=0 decoy-parts=0"
    And the "2-install.screen.log" log never shows "is installed."

  Scenario: Saying no to the install cancels it and leaves both disks unchanged
    When Server's installer harness runs the "usb-declined-install" case
    Then the "2-install.screen.log" log shows "Invalid input 'maybe'"
    And the "2-install.failure.screen.txt" log shows "Installation not confirmed, cancelling"
    And the "2-install.console-proof.log" log shows "PROBE failure-alive=no-reboot-or-halt"
    And the "2-install.ttyS1.log" log shows "PROBE failure-parts=0 decoy-parts=0"
    And the "2-install.screen.log" log never shows "is installed."

  Scenario: Pressing Enter alone at the summary cancels the install and leaves both disks unchanged
    When Server's installer harness runs the "usb-unanswered-install" case
    Then the "2-install.screen.log" log shows "Invalid input 'maybe'"
    # The full stop keeps "Installation cancelled: no disk was chosen." out.
    And the "2-install.failure.screen.txt" log shows "Installation cancelled."
    And the "2-install.console-proof.log" log shows "PROBE failure-alive=no-reboot-or-halt"
    And the "2-install.ttyS1.log" log shows "PROBE failure-parts=0 decoy-parts=0"
    And the "2-install.screen.log" log never shows "is installed."

  Scenario: Cancelling at the disk question leaves both disks unchanged
    When Server's installer harness runs the "usb-cancelled-install" case
    Then the "2-install.failure.screen.txt" log shows "Installation cancelled: no disk was chosen."
    And the "2-install.failure.screen.txt" log shows "No disk was changed."
    And the "2-install.console-proof.log" log shows "PROBE failure-alive=no-reboot-or-halt"
    And the "2-install.ttyS1.log" log shows "PROBE cancel-sysinstall-state=inactive"
    And the "2-install.ttyS1.log" log shows "PROBE cancel-disks=2"
    And the "2-install.ttyS1.log" log shows "PROBE failure-parts=0 decoy-parts=0"
    And the "2-install.screen.log" log never shows "is installed."

  Scenario: Cancelling at a Home Server question leaves both disks unchanged
    When Server's installer harness runs the "usb-home-server-cancelled" case
    Then the "2-install.screen.log" log shows "Choose yes or no (Enter accepts the displayed default)."
    # Asked first, then again after the wrong answer.
    And a snapshot in the "2-install.screen.log" log shows "Enable Podman host engine?" on at least 2 lines
    And the "2-install.failure.screen.txt" log shows "Installation cancelled. No disk was changed."
    # The disk question comes after the Home Server ones, so it is never asked.
    And the "2-install.screen.log" log never shows "Disk number"
    And the "2-install.console-proof.log" log shows "PROBE failure-alive=no-reboot-or-halt"
    And the "2-install.ttyS1.log" log shows "PROBE cancel-sysinstall-state=inactive"
    And the "2-install.ttyS1.log" log shows "PROBE cancel-disks=2"
    And the "2-install.ttyS1.log" log shows "PROBE failure-parts=0 decoy-parts=0"
    And the "2-install.screen.log" log never shows "is installed."

  Scenario: Without a disk to install to the installer says so and stops
    When Server's installer harness runs the "usb-no-disk" case
    Then the "2-install.failure.screen.txt" log shows "Installation cancelled: no disk to install to was found"
    And the "2-install.failure.screen.txt" log shows "No disk was changed."
    # The stick is never offered, so there is nothing to choose.
    And the "2-install.screen.log" log never shows "Disk number"
    And the "2-install.console-proof.log" log shows "PROBE failure-alive=no-reboot-or-halt"
    And the "2-install.ttyS1.log" log shows "PROBE cancel-sysinstall-state=inactive"
    And the "2-install.ttyS1.log" log shows "PROBE cancel-disks=0"
    And the "2-install.screen.log" log never shows "is installed."

  Scenario: A disk that is too small is refused before anything is written
    When Server's installer harness runs the "usb-too-small-disk" case
    Then the "2-install.failure.screen.txt" log shows "The selected disk is not large enough for an OS installation"
    # Refused before the summary, so the person is never asked to confirm.
    And the "2-install.screen.log" log never shows "type 'yes' to confirm"
    And the "2-install.console-proof.log" log shows "PROBE failure-alive=no-reboot-or-halt"
    And the "2-install.ttyS1.log" log shows "PROBE failure-result=exit-code status=1 action=none"
    And the "2-install.ttyS1.log" log shows "PROBE failure-parts=0 decoy-parts=0"
    And the "2-install.screen.log" log never shows "is installed."

  Scenario: Pressing Enter alone picks the only disk and installs to it
    When Server's installer harness runs the "usb-only-disk-install" case
    Then the "2-install.screen.log" log shows "Disk number [1], or q to cancel:"
    # Enter was pressed alone: no number was typed.
    And the "2-install.screen.log" log never shows "Disk number [1], or q to cancel: 1"
    And the "2-install.screen.log" log never shows "virtio-bluefin-decoy"
    And the "2-install.ttyS1.log" log shows "PROBE-LOG disk-choice BLUEFIN_INSTALL_TARGET=/dev/disk/by-id/virtio-bluefin-target"
    And the "2-install.ttyS1.log" log shows "PROBE sysinstall=success installed-slot-b=0 installed-parts=3 decoy-parts=none"
    And the "3-first-boot.ttyS1.log" log shows "PROBE root=xfs@bluefin-target"
    And the "3-first-boot.ttyS1.log" log shows "PROBE failed=0"

  Scenario: An unattended install without Secure Boot needs explicit permission
    When Server's installer harness runs the "usb-secure-boot-off" case
    Then the "2-refused.ttyS1.log" log shows "PROBE secure-boot-check=exit-code 1"
    And the "2-refused.ttyS1.log" log never shows "PROBE sysinstall="
    And the "2-install.ttyS1.log" log shows "PROBE secure-boot-check=passed"
    And the "2-install.ttyS1.log" log shows "PROBE sysinstall=success"
    And the "2-install.screen.log" log shows "Remove the USB stick when the screen goes blank."
    And the "3-first-boot.ttyS1.log" log shows "PROBE root-password=locked"
    And the "3-first-boot.ttyS1.log" log shows "PROBE root=xfs@bluefin-target"

  Scenario: Install to disk from a network-booted machine at the console
    When Server's installer harness runs the "diskless-console" case
    Then the "2-install.screen.log" log shows "virtio-bluefin-decoy"
    And the "3-first-boot.ttyS1.log" log shows "PROBE secureboot=enabled (user)"
    And the "3-first-boot.ttyS1.log" log shows "PROBE root=xfs@bluefin-target"
    And the "3-first-boot.ttyS1.log" log shows "PROBE failed=0"
    And the screenshots of this case are saved

  Scenario: Saying no to an install from a network-booted machine leaves both disks unchanged
    When Server's installer harness runs the "diskless-declined" case
    # No guest probe reports on the disks here: the harness compares both with
    # zeros after the machine is off, and exits non-zero if either has data.
    Then the "2-install.screen.log" log shows "virtio-bluefin-decoy"
    And the "2-install.screen.log" log shows "type 'yes' to confirm"
    And the "2-install.screen.log" log shows "Installation not confirmed, cancelling"
    And the "2-install.screen.log" log never shows "Installation succeeded."

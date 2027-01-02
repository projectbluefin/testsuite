@hardware_emulation
Feature: Emulated hardware peripheral validation
  Validates GNOME/systemd interaction with KubeVirt-emulated hardware.
  All devices are virtual — no physical hardware required.
  Runner: plain SSH behave (CLI checks) or qecore for GUI interaction.

  # Requires: VM spec with additional devices (audio, TPM, watchdog).
  # See QA-REVIEW.md Epic E12 for full design.

  Background:
    * Bluefin VM is booted and reachable over SSH

  # ── Audio ──────────────────────────────────────────────────────────────────

  @hardware @audio
  Scenario: PipeWire audio service is running
    * Run SSH command: "systemctl --user is-active pipewire.service"
    * SSH command output "is" "active"

  @hardware @audio
  Scenario: Audio output sink is detected
    * Audio output sink is detected

  @hardware @audio
  Scenario: PipeWire reports no errors on startup
    * PipeWire reports no startup errors

  # ── TPM 2.0 ────────────────────────────────────────────────────────────────

  @hardware @tpm
  Scenario: TPM 2.0 device is present
    * Run SSH command: "test -c /dev/tpm0 && echo present || echo missing"
    * SSH command output "is" "present"

  @hardware @tpm
  Scenario: tpm2-tools can query TPM capabilities
    * TPM 2.0 capabilities can be queried

  # ── Watchdog ───────────────────────────────────────────────────────────────

  @hardware @watchdog
  Scenario: Hardware watchdog device exists
    * Run SSH command: "test -c /dev/watchdog && echo present || echo missing"
    * SSH command output "is" "present"

  @hardware @watchdog
  Scenario: systemd watchdog is configured
    * Watchdog device is configured

  # ── USB Mass Storage ───────────────────────────────────────────────────────

  @hardware @usb
  Scenario: USB controller is detected by kernel
    * Run SSH command: "lsusb 2>/dev/null | grep -c -i 'hub\|host'"
    * SSH command output is not "0"

  # ── Display / virtio-gpu ───────────────────────────────────────────────────

  @hardware @display
  Scenario: virtio-gpu is the active display adapter
    * Run SSH command: "lspci | grep -i -c 'virtio.*display\|virtio.*gpu'"
    * SSH command output is not "0"

  @hardware @display
  Scenario: Wayland session is using virtio-gpu
    * Wayland session is active

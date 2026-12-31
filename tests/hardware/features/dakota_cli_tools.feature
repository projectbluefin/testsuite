@hardware_emulation
Feature: Dakota observability, networking and hardware CLI tools
  Each tool is installed and answers a version or help request. No scenario
  reads or changes hardware state.

  Exit codes follow each tool's own source: trace-cmd has no version flag and
  its help exits 255, and nicstat has no version flag (-v means verbose) and
  its help exits 1.

  Native-build tools are skipped only when they are missing and the system has
  a merged system extension (modular build).

  Background:
    * Bluefin VM is booted and reachable over SSH

  # ── Observability (native builds) ──────────────────────────────────────────

  @hardware @dakota_only
  Scenario: bpftop is built into native Dakota
    * Native-build Dakota CLI tool "bpftop --version" exits 0 and prints "bpftop"

  @hardware @dakota_only
  Scenario: trace-cmd is built into native Dakota
    * Native-build Dakota CLI tool "trace-cmd help" exits 255 and prints "trace-cmd version"

  @hardware @dakota_only
  Scenario: sysstat sar is built into native Dakota
    * Native-build Dakota CLI tool "sar -V" exits 0 and prints "sysstat version"

  @hardware @dakota_only
  Scenario: sysstat iostat is built into native Dakota
    * Native-build Dakota CLI tool "iostat -V" exits 0 and prints "sysstat version"

  @hardware @dakota_only
  Scenario: nicstat is built into native Dakota
    * Native-build Dakota CLI tool "nicstat -h" exits 1 and prints "USAGE: nicstat"

  @hardware @dakota_only
  Scenario: tiptop is built into native Dakota
    * Native-build Dakota CLI tool "tiptop --version" exits 0 and prints "tiptop version"

  # ── Networking and hardware (all Dakota builds) ────────────────────────────

  @hardware @dakota_only
  Scenario: nethogs is available on Dakota
    * Dakota CLI tool "nethogs -V" exits 0 and prints "version"

  @hardware @dakota_only
  Scenario: lm-sensors is available on Dakota
    * Dakota CLI tool "sensors -v" exits 0 and prints "sensors version"

  @hardware @dakota_only
  Scenario: powertop is available on Dakota
    * Dakota CLI tool "powertop --version" exits 0 and prints "PowerTOP version"

  @hardware @dakota_only
  Scenario: ddcutil is available on Dakota
    * Dakota CLI tool "ddcutil --version" exits 0 and prints "ddcutil"

  @hardware @dakota_only
  Scenario: kanata is available on Dakota
    * Dakota CLI tool "kanata --version" exits 0 and prints "kanata"

  @hardware @dakota_only
  Scenario: ydotool is available on Dakota
    * Dakota CLI tool "ydotool help" exits 0 and prints "Available commands"

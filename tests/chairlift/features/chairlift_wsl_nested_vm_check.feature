@chairlift_suite
Feature: Check guest nested virtualization readiness for WSL Mode
  Before adding an end-to-end WSL Mode scenario to the chairlift suite,
  verify whether the QEMU guest on the test runner exposes nested
  virtualization at all (projectbluefin/testsuite#1525, step 1).

  The check runs over SSH without starting Control Center and prints one
  "CHAIRLIFT wsl:" evidence line with /dev/kvm, /proc/cpuinfo vmx|svm
  count, and nsl doctor output when nsl is installed.

  @chairlift @wsl_nested_vm_check
  Scenario: Record guest nested virtualization readiness for WSL Mode
    * Record guest nested virtualization readiness for WSL Mode

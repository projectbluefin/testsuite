@common @dakota_only
Feature: systemd-homed probe (throwaway spike, not for merge)
  Records how systemd-homed really behaves on the booted Dakota image, for
  the homed test drafts HM-01 to HM-06: LUKS-encrypted homes, the login
  stacks driven through libpam, and the facts the directory drafts took
  from source. It creates and removes accounts named hmprobe-* in this
  throwaway VM and removes every one of them again at the end. It writes
  homed-probe2.txt to the results directory and prints it to the job log.
  Its one step never fails, so the scenario passes whenever it ran. The
  file name sorts last, so it runs after every other common feature.

  Scenario: Record systemd-homed's encrypted homes, login stacks and the facts the homed drafts assume
    * the homed probe records encrypted homes, login stacks and homed facts

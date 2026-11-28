@common @dakota_only
Feature: systemd-homed login stack probe (throwaway spike, not for merge)
  Records, for package HM-04, what Dakota's PAM stacks really do with a
  systemd-homed account: the right and a wrong password through every stack
  that reaches pam_systemd_home and through two one-module stacks, a PAM
  session opened and closed as root, and a locked account. It creates one
  directory-storage account, hmprobe-pam2, with a generous login rate limit
  so homed's rate limiter cannot answer in place of a password check, plus
  two PAM service files /etc/pam.d/hmprobe-pam2-*. Its clean-up removes
  every hmprobe-* account and both files, also after a failed step, then
  prints homectl list. It writes pam-probe.txt beside results/results.json
  in the uploaded results and prints it to the job log. Its one step never
  fails, so the scenario passes whenever it ran.

  Scenario: Record login stacks, PAM sessions and a locked account for a homed account
    * the homed PAM probe records login stacks, sessions and a locked account

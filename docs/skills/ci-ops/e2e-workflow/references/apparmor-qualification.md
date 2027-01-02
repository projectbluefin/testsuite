---
name: apparmor-qualification
description: "What scripts/apparmor_qualify.py checks on AppArmor images: expected mode, loaded profiles, denial gate, canary."
metadata:
  type: reference
  audience: agents
  maturity: experimental
---
# AppArmor qualification

`scripts/apparmor_qualify.py` is the AppArmor counterpart of
`scripts/selinux_qualify.py` (see [selinux-enforcing.md](selinux-enforcing.md)).
`e2e.yml` and `manual.yml` run it by default. `apparmor_enforcing: false` skips
it; use that only to triage.

## In the workflow

| Stage | Step | What it does |
|-------|------|--------------|
| Expected mode | install step | reads the mounted image and sets `APPARMOR_EXPECTED`: `enforcing`, `unsupported`, or `off` when opted out or when `test_ref` predates this lane |
| Kernel arguments | install step | for a direct `-kernel` boot of an `enforcing` image, appends the `kernel-args` output to `KERNEL_ARGS`; every other boot is unchanged |
| After boot | **Verify AppArmor enforcing** | `check-mode`; on an `unsupported` image it fails only if the guest enforces profiles |
| After suite | **AppArmor denial gate** | `check-mode`, collect, `gate`, canary, collect again, `canary`; only when `enforcing` |

Evidence goes to `results/apparmor/`, uploaded with the results artifact.

An image that ships profiles and `apparmor.service` but never turns AppArmor on
gets the warning `AppArmor not turned on` and skips the gate. On
`dakota:testing`, the installed boot entry had no `lsm=`, `security=` or
`apparmor=` (run 53056337653, 2026-12-31), and a direct boot skipped
`apparmor.service` (run 53222277585, 2027-01-02).

## Commands

| Command | Fails when |
|---------|------------|
| `expected-mode DEPLOY [--requested MODE]` | never; prints `enforcing image` when the image ships `/etc/apparmor.d` profiles and `apparmor.service` and turns AppArmor on, `unsupported not-enabled` when it ships them but does not turn it on, otherwise `unsupported -`; a requested mode wins and prints `<mode> input` |
| `kernel-args DEPLOY` | never; prints the `lsm=`, `security=`, `apparmor=` and `selinux=` arguments from `/usr/lib/bootc/kargs.d` |
| `check-mode EXPECTED --lsm --enabled --profiles --allowlist` | `apparmor` is not in the LSM list, `enabled` is not `Y`, too few profiles enforce (`--min-enforced`, default 1), too many complain (`--max-complain`, default 0), or a baseline profile is not enforced |
| `gate LOG --allowlist [--profiles]` | a denial is not allowlisted, or a baseline profile logged a complain-mode record or (with `--profiles`) is not enforced |
| `canary BEFORE AFTER --allowlist [--diagnostics]` | no new denial from the canary profile, or it would not fail the gate |

Exit 1 is a failed check; exit 2 is a bad allowlist or missing evidence.

## Facts to keep in mind

- Profiles alone do not mean AppArmor runs. LXC and libvirt can install files
  in `/etc/apparmor.d` on an image whose kernel never loads them, so
  detection also needs `apparmor.service`.
- The kernel starts only the first of SELinux, Smack and AppArmor in its list.
  `lsm=` replaces the built-in `CONFIG_LSM` list, and `security=` is ignored
  when `lsm=` is set. A `CONFIG_LSM` that names `apparmor` after `selinux`
  therefore does not turn AppArmor on.
- `/sys/kernel/security/apparmor/profiles` is readable by root only. Copy it
  with `sudo`; an empty copy fails the check.
- A profile in complain mode logs `apparmor="ALLOWED"`, not `DENIED`. The
  operation went through, so a denial-only search misses the regression.
- D-Bus denials use `label`, `mask` and `peer_label` where kernel denials use
  `profile`, `denied_mask` and `peer`. The helper maps them.
- The kernel writes names containing spaces as bare hex. The helper decodes
  them.

## Allowlist

`apparmor_allowlist.yaml` holds `baseline_profiles` and `allowed_denials`. An
entry must name every matching field the denial carries, so leaving one out
narrows the entry instead of widening it. `*` in `name`, `path` and `peer`
stays within one path component. Baseline complain-mode records can't be
allowlisted.

## Canary input

The canary script (`scripts/apparmor_canary.sh`) runs under a
profile named `testsuite_apparmor_canary`, or names its own in the diagnostics.
The helper reads these `key=value` lines: `canary_profile`, `load_rc`,
`load_output`, `canary_rc`, `canary_output`, `collect_rc`, and `canary_ssh_rc`
(and still accepts the older `profile_load_rc` and `canary_stderr` aliases).

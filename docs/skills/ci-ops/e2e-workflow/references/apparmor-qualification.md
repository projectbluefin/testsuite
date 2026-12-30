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
**`e2e.yml` does not call it yet.** An AppArmor-only image still reports
`SELINUX_EXPECTED=unsupported` and skips the denial gate until the workflow,
a denial collector and a canary script are added.

| Command | Fails when |
|---------|------------|
| `expected-mode DEPLOY [--requested MODE]` | never; prints `enforcing image` when the deployment ships both `/etc/apparmor.d` profiles and `apparmor.service`, otherwise `unsupported -`; a requested mode wins and prints `<mode> input` |
| `check-mode EXPECTED --lsm --enabled --profiles --allowlist` | `apparmor` is not in the LSM list, `enabled` is not `Y`, too few profiles enforce (`--min-enforced`, default 1), too many complain (`--max-complain`, default 0), or a baseline profile is not enforced |
| `gate LOG --allowlist [--profiles]` | a denial is not allowlisted, or a baseline profile logged a complain-mode record or (with `--profiles`) is not enforced |
| `canary BEFORE AFTER --allowlist [--diagnostics]` | no new denial from the canary profile, or it would not fail the gate |

Exit 1 is a failed check; exit 2 is a bad allowlist or missing evidence.

## Facts to keep in mind

- Profiles alone do not mean AppArmor runs. LXC and libvirt can install files
  in `/etc/apparmor.d` on an image whose kernel never loads them, so
  detection also needs `apparmor.service`.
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

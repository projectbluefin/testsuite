---
name: apparmor-denials
description: "The AppArmor denial collector, canary and allowlist for e2e guests: how to run them and what they print."
metadata:
  type: reference
  audience: agents
  maturity: experimental
---
# AppArmor denial collection in the e2e guest

The AppArmor counterpart of [selinux-enforcing.md](selinux-enforcing.md), for
images that ship AppArmor instead (Dakota). The **AppArmor denial gate** step in
`e2e.yml` runs them and `scripts/apparmor_qualify.py` judges the result; see
[apparmor-qualification.md](apparmor-qualification.md).

Both scripts run in the guest as root, piped over SSH:

```bash
$SSH 'sudo bash -s' < scripts/apparmor_collect_denials.sh > denials.log
$SSH 'sudo bash -s' < scripts/apparmor_canary.sh > canary-diagnostics.txt
```

Every command in a piped script that could read stdin needs `</dev/null`, or
it eats the rest of the script.

## Collector

Prints raw `apparmor="DENIED"` and `apparmor="KILLED"` records from `/var/log/audit/audit.log*`, the
whole journal (all kept boots) and `dmesg`. `bash -s -- --include-allowed`
also prints `apparmor="ALLOWED"` (complain-mode) records. One event can appear
once per source, and journald's audit transport drops the audit serial under
`-o cat`, so a consumer must not treat the line count as an event count.

Exit 1 means no source could be read; exit 0 with no output means no denials
were found.

## Canary

Loads a temporary profile, `testsuite_apparmor_canary`, attached to a copy of
`cat` in a fresh `/run` directory, and reads a file the profile does not grant.
An explicit `deny` rule would silence the audit record, so the profile has
none. Both are removed on exit; installed profiles are untouched. Exit 1 means
the temporary profile could not be unloaded.

Run the collector again afterwards: the canary passed only if the new log has
a `DENIED` record with `profile="testsuite_apparmor_canary"` that the earlier
log did not.

| Key | Meaning |
|-----|---------|
| `canary_profile`, `canary_target` | what to look for in the record |
| `lsm`, `apparmor_enabled` | kernel state |
| `load_rc`, `load_output` | `apparmor_parser --replace`; non-zero or `none` means the canary did not run |
| `canary_rc`, `canary_output` | the confined read; 1 is expected, 0 means it was not blocked |
| `audit_log`, `auditd`, `journal_denials`, `dmesg_denials` | where the record could have gone |
| `unload_rc`, `unload_output` | removal of the temporary profile |

## Allowlist

`apparmor_allowlist.yaml` holds `baseline_profiles` (profiles that must stay
loaded in enforce mode) and `allowed_denials` (starts empty). Its header is the
schema; every denial entry needs `profile`, `operation`, and `reason`, plus
`upstream_bug` when tracked upstream, and must name every matching field the
denial carries. `*` in `name`, `path`, and `peer` matches within one path
component.

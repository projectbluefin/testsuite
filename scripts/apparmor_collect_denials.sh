#!/usr/bin/env bash
# Print every AppArmor block record the e2e guest has logged, across all boots.
#
# Runs inside the guest as root (piped over SSH: `sudo bash -s < this`).
# Pass `sudo bash -s -- --include-allowed < this` to also print
# apparmor="ALLOWED" records (complain-mode profiles).
#
# Output is the raw audit record, one per line, for
# scripts/apparmor_qualify.py to parse. Records reach different sinks
# depending on whether auditd runs, so all of them are read and one event may
# be printed more than once; the parser de-duplicates.
# Exits 1 when neither the audit log, the journal nor dmesg could be read, so
# that an empty result never stands in for "nothing was looked at".
set -uo pipefail

pattern='apparmor="(DENIED|KILLED)"'
if [[ "${1:-}" == "--include-allowed" ]]; then
  pattern='apparmor="(DENIED|KILLED|ALLOWED)"'
fi

sources=0
# The raw logs, including rotated ones. Not `ausearch -m`: AppArmor uses
# several record types (AVC, USER_AVC, APPARMOR_DENIED).
if [[ -s /var/log/audit/audit.log ]]; then
  grep -ahE "${pattern}" /var/log/audit/audit.log*
  # 1 means no match, which is a successful read.
  [[ $? -le 1 ]] && sources=$((sources + 1))
fi
# Every boot the journal kept, all transports: kernel (kmsg), audit, syslog.
journalctl --no-pager -o cat </dev/null 2>/dev/null | grep -aE "${pattern}"
[[ ${PIPESTATUS[0]} -eq 0 ]] && sources=$((sources + 1))
# This boot's kernel records, in case journald missed or rate-limited them.
dmesg 2>/dev/null </dev/null | grep -aE "${pattern}"
[[ ${PIPESTATUS[0]} -eq 0 ]] && sources=$((sources + 1))

if [[ ${sources} -eq 0 ]]; then
  echo "apparmor_collect_denials: no audit log, journal or dmesg could be read" >&2
  exit 1
fi

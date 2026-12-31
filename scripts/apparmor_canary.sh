#!/usr/bin/env bash
# Trigger one deliberate AppArmor denial in the e2e guest and report how it went.
#
# Runs inside the guest as root (piped over SSH: `sudo bash -s < this`).
# Prints `key=value` lines only, so the caller can tell "the canary could not
# run" apart from "the canary ran but its denial was not collected".
#
# It copies cat into a fresh directory under /run, loads a temporary enforcing
# profile attached to that copy, and has the copy read a file the profile does
# not grant. The profile has no `deny` rule, which would silence the audit
# record. No installed profile or setting is changed; the temporary profile and
# directory are removed on exit. Attaching by path avoids needing aa-exec.
#
# Exits 1 only if the temporary profile could not be unloaded.
set -uo pipefail

PROFILE=testsuite_apparmor_canary
dir=
loaded=0

one_line() { tr '\n' ' ' | sed -E 's/[[:space:]]+/ /g; s/^ //; s/ $//'; }

cleanup() {
  local status=$? out rc
  if [[ ${loaded} -eq 1 ]]; then
    out=$(apparmor_parser --remove --skip-cache "${dir}/profile" 2>&1 </dev/null)
    rc=$?
    echo "unload_rc=${rc}"
    if [[ ${rc} -ne 0 ]]; then
      echo "unload_output=$(one_line <<<"${out}")"
      status=1
    fi
  fi
  [[ -n "${dir}" ]] && rm -rf -- "${dir}"
  exit "${status}"
}
trap cleanup EXIT
trap 'exit 129' HUP INT TERM

echo "canary_profile=${PROFILE}"
echo "lsm=$(cat /sys/kernel/security/lsm 2>/dev/null </dev/null)"
echo "apparmor_enabled=$(cat /sys/module/apparmor/parameters/enabled 2>/dev/null </dev/null)"

dir=$(mktemp -d /run/apparmor-canary.XXXXXX) || { dir=; echo "load_rc=none"; exit 0; }
echo "canary_target=${dir}/target"
cp /usr/bin/cat "${dir}/cat"
echo canary >"${dir}/target"
cat >"${dir}/profile" <<PROFILE_EOF
profile ${PROFILE} ${dir}/cat {
  ${dir}/cat mr,
  /usr/** mr,
  /etc/ld.so.cache r,
}
PROFILE_EOF

out=$(apparmor_parser --replace --skip-cache "${dir}/profile" 2>&1 </dev/null)
rc=$?
echo "load_rc=${rc}"
if [[ ${rc} -ne 0 ]]; then
  echo "load_output=$(one_line <<<"${out}")"
  exit 0
fi
loaded=1

# canary_rc 1 with "Permission denied" is the expected result; 0 means the read
# was not blocked.
out=$(timeout 60 "${dir}/cat" "${dir}/target" 2>&1 </dev/null)
echo "canary_rc=$?"
echo "canary_output=$(one_line <<<"${out}")"

# Let auditd/journald write the record before the collector reads it.
sleep 3

if [[ -s /var/log/audit/audit.log ]]; then
  echo "audit_log=present"
elif [[ -e /var/log/audit/audit.log ]]; then
  echo "audit_log=empty"
else
  echo "audit_log=missing"
fi
echo "auditd=$(systemctl is-active auditd.service 2>/dev/null </dev/null)"
echo "journal_denials=$(journalctl --no-pager -o cat 2>/dev/null </dev/null | grep -acF "profile=\"${PROFILE}\"")"
echo "dmesg_denials=$(dmesg 2>/dev/null </dev/null | grep -acF "profile=\"${PROFILE}\"")"

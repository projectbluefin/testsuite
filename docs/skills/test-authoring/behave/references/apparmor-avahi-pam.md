---
name: apparmor-avahi-pam
description: "Checking AppArmor confinement of avahi-daemon and unix_chkpwd on Dakota: labels, password prompts and VM requirements."
metadata:
  type: reference
  audience: agents
  maturity: experimental
---
# AppArmor checks for avahi-daemon and unix_chkpwd

Used by `tests/security/features/avahi_pam_apparmor.feature`. Needs a Dakota VM
with AppArmor (projectbluefin/dakota#2271), passwordless sudo and `IMAGE` or
`BASE_IMAGE` naming a Dakota image. Other images skip.

- **Avahi must not be masked.** `e2e.yml` masks `avahi-daemon` with kernel
  arguments and `/etc` symlinks. A lane that runs this feature has to leave both
  out; the scenario fails and says so otherwise.
- **`unix_chkpwd` lives for milliseconds.** To read its label, hold its standard
  input open so it waits, then read `/proc/<pid>/attr/current`. Send its output
  to `/dev/null`: a file or socket inherited from the test could itself be denied.
- **`pam_unix` as a non-root user proves the helper ran**, because only root can
  read `/etc/shadow`. Always pair it with a wrong password that must be refused.
- **Dakota's `su` is shadow's**, which refuses to start without a terminal and,
  through `pam_wheel`, for callers outside `wheel`. The probe opens a pty.
- **Use `sudo -k <command>`** and require that a prompt appeared. A cached login
  or a `NOPASSWD` rule would otherwise pass without checking a password.
- **Do not import `tests/common` steps here.** The guest gets only its own suite
  and `tests/shared` ([import rules](step-import-graph.md)).
- `homectl authenticate` is answered by systemd-homed, not `unix_chkpwd`. Its
  scenario shows only that homed logins cause no denial.

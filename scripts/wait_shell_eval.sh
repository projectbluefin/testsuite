#!/usr/bin/env bash
# Run inside the VM: wait for Shell.Eval to work before the GUI tests start.
# Exits 1 only when every call timed out, meaning GNOME Shell is there but frozen:
# behave hangs silently on such a session until the job is cancelled (#1716).
# Other errors only warn, including a refused Eval or a missing GNOME Shell
# service on the bus (this step also runs for KDE suites).
# shellcheck source=/dev/null
source "${SESSION_ENV:-/tmp/session.env}"

answered=false
for i in 1 2 3 4 5; do
  result=$(gdbus call --session --dest org.gnome.Shell \
    --object-path /org/gnome/Shell --method org.gnome.Shell.Eval '1' 2>&1)
  echo "Shell.Eval check ${i}: ${result}"
  case "${result}" in
    *'(true,'*) echo 'Shell.Eval confirmed'; exit 0 ;;
    *'Timeout was reached'*) ;;
    *) answered=true ;;
  esac
  sleep "${RETRY_DELAY:-2}"
done

if [[ "${answered}" == false ]]; then
  echo "::error title=GNOME Shell not responding::All 5 Shell.Eval calls timed out, so the GUI tests were not started. Re-run the failed job; if it repeats, check the image's GNOME Shell."
  exit 1
fi
echo 'WARNING: Shell.Eval not confirmed'

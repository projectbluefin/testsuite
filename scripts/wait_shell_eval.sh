#!/usr/bin/env bash
# Run inside the VM: wait for Shell.Eval to work before the GUI tests start.
# Exits 1 only when every call timed out, meaning GNOME Shell is there but frozen:
# behave hangs silently on such a session until the job is cancelled (#1716).
# Before exiting, print the frozen Shell's threads and abort it with SIGABRT so
# systemd-coredump unwinds every thread's stack into the job log (#1735).
# Other errors only warn, including a refused Eval or a missing GNOME Shell
# service on the bus (this step also runs for KDE suites).
# shellcheck source=/dev/null
source "${SESSION_ENV:-/tmp/session.env}"

dump_frozen_shell_stacks() {
  local -a pids=()
  local p i stacks
  local wait_attempts="${COREDUMP_WAIT_ATTEMPTS:-30}"
  local wait_delay="${COREDUMP_WAIT_DELAY:-${RETRY_DELAY:-2}}"

  mapfile -t pids < <(pgrep -u "${UID}" -x gnome-shell </dev/null 2>/dev/null || true)
  if [[ ${#pids[@]} -eq 0 ]]; then
    echo "No gnome-shell process found for uid ${UID}"
    return 0
  fi

  for p in "${pids[@]}"; do
    [[ -n "${p}" ]] || continue
    echo "== gnome-shell ${p} threads =="
    ps -L -o tid,stat,wchan:32,comm -p "${p}" 2>&1 || true

    sudo -n kill -ABRT "${p}" </dev/null 2>&1 || true

    stacks=""
    if command -v coredumpctl >/dev/null 2>&1; then
      for ((i = 0; i < wait_attempts; i++)); do
        if stacks=$(sudo -n coredumpctl info --no-pager "${p}" </dev/null 2>&1); then
          break
        fi
        if ((i + 1 < wait_attempts)); then
          sleep "${wait_delay}"
        fi
      done
    else
      stacks="coredumpctl not available"
    fi

    echo "== gnome-shell ${p} stacks =="
    if [[ -n "${stacks}" ]]; then
      printf '%s\n' "${stacks}"
    else
      echo "(no coredump recorded for pid ${p})"
    fi
  done
}

answered=false
for i in 1 2 3 4 5; do
  result=$(gdbus call --session --dest org.gnome.Shell \
    --object-path /org/gnome/Shell --method org.gnome.Shell.Eval '1' </dev/null 2>&1)
  echo "Shell.Eval check ${i}: ${result}"
  case "${result}" in
    *'(true,'*) echo 'Shell.Eval confirmed'; exit 0 ;;
    *'Timeout was reached'*) ;;
    *) answered=true ;;
  esac
  sleep "${RETRY_DELAY:-2}"
done

if [[ "${answered}" == false ]]; then
  dump_frozen_shell_stacks </dev/null || true
  echo "::error title=GNOME Shell not responding::All 5 Shell.Eval calls timed out, so the GUI tests were not started. Re-run the failed job; if it repeats, check the image's GNOME Shell."
  exit 1
fi
echo 'WARNING: Shell.Eval not confirmed'

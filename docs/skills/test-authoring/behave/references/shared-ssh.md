---
name: shared-ssh
description: "Shared SSH helpers and where to use them."
metadata:
  type: reference
  audience: agents
  maturity: stable
---
# Shared Ssh

## Shared SSH helpers

`tests/shared/ssh_steps.py` is canonical for:
- `Bluefin VM is booted and reachable over SSH`
- `Run SSH command: "<cmd>"`
- `SSH command return code is "<code>"`
- `SSH command output "is" "<expected>"`
- `SSH command output stripped "is" "<expected>"`
- `SSH command output contains "<text>"`
- `SSH command output does not contain "<text>"`
- `SSH command output is not "<value>"`
- `SSH command output is not "<a>" and not "<b>"`
- `SSH command output is not empty`

For Bluefin desktop-model assertions, keep SSH-only Flatpak checks in the
`common` suite (remote configuration, bundled app IDs, `/usr/share/applications`
scans). GUI Flatpak-management coverage (Bazaar, Flatseal, per-app permissions)
belongs in the `software` suite; [desktop-entry validation rules](desktop-entry-validation.md).

When asserting Bluefin's bundled terminal app over SSH, accept either
`org.gnome.Ptyxis` or `com.raggesilver.BlackBox`. Images may ship either app ID
depending on the terminal packaging generation under test.

Import in suite `environment.py`:
```python
from tests.shared.ssh_steps import *  # noqa: F401,F403
```

## Local vs SSH target selection

`run_ssh()` executes commands directly only when the target is genuinely local:
`vm_ip` is empty (the container lane, where behave runs inside the image and
there is no sshd), or `vm_ip` is `127.0.0.1`/`localhost` **and** the resolved
SSH port is the default `22` while the host has `/usr/bin/bootc`.

A loopback `vm_ip` with a forwarded port is a VM, not the host. The usual
qemu/bcvk layout is `VM_IP=127.0.0.1 SSH_PORT=2222`, so it must go over SSH;
otherwise host-mutating steps (`homectl create`, `homectl remove`, service
restarts) run against the workstation. The port is read from the same
`ssh_config.resolve_ssh_details()` used to build the connection, so it can come
from `context.ssh_port`, behave userdata, or `SSH_PORT`/`VM_PORT`/`TMT_SSH_PORT`.
Do not re-add a loopback test that ignores the port.

## Importing the steps is only half the contract

`run_ssh()` resolves its connection details through
`ssh_config.ssh_argv(context)`, which prefers **`context`** attributes
(`vm_ip`, `ssh_user`, `ssh_key`, `ssh_port`) and only then falls back to behave
userdata, environment variables and runner defaults. A suite that star-imports
`ssh_steps` without populating those attributes no longer raises
`AttributeError` — it silently connects with *default* credentials, which is
worse. Populate them in `before_all`.

To keep that failure mode diagnosable, `ssh_argv()` prints the resolved
destination once per distinct target, together with where each field came from:

```
SSH target: bluefin-test@127.0.0.1:22 key=/home/bluefin-test/.ssh/id_ed25519 (ssh_key=default,ssh_port=default,ssh_user=default,vm_ip=default)
WARNING: no SSH connection details were configured — using built-in runner defaults. ...
```

The warning fires only when *every* field fell back to a built-in default,
i.e. nothing (context, userdata, or environment) configured the run. Use
`ssh_config.resolve_ssh_details_with_sources(context)` when a suite or test
needs to assert the details came from a non-default source.


Resolve them through the shared helper rather than hand-rolling per suite:

```python
from tests.shared.ssh_config import populate_ssh_context

def before_all(context):
    populate_ssh_context(context)
```

Importing the steps registers the step phrases, so `behave --dry-run` passes and
the gap stays invisible until the suite runs against a real VM.

Unit tests cannot catch this either: they stub `tests.shared.ssh_steps` wholesale
(see [unit-test-module-stubs](unit-test-module-stubs.md)), so the real
`run_ssh()` never executes. Assert on the suite's `before_all` instead — verify
it sets the attributes `run_ssh()` requires.

**Never keep a second, env-only SSH path alongside the shared steps.** A
suite-local helper that resolves `VM_IP`/`SSH_KEY` from `os.environ` itself will
keep working while the shared steps in the same suite fail, which masks the
missing wiring and creates two sources of truth. Resolve once, onto `context`,
and have suite-local helpers read the same resolved values.

Never duplicate `_ssh()` or generic step definitions in suite-specific `steps.py`.  
Default `run_ssh()` timeout: **60s** (not 30s — hardware commands are slow).
In `tests/common/features/`, `environment.py` already exports
`XDG_RUNTIME_DIR`, `DBUS_SESSION_BUS_ADDRESS`, and `WAYLAND_DISPLAY` for every
SSH command via `ssh_command_prefix`. Prefer plain `systemctl --user`,
`gsettings`, and `gdbus` commands there instead of manually sourcing
`/tmp/session.env` inside each scenario.

For common-suite systemd health checks, oneshot services finish in `inactive (dead)`
after a successful run — their `ActiveState` is `inactive`, not `active`. Do NOT
assert `ActiveState==active` for units like `dconf-update.service`,
`ublue-system-setup.service`, `ublue-user-setup.service`, or
`bootc-unified-storage.service`. Use `Result` instead:

```gherkin
* Run SSH command: "systemctl show ublue-system-setup.service --property=Result --value"
* SSH command return code is "0"
* SSH command output stripped "is" "success"
```

The `Result` property is `success` when the service exited cleanly, `failed` if it
errored, and `exit-code` / `signal` for specific exit failures. Asserting
`ActiveState==active` on a completed oneshot always returns `inactive` and causes
false failures in QEMU CI even when the service ran correctly.

**Keep `@quarantine`** for services that are masked or disabled in the CI
`KERNEL_ARGS` (e.g. `flatpak-preinstall.service`) — those cannot be unquarantined
until the image-level masking is removed. For UEFI, Secure Boot and kernel arguments see [firmware-gates](firmware-gates.md).

When a scenario is meant to fail on a bad command, never append `; true` (or
similar success-forcing trailers) to the SSH command. That masks the real exit
status and turns `SSH command return code is "0"` into a no-op. Use `2>&1` to
capture diagnostics, but preserve the original command's exit code.

## `ssh_argv()` owns the SSH argv for every suite

`tests/shared/ssh_config.ssh_argv(context, *, connect_timeout=10, quiet=False)` is the
single builder for SSH argv. Two properties of that contract are easy to get wrong:

- **`-p` is always emitted**, including when `SSH_PORT` is unset (it falls back to `22`).
  Do not write a test asserting the port flag is absent.
- **`quiet=True` adds `-o LogLevel=ERROR`, and it is opt-in per call site.** Only pass it
  where the old hand-rolled argv already suppressed the banner (`run_ssh`, `image_cache`,
  the software `_has_bazaar` probe, dx/flatcar/vanilla-gnome). Passing it everywhere hides
  diagnostics that kde-smoke and the screenshot helper rely on.
- **`connect_timeout` is per call site.** The default is 10s; a probe that previously used
  a longer connect window (e.g. the vanilla-gnome Flatpak probe, 20s) must pass
  `connect_timeout=` explicitly rather than relying on the command timeout.

Suites must not hand-roll `ssh` argv. `tests/unit/test_ssh_transport_contract.py`
enforces this for the modules listed in its `MIGRATED_MODULES` set — add new suites there
rather than copying an argv list.

## Quoting

Gherkin does not unescape step text. `Run SSH command: "python3 -c '…glob(\"/x\")…'"`
reaches the VM shell with the backslashes intact. Inside single quotes they stay, so
Python raises `SyntaxError`, which failed the Bazaar YAML scenario on a correct image.
Outside quotes, `\"$f\"` keeps literal quotes, so a `grep` for it never matches. A bare
inner `"` parses fine: the `"{cmd}"` matcher is anchored at the step's end (see
`compass_flatpark.feature`). For multi-line programs, build the command with
`shlex.quote` in a step, as `bazaar_yaml_files_parse` does.

The unit tests report the file and line for escaped double quotes in command
steps. Use bare inner double quotes for shell arguments and for code inside
single quotes. The check allows escaped double quotes inside Bash ANSI-C
strings ($'...'), where Bash interprets the escape.

## systemd-homed test accounts (common suite, Dakota)

`tests/common/features/steps/homed_steps.py` owns throwaway homed accounts.
Start every scenario that creates one with `systemd-homed test user "hm-..."
with password "..." is absent now and removed again when the scenario ends`:
it removes a leftover and registers the removal with `context.add_cleanup`,
so the account goes even when a step fails. Account names must start with
`hm-` and be unique to one feature file.

Never run a homectl verb with a password that may be wrong: homectl then
waits forever for a password agent. Send wrong passwords to homed's D-Bus
method instead, `busctl call org.freedesktop.home1 /org/freedesktop/home1
org.freedesktop.home1.Manager AuthenticateHome ss USER '{"password":["..."]}'`,
which fails at once with "Password for home USER is incorrect or not
sufficient for authentication." Give homectl passwords only through the
module's steps: they send them on standard input to a root shell that reads
them into `PASSWORD`/`NEWPASSWORD`, so no password is ever on a command
line, and they run homectl under `timeout` (exit code 124 means homectl was
left waiting for a password).

## Branching on the image variant in `common`

`common` has no tag for "Utah only", and `@bluefin` runs on both Dakota and
Utah. When the right value differs by image, branch inside the command on
`IMAGE_ID` from `/etc/os-release` and assert the return code:
`. /etc/os-release; case $IMAGE_ID in dakota*) … ;; utah) … ;; *) <old check> ;; esac`.
Dakota writes `IMAGE_ID=dakota` (or `dakota-<flavor>`); Utah writes
`IMAGE_ID=utah` on every flavor. Do not use `ID`: on Utah it is the base
system's. Keep a `*)` arm with the old check, because other images (for
example `bluefin:lts-testing` in `projectbluefin/common`) run this suite too.
A `case` with no matching arm exits 0, so a check that only adds to Dakota and
Utah may leave the `*)` arm out. Keep these commands free of inner double
quotes and backslashes (Quoting above shows what a `\"` does): write
`test $(cmd) = value`, not `[ "$x" = … ]`.

Example: Dakota's wallpaper `picture-uri` is a symlink (`projectbluefin/dakota#2028`),
Utah's the file itself; accept both, then `readlink -f` and `test -s` the target.

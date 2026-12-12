---
name: polkit-password-prompt
description: "How the chairlift suite answers a real polkit password prompt in the GNOME session, and waits for the app Homebrew installs at first login."
metadata:
  type: reference
  audience: agents
  maturity: draft
---
# Answering a polkit password prompt (chairlift suite)

Only the `chairlift` suite answers a real polkit prompt, and only because
`e2e.yml` gives its guest a throwaway password (`SUITE_DIR == chairlift`; see
#1326). Never add a polkit rule to get past a prompt: the scenario would no
longer test the shipped `auth_admin_keep` default.

- `tests/chairlift/polkit_tty_agent.py` runs in the guest with the guest's
  `python3` (standard library only), started over SSH through
  `detached_launch_command()`. It forks `pkttyagent --process <GUI pid>` on a
  private PTY, writes the password from the guest-side file when it sees
  `password:`, and writes `registered` / `answered N` / `stopped` / `error`
  lines to a status file the steps poll. The password never reaches the
  container, a command line or the behave log; the transcript is saved with it
  replaced. This is ChairLift's own technique (its Docker system test).
- Bind the agent to the GUI's pid, not the session: GNOME Shell's own agent
  still owns the session, and a process-bound agent takes precedence for that
  process. If the agent answers no prompt and the action still succeeds,
  something else authorized it; the step fails and says so.
- Prove the action through `CHAIRLIFT_ACTION_JOURNAL` (the one test hook in the
  released binary): `would_run` must be the real `pkexec` argv with
  `suppressed: no`, and `outcome` must be `succeeded`. Then check the system
  state itself over SSH. ChairLift journals the escalation as the absolute
  `/usr/bin/pkexec` path (internal/pkexec), so the step accepts the first
  `would_run` element when its basename is `pkexec` (both the bare and the
  absolute form compare equal through `pkexec_first` in `steps.py`), while a
  wrong helper path still fails.
- Pick an action that changes nothing a later scenario depends on and undo it
  in the same scenario (the Automatic Updates switch flips `uupd.timer`), with
  a `sudo -n` restore in `after_scenario` in case the scenario stops half way.
  `auth_admin_keep` may let the undo through without a second prompt.

The suite also needs the cask that Homebrew installs at first login. It waits
for the launcher with one bounded deadline and fails, never skips, when
Homebrew setup cannot install it. Once `brew-preinstall.service` settles, the
suite records its state, exit status, and journal tail in
`results/chairlift-brew-preinstall.txt`, prints the journal tail to stdout,
and fails on any ending other than `active` with result `success` (failed,
still running when the wait ends, never started, or unit missing — the
missing-unit case reports its own failure message; #1339). A journal that
cannot be read also fails the step after the report is written.

To read a user unit's journal as root, do not use `journalctl --user-unit=`:
it matches the `_UID=` of whoever runs `journalctl`, so under `sudo` it finds
nothing. Match the test user's uid yourself:
`journalctl _SYSTEMD_USER_UNIT=<unit> _UID=<uid> + USER_UNIT=<unit> _UID=<uid>`.

## Showing a Control Center page (chairlift suite)

Show a page only through the window's own `win.navigate-<route>` action
(`tests/chairlift/features/steps/navigation_steps.py`, routes from ChairLift's
`internal/navigation/navigation.go`; Apps is `applications`). On
`dakota:testing` the sidebar rows publish no AT-SPI action, a pointer click on
a row changed nothing, and the keyboard cannot be used because the Control
Center window is never the active window in the test session. A page counts
as shown when its navigation page (a `grouping` named like the page) is
showing and its sidebar row is the one `selected` row. Read states from
dogtail's `Node.state_set`; dogtail 2.x has no `getState()`.

## Turning Docker on and off (chairlift suite)

Control Center's Developer Mode page is a detail, not a sidebar page: the
window publishes no `win.navigate-developer` action, its entry row in Features
has no stable pointer target in this session, and the keyboard path the
app's own tests use (Tab to the row, Return) depends on window activation.
Launch the app with `--dx-mode` instead. It is the released intent for this
route (`internal/navigation.DXModeRoute`), so the scenario still enters the
same page a user enters, without inventing an action the window does not
offer.

The "Docker" switch is the whole flow: `docker-enable` installs the
daemon from verified Homebrew bottles when the image ships none, creates the
`docker` group, adds the invoking account, and starts the units. Since
chairlift#991 the switch is that single action whatever the Developer Mode
state: it must not run `dx-enable` first or turn Developer Mode on. The prompt
pkttyagent answers carries the `docker-enable` banner, and the action journal must
hold no `dx-enable` outcome; the journal is deleted before each launch, so any
`dx-enable` there came from the click.

The app's own process keeps the groups it started with, so it can truthfully
say "Log out and back in to use Docker". The test gets its new login without a
reboot: every `run_ssh()` opens a fresh SSH session, and sshd builds its
supplementary groups from `/etc/group`, which `usermod` has just changed.
Assert `docker` in `id -nG` before running `docker run`. If that group is
missing, the grant failed; if the CLI cannot reach the socket, check the
daemon's units and journal first. Turning Docker off stops and disables the
units but keeps the runtime, its data, and the group, so the next enable is
fast.

Cleanup cannot decide from the units alone. `docker-enable` gets a 30-minute
budget and leaves the units inactive until it is nearly done, so a failed run
can leave a helper still installing whose units come up after `after_scenario`
and make the next attempt skip ("Docker is already running"). Stop the helper
first, as root because the helper is root, and only then read the units and
`sudo -n systemctl disable --now docker.socket docker.service` if a finished
enable had already started them. The helper's kernel process name is cut to 15
characters, `chairlift-helpe`, and the probe has to wait for that name to go:
the app is stopped after this hook, so nothing else can end the install.

## Turning WSL Mode on and off (chairlift suite)

The "WSL Mode" switch on the Developer page (`chairlift_developer_wsl.feature`,
tagged `@wsl_toggle`) uses the built-in `nsl` engine by default. Unlike Docker,
installing and running `nsl` is unprivileged and does not write a WSL outcome to
`CHAIRLIFT_ACTION_JOURNAL` — only privileged helper grants (`dx-enable` when
Developer Mode starts off, and `kvm-enable` when `/dev/kvm` is not R/W or the
user is not yet in the `kvm` group in the account database) are journalled.

- Compute the expected grants from the pre-flip state (`dx-enable` if Developer
  Mode started off; `kvm-enable` if `/dev/kvm` is not R/W or `getent group kvm`
  does not match `id -G -- "$(id -un)"`), assert every expected grant succeeded
  via real `pkexec` (`pkexec_first`) with `pkttyagent` answering a matching
  banner, and do not hang waiting for a journal entry on a `@retry` when both
  grants are already in place.
- Prove startup and shutdown over fresh SSH logins with `nsl list` and
  `nsl run -m ubuntu --cd / true` (`--cd /` avoids host-directory translation
  failures, matching ChairLift's `devtools.nslProbe`). Never treat
  `"Log out and back in"` or `"not ready yet"` as ready.
- In `after_scenario`, stop Control Center before calling `restore_wsl_state`:
  `nsl` runs as an unprivileged child of ChairLift, so stopping the app first
  keeps an in-flight create/start from racing cleanup. Never run `nsl shutdown`;
  stop only the ChairLift-managed machine (`nsl stop <machine>`), and on a
  failed attempt remove it (`nsl remove <machine> --yes`) only when the initial
  probe proved no managed machine existed before the scenario, so `@retry`
  starts clean.
- Never skip on the `"VM readiness timed out"` marker alone: it is also what a
  real failure looks like when the guest never boots. Gate the skip on
  `wsl_host_is_nested_vm()` (`systemd-detect-virt --vm` over SSH says the DUT
  is itself a guest VM — containers print `none` — so nsl's VM is nested and
  slow, the #1599 class);
  on bare metal, or when the probe errors, the timeout fails the scenario
  (projectbluefin/testsuite#1606).
- On a WSL Mode failure, `wsl_evidence()` saves `chairlift_wsl_diagnostics.txt`
  with `/dev/kvm`, leftover `nsl` processes, the `run-p*`/`run-u*` transient user
  journal (where Control Center's stderr lands), `nsl` logs/`doctor`/`list`,
  and the text behind the row's `Details` button. ChairLift shows that text in
  an `AdwAlertDialog` titled `"WSL Mode Details"` (`alert`/`dialog` role under
  the app); activate `Details` with the AT-SPI helpers, read non-button body
  text, close `"Close"` best-effort so `after_scenario`'s screenshot and tree
  dump still see the page, and record a note instead of raising if the dialog
  cannot be opened.

## Installing an app collection (chairlift suite)

`chairlift_apps_page.feature` leaves preview mode for one scenario and
installs the image's smallest collection (`fonts`, 14 casks) the way a person
would. It is tagged `@app_install`, which gets the same GUI sandbox hooks as
`@preview_mode` and `@admin_action`, and stops the password agent afterwards.

- The collection row's suffix button is named `Select All in <Title>`; the
  group header row `Install Selected` holds the `Install` button. Select All
  is one-way and goes insensitive once every selectable entry is checked, so
  press it only while it is sensitive.
- A full selection installs as `brew bundle install --file=<id>.Brewfile`,
  keeping the file's own tap/trust declarations; a partial selection installs
  only the checked entries. Both run `brew` as the test user, so no polkit
  prompt is expected. The agent is started anyway so a prompt that does
  appear is answered for real.
- The `Install` button is insensitive for the whole run and sensitive again
  when ChairLift's worker reports. Wait for that transition, not for a toast
  (toasts last three seconds).
- Verify over SSH against what the guest holds, read the way ChairLift reads
  it: Caskroom receipts for casks and `brew info --installed --json=v2
  --formula` for formulae. Do not use `brew list --cask`: a token two taps
  define makes it refuse (#835). A tap-qualified Brewfile entry installs and
  lists under its bare last path segment.
- A retry runs in the same guest. Treat a collection that is already fully
  installed as done and verify it instead of pressing Install again; a
  partial selection still installs its missing entries.
- When the install does not start, does not finish, or leaves entries
  missing, the step writes the missing entries, both Homebrew lists, the
  network probe and the tail of the newest Homebrew logs to
  `${results_dir}/chairlift-collection-install-<id>.txt` and fails. That file
  is the evidence a Homebrew or GitHub outage is judged from; an outage is
  recorded, never a pass.

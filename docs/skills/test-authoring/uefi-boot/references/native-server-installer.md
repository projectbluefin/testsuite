---
name: native-server-installer
description: "How the server_installer suite drives Bluefin Server's own installer harness, what it does not cover yet, and when a run may be published."
metadata:
  type: reference
  audience: agents
  maturity: draft
---

# Native Bluefin Server installer suite

`tests/server_installer/` (#975) checks the real `systemd-sysinstall` installer
of [`projectbluefin/server`](https://github.com/projectbluefin/server). It is
not the `installer` suite, which checks an installed desktop over SSH.

## Who owns what

There is no external console driver, by decision on `projectbluefin/server#450`.
Server's `scripts/dogfood-installer.sh` owns QEMU, the monitor socket, typing
and screen reading. This suite starts that script once per case, then reads the
logs and framebuffer dumps it keeps. Do not open the monitor from here, copy
QEMU code here, or render a screenshot from console text. A prompt the harness
cannot drive or photograph is a change to make in Server first.

## Run it

It needs a host with KVM, the tools Server's harness needs, a Server checkout at
the commit the images were built from, and a directory with those images. The
diskless cases also need the netboot ESP and the OS image in that directory.

```bash
export SERVER_CHECKOUT=/path/to/server SERVER_ARTIFACTS=/path/to/images
export TESTSUITE_RESULTS_DIR="$PWD/results"   # must not hold an earlier run
mkdir -p "$TESTSUITE_RESULTS_DIR"
PYTHONPATH=. python3 -m behave tests/server_installer/features \
  -f json -o "$TESTSUITE_RESULTS_DIR/results.json" -f pretty
python3 -m tests.server_installer.evidence "$TESTSUITE_RESULTS_DIR"
```

Behave's exit status says whether the covered cases work. The second command
says whether the run may become documentation, and writes
`server-installer-evidence.json`: ordered steps, picture names, provenance,
problems and gaps.

## The inventory

`inventory.json` lists every choice the installer offers and every guide step.
An entry names the case that covers it, or a `gap` saying why nothing does. A
gap keeps the verdict red. Never mark one `@future` or skip it instead.

`reviewed_sources` holds the git blob of each Server file that defines a
question, and of the junction that pins systemd. When one changes, the first
scenario fails. Read the diff, update choices, cases and instructions, and only
then update the blob (`git -C "$SERVER_CHECKOUT" hash-object <path>`).

To close a gap once Server's harness can do it: add or extend a case, assert the
outcome in the feature, and replace `gap` with `case` or `image`. The case's
scenario needs the step that saves its screenshots.

`image` names the harness's `.ppm` file. If a Server commit saves a `.png` of the
same name instead, the suite checks and copies that one.

Server saves `home-server-options` under one name at each of the three optional
service prompts, so the kept picture is the one taken at the last prompt.

## Traps

- The verdict does not use `e2e_summary.is_success`: that accepts skips.
- `*.screen.log` holds the whole screen again at every read, so a count over the
  log means nothing. To count lines, such as a question asked again without a
  message, count inside one snapshot (`a snapshot in the ... log shows`).
- `dist/testsuite-installer/` in the Server checkout holds disk images, raw logs
  and password hashes. Upload the results directory only, never that one.
- The harness runs without `GITHUB_ACTIONS`. With it, a diskless case prints
  its password in an `::add-mask::` line, which would land in the kept log.
- `diskless-declined` has no guest probe for the disks. The harness compares both
  with zeros on the host, so only its exit status says they stayed blank.
- `DOGFOOD_*` from the caller is dropped, except port, memory and timeout, so a
  case is always the one the inventory describes.
- The suite is in `ADVISORY_SUITES`: no desktop image can run it, and as an
  unknown suite it would hold the `v1` tag.
- `tests/unit/test_server_installer.py` uses a stub harness. It proves this
  wiring, not the installer.

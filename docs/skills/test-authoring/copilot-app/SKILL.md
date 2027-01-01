---
name: copilot-app
version: "1.0"
last_updated: "2027-01-01"
id: copilot-app
one_line_purpose: Run and change the dispatch-only GitHub Copilot app test.
entry_point: docs/skills/test-authoring/copilot-app/SKILL.md
category: test-authoring
mcp_compliance_level: partial
status: active
dependencies: []
tags: [copilot, homebrew, appimage, gnome]
description: "The copilot suite: install, open and uninstall a third-party GUI app from a Homebrew cask. Load when changing tests/copilot or testing another cask app."
metadata:
  type: pattern
  audience: agents
  maturity: beta
---
# Third-party cask app test (copilot suite)

## When to Use

- Changing `tests/copilot/`, or testing another GUI app shipped as a cask.

## When NOT to Use

- Control Center (ChairLift), which the image installs itself: see the
  `chairlift` suite.

## Core Process

Run it by hand: **Manual Test Run**, `suites=copilot`, image `dakota:testing`
or `utah:testing`. The run's artifact holds `copilot_versions.txt` and the
screenshots.

- **It gates nothing.** The suite is in `ADVISORY_SUITES`
  (`scripts/vm_validation_plan.py`), so PR and `v1` checks never boot it.
- **Homebrew without editing `e2e.yml`.** CI masks `brew-setup.service` on the
  kernel command line. The suite copies the image's unit to another name and
  starts that, then gives `/home/linuxbrew` to the test user (uid 1001).
- **Menu and windows come from GNOME Shell** (`Shell.AppSystem`,
  `Shell.WindowTracker`), so no AT-SPI support is needed from the app.
- A failure is the result. Do not add skips or retries to hide it.

## Red Flags

- `copilot` listed in a pull request, nightly, release or `v1` workflow.
- A sign-in, account or token in the test.

## Verification

- [ ] `python3 -m pytest tests/unit/test_copilot_steps.py -q` passes.
- [ ] `behave --dry-run tests/copilot/features` passes.

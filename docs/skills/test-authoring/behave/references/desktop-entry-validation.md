---
name: desktop-entry-validation
description: "Validate Common's desktop launchers by name, not a random base-image sample."
metadata:
  type: reference
  audience: agents
  maturity: stable
---
# Desktop Entry Validation

A sample of `/usr/share/applications` says nothing about the entries Common
ships. `find` order changes between image builds, so two runs on one image
digest can validate different files, and one bad base-image file fails the
sample for a reason Common cannot fix: GNOME's `gnome-wifi-panel.desktop` ships a
`Keywords[sr@latin]` translation with an empty keyword
(`projectbluefin/testsuite#1564`).

`tests/common/features/common_desktop_entries.feature` keeps two scenarios:

- The base-image sample sorts before `head -20`, so the checked set is
  deterministic. Its `@quarantine` must cite an open tracker, never a closed
  umbrella issue. Reference that tracker with `Refs #N` in the PR body: a
  closing keyword would close the quarantine cause, and
  `quarantine-followup.yml` would then open a lift issue before the upstream
  fix landed.
- A separate active scenario passes the names from projectbluefin/common's
  `system_files/{shared,bluefin}/usr/share/applications` to
  `desktop-file-validate`, so a broken Common launcher still fails while the
  sample is quarantined. Every entry the booted image should ship must exist;
  Dakota and Utah drop the System Update, Community and Documentation launchers
  (`elements/bluefin/common.bst`, `scripts/configure-services.sh`), so their
  expected set is shorter. Add the file name to the expected list when Common
  adds an entry.

Report errors with the file name (`grep -i '^[^:]*: error:'`), never a bare
count: a red run must say which launcher is broken.

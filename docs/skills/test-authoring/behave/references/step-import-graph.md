---
name: step-import-graph
description: "Which modules a behave step file may import so the guest and PR dry-run can load it."
metadata:
  type: reference
  audience: agents
  maturity: stable
---
# Step Import Graph

A step module must import where both test environments can load it:

- `pr-validate.yml`'s dry-run loads every suite in a bare `fedora:41` container
  that installs only `behave`, `qecore`, `dogtail` and `selenium`.
- `e2e.yml` and `.github/actions/gnome-e2e/action.yml` stage only
  `tests/<suite>`, `tests/shared` and `tests/__init__.py` into the guest —
  **not** `scripts/`.

One unimportable module makes behave report every step it defines as
`undefined`, so a green dry-run on a developer host proves nothing about the
import graph. This is how #1433 failed: `default_apps_steps` imported
`scripts.startup_lane`, whose module-scope `import yaml` is installed in
neither environment.

## Rules

- Keep module-scope imports to the stdlib plus the dry-run packages. Qt/KDE
  steps belong to the KDE runner image, which installs `selenium`,
  `websocket-client`, `lxml` and PyYAML.
- Never import `scripts.*` from a step file or `environment.py`. If a script and
  a step file need the same helper, put it under `tests/shared/` and have the
  script add the repo root to `sys.path` before importing it
  (`tests/shared/startup_evidence.py`, imported by
  `scripts/startup_lane.py`).
- Never import another suite's steps (`tests.common.*` from `tests/security`):
  the guest does not have them. Example: [AppArmor password checks](apparmor-avahi-pam.md).
- Import optional dependencies inside the function that uses them, not at
  module scope (`import yaml` in `tests/software/features/steps/steps.py`).

`tests/unit/test_step_module_imports.py` fails when a behave module imports
`scripts` or `yaml` at module scope.

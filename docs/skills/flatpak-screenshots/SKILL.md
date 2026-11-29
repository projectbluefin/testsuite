---
name: flatpak-screenshots
version: "1.0"
last_updated: "2026-07-20"
id: flatpak-screenshots
one_line_purpose: Request and retrieve Flatpak app screenshots from the e2e workflow.
entry_point: docs/skills/flatpak-screenshots/SKILL.md
category: test-authoring
mcp_compliance_level: partial
status: active
dependencies: []
tags: [flatpak, screenshots, oras]
description: "How to request and retrieve Flatpak app screenshots from the e2e workflow. Load when configuring screenshot_flatpaks or writing release workflows that consume screenshots."
metadata:
  type: pattern
  audience: agents
  maturity: stable
---
# Flatpak Screenshot Gallery

The `e2e.yml` reusable workflow can launch-and-screenshot any Flatpak app that is
installed in the test image. This is useful for **application authors** who want
visual evidence of their app running correctly on Bluefin, or who want a
ready-made desktop screenshot for release notes or changelogs.

## How it works

1. After the behave test suite completes, the workflow SSHes back into the VM.
2. For each requested app, it calls `screenshot_cli.py` inside the runner container
   (same GNOME session, same D-Bus access as the tests).
3. Each app is launched via `flatpak run <app-id>` (or `gtk-launch` for desktop apps),
   held open for a few seconds, then screenshotted via `GNOME Shell.Eval`.
4. PNGs land in the results artifact alongside test screenshots.
5. Each PNG is also pushed to GHCR as an OCI artifact with a stable per-app tag.

## Workflow input

```yaml
uses: projectbluefin/testsuite/.github/workflows/e2e.yml@main
with:
  image: ghcr.io/ublue-os/bluefin:latest
  suites: smoke
  screenshot_flatpaks: "org.gnome.Calculator,io.github.kolunmi.Bazaar,org.mozilla.firefox"
```

`screenshot_flatpaks` is a **comma-separated list of Flatpak app IDs**. Apps that are
not installed in the image are skipped (the step continues with the next app).

## Pulling a screenshot

After a run that requested an app, pull its screenshot with `oras`:

```sh
# One shared tag per app — every later run that requests this app overwrites
# it, whichever image or suite produced it
oras pull ghcr.io/projectbluefin/testsuite/desktop-screenshot:flatpak-org-gnome-calculator-latest
```

There is no per-commit tag for app screenshots. The job summary's per-commit ref
is the desktop screenshot, not any app's. If you need the capture from one
specific run, download that run's `e2e-results-*` artifact — the app's PNG is
included there.

Tag format: `flatpak-<app-id-slug>-latest`
where `<app-id-slug>` is the app ID lowercased with dots/underscores replaced by dashes.

| App ID | Tag |
|--------|-----|
| `org.gnome.Calculator` | `flatpak-org-gnome-calculator-latest` |
| `io.github.kolunmi.Bazaar` | `flatpak-io-github-kolunmi-bazaar-latest` |
| `org.mozilla.firefox` | `flatpak-org-mozilla-firefox-latest` |

## Using in release workflows

```yaml
- name: Pull desktop screenshot
  run: |
    oras pull ghcr.io/projectbluefin/testsuite/desktop-screenshot:flatpak-io-github-kolunmi-bazaar-latest
    mv desktop-screenshot.png bazaar-on-bluefin.png
```

The image registry is public-read; no authentication needed to pull.

## Customising wait time

Set the `SCREENSHOT_APP_WAIT` environment variable (seconds, default `4`) if your
app needs longer to render:

```yaml
# In the workflow that calls e2e.yml, set a repo-level or job-level env var
# (not yet exposed as a workflow input — open an issue if you need this)
```

## How the screenshot is taken

`screenshot_cli.py` uses `tests/shared/screenshot.py` which calls:

```
gdbus call --session \
  --dest org.gnome.Shell \
  --object-path /org/gnome/Shell \
  --method org.gnome.Shell.Eval \
  "Shell.Screenshot API JS snippet"
```

This is the same mechanism used by the behave suites for failure screenshots, so
the image quality and crop are identical.

## Job summary

The workflow job summary shows a **Flatpak Screenshot Gallery** table listing each
app and its `oras pull` command after a run that included `screenshot_flatpaks`.

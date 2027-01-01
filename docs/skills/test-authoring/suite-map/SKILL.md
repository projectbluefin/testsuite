---
name: suite-map
version: "1.0"
last_updated: "2026-11-14"
id: suite-map
one_line_purpose: Read the authoritative coverage matrix and @future gap list.
entry_point: docs/skills/test-authoring/suite-map/SKILL.md
category: test-authoring
mcp_compliance_level: partial
status: active
dependencies: []
tags: [coverage, suites, matrix]
description: "Authoritative coverage matrix and @future gap list. Load during planning, coverage reviews, or when adding a new suite."
metadata:
  type: pattern
  audience: agents
  maturity: stable
---
# Suite Map and Coverage

Load when: deciding which suite to add a test to, checking existing coverage, or reviewing @future gaps.

## When to Use

- Choosing the correct suite for new coverage
- Determining which image variants run a suite
- Refreshing the scenario counts in their own PR
- Verifying variant-specific tag semantics such as `@bluefin` and `@dakota_only`

## When NOT to Use

- GNOME AT-SPI implementation details → use `gnome.md`
- Behave step-authoring patterns or collision avoidance → use `behave.md`
- CI workflow internals or reusable action behavior → use `e2e-workflow.md`

## Core Process

1. Identify the suite affected by the change.
2. Confirm the suite/image matrix before adding variant-specific coverage.
3. Verify the correct scenario tags for that image family.
4. Leave the coverage snapshot below alone, even when scenario totals change.
5. Leave the recount line in `docs/qa-review.md` alone too; both are refreshed in their own PR.

## Common Rationalizations

| Rationalization | Reality |
|---|---|
| "I will regenerate the counts while I am here." | That puts your PR on the one block every scenario PR would conflict on. The counts are refreshed in their own PR. |
| "The tag name is obvious." | Variant gating is implemented in suite hooks; confirm the actual tag semantics before writing image-specific scenarios. |
| "Another skill file already mentions this suite." | This file is the source for suite-to-image mapping and coverage totals. |

## Red Flags

- A scenario PR that edits the coverage snapshot or the `docs/qa-review.md` recount line
- A variant-specific scenario was added without checking whether the image actually runs that suite
- A new tag was used without documenting its meaning here
- After a refresh PR, `suite-map.md` and `docs/qa-review.md` disagree on counts

## Verification

- [ ] Suite/image matrix still matches the intended coverage
- [ ] Variant tag semantics match the actual suite hook behavior
- [ ] A scenario PR leaves the coverage snapshot and the `docs/qa-review.md` recount line unchanged
- [ ] Notes describe timeless operating rules, not session history

> The coverage snapshot here and the recount line in `docs/qa-review.md` are refreshed together, in their own PR. Scenario PRs change neither. Gap status is still updated in both files by the PR that changes it.

## Variant matrix

Which suites run on which image. Any bootc/ostree GNOME image can run via the GitHub Action.

| Suite | `bluefin` | `bluefin-gdx` | `bluefin-nvidia-open` | `dakota` | `bazzite` | `gnomeos` | `flatcar` | Notes |
|---|:---:|:---:|:---:|:---:|:---:|:---:|:---:|---|
| `smoke` | ✅ | ✅ | ✅ | ✅ | — | — | — | Core GNOME smoke; automatically sharded into `smoke-a` + `smoke-b` parallel jobs |
| `gnomeos-canary` | — | — | — | — | — | ✅ | — | Dispatch-only native GNOME OS input/AT-SPI baseline; no candidate extensions |
| `vanilla-gnome` | — | — | — | — | — | ✅ | — | Upstream GNOME baseline; `quay.io/gnome_infrastructure/gnome-build-meta:gnomeos-latest` |
| `bazzite` | — | — | — | — | ✅ | — | — | Bazzite extensions + shell behaviour |
| `developer` | ✅ | ✅ | — | ✅ | — | — | — | Dakota checks Podman, Distrobox and the Homebrew setup files over SSH. Ptyxis and Podman Desktop require their respective apps. |
| `software` | — | — | — | ✅ | — | ✅ | — | Bazaar GUI launch/view/typed search/quit, config YAML parse, Flathub remote, permissions DB, Bazaar CLI presence/info/remote, Flatpak per-app permission management, and the FlatPark/Compass lifecycle (x86_64) active; upstream GNOME Software scenarios are `@future` (#847) |
| `common` | ✅ | ✅ | ✅ | ✅ | — | — | — | Flatpak model/state, XDG portals, container runtime, polkit, shell env/sourcing, system scripts, ujust recipes, GSettings/dconf, immutable OS integrity |
| `lifecycle` | ✅ | — | ✅ | ✅ | — | — | — | SSH checks for bootc status, upgrade and rollback. Dakota also checks composefs, an optional image switch and homed migration. |
| `installer` | ✅ | — | — | ✅ | — | — | — | Post-boot assertions for installer-driven installs (UEFI, Flatpak exclusion, LUKS cmdline); SSH-mode; dispatch-only |
| `server_installer` | — | — | — | — | — | — | — | Native Bluefin Server installer (`systemd-sysinstall` + `systemd-repart`) in QEMU, driven by the harness in `projectbluefin/server`; runs on a KVM host with `SERVER_CHECKOUT` and `SERVER_ARTIFACTS` set, not against a booted image, and is not an `e2e.yml` suite; `tests/server_installer/inventory.json` maps scenarios to installer choices and lists the uncovered ones |
| `security` | ✅ | — | ✅ | — | — | — | — | cosign + SELinux; SSH-mode |
| `hardware` | ✅ | — | — | — | — | — | — | udev rules syntax validation + emulated peripherals; SSH-mode |
| `dx` | — | ✅ | — | — | — | — | — | DX-only tools (VS Code, distrobox, Jupyter) |
| `nvidia` | — | — | ✅ | — | — | — | — | GPU driver validation; NVIDIA variant only |
| `flatcar` | — | — | — | — | — | — | ✅ | Flatcar OS boot and lifecycle |
| `kde-smoke` | — | — | — | — | — | — | — | KDE Plasma harness proof-of-concept; Aurora-only, all scenarios `@informational` |
| `chairlift` | — | — | — | ✅ | — | — | — | Control Center (ChairLift) on a freshly booted image: pages, preview actions, the setup flow and its completion, turning Docker on, running a container, and turning it off again, and one app collection (`fonts`) installed for real from the Apps page (#1455); advisory: gates nothing, runs daily on `dakota:testing` and `utah:testing` (`chairlift-scheduled.yml`), and `e2e.yml` prepares its guest alone (#1326) |
| `copilot` | — | — | — | ✅ | — | — | — | Third-party GitHub Copilot app: its Homebrew cask installs, opens from the app menu and uninstalls; advisory: gates nothing, run by hand on `dakota:testing` and `utah:testing` with `suites=copilot` (#1834) |

**GitHub Action consumers**:
```yaml
uses: projectbluefin/testsuite/.github/workflows/e2e.yml@v1
with:
  image: <your-bootc-image>
  suites: smoke,common   # smoke and common each auto-shard into two parallel jobs
```
Passing `suites: smoke` expands to `smoke-a` + `smoke-b`, and `suites: common` expands to `common-a` + `common-b`. Both cut wall time by ~50%. New `.feature` files in these suites are picked up automatically.

The PR VM check selects both suites on `dakota:testing` when their tests change. A full skip fails either job. CI supplies Bazaar from Flathub, so its CLI checks verify the installed app and its origin, not first-boot installation.

GitHub Action suites (`smoke`, `vanilla-gnome`, `bazzite`, `developer`, `dx`, `software`, `common`, `lifecycle`, `installer`, `chairlift`) run on `ubuntu-latest`.
`chairlift` is advisory: no gate boots it and a change to it never holds `v1` (`ADVISORY_SUITES` in `scripts/vm_validation_plan.py`). Consumers should not gate on it.
`copilot` is advisory too, and no schedule runs it: start it from Manual Test Run.
`security` and `hardware` (SSH-mode) can be started by hand through Manual Test Run (`manual.yml`), which calls `e2e.yml`; the `gnome-e2e` composite action (`.github/actions/gnome-e2e`) supports only GUI suites. No PR or `v1` gate boots them: they are temporarily advisory (#1833) until #1811 (`hardware`) and #1760 (`security`).

Any bootc/ostree GNOME image can plug in `smoke` and `common` as a portable health gate — no Bluefin-specific knowledge required. See `README.md` → "For other bootc image maintainers" for minimum image requirements.

## PR gate model

- All consumer repos should gate on the `smoke` suite only.
- Nightly CI is gone; PR gates are now the only CI signal for promotion decisions.
- The one scheduled `e2e.yml` run is the advisory `chairlift` suite (`chairlift-scheduled.yml`, daily on `dakota:testing` and `utah:testing`, one job each). It says nothing about promotion; a failure on either image opens one alert issue.
- `e2e.yml` now caches OCI layers by image digest to speed repeated runs.
- For workflow internals, cache behavior, and troubleshooting, see [`docs/skills/ci-ops/e2e-workflow/SKILL.md`](../../ci-ops/e2e-workflow/SKILL.md).


### Run Dakota lifecycle checks

In [Manual Test Run](https://github.com/projectbluefin/testsuite/actions/workflows/manual.yml), set `suites` to `lifecycle` and leave `chunked_enabled` false. Use full image references under `ghcr.io/projectbluefin/`.

| Check | `image` | `target_image` | `migration_target` |
|---|---|---|---|
| Upgrade and roll back | `dakota:stable` | `dakota:testing` | Empty |
| Switch and return | `dakota:testing` | Empty | `dakota:stable` |

For an upgrade, start on an older build. The suite checks that bootc stages the target, boots it after a reboot and restores the previous deployment on rollback. If both tags point to the same build, bootc reports no changes and the upgrade checks fail.

For `@switch`, supply a distinct alternate image that is absent from the VM's deployments. The suite reboots into it and verifies the original image digest after rollback. A targeted upgrade skips both switching and homed migration so neither can introduce a third image.

Dakota checks `bootc status --format=json` and the composefs deployment. The suite skips `@ostree_only` checks on composefs, including pinning and `ostree admin status`. The two automatic rollback checks that require greenboot remain `@pending`.

For cross-repository runs, use [bootc Upgrade and Rollback Test](https://github.com/projectbluefin/actions/actions/workflows/upgrade-test.yml) in `projectbluefin/actions`.

**Registry split:** `bluefin`, `bluefin-nvidia-open`, `dakota` → `ghcr.io/projectbluefin`. `bluefin-gdx`, `bazzite-gnome` → `ghcr.io/ublue-os`.

**Tag notes:**
- `bluefin`: `testing` (pre-release) + `stable` + `lts-testing` + `lts`
- `bluefin-gdx`: `stream10` = lts equivalent; `stream10-testing` = pre-release
- `bluefin-nvidia-open` / `bazzite-gnome`: `testing` + `stable`
- `dakota`: `stable`, `testing` and `latest`

**Why these assignments:**
- `bluefin` does not ship GNOME Software (it ships Bazaar — `io.github.kolunmi.Bazaar`, a Flatpak software center) → the GNOME Software scenarios are tagged `@future` (#847); Bazaar GUI coverage is active in `bazaar_ui.feature` and `bazaar_navigation.feature`, Bazaar CLI presence/info/remote coverage in `bazaar.feature`, and Bazaar config integrity coverage in `bazaar_config.feature`
- `bazzite` is not vanilla GNOME → only the bazzite suite runs against it (no vanilla-gnome)
- `bluefin-nvidia-open` is used because nvidia-open is built daily; nvidia services (`nvidia-persistenced`, `ublue-nvctk-cdi`) are in `IGNORED_FAILED_UNITS_IN_VM` — they always fail in QEMU without a physical GPU

## Scenario tags

| Tag | Meaning |
|---|---|
| `@smoke_suite` | Runs as part of the standard smoke suite |
| `@bluefin` | Scenario runs on Bluefin-family image names (`bluefin`, `bazzite`, `utah`, `common`); common also runs shared contract scenarios on Dakota, while smoke and common read `BASE_IMAGE` before `IMAGE`, so composed runs keep their family |
| `@dakota_only` | Scenario runs only when the image name contains `dakota`; smoke, common, developer, chairlift, security and hardware read `BASE_IMAGE` before `IMAGE`. Only the image **name** is matched, so the `projectbluefin` org name cannot false-positive. In chairlift it marks controls Control Center offers only where the image has a counterpart to switch to (the stable/testing switch, Game Mode); Utah publishes neither, and an unknown image runs the scenario rather than hide it. Hardware and dx skip missing native-only CLI tools only on modular Dakota builds (`/usr/lib/dakota-catalog`, `/usr/libexec/dakota-catalog`, or merged extensions under `/usr/lib/extension-release.d/extension-release.*`). AppArmor checks for Incus and LXC: [apparmor-incus](../behave/references/apparmor-incus.md) |
| `@dakota_family` | Smoke scenario runs only on Dakota-family image names (`dakota`, `utah`): images that follow Dakota's desktop defaults, such as its default-enabled extension set. Keep Dakota-specific UUIDs or content under `@dakota_only`; content Utah ships too, such as bling's `syncthing-toggle@projectbluefin.io` and its `start-stop-only` default, belongs under `@dakota_family` |
| `@bluefin_classic` | Scenario asserts Bluefin-classic defaults or content and skips on Dakota-family images in smoke (Dakota and Utah) but only on Dakota in common, which does not skip on Utah. Utah is in both families, so a plain `@bluefin` scenario still runs there |
| `@dx_only` | DX variant only |
| `@developer_suite` | Developer suite identifier. On Dakota, `@dakota_only @plain_ssh` checks run without the GUI sandbox hooks. |
| `@nvidia_only` | NVIDIA variant only |
| `@flatcar_suite` | Flatcar OS only |
| `@hardware_emulation` | Requires full-hw VM spec (TPM, audio, watchdog) |
| `@vm_only` | Scenario drives the device under test over SSH (or asserts VM-only boot state); the smoke `environment.py` skips it in container lanes, detected via `/run/.containerenv` plus `/usr/bin/bootc` (`tests/shared/runtime_env.py`) |
| `@quarantine` | Known-broken regression coverage, skipped while its cause is fixed. Needs a `# quarantine: projectbluefin/<repo>#<N> <reason>` citation directly above its tags (see [Quarantine citations](#quarantine-citations)); expires after 30 days (PR validation fails at 60 during the grace rollout) |
| `@pending` | Placeholder coverage gap; intentionally skipped until a valid harness exists |
| `@future` | Not yet implemented or blocked on infra |
| `@homed_migration` | systemd-homed migration scenarios; dakota lifecycle; SSH-mode; skip-safe when homed absent |
| `@regression` | Anchors a known incident regression guard; must remain active indefinitely |
| `@kde_smoke` | KDE Plasma smoke-suite identifier; used by `e2e.yml` suite registration (#645) |
| `@informational` | Bake-period tier; scenario runs and reports results but does not gate promotion until promoted to `@critical` |
| `@requires_rpm_ostree` | Common scenario needs `rpm-ostree` on the device under test. It skips only on Dakota (not RPM-based) and Utah (bootc-only by design, utah#1329) when the binary is absent; on every other image a missing `rpm-ostree` is a defect and the scenario runs and fails |
| `@chairlift_suite` | Feature tag of the `chairlift` suite (Control Center on a freshly booted image, #1326) |
| `@docker_toggle` | Chairlift scenario that leaves preview mode and turns Docker on and off through the real password prompt. It is a GUI tag (sandbox hooks, password-agent cleanup), stops an in-flight `docker-enable` and restores Docker to off in `after_scenario`; the new `docker` group reaches a fresh SSH login without a reboot (#1454) |
| `@wsl_toggle` | Chairlift scenario that leaves preview mode and turns WSL Mode (`nsl` engine) on and off from the Developer page. It is a GUI tag (sandbox hooks, password-agent cleanup), asserts any privileged `dx-enable`/`kvm-enable` journal grant, proves startup via `nsl list` and `nsl run -m ubuntu --cd / true`, and stops (and on failure removes) only the ChairLift-managed machine in `after_scenario` (#1525) |
| `@app_install` | Chairlift scenario leaves preview mode and installs one app collection in the live window; gets the GUI sandbox hooks and stops the password agent afterwards (the `fonts` collection, #1455) |
| `@requires_cached_image` | Scenario needs the OCI image named in its own steps to be pre-pulled on the DUT; `tests/shared/image_cache.py` probes `podman image exists` from `before_scenario` and skips while it is absent. A **runtime capability gate** like `@requires_brew`, not a non-runnable tag — never pair it with `@pending`/`@future`, which mask it (#501) |
| `@first_run` | Chairlift scenario drives Control Center's setup with `--first-run`, which ChairLift opens only when asked, and without `--dry-run`, so finishing it is recorded. It gets the GUI sandbox hooks; no other chairlift scenario requests the setup (#1456) |
| `@server_installer` | Feature tag of the `server_installer` suite (native Bluefin Server installer run in QEMU on a KVM host; no SSH, qecore or AT-SPI) |

## Quarantine citations

Every `@quarantine` tag names its cause on a comment line directly above the tags,
in this exact form:

```gherkin
  # quarantine: projectbluefin/dakota#1875 power-status-color missing from dakota:testing
  @extensions @quarantine
  Scenario: Power status color extension is enabled
```

| Rule | Why |
|---|---|
| `projectbluefin/<repo>#<number>`, nothing else (no URL, no bare `#N`) | `scripts/quarantine_followup.py` asks GitHub whether that issue or PR is closed |
| Cite the cause, not a testsuite tracking issue, when the cause lives elsewhere | The follow-up fires when the cited item closes; a tracker can stay open after the fix ships |
| A one-line reason after the reference | Readers see why without opening the issue |
| The citation sits in the comment/tag lines that end at the keyword, with no blank line | It must be unambiguous which tag it belongs to |
| Exactly one citation per `@quarantine` | One cause, one follow-up |
| A feature-level `@quarantine` (above `Feature:`) covers every scenario in the file; a scenario with its own `@quarantine` needs its own citation | Both levels are checked |
| Delete the citation when you lift the tag | A citation with no `@quarantine` under it fails the check |

The `Quarantine age` job in `pr-validate.yml` runs `python3 scripts/quarantine_citations.py`,
which fails on a missing, malformed, duplicated or stray citation. Old free-text comments
(`# Quarantined: ...`, `# Tracking: ...`) do not count.

`.github/workflows/quarantine-followup.yml` runs daily. When a citation closes, it opens
one testsuite issue per citation saying which tags to remove (labels `kind/cleanup`,
`triage/accepted`, so the hive can pick it up). When a citation is still open and a
quarantine is within 7 days of the age limit, it opens a `needs-human` issue instead.
Both carry a `<!-- quarantine-followup: <kind> <citation> -->` marker; later runs update
that issue rather than file another, and close it when it no longer applies. Details:
[`quarantine-age`](../quarantine-age/SKILL.md#follow-up-issues).

## Coverage snapshot

> The numbers in this block are **generated** by `scripts/update_coverage_snapshot.py`
> from the `.feature` files. **Do not hand-edit the counts** — run the script.
> Only the per-suite Notes prose is hand-maintained (in the script's `SUITE_NOTES`).
> Scenario PRs leave this block alone; it is refreshed in its own PR. CI
> (`Coverage snapshot fresh` check) fails a PR that changes the block to anything
> other than what the script writes.

<!-- coverage-snapshot:start -->

670 scenarios across 102 feature files: 562 active, 0 quarantined, 108 `@future`/`@pending`/`@hardware_blocked`

| Suite | Scenarios | Active | Quarantined | Pending/Future | Notes |
|---|---|---|---|---|---|
| bazzite | 20 | 9 | 0 | 11 | Extension presence + shell behaviour; 11 'is enabled' scenarios `@pending` on an upstream image regression — all extensions report state=6/ERROR in bazzite-gnome:testing/stable since 2026-06-05 (#408); 'is installed' scenarios remain active |
| chairlift | 32 | 32 | 0 | 0 | Advisory, gates nothing; runs daily on `dakota:testing` and `utah:testing` (`chairlift-scheduled.yml`). Control Center (ChairLift) as the image ships it: Homebrew install at first login, preview-mode window, one admin action (Automatic Updates) through the real polkit password prompt, turning Docker on and running a container before turning it off from the Developer page, one app collection (`fonts`) installed for real from the Apps page (#1455), and the first-login `brew-preinstall.service` settling with result `success` (any bad end or missing unit fails the scenario with its journal tail; #1339) |
| common | 174 | 156 | 0 | 18 | Signing assertions `@future` pending the ublue-os→projectbluefin policy migration; flatpak model/state and dconf defaults `@pending` on CI infra (#838); Flatpak model + state; XDG portal health + integration; container runtime (podman); polkit rules; shell env + sourcing; system scripts; ujust recipes; GSettings/dconf defaults; immutable OS integrity; desktop entries; signing assertions; Dakota `ujust --choose` regression guard active (`@dakota_only`); `ujust report` is `@pending` on #706 until a Dakota lab run validates the mocked submit flow |
| developer | 19 | 7 | 0 | 12 | 6 brew + 6 ptyxis now `@pending`: `brew-setup.service` masked in CI (#487) and the ptyxis AT-SPI restart issue (#368) |
| dx | 18 | 13 | 0 | 5 | distrobox create/install/export are active behind the `@requires_cached_image` runtime gate — they skip until `fedora-toolbox:latest` is pre-pulled on the VM (#501 / projectbluefin/lab#621) and activate without a feature-file edit; distrobox enter, JupyterLab, brew, mise remain `@pending` on infra gaps |
| extensions | 31 | 31 | 0 | 0 | Four Hive extension lifecycle/rendering profiles (just-perfection, sjc-gold, shade-inactive-windows, stock-market); guest-only Behave in a disposable GNOME OS session; the GNOME OS guest lane (#908), exact-package staging (`.github/workflows/extension-validation.yml`) and the strict result gate (`scripts/extension_validation.py`) are live, but only Just Perfection has a green run so far; the network widgets (SJC Gold, Stock Market) have deterministic HTTPS price fixtures (#1495) and fixture-driven scenarios (#1497) and are offered as workflow profiles (#1498), but have no green run yet |
| flatcar | 13 | 12 | 0 | 1 | boot (7 active) + lifecycle (5 active); 1 `@future` (boot from installed target disk — needs KubeVirt boot-order support in `projectbluefin/lab`) |
| gnomeos-canary | 1 | 1 | 0 | 0 | Dispatch-only native GNOME OS input/AT-SPI baseline; no candidate extensions; strict result + process gate |
| hardware | 13 | 13 | 0 | 0 | udev rules syntax validation (ZSA, Apple SuperDrive, Framework 16, AMD s2idle, Wooting, VIIA); emulated peripherals driven by shared SSH steps |
| installer | 3 | 3 | 0 | 0 | post-boot assertions for installer-driven installs (UEFI, Flatpak exclusion, LUKS cmdline) |
| kde-smoke | 13 | 13 | 0 | 0 | Plasma session, D-Bus services, AT-SPI tree, KWin output, one KCM, Dolphin, Konsole, Kickoff; all `@informational` |
| lifecycle | 24 | 22 | 0 | 2 | bootc upgrade / rollback / migration; switch is `@future` (needs a valid alternate image ref; pin activated with settled-deployment barrier) |
| nvidia | 12 | 0 | 0 | 12 | `@future` / `@hardware_blocked` until GPU passthrough exists in the lab |
| security | 7 | 7 | 0 | 0 | cosign verify: projectbluefin (bluefin, lts, dakota) + ublue-os (latest, LTS, DX, nvidia, GTS, DX-nvidia, negative) |
| smoke | 240 | 201 | 0 | 39 | 39 `@pending` flatpak-permission audits blocked on CI never seeding system Flatpaks; MIME handler coverage (Firefox/Papers/Loupe/Text Editor/video); GNOME accessibility (AT-SPI daemon, high-contrast toggle, a11y panel); display fractional/integer scaling via Mutter DisplayConfig; Bluefin desktop identity (Wayland, hardware accel, Dash to Dock); GNOME regression guards in gnome_regression.feature; Dakota/Utah sudo-rs privilege and PAM checks |
| software | 35 | 27 | 0 | 8 | Bazaar GUI (`@bazaar_ui`: launch, view content per tab, typed search with a visible result, Ctrl+Q quit) + CLI presence/info/remote + config YAML parse (non-empty mappings; empty dir fails) active on images that carry Bazaar; CLI (Flathub remote + permissions DB) active on all images; Flatpak per-app permission management active on all images; FlatPark remote + Compass (`org.tunaos.compass`) system install/permission/export/uninstall lifecycle active (x86_64 only) and the shipped `compass@tunaos.org` default gated on the image enabling it (#1073); upstream GNOME Software scenarios are `@future` (#847) |
| vanilla-gnome | 15 | 15 | 0 | 0 | Baseline GNOME Shell parity check; runs on any GNOME image; org.gnome.desktop.a11y.interface reduced-motion + keyboard-focus-visible-timeout gsettings round-trips (@requires_gnome_51, skip on GNOME <= 50 via runtime Shell version probe) |

<!-- coverage-snapshot:end -->

### How the snapshot is derived

A mechanical recount of `tests/*/features/**/*.feature`. A scenario counts once, in
tag precedence order: `@quarantine` > `@hardware_blocked` > `@future` > `@pending` > active.

> **Quarantine backlog is now zero.** Every scenario that was quarantined for an
> infrastructure or unshipped-feature blocker was reclassified to `@pending`/`@future` with a
> named blocker, and the one regression guard whose upstream bug is fixed was re-activated.
> `@quarantine` is reserved for genuinely flaky regression coverage under active repair —
> if you reach for it, you are committing to fixing the scenario inside 30 days.


> **Non-runnable tags are enforced in two independent layers.** A tag is only truly
> non-runnable if BOTH are updated — miss one and the scenario still executes:
>
> | Layer | File | What it does |
> |---|---|---|
> | CI tag filter | `.github/workflows/e2e.yml` (`BEHAVE_TAG_ARGS`) and `NON_RUNNABLE_TAGS` in `tests/shared/behave_retry.py` | Never selects the scenario. Each tag needs its OWN `--tags ~@tag`; behave ANDs separate `--tags` flags but ORs comma-joined tags in one flag. |
> | Runtime skip | `_SKIP_TAGS` in `tests/shared/quarantine.py` | Skips it from `before_scenario`, and decides which reason is reported. Order here must match the precedence above. |
>
> `@future` and `@pending` are enforced **only** at the runtime layer; `@quarantine` and
> `@hardware_blocked` are enforced at both. When adding a new non-runnable tag, update
> `_SKIP_TAGS`, `_SKIP_REASONS`, `NON_RUNNABLE_TAGS`, `BEHAVE_TAG_ARGS`, and add a
> regression test to `tests/unit/test_quarantine.py` and
> `tests/unit/test_behave_retry_helpers.py`.
>
> A tag that is only ever applied alongside another non-runnable tag is **masked**: it looks
> enforced but is not. `@hardware_blocked` was masked by `@future` on
> `tests/nvidia/features/gpu.feature` and went unenforced. Assert each tag independently.

## Known coverage gaps

| Area | Priority | Notes |
|---|---|---|
| Bazaar / Flatpak management GUI | High | Bazaar launch, per-tab view content, typed search and quit are active on images that carry Bazaar; install/remove through the UI, IDE install hooks, blocklist effect and curated banner rendering are uncovered |
| Flatpak permission management | Low | Per-app permission management is active in software suite; system-wide install audits (×39) remain `@pending` in smoke suite pending CI Flatpak seeding (`flatpak-preinstall.service` masked in `e2e.yml`) |
| Launch of Flatpak-delivered image apps | Low | Dakota moved Papers, Baobab and Sushi to Flathub preinstalls (projectbluefin/dakota#1914). `default_apps.feature` launches Papers and Disk Usage Analyzer as the harness-installed Flatpak only after the image's own defaults (`preinstall.d` or `system-flatpaks.Brewfile`) name the app; Sushi has no launch scenario, and the system-wide Flatpak audits cover presence once CI seeds Flatpaks. |
| OOBE / first-boot | Low | True GDM → GIS flow is not covered; qecore assumes autologin. The [design spike](../../../archive/spikes/oobe-first-boot.md) recommends a bounded mock-mode accessibility probe and defers a fresh-disk QEMU input lane pending maintainer approval. |
| `ujust toggle-devmode` group mutation | Medium | Non-interactive contract now exists: `bctl devmode --enable/--disable` (bluefinctl), which `toggle-devmode` execs to when `bctl` is present. Presence + idempotent state-check are covered in `common_devmode.feature`, gated `@requires_bctl` because bluefinctl is a Homebrew preinstall and `brew-setup.service` is masked in QEMU CI (#487). The actual group-mutating branch calls `pkexec usermod`, which requires an authentication agent bound to a real login session — unavailable over plain SSH. Scenario stays `@pending @wip`. Next step: a CI/lab-side non-interactive polkit or session-agent contract for `pkexec`; tracked in `projectbluefin/testsuite#500`. |
| uupd conditional suppression | Medium | Battery and metered-network checks are not covered: uupd reads UPower and NetworkManager system-bus properties, while testsuite has no supported isolated state-injection contract. Do not use `/sys/class/power_supply` or GNOME proxy settings as substitutes. Next step: add a lab/image-owned simulation hook, then cover the upstream `/etc/uupd/config.json` contract. |

Fast-lane service masks are classified in `startup_service_inventory.yaml`
(see the [startup-service inventory](../../ci-ops/e2e-workflow/references/startup-service-inventory.md)).
A `startup_contract` unit masked there is not qualified by a green fast-lane run.

### Skipped-coverage breakdown

Why the `@pending`/`@future` scenarios above cannot run today.

| Scenario | Suite | Tag | Blocked by |
|---|---|---|---|
| flatpak_permissions system-wide installs (×39) | smoke | `@pending` | `flatpak-preinstall.service` masked in `e2e.yml` and `/var/lib/flatpak` never seeded |
| common flatpak model/state (×4) | common | `@pending` | flatpak-preinstall.service masked in CI; /var not preserved from OCI build |
| common dconf (×4) | common | `@pending` | gsettings/dconf schema defaults; Ptyxis palette is user-session state |
| common immutable (×2) | common | `@pending` | Awaiting a lab boot of a current image (#838). Earlier failures were likely the non-root SSH user running `bootc status` without `sudo`, hidden by `2>/dev/null`; commands now match the lifecycle suite's `sudo bootc status --format=json` |
| common ujust changelogs (×1) | common | `@pending` | glow not available (brew-setup.service masked in CI, #487) |
| common scripts ublue-update timer (×1) | common | `@pending` | ublue-update.timer not enabled in CI images |
| common services flatpak (×2) | common | `@pending` | flatpak-preinstall.service masked; /var/lib/flatpak not seeded |
| Screenshot portal PNG (×1) | common | `@pending` | portal backend emits no usable Request::Response headlessly |

### Reclassified in #679 (formerly `@quarantine`)

Quarantine is for flaky regression coverage that will be repaired soon. All 90 quarantined
scenarios were blocked on infrastructure or unshipped features rather than flakiness, so 89
were converted to `@pending`/`@future` with a named blocker and 1 (the composefs capability
regression guard) was re-activated because its upstream bug — projectbluefin/dakota#841 — is
closed. The highest-signal conversions are listed below; the rest appear in the
skipped-coverage table above.

| Scenario | Suite | New tag | Blocked by |
|---|---|---|---|
| brew (×6) | developer | `@pending` | `brew-setup.service` masked in `e2e.yml` (#487) |
| bctl (×4) | developer | `@pending` | `brew-setup.service` masked in `e2e.yml`, so bctl (installed via Homebrew) is never provisioned in CI; dedicated CI job to unmask it is design-gated (#487) |
| ptyxis: `@brew` (×1) | developer | `@pending` | brew must be initialized first (#487) |
| ptyxis: `@input`, `@podman`, `@regression`, `@new_tab`, `@close` (×5) | developer | `@pending` | AT-SPI restart issue in CI (#368) — ptyxis reopens between scenarios but the new process isn't reliably accessible |
| distrobox enter (×1) | dx | `@pending` | pulls `fedora:latest`; no pre-pull in CI, times out |
| distrobox create/install/export (×3) | dx | `@requires_cached_image` | Active, gated at runtime, **not** `@pending`. `tests/shared/image_cache.py` probes `podman image exists` for the image each scenario names and skips while `fedora-toolbox:latest` is absent from the VM's podman store. Self-activating once the lab-side OCI image pre-pull lands (#501, tracked in projectbluefin/lab#621) — no feature-file edit needed |
| JupyterLab (×1) | dx | `@pending` | not preinstalled in DX image |
| brew + mise (×3) | dx | `@pending` | `brew-setup.service` masked (#487) — mise uses brew-installed shims |
| ujust report confirm validation (×1) | smoke | `@pending` | `just` template change not in the booted image; awaiting rebuild |
| GNOME Software navigation/regression/close (×6) | software | `@future` | Bluefin ships Bazaar, not GNOME Software (#847) |
| flatpak install/uninstall round-trip (×1) | software | `@future` | gnomeos/GNOME 51 startup path unverified (#847); also slow network I/O |
| common signing (×2) | common | `@future` | signing policy not yet enforced upstream; mid-migration ublue-os → projectbluefin |

## @future inventory

Find remaining stubs:
```bash
just list-stubs
# or
grep -r "@future" tests/*/features/*.feature
```

Activate a `@future` scenario when all three conditions are met:
1. VM spec supports the required hardware/feature
2. Step implementations are complete
3. Suite runs cleanly via the GHA action

When activating: remove `@future`. The counts here and in `docs/qa-review.md` are picked up by the next refresh PR.

## smoke vs vanilla-gnome

`smoke=failed` + `vanilla-gnome=passed` → Bluefin regression.  
`smoke=failed` + `vanilla-gnome=failed` → upstream GNOME issue.  
`quay.io/gnome_infrastructure/gnome-build-meta:gnomeos-latest` provides the upstream comparison for `vanilla-gnome`. The PR VM check also runs the suite on Dakota. Use `@vanilla_extension_set` for assertions about extensions that should be absent upstream. The suite skips those scenarios on Bluefin- and Dakota-family images using the base image reference, including composed runs.
Comparison commands and manual inspection procedure → `docs/runbook.md`.

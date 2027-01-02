---
name: e2e-workflow
version: "1.0"
last_updated: "2026-08-08"
id: e2e-workflow
one_line_purpose: Call and debug the reusable testsuite e2e workflow.
entry_point: docs/skills/ci-ops/e2e-workflow/SKILL.md
category: ci-ops
mcp_compliance_level: partial
status: active
dependencies: []
tags: [e2e, workflow, ci, qemu]
description: "How to call and debug the reusable testsuite e2e workflow. Load when changing e2e.yml, action inputs, or consumer-repo wiring."
metadata:
  type: pattern
  audience: agents
  maturity: stable
  context7-sources:
    - /actions/checkout
    - /websites/github_en_actions
---

# Reusable E2E Workflow — GNOME in QEMU

Load when: integrating the testsuite into another repo's CI (e.g. `<image-org>/dakota`), debugging e2e workflow failures, or understanding how the QEMU boot pipeline works.

## When to Use

- Changing `.github/workflows/e2e.yml` inputs, matrix behavior, job timeouts, or artifact handling
- Debugging OCI image pulls, QEMU boot/setup stages, or reusable `workflow_call` behavior
- Adding or troubleshooting GitHub Actions caching for the root podman image store

## When NOT to Use

- Writing or debugging behave steps inside `tests/**` — use `behave.md`, `gnome.md`, or `bootc.md`
- Changing Argo/KubeVirt lab infrastructure — that belongs in `<image-org>/testing-lab`
- Updating repo-wide contribution policy — use `contributing.md`, `human-gates.md`, or `skill-drift.md`

## Core Process


1. Confirm the change belongs in the reusable workflow and not in a consumer repo or infra repo.
2. Preserve hard CI rules: SHA-pin external actions, keep `workflow_call` semantics stable, and respect human gates for interface changes.
3. For OCI pull performance work, cache the root podman store (`/var/lib/containers/storage`) because `e2e.yml` pulls with `sudo podman`.
4. Validate the workflow file parses, then run the repo's required local checks before committing.
5. Write back any non-obvious workflow pattern discovered during the change in this skill file.

## Heredocs in YAML `run` blocks

Keep heredoc delimiters at the YAML literal block's minimum indentation.
YAML removes that common indentation before Bash runs, so the delimiter reaches
column zero in the rendered script. Moving a delimiter to column zero in the
YAML source terminates the block early and prevents GitHub Actions from
scheduling any jobs.

## ISO validation boundary

ISO validation is intentionally separate from this OCI/GNOME workflow. Use `.github/workflows/iso-validation.yml` for a published ISO URL; it checks out `projectbluefin/iso` at the caller-provided immutable `iso_ref`, installs QEMU/xorriso tooling, runs the ISO repository's `tests/iso` harness, and uploads its smoke/E2E evidence. The matching `.github/workflows/iso-manual.yml` exposes the same contract in the Actions UI.

The ISO workflow requires `iso_url` and `iso_ref`; `variant` is metadata and `run_e2e` defaults to true. Do not add an ISO mode to `e2e.yml`, copy the ISO harness into this repository, or use a floating ISO ref. ISO PR artifact validation remains owned by `projectbluefin/iso`; this workflow is for published URL handoffs.

## What it is

`<image-org>/testsuite/.github/workflows/e2e.yml` is a reusable `workflow_call` workflow.  
It boots a bootc OCI image in a KVM-accelerated QEMU VM on `ubuntu-latest`, starts a GNOME session (via GDM autologin), and runs behave suites via qecore-headless.

**No self-hosted runners. Pure GitHub Actions.**

The suite job name uses `GNOME` without a version: callers choose the image,
so its desktop version cannot be inferred from a fixed workflow label. KDE suites
retain the `KDE Plasma` label. Job names are also check names; check downstream
required status checks before changing them.

## Runner image merge gate

`runner-images-gate.yml` runs on every pull request and merge group so its
check can be required. It compares the event base with the checked-out commit
and builds only runner images whose Containerfile, requirements, or publishing
workflow changed. Keep `scripts/runner-image-changes.sh` aligned with the
publishing workflows; the gate never pushes images or uses registry credentials.
A maintainer must add `Runner images` to the repository's required checks.

For VM boots, `pr-vm-check.yml` calls the gate again in its own run with `export_images: true`. It builds changed runners from the merge commit and uploads `pr-runner` and/or `pr-kde-runner`.
E2E inputs `pr_runner` and `pr_kde_runner` select the matching local archive per suite. Missing archives or tags fail the job. Other suites and callers pull published images.

## PR validation sidecars


`pr-validate.yml` now includes a `quarantine-age` job that runs `python3 scripts/check_quarantine_age.py`.
The script walks `git log --follow` history for each `@quarantine` scenario and fails once the tag ages past the configured threshold.
Because the check needs full history, the checkout step for that job must use `fetch-depth: 0`.
Rollouts should start with `--grace-days` in CI (currently `--grace-days 30`) so the threshold can harden without instantly blocking every PR.

`e2e.yml` reuses the same script for job-summary reporting via `python3 scripts/check_quarantine_age.py --json`.
That summary path is informational only, but it still needs the same prerequisites: the workflow checkout must include `scripts/check_quarantine_age.py`, the `tests/` tree, and full git history (`fetch-depth: 0`) or the age calculations will be incomplete.

`pr-validate.yml` runs the SHA-pinned shared pinned-fetches script in fail mode with `.github/pinned-fetches-allowlist.txt` for reviewed exceptions. The source and gate checkouts are siblings so the scan excludes the gate's own files. Update each harness source tag and its verified commit together (`git ls-remote <url> 'refs/tags/<tag>^{}'`); keep the Debian image digest pinned and refresh it manually with `skopeo inspect docker://debian:bookworm | jq -r .Digest`. Renovate does not track image refs inside `run:` blocks.
Install ORAS using the SHA-pinned setup action, not an unchecked archive. Installation and screenshot upload remain best-effort.

## `unit-tests.yml` must install every `scripts/` runtime dependency

Anything under `tests/unit/` that imports a module from `scripts/` or
`tests/shared/` inherits that module's dependencies at **collection** time, not
at assertion time. Under `pytest -n auto` a missing import does not produce a
skip — the xdist worker dies with `INTERNALERROR` and the entire run is lost.

Known collection-time dependencies of the unit-test job:

| Import | Needed by | Installed as |
|---|---|---|
| `yaml` | `scripts/validate_docs.py`, `scripts/generate_skill_index.py` | `pyyaml` |
| `selenium` | `tests/shared/kde_webdriver.py` | `selenium` |
| `behave` | step-definition modules | `behave` |

When you add a unit test that imports a new script, extend the
`Install test dependencies` step in `.github/workflows/unit-tests.yml` in the
same PR. Never wrap the import in `try: ... except ImportError: pytest.skip(...)`
— that converts a real dependency gap into a silent pass and the test stops
protecting anything.

## Job-summary scenario counts come from `scripts/e2e_summary.py`

Never derive `passed` by subtraction. `passed = total - failed - skipped` is wrong on two counts:

- `results.json` `elements` include **`background`** entries alongside `scenario`
  ones, so `len(elements)` overstates the scenario total.
- behave also emits `undefined`/`untested`; subtraction folds both into `passed`,
  reporting unimplemented steps as successes.

`count_scenarios()` filters to `element["type"] == "scenario"` and counts each of
`passed`, `failed`, `skipped`, `undefined`, `untested` explicitly. Because the inline
`python3` heredoc in the job-summary step consumes it, `scripts/e2e_summary.py` must
be listed in the non-cone `sparse-checkout` block or the load fails at runtime.

### Unknown statuses land in `other` — never drop a scenario

behave 1.3.3's `Scenario.compute_status()` can also return **`error`** (any errored
step) and **`hook_error`** (a failed `before_scenario`/`after_scenario` hook).
Filtering to a hardcoded status allowlist made those scenarios vanish from both the
breakdown *and* the total, so a five-scenario report could print `Total: 3`.

`count_scenarios()` therefore counts **every** scenario element exactly once:
known statuses under their own key, and anything else — `error`, `hook_error`, a
missing `status` key, or any future behave status — under `other`. The invariant is
`sum(counts.values()) == number of scenario elements`. Do not "fix" a new status by
adding it to `SCENARIO_STATUSES` unless you also want it as its own summary column;
the `other` bucket already guarantees nothing is lost. `scripts/assert_passed.py`
uses the same bucketing pattern — keep the two consistent.

See [results-json-crash-tolerance.md](references/results-json-crash-tolerance.md) for how `load_report()` salvages a `results.json` truncated by a mid-run crash.

## Headline icon semantics: ✅ means "actually passed"

`failed == 0` is **not** success. An undefined-only, untested-only, or errored
run has zero failures but proved nothing. `summary_icon()` in
`scripts/e2e_summary.py` is the single source of truth for the headline:

| Condition | Icon |
|---|---|
| any `failed` scenario | ❌ |
| every counted scenario is `passed` or `skipped` | ✅ |
| anything else (`undefined`, `untested`, `other`) | ⚠️ |

`skipped` counts as success because `@quarantine`/`@pending`/`@future` scenarios are intentionally not run.
The `e2e.yml` job-summary step and the `gnome-e2e` action's `Summarise results` step both call
`summary_icon(counts)` rather than inlining it, so the rule is unit tested in `tests/unit/test_e2e_summary.py`,
not only in YAML. `gnome-e2e` loads it **by file path** (`spec_from_file_location` on
`_testsuite/scripts/e2e_summary.py`), never `from scripts.e2e_summary import ...`: the action runs in an
arbitrary consumer workspace, where a consumer's own regular `scripts/` package (with `__init__.py`) shadows
the checkout's namespace package whatever `sys.path` says, forcing the fail-closed `⚠️ Summary unavailable`
path. That load catches bare `Exception` on purpose — `exec_module` runs the module's top level, so a corrupted
copy raises `SyntaxError` or anything else, and this reporting-only step must exit 0 rather than fail the job.

**Gate extension-validation run** follows `Summarise results` for `suite: extensions`: it loads the sibling results helper by file path and requires at least one passing scenario with no errors, while emitting a JSON report for either verdict. Earlier, before boot, the install step runs `scripts/guest_preflight.py` over the mounted deployment: it writes `results/guest-provenance.json` (image ref, resolved digest, guest `os-release`) and fails closed when a prerequisite such as `gnome-ponytail-daemon` is missing.

## Scheduled extension validation and the baseline store

`extension-validation-scheduled.yml` runs weekly (Mondays 06:00 UTC) and re-tests every extension
profile from the canonical collection on the newest GNOME OS build. When a profile fails, the
`baseline-store` job appends each passing build to `extension-validation-baselines/baseline-builds.json`
on the dedicated `extension-validation-baselines` branch (deduped by devel digest), and the
`attribution` job reruns the identical extension ZIP on the most recent passing build per profile to
tell extension failures from GNOME OS regressions. `scripts/extension_baseline.py` holds the pure
logic (`classify`, `select_baseline`, `record_passing_builds`, issue find-or-update); the workflow
imports it from the checked-out ref, never from the store branch's frozen copy.

Two escape hatches matter when operating this lane:

- **`GNOMEOS_BASE_DIGEST` / `GNOMEOS_DEVEL_DIGEST`** (`scripts/build-gnomeos-harness.sh`): pin the
  harness build to exact GNOME OS digests instead of resolving the newest ones, so a rerun can
  reproduce a known-good build byte-for-byte.
- **Issue marker**: filed issues carry a hidden `<!-- extension-validation: <profile> -->` body
  marker; `file_issues` matches on it so a still-broken profile updates its existing issue instead
  of opening a duplicate every week.

## Sparse checkout is non-cone — every script must be listed explicitly

The testsuite checkout in `e2e.yml` sets `sparse-checkout-cone-mode: false`. Per the
`actions/checkout` docs, cone mode (the default) forwards patterns straight to
`git sparse-checkout set`, which only understands **directory** patterns; file-level
granularity requires turning cone mode off, and in that non-cone mode **every path
must be enumerated explicitly**. A file that is not listed does not exist on the runner.

The list on `main` today:

```yaml
sparse-checkout: |
  flatpak-app-list.txt
  tests
  scripts/check_quarantine_age.py
  scripts/install-kde-webdriver.sh
  scripts/image_slug.py
sparse-checkout-cone-mode: false
```

**Rule: any script a job step invokes must be added to that job's `sparse-checkout`
list in the same change** — extracting an inline heredoc, adding a guard step, or
reusing a repo script elsewhere. Verify by reading the job's `sparse-checkout` block
and confirming the exact path is listed; never assume `scripts/` is present because
another script runs. Why this fails silently: [troubleshooting.md](references/troubleshooting.md#a-script-missing-from-the-sparse-checkout-fails-silently).

## Pipeline stages

1. **Resolve matrix** — splits `suites` CSV into JSON. `common` and `kde-smoke`
   become `-a`/`-b`; `smoke` adds `smoke-firefox`, while `smoke-a`/`smoke-b`
   exclude the stateful `firefox.feature` journey.
2. **Checkout testsuite** — non-cone sparse checkout of the explicitly listed paths (`flatpak-app-list.txt`, `tests`, `scripts/check_quarantine_age.py`, `scripts/install-kde-webdriver.sh`) from `inputs.test_repository` at `inputs.test_ref`; `test_repository` defaults to `<image-org>/testsuite`, while `manual.yml` passes `github.repository` so fork branches can validate themselves; always `fetch-depth: 0`
3. **Resolve suite shard** — Python step computes `SUITE_DIR` (physical directory), `FEATURE_ARGS` (specific `.feature` files for shards), and `SCREENSHOT_SUITE` (normalized suite name for GHCR tags)
4. **Restore/prime Flatpak download cache** — Bluefin, Utah, and Dakota desktop suites (including `common`; skipped for `lifecycle` and `chairlift`); caches a runner-side user Flatpak repo keyed on `flatpak-app-list.txt` hash to ensure required apps (e.g. Firefox) are preloaded even when `flatpak-preinstall.service` is masked. Compose steps tag derived test images with `testsuite-e2e:run-${GITHUB_RUN_ID}-${SLUG}` and hand down digest-pinned references to isolate parallel variant runs.
5. **Free disk space and install QEMU** — runs the org's `projectbluefin/actions/bootc-build/setup-runner` (SHA-pinned, `update-podman: "false"`, `apt-packages: qemu-system-x86`, plus `ovmf` for the lifecycle job and `swtpm` for the hardware job). QEMU comes from setup-runner's verified apt cache, so a warm cache installs it without any Ubuntu mirror (#1155). It also runs `remove-unwanted-software@v10` with `extra-squeeze`, plus a zstd BTRFS loopback for `/var/lib/containers` on runners that expose a separate `/mnt` disk (skipped otherwise); keeps the 40 GiB `disk.raw` allocation and the rootful image pulls viable on GitHub-hosted runners. Use this action, not the upstream cleanup action directly, in every VM-provisioning workflow
6. **Enable KVM** — udev rule for `/dev/kvm` access
7. **Pull OCI image** — `sudo podman pull <image>` and the matching runner pull or PR archive load run concurrently in the background
8. **Generate SSH keypair** — creates `ed25519` keypair at `/tmp/vm_key`; public key stored in `VM_PUBKEY` env var
9. **Install OCI image and configure disk** — combined step that:
   - `fallocate -l 40G disk.raw`; this follows the August 4 NVIDIA release gate, where a 32 GiB disk was 92% used (8% free). The same payload on 40 GiB leaves about 26% free, above the 15% smoke safety floor.
   - `bootc install to-disk --via-loopback disk.raw --filesystem ext4` (with `--bootloader systemd` flag when bootc ≥0.1.13; older images skip the flag). The **lifecycle** suite passes no `--bootloader`, so the image's own loader is installed, and a failed bootloader step fails the job (#1023)
   - Mounts the raw disk, finds `ROOT_UUID` (partition 3), ostree deployment hash, and `KVER`
   - Copies `vmlinuz` + `initramfs.img` from deployment `usr/lib/modules/<kver>/` (or boot partition fallback)
   - Creates `boot.N` symlinks needed by `ostree-system-generator` (including canonical `boot.N` alias for versioned `boot.N.M` dirs produced by newer bootc)
   - Sets `KERNEL_ARGS` env (includes `root=UUID=...`, masked services, serial console; boots the candidate's own SELinux mode by default; `selinux=0` only when a caller passes `selinux_enforcing: false`, see `references/selinux-enforcing.md`). For lifecycle, the same arguments minus `root=`, `rw` and `ostree=` are appended to the installed `/boot/loader/entries/*.conf` `options` lines, rewritten in place so they keep their SELinux labels
   - Iterates all deployment directories and writes: `bluefin-test` user (UID 1001, added to `wheel` like a real first-run admin account — common's `org.ublue.privileged.user.setup` polkit rule grants wheel only), GDM autologin, sshd drop-in `00-ci-auth.conf`, dconf `local.d/00-ci-testing` override, `tmpfiles.d/ci-user.conf`, masked service symlinks
   - **chairlift suite only** (each block behind `if [[ "${SUITE_DIR}" == "chairlift" ]]`, #1326): lifts `systemd.mask=brew-setup.service` from `KERNEL_ARGS` so the image installs Control Center at the first login, writes a per-run throwaway password (masked; only its sha512 hash goes into each deployment's `/etc/shadow`, via `sed`, never `tee`), adds a `brew-setup.service` drop-in that hands `/home/linuxbrew` to `bluefin-test` (uid 1001, not the real first account's 1000), and leaves the plain text at `/var/home/bluefin-test/.config/testsuite/chairlift-admin-password` (mode 600) for the suite's `pkttyagent` helper. Every other suite's guest is prepared exactly as before
   - Pre-installs `unsafe-mode@bluefin-test` gnome-shell extension files into var home (pre-boot, so gnome-shell finds it during `_loadExtensions()`)
   - Injects SSH authorized key into `/var/home/bluefin-test/.ssh/` and each deployment's `/etc/ssh/ci-authorized-keys`
10. **Boot VM** — `qemu-system-x86_64` with KVM, 4 GB RAM, 4 vCPUs. Most suites boot the extracted kernel directly (`-kernel`/`-initrd`/`-append`). The **lifecycle** suite boots through OVMF (`OVMF_CODE_4M.fd` read-only plus a fresh copy of `OVMF_VARS_4M.fd`) and the image's own loader, because a direct-kernel reboot lands on the first deployment's kernel, never the staged one (#1023). The **hardware** suite alone (`SUITE_DIR == "hardware"`) starts a host `swtpm` TPM 2.0 emulator and attaches `-device tpm-tis`, `-device qemu-xhci`, and `-audiodev none,id=snd0 -device ich9-intel-hda -device hda-duplex,audiodev=snd0` so `tests/hardware/features/peripherals.feature` has emulated TPM, USB, and audio devices while every other suite's VM remains unchanged (#1811). Both boot paths use `-vga none` + `virtio-gpu-pci` (one display adapter; q35's default std VGA made mutter light a second monitor, so desktop screenshots came out 2560x800), forwarded SSH on port 2222; daemonized; QEMU monitor socket at `/tmp/qemu-monitor.sock` (chmod 666)
11. **Wait for SSH** — polls port 2222 up to **15 minutes** (900 s); then, unless `selinux_enforcing: false`, **Verify SELinux enforcing** — fails unless `getenforce` is `Enforcing` when the image ships a policy store; records `sestatus`/`id -Z`/`ls -Z` to `results/selinux/`; then, unless `apparmor_enforcing: false`, **Verify AppArmor enforcing** checks images that turn AppArmor on (see [apparmor-qualification.md](references/apparmor-qualification.md))
12. **Point the VM at the target image** — lifecycle suite only, when `inputs.target-image` is set; SSHes into VM and runs `sudo bootc switch --mutate-in-place '<target-image>'` so the booted deployment's origin tracks the target and the suite's own `bootc upgrade` stages it
13. **Dump VM serial log** — always runs (`if: always()`); primary debug tool when SSH never comes up
14. **Wait for GNOME session** — polls `/run/user/1001/wayland-0` up to 3 minutes, then disables idle locking for the disposable test user (GNOME suites). Keep this before the slow steps below: they can outlast the 5 minute idle timer, and a locked session turns off extensions, so `Shell.Eval` answers `(false, '')` and every shell check fails
15. **Capture boot time** — SSHes in, runs `systemd-analyze time`, appends result to `$GITHUB_STEP_SUMMARY`
16. **Install cached Flatpaks in VM** — Bluefin, Utah, and Dakota suites (including `common`; skipped for `lifecycle` and `chairlift`); SCPs a tarred runner-side Flatpak repo into the VM and deploys missing apps with `sudo flatpak install --system --sideload-repo=...`, falling back to Flathub if cache is incomplete; `chairlift` is skipped because it tests the image as it boots with nothing added
17. **Install shell tools for common suite** — common suite only; installs `zsh`, `fish`, and brew CLI tools (`fzf`, `bat`, `eza`, `fd`, `ripgrep`, `starship`) via brew (if available) or `rpm-ostree --apply-live` / `dnf` fallback; `brew-setup.service` is masked in CI (`KERNEL_ARGS`) so these are installed manually. (Note: Unmasking `brew-setup.service` for dedicated developer-suite brew testing is a design-gated CI interface change tracked in #487.)
18. **Load runner container into VM** — non-common suites; ensures `bluefin-test` has `/etc/subuid`/`/etc/subgid`, runs `podman system migrate`, pipes `ghcr.io/<image-org>/testsuite:runner` via `podman save | ssh podman load`; patches `openssh-clients` into the runner image if missing
19. **Install Python test stack** — non-common suites; loads `uinput` kernel module, sets device permissions, copies SSH private key into VM for `@plain_ssh` scenarios, queries GNOME session environment into `/tmp/session.env`, enables `unsafe-mode@bluefin-test` extension, dumps the frozen Shell's threads and `coredumpctl info` stacks via `SIGABRT` and fails the job if all five `Shell.Eval` calls time out (`scripts/wait_shell_eval.sh`, skipped with a warning for older `test_ref` checkouts without the script), sets `toolkit-accessibility true`, re-queries AT-SPI bus address after enabling accessibility, terminates any pre-started `gnome-control-center`
20. **Install gnome-ponytail-daemon** — non-common suites; builds `gnome-ponytail-daemon` (tag `0.0.11`) and `grim` from source inside a `debian:bookworm` container on the runner (without libei, uses Mutter D-Bus fallback for input events; wayland-protocols 1.37 built from source for grim); SCPs binaries into `~/.local/libexec/` and `~/.local/bin/`; registers D-Bus service file and pre-starts the daemon
21. **Run behave suite** — `common`/`lifecycle`/`installer`: runner-side `python3 tests/shared/behave_retry.py` with `VM_IP/VM_USER/SSH_KEY/SSH_PORT` env vars (this fixed list is the whole environment those suites get — a scenario gated on any other variable can never run; see [installer-suite.md](references/installer-suite.md)). The migration lane additionally receives `MIGRATION_TARGET` and `EXTRA_TAGS` from the two `migration-target`/`extra-tags` inputs below; `EXTRA_TAGS` is appended to `BEHAVE_TAG_ARGS` as `--tags <value>` so a dispatch can scope the lifecycle run to just `@migration`. GUI suites: SCP `tests/<suite>` + `tests/shared` + `tests/__init__.py` to VM, then `podman run ... ghcr.io/<image-org>/testsuite:runner "python3 .../behave_retry.py ... --format json.pretty"` inside VM; always `--tags ~quarantine`; retries controlled by `BEHAVE_RETRIES=2`; then **SELinux denial gate** — `always()` after the suite; re-checks enforcing, collects AVCs via `scripts/selinux_collect_avc.sh`, fails on denials not in `selinux_allowlist.yaml`, then runs the SELinux canary (`scripts/selinux_canary.sh`, `httpd_t` first) and records why it was or was not seen (see [selinux-enforcing.md](references/selinux-enforcing.md)); **AppArmor denial gate** does the same on images that turn AppArmor on
22. **Capture post-upgrade desktop screenshot** — lifecycle suite only; SSHes with `ControlMaster=no`, waits up to 60 s for Wayland socket, captures via `gdbus org.gnome.Shell.Eval`
23. **Capture post-migration screenshot and status** — lifecycle suite only; QEMU framebuffer capture via `qemu_screendump.py` + SSH for `bootc status`, `fastfetch`, `os-release` into `results/migration-status.txt`
24. **Capture Flatpak screenshots** — when `inputs.screenshot_flatpaks != ''`; runs `screenshot_cli.py` inside the runner container
25. **Capture desktop screenshot (QEMU screendump fallback)** — non-common suites; if no `screenshot_*fastfetch*.png` found in `results/`, captures QEMU VGA framebuffer via `/tmp/qemu-monitor.sock`
26. **Promote desktop screenshot** — finds best screenshot (`screenshot-post-migration.png` > upgrade > fastfetch); for non-common/non-lifecycle suites, emits `::error::` and exits 1 if no screenshot found — **unless every scenario was skipped** (all-skipped suites have no desktop to capture and pass gracefully, except when `results/failed_setup.txt` marks a `before_all` harness failure). The step is `continue-on-error: true`, so the failure annotates the run rather than failing the job; see [All-skipped suites](references/inputs-outputs.md#all-skipped-suites).
27. **Push desktop screenshot to GHCR** — pushes shared `:<short-sha>` and `:<SCREENSHOT_SUITE>-latest` tags, plus `:<image-slug>-<SCREENSHOT_SUITE>-latest`; shared tags can be overwritten by another image or suite. Also pushes per-Flatpak gallery tags
28. **Write job summary** — parses `results.json` via `count_scenarios()` from `scripts/e2e_summary.py`, writes pass/fail table + failed scenarios; includes quarantine age summary from `scripts/check_quarantine_age.py --json`; includes screenshot pull commands and gh-pages URL
29. **Prepare artifact metadata** — writes `results/artifact-metadata.json`; computes `artifact_suffix` by sanitizing the full image reference (not just image name — the full `ghcr.io/org/image:tag` string is sanitized)
30. **Upload results artifact** — `e2e-results-<artifact-suffix>-<suite>` (30 days); includes `results.json`, `results.txt`, `artifact-metadata.json`, and any screenshots
31. **Upload serial log artifact** — `vm-serial-log-<artifact-suffix>-<suite>` (3 days)
32. **Fail job if tests failed** — exits with behave's return code
   Then **Assert suite has passing scenarios** (`scripts/assert_passed.py`) for the GUI suites and `common`, plus `chairlift`: behave exits 0 when `before_all` fails and every scenario is skipped, and `chairlift-scheduled.yml` reads a green job as "passed again" and closes its alert issue
33. **Write + upload e2e metadata** — writes `meta/e2e-metadata.json` (`image`, `suite`, `conclusion`); uploaded as `e2e-metadata-<artifact-suffix>-<suite>` (1 day), so parallel variant invocations cannot collide

Smoke-suite correctness rule: commands launched with plain `subprocess.run()` execute in the qecore runner container, not necessarily against the VM host state. In `tests/smoke/features/steps/system_health_steps.py`, host-facing probes (`systemctl`, `journalctl`, `df`, `getent hosts`, etc.) must use the VM helper (`_run_host()`). Using `_run()` for those checks only tests the runner container and can miss VM regressions.

## Image requirements


The OCI image under test **must**:

- Be a bootc/ostree image (`bootc install to-disk` compatible)
- Include GNOME + GDM
- Have `python3` available in the deployment

**`gnome-ponytail-daemon` is built at runtime** — the workflow compiles it from source in a `debian:bookworm` container on the runner and SCPs the binary into the VM. The image does NOT need to ship `gnome-ponytail-daemon`. (See step 20 above.) Start it as a transient `systemd --user` service sourcing `/tmp/session.env`: with `KillUserProcesses=yes`, logind kills SSH-session processes when ControlMaster expires, leaving the runner with a stale D-Bus owner. Fail setup if the service cannot start; do not fall back to `nohup` in the SSH session.

The workflow injects the test user, SSH keys, autologin config, and the unsafe-mode gnome-shell extension at disk-prep time — nothing needs to be baked into the image for those.

## Artifacts


| Artifact | Content | Retention |
|----------|---------|-----------|
| `e2e-results-<artifact-suffix>-<suite>` | `results.json` (behave JSON), `results.txt` (pretty output), `artifact-metadata.json` (image + suite metadata), screenshots, `migration-status.txt` (lifecycle only) | 30 days |
| `vm-serial-log-<artifact-suffix>-<suite>` | QEMU serial console output | 3 days |
| `e2e-metadata-<artifact-suffix>-<suite>` | `e2e-metadata.json` — `{"image":…,"suite":…,"conclusion":…}` for downstream promotion jobs | 1 day |

`<artifact-suffix>` is derived by sanitizing the full image reference (e.g. `ghcr.io/<image-org>/bluefin:testing` → `ghcr.io-projectbluefin-bluefin-testing`), not just the image name.

The serial log is always uploaded (even on failure) — it's the primary debug tool when the VM doesn't boot or SSH never comes up.

## Known limitations


- `bootupd` may fail (not in bootc images by default), but a non-zero `bootc install to-disk` exit is only acceptable if the ostree deployment directory is populated. The workflow now logs the full install output, records the exit code, and hard-fails if the deployment directory is empty.
- No display output: `virtio-gpu` with `-display none`. Tests must use AT-SPI (dogtail/qecore), not pixel-based assertions.
- No GPU acceleration for GL/Vulkan in GHA runners. Hardware-oriented suites (`hardware`, `nvidia`, `security`) are selectable `suites` values; an all-blocked selection runs zero scenarios yet exits 0, so `scripts/suite_blocked.py` + the "Fail blocked hardware-only suite" backstop fail the job loud (see [`hardware-suite-blocked.md`](references/hardware-suite-blocked.md)).
- Partition layout assumes `p3` is the root partition. Tested against standard Anaconda/bootc partition tables. Non-standard layouts may break the disk-configure step.

## Common Rationalizations

| Rationalization | Reality |
|---|---|
| "Bash requires the delimiter at column zero in the YAML file." | YAML strips the literal block's minimum indentation before Bash sees it. Column zero in YAML ends the block and makes the workflow invalid. |
| "A YAML parser passing is enough." | Also parse the rendered affected `run` blocks with `bash -n`; YAML indentation can change the shell script. |

## Red Flags


- A cache step targets `~/.local/share/containers` or another non-root path even though pulls use `sudo podman`
- A heredoc delimiter appears at column zero in YAML source
- `workflow_call` checkout logic starts using `github.ref_name` inside `e2e.yml`
- A fork-only manual run passes `test_ref` without also selecting the fork through `test_repository`
- External actions are added with floating tags instead of full SHAs
- A workflow step invokes a repo script that is not listed in that job's `sparse-checkout` block (cone mode is off — unlisted paths do not exist at runtime)
- A `sparse-checkout` entry names a bare directory while `sparse-checkout-cone-mode: false` is set and file-level paths are expected
- A workflow change lands without updating this skill file with the discovered rule or workaround
- `continue-on-error` set on a job that uses `uses:` — this is a parse-time error (see below)

## Verification


- [ ] `.github/workflows/e2e.yml` parses with `yaml.safe_load`
- [ ] Each rendered `run` block with a heredoc passes `bash -n`
- [ ] Every external `uses:` line in `e2e.yml` is SHA-pinned with a version comment
- [ ] KDE setup steps use `startsWith(steps.shard.outputs.suite_dir, 'kde')` and do not fire for GNOME suites
- [ ] Every script referenced by a job step appears in that job's `sparse-checkout` list
- [ ] Any new workflow-specific workaround or convention discovered in the session is captured here

---

## Retired migration lane

The `@migration` and `@zstd_chunked` lifecycle scenarios are gone: testsuite no longer tests the archived Bluefin images. `e2e.yml` keeps its `chunked_enabled` input only for downstream callers that may still pass it; it no longer affects any scenario. `migration-target` and `extra-tags` remain active: `extra-tags` is still appended to the behave tag filter, and `migration-target` is still forwarded as `MIGRATION_TARGET` to the lifecycle steps that drive the image switch.

---

## Post-upgrade desktop screenshot


After a lifecycle suite run, `e2e.yml` captures a full-screen desktop screenshot directly from the host runner via QEMU's monitor socket:

```bash
sudo python3 tests/shared/qemu_screendump.py results/screenshot_lifecycle_upgrade_final.png
```

This bypasses the fragile GDM session security, polkit rules, and GNOME 50 `gdbus` session-bus permission barriers entirely.

**Key constraints implemented for reliability:**
- **Wait with Settle Sleep**: The workflow SSHes into the VM using `ControlMaster=no` (since a reboot occurred mid-lifecycle) to wait up to 60s for `/run/user/1001/wayland-0`. Once active, it sleeps for an additional 5 seconds to allow GDM/GNOME Shell to finish painting the desktop before the screenshot is taken.
- **Root-to-Runner Permission Handling**: Because QEMU runs as root, the monitor socket writes files owned by root. The workflow executes `sudo chown runner:runner` and `sudo chmod 644` on the output PNG to guarantee the ORAS push and artifact upload steps can read the file without permission errors.

Saved to `results/screenshot_lifecycle_upgrade_final.png` and promoted to the `desktop-screenshot` artifact.

## Gating :testing behind a post-build smoke check


Every consuming repo has a local `run-testsuite.yml` wrapper that pins the testsuite SHA. **Always call the wrapper — never call `<image-org>/testsuite/.github/workflows/e2e.yml` directly.** Renovate manages the SHA in one place; all callers inherit it automatically.

### `publish_stream_tag: "false"` — the gate input

`<image-org>/actions/.github/workflows/reusable-build.yml` has a `publish_stream_tag` input (default `"true"`). When set to `"false"`, the build pushes only the SHA-tagged image (`:$sha`) and withholds the stream tag (`:testing`, `:stable`). The post-build smoke workflow promotes the stream tag only after smoke passes.

Set it conditionally in the consuming repo's build workflow:
```yaml
publish_stream_tag: ${{ (github.ref == 'refs/heads/lts' || github.event_name == 'pull_request') && 'true' || 'false' }}
```
This keeps `:lts` publishing directly (via `execute-release.yml`) and gates `:testing` for all push events.

### Post-build promote pattern (4 jobs)

The canonical post-build gate follows bluefin's `post-testing-e2e.yml`:

```
get-image   — download image-digest-testing-<brand>-main-x86_64 artifact from build run
    └── e2e-smoke  — run-testsuite.yml, suites: smoke,common
          └── promote-to-testing  — skopeo copy :sha → :testing for all digest entries
          └── report-failure      — open/update GitHub issue; :testing not promoted
```

Digest artifact name pattern: `image-digest-{stream_name}-{brand_name}-{image_flavor}-{architecture}`
Digest file format (two lines per image): `IMAGE_NAME=sha256:...` (= format) and `IMAGE_NAME|platform|sha256:...` (| format).
Use the `=` format to extract the digest; use `--pattern "image-digest-testing-*"` to download all flavors at promote time.

```yaml
DIGEST=$(grep "^bluefin-lts-hwe=" /tmp/digest/*.txt | head -1 | cut -d= -f2-)
echo "image=ghcr.io/${{ github.repository_owner }}/bluefin-lts-hwe@${DIGEST}" >> "$GITHUB_OUTPUT"
```

### Per-repo wiring state

| Repo | Gate location | Pattern |
|---|---|---------|
| `bluefin` | `post-testing-e2e.yml` | digest artifact → smoke,common → promote |
| `bluefin-lts` | `post-merge-e2e.yml` | digest artifact → smoke,common → promote; `build-regular-hwe.yml` sets `publish_stream_tag: false` |
| `dakota` | `publish.yml` (`smoke` job) | `:sha` image → smoke → `promote` job; SBOM runs in parallel |

---

## KDE suites

`e2e.yml` also supports KDE/Plasma suites (`kde-smoke`; `kde-apps`, `kde-settings`,
`kde-session` reserved for future PRs). KDE wiring is strictly additive and gated
with `startsWith(steps.shard.outputs.suite_dir, 'kde')` so it never runs for GNOME
suites.

Key differences from GNOME suites:

- **Runner image split:** KDE uses `ghcr.io/projectbluefin/testsuite-kde-runner`
  (host-side W3C WebDriver/Selenium orchestration) instead of the GNOME/qecore runner that
  is loaded into the VM.
- **Per-DUT install:** `selenium-webdriver-at-spi` + `inputsynth` are installed on
  the device-under-test by `scripts/install-kde-webdriver.sh`, keyed to the DUT's
  distro and Plasma version. Distro packages are preferred; a pinned source build is
  the fallback.
- **Version-skew skip:** If the DUT's Plasma version or distro is unsupported, the
  suite is skipped with a clear message instead of producing phantom failures.
- **Installer safety contract:** `scripts/install-kde-webdriver.sh` is guarded by
  `tests/unit/test_install_kde_webdriver.py`, which **executes** the installer in
  a sandbox (fake `PATH` tools, throwaway `HOME`, `BASH_ENV` override of
  `/etc/os-release` sourcing) and asserts observed behaviour: the ref handed to
  `git fetch`/`git checkout` equals the pinned `SELENIUM_AT_SPI_SHA`, the emitted
  `kde-webdriver.service` `ExecStart` carries no bind-address override and no
  `[Service]` `Environment=` names a non-loopback host, and each
  `KDE_WEBDRIVER_SKIP=...` branch actually short-circuits before any install.
  Do not replace these with text assertions on the script source — a grep for a
  security *comment* or a count of skip blocks passes against a broken script.
  An earlier text-based version of this file stayed green when `--host 0.0.0.0`
  was added to `ExecStart` and when the checkout ref was changed to `master`.
- **Session setup:** SDDM autologin and a KDE determinism environment drop-in are
  written at disk-prep time.
- **`passed > 0` backstop:** the step `Assert suite has passing scenarios`
  runs `python3 scripts/assert_passed.py results/results.json --skip-reason "${{ steps.kde_webdriver.outputs.skip_reason }}"` for KDE + GNOME GUI suites and the `common` SSH suite
  (`if: ... && steps.run.outputs.behave_rc == '0'`), the verdict contract for the `e2e.yml` desktop suites and `common` (the `gnome-e2e` action runs it too): counts
  `status == 'passed'` scenarios **positively** (backgrounds and other non-scenario elements ignored) and exits 1 with an `::error::`
  when `passed <= 0`, when `results.json` is missing/empty/truncated, or when a `failed_setup.txt` marker is present.
  A deliberately inapplicable shard (KDE webdriver stack could not be installed) passes through `--skip-reason` for a **passing** terminal state —
  distinct from a suite that self-disabled after the webdriver installed, which still fails via `passed <= 0`.
  Never re-derive `passed` as `total - failed - skipped` (scores `undefined`/`untested` as passing and reproduces the false green
  the guard exists to prevent). Behaviour is locked in by `tests/unit/test_assert_passed.py`; the script must stay listed in the
  `Checkout testsuite` sparse-checkout block or it will not exist at runtime.

See [`references/kde-suites.md`](references/kde-suites.md) for the full workflow
mapping and gating rules.

**Important:** `testsuite-kde-runner` is published by
`.github/workflows/build-kde-runner.yml` (added in #640, merged).

## Hardware-only suite blocked backstop

`hardware`/`nvidia`/`security` are selectable `suites`; `nvidia` is all-blocked so
behave runs zero scenarios yet exits 0. The `suite_blocked.py` guard + the "Fail
blocked hardware-only suite" backstop make this loud — see
[`references/hardware-suite-blocked.md`](references/hardware-suite-blocked.md).

## Dashboard seeding — initial population

If the `https://projectbluefin.github.io/testsuite/` dashboard shows "No JSONL results found" or no screenshots, the GHCR slug tags don't exist yet. Trigger manual e2e runs to populate them:

```bash
# Trigger smoke runs for each image (each takes ~2h)
gh workflow run "Manual Test Run" --repo <image-org>/testsuite --ref main \
  -f image=ghcr.io/<image-org>/bluefin:testing -f suites=smoke

gh workflow run "Manual Test Run" --repo <image-org>/testsuite --ref main \
  -f image=ghcr.io/<image-org>/bluefin-lts:testing -f suites=smoke

gh workflow run "Manual Test Run" --repo <image-org>/testsuite --ref main \
  -f image=ghcr.io/<image-org>/dakota:testing -f suites=smoke

# After runs complete, trigger publish immediately (instead of waiting 2h schedule):
gh workflow run publish-to-pages.yml --repo <image-org>/testsuite
```

Prerequisites: GHCR cross-repo package write access must be granted first (see above).

## On-demand references

Load these when you hit the specific topic:

- [How downstream repos call the reusable e2e workflow.](references/downstream-call.md)
- [Deep dive: Common Rationalizations](references/common-rationalizations.md)
- [Workflow inputs, outputs, artifacts, and screenshot handling.](references/inputs-outputs.md)
- [Troubleshooting e2e workflow failures and flake signatures.](references/troubleshooting.md)
- [Permission and runtime constraints when calling the reusable action.](references/permissions.md)
- [KDE suite wiring, gating, and runner-image split.](references/kde-suites.md)
- [Hardware-oriented suite groups, the all-blocked backstop, and why it fails loud.](references/hardware-suite-blocked.md)
- [Installer suite assertions, and why an env-var gate made one unreachable.](references/installer-suite.md)
- [GNOME OS guest lane for the developer extension-validation service and its mandatory gate.](references/gnome-extensions-validation.md)
- [HTTPS price fixtures for SJC Gold and Stock Market: per-run trusted test CA, `/etc/hosts` routing, control API, probe.](references/gnome-extensions-price-fixtures.md)
- [SELinux enforcing in the e2e guest (default on): labeling, mode checks, AVC gate, canary.](references/selinux-enforcing.md)
- [GNOME OS image provenance (2-week tag expiry), verified guest inventory, and the extensions pre-boot preflight](references/gnomeos-guest-provenance.md)
- [Which units the fast e2e lane masks, why, and which still need a startup-qualification lane.](references/startup-service-inventory.md)

# testsuite QA review

Coverage snapshot and known gaps live in `docs/skills/test-authoring/suite-map/SKILL.md`. Read that file for the current per-suite matrix, authoritative counts, and `@future` stub list rather than duplicating counts here.

The current branch's mechanical recount is 661 scenarios across 102 feature files:
553 active, 0 `@quarantine`, 108 `@future`/`@pending`/`@hardware_blocked` (see the generated snapshot in `docs/skills/test-authoring/suite-map/SKILL.md`). The five active
sudo-rs scenarios are included in the smoke total there.

## What this repo is responsible for

- Behave suite coverage and quality
- qecore + dogtail integration patterns
- Shared step/harness reuse across suites
- Reliable scenario-level validation logic

What it is **not** responsible for: lab hardware ops, ArgoCD, persistent titan VM lifecycle → `projectbluefin/lab`.

## uupd conditional suppression coverage

Issue #503 is blocked on a cross-repo contract. uupd checks battery state via
UPower (`OnBattery`, DisplayDevice `Percentage`, and the active power profile)
and metered networking via NetworkManager's `Metered` property. testsuite
cannot safely fake or restore those system-bus properties in the current VM
contract; writing `/sys/class/power_supply` or changing GNOME proxy settings
would test the wrong interfaces and could leak state between scenarios.

Keep the existing uupd binary/timer health check active. The proposed next step
is for the image or lab owner to provide an isolated simulation hook, after
which testsuite can add behavior coverage against `/etc/uupd/config.json` and
the upstream uupd check semantics.

## Highest-risk test correctness areas

1. GNOME Shell 50+ top-bar AT-SPI gaps (must use `Shell.Eval` fallback where needed)
2. dogtail API misuse (`requireResult` on `findChild`) causing runtime errors
3. Step-definition collisions in suites where multiple step files are loaded
4. Duplicated SSH logic instead of shared helper reuse

## Review gate for testsuite PRs

1. Are new scenarios added in the correct suite?
2. Are shared helpers reused where applicable?
3. Are step phrases unique within each loaded suite?
4. Is dogtail usage compatible with the current API behavior?
5. Do docs (`README.md`, `docs/runbook.md`, `docs/skills/`) still match behavior?
6. Are new scenario tests added as behave steps, with pytest reserved for `tests/unit/` helper coverage?
7. If scenario counts changed, did the PR leave the generated coverage snapshot in `docs/skills/test-authoring/suite-map/SKILL.md` and the recount line above alone? Both are refreshed in their own PR (`python3 scripts/update_coverage_snapshot.py`).

## Unit test coverage

Run unit tests with `python3 -m pytest tests/unit/ -q`. The `pytest` CI check (`unit-tests.yml`) runs on every PR and merge queue entry.

| File | What it covers |
|---|---|
| `test_extension_guest_requirements.py` | Extension guest lock file: every runtime requirement exact-pinned with a SHA256 wheel hash, and the lane installing it with `--require-hashes --only-binary=:all:` for the desktop user |
| `test_selinux_collect_avc.py` | Piped SELinux collector preserves audit, journal, and kernel records |
| `test_first_login_probe.py` | First-login probe: image's own loader (no `--bootloader`, no `-kernel`), no seeded user or auto-login, key-only root, fresh OVMF vars, private key never uploaded, and checkpoint logic |
| `test_first_login_journey.py` | First-boot journey: admission-record page order (network optional, required pages named when missing), per-page deadlines and bounded Tab focus, the four cases and their named failures, no frames from private pages, password scan and evidence deletion, read-only guest reader |
| `test_gnomeos_canary_behave.py` | GNOME OS canary wrapper re-reads the live session (Wayland display, session and AT-SPI buses) after qecore's restart, and only the canary uses it |
| `test_gnomeos_canary.py` | GNOME OS identity/session rejection, AT-SPI fallback rejection, strict result/process gate and evidence wiring |
| `test_pr_vm_canary.py` | PR canary path routing, workflow dispatch and unchanged post-merge policy |
| `test_gnome_shell_steps.py` | Shell.Eval, AT-SPI step helpers, ShellEval bool variants |
| `test_gnome_settings_steps.py` | Settings panel navigation and toggle helpers |
| `test_lifecycle_steps.py` | bootc upgrade/rollback/migration step helpers |
| `test_feature_command_quoting.py` | Detects stray backslashes before double quotes in feature command steps |
| `test_ssh_steps.py` | `run_ssh()`, journal/coredump matchers, output assertions |
| `test_timing.py` | SLA tag thresholds and timing helpers |
| `test_screenshot.py` | Screenshot capture helpers |
| `test_shared.py` | Shared step utilities |
| `test_convert_behave_cli.py` | Behave converter CLI argument-count boundary, usage diagnostics, and successful output |
| `test_screenshot_cli.py` | `screenshot_cli.main()` argument parsing and dispatch |
| `test_security_steps.py` | `_cosign_entries()` JSON validation and `_collect_values()` recursive extraction |
| `test_quarantine.py` | `@quarantine` / `@pending` / `@future` skip logic |
| `test_qemu_screendump.py` | `_ppm_to_png` conversion and `main()` entry point |
| `test_app_support.py` | `_desktop_path`, `_flatpak_available`, launch helpers |
| `test_system_health_steps.py` | `_has_image_reference`, `_running_in_vm`, ignored failed units |
| `test_brew_steps.py` | Brew step helpers and formula detection |
| `test_gnome_notifications_steps.py` | Notification step helpers |
| `test_retry.py` | Behave retry harness, `sys.executable` fallback |
| `test_quarantine_age.py` | `scripts/check_quarantine_age.py` parsing and reporting |
| `test_orca_steps.py` | Orca screen-reader toggle steps, `_wait_for_orca` polling, restore semantics |
| `test_input_methods_steps.py` | `_run_in_vm` dispatch, exact `uint32` index parsing, success-latched input-source restore |
| `test_xwayland_steps.py` | `_xwayland_display_env` `pgrep` parsing, xprop/glxgears step branches |
| `test_install_kde_webdriver.py` | `scripts/install-kde-webdriver.sh` executed in a sandbox: pinned-SHA checkout ref, loopback-only unit bind posture, skip branches short-circuit |
| `test_validate_docs.py` | `scripts/validate_docs.py` frontmatter parsing, heading levels, and link/skill validation |
| `test_chairlift_developer_page_steps.py` | chairlift Docker flow: unit and group state parsing, the `--dx-mode` page check, capability skips, switch activation, the `docker-enable`/`docker-disable` journal proof and prompt evidence, running a container, and the failure cleanup that stops an in-flight enable before it starts the units |
| `test_chairlift_steps.py` | chairlift suite steps: Homebrew install wait and its failure reasons, window lookup by role and name, preview-mode check, the admin-action journal and prompt-count proof, the `uupd.timer` reading and restore, and the `brew-preinstall.service` settle-and-assert steps |
| `test_chairlift_first_run_steps.py` | setup steps: GSettings parsing and reset, window and button lookup, the `--first-run` launch guard, page and bookend detection, the re-press after a refused Next, the asynchronous completion poll, and the relaunch check |
| `test_chairlift_environment.py` | chairlift hooks: qecore sandbox only for GUI scenarios, cleanup that never masks the real failure, end-of-run screenshot |
| `test_chairlift_polkit_agent.py` | `tests/chairlift/polkit_tty_agent.py`: pkttyagent on a PTY, identity choice, password answered and redacted from the transcript, stop file and timeout |
| `test_chairlift_scheduled_workflow.py` | `chairlift-scheduled.yml`: daily and dispatch only, never on a fork, no gate calls it, and its alert script keeps exactly one issue (run against a fake `gh`) |
| `test_wait_for_shell.py` | `tests/shared/wait_for_shell.py` retry contract (Shell.Eval failures, missing panel, GDM-restart bus-socket churn, bus address re-resolution, stable checks, bounded deadline, autolaunch refusal, session diagnostics) |
| `test_homed_steps.py` | systemd-homed test-account steps: `hm-` name guard, passwords sent on standard input and never in the command, `GetHomeByName` state parsing, clean-up that unlocks, deactivates and removes and raises when removal fails |
| `test_homed_pam_steps.py` | systemd-homed login-stack steps: password sent on standard input and never in the command, the embedded libpam program sent unchanged, its prompt rule (at most two answers, never a "try again" retry), service-name and `hm-` guards, 2 s between PAM runs, the clean-up that unlocks a locked test account |
| `test_zizmor_config.py` | `.github/zizmor.yml` `ref-version-mismatch` ignores: every `projectbluefin/actions` `# v1` pin in workflows and composite actions is listed by `<basename>:<line>` with no bare filenames or stale line numbers |
| `test_python_install_pins.py` | Workflow and `Justfile` `pip`/`pip3`/`python -m pip install` commands: every direct requirement and `-r` file entry uses an exact `==` version pin |
| `test_containerfile_runner.py` | `container/Containerfile.runner` disables the unmirrored `fedora-cisco-openh264` repo on every `microdnf install` step so `libheif` resolves to Fedora's mirrored `noopenh264` stub |

## Current stub posture

- `flatcar/lifecycle`: 6 scenarios, 5 active — knuckle install, Ignition first-boot verification, update channel, automatic-update disable via `update.conf`, and afterburn implemented. Only the boot-order swap remains `@future`: booting the installed target disk requires KubeVirt boot-device ordering owned by `projectbluefin/lab`, and without it a reboot silently returns to the live disk. The suite is not yet reachable from `e2e.yml` (tracked in #704).
- `security/selinux`: all scenarios active (cosign verification across image variants).
- `nvidia`: still `@future` / `@hardware_blocked` until GPU passthrough exists in the lab.
- `chairlift`: 32 active scenarios on freshly booted Dakota and Utah images; advisory, gates nothing. They cover Homebrew install, navigation, the Updates/Apps/Help/Maintenance pages, preview-mode safety, a real Automatic Updates flip, turning Docker on, running a container, and turning it off from the Developer page, one app collection (`fonts`) installed for real from the Apps page (#1455), and the setup flow walked once with `--first-run`, since ChairLift opens it only when asked. Pressing Next on Features applies the default-on Bluefin CLI, which installs its Homebrew bundle and edits `.bashrc`; no other scenario opens the setup (#1456). Once `brew-preinstall.service` settles, its state and journal tail are recorded and any ending other than `active` with result `success` fails the scenario (#1339).
- `kde-smoke`: 13 `@informational` scenarios in one feature file; Aurora-only Phase-2 harness proof. The shared KDE helpers and `e2e.yml` suite registration it depends on landed in #641-#645.

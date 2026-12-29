---
name: troubleshooting
description: "Troubleshooting e2e workflow failures and flake signatures."
metadata:
  type: reference
  audience: agents
  maturity: stable
---
# Troubleshooting

## Extension ZIP pre-stage validation

Before staging extension artifacts, run
`python -m tests.shared.gnome_extensions_artifacts path/to/*.zip` from the
pinned testsuite checkout. It requires one archive per canonical UUID and
rejects duplicate members, traversal/absolute/non-canonical paths, symlinks,
special files, and file/directory aliases **before reading metadata**. These
are `artifact` failures, not GNOME Shell compatibility failures. Ordinary
explicit directory entries are supported; do not sanitize a rejected ZIP
and continue with a different artifact.

This is structural validation, not a sandbox or provenance attestation:
canonical ZIP hashes are not pinned yet. It does not extract, execute code,
or prove a genuine GNOME OS session passed. Candidate extraction and execution
still belong only in a fresh disposable guest without publishing credentials.

## Debugging failures

### A script missing from the sparse checkout fails silently

**Root cause:** the testsuite checkout in `e2e.yml` is a non-cone sparse checkout, so only the paths listed in its `sparse-checkout` block exist on the runner. A step that invokes a script not on that list runs against a missing file.

**Evidence:** the step fails with a confusing "no such file" error, or, when the step is a guard allowed to soft-fail, the guard never runs and the problem it existed to catch ships undetected.

**Fix:** add the exact script path to that job's `sparse-checkout` list in the same change that makes a step call it (see the rule in [SKILL.md](../SKILL.md)).

### podman load exits 125 (all GUI suites fail at "Load runner container into VM")

**Root cause:** `bluefin-test` lacks `/etc/subuid`/`/etc/subgid` entries. The Fedora 44 runner base image has a layer with `gid=12` (mail group) for `/var/spool/mail`. Rootless podman can't map this gid without subgid entries.

**Evidence:** Look for `lchown /var/spool/mail: invalid argument` in the "Load runner container into VM" step log.

**Fix:** The `e2e.yml` "Load runner container into VM" step now adds the entries and runs `podman system migrate` before loading. If you see this on an older branch, cherry-pick PR #224.

### "GNOME Shell not responding", or a GUI shard cancelled after two hours

**Root cause:** GNOME Shell in the VM stopped answering D-Bus. behave then hangs with no output until the job timeout, which also loses `results.json`, and the `v1` gate reports `cancelled` (#1716).

**Evidence:** `Shell.Eval check N: Error: Timeout was reached` five times in the "Install Python test stack" step. Before emitting the error and exiting 1, `scripts/wait_shell_eval.sh` prints the frozen `gnome-shell` thread list (`ps -L`), aborts it with `SIGABRT`, waits up to one minute for `systemd-coredump`, and prints `coredumpctl info` thread stacks under `== gnome-shell <pid> threads ==` and `== gnome-shell <pid> stacks ==` (#1735). Because the end-of-run QEMU screenshot is captured after this step and the Shell has been aborted, that screenshot will no longer show the frozen desktop.

**Fix:** Inspect `== gnome-shell <pid> stacks ==` in the "Install Python test stack" log to distinguish a known deadlock (such as the gjs/GSettings freeze in `projectbluefin/utah#2361`) from a new freeze, then re-run the failed job; if it repeats on the same image digest, the image's GNOME Shell is at fault. A Shell that answers with an error (such as `(false, '')`) is never aborted and only logs a warning.

### behave crashes with PermissionError: [Errno 13] at ''

**Root cause:** Python 3.14 sets `sys.executable = ''` inside podman containers with `--pid=host`. Old `behave_retry.py` passed `sys.executable` directly to `subprocess.run`.

**Evidence:** Traceback in the "Run behave suite" step log ending at `subprocess.run(['', '-m', 'behave', ...])`.

**Fix:** `_find_python()` in `tests/shared/behave_retry.py` resolves a real interpreter via `shutil.which`. If you see this, the tests are being checked out from `main` (which lacks the fix) rather than the fix branch. Check `test_ref` in the run inputs.

### behave crashes with gi.RepositoryError: Typelib file for namespace 'xlib' not found

**Root cause:** `gobject-introspection` is not installed in the runner container. Fedora 44 + `--setopt=install_weak_deps=0` skips it even though `python3-gobject` depends on it weakly.

**Fix:** Rebuild the runner container after adding `gobject-introspection` to `container/Containerfile.runner`. Dispatch `build-runner.yml` to push a new `ghcr.io/projectbluefin/testsuite:runner`.

### qecore-headless exits with "pgrep: command not found"

**Root cause:** `procps-ng` is not in the runner container.

**Fix:** Same as above — add `procps-ng` to `Containerfile.runner` and rebuild.

### All AT-SPI calls silently fail / KeyError('XDG_SESSION_TYPE')

**Root cause:** `XDG_SESSION_TYPE` and `XDG_SESSION_DESKTOP` are not forwarded to the podman container. qecore-headless can't read them from `/proc/<pid>/environ` inside the container (permission denied), so it enters `__unavailable__` mode.

**Fix:** Add `-e XDG_SESSION_TYPE=wayland -e XDG_SESSION_DESKTOP=gnome` to the `podman run` call in `e2e.yml`, and write those same vars into `/tmp/session.env` before starting the container.

### Tests always run from main regardless of dispatched branch

**Root cause:** `github.ref_name` inside a `workflow_call` reusable workflow always resolves to the default branch (`main`). If `e2e.yml` uses it directly as the test checkout ref, it always pulls from `main`.

**Fix:** Pass `test_ref` through the `workflow_dispatch` caller (`manual.yml` or another wrapper) using `github.ref_name` on the **workflow_dispatch** side (where it correctly reflects the dispatched branch), then forward it as an input to `e2e.yml`. Inside `e2e.yml`, the checkout must use `inputs.test_ref` directly — never `github.ref_name`. See ops.md "test_ref and github.ref_name" for the exact pattern.

### Install OCI image fails: "root partition 3 has type <none>"

**Root cause:** the runner's Ubuntu release, not the image and not a timing race (#1123). bootc 1.17+ (Dakota since 2026-11-01) reads the new root partition's DPS type through `lsblk` after `sfdisk`. On `ubuntu-26.04` runners, which `ubuntu-latest` became on 2026-11-09, it gets no type every time and bootc aborts before writing anything. On `ubuntu-24.04` the same image installs.

**Evidence:**
- Image `sha256:c10a8b18…` installed on `ubuntu-24.04` (gate run 42479593163, 2026-11-08) and failed on `ubuntu-26.04` (run 42908422162, 2026-11-10).
- Every `v1` gate boot since the switch failed all 3 install attempts identically (for example run 42807521428).
- Mounting the host's `/run/udev` into the install container did not help (run 42905999048).

**Fix:** the VM jobs (`e2e.yml` test job, `startup-qualification.yml`) run on `ubuntu-24.04` instead of `ubuntu-latest`, as `iso-validation.yml` already does. Lift the pin once the install works on 26.04. Separately, the "Install OCI image and configure disk" step in `e2e.yml` retries `bootc install to-disk` (3 attempts) whenever no ostree deployment was written, and fails with a `bootc install wrote no deployment` annotation naming the image and bootc's `error:` line if every attempt fails. Do not retry when the deployment *was* written: `bootupd is required for ostree-based installs` (bootc 1.17+ with `--bootloader systemd`) is the expected late bootloader failure, and direct kernel boot continues past it.

### SSH never became ready

Check the serial log artifact. Common causes:
- ostree deployment missing: `bootc install` exited before writing layers on every attempt (look for the `bootc install wrote no deployment` annotation in the install step; it quotes bootc's error)
- Kernel args wrong: `root=UUID=…` mismatch — verify `ROOT_UUID` in the install step output
- SELinux denial: the guest boots enforcing. Check `results/selinux/` in the results artifact and the serial log for `avc:  denied`; an unlabeled harness file means the install step's labeling missed it. See [selinux-enforcing.md](selinux-enforcing.md)

### GNOME session did not start

Check the serial log for GDM/systemd errors. Common causes:
- `gnome-ponytail-daemon` missing from the image
- GDM failing due to a missing display driver (virtio-gpu should always work)

The "Wait for GNOME session" step runs `journalctl -u gdm --no-pager -n 50` on timeout — look for that in the step output.

### behave: UndefinedStep

The testsuite is checked out sparse (`tests/<suite>` + `tests/shared` only). If the suite imports from a path outside those two directories, the copy will be incomplete. Verify the suite's `environment.py` imports.

### Timeout (120 min job limit)

The install + configure step is the heaviest (~10–15 min depending on image size). OCI layer caching should remove most repeat pull time; if jobs still hit the 120-minute limit, reduce suite scope or check for unusually large uncached images.

### A pinned dconf value no longer matches the image

**Root cause:** the image intentionally changed the shipped value — for example, dakota#2059 removed an invalid `/usr` filesystem grant and common#1851 switched the Documentation command to Flatpak file forwarding so Papers can read the PDF through the document portal. A stale expected value can fail even though the image matches its source. This is not a VM flake or an image regression to quarantine.

**Evidence:** `dconf key ... mismatch: expected '...', got '...'` where the actual value matches the dconf file shipped by the image (check that source and its recent changes at the failing image revision).

**Fix:** update the expected value to what the image ships and cite the source change in a scenario comment. The check still proves the dconf wiring, so do not quarantine or raise a timeout.

## dconf local.d overrides and test interference

**Pattern**: The E2E VM setup writes `allow-extension-installation=true` to
`/etc/dconf/db/local.d/00-ci-testing` so its `unsafe-mode@bluefin-test`
extension can be enabled after the GNOME session starts. The dconf profile
shipped by bluefin images is:
```
user-db:user
system-db:local
system-db:site
system-db:distro
```

`local` has higher priority than `distro`. Never write
`org.gnome.shell enabled-extensions` into `local.d/00-ci-testing`: it would
replace the image's default extensions, leaving Bluefin extension tests in
`INITIALIZED` or uninstalled states. Enable `unsafe-mode@bluefin-test` with
`gnome-extensions enable` after the session starts so it is added in the user
database without replacing the image default.

**Fix for tests checking distribution defaults**: Use `Gio.Settings.get_default_value()` which reads the compiled gschema default, bypassing ALL dconf databases:
```gherkin
* Run SSH command: "python3 -c \"import gi; gi.require_version('Gio','2.0'); from gi.repository import Gio; v = Gio.Settings.new('org.gnome.shell').get_default_value('enabled-extensions'); print(v.unpack() if v else [])\""
* Last command output contains "custom-command-list@storageb.github.com"
```

**When to use `gsettings get` vs `get_default_value`**:
- `gsettings get`: tests the EFFECTIVE value (what a real user sees). Affected by `local.d` CI overrides.
- `get_default_value`: tests whether the DISTRIBUTION ships a default. Immune to CI overrides.
- Use `gsettings get` for tests of locked keys (in `distro.d/locks/`) — locked keys aren't overridable by `local.d`.

**Key written by local.d/00-ci-testing**:
- `org.gnome.shell allow-extension-installation` = `true`

---
## Dashboard Static-Site Compilation and Path Robustness

**Pattern**: Python helper scripts (such as `compile_data.py`) executed from repository root inside GitHub Actions, but developed locally inside subdirectories, must resolve their base directories dynamically relative to `Path(__file__)` rather than hardcoding relative string paths like `./raw-runs`. This avoids directory execution discrepancies between local and CI environments.

**Pattern**: In Astro static sites, using `import.meta.glob('../data/runs/*.json', { eager: true })` to load detailed raw JSON files at build-time allows robust, offline-safe compilation of metrics, sparklines, and broken scenario aggregations directly from logs, entirely removing runtime client-side fetch or API performance overhead.

## `atspi_tree.txt` is missing from the artefacts

Artefact paths come from `tests/shared/results_dir.resolve_results_dir(context)`, which
resolves behave userdata `results_dir` first, then `TESTSUITE_RESULTS_DIR`, then the
`/tmp/results` default. `timing.py`, `screenshot.py`, `kde_faillog.py` and the AT-SPI tree
dump all route through it, so a run with an overridden results dir keeps its artefacts
together. A hardcoded `/tmp/results` literal writes outside that directory and the file
never reaches the uploaded artefact.

This fails silently: both `after_all` tree-dump sites sit inside `except Exception: pass`,
so a broken path or a missing import surfaces as "no `atspi_tree.txt`" and nothing else.
`tests/unit/test_suite_environment_contract.py` guards it by asserting no `after_all`
contains a `/tmp/results` literal. Resolve the directory once and reuse it for both the
existence check and the write.

## Scenario timing and SLA reporting contract

`tests/shared/timing.py` appends scenario run metrics to `timings.jsonl` in the results
directory. The `gnome-e2e` composite action reads back `results/timings.jsonl` to report SLA
violations in job summaries.

- SLAs are defined solely via scenario tags matching `@sla_<n>s` (e.g. `@sla_10s`).
- Scenarios without an `@sla_<n>s` tag do not have a default SLA (`sla_s: null`) and do not violate.
- Violations are reported and surfaced as warnings in CI summaries; they do not fail the scenario run directly.
- Strict gating is driven by the `results-timing` recipe in `Justfile` checking `TIMING_SLA_STRICT=1` (exiting 1 on violations), not by module-level constants in `timing.py`.
- `tests/unit/test_timing_contract.py` validates that all keys consumed by the action summariser and the `results-timing` recipe in `Justfile` are produced by `timing.py:record_end` and ensures unconsumed public configuration constants are not added to `timing.py`.


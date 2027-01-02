---
name: inputs-outputs
description: "Workflow inputs, outputs, artifacts, and screenshot handling."
metadata:
  type: reference
  audience: agents
  maturity: stable
---
# Inputs Outputs

## Flatpak cache pattern for Bluefin, Utah, and Dakota suites

`e2e.yml` masks `flatpak-preinstall.service` in `KERNEL_ARGS`, so CI first boot never waits on the image's bulk Flathub pull. For Bluefin, Utah, and Dakota suites (including `common`; skipped for `lifecycle` and `chairlift`), `e2e.yml` caches a **user** Flatpak repo of the apps listed in `flatpak-app-list.txt` on the GHA runner and injects it over SSH after the desktop session is up:

1. Add the manifest file (currently `flatpak-app-list.txt`) to the sparse checkout, or both `hashFiles()` and SCP will miss it.
2. Cache `${GITHUB_WORKSPACE}/.flatpak-cache-home/.local/share/flatpak` with `actions/cache`.
3. On a miss, run `flatpak install --user --no-deploy ...` on the runner to download refs/runtimes without deploying them.
4. Copy that repo into the VM, then deploy missing apps system-wide with `sudo flatpak install --system --sideload-repo=<copied repo> ...`, falling back to a normal pull only if the cache is incomplete.

Do **not** preload these apps on other image families (such as `gnomeos`) or in `lifecycle`/`chairlift`: that mutates coverage instead of testing what those images actually ship as booted.
## Screenshots and GHCR artifacts

Every e2e run produces a desktop screenshot at end-of-run as visual proof of a working GNOME session.

### Desktop screenshot — two capture paths

**Primary path (in-VM):** `take_fastfetch_screenshot()` is called in `after_all` for every GUI suite. When `_IN_CONTAINER` is `True`, it probes the VM over SSH for `ghostty`, launches `ghostty -e bash -c 'fastfetch; sleep 15'` detached with `source /tmp/session.env`, captures via `take_screenshot('fastfetch', context)` (`grim` / `gnome-screenshot` / `gdbus`), and terminates the remote PID. If `ghostty` is absent or fails to launch, it emits a `::warning::` and falls back to `take_screenshot('desktop_fallback', context)` so degraded captures are never disguised as `fastfetch`. The OCI artifact carries `io.github.projectbluefin.screenshot_mode=fastfetch|desktop_fallback|upgrade|migration` (and `e2e.yml` also pushes an immutable `digest-<12-hex>-<suite>` tag when `BASE_IMAGE` includes `@sha256:...`).

**Fallback path (QEMU monitor screendump):** If no in-VM screenshot lands (behave crashed, container never started, AT-SPI unavailable), `e2e.yml` captures the QEMU VGA framebuffer directly via the monitor socket at `/tmp/qemu-monitor.sock`. QEMU maintains this framebuffer internally even with `-display none` because mutter uses bochs-drm (card1) as the KMS device, which maps to the VGA framebuffer. The screendump is converted PPM→PNG via Python stdlib (`tests/shared/qemu_screendump.py`).

If **both** paths fail (QEMU monitor socket missing or empty framebuffer), the "Promote desktop screenshot" step fails loud — a missing screenshot from a non-`common`/non-`lifecycle` suite raises an `::error::` annotation and exits `1`, not a silent pass. (The step itself carries `continue-on-error: true` and no later step reads `steps.desktop-screenshot.outcome`, so today that annotation marks the run without turning the job red — see [Screenshot gate failure visibility](#screenshot-gate-failure-visibility).) **Exception:** an all-skipped suite (`passed == 0 and failed == 0 and skipped > 0`, e.g. `smoke-firefox` on a Flatpak-only-Firefox image) has no desktop to capture; `scripts/all_skipped.py` detects this and the step passes gracefully instead of erroring. See [All-skipped suites](#all-skipped-suites).

### Desktop screenshot distribution

After the behave suite finishes, `take_fastfetch_screenshot()` is called in `after_all` for every GUI suite. The screenshot is taken in-VM via AT-SPI/Wayland. If `after_all` was not reached (e.g. the runner container failed to start), the GHA runner falls back to a QEMU monitor screendump: `sudo python3 tests/shared/qemu_screendump.py` sends a `screendump` command to `/tmp/qemu-monitor.sock` (opened at QEMU boot) and converts the PPM output to PNG using the Python stdlib. The "Promote desktop screenshot" step annotates `::error::` and exits `1` if neither source produces a file — because the step sets `continue-on-error: true`, the missing artifact is logged loudly but the job continues, signalling that the container never loaded or behave exited before `after_all` (see [Screenshot gate failure visibility](#screenshot-gate-failure-visibility)). **Exemptions:** the gate only applies to suites outside `SUITE_DIR` `common` and `lifecycle` — those two skip the check entirely. **Exception:** within the gated suites, an all-skipped suite (`scripts/all_skipped.py` exits `0` when every scenario was skipped) is treated as a graceful pass rather than a missing artifact.

## All-skipped suites

A suite where **every** scenario is skipped — no pass, no fail — has no desktop
screenshot to capture, yet the "Promote desktop screenshot" step treats a
missing screenshot as a hard error for non-`common`/non-`lifecycle` suites. This
matters for `smoke-firefox`: the shard runs only `tests/smoke/features/firefox.feature`,
whose sole scenario skips when the image ships Firefox as a Flatpak only
(`firefox app is not installed in this image`). behave already exits `0` for such
a run, so the missing screenshot is a graceful pass, not a container that failed
to load.

The gate tolerates this in `e2e.yml`'s "Promote desktop screenshot" step via
`scripts/all_skipped.py`, which exits `0` when `count_scenarios()` reports
`passed == 0 and failed == 0 and skipped > 0` and `1` otherwise (an empty or
unrun report is never a graceful pass — `passed == skipped > 0` must not slip
through). The step consults it **only** for non-`common`/non-`lifecycle` suites
— the exempt suites never run the guard, so they cannot pick up its
annotations — and an all-skipped suite logs `All scenarios skipped — no
screenshot required, gate passes` instead of `::error::`, while the downstream
"Push desktop screenshot to GHCR" step stays skipped (`found=false`). The
invocation redirects only the guard's **stderr** to `/dev/null` (`2>/dev/null`);
everything `scripts/all_skipped.py` prints — the
`Suite breakdown: passed=… failed=… skipped=…` line and its `::error::` reasons —
goes to stdout and therefore does reach the job log. Reproduce the same output
locally with `python3 scripts/all_skipped.py results/results.json` against the
run's `e2e-results-*` artifact.

### `results/failed_setup.txt` — the harness-failure veto

An all-skipped suite and a suite whose `before_all` blew up look identical in
`results.json`: both report `passed=0 failed=0 skipped>0`, and in the broken case
`after_all` returns early so no in-VM screenshot is taken either. Without a
tiebreaker the guard would convert every harness failure into a green gate.

The tiebreaker is `results/failed_setup.txt`. Every `before_all` that records a
setup failure writes it through `tests/shared/failed_setup.py`
(`record_failed_setup()` sets `context.failed_setup` and writes the marker;
`write_failed_setup_marker()` is for the call sites that must set the attribute
themselves, such as smoke's qecore `SystemExit` path and KDE's
`context.kde["failed_setup"]`, or must leave it unset, such as dx, whose
`@plain_ssh` scenarios still run when the desktop does not start). The marker
lands in the resolved results dir
(`resolve_results_dir()` → `/tmp/results`), which `e2e.yml` bind-mounts or `scp`s
back to the runner's `results/`.

`scripts/all_skipped.py` checks the marker **first** and exits `1` with
`::error::Harness before_all setup failed: results/failed_setup.txt` when it
exists, so a harness failure never passes the screenshot gate. Add new
`context.failed_setup` assignments only through the shared helper — a bare
assignment silently re-opens this hole.

### Screenshot gate failure visibility

The "Promote desktop screenshot" step is declared `continue-on-error: true`, and
nothing downstream reads `steps.desktop-screenshot.outcome`. Its `exit 1`
therefore produces an `::error::` annotation and a red step, but the job itself
still reports success. Treat the annotation as the signal; if the gate must
become a hard job failure, that is a CI-interface change and needs a human
decision (see `docs/skills/meta/human-gates/SKILL.md`).

This mirrors `scripts/assert_passed.py` (the false-*green* backstop):
both are small `results.json` guards with a testable pure function, a `main()`,
and unit tests in `tests/unit/`. `count_scenarios()` is reused rather than
re-derived — never compute `passed` by subtraction, which scores
`undefined`/`untested` as passing. `scripts/all_skipped.py` must stay listed in
the `Checkout testsuite` sparse-checkout block (it is) or it will not exist at
runtime.

The screenshot is:

1. Uploaded to the `e2e-results-*` artifact (as `desktop_screenshot.png` or `screenshot_<suite>_fastfetch_endofrun.png`)
2. Rendered inline in the **GitHub Actions job summary**
3. Pushed to GHCR as an OCI artifact:

| Tag | Meaning |
|-----|---------|
| `ghcr.io/projectbluefin/testsuite/desktop-screenshot:<suite>-latest` | Shared by every image running the suite; last writer wins |
| `ghcr.io/projectbluefin/testsuite/desktop-screenshot:<slug>-<suite>-latest` | Latest per-image and suite tag, e.g. `bluefin-testing-smoke-latest` — used by publish-to-pages |
| `ghcr.io/projectbluefin/testsuite/desktop-screenshot:<short-sha>` | Shared by runs with the same caller commit, regardless of image or suite; last writer wins |

The short-SHA tag is **not immutable**: reruns and parallel image or suite jobs can
overwrite it. In particular, the scheduled Dakota and Utah chairlift jobs share
both the short-SHA and `chairlift-latest` tags. Use the per-image tag when the
image matters; even that tag is last-writer-wins for concurrent runs or shards
of the same image and suite. The workflow's job summary uses the same labels as
this table — the per-image tag is preferred, and the suite and short-SHA tags are
marked last-writer-wins — so never treat any job-summary tag as image-specific or
historical.

**No `:latest` tag is pushed.**

Pull the latest screenshot locally:
```bash
oras pull ghcr.io/projectbluefin/testsuite/desktop-screenshot:bluefin-testing-smoke-latest
```

### E2E summary heading

The summary heading omits the desktop and GNOME version entirely (`E2E Results ({suite})`), matching `.github/actions/gnome-e2e/action.yml`. gnomeos tracks the current GNOME release and flips versions (50 → 51), so a pinned number goes stale, and the `e2e` job also runs KDE suites. Do not re-insert a desktop name or GNOME release number into it.

### gh-pages screenshot publishing

**Architecture: schedule-based polling, not workflow_run.**

`workflow_run` only fires for workflows running in the **same repository**. When consumer repos (bluefin, bluefin-lts, dakota) call `e2e.yml` via `workflow_call`, the run is recorded in the **caller's** repo — testsuite's `workflow_run` never fires. The metadata-artifact handoff approach is dead for cross-repo calls.

The working approach:

1. **`e2e.yml` pushes a slug-specific GHCR tag per run**:
   ```
   ghcr.io/projectbluefin/testsuite/desktop-screenshot:<slug>-<suite>-latest
   ```
   Slug derivation: canonically owned by `scripts/image_slug.py` (`get_image_slug()`).
   Strips registry host (e.g. `ghcr.io`, `quay.io`, `docker.io`, `localhost:5000`) and org/namespace,
   folds remaining `/`, `:`, and `@` into `-`, and sanitizes to the OCI tag charset (`[a-zA-Z0-9_.-]`).
   Handles digest-pinned refs (`bluefin@sha256:...` → `bluefin-sha256-...`), non-GHCR registries (`quay.io/.../silverblue:44` → `silverblue-44`), and nested paths (`subgroup/bluefin:latest` → `subgroup-bluefin-latest`).
   A ref carrying both a tag and a digest keeps only the tag (`dakota:testing@sha256:...` → `dakota-testing`): the v1 gate in `update-v1-tag.yml` boots tag@digest refs, and its captures must land on the stream tag `publish-to-pages.yml` pulls, not on a per-digest tag nothing reads.
   In `e2e.yml`, `Capture boot time` and `upload-screenshot` derive via `scripts/image_slug.py "${BASE_IMAGE}"`, and `Write job summary` consumes `steps.upload-screenshot.outputs.image_slug` with fallback to `get_image_slug()`.
   Example: `ghcr.io/projectbluefin/bluefin:testing` → `bluefin-testing-smoke-latest`

   **SCREENSHOT_SUITE normalization:** smoke sharding pushes `SCREENSHOT_SUITE=smoke` for both
   `smoke-a` and `smoke-b`. The GHCR tag is always `{slug}-smoke-latest`, never `{slug}-smoke-a-latest`.
   If you add new shards, update the `SCREENSHOT_SUITE` normalization block in e2e.yml and keep
   `SUITES=(smoke common vanilla-gnome)` in `publish-to-pages.yml` unchanged.

   The tag is annotated with `io.github.projectbluefin.run_id` and `io.github.projectbluefin.caller_repo` for JSONL traceability.

2. **`publish-to-pages.yml` runs on a 6-hour reconciliation schedule** (+ `repository_dispatch` `e2e-published` and `workflow_dispatch`). Before installing Node or building Astro, it runs `oras resolve` on the tracked GHCR tags and compares against `screenshots/.digests.json` on `gh-pages` — scheduled no-op runs short-circuit in ~5 seconds. It pulls the known slug-specific tags directly from GHCR (no metadata artifacts, no cross-repo auth), reads `run_id` and `caller_repo` from OCI manifest annotations via `oras manifest fetch`, and deploys `gh-pages` as a single-commit orphan branch so binary PNGs do not accumulate unbounded git history.

Known slugs hardcoded in `publish-to-pages.yml`:
```bash
SLUGS=(bluefin-testing bluefin-lts-testing dakota-testing utah-testing)
SUITES=(smoke common vanilla-gnome)
```
Add new slugs here when the fleet grows. The workflow holds the list three times; `test_publish_to_pages.py` fails if they differ. Before adding a slug, check that the image's own post-build run writes `<slug>-smoke-latest`: a caller that passes a digest-only ref writes per-digest tags instead, and the page would show whatever old result the stream tag still holds. Utah's results come from builds tested before promotion to `:testing`, so don't describe them as the released build. **Do not add `dx`, `developer`, or `lifecycle` to SUITES** — these suites are not tracked by publish-to-pages (dx/developer run on gdx images not in the SLUGS list; lifecycle is a migration workflow with no desktop screenshots).

**Dashboard source of truth:** The QA dashboard is now a modern Astro static-site project located in the `dashboard/` directory on `main`. Every run of the scheduled `publish-to-pages.yml` workflow checks out the repository, pulls the latest test results and screenshots from GHCR, parses/converts behave logs, aggregates historical statistics, compiles Astro to static HTML, indexes the entire site with Pagefind, and deploys it natively to GitHub Pages.

Never edit files on the `gh-pages` branch directly—always make edits inside the `dashboard/` directory on `main`.

Stable URL format uses the normalized screenshot suite name, so sharded runs
such as `smoke-a` and `smoke-b` both link to the shared `smoke` screenshot:
```text
https://projectbluefin.github.io/testsuite/screenshots/{slug}-{screenshot_suite}-latest.png
```

The historical runs are compiled and indexed natively at `https://projectbluefin.github.io/testsuite/`.

### Flatpak screenshot gallery

Set `screenshot_flatpaks` to capture per-app screenshots useful for app authors:

```yaml
uses: projectbluefin/testsuite/.github/workflows/e2e.yml@main
with:
  image: ghcr.io/projectbluefin/bluefin:testing
  suites: smoke
  screenshot_flatpaks: "org.gnome.Calculator,io.github.kolunmi.Bazaar"
```

Each app is launched, held for 3 seconds, then captured. Results pushed to:
`ghcr.io/projectbluefin/testsuite/desktop-screenshot:flatpak-<slug>-latest`

See [`docs/flatpak-screenshots.md`](../../../flatpak-screenshots/SKILL.md) for full documentation.

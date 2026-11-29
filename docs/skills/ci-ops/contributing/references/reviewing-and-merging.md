---
name: reviewing-and-merging
description: "Detailed guidance for testsuite contributors: load when the core contributing skill routes you here."
metadata:
  type: reference
  audience: agents
  maturity: stable
---

# Reviewing PRs before merging

## Reviewing PRs before merging

Before enqueuing any PR, read the diff (`gh pr diff <N> --repo projectbluefin/testsuite`). Check:

1. **Correctness** — step names in `.feature` files have matching `@step` implementations; new steps don't duplicate existing ones.
2. **Not superseded** — compare the PR's changes against `git show origin/main:<file>` for each modified file. If the core change is already in main (landed via another PR), close the PR with a comment explaining which commit superseded it.
3. **Contributor PRs** — check `maintainerCanModify` before deciding to fix vs close:
   ```bash
   gh pr view <N> --repo projectbluefin/testsuite --json maintainerCanModify,headRepositoryOwner,headRefName
   ```
   If `maintainerCanModify: true`, check out and push fixes directly to the contributor's branch rather than opening a new PR.

### Resolving count conflicts when rebasing

Scenario PRs no longer touch the counts, so only a count-refresh PR should hit this conflict. Never merge the numbers by hand: take `main`'s version of the generated block and the `docs/qa-review.md` recount line, rebase, run `python3 scripts/update_coverage_snapshot.py`, and copy its totals into the recount line. If a scenario PR conflicts here, drop its change to the block and the recount line. See [shared-count-docs.md](shared-count-docs.md).

### Merge queue dependency ordering

If PR B depends on step functions added by PR A (e.g. B's `.feature` uses `Switch to migration target` defined in A's `steps.py`), enqueue A first. The merge queue tests each entry against all preceding entries in the queue, so B will see A's steps in CI even before A merges to `main`.

Corollary: do not close or skip enqueuing a "dependency" PR just because its CI ran against an older `main` — re-enqueue both in order.

## Merging PRs — the effective gate

**The gate to apply:**

1. **GitHub Actions CI green** — the five required checks below.
2. **Human approval to merge.** Merging is a human gate; an agent prepares the
   PR and asks. See `docs/skills/meta/human-gates/SKILL.md`.
| Check | Workflow | Trigger |
|---|---|---|
| `Lint & syntax` | `pr-validate.yml` | `pull_request`, `merge_group`, `push: main` |
| `Behave dry-run` | `pr-validate.yml` | same |
| `Quarantine age` | `pr-validate.yml` | same |
| `pytest` | `unit-tests.yml` | `pull_request`, `merge_group`, `push: main` |
| `docs-validate` | `docs-validate.yml` | `pull_request`, `merge_group`, `push: main` |

These are the required status checks configured on the `main — merge queue`
repository **ruleset** (which also enables the merge queue, squash method, and
`ALLGREEN` grouping). `gh api repos/projectbluefin/testsuite/branches/main/protection`
returns `404 Branch not protected` — expected, because the configuration lives
in a ruleset. Verify with `gh api repos/projectbluefin/testsuite/rulesets`.

Once CI is green and a human has approved, enqueue with:

```bash
gh pr merge <NUMBER> --repo projectbluefin/testsuite --squash --auto
```

The `--auto` flag enqueues the PR; the merge queue re-runs the required checks
on the merge commit and lands to `main` automatically on green. Do not attempt
`--admin` bypasses.

**Counted-evidence rule for token plumbing.** Token-like strings are redacted in
command and log output, so you can never confirm an `Authorization` header by
reading it — a working header and an uninterpolated placeholder look identical.
Compare occurrence counts against a known-working file instead:

```bash
grep -c GITHUB_TOKEN <template>.yaml   # must match the working reporter's count
```

A template that defines the token but never interpolates it into the request
shows a lower count than the reference. Counts survive redaction; rendered text
does not.

## Dependency updates (Renovate / mergeraptor)

Dependency updates for this repo and `projectbluefin/bluefin` are managed by Renovate (bot login: `app/mergeraptor`). No manual action is required from agents.

**Automerge policy (configured in `renovate.json`):**

| Update type | Action |
|---|---|
| `digest`, `pin`, `patch`, `minor` | Automerged when CI passes (squash) |
| Third-party GitHub Actions (not `projectbluefin/**`) | Same, but only once the release is 3 days old (`minimumReleaseAge`) |
| KDE runner Python pins | Wait until the release is 3 days old, like third-party Actions (#1447) |
| `major` | Opens a PR — requires manual review |

Action bumps in the three release workflows (`e2e.yml`, `build-runner.yml`, `build-kde-runner.yml`) arrive in their own PR, "release workflow action pins". The hive merges a pure pin bump to those files without a person (its pin-only exception) only when the PR touches nothing else. The VM jobs' `runs-on: ubuntu-24.04` pin is excluded from major runner updates (#1131).

That PR and the grouped actions bump can mention the same digest, so the human-merge-paths rule sets `commitMessageSuffix` to `"(human-merge workflows)"`. Renovate appends it to the commit message and PR title, which keeps the two distinguishable in the PR list (#1438). `tests/unit/test_renovate_config.py` fails if the suffix is missing or empty.

**Python requirements files:** Renovate's `pip_requirements` manager only reads files matching its default pattern `(^|/)[\w-]*requirements([-._]\w+)?\.(txt|pip)$`. A hyphen after the first suffix character breaks the match, so `container/requirements.kde-runner.txt` is listed explicitly under `pip_requirements.managerFilePatterns` in `renovate.json` (#1240). Add any new requirements file whose name falls outside the default pattern there too; `tests/unit/test_renovate_config.py` fails if a `container/requirements*.txt` file is not matched.

Bumps to `container/requirements.kde-runner.txt` wait until the PyPI release is three days old, the same window third-party Actions get (#1447). Renovate proposed lxml 6.2.1 about three hours after PyPI published it, before every wheel had been uploaded, and the runner build failed. The wait is scoped to pip, so the runner's base-image digest in `container/Containerfile.kde-runner` still bumps without delay.

**Triggering Renovate manually** (e.g. after config changes):

1. Open the [Dependency Dashboard](https://github.com/projectbluefin/testsuite/issues) issue (titled "Dependency Dashboard")
2. Check the **"rebase all open PRs"** checkbox — Renovate will pick up the updated config and rebase all open dep PRs

Or edit the checkbox directly via gh:
```bash
gh issue view <dashboard-issue-number> --repo projectbluefin/testsuite --json body --jq '.body' | \
  sed 's/ - \[ \] <!-- rebase-all-open-prs -->/ - [x] <!-- rebase-all-open-prs -->/' | \
  gh issue edit <dashboard-issue-number> --repo projectbluefin/testsuite --body-file -
```

**bluefin-specific:** `renovate.json` in `projectbluefin/bluefin` sets `"baseBranches": ["testing"]` — all Renovate PRs there target the `testing` branch, not `main`.

## After the PR merges

- If you changed `docs/qa-review.md`, verify the scenario count is still accurate
- If you resolved a `@future` scenario, confirm `just list-stubs` no longer lists it
- If you added a new operational gotcha to `docs/skills/ci-ops/ops/SKILL.md`, check `docs/SKILL.md`'s rules section doesn't already cover it (avoid duplication)

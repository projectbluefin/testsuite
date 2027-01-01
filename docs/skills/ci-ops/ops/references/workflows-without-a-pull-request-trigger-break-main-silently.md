---
name: workflows-without-a-pull-request-trigger-break-main-silently
description: "Deep dive: workflows with no pull_request trigger break main silently"
metadata:
  type: reference
  audience: agents
  maturity: stable
  context7-sources:
    - /actions/checkout
---
# Workflows Without A Pull Request Trigger Break Main Silently

## Dashboard incident: a dependency update broke publishing after merge

Before the dashboard had a pull request build, an automated dependency update
changed the TypeScript version without updating the lockfile. The PR checks
passed, and the publish workflow failed at `npm ci` after the merge (issue #1232).
PR #1236 added `dashboard-build.yml` to catch this earlier. It runs `npm ci` and
`npm run build` on every pull request targeting `main`.

`publish-to-pages.yml` builds and deploys the dashboard on a schedule, on
pushes to `main` that change `dashboard/**`, on manual runs
(`workflow_dispatch`), and on `repository_dispatch` events of type
`e2e-published`. Pull request builds run in `dashboard-build.yml` and do
not deploy.

**Rule: when a workflow validates an artifact that PRs can break, it needs a
PR-triggered counterpart.** Otherwise its first red run is on `main`, after the
breaking change is already merged. Either add `pull_request` (with the same paths
filter) to the workflow, or run an equivalent build in a separate PR workflow. Check
this whenever you add a schedule-only or push-only workflow, and whenever you add a
new buildable artifact directory to the repo.

The corollary applies to the paths filter too: a `push`-on-`main` trigger scoped to
`dashboard/**` does not fire when the break comes from a lockfile or config file
outside that path.

## Workflows must list themselves in their paths filter

A paths filter that scopes a workflow to `container/Containerfile.runner` does not
fire when the change is to `.github/workflows/build-runner.yml` itself — the workflow
that owns the build step. The same blind spot applies to `pull_request.paths`: an
editing-only PR (for example, a docker-action SHA bump) merges fully green because
no build job ever ran. Mirror the file under `.github/workflows/` so edits to the
workflow itself are build-validated, the same way the artifact source is:

```yaml
on:
  push:
    branches: [main]
    paths:
      - container/Containerfile.runner
      - .github/workflows/build-runner.yml
  pull_request:
    branches: [main]
    paths:
      - container/Containerfile.runner
      - .github/workflows/build-runner.yml
```

`build-kde-runner.yml` already does this. `build-runner.yml` did not (issue
`#939`); the asymmetry is repaired in the same PR so the workflow now build-
validates edits to itself. The asymmetry between a workflow's inputs and its own
path is the easiest of these gaps to ship — check both lists every time you
touch `.github/workflows/**`.

## Triage: find the first failing run, not the newest merge

A schedule-only workflow can be red for many consecutive runs before it is noticed, so
the most recent merge is almost never the cause. Get the run history and find the
boundary between the last green run and the first red one, then diff the two commits:

```bash
gh run list --workflow "Publish QA Dashboard & Screenshots to Pages" \
  --limit 60 --json conclusion,createdAt,headSha,databaseId

# then diff the last green head against the first red head
git log --oneline <last-green-sha>..<first-red-sha>
```

The change that lands in that range is the breaking one. Reading the newest failing
log alone tells you the symptom but not which merge introduced it.

## Worked example: build-and-publish workflow gaining a PR trigger

The two runner-image workflows in this repo — `.github/workflows/build-runner.yml`
and `.github/workflows/build-kde-runner.yml` — build **and publish** an OCI image to
GHCR. Their only guard against a breaking base-image (Containerfile) digest bump was
`push` to `main` plus a weekly cron, so a `microdnf` step broken by a new fedora-minimal
digest surfaced only after merge. Issue #918.

The fix is two lines per workflow:

1. Add a `pull_request` trigger with the **same** paths filter as `push`:

   ```yaml
   pull_request:
     branches: [main]
     paths:
       - container/Containerfile.runner
   ```

2. Make the publish conditional so a PR validates the build without writing the
   mutable `runner` / `kde-runner` tag. Publish on everything **except** `pull_request` —
   `push` to `main`, the weekly `schedule`, and `workflow_dispatch` all publish, so a
   `github.event_name == 'push'` gate would silently stop the cron and manual publishes:

   ```yaml
   - name: Build and push
     uses: docker/build-push-action@<sha> # v7
     with:
       push: ${{ github.event_name != 'pull_request' }}
   ```

Any downstream step that consumes a publish artifact (e.g. the `Image digest` step that
echoes `steps.build.outputs.digest`) must be guarded with `if: github.event_name !=
'pull_request'` too, since no digest is produced on a build-only PR run. This is the
canonical shape of “PR-triggered counterpart” for a workflow that also publishes: build
on PR, push on everything else.

## Runner-image failures on main open an alert issue

A PR trigger only covers changes made through a PR. The weekly cron rebuild of
`build-runner.yml` and `build-kde-runner.yml` can still break on a new base image
or pip release with no PR in sight. `.github/workflows/ci-alert.yml` listens for
three workflows (`workflow_run`, `completed`) — the two runner builds plus
"Publish QA Dashboard & Screenshots to Pages" — and, for `push` and `schedule`
runs on `main`:

- on failure, cancellation or timeout, creates or reopens one issue per workflow,
  titled `[CI] <workflow name> failed on main`, listing the failed jobs;
- on success, closes that workflow's issue, but only when no newer `push` or
  `schedule` run of the same workflow has finished on `main`, so an older green
  run cannot close a newer alert. It compares runs, not `main` HEAD, because the
  builds are path-filtered: HEAD usually moves past the commit a build ran on.

The publish workflow cancels itself when a newer run starts (`cancel-in-progress`),
so a cancelled publish run is usually the older of two and a routine cancellation
should not open an alert. The "Check whether a newer run superseded the cancellation"
step runs only for a cancelled run and opens an alert only when no newer `push` or
`schedule` run of that workflow has started on `main`; the runner-build workflows
do not cancel, so that step is skipped for them and their behaviour is unchanged.

Both the lookup (`projectbluefin/actions/actions/find-alert-issue`, SHA-pinned to
`v1`, which also requires creator `github-actions[bot]` so an outsider issue with
the same title cannot shadow or block the alert) and the create step
(`WORKFLOW_NAME` via `env:`) build `[CI] <workflow name> failed on main` from
`github.event.workflow_run.name`, so the runner builds and the publish workflow
never share or close each other's alert. If you rename any of these workflows'
`name:`, update the `workflows:` list in `ci-alert.yml` in the same PR, or the
alert stops firing.

## Status

`build-runner.yml` and `build-kde-runner.yml` now both carry a `pull_request`
counterpart (issue #918). Check these two plus any new buildable-artifact workflow
against the rule above when editing `.github/workflows/`.

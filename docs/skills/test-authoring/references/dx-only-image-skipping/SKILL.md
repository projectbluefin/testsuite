---
name: dx-only-image-skipping
version: "1.0"
last_updated: "2026-11-29"
id: dx-only-image-skipping
one_line_purpose: Skip the dx suite's @dx_only scenarios on non-developer-edition images.
entry_point: docs/skills/test-authoring/references/dx-only-image-skipping/SKILL.md
category: test-authoring
status: active
tags: [dx, image-family, skip, developer-edition]
description: >-
  How the dx suite skips its @dx_only developer-edition scenarios on every image
  that is not a developer-edition image (name ending in -dx), so a standard image
  that ships no developer edition (for example Dakota) stays green instead of
  failing on tools it was never meant to have.
metadata:
  type: pattern
  audience: agents
  maturity: stable
---

# @dx_only Scenario Skipping On Non-Developer-Edition Images

## When to use

Use when the dx suite fails on an image that ships no developer edition (for
example `dakota:testing`), or when adding a tag that must run only on a certain
image family. The dx suite validates developer-experience tools (VS Code,
devcontainer, distrobox, Node.js, …) that only exist on a developer-edition
image, whose image component ends in `-dx` (for example `bluefin-dx`).

## Background

`tests/dx/features/dx_tools.feature` is tagged `@dx_only` at the feature level
("These scenarios are SKIPPED on standard Bluefin — DX only"), but the tag was
never enforced. Before #1335 the GUI scenarios were skipped whenever the desktop
failed to start, which hid the gap; #1335 made the v1 gate boot the dx suite on
`dakota:testing` (the only image it has) and the failures showed.

## Procedure

1. **Decide from the image name**, the way other image skips do, in
   `tests/shared/dx_image.py`:
   * `image_under_test()` reads `BASE_IMAGE` before `IMAGE` — `BASE_IMAGE` holds
     the real image when CI wraps it in a `testsuite-e2e` build. Both it and
     `image_name()` are the shared helpers from `tests/shared/image_family.py`,
     re-exported here.
   * `is_developer_edition_image(image)` returns True only when the *name*
     component ends in `-dx`. Match the name, not the full URL: the `projectbluefin`
     org must never read as a `-dx` match.
2. **Skip in `before_scenario`** of `tests/dx/features/environment.py`, reading
   the flag set in `before_all` (`context.is_developer_edition_image`), with a
   clear reason:
   ```python
   scenario_tags = set(getattr(scenario, "effective_tags", scenario.tags))
   if not getattr(context, "is_developer_edition_image", False) and "dx_only" in scenario_tags:
       scenario.skip(f"not a developer-edition image ({image_under_test(context.config.userdata) or 'unknown'})")
       return
   ```
3. **An all-skipped dx run is green only on non-developer-edition images**:
   `scripts/all_skipped.py` only relaxes the screenshot-promotion step
   (`.github/workflows/e2e.yml`). The pass/fail verdict is
   `scripts/assert_passed.py`, which fails on `passed == 0` unless it is passed
   `--allow-all-skipped`. `e2e.yml` grants that flag to the `dx` suite only when
   the image under test is not a developer-edition image (its name does not end
   in `-dx`, the same name-only rule `is_developer_edition_image` uses). On a
   `-dx` image the scenarios must run, so a full skip is a detection regression
   and must not be passed as green.
4. **Keep the failed-setup marker**: the desktop-not-starting failure (from #1335)
   still fails the job — the skip above only applies to `@dx_only` scenarios.

## Pitfalls

- Match the image *name* component, not the whole reference. `ghcr.io/projectbluefin/…`
  contains `bluefin`; a naive substring check misfires.
- Do not put this logic in `tests/shared/image_family.py` if an open PR already
  owns that file — keep concurrent PRs on disjoint files. A dedicated module
  (`tests/shared/dx_image.py`) re-exports the shared helpers and adds only the
  DX-specific `is_developer_edition_image` decision.
- The skip must read `effective_tags` when present, like the other skips, so a
  scenario's inherited feature tags are seen.

## Verification

- Unit tests in `tests/unit/test_dx_image.py` cover the decision for `dakota`,
  `utah`, `bluefin-dx`, and a composed `testsuite-e2e:run-<sha>` IMAGE whose
  `BASE_IMAGE` ends in `-dx`.
- On `dakota:testing` every `@dx_only` scenario reports skipped with the reason
  above and the dx job passes; on a `-dx` image the scenarios still run.
- `ruff check tests/ --select E,F,W --ignore E501` and `python3 -m pytest tests/unit/ -q`.

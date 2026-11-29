"""Unit tests for renovate.json: every pinned requirements file is one Renovate reads."""

from __future__ import annotations

import json
import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
CONFIG = json.loads((REPO_ROOT / "renovate.json").read_text())

# Renovate's built-in file pattern for the pip_requirements manager. Entries in
# the repo's managerFilePatterns are added to this one; they do not replace it.
DEFAULT_PIP_PATTERN = r"(^|/)[\w-]*requirements([-._]\w+)?\.(txt|pip)$"


def _pip_patterns() -> list[str]:
    extra = CONFIG.get("pip_requirements", {}).get("managerFilePatterns", [])
    for pattern in extra:
        assert pattern.startswith("/") and pattern.endswith("/"), (
            f"managerFilePatterns entry {pattern!r} must be a /regex/ so Renovate "
            "treats it as a pattern, not a glob"
        )
    return [DEFAULT_PIP_PATTERN, *(p[1:-1] for p in extra)]


def _matched(path: str) -> bool:
    return any(re.search(pattern, path) for pattern in _pip_patterns())


def test_every_requirements_file_is_managed_by_renovate():
    files = sorted(
        p.relative_to(REPO_ROOT).as_posix()
        for p in REPO_ROOT.glob("container/requirements*.txt")
    )
    assert files, "expected at least one container/requirements*.txt"
    unmanaged = [f for f in files if not _matched(f)]
    assert not unmanaged, f"Renovate's pip_requirements manager skips: {unmanaged}"


def test_kde_runner_requirements_needs_the_explicit_pattern():
    # The hyphen in ".kde-runner" stops the default pattern's \w+, which is why
    # the file needs its own managerFilePatterns entry.
    path = "container/requirements.kde-runner.txt"
    assert not re.search(DEFAULT_PIP_PATTERN, path)
    assert _matched(path)


def _rule_with_branch_prefix(prefix: str) -> dict:
    matches = [
        rule
        for rule in CONFIG.get("packageRules", [])
        if rule.get("additionalBranchPrefix") == prefix
    ]
    assert len(matches) == 1, (
        f"expected exactly one packageRules entry with additionalBranchPrefix "
        f"{prefix!r}, found {len(matches)}"
    )
    return matches[0]


def test_human_merge_workflow_rule_sets_a_commit_message_suffix():
    # The human-merge workflow bump and the grouped actions bump can carry the
    # same digest in their titles. The suffix tells the two apart in the PR
    # list (#1438). Renovate appends it to both the commit message and the title.
    rule = _rule_with_branch_prefix("human-merge-paths-")
    suffix = rule.get("commitMessageSuffix")
    assert isinstance(suffix, str) and suffix.strip(), (
        "the human-merge-paths rule needs a non-empty commitMessageSuffix so its "
        "PR title is distinct"
    )


def test_kde_runner_pip_bumps_wait_three_days():
    # lxml 6.2.1 reached the runner about three hours after PyPI published it,
    # before every wheel existed, and the build failed (#1447). Pip bumps for
    # this file follow the same three-day window as third-party Actions.
    path = "container/requirements.kde-runner.txt"
    matches = [
        rule
        for rule in CONFIG.get("packageRules", [])
        if "pip_requirements" in rule.get("matchManagers", [])
        and path in rule.get("matchFileNames", [])
    ]
    assert len(matches) == 1, (
        f"expected exactly one packageRules entry scoping {path}, "
        f"found {len(matches)}"
    )
    assert matches[0].get("minimumReleaseAge") == "3 days", (
        "KDE runner pip bumps must wait three days so PyPI has time to upload "
        "every wheel (#1447)"
    )


def test_kde_runner_base_image_is_not_held_for_three_days():
    # The three-day wait covers Python wheels, not the runner's base image: a
    # security fix to the image should not sit for days behind this rule.
    held = [
        rule
        for rule in CONFIG.get("packageRules", [])
        if rule.get("minimumReleaseAge")
        and "container/Containerfile.kde-runner" in rule.get("matchFileNames", [])
    ]
    assert not held, "the KDE runner base-image digest must not wait on minimumReleaseAge"

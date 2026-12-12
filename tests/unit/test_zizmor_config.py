"""Unit tests for .github/zizmor.yml: every moving projectbluefin/actions v1 pin is tracked."""

from __future__ import annotations

import re
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
ZIZMOR_CONFIG_PATH = REPO_ROOT / ".github" / "zizmor.yml"

# Matches SHA-pinned uses: lines targeting projectbluefin/actions with a moving
# `# v1` comment (not commented-out YAML lines).
MOVING_V1_PIN_RE = re.compile(
    r"^\s*(?:-\s*)?uses:\s*projectbluefin/actions/[^@\s]+@[0-9a-f]{40}\s+#\s*v1\b"
)
# Matches zizmor's WorkflowRule syntax with a mandatory 1-based line number.
IGNORE_RULE_WITH_LINE_RE = re.compile(r"^[^:/]+\.ya?ml:[1-9][0-9]*(?::[1-9][0-9]*)?$")


def _action_and_workflow_files() -> list[Path]:
    files: list[Path] = []
    workflows_dir = REPO_ROOT / ".github" / "workflows"
    actions_dir = REPO_ROOT / ".github" / "actions"
    for pattern in ("*.yml", "*.yaml"):
        files.extend(workflows_dir.glob(pattern))
        files.extend(actions_dir.rglob(pattern))
    return sorted(files)


def _discover_moving_v1_pins() -> dict[str, list[str]]:
    """Return mapping of `<basename>:<line>` -> list of repo-relative `path:line`."""
    pins: dict[str, list[str]] = {}
    for path in _action_and_workflow_files():
        rel = path.relative_to(REPO_ROOT).as_posix()
        for lineno, line in enumerate(path.read_text().splitlines(), start=1):
            if MOVING_V1_PIN_RE.match(line):
                key = f"{path.name}:{lineno}"
                pins.setdefault(key, []).append(f"{rel}:{lineno}")
    return pins


def _ref_version_mismatch_ignores() -> list[str]:
    config = yaml.safe_load(ZIZMOR_CONFIG_PATH.read_text())
    entries = (
        config.get("rules", {})
        .get("ref-version-mismatch", {})
        .get("ignore", [])
    )
    assert isinstance(entries, list), "ref-version-mismatch.ignore must be a list"
    return entries


def test_zizmor_ref_version_mismatch_entries_specify_basename_and_line():
    entries = _ref_version_mismatch_ignores()
    assert entries, "expected at least one ref-version-mismatch ignore entry"
    bad = [e for e in entries if not isinstance(e, str) or not IGNORE_RULE_WITH_LINE_RE.match(e)]
    assert not bad, (
        "every ref-version-mismatch ignore entry must use `<basename>:<line>` "
        f"(zizmor matches by basename, and bare filenames silence whole files): {bad}"
    )
    assert len(entries) == len(set(entries)), (
        f"duplicate entries in ref-version-mismatch.ignore: {entries}"
    )


def test_every_projectbluefin_actions_v1_pin_is_ignored_in_zizmor():
    # projectbluefin/actions moves its v1 tag on every merge. Any `# v1` pin
    # missing from .github/zizmor.yml breaks `Audit GitHub Actions` on every PR
    # as soon as the tag moves (#1603).
    pins = _discover_moving_v1_pins()
    assert pins, "expected at least one projectbluefin/actions # v1 pin in .github/"
    ignores = set(_ref_version_mismatch_ignores())
    missing = {
        key: locs for key, locs in sorted(pins.items()) if key not in ignores
    }
    assert not missing, (
        "projectbluefin/actions # v1 pin(s) missing from .github/zizmor.yml "
        f"under rules.ref-version-mismatch.ignore: {missing}"
    )


def test_zizmor_ref_version_mismatch_has_no_stale_entries():
    # Line numbers shift when workflows or actions are edited; stale entries
    # silently stop matching and fail CI on the next v1 tag move.
    pins = _discover_moving_v1_pins()
    ignores = _ref_version_mismatch_ignores()
    stale = [entry for entry in ignores if entry not in pins]
    assert not stale, (
        "ref-version-mismatch.ignore entry(s) in .github/zizmor.yml do not "
        f"match any current projectbluefin/actions # v1 pin: {stale}"
    )

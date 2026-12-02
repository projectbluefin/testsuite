#!/usr/bin/env python3
"""Tell a new extension-validation failure from one already present at v1 (testsuite#1506).

``update-v1-tag.yml`` runs ``extension-validation.yml`` for merged changes that
touch the extension-staging lane (#1218), and a failure holds ``v1``. The gate
exists to catch testsuite changes that break the lane, not an extension or a
GNOME OS build that no longer works, so when the candidate run fails the gate
runs the same profile again with the tests at the current ``v1`` (the baseline)
on the same GNOME OS build.

This script compares the two behave reports. ``v1`` moves only when every
mandatory scenario that did not pass at the candidate also did not pass at
``v1`` (fail-closed):

- a mandatory scenario that passes at ``v1`` but not at the candidate (a
  regression);
- a failed run with no mandatory scenario recorded (setup or harness failure);
- a failed run whose verdict came from outside the mandatory set (the gate
  also rejects every other non-success status, and a mandatory scenario that
  was skipped is not a pass);
- a failed job whose reports show no failing profile (behave exited non-zero
  or a later step failed);
- a missing report on either side.

The gate verdict and mandatory set come from ``scripts/extension_validation.py``,
so a status promoted out of that gate's success set is judged the same way.
Artifacts are the ``extension-validation-<profile>`` uploads from
``extension-validation.yml``; the baseline call passes
``artifact_suffix: -v1`` so its upload does not collide with the candidate's.

Usage:
    python3 scripts/v1_gate_extension_compare.py ARTIFACT_DIR [--baseline-suffix -v1] [--summary FILE]

Prints ``verdict=move`` or ``verdict=hold`` for ``$GITHUB_OUTPUT``.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

# Scripts are siblings, not a package. Add this directory so the imports work
# both when run as ``python3 scripts/v1_gate_extension_compare.py`` and when
# imported as a module (pytest).
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from extension_validation import (  # noqa: E402
    count_scenarios,
    is_extension_validation_pass,
    mandatory_not_passed,
)

CANDIDATE_PREFIX = "extension-validation-"
DEFAULT_BASELINE_SUFFIX = "-v1"


def inspect(artifact: Path) -> dict | None:
    """Read one ``extension-validation-<profile>`` artifact.

    Returns ``{"passed", "total", "failed"}`` where ``failed`` holds the names
    of mandatory scenarios that did not pass, or None if the artifact has no
    readable staging report or scenario report. ``total`` is the number of
    scenarios carrying the run's mandatory tag. ``passed`` is the lane gate's
    full verdict: at least one scenario passed, nothing errored, and every
    mandatory scenario passed (``extension_validation.py`` with
    ``--require-tag``), so a skipped mandatory scenario is not a pass.
    """
    results = artifact / "results"
    try:
        tag = json.loads((results / "extension-staging.json").read_text(encoding="utf-8"))[
            "tag"
        ]
        report = json.loads((results / "results.json").read_text(encoding="utf-8"))
    except (OSError, ValueError, KeyError, TypeError):
        return None
    if not isinstance(tag, str) or not tag:
        return None
    if not isinstance(report, list) or not all(isinstance(f, dict) for f in report):
        return None
    try:
        counts = count_scenarios(report)
    except (AttributeError, TypeError):
        return None
    total, not_passed = mandatory_not_passed(report, tag)
    return {
        "passed": is_extension_validation_pass(counts) and total > 0 and not not_passed,
        "total": total,
        # "name: status" -> name; the status can change between two runs of
        # the same broken environment and still be the same failure.
        "failed": {entry.rsplit(": ", 1)[0] for entry in not_passed},
    }


def compare(artifacts: Path, baseline_suffix: str = DEFAULT_BASELINE_SUFFIX) -> dict:
    """Return {"verdict", "problems", "preexisting"} for the two runs."""
    candidates = sorted(
        path.name
        for path in artifacts.glob(f"{CANDIDATE_PREFIX}*")
        if path.is_dir() and not path.name.endswith(baseline_suffix)
    )
    problems: list[str] = []
    preexisting: dict[str, list[str]] = {}
    if not candidates:
        problems.append("no extension validation results were found")
    for name in candidates:
        profile = name.removeprefix(CANDIDATE_PREFIX)
        candidate = inspect(artifacts / name)
        if candidate is None:
            problems.append(
                f"{profile}: no readable staging or scenario report from the candidate run"
            )
            continue
        if candidate["passed"]:
            # Only the profiles that failed need v1 to explain them; the
            # matrix may also have run profiles that passed.
            continue
        if candidate["total"] == 0:
            problems.append(
                f"{profile}: no mandatory scenario was recorded "
                "(setup, harness or selection failure)"
            )
            continue
        if not candidate["failed"]:
            problems.append(
                f"{profile}: the candidate run failed outside its mandatory scenarios"
            )
            continue
        baseline = inspect(artifacts / (name + baseline_suffix))
        if baseline is None:
            problems.append(
                f"{profile}: no readable staging or scenario report from the run at v1"
            )
            continue
        if baseline["total"] == 0:
            problems.append(f"{profile}: no mandatory scenario was recorded in the run at v1")
            continue
        if not baseline["failed"]:
            problems.append(f"{profile}: every mandatory scenario passed with the tests at v1")
            continue
        new = sorted(candidate["failed"] - baseline["failed"])
        if new:
            problems.append(
                f"{profile}: does not pass at the candidate but does at v1: "
                + "; ".join(new)
            )
        else:
            preexisting[profile] = sorted(candidate["failed"])
    if candidates and not problems and not preexisting:
        # The workflow only calls this after the extensions job failed; a
        # report that shows no failure means the cause is outside it.
        problems.append(
            "extension validation failed, but no profile's report shows a "
            "failure v1 could explain (behave exit code or a later step)"
        )
    return {
        "verdict": "hold" if problems else "move",
        "problems": problems,
        "preexisting": preexisting,
    }


def summary_markdown(result: dict) -> str:
    lines = ["### Extension validation compared with v1", ""]
    if result["problems"]:
        lines.append("**Not explained by v1:**")
        lines.extend(f"- {problem}" for problem in result["problems"])
        lines.append("")
    for profile, scenarios in result["preexisting"].items():
        lines.append(
            f"**{profile}:** {len(scenarios)} mandatory scenario(s) already fail at v1:"
        )
        lines.extend(f"- {scenario}" for scenario in scenarios)
        lines.append("")
    return "\n".join(lines) + "\n"


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("artifacts", type=Path)
    parser.add_argument("--baseline-suffix", default=DEFAULT_BASELINE_SUFFIX)
    parser.add_argument("--summary", type=Path)
    args = parser.parse_args(argv[1:])
    result = compare(args.artifacts, args.baseline_suffix)
    if args.summary:
        args.summary.write_text(summary_markdown(result), encoding="utf-8")
    print(f"verdict={result['verdict']}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))

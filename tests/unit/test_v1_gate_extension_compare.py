"""Unit tests for the extension-validation baseline comparison (testsuite#1506)."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from scripts.v1_gate_extension_compare import compare, inspect, summary_markdown

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT_PATH = REPO_ROOT / "scripts" / "v1_gate_extension_compare.py"


def write_run(
    root: Path,
    profile: str,
    scenarios: dict[str, str] | None,
    *,
    suffix: str = "",
    tag: str = "just_perfection",
) -> Path:
    """Write one extension-validation artifact the way the workflow uploads it."""
    run = root / f"extension-validation-{profile}{suffix}"
    results = run / "results"
    results.mkdir(parents=True)
    (results / "extension-staging.json").write_text(
        json.dumps({"profile": profile, "tag": tag, "staged": True})
    )
    if scenarios is not None:
        elements = [
            {"type": "scenario", "name": name, "status": status, "tags": [tag]}
            for name, status in scenarios.items()
        ]
        (results / "results.json").write_text(
            json.dumps([{"name": "Just Perfection", "elements": elements}])
        )
    return run


def test_same_mandatory_failures_at_v1_move_the_tag(tmp_path):
    failed = {"Hiding the panel": "failed", "Restoring the panel": "failed"}
    write_run(tmp_path, "just-perfection", failed)
    write_run(tmp_path, "just-perfection", failed, suffix="-v1")

    result = compare(tmp_path)

    assert result["verdict"] == "move"
    assert result["problems"] == []
    assert result["preexisting"] == {"just-perfection": sorted(failed)}


def test_a_new_mandatory_failure_holds_the_tag(tmp_path):
    write_run(tmp_path, "just-perfection", {"Hiding the panel": "passed", "Search": "failed"})
    write_run(
        tmp_path,
        "just-perfection",
        {"Hiding the panel": "failed", "Search": "passed"},
        suffix="-v1",
    )

    result = compare(tmp_path)

    assert result["verdict"] == "hold"
    assert result["preexisting"] == {}
    assert "Search" in result["problems"][0]
    assert "Hiding the panel" not in result["problems"][0]


def test_a_baseline_that_passes_everything_holds_the_tag(tmp_path):
    write_run(tmp_path, "just-perfection", {"Search": "failed"})
    write_run(tmp_path, "just-perfection", {"Search": "passed"}, suffix="-v1")

    result = compare(tmp_path)

    assert result["verdict"] == "hold"
    assert "passed with the tests at v1" in result["problems"][0]


def test_a_missing_baseline_run_holds_the_tag(tmp_path):
    write_run(tmp_path, "just-perfection", {"Search": "failed"})

    result = compare(tmp_path)

    assert result["verdict"] == "hold"
    assert "run at v1" in result["problems"][0]


def test_a_missing_candidate_report_holds_the_tag(tmp_path):
    write_run(tmp_path, "just-perfection", None)
    write_run(tmp_path, "just-perfection", {"Search": "failed"}, suffix="-v1")

    result = compare(tmp_path)

    assert result["verdict"] == "hold"
    assert "candidate run" in result["problems"][0]


def test_no_candidate_artifact_holds_the_tag(tmp_path):
    (tmp_path / "unrelated").mkdir()
    write_run(tmp_path, "just-perfection", {"Search": "failed"}, suffix="-v1")

    result = compare(tmp_path)

    assert result["verdict"] == "hold"
    assert result["problems"] == ["no extension validation results were found"]


def test_a_profile_that_passed_is_ignored(tmp_path):
    # The matrix may run more than one profile; only the failed ones need v1
    # to explain them.
    write_run(tmp_path, "just-perfection", {"Search": "passed"})
    write_run(tmp_path, "just-perfection", {"Search": "failed"}, suffix="-v1")
    failed = {"Shade window": "failed"}
    write_run(tmp_path, "shade", failed)
    write_run(tmp_path, "shade", failed, suffix="-v1")

    result = compare(tmp_path)

    assert result["verdict"] == "move"
    assert result["problems"] == []
    assert result["preexisting"] == {"shade": sorted(failed)}


def test_a_skipped_mandatory_scenario_holds_the_tag(tmp_path):
    # The aggregate gate still passes because another scenario passed, but the
    # lane's mandatory inventory did not run, so this is not a pass the gate
    # would accept.
    write_run(
        tmp_path,
        "just-perfection",
        {"Hiding the panel": "passed", "Search": "skipped"},
    )
    write_run(
        tmp_path,
        "just-perfection",
        {"Hiding the panel": "passed", "Search": "passed"},
        suffix="-v1",
    )

    result = compare(tmp_path)

    assert result["verdict"] == "hold"
    assert "passed with the tests at v1" in result["problems"][0]


def test_a_failure_with_no_failing_report_holds_the_tag(tmp_path):
    # The workflow calls the comparison only after the extensions job failed;
    # if every downloaded report passes, behave (or a later step) failed
    # outside the reports and v1 must not move.
    write_run(tmp_path, "just-perfection", {"Search": "passed"})
    write_run(tmp_path, "just-perfection", {"Search": "passed"}, suffix="-v1")

    result = compare(tmp_path)

    assert result["verdict"] == "hold"
    assert result["preexisting"] == {}
    assert "no profile's report shows a failure" in result["problems"][0]


def test_a_run_with_no_mandatory_scenario_holds_the_tag(tmp_path):
    run = write_run(tmp_path, "just-perfection", {"Search": "failed"})
    results = run / "results" / "results.json"
    report = json.loads(results.read_text())
    for element in report[0]["elements"]:
        element["tags"] = ["some_other_tag"]
    results.write_text(json.dumps(report))
    write_run(tmp_path, "just-perfection", {"Search": "failed"}, suffix="-v1")

    result = compare(tmp_path)

    assert result["verdict"] == "hold"
    assert "no mandatory scenario was recorded" in result["problems"][0]


def test_skipped_scenarios_outside_the_tag_are_ignored(tmp_path):
    run = write_run(tmp_path, "just-perfection", {"Hiding the panel": "failed"})
    # Behave reports every feature; another profile's skipped scenarios must
    # not count as this profile's mandatory failures.
    results = run / "results" / "results.json"
    report = json.loads(results.read_text())
    report.append(
        {
            "name": "Shade",
            "tags": ["shade_inactive_windows"],
            "elements": [
                {
                    "type": "scenario",
                    "name": "Shade window",
                    "status": "skipped",
                    "tags": ["shade_inactive_windows"],
                }
            ],
        }
    )
    results.write_text(json.dumps(report))
    write_run(tmp_path, "just-perfection", {"Hiding the panel": "failed"}, suffix="-v1")

    result = compare(tmp_path)

    assert result["verdict"] == "move"
    assert inspect(run)["failed"] == {"Hiding the panel"}


def test_a_failure_outside_the_mandatory_set_holds_the_tag(tmp_path):
    run = write_run(tmp_path, "just-perfection", {"Search": "passed"})
    results = run / "results" / "results.json"
    report = json.loads(results.read_text())
    report.append(
        {
            "name": "Other profile",
            "elements": [
                {
                    "type": "scenario",
                    "name": "Hook error elsewhere",
                    "status": "error",
                    "tags": ["shade_inactive_windows"],
                }
            ],
        }
    )
    results.write_text(json.dumps(report))
    write_run(tmp_path, "just-perfection", {"Search": "passed"}, suffix="-v1")

    result = compare(tmp_path)

    assert result["verdict"] == "hold"
    assert "outside its mandatory scenarios" in result["problems"][0]


def test_a_status_change_on_the_same_scenario_is_still_the_same_failure(tmp_path):
    write_run(tmp_path, "just-perfection", {"Search": "failed"})
    write_run(tmp_path, "just-perfection", {"Search": "hook_error"}, suffix="-v1")

    result = compare(tmp_path)

    assert result["verdict"] == "move"
    assert result["preexisting"] == {"just-perfection": ["Search"]}


def test_a_missing_mandatory_tag_holds_the_tag(tmp_path):
    write_run(tmp_path, "just-perfection", {"Search": "failed"}, tag="")
    write_run(tmp_path, "just-perfection", {"Search": "failed"}, suffix="-v1")

    result = compare(tmp_path)

    assert result["verdict"] == "hold"


def test_cli_prints_the_verdict_and_writes_the_summary(tmp_path):
    write_run(tmp_path, "just-perfection", {"Search": "failed"})
    write_run(tmp_path, "just-perfection", {"Search": "failed"}, suffix="-v1")
    summary = tmp_path / "compare.md"

    completed = subprocess.run(
        [sys.executable, str(SCRIPT_PATH), str(tmp_path), "--summary", str(summary)],
        check=True,
        capture_output=True,
        text=True,
    )

    assert completed.stdout.strip() == "verdict=move"
    assert "just-perfection" in summary_markdown(compare(tmp_path))
    assert "already fail at v1" in summary.read_text()

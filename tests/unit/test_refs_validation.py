"""Tests for scripts/refs_validation.py (testsuite#1406)."""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

import yaml

import scripts.refs_validation as rv

ROOT = Path(__file__).resolve().parents[2]

REPO = "projectbluefin/testsuite"
UTAH = "ghcr.io/projectbluefin/utah:testing"

FEATURE = """\
Feature: Portal integration
  Background:
    Given the session bus is up

  @bluefin
  Scenario: OpenURI answers with a version
    When I ask the portal
    Then it answers

  # Both images ship a terminal.
  Scenario Outline: the default terminal is <app>
    Then the terminal is <app>

    Examples:
      | app     |
      | ghostty |

  Scenario: portals.conf names gnome first
    Then the file says gnome
"""


# --- which issues -----------------------------------------------------------


def test_refs_without_closing_keyword_is_validated():
    assert rv.reference_only_issues("Fixes the check.\n\nRefs #1349", [], REPO) == [1349]


def test_refs_list():
    body = "Refs #10, #11 and #12\nRefs projectbluefin/testsuite#13"
    assert rv.reference_only_issues(body, [], REPO) == [10, 11, 12, 13]


def test_part_of_parent_issue_is_never_validated():
    # "Part of #N" names a parent or umbrella issue whose work isn't done
    # (e.g. #1273 "Part of #1215"); closing it on one PR's scenarios is wrong.
    assert rv.reference_only_issues("Part of #1215 (lifecycle still pending)", [], REPO) == []
    assert rv.reference_only_issues("Fixes #1179 (part of #1026)\nRefs #7", [], REPO) == [7]


def test_crlf_body_from_the_web_editor():
    body = f"Refs #1\r\nValidate-on: {UTAH}\r\n"
    assert rv.reference_only_issues(body, [], REPO) == [1]
    assert rv.validate_on_image(body) == (UTAH, "")


def test_refs_plus_closes_for_same_issue_is_skipped():
    body = "Refs #1350 — Utah still needs a VM run.\n\n-- hive: footer\n\nCloses #1350"
    assert rv.reference_only_issues(body, [], REPO) == []


def test_closing_keyword_in_a_commit_message_is_skipped():
    assert rv.reference_only_issues("Refs #7", ["fix: thing\n\nFixes: #7"], REPO) == []


def test_other_repository_reference_is_ignored():
    assert rv.reference_only_issues("Refs projectbluefin/utah#1225", [], REPO) == []


def test_no_refs_means_nothing():
    assert rv.reference_only_issues("Fixes #3", [], REPO) == []


# --- which image ------------------------------------------------------------


def test_validate_on_allowlisted_image():
    assert rv.validate_on_image(f"Refs #1\nValidate-on: {UTAH}\n") == (UTAH, "")


def test_validate_on_missing():
    image, why = rv.validate_on_image("Refs #1")
    assert image is None and "no Validate-on" in why


def test_validate_on_off_allowlist():
    image, why = rv.validate_on_image("Validate-on: ghcr.io/evil/image:latest")
    assert image is None and "allowlist" in why


def test_validate_on_two_images():
    body = f"Validate-on: {UTAH}\nValidate-on: ghcr.io/projectbluefin/dakota:testing"
    assert rv.validate_on_image(body)[0] is None


def test_injection_looking_values_are_rejected():
    for value in (f"{UTAH}$(id)", f"`{UTAH}`", f"{UTAH};rm", "${{ secrets.X }}"):
        assert rv.validate_on_image(f"Validate-on: {value}")[0] is None, value


def test_image_value_cannot_span_lines():
    # The pattern stops at the end of the line, so a second line is never
    # part of the image.
    body = f"Validate-on: {UTAH}\nmore text"
    assert rv.validate_on_image(body) == (UTAH, "")


# --- which scenarios --------------------------------------------------------

DIFF = """\
diff --git a/tests/common/features/portal_integration.feature b/tests/common/features/portal_integration.feature
--- a/tests/common/features/portal_integration.feature
+++ b/tests/common/features/portal_integration.feature
@@ -7,0 +8 @@ Feature: Portal integration
+    Then it answers
diff --git a/tests/shared/ssh_steps.py b/tests/shared/ssh_steps.py
--- a/tests/shared/ssh_steps.py
+++ b/tests/shared/ssh_steps.py
@@ -1 +1 @@
-x = 1
+x = 2
"""


def test_changed_new_lines_keeps_feature_files_only():
    assert rv.changed_new_lines(DIFF) == {"tests/common/features/portal_integration.feature": {8}}


def test_pure_deletion_marks_the_line_before():
    diff = "+++ b/a.feature\n@@ -5,2 +4,0 @@\n"
    assert rv.changed_new_lines(diff) == {"a.feature": {4}}


def test_scenario_blocks_include_tags_and_comments_above():
    header_end, blocks = rv.scenario_blocks(FEATURE)
    assert header_end == 4
    assert [(b["start"], b["line"], b["name"]) for b in blocks] == [
        (5, 6, "OpenURI answers with a version"),
        (10, 11, "the default terminal is <app>"),
        (18, 18, "portals.conf names gnome first"),
    ]
    assert blocks[0]["end"] == 9 and blocks[-1]["end"] == 19


def test_touched_scenario_from_a_changed_step_line():
    touched = rv.touched_scenarios({"f.feature": {8}}, lambda path: FEATURE)
    assert [t["name"] for t in touched] == ["OpenURI answers with a version"]


def test_changed_tag_line_touches_the_scenario_below():
    touched = rv.touched_scenarios({"f.feature": {5}}, lambda path: FEATURE)
    assert [t["name"] for t in touched] == ["OpenURI answers with a version"]


def test_changed_background_touches_every_scenario():
    touched = rv.touched_scenarios({"f.feature": {3}}, lambda path: FEATURE)
    assert len(touched) == 3


def test_deleted_file_touches_nothing():
    assert rv.touched_scenarios({"gone.feature": {1}}, lambda path: None) == []


# --- results and verdict ----------------------------------------------------


def _report(*elements):
    return [{"keyword": "Feature", "location": "f.feature:1", "elements": list(elements)}]


def _scenario(line, status):
    return {"type": "scenario", "location": f"f.feature:{line}", "status": status, "name": "x"}


def _touched(*names):
    blocks = rv.scenario_blocks(FEATURE)[1]
    return [{"path": "f.feature", **b} for b in blocks if b["name"] in names]


def test_outline_example_rows_match_their_outline():
    touched = _touched("the default terminal is <app>")
    # Example rows are reported at the row's line, inside the outline's block.
    results = rv.scenario_results([_report(_scenario(16, "passed"))], touched)
    assert results[0]["statuses"] == ["passed"]


def test_verdict_pass_fail_and_incomplete():
    touched = _touched("OpenURI answers with a version")
    passed = rv.scenario_results([_report(_scenario(6, "passed"))], touched)
    failed = rv.scenario_results([_report(_scenario(6, "failed"))], touched)
    skipped = rv.scenario_results([_report(_scenario(6, "skipped"))], touched)
    missing = rv.scenario_results([_report(_scenario(18, "passed"))], touched)
    assert rv.verdict(passed, True) == "pass"
    assert rv.verdict(failed, True) == "fail"
    assert rv.verdict(skipped, True) == "fail"
    assert rv.verdict(missing, True) == "fail"
    assert rv.verdict(passed, False) == "incomplete"


def test_untouched_failure_does_not_block():
    touched = _touched("OpenURI answers with a version")
    results = rv.scenario_results([_report(_scenario(6, "passed"), _scenario(18, "failed"))], touched)
    assert rv.verdict(results, True) == "pass"


def test_any_failed_shard_blocks():
    touched = _touched("OpenURI answers with a version")
    results = rv.scenario_results([_report(_scenario(6, "passed")), _report(_scenario(6, "failed"))], touched)
    assert rv.verdict(results, True) == "fail"


# --- plan and report --------------------------------------------------------


def test_build_plan_end_to_end():
    pr = {"number": 1366, "body": f"Refs #1349\nValidate-on: {UTAH}"}
    plan = rv.build_plan(REPO, "a" * 40, pr, [], DIFF, lambda path: FEATURE)
    assert plan["run"] is True
    assert plan["issues"] == [1349] and plan["image"] == UTAH
    assert [t["name"] for t in plan["touched"]] == ["OpenURI answers with a version"]


def test_build_plan_skips_without_validate_on():
    pr = {"number": 1, "body": "Refs #2"}
    plan = rv.build_plan(REPO, "a" * 40, pr, [], DIFF, lambda path: FEATURE)
    assert plan["run"] is False and plan["skip"] == "no Validate-on line"


def test_report_dry_run_prints_close_for_a_pass(tmp_path, capsys):
    pr = {"number": 1366, "body": f"Refs #1349\nValidate-on: {UTAH}"}
    plan = rv.build_plan(REPO, "b" * 40, pr, [], DIFF, lambda path: FEATURE)
    plan_file = tmp_path / "plan.json"
    plan_file.write_text(json.dumps(plan))
    shard = tmp_path / "results" / "e2e-results-utah-common"
    shard.mkdir(parents=True)
    feature_path = "tests/common/features/portal_integration.feature"
    report = [{"location": f"{feature_path}:1", "elements": [
        {"type": "scenario", "location": f"{feature_path}:6", "status": "passed", "name": "OpenURI"},
    ]}]
    (shard / "results.json").write_text(json.dumps(report))
    rc = rv.main([
        "report", "--plan", str(plan_file), "--suites", "common",
        "--results-dir", str(tmp_path / "results"), "--validate-result", "success",
        "--run-url", "https://example.invalid/run/1", "--dry-run",
    ])
    out = capsys.readouterr().out
    assert rc == 0
    assert "issue #1349: close" in out
    assert "<!-- refs-validation sha=" + "b" * 40 + " issue=1349 -->" in out
    assert "Validated after merge" in out


def test_report_dry_run_incomplete_without_results(tmp_path, capsys):
    pr = {"number": 1366, "body": f"Refs #1349\nValidate-on: {UTAH}"}
    plan = rv.build_plan(REPO, "c" * 40, pr, [], DIFF, lambda path: FEATURE)
    plan_file = tmp_path / "plan.json"
    plan_file.write_text(json.dumps(plan))
    (tmp_path / "results").mkdir()
    rv.main([
        "report", "--plan", str(plan_file), "--results-dir", str(tmp_path / "results"),
        "--validate-result", "skipped", "--run-url", "https://example.invalid/run/2", "--dry-run",
    ])
    out = capsys.readouterr().out
    assert "comment, keep open" in out and "did not finish" in out


# --- skips the suites make on purpose ----------------------------------------


def _tagged(line, status, *tags):
    return {**_scenario(line, status), "tags": list(tags)}


def test_dakota_only_skip_on_utah_does_not_block():
    touched = _touched("OpenURI answers with a version", "portals.conf names gnome first")
    report = _report(_scenario(6, "passed"), _tagged(18, "skipped", "dakota_only"))
    results = rv.scenario_results([report], touched)
    assert rv.verdict(results, True, UTAH) == "pass"
    assert rv.verdict(results, True, f"{UTAH}@sha256:abc") == "pass"


def test_only_expected_skips_prove_nothing():
    touched = _touched("portals.conf names gnome first")
    results = rv.scenario_results([_report(_tagged(18, "skipped", "dakota_only"))], touched)
    assert rv.verdict(results, True, UTAH) == "fail"


def test_untagged_skip_still_blocks():
    touched = _touched("OpenURI answers with a version", "portals.conf names gnome first")
    report = _report(_scenario(6, "passed"), _tagged(18, "skipped", "some_other_tag"))
    results = rv.scenario_results([report], touched)
    assert rv.verdict(results, True, UTAH) == "fail"


def test_expected_skip_tags_cover_every_allowlisted_image():
    assert set(rv.IMAGE_ALLOWLIST) == set(rv.EXPECTED_SKIP_TAGS)


def test_gui_suite_locations_under_a_copy_prefix_match():
    touched = [{**b, "path": "tests/smoke/features/f.feature"} for b in rv.scenario_blocks(FEATURE)[1][:1]]
    element = {"type": "scenario", "location": "bluefin-tests/tests/smoke/features/f.feature:6", "status": "passed"}
    results = rv.scenario_results([[{"elements": [element]}]], touched)
    assert results[0]["statuses"] == ["passed"]


def test_a_longer_file_name_does_not_match():
    touched = [{**b, "path": "f.feature"} for b in rv.scenario_blocks(FEATURE)[1][:1]]
    element = {"type": "scenario", "location": "tests/notf.feature:6", "status": "passed"}
    assert rv.scenario_results([[{"elements": [element]}]], touched)[0]["statuses"] == []


def _pass_plan(tmp_path):
    pr = {"number": 1366, "body": f"Refs #1349\nValidate-on: {UTAH}"}
    plan = rv.build_plan(REPO, "d" * 40, pr, [], DIFF, lambda path: FEATURE)
    plan_file = tmp_path / "plan.json"
    plan_file.write_text(json.dumps(plan))
    shard = tmp_path / "results" / "shard"
    shard.mkdir(parents=True)
    feature_path = "tests/common/features/portal_integration.feature"
    (shard / "results.json").write_text(json.dumps([{"elements": [
        {"type": "scenario", "location": f"{feature_path}:6", "status": "passed"},
    ]}]))
    return plan_file


def _run_report(tmp_path, monkeypatch, *, open_, commented):
    calls = []
    monkeypatch.setattr(rv, "_issue_open", lambda repo, issue: open_)
    monkeypatch.setattr(rv, "_already_commented", lambda repo, issue, marker: commented)
    monkeypatch.setattr(rv.subprocess, "run", lambda cmd, **kw: calls.append(cmd[:3]))
    rv.main(["report", "--plan", str(_pass_plan(tmp_path)), "--suites", "common",
             "--results-dir", str(tmp_path / "results"), "--validate-result", "success",
             "--run-url", "https://example.invalid/run/3"])
    return calls


def test_pass_closes_before_commenting(tmp_path, monkeypatch):
    calls = _run_report(tmp_path, monkeypatch, open_=True, commented=False)
    assert calls == [["gh", "issue", "close"], ["gh", "issue", "comment"]]


def test_rerun_retries_a_close_the_last_run_missed(tmp_path, monkeypatch):
    # Commented before (marker present) but still open: close it, don't re-comment.
    calls = _run_report(tmp_path, monkeypatch, open_=True, commented=True)
    assert calls == [["gh", "issue", "close"]]


def test_rerun_after_a_closed_issue_does_nothing(tmp_path, monkeypatch):
    assert _run_report(tmp_path, monkeypatch, open_=False, commented=True) == []


# --- merge-queue groups: one push, several PRs ------------------------------


def _git(repo, *args):
    identity = ["-c", "user.name=t", "-c", "user.email=t@example.invalid"]
    return subprocess.run(["git", *identity, *args], cwd=repo, check=True, capture_output=True, text=True).stdout.strip()


def _run_grouped_step(tmp_path, before, push_sha, pr_by_sha=None):
    workflow = yaml.safe_load((ROOT / ".github/workflows/refs-validation.yml").read_text())
    (step,) = [s for s in workflow["jobs"]["grouped"]["steps"] if s.get("id") == "grouped"]
    stub = tmp_path / "bin" / "gh"
    stub.parent.mkdir(exist_ok=True)
    log = tmp_path / "gh.log"
    if pr_by_sha is None:
        # `gh api .../commits/<sha>/pulls` answers PR 11; `gh workflow run` is logged.
        stub.write_text(f'#!/bin/sh\nif [ "$1" = api ]; then echo 11; else echo "$@" >> "{log}"; fi\n')
    else:
        cases = "\n".join(f'  repos/*/commits/{sha}/pulls) echo {pr} ;;' for sha, pr in pr_by_sha.items())
        stub.write_text(
            "#!/bin/sh\n"
            'if [ "$1" = api ]; then\n'
            '  case "$2" in\n'
            f"{cases}\n"
            "  esac\n"
            "else\n"
            f'  echo "$@" >> "{log}"\n'
            "fi\n"
        )
    stub.chmod(0o755)
    env = {**os.environ, "PATH": f"{stub.parent}:{os.environ['PATH']}", "REPO": REPO, "BEFORE": before, "PUSH_SHA": push_sha}
    subprocess.run(["bash", "-c", step["run"]], cwd=tmp_path / "repo", env=env, check=True)
    return log.read_text().splitlines() if log.exists() else []


def _repo_with_merges(tmp_path, count):
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "main")
    _git(repo, "commit", "-q", "--allow-empty", "-m", "base")
    heads = [_git(repo, "rev-parse", "HEAD")]
    for number in range(count):
        _git(repo, "checkout", "-q", "-b", f"pr{number}", "main")
        _git(repo, "commit", "-q", "--allow-empty", "-m", "change")
        _git(repo, "checkout", "-q", "main")
        _git(repo, "merge", "-q", "--no-ff", "-m", "merge", f"pr{number}")
        heads.append(_git(repo, "rev-parse", "HEAD"))
    return heads


def test_a_merge_queue_group_starts_a_run_for_the_earlier_pr(tmp_path):
    heads = _repo_with_merges(tmp_path, 2)
    runs = _run_grouped_step(tmp_path, heads[0], heads[2])
    assert runs == [f"workflow run refs-validation.yml -R {REPO} --ref main -f pr=11 -f dry_run=false"]


def test_a_larger_merge_queue_group_dispatches_each_earlier_pr_in_order(tmp_path):
    heads = _repo_with_merges(tmp_path, 4)
    # Earlier merges are heads[1], heads[2], heads[3]; heads[2] has no merged PR.
    runs = _run_grouped_step(tmp_path, heads[0], heads[4], {heads[1]: 11, heads[3]: 13})
    assert runs == [
        f"workflow run refs-validation.yml -R {REPO} --ref main -f pr=11 -f dry_run=false",
        f"workflow run refs-validation.yml -R {REPO} --ref main -f pr=13 -f dry_run=false",
    ]


def test_a_single_merge_starts_no_extra_run(tmp_path):
    heads = _repo_with_merges(tmp_path, 1)
    assert _run_grouped_step(tmp_path, heads[0], heads[1]) == []


def test_an_unknown_before_commit_starts_no_extra_run(tmp_path):
    heads = _repo_with_merges(tmp_path, 1)
    assert _run_grouped_step(tmp_path, "0" * 40, heads[1]) == []

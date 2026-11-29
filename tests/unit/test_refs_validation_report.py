"""Safety tests for merged Refs validation reporting."""

import json
import subprocess

import pytest

from scripts import refs_validation_report as report


PATH = "tests/common/features/example.feature"


def plan(**overrides):
    return {**{"work": True, "issues": [12], "image": "quay.io/example/image:latest",
               "suites": "common", "scenarios": [{"path": PATH, "name": "Touched"}],
               "sha": "abc123", "pr": 34}, **overrides}


def artifact(root, suite, elements, *, feature=None):
    directory = root / f"e2e-results-quay.io-example-image-latest-{suite}"
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "results.json").write_text(json.dumps([{
        "location": feature or f"{PATH}:1", "elements": elements,
    }]), encoding="utf-8")
    return directory / "results.json"


def scenario(name="Touched", status="passed", **fields):
    return {"type": "scenario", "name": name, "status": status, **fields}


def common_results(root, first=None, second=None):
    artifact(root, "common-a", first if first is not None else [scenario()])
    artifact(root, "common-b", second if second is not None else [scenario("Other")])


def render(tmp_path, p=None, result="success"):
    return report.build_report(p or plan(), tmp_path, "https://example.test/run", result)


def test_pass_uses_element_location_and_exact_name(tmp_path):
    common_results(tmp_path, [scenario(location=PATH + ":42")])
    body, close = render(tmp_path)
    assert close
    assert "Image: quay.io/example/image:latest" in body
    assert "Touched: passed" in body


def test_guest_checkout_prefix_matches_scenario(tmp_path):
    common_results(tmp_path, [scenario(location="bluefin-tests/" + PATH + ":42")])
    assert render(tmp_path)[1]


@pytest.mark.parametrize("status", ["failed", "skipped", "undefined", "untested", "pending", "error", "hook_error", "new_status"])
def test_touched_nonpass_never_closes(tmp_path, status):
    common_results(tmp_path, [scenario(status=status)])
    body, close = render(tmp_path)
    assert not close
    assert f"Touched: {status}" in body


def test_wrong_feature_does_not_match(tmp_path):
    common_results(tmp_path, [scenario(location="tests/other/features/example.feature:4")])
    body, close = render(tmp_path)
    assert not close
    assert "Touched: missing" in body


def test_any_duplicate_nonpass_prevents_close(tmp_path):
    common_results(tmp_path, [scenario()], [scenario(status="skipped")])
    assert not render(tmp_path)[1]


def test_unrelated_failure_does_not_block_and_is_reported(tmp_path):
    common_results(tmp_path, [scenario()], [scenario("Other", "failed")])
    body, close = render(tmp_path, result="failure")
    assert close
    assert "Non-PR scenarios not passed" in body
    assert "Other: failed" in body

def test_unrelated_hook_error_explains_workflow_failure(tmp_path):
    common_results(tmp_path, [scenario()], [scenario("Other", "hook_error")])
    body, close = render(tmp_path, result="failure")
    assert close
    assert "Other: hook_error" in body
    assert "Malformed" not in body



def test_workflow_failure_without_scenario_failure_is_not_a_pass(tmp_path):
    common_results(tmp_path)
    body, close = render(tmp_path, result="failure")
    assert not close
    assert "infrastructure" in body


@pytest.mark.parametrize("missing", ["common-a", "common-b"])
def test_missing_matrix_shard_never_closes(tmp_path, missing):
    common_results(tmp_path)
    (tmp_path / f"e2e-results-quay.io-example-image-latest-{missing}" / "results.json").unlink()
    body, close = render(tmp_path)
    assert not close
    assert missing in body


def test_smoke_requires_all_three_shards(tmp_path):
    artifact(tmp_path, "smoke-a", [scenario()])
    artifact(tmp_path, "smoke-b", [scenario("Other")])
    body, close = render(tmp_path, plan(suites="smoke"))
    assert not close
    assert "smoke-firefox" in body


def test_dakota_common_is_not_sharded(tmp_path):
    directory = tmp_path / "e2e-results-quay.io-example-dakota-latest-common"
    directory.mkdir()
    (directory / "results.json").write_text(json.dumps([{"uri": PATH, "elements": [scenario()]}]))
    assert render(tmp_path, plan(image="quay.io/example/dakota:latest"))[1]


@pytest.mark.parametrize("content", ["{", "[]", '[{"elements": [{"type": "scenario"}]}]'])
def test_malformed_other_shard_fails_closed(tmp_path, content):
    common_results(tmp_path)
    file = tmp_path / "e2e-results-quay.io-example-image-latest-common-b" / "results.json"
    file.write_text(content)
    assert not render(tmp_path)[1]


def test_no_results_and_cancelled_run_leave_open(tmp_path):
    assert not render(tmp_path)[1]
    body, close = render(tmp_path, result="cancelled")
    assert not close
    assert "could not run" in body


def test_no_work_comments_without_closing(tmp_path):
    body, close = render(tmp_path, plan(work=False), result="skipped")
    assert not close
    assert "could not run" in body

def test_refusal_explains_manual_validation(tmp_path):
    body, close = render(tmp_path, plan(work=False, reason="ambiguous scenario"), result="skipped")
    assert not close
    assert "ambiguous scenario" in body
    assert "Validate manually" in body



def test_cli_uses_argument_lists_stdin_and_deduplicates_issues(tmp_path, monkeypatch):
    common_results(tmp_path)
    path = tmp_path / "plan.json"
    path.write_text(json.dumps(plan(issues=[12, 12, 13], sha="$(touch /tmp/unsafe)")))
    calls = []
    monkeypatch.setattr(report.subprocess, "run", lambda *args, **kwargs: calls.append((args, kwargs)))
    assert report.main(["--plan", str(path), "--results", str(tmp_path), "--run-url", "https://run",
                        "--validation-result", "success"]) == 0
    assert [call[0][0] for call in calls] == [
        ["gh", "issue", "comment", "12", "--body-file", "-"], ["gh", "issue", "close", "12"],
        ["gh", "issue", "comment", "13", "--body-file", "-"], ["gh", "issue", "close", "13"],
    ]
    assert "$(touch /tmp/unsafe)" in calls[0][1]["input"]


def test_comment_failure_does_not_close_and_other_issues_continue(tmp_path, monkeypatch):
    common_results(tmp_path)
    path = tmp_path / "plan.json"
    path.write_text(json.dumps(plan(issues=[12, 13])))
    calls = []
    def run(args, **kwargs):
        calls.append(args)
        if args[:4] == ["gh", "issue", "comment", "12"]:
            raise subprocess.CalledProcessError(1, args)
    monkeypatch.setattr(report.subprocess, "run", run)
    assert report.main(["--plan", str(path), "--results", str(tmp_path), "--run-url", "url",
                        "--validation-result", "success"]) == 1
    assert ["gh", "issue", "close", "12"] not in calls
    assert ["gh", "issue", "close", "13"] in calls


def test_dry_run_does_not_call_gh(tmp_path, monkeypatch, capsys):
    common_results(tmp_path)
    path = tmp_path / "plan.json"
    path.write_text(json.dumps(plan()))
    def unexpected(*args, **kwargs):
        raise AssertionError("gh must not run")
    monkeypatch.setattr(report.subprocess, "run", unexpected)
    assert report.main(["--plan", str(path), "--results", str(tmp_path), "--run-url", "url",
                        "--validation-result", "success", "--dry-run"]) == 0
    assert "would close" in capsys.readouterr().out

def test_skipped_dry_run_prints_prospective_scenarios(tmp_path, monkeypatch, capsys):
    path = tmp_path / "plan.json"
    path.write_text(json.dumps(plan()))
    monkeypatch.setattr(report.subprocess, "run", lambda *a, **k: pytest.fail("called gh"))
    assert report.main(["--plan", str(path), "--results", str(tmp_path), "--run-url", "url",
                        "--validation-result", "skipped", "--dry-run"]) == 0
    output = capsys.readouterr().out
    assert PATH in output and "Touched" in output and "common" in output
    assert "could not run" not in output
    assert "leave open" in output


def test_invalid_issue_cannot_be_gh_option(tmp_path, monkeypatch):
    path = tmp_path / "plan.json"
    path.write_text(json.dumps(plan(issues=["--help"])))
    monkeypatch.setattr(report.subprocess, "run", lambda *a, **k: pytest.fail("called gh"))
    assert report.main(["--plan", str(path), "--results", str(tmp_path), "--run-url", "url",
                        "--validation-result", "success"]) == 1

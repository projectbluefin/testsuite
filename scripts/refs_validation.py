#!/usr/bin/env python3
"""Validate a merged ``Refs``-only fix on the image its PR could not prove.

AGENTS.md asks a PR to write ``Refs #N`` instead of a closing keyword when
the PR VM check cannot boot the image the fix is for (today anything but
``dakota:testing``), plus a ``Validate-on: <image>`` line naming that image.
After such a PR merges, ``refs-validation.yml`` boots the affected suites on
that image at the merge commit, and this script decides what to tell each
referenced issue (testsuite#1406):

- every scenario the PR touched passed on that image: comment with the run
  and close the issue as completed;
- a touched scenario failed, was skipped or did not run: comment what
  happened and leave the issue open;
- the run itself did not finish: say so once and leave the issue open.

Two subcommands:

``plan``    reads the merged PR from GitHub (body, commit messages) and the
            merge commit from the local checkout, and writes a JSON plan:
            the issues, the image, the suites and the touched scenarios.
``report``  reads that plan and the run's ``results.json`` files, and
            comments on and closes the issues (or prints what it would do
            with ``--dry-run``).

The PR body is text a contributor wrote. It is only ever read with the fixed
patterns below, issue numbers become integers and the image must be on
``IMAGE_ALLOWLIST``; nothing from it reaches a shell or a workflow
expression.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

# e2e_summary.py is a sibling script, not a package (see all_skipped.py).
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from e2e_summary import load_report  # noqa: E402

# Images a PR may ask to be validated on after merge, each with the scenario
# tags the suites skip on purpose there. A Validate-on line naming anything
# else is ignored, so the workflow never boots an image a contributor picked
# freely. On Utah, tests/smoke/features/environment.py skips @dakota_only
# (Utah is not Dakota) and @bluefin_classic (Utah is in the Dakota family).
EXPECTED_SKIP_TAGS: dict[str, frozenset[str]] = {
    "ghcr.io/projectbluefin/utah:testing": frozenset({"dakota_only", "bluefin_classic"}),
}
IMAGE_ALLOWLIST = tuple(EXPECTED_SKIP_TAGS)

# GitHub's closing keywords (docs: "Linking a pull request to an issue").
_CLOSING_RE = re.compile(
    r"\b(?:close[sd]?|fix(?:e[sd])?|resolve[sd]?)\b:?[ \t]+"
    r"(?P<refs>(?:[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)?#\d+)",
    re.IGNORECASE,
)
# Reference-only wording, one or more issues: "Refs #1, #2 and #3". "Part of
# #N" is left out on purpose: this repo uses it for parent and umbrella issues
# whose work is not finished (e.g. #1273 "Part of #1215"), which must never be
# closed by one PR's scenarios passing.
_REFS_RE = re.compile(
    r"\b(?:refs?|references)\b:?[ \t]+"
    r"(?P<refs>(?:[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)?#\d+"
    r"(?:(?:[ \t]*,[ \t]*|[ \t]+and[ \t]+)(?:[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)?#\d+)*)",
    re.IGNORECASE,
)
_ONE_REF_RE = re.compile(r"(?:(?P<repo>[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+))?#(?P<num>\d+)")
_VALIDATE_ON_RE = re.compile(r"^[ \t]*Validate-on:[ \t]*(?P<image>\S*)[ \t]*$", re.IGNORECASE | re.MULTILINE)


def _normalize(text: str | None) -> str:
    """Unix line endings: a body edited in GitHub's web page uses CRLF."""
    return (text or "").replace("\r\n", "\n").replace("\r", "\n")

_SCENARIO_RE = re.compile(r"^\s*(?:Scenario|Scenario Outline|Scenario Template|Example):")
_PREFIX_RE = re.compile(r"^\s*(?:@|#)")
_HUNK_RE = re.compile(r"^@@ -\d+(?:,\d+)? \+(?P<start>\d+)(?:,(?P<count>\d+))? @@")

MARKER = "<!-- refs-validation sha={sha} issue={issue} -->"


def _issue_numbers(text: str, repo: str) -> set[int]:
    numbers: set[int] = set()
    for match in _ONE_REF_RE.finditer(text):
        other = match.group("repo")
        if other and other.lower() != repo.lower():
            continue
        numbers.add(int(match.group("num")))
    return numbers


def closing_refs(texts: list[str], repo: str) -> set[int]:
    """Issues any of ``texts`` closes with a GitHub closing keyword."""
    found: set[int] = set()
    for text in texts:
        for match in _CLOSING_RE.finditer(text or ""):
            found |= _issue_numbers(match.group("refs"), repo)
    return found


def reference_only_issues(body: str, commit_messages: list[str], repo: str) -> list[int]:
    """Issues the PR body references with ``Refs`` and nothing closes."""
    referenced: set[int] = set()
    body = _normalize(body)
    for match in _REFS_RE.finditer(body):
        referenced |= _issue_numbers(match.group("refs"), repo)
    return sorted(referenced - closing_refs([body, *map(_normalize, commit_messages)], repo))


def validate_on_image(body: str) -> tuple[str | None, str]:
    """The one allowlisted ``Validate-on:`` image, or ``None`` and why not."""
    images = {m.group("image") for m in _VALIDATE_ON_RE.finditer(_normalize(body))}
    if not images:
        return None, "no Validate-on line"
    if len(images) > 1:
        return None, "more than one Validate-on image"
    image = images.pop()
    if image not in IMAGE_ALLOWLIST:
        return None, "Validate-on image is not on the allowlist"
    return image, ""


def changed_new_lines(diff_text: str) -> dict[str, set[int]]:
    """Map each ``.feature`` file in a ``git diff -U0`` to its changed new-side lines.

    A pure deletion (``+N,0``) marks line N, the line it followed, so the
    scenario it was cut from still counts as touched.
    """
    changed: dict[str, set[int]] = {}
    path: str | None = None
    for line in diff_text.splitlines():
        if line.startswith("+++ "):
            target = line[4:].strip()
            path = target[2:] if target.startswith("b/") else None
            if path is not None and not path.endswith(".feature"):
                path = None
            continue
        if path is None:
            continue
        hunk = _HUNK_RE.match(line)
        if not hunk:
            continue
        start = int(hunk.group("start"))
        count = 1 if hunk.group("count") is None else int(hunk.group("count"))
        lines = changed.setdefault(path, set())
        if count == 0:
            lines.add(max(start, 1))
        else:
            lines.update(range(start, start + count))
    return changed


def scenario_blocks(text: str) -> tuple[int, list[dict[str, Any]]]:
    """Return the header end line and each scenario's line range in a feature file.

    A scenario's range starts at the tags or comments right above its
    ``Scenario:`` line and runs to the line before the next scenario's. Lines
    before the first scenario (Feature, Background) are the header.
    """
    lines = text.splitlines()
    starts: list[tuple[int, int, str]] = []  # (block start, keyword line, name)
    for index, line in enumerate(lines):
        if not _SCENARIO_RE.match(line):
            continue
        block_start = index
        while block_start > 0 and _PREFIX_RE.match(lines[block_start - 1]):
            block_start -= 1
        name = line.split(":", 1)[1].strip()
        starts.append((block_start + 1, index + 1, name))
    blocks = []
    for position, (start, keyword_line, name) in enumerate(starts):
        end = starts[position + 1][0] - 1 if position + 1 < len(starts) else len(lines)
        blocks.append({"start": start, "line": keyword_line, "end": end, "name": name})
    header_end = starts[0][0] - 1 if starts else len(lines)
    return header_end, blocks


def touched_scenarios(changed: dict[str, set[int]], read_file) -> list[dict[str, Any]]:
    """Scenarios whose lines (or whose file's header) the change touched."""
    touched = []
    for path in sorted(changed):
        text = read_file(path)
        if text is None:  # the change deleted the file
            continue
        header_end, blocks = scenario_blocks(text)
        lines = changed[path]
        header_touched = any(line <= header_end for line in lines)
        for block in blocks:
            if header_touched or any(block["start"] <= line <= block["end"] for line in lines):
                touched.append({"path": path, **block})
    return touched


def scenario_results(reports: list[list[dict[str, Any]]], touched: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Each touched scenario with every status the reports recorded for it."""
    out = []
    for scenario in touched:
        statuses: list[str] = []
        tags: set[str] = set()
        for report in reports:
            for feature in report:
                for element in feature.get("elements") or []:
                    if element.get("type") != "scenario":
                        continue
                    path, _, line = str(element.get("location", "")).rpartition(":")
                    # SSH suites report repo-relative paths (tests/...); GUI
                    # suites run in the guest from a copy and report
                    # bluefin-tests/tests/... (run 46269569920).
                    if not line.isdigit() or not (path == scenario["path"] or path.endswith("/" + scenario["path"])):
                        continue
                    if scenario["start"] <= int(line) <= scenario["end"]:
                        statuses.append(str(element.get("status") or "unknown"))
                        tags.update(str(tag).lstrip("@") for tag in element.get("tags") or [])
        out.append({**scenario, "statuses": statuses, "tags": sorted(tags)})
    return out


def expected_skip(result: dict[str, Any], image: str) -> bool:
    """A touched scenario the suites skip on this image on purpose."""
    skip_tags = EXPECTED_SKIP_TAGS.get(image.split("@", 1)[0], frozenset())
    statuses = result["statuses"]
    return bool(statuses) and all(s == "skipped" for s in statuses) and bool(skip_tags & set(result.get("tags") or []))


def verdict(results: list[dict[str, Any]], run_ok: bool, image: str = "") -> str:
    """``pass`` (close), ``fail`` (keep open) or ``incomplete`` (keep open).

    Every touched scenario must have passed, or be skipped on purpose on this
    image (``EXPECTED_SKIP_TAGS``), and at least one must have passed: a fix
    whose scenarios were all skipped proved nothing on this image.
    """
    if not run_ok or not results:
        return "incomplete"
    passed = 0
    for result in results:
        statuses = result["statuses"]
        if statuses and all(status == "passed" for status in statuses):
            passed += 1
        elif not expected_skip(result, image):
            return "fail"
    return "pass" if passed else "fail"


def render_comment(plan: dict[str, Any], issue: int, results: list[dict[str, Any]], outcome: str, run_url: str) -> str:
    lines = [MARKER.format(sha=plan["sha"], issue=issue)]
    where = f"`{plan['image']}` at {plan['sha'][:12]} (PR #{plan['pr']})"
    if outcome == "pass":
        skipped = any(expected_skip(r, plan["image"]) for r in results)
        also = " (or is skipped there on purpose)" if skipped else ""
        lines.append(f"**Validated after merge:** every scenario #{plan['pr']} changed passed{also} on {where}. Closing.")
    elif outcome == "fail":
        lines.append(f"**Not validated yet:** a scenario #{plan['pr']} changed did not pass on {where}, so this stays open.")
    else:
        lines.append(f"**Validation did not finish** on {where}, so this stays open. Re-run it by hand (AGENTS.md, \"Validating a fix for another image\").")
    suites = ", ".join(plan["suites"]) or "none the workflow can boot (validate by hand)"
    lines += ["", f"Run: {run_url}", f"Suites: {suites}", ""]
    for result in results:
        statuses = ", ".join(result["statuses"]) or "did not run"
        if expected_skip(result, plan["image"]):
            statuses += " (skipped on this image on purpose)"
        lines.append(f"- `{result['path']}:{result['line']}` {result['name']}: {statuses}")
    if outcome == "fail":
        lines += [
            "",
            "A scenario tagged `@retry` that passed on a retry still reads failed here, because retries don't write"
            " `results.json`. If that's the case, check the job log and close by hand.",
        ]
    return "\n".join(lines) + "\n"


# --- GitHub and git access (thin wrappers; the logic above is pure) --------


def _gh_json(*args: str) -> Any:
    out = subprocess.run(["gh", "api", *args], check=True, capture_output=True, text=True).stdout
    return json.loads(out)


def _gh_list(path: str) -> list[Any]:
    """Every item of a paginated list endpoint (``--slurp`` wraps the pages)."""
    pages = _gh_json("--paginate", "--slurp", path)
    return [item for page in pages for item in page]


def _git(*args: str) -> str:
    return subprocess.run(["git", *args], check=True, capture_output=True, text=True).stdout


def _read_at(sha: str):
    def read(path: str) -> str | None:
        result = subprocess.run(["git", "show", f"{sha}:{path}"], capture_output=True, text=True)
        return result.stdout if result.returncode == 0 else None

    return read


def build_plan(repo: str, sha: str, pr: dict[str, Any], commit_messages: list[str], diff_text: str, read_file) -> dict[str, Any]:
    plan: dict[str, Any] = {"repo": repo, "sha": sha, "pr": pr["number"], "run": False}
    issues = reference_only_issues(pr.get("body") or "", commit_messages, repo)
    if not issues:
        return {**plan, "skip": "no Refs-only issue"}
    image, why = validate_on_image(pr.get("body") or "")
    if image is None:
        return {**plan, "skip": why, "issues": issues}
    touched = touched_scenarios(changed_new_lines(diff_text), read_file)
    if not touched:
        return {**plan, "skip": "no changed scenario to validate", "issues": issues, "image": image}
    return {**plan, "run": True, "issues": issues, "image": image, "touched": touched}


def cmd_plan(args: argparse.Namespace) -> int:
    repo, sha = args.repo, args.sha
    if args.pr:
        pr = _gh_json(f"repos/{repo}/pulls/{args.pr}")
        if not pr.get("merged"):
            print(json.dumps({"run": False, "skip": "PR is not merged"}))
            return 0
        sha = pr["merge_commit_sha"]
    else:
        merged = [p for p in _gh_json(f"repos/{repo}/commits/{sha}/pulls") if p.get("merged_at") and p.get("merge_commit_sha") == sha]
        if not merged:
            print(json.dumps({"run": False, "sha": sha, "skip": "no merged PR for this commit"}))
            return 0
        pr = _gh_json(f"repos/{repo}/pulls/{merged[0]['number']}")
    commits = _gh_list(f"repos/{repo}/pulls/{pr['number']}/commits")
    messages = [c["commit"]["message"] for c in commits]
    diff_text = _git("diff", "-U0", f"{sha}^1", sha, "--", "*.feature")
    plan = build_plan(repo, sha, pr, messages, diff_text, _read_at(sha))
    print(json.dumps(plan, indent=2))
    return 0


def _load_reports(results_dir: Path) -> list[list[dict[str, Any]]]:
    reports = []
    for path in sorted(results_dir.rglob("results.json")):
        data, _complete = load_report(path.read_text())
        reports.append(data)
    return reports


def _already_commented(repo: str, issue: int, marker: str) -> bool:
    comments = _gh_list(f"repos/{repo}/issues/{issue}/comments")
    return any(marker in (c.get("body") or "") for c in comments)


def _issue_open(repo: str, issue: int) -> bool:
    return _gh_json(f"repos/{repo}/issues/{issue}").get("state") == "open"


def cmd_report(args: argparse.Namespace) -> int:
    plan = json.loads(Path(args.plan).read_text())
    plan["suites"] = [s for s in args.suites.split(",") if s]
    if args.image_ref:
        plan["image"] = args.image_ref
    if not plan.get("run"):
        print("nothing to report:", plan.get("skip", "no plan"))
        return 0
    reports = _load_reports(Path(args.results_dir))
    # "failure" still has per-scenario results to judge (a red suite is what
    # e2e.yml reports when any scenario fails); "external" is a dry run that
    # reads an earlier run's artifacts. Anything else (cancelled, skipped, a
    # VM that never booted) leaves nothing trustworthy to judge.
    run_ok = args.validate_result in ("success", "external") or (args.validate_result == "failure" and bool(reports))
    results = scenario_results(reports, plan["touched"])
    outcome = verdict(results, run_ok and bool(reports), plan["image"])
    for issue in plan["issues"]:
        body = render_comment(plan, issue, results, outcome, args.run_url)
        marker = MARKER.format(sha=plan["sha"], issue=issue)
        if args.dry_run:
            print(f"--- issue #{issue}: {'close' if outcome == 'pass' else 'comment, keep open'}\n{body}")
            continue
        # Close first, then comment: a close that fails must not leave a
        # "Closing" comment on an open issue that the marker then hides from a
        # re-run. A re-run closes an issue a previous run commented on but
        # could not close, and comments on one it closed but could not
        # comment on.
        if outcome == "pass" and _issue_open(plan["repo"], issue):
            subprocess.run(["gh", "issue", "close", str(issue), "-R", plan["repo"], "--reason", "completed"], check=True)
        if _already_commented(plan["repo"], issue, marker):
            print(f"issue #{issue}: {outcome}; already commented for {plan['sha'][:12]}")
            continue
        subprocess.run(["gh", "issue", "comment", str(issue), "-R", plan["repo"], "--body-file", "-"], input=body, text=True, check=True)
        print(f"issue #{issue}: {outcome}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    plan = sub.add_parser("plan")
    plan.add_argument("--repo", required=True)
    plan.add_argument("--sha", default="")
    plan.add_argument("--pr", type=int, default=0)
    report = sub.add_parser("report")
    report.add_argument("--plan", required=True)
    report.add_argument("--suites", default="")
    report.add_argument("--image-ref", default="")
    report.add_argument("--results-dir", required=True)
    report.add_argument("--validate-result", default="")
    report.add_argument("--run-url", required=True)
    report.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    return cmd_plan(args) if args.command == "plan" else cmd_report(args)


if __name__ == "__main__":
    raise SystemExit(main())

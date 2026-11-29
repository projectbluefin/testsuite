#!/usr/bin/env python3
"""Report merged Refs validation results and close issues only on evidence of a pass."""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path


def feature_path(value: object) -> str:
    if not isinstance(value, str):
        return ""
    path = re.sub(r":\d+$", "", value).removeprefix("./")
    if not path.startswith("tests/"):
        at = path.find("/tests/")
        path = path[at + 1:] if at >= 0 else path
    return path


def load_results(root: Path, suites: str, image: str) -> tuple[dict[tuple[str, str], list[str]], list[str]]:
    results: dict[tuple[str, str], list[str]] = {}
    errors: list[str] = []
    files = sorted(root.rglob("results.json")) if root.is_dir() else []
    if not files:
        return results, ["No results.json artifacts were available."]

    # The reusable workflow uploads one named artifact per selected suite. Keep
    # directories intact on download so a missing suite cannot look like a pass.
    # Mirror the reusable workflow's matrix expansion and artifact naming.
    # Requiring every shard prevents a partial download from closing issues.
    selected = [s.strip() for s in suites.split(",") if s.strip()]
    if not selected:
        errors.append("No validation suites were selected.")
    image_name = image.lower().split("/")[-1].split(":")[0].split("@")[0]
    slug = re.sub(r"[^A-Za-z0-9._-]+", "-", image).strip("-").lower()
    expected = []
    for suite in selected:
        if suite == "smoke":
            expected.extend(("smoke-a", "smoke-b", "smoke-firefox"))
        elif suite == "common" and "dakota" not in image_name:
            expected.extend(("common-a", "common-b"))
        else:
            expected.append(suite)
    for suite in expected:
        artifact = root / f"e2e-results-{slug}-{suite}"
        if not artifact.is_dir():
            errors.append(f"Missing results artifact for suite {suite}.")
        elif not any(artifact.rglob("results.json")):
            errors.append(f"Results artifact for suite {suite} has no results.json.")

    for file in files:
        try:
            report = json.loads(file.read_text(encoding="utf-8"))
            if not isinstance(report, list) or not report:
                raise ValueError("expected a non-empty feature list")
            for feature in report:
                if not isinstance(feature, dict) or not isinstance(feature.get("elements"), list):
                    raise ValueError("expected a feature with an elements list")
                default_path = feature_path(feature.get("location") or feature.get("uri") or feature.get("filename"))
                for element in feature["elements"]:
                    if not isinstance(element, dict):
                        raise ValueError("expected a scenario object")
                    if element.get("type") == "background":
                        continue
                    if element.get("type") != "scenario":
                        raise ValueError("unknown element type")
                    path = feature_path(element.get("location")) or default_path
                    name, status = element.get("name"), element.get("status")
                    if (not path or not isinstance(name, str) or not name or
                            not isinstance(status, str) or not status.strip()):
                        raise ValueError("scenario lacks a valid location, name, or status")
                    results.setdefault((path, name), []).append(status)
        except (OSError, UnicodeError, json.JSONDecodeError, ValueError, TypeError) as exc:
            errors.append(f"Malformed or unreadable results {file}: {exc}")
    return results, errors


def build_report(plan: dict, results_dir: Path, run_url: str, validation_result: str) -> tuple[str, bool]:
    scenarios = [(item["path"], item["name"]) for item in plan["scenarios"]]
    header = f"Refs validation for PR #{plan['pr']} ({plan['sha']}).\n\nImage: {plan['image']}\nRun: {run_url}\n"
    if plan.get("reason"):
        return header + f"\nAutomatic validation is not possible: {plan['reason']}. Validate manually; this issue remains open.\n", False
    if not plan["work"] or validation_result not in {"success", "failure"}:
        return header + f"\nValidation could not run (workflow result: {validation_result}); this issue remains open.\n", False

    results, errors = load_results(results_dir, plan["suites"], plan["image"])
    touched = set(scenarios)
    lines = [header, "Touched scenarios:"]
    all_passed = bool(scenarios)
    for path, name in scenarios:
        statuses = results.get((path, name), [])
        outcome = ", ".join(statuses) if statuses else "missing"
        lines.append(f"- {path} — {name}: {outcome}")
        if not statuses or any(status != "passed" for status in statuses):
            all_passed = False
    if not scenarios:
        errors.append("No touched scenarios were selected.")
    unrelated = [(key, statuses) for key, statuses in sorted(results.items())
                 if key not in touched and any(s != "passed" for s in statuses)]
    if unrelated:
        lines.append("\nNon-PR scenarios not passed:")
        for (path, name), statuses in unrelated:
            lines.append(f"- {path} — {name}: {', '.join(statuses)}")
    # A failed workflow with only green or skipped scenarios signals a failure
    # outside the recorded tests (e.g. VM setup or a missing shard).
    if validation_result == "failure" and not any(
        s not in {"passed", "skipped"}
        for statuses in results.values() for s in statuses
    ):
        errors.append("The validation workflow failed without a recorded scenario failure; infrastructure or artifact evidence may be incomplete.")
    if errors:
        lines.append("\nValidation evidence problems:")
        lines.extend(f"- {error}" for error in errors)
    close = all_passed and not errors
    lines.append("\nAll touched scenarios passed; closing this issue." if close else "\nValidation did not establish that all touched scenarios passed; this issue remains open.")
    return "\n".join(lines) + "\n", close


def validate_plan(plan: object) -> dict:
    if not isinstance(plan, dict) or not isinstance(plan.get("work"), bool):
        raise ValueError("invalid plan")
    if (not isinstance(plan.get("issues"), list) or
        any(type(i) is not int or i <= 0 for i in plan["issues"]) or
        type(plan.get("pr")) is not int or plan["pr"] <= 0 or
        not all(isinstance(plan.get(k), str) for k in ("image", "suites", "sha")) or
        not isinstance(plan.get("scenarios"), list) or
        any(not isinstance(s, dict) or not all(isinstance(s.get(k), str) and s[k] for k in ("path", "name")) for s in plan["scenarios"])):
        raise ValueError("invalid plan fields")
    if "reason" in plan and (not isinstance(plan["reason"], str) or not plan["reason"]):
        raise ValueError("invalid plan reason")
    return plan


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--plan", required=True, type=Path)
    parser.add_argument("--results", required=True, type=Path)
    parser.add_argument("--run-url", required=True)
    parser.add_argument("--validation-result", required=True)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    try:
        plan = validate_plan(json.loads(args.plan.read_text(encoding="utf-8")))
        if args.dry_run and args.validation_result == "skipped" and plan["work"]:
            listed = "\n".join(f"- {s['path']} — {s['name']}" for s in plan["scenarios"])
            body = (f"Refs validation for PR #{plan['pr']} ({plan['sha']}) would run on {plan['image']} "
                    f"(suites: {plan['suites']}).\n\n"
                    f"Scenarios that must pass to close the issue:\n{listed}\n")
            close = False
        else:
            body, close = build_report(plan, args.results, args.run_url, args.validation_result)
    except (OSError, UnicodeError, json.JSONDecodeError, ValueError) as exc:
        print(f"Cannot report validation: {exc}", file=sys.stderr)
        return 1
    failed = False
    for issue in dict.fromkeys(plan["issues"]):
        print(f"Issue #{issue}: comment\n{body}", flush=True)
        if args.dry_run:
            print(f"Issue #{issue}: {'would close' if close else 'leave open'} (dry run)", flush=True)
            continue
        try:
            subprocess.run(["gh", "issue", "comment", str(issue), "--body-file", "-"], input=body, text=True, check=True)
            if close:
                subprocess.run(["gh", "issue", "close", str(issue)], check=True)
        except (OSError, subprocess.CalledProcessError) as exc:
            print(f"Issue #{issue}: GitHub action failed: {exc}", file=sys.stderr)
            failed = True
    return int(failed)


if __name__ == "__main__":
    raise SystemExit(main())

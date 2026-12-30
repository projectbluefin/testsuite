"""The manual run form must offer every suite e2e.yml can run (#1769)."""

from __future__ import annotations

import re
from pathlib import Path

import yaml

WORKFLOWS = Path(__file__).resolve().parents[2] / ".github" / "workflows"


def _listed_suites(workflow: str, trigger: str) -> set[str]:
    data = yaml.safe_load((WORKFLOWS / workflow).read_text(encoding="utf-8"))
    # PyYAML reads the bare key `on` as the boolean True.
    description = data[True][trigger]["inputs"]["suites"]["description"]
    match = re.search(r"Comma-separated suites: ([a-z,-]+)", description)
    assert match, f"{workflow}: the suites description names no suite list"
    return set(match.group(1).split(","))


def test_manual_form_lists_every_e2e_suite():
    assert _listed_suites("manual.yml", "workflow_dispatch") == _listed_suites("e2e.yml", "workflow_call")

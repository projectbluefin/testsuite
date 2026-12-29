"""A file moved out of a tested folder must still count as a change there."""

import re
from pathlib import Path

import pytest

WORKFLOWS = Path(__file__).resolve().parents[2] / ".github/workflows"


@pytest.mark.parametrize(
    "name", ["pr-vm-check.yml", "refs-validation.yml", "update-v1-tag.yml"]
)
def test_changed_file_list_keeps_the_old_path_of_a_move(name):
    text = (WORKFLOWS / name).read_text(encoding="utf-8")
    diffs = re.findall(r"^\s*(git diff .*--name-only.*)$", text, re.MULTILINE)
    assert diffs, f"{name} no longer lists changed files with git diff"
    for command in diffs:
        assert "--no-renames" in command, command

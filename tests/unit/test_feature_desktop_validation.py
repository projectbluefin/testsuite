"""The desktop-file validation step must name the files that fail.

It used to print only a count, so a red run did not say which launcher was
broken.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest
from parse import Parser

REPO = Path(__file__).parents[2]
FEATURE = REPO / "tests/common/features/common_desktop_entries.feature"


def _run_check(root: Path, validator: str) -> subprocess.CompletedProcess:
    """Run the feature's shell command with a fake ``desktop-file-validate``."""
    line = next(
        line
        for line in FEATURE.read_text().splitlines()
        if line.lstrip().startswith("*") and "desktop-file-validate" in line
    )
    matched = Parser('Run SSH command: "{cmd}"').parse(line.split("*", 1)[1].strip())
    assert matched, f"step text does not match the SSH step: {line}"
    apps = root / "applications"
    apps.mkdir()
    (apps / "broken.desktop").write_text("[Desktop Entry]\n")
    shim = root / "bin/desktop-file-validate"
    shim.parent.mkdir()
    shim.write_text(f"#!/bin/sh\n{validator}\n")
    shim.chmod(0o755)
    env = dict(os.environ, PATH=f"{shim.parent}:{os.environ.get('PATH', '/usr/bin:/bin')}")
    command = matched.named["cmd"].replace("/usr/share/applications", str(apps))
    return subprocess.run(["bash", "-c", command], capture_output=True, text=True, env=env)


def test_validation_error_fails_and_names_the_file(tmp_path):
    result = _run_check(tmp_path, 'echo "$1: error: missing Name"; exit 1')
    assert result.returncode != 0
    assert "broken.desktop: error: missing Name" in result.stdout


@pytest.mark.parametrize(
    "validator",
    ["exit 0", 'echo "$1: warning: deprecated key"'],
    ids=["clean", "warning-only"],
)
def test_no_validation_error_passes(validator, tmp_path):
    result = _run_check(tmp_path, validator)
    assert result.returncode == 0, result.stdout + result.stderr

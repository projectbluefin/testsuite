"""The desktop-file validation steps must name failures and check fixed files.

The base-image sample used to hash from an unsorted ``find``, so two runs on the
same image digest could validate different files. It is also quarantined on an
upstream GNOME translation bug, so a second scenario validates the launchers
Common ships by name and keeps that coverage running. That scenario requires
only the entries each image ships: Dakota and Utah drop three Bluefin launchers.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest
from parse import Parser

REPO = Path(__file__).parents[2]
FEATURE = REPO / "tests/common/features/common_desktop_entries.feature"

SAMPLE = "Sample of installed desktop files passes validation"
COMMON = "Every desktop entry Common ships passes validation"

COMMON_FILES = (
    "bluefin-help.desktop",
    "discourse.desktop",
    "documentation.desktop",
    "noop.desktop",
    "system-update.desktop",
    "io.projectbluefin.Report.desktop",
    "io.projectbluefin.chairlift.desktop",
)

# Dakota (elements/bluefin/common.bst) and Utah (scripts/configure-services.sh)
# drop the System Update, Community and Documentation launchers because
# Control Center duplicates them.
SHORT_FILES = tuple(
    name for name in COMMON_FILES
    if name not in {"discourse.desktop", "documentation.desktop", "system-update.desktop"}
)

BROKEN_VALIDATOR = """\
rc=0
for f in "$@"; do
  if grep -q BROKEN "$f"; then
    echo "$f: error: broken desktop entry"
    rc=1
  fi
done
exit $rc
"""


def _command(scenario: str) -> str:
    """Return the SSH command of a scenario's ``desktop-file-validate`` step."""
    lines = FEATURE.read_text().splitlines()
    start = next(
        index
        for index, line in enumerate(lines)
        if line.strip() == f"Scenario: {scenario}"
    )
    for line in lines[start + 1 :]:
        stripped = line.strip()
        if stripped.startswith("Scenario:"):
            break
        if stripped.startswith("*") and "desktop-file-validate" in stripped:
            matched = Parser('Run SSH command: "{cmd}"').parse(
                stripped.split("*", 1)[1].strip()
            )
            assert matched, f"step text does not match the SSH step: {line}"
            return matched.named["cmd"]
    raise AssertionError(f"no desktop-file-validate step in scenario {scenario!r}")


def _run(
    root: Path,
    scenario: str,
    validator: str,
    files: tuple[str, ...] = ("broken.desktop",),
    contents: dict[str, str] | None = None,
    image_id: str = "bluefin",
) -> subprocess.CompletedProcess:
    """Run a scenario's shell command with a fake ``desktop-file-validate``."""
    os_release = root / "os-release"
    os_release.write_text(f"ID={image_id}\nIMAGE_ID={image_id}\n")
    apps = root / "applications"
    apps.mkdir()
    for name in files:
        (apps / name).write_text((contents or {}).get(name, "[Desktop Entry]\n"))
    shim = root / "bin/desktop-file-validate"
    shim.parent.mkdir()
    shim.write_text(f"#!/bin/sh\n{validator}\n")
    shim.chmod(0o755)
    env = dict(
        os.environ,
        PATH=f"{shim.parent}:{os.environ.get('PATH', '/usr/bin:/bin')}",
    )
    command = (
        _command(scenario)
        .replace("/usr/share/applications", str(apps))
        .replace("/etc/os-release", str(os_release))
    )
    return subprocess.run(["bash", "-c", command], capture_output=True, text=True, env=env)


def test_sample_fails_and_names_the_broken_file(tmp_path):
    result = _run(
        tmp_path,
        SAMPLE,
        'echo "$1: error: missing Name"; exit 1',
    )
    assert result.returncode != 0
    assert "broken.desktop: error: missing Name" in result.stdout


@pytest.mark.parametrize(
    "validator",
    ["exit 0", 'echo "$1: warning: deprecated key"'],
    ids=["clean", "warning-only"],
)
def test_sample_passes_without_errors(validator, tmp_path):
    result = _run(tmp_path, SAMPLE, validator)
    assert result.returncode == 0, result.stdout + result.stderr


def test_sample_validates_the_same_sorted_files_on_every_run(tmp_path):
    """Unsorted directory order would validate a different 20 files here."""
    names = tuple(f"sample-{index:02d}.desktop" for index in range(25, 0, -1))
    log = tmp_path / "validated.txt"
    validator = f'printf \'%s\\n\' "$@" >> "{log}"'
    result = _run(tmp_path, SAMPLE, validator, files=names)
    assert result.returncode == 0, result.stdout + result.stderr
    validated = [Path(line).name for line in log.read_text().splitlines() if line]
    assert validated == sorted(names)[:20]


@pytest.mark.parametrize(
    "image_id, files",
    [("bluefin", COMMON_FILES), ("dakota", SHORT_FILES), ("utah", SHORT_FILES)],
    ids=["bluefin", "dakota", "utah"],
)
def test_common_entries_pass_when_clean(image_id, files, tmp_path):
    result = _run(tmp_path, COMMON, "exit 0", files=files, image_id=image_id)
    assert result.returncode == 0, result.stdout + result.stderr


def test_common_entries_fail_and_name_a_broken_launcher(tmp_path):
    result = _run(
        tmp_path,
        COMMON,
        BROKEN_VALIDATOR,
        files=COMMON_FILES,
        contents={"discourse.desktop": "BROKEN\n"},
    )
    assert result.returncode != 0
    assert "discourse.desktop: error: broken desktop entry" in result.stdout


@pytest.mark.parametrize(
    "image_id, files",
    [
        ("bluefin", tuple(n for n in COMMON_FILES if n != "io.projectbluefin.chairlift.desktop")),
        ("dakota", tuple(n for n in SHORT_FILES if n != "io.projectbluefin.chairlift.desktop")),
        ("utah", tuple(n for n in SHORT_FILES if n != "io.projectbluefin.chairlift.desktop")),
    ],
    ids=["bluefin", "dakota", "utah"],
)
def test_common_entries_fail_when_a_shipped_entry_is_missing(image_id, files, tmp_path):
    result = _run(tmp_path, COMMON, "exit 0", files=files, image_id=image_id)
    assert result.returncode != 0
    assert "io.projectbluefin.chairlift.desktop" in result.stdout


def test_common_entries_fail_when_a_trimmed_entry_is_broken(tmp_path):
    result = _run(
        tmp_path,
        COMMON,
        BROKEN_VALIDATOR,
        files=SHORT_FILES,
        contents={"bluefin-help.desktop": "BROKEN\n"},
        image_id="dakota",
    )
    assert result.returncode != 0
    assert "bluefin-help.desktop: error: broken desktop entry" in result.stdout


def test_common_entries_ignore_a_broken_base_image_file(tmp_path):
    """The Common scenario must not depend on what the base image ships."""
    result = _run(
        tmp_path,
        COMMON,
        BROKEN_VALIDATOR,
        files=COMMON_FILES + ("gnome-wifi-panel.desktop",),
        contents={"gnome-wifi-panel.desktop": "BROKEN\n"},
    )
    assert result.returncode == 0, result.stdout + result.stderr

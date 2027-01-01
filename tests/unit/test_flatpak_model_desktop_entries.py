"""The Flatpak-only check must count visible /usr/bin launchers, not hidden helpers."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest
from parse import Parser

FEATURE = Path(__file__).parents[1] / "common/features/common_flatpak_model.feature"
SCENARIO = "No graphical RPM desktop entries point to /usr/bin executables"

VISIBLE = "[Desktop Entry]\nName=App\nExec=/usr/bin/app\n"


def _count(root: Path, entries: dict[str, str]) -> str:
    """Run the scenario's own SSH command against fixture launchers."""
    apps = root / "applications"
    apps.mkdir()
    for name, text in entries.items():
        (apps / name).write_text(text)
    lines = [line.strip() for line in FEATURE.read_text().splitlines()]
    step = lines[lines.index(f"Scenario: {SCENARIO}") + 1]
    matched = Parser('* Run SSH command: "{cmd}"').parse(step)
    assert matched, f"step text does not match the SSH step: {step}"
    # Relative path: the command also drops any path containing "just".
    command = matched.named["cmd"].replace("/usr/share/applications/", "applications/")
    result = subprocess.run(
        ["bash", "-c", command], capture_output=True, text=True, cwd=root
    )
    assert result.returncode == 0, result.stderr
    return result.stdout


@pytest.mark.parametrize(
    ("entry", "expected"),
    [
        (VISIBLE, "1"),
        (VISIBLE + "NoDisplay=false\n", "1"),
        (VISIBLE + "NoDisplay=true\n", "0"),
        ("[Desktop Entry]\nName=App\nExec=flatpak run org.example.App\n", "0"),
    ],
    ids=["visible", "explicitly-visible", "hidden-helper", "flatpak"],
)
def test_counts_only_visible_usr_bin_launchers(entry, expected, tmp_path):
    assert _count(tmp_path, {"org.example.App.desktop": entry}) == expected


def test_a_visible_launcher_is_counted_among_hidden_helpers(tmp_path):
    entries = {
        "emoji-picker.desktop": VISIBLE + "NoDisplay=true\n",
        "org.example.App.desktop": VISIBLE,
    }
    assert _count(tmp_path, entries) == "1"

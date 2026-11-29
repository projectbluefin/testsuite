"""Unit tests for scripts/flatpak_preinstall.py.

The parser is split out of ``scripts/startup_lane.py`` so the smoke suite can
check what an image declares without importing the lane's YAML dependency,
which the behave dry-run container does not install (it failed the "Behave
dry-run" check when the step module imported the lane).
"""

import subprocess
import sys
from pathlib import Path

from scripts import flatpak_preinstall as preinstall

REPO = Path(__file__).resolve().parents[2]


def _dump(*blocks: tuple[str, str]) -> str:
    """Collector output for (path, body) pairs, as startup_lane_collect.sh prints it."""
    return "".join(f"@@ preinstall-file {path}\n{body}" for path, body in blocks)


def _app(ref: str, branch: str = "stable", install: str | None = None) -> str:
    body = f"[Flatpak Preinstall {ref}]\nBranch={branch}\n"
    if install is not None:
        body += f"Install={install}\n"
    return body


def test_imports_without_pyyaml():
    code = (
        "import sys; sys.modules['yaml'] = None; "
        "from scripts.flatpak_preinstall import declared_preinstalls; "
        "print(declared_preinstalls([]))"
    )
    result = subprocess.run(
        [sys.executable, "-c", code], cwd=REPO, capture_output=True, text=True
    )
    assert result.returncode == 0, result.stderr


def test_parse_sections_splits_blocks():
    sections = preinstall.parse_sections("@@ one\nbody\n@@ two arg\nmore\n")
    assert sections == [("one", "", "body"), ("two", "arg", "more")]


def test_declares_a_ref_and_its_branch():
    dump = _dump(("/usr/share/flatpak/preinstall.d/10-apps.preinstall", _app("org.gnome.Papers")))
    assert preinstall.declared_preinstalls(preinstall.parse_sections(dump)) == {
        "org.gnome.Papers": "stable"
    }


def test_etc_file_overrides_usr_with_the_same_name():
    dump = _dump(
        ("/usr/share/flatpak/preinstall.d/10-apps.preinstall", _app("org.gnome.Papers")),
        ("/etc/flatpak/preinstall.d/10-apps.preinstall", _app("org.example.Other")),
    )
    assert preinstall.declared_preinstalls(preinstall.parse_sections(dump)) == {
        "org.example.Other": "stable"
    }


def test_install_false_removes_the_ref():
    dump = _dump(
        ("/usr/share/flatpak/preinstall.d/10-apps.preinstall", _app("org.gnome.Papers")),
        ("/etc/flatpak/preinstall.d/90-opt-out.preinstall", _app("org.gnome.Papers", install="false")),
    )
    assert preinstall.declared_preinstalls(preinstall.parse_sections(dump)) == {}


def test_no_preinstall_files_declares_nothing():
    assert preinstall.declared_preinstalls(preinstall.parse_sections("")) == {}


def test_startup_lane_keeps_its_public_names():
    from scripts import startup_lane as lane

    assert lane.declared_preinstalls([]) == {}
    assert lane.parse_sections("@@ a\nb\n") == [("a", "", "b")]
    assert lane.parse_keyfile("[x]\ny=1\n").get("x", "y") == "1"

"""Unit tests for tests/shared/startup_evidence.py.

The parser is shared by ``scripts/startup_lane.py`` and the smoke suite's
"app that the image ships" steps. It lives under ``tests/shared`` because the
guest stages ``tests/`` but not ``scripts/``, and it uses only the standard
library because the behave dry-run container does not install PyYAML
(testsuite#1433: importing it through the lane failed "Behave dry-run").
"""

import subprocess
import sys
from pathlib import Path

from tests.shared import startup_evidence as evidence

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
        "from tests.shared.startup_evidence import declared_preinstalls; "
        "print(declared_preinstalls([]))"
    )
    result = subprocess.run(
        [sys.executable, "-c", code], cwd=REPO, capture_output=True, text=True
    )
    assert result.returncode == 0, result.stderr


def test_parse_sections_splits_blocks():
    sections = evidence.parse_sections("@@ one\nbody\n@@ two arg\nmore\n")
    assert sections == [("one", "", "body"), ("two", "arg", "more")]


def test_declares_a_ref_and_its_branch():
    dump = _dump(("/usr/share/flatpak/preinstall.d/10-apps.preinstall", _app("org.gnome.Papers")))
    assert evidence.declared_preinstalls(evidence.parse_sections(dump)) == {
        "org.gnome.Papers": "stable"
    }


def test_etc_file_overrides_usr_with_the_same_name():
    dump = _dump(
        ("/usr/share/flatpak/preinstall.d/10-apps.preinstall", _app("org.gnome.Papers")),
        ("/etc/flatpak/preinstall.d/10-apps.preinstall", _app("org.example.Other")),
    )
    assert evidence.declared_preinstalls(evidence.parse_sections(dump)) == {
        "org.example.Other": "stable"
    }


def test_install_false_removes_the_ref():
    dump = _dump(
        ("/usr/share/flatpak/preinstall.d/10-apps.preinstall", _app("org.gnome.Papers")),
        ("/etc/flatpak/preinstall.d/90-opt-out.preinstall", _app("org.gnome.Papers", install="false")),
    )
    assert evidence.declared_preinstalls(evidence.parse_sections(dump)) == {}


def test_no_preinstall_files_declares_nothing():
    assert evidence.declared_preinstalls(evidence.parse_sections("")) == {}


def test_startup_lane_keeps_its_public_names():
    from scripts import startup_lane as lane

    assert lane.declared_preinstalls([]) == {}
    assert lane.parse_sections("@@ a\nb\n") == [("a", "", "b")]
    assert lane.parse_keyfile("[x]\ny=1\n").get("x", "y") == "1"


def test_default_flatpaks_read_brewfile_entries_only():
    brewfile = (
        "# Default system-wide flatpaks for Bluefin\n"
        'flatpak "org.gnome.Papers"\n'
        "flatpak 'org.gnome.baobab'\n"
        'brew "jq"\n'
        'cask "ghostty"\n'
        '  flatpak   "org.gnome.Loupe"  # trailing comment is fine\n'
    )
    assert evidence.declared_default_flatpaks(brewfile) == {
        "org.gnome.Papers",
        "org.gnome.baobab",
        "org.gnome.Loupe",
    }


def test_default_flatpaks_ignores_comments_and_empty_input():
    assert evidence.declared_default_flatpaks('# flatpak "org.example.Commented"\n') == set()
    assert evidence.declared_default_flatpaks("") == set()
    assert evidence.declared_default_flatpaks(None) == set()

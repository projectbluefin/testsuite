"""Guest runtime requirements installed by the extension-validation lane (#1496).

SJC Gold's helper imports curl_cffi from the desktop user's system python3, and
the gnome-e2e action installs ``tests/extensions/requirements-guest.txt`` with
``--require-hashes``. A requirement added without a hash, or an install that
loses that flag, would silently turn the dependency into an unverified
download, so these tests pin the lock file shape and the install command.
"""

from __future__ import annotations

import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
REQUIREMENTS = REPO_ROOT / "tests" / "extensions" / "requirements-guest.txt"
ACTION = REPO_ROOT / ".github" / "actions" / "gnome-e2e" / "action.yml"

_HASH = re.compile(r"--hash=sha256:[0-9a-f]{64}\b")
_PIN = re.compile(r"([A-Za-z0-9_.-]+)==([^;\s]+)")


def _requirements() -> list[str]:
    """Return logical requirement lines, joining backslash continuations."""
    entries: list[str] = []
    pending: list[str] = []
    for raw in REQUIREMENTS.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.endswith("\\"):
            pending.append(line[:-1].strip())
            continue
        pending.append(line)
        entries.append(" ".join(pending))
        pending = []
    assert not pending, "requirements-guest.txt ends with a line continuation"
    return [entry for entry in entries if not entry.startswith("-")]


def test_every_guest_requirement_is_pinned_and_hashed() -> None:
    entries = _requirements()
    assert entries, "requirements-guest.txt has no requirements"
    names = set()
    for entry in entries:
        match = _PIN.match(entry)
        assert match, f"not an exact version pin: {entry}"
        names.add(match.group(1).lower())
        assert _HASH.search(entry), f"missing sha256 hash: {entry}"
    assert "curl_cffi" in names


def test_extension_lane_installs_the_lock_file_with_hash_checking() -> None:
    action = ACTION.read_text(encoding="utf-8")
    assert "_testsuite/tests/extensions/requirements-guest.txt" in action
    assert "/tmp/gnome_e2e_guest_requirements.txt" in action
    installs = [line for line in action.splitlines() if "pip install" in line]
    assert installs, "the extension lane never runs pip install"
    hashed = [line for line in installs if "--require-hashes" in line]
    assert hashed, "the extension lane install is not hash-checked"
    command = hashed[0]
    assert "-r /tmp/gnome_e2e_guest_requirements.txt" in command
    assert "--only-binary=:all:" in command
    assert "--user" in command
    assert "sudo -u bluefin-test" in command

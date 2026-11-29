"""Parse the Flatpaks an image declares for itself.

Two declarations are read:

- ``system-flatpaks.Brewfile`` — the image's default system-wide Flatpaks, the
  list ``ujust install-system-flatpaks`` installs (Brewfile syntax).
- ``preinstall.d`` — the refs flatpak-preinstall installs at first boot.

Shared by ``scripts/startup_lane.py`` (startup-qualification evidence) and
``tests/smoke/features/steps/default_apps_steps.py`` (shipped-app check).

It lives under ``tests/shared`` rather than ``scripts`` because the e2e lanes
stage ``tests/<suite>``, ``tests/shared`` and ``tests/__init__.py`` only, not
the ``scripts/`` package: a step module importing ``scripts.startup_lane``
fails to load in the guest (#1433). It also stays free of PyYAML, which only
the lane's inventory loader needs.

An earlier head of #1433 kept this parser next to the lane under ``scripts/``,
which fixed the dry-run's missing PyYAML but not the guest. That is why it lives
here, and why ``scripts/startup_lane.py`` adds the repository root to
``sys.path`` to import it rather than the other way round.
"""

from __future__ import annotations

import configparser
import re
from pathlib import Path

# A Brewfile entry is `flatpak "<app id>"`; other entries (brew, cask, tap) and
# comments are not app declarations.
FLATPAK_BREWFILE_ENTRY = re.compile(r"""^\s*flatpak\s+["']([^"']+)["']""")


def parse_sections(text: str) -> list[tuple[str, str, str]]:
    """Split collector output into (section, argument, body) triples."""
    sections: list[tuple[str, str, str]] = []
    name = arg = None
    body: list[str] = []
    for line in text.splitlines():
        if line.startswith("@@ "):
            if name is not None:
                sections.append((name, arg, "\n".join(body)))
            name, _, arg = line[3:].partition(" ")
            body = []
        elif name is not None:
            body.append(line)
    if name is not None:
        sections.append((name, arg, "\n".join(body)))
    return sections


def parse_keyfile(text: str) -> configparser.ConfigParser:
    parser = configparser.ConfigParser(interpolation=None, strict=False, delimiters=("=",))
    parser.optionxform = str
    parser.read_string(text)
    return parser


def declared_preinstalls(sections) -> dict[str, str]:
    """Refs the image asks flatpak-preinstall to install: {name: branch}."""
    by_basename: dict[str, str] = {}
    for name, arg, body in sections:
        if name == "preinstall-file":
            # Later sections are /etc, which overrides /usr by file name.
            by_basename[Path(arg).name] = body
    wanted: dict[str, str] = {}
    for body in by_basename.values():
        keyfile = parse_keyfile(body)
        for group in keyfile.sections():
            if not group.startswith("Flatpak Preinstall "):
                continue
            ref = group.removeprefix("Flatpak Preinstall ").strip()
            install = keyfile.get(group, "Install", fallback="true").strip().lower()
            if install == "false":
                wanted.pop(ref, None)
            else:
                wanted[ref] = keyfile.get(group, "Branch", fallback="").strip()
    return wanted


def declared_default_flatpaks(text: str) -> set[str]:
    """App ids an image's ``system-flatpaks.Brewfile`` installs system-wide."""
    declared = set()
    for line in (text or "").splitlines():
        match = FLATPAK_BREWFILE_ENTRY.match(line)
        if match:
            declared.add(match.group(1))
    return declared

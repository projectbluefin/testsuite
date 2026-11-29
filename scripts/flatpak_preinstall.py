"""Parse the Flatpak ``preinstall.d`` files an image ships.

Shared by ``scripts/startup_lane.py``, which judges whether the image's own
preinstalls installed, and by the smoke suite's "app that the image ships"
steps, which must check the same declaration. Standard library only: the
smoke suite imports this from a behave step module, where the lane's YAML
dependency is not installed.
"""

from __future__ import annotations

import configparser
from pathlib import Path

PREINSTALL_GROUP = "Flatpak Preinstall "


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
            if not group.startswith(PREINSTALL_GROUP):
                continue
            ref = group.removeprefix(PREINSTALL_GROUP).strip()
            install = keyfile.get(group, "Install", fallback="true").strip().lower()
            if install == "false":
                wanted.pop(ref, None)
            else:
                wanted[ref] = keyfile.get(group, "Branch", fallback="").strip()
    return wanted

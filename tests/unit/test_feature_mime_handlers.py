"""Raw ``xdg-mime`` checks in features must survive images that lack it.

``tests/smoke/features/xdg_open.feature`` keeps its resolution scenarios
``@bluefin`` because Dakota and Utah ship no ``xdg-mime``. An SSH session also
misses the desktop session's ``XDG_DATA_DIRS``, so a Flatpak-installed handler
(``org.gnome.Papers`` on Dakota, per projectbluefin/dakota#1914) is invisible to
the query even where the binary exists.

A ``Run SSH command`` step that calls ``xdg-mime query default`` therefore needs
an image-independent fallback: the shipped default in
``/etc/xdg/mimeapps.list`` (the common layer the common suite exists to check).
Check it first, then the resolution, then a native or exported Flatpak desktop
file. Without the fallback the step fails on any image without ``xdg-mime`` or
whose viewer only registers through a Flatpak — the
``common_desktop_entries.feature`` PDF scenario on dakota:testing after
projectbluefin/dakota#1914, and the HTML scenario on utah:testing, where
``org.mozilla.firefox`` is a system Flatpak whose desktop entry exists only in
``/var/lib/flatpak/exports/share/applications`` (testsuite#1466).
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

REPO = Path(__file__).parents[2]
FEATURES = sorted((REPO / "tests").glob("*/features/**/*.feature"))
SSH_STEP_MARKERS = (
    "Run SSH command:",
    "Run long SSH command:",
    "Run command on VM:",
)
FALLBACK = "/etc/xdg/mimeapps.list"
FLATPAK_EXPORTS = "/var/lib/flatpak/exports/share/applications"


def _raw_xdg_mime_steps() -> Iterator[tuple[Path, int, str]]:
    """Yield ``(path, lineno, line)`` for shell steps that call xdg-mime."""
    for path in FEATURES:
        for lineno, line in enumerate(path.read_text().splitlines(), 1):
            if "xdg-mime query default" not in line:
                continue
            if any(marker in line for marker in SSH_STEP_MARKERS):
                yield path, lineno, line


def test_feature_glob_finds_raw_xdg_mime_steps():
    assert FEATURES, "no feature files found — check the glob"
    assert list(_raw_xdg_mime_steps()), "no raw xdg-mime steps found — check the markers"


def test_raw_xdg_mime_steps_fall_back_to_shipped_defaults():
    offenders = [
        f"{path.relative_to(REPO)}:{lineno}"
        for path, lineno, line in _raw_xdg_mime_steps()
        if FALLBACK not in line
    ]
    assert not offenders, (
        "these raw xdg-mime steps rely on the binary resolving a handler, which "
        f"fails on images without xdg-mime or Flatpak exports: {offenders}. "
        f"Add a '{FALLBACK}' fallback."
    )


def test_raw_xdg_mime_steps_read_flatpak_exports():
    offenders = [
        f"{path.relative_to(REPO)}:{lineno}"
        for path, lineno, line in _raw_xdg_mime_steps()
        if FLATPAK_EXPORTS not in line
    ]
    assert not offenders, (
        "these raw xdg-mime steps only look for a handler in "
        "/usr/share/applications, so a Flatpak-only handler is invisible: "
        f"{offenders}. Add '{FLATPAK_EXPORTS}' to the desktop-file fallback."
    )

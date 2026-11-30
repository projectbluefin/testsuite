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

CI masks the image's first-boot installers and installs its own copy of the
image's default Flatpaks, so an exported desktop entry proves only that the
harness installed the app. Accept it only when the image's own defaults list the
app id (``preinstall.d`` or ``system-flatpaks.Brewfile``); see
``docs/skills/test-authoring/behave/references/flatpak-permissions.md``.

The feature steps are shell, not prose: the unit tests below also run each
command against a temporary filesystem so a quoting bug cannot hide behind
string-presence assertions. Behave captures the step argument verbatim, so
``\\"$f\\"`` reaches the remote shell as a literal backslash-quote and the export
loop tests filenames that include quote characters.
"""

from __future__ import annotations

import os
import subprocess
from collections.abc import Iterator
from pathlib import Path

import pytest
from parse import Parser

REPO = Path(__file__).parents[2]
FEATURES = sorted((REPO / "tests").glob("*/features/**/*.feature"))
SSH_STEP_MARKERS = (
    "Run SSH command:",
    "Run long SSH command:",
    "Run command on VM:",
)
FALLBACK = "/etc/xdg/mimeapps.list"
FLATPAK_EXPORTS = "/var/lib/flatpak/exports/share/applications"
# The image's own declarations of its default Flatpaks. CI masks the image's
# first-boot installers and installs its own copy, so a Flatpak export is
# evidence about the image only when one of these lists the app id.
IMAGE_FLATPAK_DECLARATIONS = (
    "/usr/share/flatpak/preinstall.d",
    "/etc/flatpak/preinstall.d",
    "/usr/share/ublue-os/homebrew/system-flatpaks.Brewfile",
)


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


def test_flatpak_exports_only_count_when_the_image_declares_the_app():
    offenders = []
    for path, lineno, line in _raw_xdg_mime_steps():
        if FLATPAK_EXPORTS not in line:
            continue
        missing = [declared for declared in IMAGE_FLATPAK_DECLARATIONS if declared not in line]
        if missing:
            offenders.append(f"{path.relative_to(REPO)}:{lineno} (missing {', '.join(missing)})")
    assert not offenders, (
        "these raw xdg-mime steps accept a Flatpak export without checking that "
        "the image's own defaults declare the app. CI installs its own copy of "
        "the image's Flatpaks, so the export alone can pass on an image that no "
        f"longer ships the handler: {offenders}. Gate the export on "
        f"{', '.join(IMAGE_FLATPAK_DECLARATIONS)}."
    )


# The image's default Flatpak that supplies each MIME handler in the feature.
FLATPAK_HANDLER_APPS = {
    "text/html": "org.mozilla.firefox",
    "application/pdf": "org.gnome.Papers",
}
SSH_COMMAND_STEP = Parser('Run SSH command: "{cmd}"')
# Absolute roots the step reads. Rewrite them into a temporary tree so the
# command runs against fixtures instead of the machine running the tests.
STEP_ROOTS = (
    "/etc/xdg/mimeapps.list",
    "/var/lib/flatpak/exports/share/applications",
    "/usr/share/applications",
    "/usr/share/flatpak/preinstall.d",
    "/etc/flatpak/preinstall.d",
    "/usr/share/ublue-os/homebrew/system-flatpaks.Brewfile",
)


def _feature_command_for_mime(mime: str) -> str:
    """Return the command behave hands to ``Run SSH command`` for ``mime``."""
    marker = f"xdg-mime query default {mime} "
    for _path, _lineno, line in _raw_xdg_mime_steps():
        if marker not in line:
            continue
        matched = SSH_COMMAND_STEP.parse(line.split("*", 1)[1].strip())
        assert matched, f"step text does not match the SSH step: {line}"
        return matched.named["cmd"]
    raise AssertionError(f"no raw xdg-mime step queries {mime}")


def _run_handler_check(root: Path, mime: str, app_id: str, *, declared: bool) -> subprocess.CompletedProcess:
    """Run the feature's shell command against fixtures under ``root``."""
    command = _feature_command_for_mime(mime)
    for path in STEP_ROOTS:
        command = command.replace(path, str(root / path.lstrip("/")))
    command = command.replace("$HOME", str(root / "home"))

    (root / "etc/xdg").mkdir(parents=True)
    (root / "etc/xdg/mimeapps.list").write_text("")
    (root / "usr/share/applications").mkdir(parents=True)
    export = root / "home/.local/share/flatpak/exports/share/applications" / f"{app_id}.desktop"
    export.parent.mkdir(parents=True)
    export.write_text(f"[Desktop Entry]\nMimeType={mime};\n")
    if declared:
        preinstall = root / "usr/share/flatpak/preinstall.d/00-defaults.preinstall"
        preinstall.parent.mkdir(parents=True)
        preinstall.write_text(f"{app_id}\n")

    # The test host may have a real xdg-mime that resolves a default; make the
    # resolution clause deterministically find nothing so only the fallbacks talk.
    shim = root / "bin/xdg-mime"
    shim.parent.mkdir()
    shim.write_text("#!/bin/sh\nexit 0\n")
    shim.chmod(0o755)
    env = dict(os.environ, HOME=str(root / "home"))
    env["PATH"] = f"{shim.parent}:{env.get('PATH', '/usr/bin:/bin')}"
    return subprocess.run(["bash", "-c", command], capture_output=True, text=True, env=env)


@pytest.mark.parametrize(("mime", "app_id"), FLATPAK_HANDLER_APPS.items())
def test_declared_flatpak_export_is_a_usable_handler(mime, app_id, tmp_path):
    """The export branch must actually match, not merely look like it does."""
    result = _run_handler_check(tmp_path, mime, app_id, declared=True)
    assert result.returncode == 0, (
        f"the {mime} step rejected a declared Flatpak export ({app_id}); "
        f"the export loop cannot match. stderr: {result.stderr}"
    )


@pytest.mark.parametrize(("mime", "app_id"), FLATPAK_HANDLER_APPS.items())
def test_undeclared_flatpak_export_is_not_evidence(mime, app_id, tmp_path):
    """An export the image does not declare must not satisfy the check."""
    result = _run_handler_check(tmp_path, mime, app_id, declared=False)
    assert result.returncode != 0, (
        f"the {mime} step accepted {app_id} without an image declaration; "
        f"CI installs its own copy, so this would pass on an image that dropped it"
    )

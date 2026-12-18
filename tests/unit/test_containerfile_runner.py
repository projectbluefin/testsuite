"""Containerfile.runner hygiene checks.

Every ``microdnf install`` in ``container/Containerfile.runner`` must disable
``fedora-cisco-openh264``. That repository has no mirrors (a single host
redirecting to Cisco's CDN) and periodically stalls with Curl error 28 while
downloading ``openh264`` (pulled transitively by ``gtk3`` -> ``gdk-pixbuf2``
-> ``libheif``). Disabling the repo resolves ``libopenh264.so.*`` to Fedora's
mirrored ``noopenh264`` stub and avoids unmirrored metadata fetches.
"""

import re
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
RUNNER_CONTAINERFILE = REPO_ROOT / "container" / "Containerfile.runner"

_MICRODNF_INSTALL_RE = re.compile(r"\bmicrodnf\b[^&;\n]*\binstall\b[^&;\n]*")


def _logical_lines(text: str) -> list[str]:
    """Join backslash-continued lines in a Containerfile."""
    joined = re.sub(r"\\\n\s*", " ", text)
    return [line.strip() for line in joined.splitlines() if line.strip() and not line.lstrip().startswith("#")]


def _microdnf_install_commands(text: str) -> list[str]:
    commands: list[str] = []
    for line in _logical_lines(text):
        if not line.upper().startswith("RUN "):
            continue
        for match in _MICRODNF_INSTALL_RE.finditer(line):
            commands.append(match.group(0))
    return commands


def _missing_openh264_disable(text: str) -> list[str]:
    return [
        cmd
        for cmd in _microdnf_install_commands(text)
        if "--disablerepo=fedora-cisco-openh264" not in cmd
        and "--disable-repo=fedora-cisco-openh264" not in cmd
    ]


class ContainerfileRunnerTests(unittest.TestCase):
    def test_every_microdnf_install_disables_cisco_openh264(self) -> None:
        text = RUNNER_CONTAINERFILE.read_text(encoding="utf-8")
        installs = _microdnf_install_commands(text)
        self.assertGreaterEqual(
            len(installs),
            2,
            "Expected at least two microdnf install steps in Containerfile.runner",
        )
        missing = _missing_openh264_disable(text)
        self.assertEqual(
            missing,
            [],
            "Every microdnf install in Containerfile.runner must pass "
            "--disablerepo=fedora-cisco-openh264; missing on: "
            + "; ".join(missing),
        )

    def test_missing_flag_is_detected(self) -> None:
        sample = (
            "FROM registry.fedoraproject.org/fedora-minimal:latest\n"
            "RUN microdnf install -y --setopt=install_weak_deps=0 \\\n"
            "        gtk3 \\\n"
            "    && microdnf clean all\n"
        )
        self.assertEqual(len(_missing_openh264_disable(sample)), 1)

    def test_accepts_disablerepo_on_multiline_run(self) -> None:
        sample = (
            "FROM registry.fedoraproject.org/fedora-minimal:latest\n"
            "RUN microdnf install -y --setopt=install_weak_deps=0 \\\n"
            "        --disablerepo=fedora-cisco-openh264 \\\n"
            "        gtk3 \\\n"
            "    && microdnf clean all\n"
        )
        self.assertEqual(_missing_openh264_disable(sample), [])


if __name__ == "__main__":
    unittest.main()

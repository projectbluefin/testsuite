"""Unit tests for tests/shared/runtime_env.py container-lane detection."""

from pathlib import Path

import pytest

from tests.shared import runtime_env

REPO_ROOT = Path(__file__).resolve().parents[2]


class TestInContainerLane:
    @pytest.mark.parametrize(
        ("container_marker", "target_marker", "expected"),
        [
            pytest.param(True, True, True, id="nested-bootc-target"),
            pytest.param(True, False, False, id="e2e-runner-container-in-vm"),
            pytest.param(False, True, False, id="booted-vm"),
            pytest.param(False, False, False, id="plain-host"),
        ],
    )
    def test_needs_both_markers(
        self, tmp_path, monkeypatch, container_marker, target_marker, expected
    ):
        for name, present in (
            ("CONTAINER_MARKER", container_marker),
            ("TARGET_MARKER", target_marker),
        ):
            path = tmp_path / name
            if present:
                path.touch()
            monkeypatch.setattr(runtime_env, name, str(path))
        assert runtime_env.in_container_lane() is expected

    def test_checks_the_podman_and_bootc_paths(self):
        assert runtime_env.CONTAINER_MARKER == "/run/.containerenv"
        assert runtime_env.TARGET_MARKER == "/usr/bin/bootc"

    def test_runner_image_does_not_install_bootc(self):
        """The runner would look like a container-lane target if it did."""
        lines = (REPO_ROOT / "container/Containerfile.runner").read_text().splitlines()
        code = [line for line in lines if not line.lstrip().startswith("#")]
        assert not any("bootc" in line for line in code)

"""Unit tests for the developer suite's environment hooks."""

import importlib
import sys
import types
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest


def _import_developer_environment():
    for name in ("qecore", "qecore.sandbox", "qecore.common_steps"):
        stub = types.ModuleType(name)
        stub.TestSandbox = object
        sys.modules[name] = stub
    sys.modules.pop("tests.developer.features.environment", None)
    return importlib.import_module("tests.developer.features.environment")


def test_app_availability_skip_clears_qecore_scenario_skipped():
    env = _import_developer_environment()
    skipped = []
    scenario = SimpleNamespace(
        tags=["ptyxis"],
        effective_tags=["ptyxis"],
        name="Ptyxis launches",
        skip=lambda reason=None: skipped.append(reason),
    )
    context = SimpleNamespace(
        sandbox=SimpleNamespace(_scenario_skipped=True),
        failed_setup=None,
        ptyxis=None,
        podman_desktop=None,
    )
    with patch("tests.shared.quarantine.skip_quarantine", return_value=False):
        env.before_scenario(context, scenario)
    assert skipped
    assert context.sandbox._scenario_skipped is False


@pytest.mark.parametrize(
    ("image", "has_ptyxis"),
    [
        ("ghcr.io/projectbluefin/dakota:testing", False),
        ("ghcr.io/projectbluefin/utah:testing", True),
        ("ghcr.io/projectbluefin/bluefin:testing", True),
    ],
)
def test_ptyxis_is_unavailable_only_on_dakota(monkeypatch, image, has_ptyxis):
    env = _import_developer_environment()
    monkeypatch.setenv("BASE_IMAGE", image)
    sandbox = MagicMock()
    monkeypatch.setattr(env, "TestSandbox", MagicMock(return_value=sandbox))
    monkeypatch.setattr(env, "configure_screenshot_context", MagicMock())
    context = SimpleNamespace(config=None)

    env.before_all(context)

    assert getattr(context, "failed_setup", None) is None
    expected = sandbox.get_application.return_value if has_ptyxis else None
    assert context.ptyxis is expected
    assert context.podman_desktop is (sandbox.get_flatpak.return_value if has_ptyxis else None)


@pytest.mark.parametrize("image, runs", [("dakota:testing", True), ("utah:testing", False)])
def test_dakota_tools_use_base_image_and_skip_gui_hooks(monkeypatch, image, runs):
    env = _import_developer_environment()
    monkeypatch.setenv("BASE_IMAGE", f"ghcr.io/projectbluefin/{image}")
    monkeypatch.setenv("IMAGE", "ghcr.io/projectbluefin/testsuite-e2e:run-1")
    sandbox = MagicMock()
    monkeypatch.setattr(env, "TestSandbox", MagicMock(return_value=sandbox))
    monkeypatch.setattr(env, "configure_screenshot_context", MagicMock())
    context = SimpleNamespace(config=None)
    scenario = SimpleNamespace(
        tags=[], effective_tags=["dakota_only", "plain_ssh"], name="Podman",
        skip=MagicMock(), status=SimpleNamespace(name="skipped"),
    )
    env.before_all(context)
    env.before_scenario(context, scenario)
    if runs:
        assert context.scenario is scenario
        scenario.status.name = "passed"
        monkeypatch.setattr(env, "take_screenshot", MagicMock())
    env.after_scenario(context, scenario)
    assert scenario.skip.called == (not runs)
    sandbox.before_scenario.assert_not_called()
    sandbox.after_scenario.assert_not_called()

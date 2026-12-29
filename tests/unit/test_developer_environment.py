"""Unit tests for the developer suite's before_scenario hook."""

import importlib
import sys
import types
from types import SimpleNamespace
from unittest.mock import patch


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

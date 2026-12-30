"""Unit tests for the dx suite's before_all failure path."""

import importlib
import sys
import types
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from tests.shared.failed_setup import MARKER_FILENAME


def _context(tmp_path):
    return SimpleNamespace(config=SimpleNamespace(userdata={"results_dir": str(tmp_path)}))


def _run_before_all(context, sandbox):
    """Call dx before_all with qecore's TestSandbox replaced by ``sandbox``."""
    qecore_stub = types.ModuleType("qecore")
    sandbox_stub = types.ModuleType("qecore.sandbox")
    sandbox_stub.TestSandbox = sandbox
    env = importlib.import_module("tests.dx.features.environment")
    with patch.dict(sys.modules, {"qecore": qecore_stub, "qecore.sandbox": sandbox_stub}), \
         patch("time.sleep"), \
         patch.object(env, "configure_screenshot_context"):
        env.before_all(context)


@pytest.mark.parametrize("error", [RuntimeError("GDM restart failed"), SystemExit(1)])
def test_a_desktop_that_does_not_start_writes_the_failed_setup_marker(tmp_path, error):
    # Without the marker the @plain_ssh scenarios pass, the GUI ones are
    # skipped, and scripts/assert_passed.py lets the job go green.
    def broken(*_args, **_kwargs):
        raise error

    context = _context(tmp_path)
    _run_before_all(context, broken)
    assert (tmp_path / MARKER_FILENAME).is_file()
    # dx must still leave failed_setup unset (see the comment in before_all).
    assert context.failed_setup is None
    assert context.sandbox is None


def test_a_desktop_that_starts_writes_no_marker(tmp_path):
    context = _context(tmp_path)
    _run_before_all(context, lambda *_args, **_kwargs: SimpleNamespace(shell=object()))
    assert not (tmp_path / MARKER_FILENAME).exists()
    assert context.sandbox is not None


def test_a_dx_only_skip_clears_qecore_scenario_skipped():
    # When every scenario is @dx_only on a non-developer-edition image, qecore's
    # after_all asserts "No scenario matched tags" unless _scenario_skipped was
    # cleared before the @dx_only gate returned.
    env = importlib.import_module("tests.dx.features.environment")
    skipped = []
    scenario = SimpleNamespace(
        tags=["dx_only"], effective_tags=["dx_only"], skip=lambda reason=None: skipped.append(reason),
    )
    context = SimpleNamespace(
        sandbox=SimpleNamespace(_scenario_skipped=True),
        is_developer_edition_image=False,
        config=SimpleNamespace(userdata={}),
    )
    with patch("tests.shared.quarantine.skip_quarantine", return_value=False):
        env.before_scenario(context, scenario)
    assert skipped, "@dx_only scenario should be skipped on a non-dx image"
    assert context.sandbox._scenario_skipped is False


@pytest.mark.parametrize("dakota", [True, False])
def test_incus_feature_tags_gate_ssh_without_a_desktop(dakota):
    env = importlib.import_module("tests.dx.features.environment")
    skipped = []
    scenario = SimpleNamespace(
        tags=[], effective_tags=["plain_ssh", "dakota_only"],
        skip=lambda reason=None: skipped.append(reason),
    )
    context = SimpleNamespace(
        sandbox=None, is_developer_edition_image=False, is_dakota_image=dakota,
        config=SimpleNamespace(userdata={}),
    )
    env.before_scenario(context, scenario)
    assert bool(skipped) is not dakota
    if dakota:
        assert context.scenario is scenario

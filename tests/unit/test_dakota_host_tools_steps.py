"""Tests for the dx suite's Dakota host tool steps."""

import importlib
import sys
import types
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest


def _steps():
    behave = types.ModuleType("behave")
    behave.step = lambda *_a, **_k: (lambda f: f)
    name = "tests.dx.features.steps.dakota_host_tools_steps"
    with patch.dict(sys.modules, {"behave": behave}):
        sys.modules.pop(name, None)
        return importlib.import_module(name)


def _ssh(*results):
    """Fake subprocess.run answering each SSH call with (return code, stdout)."""
    return MagicMock(side_effect=[SimpleNamespace(returncode=rc, stdout=out) for rc, out in results])


def _run_step(step_name, *results):
    steps = _steps()
    context = SimpleNamespace(scenario=MagicMock())
    ssh = _ssh(*results)
    with patch.object(steps, "ssh_argv", return_value=["ssh"]), patch.object(steps.subprocess, "run", ssh):
        getattr(steps, step_name)(context, "nspawn --version", "nspawn ")
    return context, ssh


STEPS = ["dakota_host_tool_runs", "native_dakota_host_tool_runs"]


@pytest.mark.parametrize("step_name", STEPS)
def test_a_present_tool_passes(step_name):
    context, ssh = _run_step(step_name, (0, "/usr/bin/nspawn\n"), (0, "nspawn 3.4.0\n"))
    assert ssh.call_count == 2
    context.scenario.skip.assert_not_called()


@pytest.mark.parametrize("step_name", STEPS)
@pytest.mark.parametrize("answer", [(1, "nspawn 3.4.0"), (0, "something else")])
def test_a_broken_tool_fails(step_name, answer):
    with pytest.raises(AssertionError, match="should print"):
        _run_step(step_name, (0, "/usr/bin/nspawn"), answer)


def test_a_missing_tool_fails():
    with pytest.raises(AssertionError, match="nspawn is not installed"):
        _run_step("dakota_host_tool_runs", (1, ""))


def test_a_missing_native_build_tool_fails_on_a_native_image():
    with pytest.raises(AssertionError, match="no system extension is merged"):
        _run_step("native_dakota_host_tool_runs", (1, ""), (2, ""))


def test_a_missing_native_build_tool_skips_on_a_modular_host():
    context, ssh = _run_step("native_dakota_host_tool_runs", (1, ""), (0, "dakota-catalog\n"))
    assert ssh.call_count == 2
    context.scenario.skip.assert_called_once()


@pytest.mark.parametrize("step_name", STEPS)
def test_an_ssh_failure_fails(step_name):
    with pytest.raises(AssertionError, match="Could not look up nspawn"):
        _run_step(step_name, (255, ""))

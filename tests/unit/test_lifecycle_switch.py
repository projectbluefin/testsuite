"""Gate and steps of the general bootc switch and composefs status scenarios (#1768)."""

from __future__ import annotations

import importlib.util
import json
import sys
import types
from pathlib import Path
from unittest.mock import MagicMock

import pytest

FEATURES = Path(__file__).resolve().parents[1] / "lifecycle/features"
ALTERNATE = "ghcr.io/projectbluefin/dakota:next"
BASE = "sha256:" + "a" * 64
OTHER = "sha256:" + "b" * 64


def _load(monkeypatch, relative):
    """Load a lifecycle module with behave and the SSH layer stubbed out."""
    behave_stub = types.ModuleType("behave")
    behave_stub.step = lambda *a, **kw: (lambda f: f)
    ssh_stub = types.ModuleType("tests.shared.ssh_steps")
    ssh_stub.run_ssh = MagicMock()
    monkeypatch.setitem(sys.modules, "behave", behave_stub)
    monkeypatch.setitem(sys.modules, "tests.shared.ssh_steps", ssh_stub)
    spec = importlib.util.spec_from_file_location("lifecycle_under_test", FEATURES / relative)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def env(monkeypatch):
    for name in ("COMPOSEFS", "TARGET_IMAGE", "MIGRATION_TARGET"):
        monkeypatch.delenv(name, raising=False)
    return _load(monkeypatch, "environment.py")


@pytest.fixture
def steps(monkeypatch):
    for name in ("COMPOSEFS", "TARGET_IMAGE", "MIGRATION_TARGET"):
        monkeypatch.delenv(name, raising=False)
    return _load(monkeypatch, "steps/steps.py")


def _scenario(*tags):
    return types.SimpleNamespace(
        name="probe", tags=list(tags), effective_tags=list(tags), skip=MagicMock()
    )


def _deployment(digest=BASE, ref="", verity="", ostree=None):
    return {
        "image": {"imageDigest": digest, "image": {"image": ref}},
        "composefs": {"verity": verity} if verity else None,
        "ostree": ostree,
    }


def _context(**status):
    return types.SimpleNamespace(command_stdout=json.dumps({"status": status}))


# -- switch gate --------------------------------------------------------------


@pytest.mark.parametrize("value", [None, "", "  "])
def test_switch_skips_without_an_explicit_alternate_image(env, monkeypatch, value):
    # e2e.yml always exports MIGRATION_TARGET, empty when unset.
    if value is not None:
        monkeypatch.setenv("MIGRATION_TARGET", value)
    # A dakota image must not fall back to the homed migration default.
    monkeypatch.setenv("IMAGE", "ghcr.io/projectbluefin/dakota:testing")
    scenario = _scenario("lifecycle", "switch")
    env.before_scenario(types.SimpleNamespace(), scenario)
    scenario.skip.assert_called_once()
    assert "MIGRATION_TARGET" in scenario.skip.call_args.args[0]


def test_switch_skips_in_a_targeted_run(env):
    reason = env.bootc_switch_skip_reason(
        {"TARGET_IMAGE": "ghcr.io/x@" + OTHER, "MIGRATION_TARGET": ALTERNATE}
    )
    assert reason and "targeted upgrade qualification" in reason


def test_switch_runs_with_an_alternate_image(env, monkeypatch):
    monkeypatch.setenv("MIGRATION_TARGET", ALTERNATE)
    scenario = _scenario("lifecycle", "switch")
    env.before_scenario(types.SimpleNamespace(), scenario)
    scenario.skip.assert_not_called()


def test_gate_leaves_other_scenarios_alone(env):
    scenario = _scenario("lifecycle", "upgrade")
    env.before_scenario(types.SimpleNamespace(), scenario)
    scenario.skip.assert_not_called()


def test_the_switch_scenario_carries_the_gate_tag():
    lines = (FEATURES / "bootc.feature").read_text().splitlines()
    index = next(i for i, line in enumerate(lines) if "Scenario: bootc switch " in line)
    assert "@switch" in lines[index - 1].split()


# -- composefs gate -----------------------------------------------------------


def test_composefs_only_skips_on_ostree(env):
    scenario = _scenario("lifecycle", "composefs_only")
    env.before_scenario(types.SimpleNamespace(), scenario)
    scenario.skip.assert_called_once_with(env.COMPOSEFS_ONLY_SKIP_REASON)


def test_composefs_only_runs_on_composefs(env, monkeypatch):
    monkeypatch.setenv("COMPOSEFS", "true")
    scenario = _scenario("lifecycle", "composefs_only")
    env.before_scenario(types.SimpleNamespace(), scenario)
    scenario.skip.assert_not_called()


# -- steps --------------------------------------------------------------------


@pytest.mark.parametrize("length", [64, 128])
def test_composefs_deployment_passes(steps, length):
    steps.booted_deployment_is_composefs(_context(booted=_deployment(verity="c" * length)))


@pytest.mark.parametrize("booted", [
    None,
    _deployment(),
    _deployment(verity="not-a-digest"),
    _deployment(verity="c" * 128, ostree={"checksum": "d" * 64}),
])
def test_non_composefs_deployment_fails(steps, booted):
    with pytest.raises(AssertionError):
        steps.booted_deployment_is_composefs(_context(booted=booted))


@pytest.mark.parametrize("slot, step", [
    ("staged", "staged_tracks_migration_target"),
    ("booted", "active_tracks_migration_target"),
])
def test_tracking_steps_require_the_requested_image(steps, monkeypatch, slot, step):
    monkeypatch.setenv("MIGRATION_TARGET", ALTERNATE)
    check = getattr(steps, step)
    check(_context(**{slot: _deployment(ref=ALTERNATE)}))
    with pytest.raises(AssertionError, match=slot):
        check(_context(**{slot: _deployment(ref="ghcr.io/projectbluefin/dakota:testing")}))
    with pytest.raises(AssertionError, match=slot):
        check(_context(**{slot: None}))


@pytest.mark.parametrize("composefs, expected", [
    ("true", ["sudo bootc delete-deployment vother"]),
    ("false", []),
])
def test_discard_deletes_the_alternate_on_composefs_only(steps, monkeypatch, composefs, expected):
    monkeypatch.setenv("COMPOSEFS", composefs)
    raw = json.dumps({"status": {
        "booted": _deployment(BASE, verity="vbase"),
        "rollback": _deployment(OTHER, verity="vother"),
    }})
    commands = []

    def run_ssh(context, command, timeout=60):
        commands.append(command)
        context.command_stdout = raw
        return raw, 0

    monkeypatch.setattr(steps, "run_ssh", run_ssh)
    steps.discard_switched_deployment(types.SimpleNamespace(original_digest=BASE))
    assert [c for c in commands if "delete-deployment" in c] == expected


def test_discard_requires_the_original_digest(steps):
    with pytest.raises(AssertionError, match="original_digest"):
        steps.discard_switched_deployment(types.SimpleNamespace(original_digest=None))

"""Unit tests for the chairlift suite's behave hooks (tests/chairlift/features/environment.py)."""
import importlib
import sys
import types
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest


@pytest.fixture
def env(monkeypatch):
    behave_stub = types.ModuleType("behave")
    behave_stub.step = lambda *a, **kw: (lambda f: f)
    qecore_stub = types.ModuleType("qecore")
    sandbox_stub = types.ModuleType("qecore.sandbox")
    sandbox_stub.TestSandbox = MagicMock()
    common_stub = types.ModuleType("qecore.common_steps")
    for name, module in (("behave", behave_stub), ("qecore", qecore_stub),
                         ("qecore.sandbox", sandbox_stub), ("qecore.common_steps", common_stub)):
        monkeypatch.setitem(sys.modules, name, module)
    sys.modules.pop("tests.chairlift.features.environment", None)
    module = importlib.import_module("tests.chairlift.features.environment")
    monkeypatch.setattr(module, "take_screenshot", MagicMock())
    monkeypatch.setattr(module, "take_fastfetch_screenshot", MagicMock())
    monkeypatch.setattr(module, "record_start", MagicMock())
    monkeypatch.setattr(module, "record_end", MagicMock())
    return module


def _scenario(*tags, status="passed"):
    return SimpleNamespace(name="s", tags=list(tags), effective_tags=list(tags), skip=MagicMock(),
                           feature=SimpleNamespace(tags=["chairlift_suite"]), status=SimpleNamespace(name=status))


def _context(**extra):
    return SimpleNamespace(config=SimpleNamespace(userdata={}), sandbox=MagicMock(), **extra)


def test_before_all_builds_the_sandbox_and_records_a_setup_failure(env, monkeypatch, tmp_path):
    context = SimpleNamespace(config=SimpleNamespace(userdata={"results_dir": str(tmp_path)}))
    env.before_all(context)
    assert context.sandbox.production is False and context.ssh_user
    assert not (tmp_path / "failed_setup.txt").exists()

    monkeypatch.setattr(env, "TestSandbox", MagicMock(side_effect=RuntimeError("no session")))
    env.before_all(context)
    assert "no session" in context.failed_setup
    assert "no session" in (tmp_path / "failed_setup.txt").read_text()


def test_before_scenario_gives_only_gui_scenarios_the_sandbox_hooks(env):
    context = _context()
    env.before_scenario(context, _scenario("chairlift", "brew_install"))
    context.sandbox.before_scenario.assert_not_called()
    assert context.sandbox._scenario_skipped is False
    gui = _scenario("chairlift", "admin_action")
    env.before_scenario(context, gui)
    context.sandbox.before_scenario.assert_called_once_with(context, gui)
    docker = _scenario("chairlift", "docker_toggle")
    env.before_scenario(context, docker)
    assert context.sandbox.before_scenario.call_count == 2
    context.sandbox.before_scenario.assert_called_with(context, docker)
    wsl = _scenario("chairlift", "wsl_toggle")
    env.before_scenario(context, wsl)
    assert context.sandbox.before_scenario.call_count == 3
    context.sandbox.before_scenario.assert_called_with(context, wsl)
    install = _scenario("chairlift", "app_install")
    env.before_scenario(context, install)
    assert context.sandbox.before_scenario.call_count == 4
    context.sandbox.before_scenario.assert_called_with(context, install)


def test_before_scenario_gives_the_first_run_tour_the_sandbox_hooks(env):
    context = _context()
    scenario = _scenario("chairlift", "first_run")
    env.before_scenario(context, scenario)
    context.sandbox.before_scenario.assert_called_once_with(context, scenario)


def test_before_scenario_skips_parked_scenarios_and_a_failed_setup(env):
    parked = _scenario("chairlift", "pending")
    env.before_scenario(_context(), parked)
    parked.skip.assert_called_once()
    waiting = _scenario("chairlift", "preview_mode")
    waiting.skip = MagicMock(side_effect=[TypeError, None])
    context = _context(failed_setup="boom")
    env.before_scenario(context, waiting)
    assert waiting.skip.call_count == 2
    context.sandbox.before_scenario.assert_not_called()


@pytest.mark.parametrize("variable", ["IMAGE", "BASE_IMAGE"])
def test_before_scenario_skips_dakota_only_scenarios_on_another_image(env, monkeypatch, variable):
    monkeypatch.delenv("IMAGE", raising=False)
    monkeypatch.delenv("BASE_IMAGE", raising=False)
    monkeypatch.setenv(variable, "ghcr.io/projectbluefin/utah:testing")
    context = _context()
    scenario = _scenario("chairlift", "preview_mode", "dakota_only")
    env.before_scenario(context, scenario)
    scenario.skip.assert_called_once()
    assert "utah:testing" in scenario.skip.call_args.kwargs["reason"]
    context.sandbox.before_scenario.assert_not_called()
    assert not hasattr(context, "scenario")

    untagged = _scenario("chairlift", "preview_mode")
    env.before_scenario(context, untagged)
    untagged.skip.assert_not_called()
    context.sandbox.before_scenario.assert_called_once_with(context, untagged)


@pytest.mark.parametrize("image", ["ghcr.io/projectbluefin/dakota:testing", ""])
def test_before_scenario_runs_dakota_only_scenarios_on_dakota_and_on_an_unknown_image(env, monkeypatch, image):
    monkeypatch.delenv("IMAGE", raising=False)
    monkeypatch.delenv("BASE_IMAGE", raising=False)
    if image:
        monkeypatch.setenv("IMAGE", image)
    context = _context()
    scenario = _scenario("chairlift", "preview_mode", "dakota_only")
    env.before_scenario(context, scenario)
    scenario.skip.assert_not_called()
    context.sandbox.before_scenario.assert_called_once_with(context, scenario)


def test_after_scenario_cleans_up_an_admin_scenario_even_when_a_step_raises(env, monkeypatch, capsys):
    steps = MagicMock(PROCESS="chairlift")
    steps.restore_automatic_updates.side_effect = AssertionError("still masked")
    monkeypatch.setattr(env, "_steps", lambda: steps)
    context = _context()
    scenario = _scenario("chairlift", "admin_action", status="failed")
    env.after_scenario(context, scenario)
    env.take_screenshot.assert_called_once_with("failed")
    steps.dump_tree.assert_called_once_with(context, "admin")
    steps.stop_password_agent.assert_called_once_with(context)
    steps.stop_app_instances.assert_called_once_with("chairlift")
    context.sandbox.after_scenario.assert_called_once_with(context, scenario)
    assert "WARNING: restoring automatic updates failed: AssertionError: still masked" in capsys.readouterr().out


def test_after_scenario_cleans_up_a_docker_scenario(env, monkeypatch, capsys):
    steps = MagicMock(PROCESS="chairlift")
    developer = MagicMock()
    developer.restore_docker_state.side_effect = AssertionError("daemon will not stop")
    monkeypatch.setattr(env, "_steps", lambda: steps)
    monkeypatch.setattr(env, "_developer_steps", lambda: developer)
    context = _context()
    scenario = _scenario("chairlift", "docker_toggle", status="failed")
    env.after_scenario(context, scenario)
    steps.dump_tree.assert_called_once_with(context, "docker")
    steps.stop_password_agent.assert_called_once_with(context)
    steps.restore_automatic_updates.assert_not_called()
    developer.restore_docker_state.assert_called_once_with(context)
    steps.stop_app_instances.assert_called_once_with("chairlift")
    context.sandbox.after_scenario.assert_called_once_with(context, scenario)
    assert "WARNING: restoring Docker failed: AssertionError: daemon will not stop" in capsys.readouterr().out


def test_after_scenario_cleans_up_a_wsl_scenario_after_stopping_app(env, monkeypatch, capsys):
    order = []
    steps = MagicMock(PROCESS="chairlift")
    steps.stop_app_instances.side_effect = lambda process: order.append(("stop_app", process))
    wsl = MagicMock()

    def fake_restore(context, remove_on_failure=False):
        order.append(("restore_wsl", remove_on_failure))
        if remove_on_failure:
            raise AssertionError("machine would not stop")

    wsl.restore_wsl_state.side_effect = fake_restore
    monkeypatch.setattr(env, "_steps", lambda: steps)
    monkeypatch.setattr(env, "_wsl_steps", lambda: wsl)
    context = _context()
    failed = _scenario("chairlift", "wsl_toggle", status="failed")
    env.after_scenario(context, failed)
    steps.dump_tree.assert_called_once_with(context, "wsl")
    steps.stop_password_agent.assert_called_once_with(context)
    steps.restore_automatic_updates.assert_not_called()
    assert order == [("stop_app", "chairlift"), ("restore_wsl", True)]
    context.sandbox.after_scenario.assert_called_once_with(context, failed)
    assert "WARNING: restoring WSL Mode failed: AssertionError: machine would not stop" in capsys.readouterr().out

    order.clear()
    passed = _scenario("chairlift", "wsl_toggle", status="passed")
    env.after_scenario(context, passed)
    assert order == [("stop_app", "chairlift"), ("restore_wsl", False)]


def test_after_scenario_labels_a_first_run_scenario_and_stops_the_app(env, monkeypatch):
    steps = MagicMock(PROCESS="chairlift")
    monkeypatch.setattr(env, "_steps", lambda: steps)
    context = _context()
    scenario = _scenario("chairlift", "first_run")
    env.after_scenario(context, scenario)
    steps.dump_tree.assert_called_once_with(context, "first_run")
    steps.stop_password_agent.assert_not_called()
    steps.restore_automatic_updates.assert_not_called()
    steps.stop_app_instances.assert_called_once_with("chairlift")
    context.sandbox.after_scenario.assert_called_once_with(context, scenario)


def test_after_scenario_stops_the_password_agent_after_a_live_install(env, monkeypatch):
    steps = MagicMock(PROCESS="chairlift")
    monkeypatch.setattr(env, "_steps", lambda: steps)
    context = _context()
    scenario = _scenario("chairlift", "app_install", status="failed")
    env.after_scenario(context, scenario)
    steps.dump_tree.assert_called_once_with(context, "install")
    steps.stop_password_agent.assert_called_once_with(context)
    steps.restore_automatic_updates.assert_not_called()
    steps.stop_app_instances.assert_called_once_with("chairlift")
    context.sandbox.after_scenario.assert_called_once_with(context, scenario)


def test_after_scenario_leaves_ssh_only_and_skipped_scenarios_alone(env, monkeypatch):
    steps = MagicMock(PROCESS="chairlift")
    monkeypatch.setattr(env, "_steps", lambda: steps)
    env.after_scenario(_context(), _scenario("chairlift", "brew_install"))
    env.after_scenario(_context(), _scenario("chairlift", "preview_mode", status="skipped"))
    env.after_scenario(_context(failed_setup="boom"), _scenario("chairlift", "preview_mode"))
    assert steps.mock_calls == []
    env.after_scenario(_context(), _scenario("chairlift", "preview_mode"))
    steps.dump_tree.assert_called_once()
    steps.stop_password_agent.assert_not_called()


def test_after_all_takes_the_expected_screenshot_unless_setup_failed(env):
    env.after_all(_context(failed_setup="boom"))
    env.take_fastfetch_screenshot.assert_not_called()
    env.after_all(_context())
    env.take_fastfetch_screenshot.assert_called_once_with()


def test_the_homebrew_record_scenario_is_ssh_only(env, monkeypatch):
    steps = MagicMock(PROCESS="chairlift")
    monkeypatch.setattr(env, "_steps", lambda: steps)
    context = _context()
    scenario = _scenario("chairlift", "brew_preinstall")
    env.before_scenario(context, scenario)
    env.after_scenario(context, scenario)
    context.sandbox.before_scenario.assert_not_called()
    assert steps.mock_calls == []


def test_steps_module_resolves_outside_behave(env):
    assert env._steps().PROCESS == "chairlift"
    assert env._developer_steps().DOCKER_ROW == "Docker"
    assert env._wsl_steps().WSL_ROW == "WSL Mode"


def test_after_scenario_cleans_up_when_the_screenshot_or_timing_raises(env, monkeypatch, capsys):
    import subprocess

    steps = MagicMock(PROCESS="chairlift")
    monkeypatch.setattr(env, "_steps", lambda: steps)
    env.take_screenshot.side_effect = subprocess.TimeoutExpired("ssh", 30)
    env.record_end.side_effect = OSError("disk full")
    context = _context()
    scenario = _scenario("chairlift", "admin_action", status="failed")
    env.after_scenario(context, scenario)
    steps.stop_password_agent.assert_called_once_with(context)
    steps.restore_automatic_updates.assert_called_once_with(context)
    steps.stop_app_instances.assert_called_once_with("chairlift")
    context.sandbox.after_scenario.assert_called_once_with(context, scenario)
    out = capsys.readouterr().out
    assert "WARNING: taking the scenario screenshot failed: TimeoutExpired" in out
    assert "WARNING: recording the scenario end failed: OSError: disk full" in out

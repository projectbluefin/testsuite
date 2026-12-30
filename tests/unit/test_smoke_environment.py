"""Unit tests for smoke suite environment setup helpers."""
import importlib
import sys
import subprocess
import types
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest


def _setup_stubs():
    # Stub behave
    behave_stub = types.ModuleType("behave")
    behave_stub.step = lambda *a, **kw: (lambda f: f)
    sys.modules["behave"] = behave_stub

    # Stub dogtail
    dogtail_stub = types.ModuleType("dogtail")
    tree_stub = types.ModuleType("dogtail.tree")
    tree_stub.root = MagicMock()
    sys.modules["dogtail"] = dogtail_stub
    sys.modules["dogtail.tree"] = tree_stub

    # Stub qecore
    qecore_stub = types.ModuleType("qecore")
    qecore_common_stub = types.ModuleType("qecore.common_steps")
    sys.modules["qecore"] = qecore_stub
    sys.modules["qecore.common_steps"] = qecore_common_stub

    # Stub steps and steps.app_support
    steps_stub = types.ModuleType("steps")
    steps_steps_stub = types.ModuleType("steps.steps")
    steps_steps_stub._dismiss_welcome_dialog = MagicMock()
    app_support_stub = types.ModuleType("steps.app_support")
    app_support_stub._IN_CONTAINER = False
    app_support_stub._ssh_run = MagicMock()
    sys.modules["steps"] = steps_stub
    sys.modules["steps.steps"] = steps_steps_stub
    sys.modules["steps.app_support"] = app_support_stub


def _run_before_all(in_container: bool):
    """Drive before_all and return every command it issued, as flat strings.

    Commands are normalised to strings so the assertions below describe the
    settings that must be applied, not the argv shape or call order.
    """
    _setup_stubs()
    sys.modules["steps.app_support"]._IN_CONTAINER = in_container
    mock_ssh_run = MagicMock(returncode=0, stdout="(true, 'true')")
    sys.modules["steps.app_support"]._ssh_run = mock_ssh_run

    with patch("time.sleep"), \
         patch("subprocess.run") as mock_run, \
         patch("tests.shared.ssh_config.populate_ssh_context"), \
         patch("builtins.open", MagicMock()):
        mock_run.return_value = MagicMock(returncode=0, stdout="(true, 'true')")

        env = importlib.import_module("tests.smoke.features.environment")
        env.before_all(MagicMock())

    issued = list(mock_run.call_args_list)
    if in_container:
        issued += list(mock_ssh_run.call_args_list)

    out = []
    for call in issued:
        if not call[0]:
            continue
        arg = call[0][0]
        out.append(" ".join(arg) if isinstance(arg, list) else str(arg))
    return out


def test_before_all_suppresses_idle_lock_on_the_vm():
    """Long smoke runs must not hit the lock screen: both settings get applied."""
    commands = _run_before_all(in_container=False)

    assert any("org.gnome.desktop.session" in c and "idle-delay" in c and "0" in c
               for c in commands), commands
    assert any("org.gnome.desktop.screensaver" in c and "lock-enabled" in c and "false" in c
               for c in commands), commands


def test_before_all_suppresses_idle_lock_from_inside_the_runner_container():
    """The container lane reaches the VM session over SSH, so the same two
    settings must still be applied rather than silently skipped."""
    commands = _run_before_all(in_container=True)

    assert any("idle-delay" in c and "0" in c for c in commands), commands
    assert any("lock-enabled" in c and "false" in c for c in commands), commands


@pytest.mark.parametrize(
    "virt_rc,has_supply,expected_skip",
    [(0, False, True), (0, True, False), (1, False, False), (1, True, False)],
)
def test_power_hardware_gate_probes_guest_before_sandbox(
    tmp_path, virt_rc, has_supply, expected_skip,
):
    _setup_stubs()
    env = importlib.import_module("tests.smoke.features.environment")
    supply_dir = tmp_path / "power_supply"
    supply_dir.mkdir()
    if has_supply:
        (supply_dir / "AC").mkdir()

    def run_guest_probe(command, timeout):
        assert "systemd-detect-virt --vm --quiet" in command
        assert timeout == 10
        command = command.replace("/sys/class/power_supply", str(supply_dir))
        result = subprocess.run(
            ["bash", "-c", f"systemd-detect-virt() {{ return {virt_rc}; }}; {command}"],
            capture_output=True, text=True, timeout=timeout,
        )
        return result.stdout, result.returncode, result.stderr

    guest_probe = MagicMock(side_effect=run_guest_probe)
    sys.modules["steps.steps"]._run_host = guest_probe
    scenario = MagicMock(tags=["requires_vm_power_supply"],
                         effective_tags=["requires_vm_power_supply"])
    context = MagicMock()
    # Stop applicable scenarios after the capability gate, before GUI hooks.
    context.is_bluefin_image = False
    scenario.effective_tags.append("bluefin")
    with patch("tests.shared.quarantine.skip_quarantine", return_value=False):
        env.before_scenario(context, scenario)
    guest_probe.assert_called_once()
    context.sandbox.before_scenario.assert_not_called()
    reason = scenario.skip.call_args.args[0]
    assert ("VM has no power-supply hardware" in reason) == expected_skip


@pytest.mark.parametrize("rc,stdout", [(2, ""), (127, ""), (0, "garbage")])
def test_power_probe_errors_fail_instead_of_skipping(rc, stdout):
    _setup_stubs()
    env = importlib.import_module("tests.smoke.features.environment")
    sys.modules["steps.steps"]._run_host = MagicMock(
        return_value=(stdout, rc, "probe failed")
    )
    scenario = MagicMock(tags=["requires_vm_power_supply"],
                         effective_tags=["requires_vm_power_supply"])
    with patch("tests.shared.quarantine.skip_quarantine", return_value=False):
        with pytest.raises(AssertionError, match="[Pp]ower hardware probe"):
            env.before_scenario(MagicMock(), scenario)
    scenario.skip.assert_not_called()


def test_other_settings_scenarios_do_not_probe_power_hardware():
    _setup_stubs()
    env = importlib.import_module("tests.smoke.features.environment")
    guest_probe = MagicMock()
    sys.modules["steps.steps"]._run_host = guest_probe
    scenario = MagicMock(tags=["bluefin", "settings"],
                         effective_tags=["bluefin", "settings"])
    context = MagicMock(is_bluefin_image=False)
    with patch("tests.shared.quarantine.skip_quarantine", return_value=False):
        env.before_scenario(context, scenario)
    guest_probe.assert_not_called()


def test_before_all_keeps_variant_defaults_without_qecore(monkeypatch):
    _setup_stubs()
    env = importlib.import_module("tests.smoke.features.environment")
    monkeypatch.setattr(env, "_QECORE_AVAILABLE", False)
    context = SimpleNamespace()

    with patch("time.sleep"), \
         patch("subprocess.run", return_value=MagicMock(returncode=0, stdout="(true, 'true')")), \
         patch("tests.shared.ssh_config.populate_ssh_context"), \
         patch("builtins.open", MagicMock()):
        env.before_all(context)

    assert not hasattr(context, "is_bluefin_image")
    assert not hasattr(context, "is_dakota_image")
    assert not hasattr(context, "is_dakota_family_image")


@pytest.mark.parametrize(
    ("image", "expected_skip"),
    [
        ("ghcr.io/projectbluefin/dakota-common:e2e-pr-1745-abc123", True),
        ("ghcr.io/projectbluefin/dakota-e2e:e2e-main-5a3a2e2", True),
        ("ghcr.io/projectbluefin/dakota:testing", False),
    ],
)
def test_qecore_less_run_still_skips_uupd_check_on_composed_image(
    monkeypatch, image, expected_skip,
):
    """#1404: the composed-image skip must not depend on qecore."""
    _setup_stubs()
    env = importlib.import_module("tests.smoke.features.environment")
    sys.modules["steps.steps"]._run_host = MagicMock()
    monkeypatch.setattr(env, "_QECORE_AVAILABLE", False)
    monkeypatch.delenv("IMAGE", raising=False)
    monkeypatch.setenv("BASE_IMAGE", image)
    context = SimpleNamespace(failed_setup=None)

    with patch("time.sleep"), \
         patch("subprocess.run", return_value=MagicMock(returncode=0, stdout="(true, 'true')")), \
         patch("tests.shared.ssh_config.populate_ssh_context"), \
         patch("builtins.open", MagicMock()):
        env.before_all(context)

    assert context.is_composed_common_image is expected_skip
    scenario = MagicMock(
        tags=["health", "uupd", "skip_common_composed"],
        effective_tags=["health", "uupd", "skip_common_composed"],
    )
    with patch("tests.shared.quarantine.skip_quarantine", return_value=False):
        env.before_scenario(context, scenario)
    assert scenario.skip.called is expected_skip


@pytest.mark.parametrize(
    ("image", "expected_skip"),
    [
        ("ghcr.io/projectbluefin/dakota-common:e2e-pr-1745-abc123", True),
        ("ghcr.io/projectbluefin/dakota-e2e:e2e-main-5a3a2e2", True),
        ("ghcr.io/projectbluefin/dakota:testing", False),
        ("ghcr.io/projectbluefin/utah@sha256:abc123", False),
    ],
)
def test_composed_common_image_skips_the_shipped_uupd_check(
    monkeypatch, image, expected_skip,
):
    """#1404: Common's composed image replaces the timer the check asserts."""
    _setup_stubs()
    env = importlib.import_module("tests.smoke.features.environment")
    sys.modules["steps.steps"]._run_host = MagicMock()
    monkeypatch.delenv("IMAGE", raising=False)
    monkeypatch.setenv("BASE_IMAGE", image)
    context = MagicMock(failed_setup=None, optional_scenario_availability={})
    env._detect_image_family(context)
    scenario = MagicMock(
        tags=["health", "uupd", "skip_common_composed"],
        effective_tags=["health", "uupd", "skip_common_composed"],
    )
    with patch("tests.shared.quarantine.skip_quarantine", return_value=False):
        env.before_scenario(context, scenario)
    assert scenario.skip.called is expected_skip


@pytest.mark.parametrize(
    "is_dakota_family,tag,expected_skip",
    [
        (True, "bluefin_classic", True),
        (False, "bluefin_classic", False),
        (False, "dakota_family", True),
        (True, "dakota_family", False),
    ],
)
def test_family_tags_scope_scenarios_to_their_image_family(
    is_dakota_family, tag, expected_skip,
):
    """Utah is Bluefin-family and Dakota-family at once: @bluefin still runs
    there, but @bluefin_classic (Bluefin-classic defaults) does not."""
    _setup_stubs()
    env = importlib.import_module("tests.smoke.features.environment")
    sys.modules["steps.steps"]._run_host = MagicMock()
    scenario = MagicMock(tags=["bluefin", tag], effective_tags=["bluefin", tag])
    context = MagicMock(
        is_bluefin_image=True,
        is_dakota_image=False,
        is_dakota_family_image=is_dakota_family,
        failed_setup=None,
    )
    with patch("tests.shared.quarantine.skip_quarantine", return_value=False):
        env.before_scenario(context, scenario)
    reasons = [str(call.args[0]) for call in scenario.skip.call_args_list if call.args]
    assert any(f"@{tag} scenario" in r for r in reasons) == expected_skip, reasons


def test_rawinput_used_in_container_lane_for_character_and_key_input(monkeypatch):
    _setup_stubs()
    rawinput_stub = types.ModuleType("dogtail.rawinput")
    rawinput_stub.typeText = MagicMock()
    rawinput_stub.pressKey = MagicMock()
    rawinput_stub.keyCombo = MagicMock()
    monkeypatch.setitem(sys.modules, "dogtail.rawinput", rawinput_stub)
    from tests.shared import headless_input as hi
    monkeypatch.setattr(hi, "in_container_lane", lambda: True)
    env = importlib.import_module("tests.smoke.features.environment")

    env._patched_keyboard_character_input("hello")
    env._patched_keyboard_key_input("enter")

    rawinput_stub.typeText.assert_called_once_with("hello")
    rawinput_stub.pressKey.assert_called_once_with("Return")


@pytest.fixture
def route_cleanup(monkeypatch):
    """after_scenario wired to the real offline steps with a fake VM."""
    with patch.dict(sys.modules):
        _setup_stubs()
        sys.modules["tests.shared.ssh_steps"] = types.ModuleType("tests.shared.ssh_steps")
        sys.modules.pop("tests.smoke.features.steps.offline_boot_steps", None)
        offline = importlib.import_module("tests.smoke.features.steps.offline_boot_steps")
        sys.modules["steps.offline_boot_steps"] = offline
        env = importlib.import_module("tests.smoke.features.environment")
        for name in ("record_end", "configure_screenshot_context", "take_screenshot"):
            monkeypatch.setattr(env, name, MagicMock())
        monkeypatch.setattr(offline.time, "sleep", MagicMock())
        run = MagicMock(return_value=("default via 10.0.2.2 dev eth0", 0, ""))
        monkeypatch.setattr(offline, "_run_host", run)
        context = SimpleNamespace(sandbox=MagicMock())
        scenario = SimpleNamespace(name="offline", status=SimpleNamespace(name="failed"))
        yield SimpleNamespace(env=env, steps=offline, run=run, context=context, scenario=scenario)


def test_after_scenario_restores_the_route_after_a_failed_offline_scenario(route_cleanup):
    r = route_cleanup
    r.steps.drop_default_route(r.context)
    r.run.reset_mock()

    r.env.after_scenario(r.context, r.scenario)

    r.run.assert_called_once()
    assert "ip route add default via 10.0.2.2 dev eth0" in r.run.call_args.args[0]
    assert r.context.offline_route_pending is False


def test_after_scenario_does_not_restore_the_route_twice(route_cleanup):
    r = route_cleanup
    r.steps.drop_default_route(r.context)
    r.steps.restore_default_route(r.context)
    r.run.reset_mock()

    r.env.after_scenario(r.context, r.scenario)

    r.run.assert_not_called()


def test_after_scenario_leaves_the_route_alone_if_it_was_never_dropped(route_cleanup):
    r = route_cleanup

    r.env.after_scenario(r.context, r.scenario)

    r.run.assert_not_called()


def test_after_scenario_restores_the_route_when_the_delete_timed_out(route_cleanup):
    r = route_cleanup
    r.run.side_effect = [("", 2, "lookup failed"), subprocess.TimeoutExpired("ssh", 30)]
    with pytest.raises(subprocess.TimeoutExpired):
        r.steps.drop_default_route(r.context)
    r.run.reset_mock(side_effect=True)

    r.env.after_scenario(r.context, r.scenario)

    assert "nmcli device connect" in r.run.call_args.args[0]
    assert r.context.offline_route_pending is False


@pytest.mark.parametrize(
    "failure", [subprocess.TimeoutExpired("ssh", 30), [("", 1, "unreachable")]],
    ids=["raises", "route-still-missing"],
)
def test_after_scenario_reports_a_failed_route_restore_and_carries_on(
    route_cleanup, capsys, failure,
):
    r = route_cleanup
    r.steps.drop_default_route(r.context)
    r.run.side_effect = failure

    r.env.after_scenario(r.context, r.scenario)

    assert r.context.offline_route_pending is True
    assert "WARNING: default route cleanup failed" in capsys.readouterr().out
    r.env.record_end.assert_called_once_with(r.context, r.scenario)
    r.context.sandbox.after_scenario.assert_called_once_with(r.context, r.scenario)

"""Unit tests for tests/hardware/features/steps/steps.py."""
import sys
import types
from unittest.mock import MagicMock

import pytest


# ---------------------------------------------------------------------------
# Import helper
# ---------------------------------------------------------------------------

def _import_hardware_steps(run_ssh_side_effect=None):
    behave_stub = types.ModuleType("behave")
    behave_stub.step = lambda *a, **kw: (lambda f: f)
    sys.modules["behave"] = behave_stub

    ssh_steps_stub = types.ModuleType("tests.shared.ssh_steps")
    if run_ssh_side_effect is not None:
        ssh_steps_stub.run_ssh = run_ssh_side_effect
    else:
        ssh_steps_stub.run_ssh = MagicMock(return_value=("", 0))
    sys.modules["tests"] = sys.modules.get("tests", types.ModuleType("tests"))
    sys.modules["tests.shared"] = sys.modules.get("tests.shared", types.ModuleType("tests.shared"))
    sys.modules["tests.shared.ssh_steps"] = ssh_steps_stub

    for key in list(sys.modules):
        if "hardware.features.steps.steps" in key:
            del sys.modules[key]

    import tests.hardware.features.steps.steps as m  # noqa: PLC0415
    return m


def _ctx(**attrs):
    ctx = MagicMock()
    for k, v in attrs.items():
        setattr(ctx, k, v)
    return ctx


# ---------------------------------------------------------------------------
# audio_output_sink_is_detected
# ---------------------------------------------------------------------------

class TestAudioOutputSinkIsDetected:
    def test_passes_when_sink_found(self):
        calls = []

        def fake_run_ssh(context, cmd, timeout=60):
            calls.append(cmd)
            return ("alsa_output.pci-0000_00_1b.0.analog-stereo\tPipeWire\trunning", 0)

        m = _import_hardware_steps(run_ssh_side_effect=fake_run_ssh)
        ctx = _ctx()
        m.audio_output_sink_is_detected(ctx)
        assert calls

    def test_raises_when_no_sinks(self):
        def fake_run_ssh(context, cmd, timeout=60):
            return ("", 1)

        m = _import_hardware_steps(run_ssh_side_effect=fake_run_ssh)
        ctx = _ctx()
        with pytest.raises(AssertionError, match="No real audio sinks detected"):
            m.audio_output_sink_is_detected(ctx)

    def test_raises_when_rc_ok_but_empty_output(self):
        def fake_run_ssh(context, cmd, timeout=60):
            return ("", 0)

        m = _import_hardware_steps(run_ssh_side_effect=fake_run_ssh)
        ctx = _ctx()
        with pytest.raises(AssertionError, match="No real audio sinks detected"):
            m.audio_output_sink_is_detected(ctx)


# ---------------------------------------------------------------------------
# pipewire_reports_no_startup_errors
# ---------------------------------------------------------------------------

class TestPipewireReportsNoStartupErrors:
    def _make_run_ssh(self, active_return, journal_return):
        """Return a run_ssh stub that cycles through provided return values."""
        returns = [active_return, journal_return]
        call_idx = [0]

        def fake_run_ssh(context, cmd, timeout=60):
            idx = min(call_idx[0], len(returns) - 1)
            call_idx[0] += 1
            return returns[idx]

        return fake_run_ssh

    def test_passes_when_active_and_no_errors(self):
        fake = self._make_run_ssh(("active", 0), ("-- No entries --", 0))
        m = _import_hardware_steps(run_ssh_side_effect=fake)
        ctx = _ctx()
        m.pipewire_reports_no_startup_errors(ctx)

    def test_raises_when_pipewire_not_active(self):
        fake = self._make_run_ssh(("inactive", 1), ("", 0))
        m = _import_hardware_steps(run_ssh_side_effect=fake)
        ctx = _ctx()
        with pytest.raises(AssertionError, match="pipewire.service is not active"):
            m.pipewire_reports_no_startup_errors(ctx)

    def test_raises_when_journal_has_pipewire_errors(self):
        journal_out = "Jun 05 10:00:00 host pipewire[123]: ERROR: failed to init"
        fake = self._make_run_ssh(("active", 0), (journal_out, 0))
        m = _import_hardware_steps(run_ssh_side_effect=fake)
        ctx = _ctx()
        with pytest.raises(AssertionError, match="PipeWire startup errors found"):
            m.pipewire_reports_no_startup_errors(ctx)

    def test_passes_when_journal_has_no_pipewire_entries(self):
        journal_out = "Jun 05 10:00:00 host kernel: some other message"
        fake = self._make_run_ssh(("active", 0), (journal_out, 0))
        m = _import_hardware_steps(run_ssh_side_effect=fake)
        ctx = _ctx()
        m.pipewire_reports_no_startup_errors(ctx)


# ---------------------------------------------------------------------------
# tpm_capabilities_can_be_queried
# ---------------------------------------------------------------------------

class TestTpmCapabilitiesCanBeQueried:
    def _make_run_ssh(self, *responses):
        calls = []

        def fake_run_ssh(context, cmd, timeout=60):
            idx = min(len(calls), len(responses) - 1)
            calls.append(cmd)
            return responses[idx]

        return fake_run_ssh, calls

    def test_uses_sudo_tpm2_getcap_when_installed(self):
        fake, calls = self._make_run_ssh(
            ("", 0),
            ("TPM2_PT_FAMILY_INDICATOR:\n  raw: 0x322E3000\n", 0),
        )
        m = _import_hardware_steps(run_ssh_side_effect=fake)
        m.tpm_capabilities_can_be_queried(_ctx())
        assert "sudo -n tpm2_getcap properties-fixed" in calls[1]

    def test_fails_when_tpm2_getcap_installed_but_fails(self):
        fake, _ = self._make_run_ssh(
            ("", 0),
            ("ERROR:tcti: failed to open /dev/tpmrm0", 1),
        )
        m = _import_hardware_steps(run_ssh_side_effect=fake)
        with pytest.raises(AssertionError, match="tpm2_getcap failed"):
            m.tpm_capabilities_can_be_queried(_ctx())

    def test_falls_back_to_systemd_analyze_pcrs_when_tpm2_getcap_absent(self):
        pcrs = (
            "NR NAME            SHA256\n"
            " 0 platform-code   0000000000000000000000000000000000000000000000000000000000000000\n"
        )
        fake, calls = self._make_run_ssh(("", 1), ("2\n", 0), (pcrs, 0))
        m = _import_hardware_steps(run_ssh_side_effect=fake)
        m.tpm_capabilities_can_be_queried(_ctx())
        assert "tpm_version_major" in calls[1]
        assert "sudo -n systemd-analyze pcrs" in calls[2]

    def test_fails_when_tpm2_getcap_absent_and_sysfs_missing(self):
        fake, _ = self._make_run_ssh(
            ("", 1),
            ("cat: /sys/class/tpm/tpm0/tpm_version_major: No such file or directory", 1),
        )
        m = _import_hardware_steps(run_ssh_side_effect=fake)
        with pytest.raises(AssertionError, match="Expected TPM major version 2"):
            m.tpm_capabilities_can_be_queried(_ctx())

    def test_fails_when_systemd_analyze_pcrs_fails(self):
        fake, _ = self._make_run_ssh(
            ("", 1),
            ("2", 0),
            ("No TPM2 device found.", 1),
        )
        m = _import_hardware_steps(run_ssh_side_effect=fake)
        with pytest.raises(AssertionError, match="systemd-analyze pcrs failed"):
            m.tpm_capabilities_can_be_queried(_ctx())


# ---------------------------------------------------------------------------
# watchdog_device_is_configured
# ---------------------------------------------------------------------------

class TestWatchdogDeviceIsConfigured:
    def _make_run_ssh(self, *responses):
        calls = []

        def fake_run_ssh(context, cmd, timeout=60):
            idx = min(len(calls), len(responses) - 1)
            calls.append(cmd)
            return responses[idx]

        return fake_run_ssh, calls

    def test_passes_when_sudo_wdctl_reports_device(self):
        wdctl_out = (
            "Device:        /dev/watchdog0\n"
            "Identity:      iTCO_wdt [version 2]\n"
            "Timeout:       30 seconds\n"
        )
        fake, calls = self._make_run_ssh((wdctl_out, 0))
        m = _import_hardware_steps(run_ssh_side_effect=fake)
        m.watchdog_device_is_configured(_ctx())
        assert calls == ["sudo -n wdctl 2>&1"]

    def test_falls_back_to_sysfs_when_watchdog_already_in_use(self):
        fake, calls = self._make_run_ssh(
            ("wdctl: /dev/watchdog0: watchdog already in use, terminating.", 1),
            ("/sys/class/watchdog/watchdog0\tiTCO_wdt\t30\n", 0),
        )
        m = _import_hardware_steps(run_ssh_side_effect=fake)
        m.watchdog_device_is_configured(_ctx())
        assert len(calls) == 2

    def test_falls_back_to_sysfs_when_wdctl_not_installed(self):
        fake, calls = self._make_run_ssh(
            ("sudo: wdctl: command not found", 127),
            ("/sys/class/watchdog/watchdog0\tiTCO_wdt\t30\n", 0),
        )
        m = _import_hardware_steps(run_ssh_side_effect=fake)
        m.watchdog_device_is_configured(_ctx())
        assert len(calls) == 2

    def test_fails_when_wdctl_errors_for_missing_device(self):
        fake, _ = self._make_run_ssh(
            ("wdctl: cannot open /dev/watchdog: No such file or directory", 1),
        )
        m = _import_hardware_steps(run_ssh_side_effect=fake)
        with pytest.raises(AssertionError, match="wdctl failed"):
            m.watchdog_device_is_configured(_ctx())

    def test_fails_when_sysfs_has_no_configured_watchdog(self):
        fake, _ = self._make_run_ssh(
            ("wdctl: /dev/watchdog0: watchdog already in use, terminating.", 1),
            ("", 0),
        )
        m = _import_hardware_steps(run_ssh_side_effect=fake)
        with pytest.raises(AssertionError, match="No configured hardware watchdog"):
            m.watchdog_device_is_configured(_ctx())


# ---------------------------------------------------------------------------
# wayland_session_is_active
# ---------------------------------------------------------------------------

class TestWaylandSessionIsActive:
    def test_passes_when_wayland_session_follows_ssh_and_manager_sessions(self):
        sessions = (
            "Id=1\nType=unspecified\nState=active\nClass=manager\n\n"
            "Id=c1\nType=tty\nState=active\nClass=user\n\n"
            "Id=2\nType=wayland\nState=active\nClass=user\n\n"
        )
        m = _import_hardware_steps(run_ssh_side_effect=lambda ctx, cmd, timeout=60: (sessions, 0))
        m.wayland_session_is_active(_ctx())

    def test_fails_when_only_tty_and_manager_sessions_exist(self):
        sessions = (
            "Id=1\nType=unspecified\nState=active\nClass=manager\n\n"
            "Id=c1\nType=tty\nState=active\nClass=user\n\n"
        )
        m = _import_hardware_steps(run_ssh_side_effect=lambda ctx, cmd, timeout=60: (sessions, 0))
        with pytest.raises(AssertionError, match="No active Wayland user session"):
            m.wayland_session_is_active(_ctx())

    def test_ignores_greeter_wayland_session(self):
        sessions = (
            "Id=c1\nType=wayland\nState=active\nClass=greeter\n\n"
        )
        m = _import_hardware_steps(run_ssh_side_effect=lambda ctx, cmd, timeout=60: (sessions, 0))
        with pytest.raises(AssertionError, match="No active Wayland user session"):
            m.wayland_session_is_active(_ctx())

    def test_fails_when_loginctl_command_fails(self):
        m = _import_hardware_steps(run_ssh_side_effect=lambda ctx, cmd, timeout=60: ("error", 1))
        with pytest.raises(AssertionError, match="Failed to query loginctl sessions"):
            m.wayland_session_is_active(_ctx())

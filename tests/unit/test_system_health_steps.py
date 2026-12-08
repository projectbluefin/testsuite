"""Behavior tests for tests/smoke/features/steps/system_health_steps.py."""

from unittest.mock import patch

from tests.smoke.features.steps import system_health_steps


# ---------------------------------------------------------------------------
# _has_image_reference — recursive dict/list search
# ---------------------------------------------------------------------------

class TestHasImageReference:
    def test_detects_imageDigest_key(self):
        data = {"imageDigest": "sha256:abc123"}
        assert system_health_steps._has_image_reference(data) is True

    def test_detects_image_key(self):
        data = {"image": "ghcr.io/projectbluefin/bluefin:latest"}
        assert system_health_steps._has_image_reference(data) is True

    def test_detects_container_type_key(self):
        data = {"status": {"type": "container"}}
        assert system_health_steps._has_image_reference(data) is True

    def test_returns_false_for_empty_dict(self):
        assert system_health_steps._has_image_reference({}) is False

    def test_returns_false_for_unrelated_keys(self):
        data = {"status": "ok", "version": "1.0"}
        assert system_health_steps._has_image_reference(data) is False

    def test_finds_nested_imageDigest(self):
        data = {"status": {"booted": {"imageDigest": "sha256:abc"}}}
        assert system_health_steps._has_image_reference(data) is True

    def test_finds_image_ref_inside_list(self):
        data = [{"other": 1}, {"imageDigest": "sha256:abc"}]
        assert system_health_steps._has_image_reference(data) is True

    def test_returns_false_for_empty_list(self):
        assert system_health_steps._has_image_reference([]) is False

    def test_returns_false_for_list_of_unrelated_dicts(self):
        data = [{"foo": "bar"}, {"baz": 42}]
        assert system_health_steps._has_image_reference(data) is False

    def test_handles_deeply_nested_structure(self):
        data = {"a": {"b": {"c": [{"d": {"image": "ref"}}]}}}
        assert system_health_steps._has_image_reference(data) is True

    def test_returns_false_for_scalar_string(self):
        assert system_health_steps._has_image_reference("just a string") is False

    def test_returns_false_for_none(self):
        assert system_health_steps._has_image_reference(None) is False

    def test_returns_false_for_integer(self):
        assert system_health_steps._has_image_reference(42) is False


# ---------------------------------------------------------------------------
# _running_in_vm
# ---------------------------------------------------------------------------

class TestRunningInVm:
    def test_returns_true_when_detect_virt_succeeds(self):
        with patch.object(system_health_steps, "_run_host", return_value=("kvm", 0, "")):
            assert system_health_steps._running_in_vm() is True

    def test_returns_false_when_detect_virt_fails(self):
        with patch.object(system_health_steps, "_run_host", return_value=("", 1, "")):
            assert system_health_steps._running_in_vm() is False


class TestAtSpiBus:
    def test_queries_the_vm_session_bus(self):
        with patch.object(
            system_health_steps,
            "_run_host",
            return_value=("('unix:path=/run/user/1000/at-spi/bus_0',)", 0, ""),
        ) as run_host:
            system_health_steps.at_spi_accessibility_bus_is_reachable_from_the_gnome_session(None)

        command = run_host.call_args.args[0]
        assert "source /tmp/session.env" in command
        assert "org.a11y.Bus.GetAddress" in command

    def test_rejects_an_empty_bus_address(self):
        import pytest

        with patch.object(system_health_steps, "_run_host", return_value=("('',)", 0, "")), \
             pytest.raises(AssertionError, match="no Unix address"):
            system_health_steps.at_spi_accessibility_bus_is_reachable_from_the_gnome_session(None)


class TestFailedSystemdUnits:
    def test_ignores_tuned_timeout_inside_qemu(self):
        output = (
            "UNIT LOAD ACTIVE SUB DESCRIPTION\n"
            "tuned.service loaded failed failed Dynamic System Tuning Daemon\n"
            "1 loaded units listed."
        )
        with patch.object(
            system_health_steps,
            "_run_host",
            side_effect=[(output, 0, ""), ("kvm", 0, "")],
        ):
            system_health_steps.no_failed_systemd_units_at_boot(None)

    def test_ignores_nvidia_cdi_units_inside_qemu(self):
        output = (
            "UNIT LOAD ACTIVE SUB DESCRIPTION\n"
            "nvidia-cdi-refresh.path loaded failed failed Trigger NVIDIA CDI refresh\n"
            "nvidia-cdi-refresh.service loaded failed failed Refresh NVIDIA CDI spec\n"
            "2 loaded units listed."
        )
        with patch.object(
            system_health_steps,
            "_run_host",
            side_effect=[(output, 0, ""), ("kvm", 0, ""), ("kvm", 0, "")],
        ):
            system_health_steps.no_failed_systemd_units_at_boot(None)

    def test_ignores_geoclue_inside_qemu(self):
        output = (
            "UNIT LOAD ACTIVE SUB DESCRIPTION\n"
            "geoclue.service loaded failed failed Location Lookup Service\n"
            "1 loaded units listed."
        )
        with patch.object(
            system_health_steps,
            "_run_host",
            side_effect=[(output, 0, ""), ("kvm", 0, "")],
        ):
            system_health_steps.no_failed_systemd_units_at_boot(None)

    def test_rejects_nfs_unit_failures(self):
        import pytest

        output = (
            "UNIT LOAD ACTIVE SUB DESCRIPTION\n"
            "nfs-idmapd.service loaded failed failed NFSv4 ID-name mapping service\n"
            "rpc-statd.service loaded failed failed NFS status monitor\n"
            "2 loaded units listed."
        )
        with patch.object(
            system_health_steps,
            "_run_host",
            side_effect=[(output, 0, ""), ("kvm", 0, ""), ("kvm", 0, "")],
        ):
            with pytest.raises(AssertionError, match="nfs-idmapd.service"):
                system_health_steps.no_failed_systemd_units_at_boot(None)

    def test_rejects_required_service_failure(self):
        import pytest

        output = (
            "UNIT LOAD ACTIVE SUB DESCRIPTION\n"
            "gdm.service loaded failed failed GNOME Display Manager\n"
            "1 loaded units listed."
        )
        with (
            patch.object(
                system_health_steps,
                "_run_host",
                side_effect=[(output, 0, ""), ("kvm", 0, "")],
            ),
            pytest.raises(AssertionError, match="gdm.service"),
        ):
            system_health_steps.no_failed_systemd_units_at_boot(None)


class TestGraphicalTarget:
    def test_waits_for_queued_start_then_passes(self):
        with patch.object(system_health_steps, "_run_host", side_effect=[
            ("inactive", 3, ""),
            ("42 graphical.target start waiting", 0, ""),
            ("active", 0, ""),
        ]), patch.object(system_health_steps.time, "sleep"):
            system_health_steps.graphical_target_is_active(None)

    def test_passes_when_start_finishes_before_job_check(self):
        with patch.object(system_health_steps, "_run_host", side_effect=[
            ("inactive", 3, ""),
            ("42 graphical.target start waiting", 0, ""),
            ("inactive", 3, ""),
            ("", 0, ""),
            ("active", 0, ""),
        ]), patch.object(system_health_steps.time, "sleep"):
            system_health_steps.graphical_target_is_active(None)

    def test_failure_reports_jobs_system_state_and_chain(self):
        import pytest

        with patch.object(system_health_steps, "_run_host", side_effect=[
            ("inactive", 3, "inactive stderr"),
            ("42 other.service start running", 0, ""),
            ("inactive", 3, "inactive stderr"),
            ("degraded", 1, ""),
            ("graphical.target\n  slow.service", 0, ""),
        ]), pytest.raises(AssertionError) as error:
            system_health_steps.graphical_target_is_active(None)
        message = str(error.value)
        assert "42 other.service start running" in message
        assert "degraded" in message
        assert "slow.service" in message
        assert "inactive stderr" in message

    def test_queued_start_times_out_with_diagnostics(self):
        import pytest

        with patch.object(system_health_steps, "_run_host", side_effect=[
            ("inactive", 3, ""),
            ("42 graphical.target start waiting", 0, ""),
            ("inactive", 3, ""),
            ("starting", 1, ""),
            ("waiting.service", 0, ""),
        ]), patch.object(system_health_steps.time, "monotonic", side_effect=[0, 60]), \
             pytest.raises(AssertionError, match="waiting.service"):
            system_health_steps.graphical_target_is_active(None)


class TestUupdSmokeCheck:
    """#1557: Dakota uses Common's 4x/day uupd.timer; Utah uses daily 04:00."""

    @staticmethod
    def _run_feature_timer_command(tmp_path, os_release: str, is_active: str, calendar: str):
        import os
        import subprocess
        from pathlib import Path
        from parse import Parser

        feature = Path(__file__).parents[2] / "tests/smoke/features/system_health.feature"
        line = next(
            raw
            for raw in feature.read_text().splitlines()
            if raw.lstrip().startswith("*") and "TimersCalendar" in raw
        )
        matched = Parser('Run command on VM: "{command}"').parse(line.split("*", 1)[1].strip())
        assert matched, f"step text does not match Run command on VM: {line}"

        os_release_file = tmp_path / "os-release"
        os_release_file.write_text(os_release)
        shim = tmp_path / "bin/systemctl"
        shim.parent.mkdir()
        shim.write_text(
            "#!/bin/sh\n"
            'case "$*" in\n'
            f'  "is-active uupd.timer") printf "%s\\n" "{is_active}" ;;\n'
            f'  "show uupd.timer -p TimersCalendar --value") printf "%s\\n" "{calendar}" ;;\n'
            '  *) echo "unexpected systemctl args: $*" >&2; exit 2 ;;\n'
            "esac\n"
        )
        shim.chmod(0o755)
        env = dict(os.environ, PATH=f"{shim.parent}:{os.environ.get('PATH', '/usr/bin:/bin')}")
        cmd = matched.named["command"].replace("/etc/os-release", str(os_release_file))
        return subprocess.run(["bash", "-c", cmd], capture_output=True, text=True, env=env)

    def test_dakota_accepts_four_times_daily_schedule(self, tmp_path):
        result = self._run_feature_timer_command(
            tmp_path,
            "IMAGE_ID=dakota\n",
            "active",
            "{ OnCalendar=*-*-* 00,06,12,18:00:00 ; next_elapse=Tue 2026-12-08 06:00:00 UTC }",
        )
        assert result.returncode == 0, result.stderr

    def test_dakota_variant_suffix_accepts_four_times_daily_schedule(self, tmp_path):
        result = self._run_feature_timer_command(
            tmp_path,
            "IMAGE_ID=dakota-nvidia\n",
            "active",
            "{ OnCalendar=*-*-* 00,06,12,18:00:00 ; next_elapse=Tue 2026-12-08 06:00:00 UTC }",
        )
        assert result.returncode == 0, result.stderr

    def test_dakota_rejects_old_daily_0400_schedule_with_stderr_diagnostic(self, tmp_path):
        result = self._run_feature_timer_command(
            tmp_path,
            "IMAGE_ID=dakota\n",
            "active",
            "{ OnCalendar=*-*-* 04:00:00 ; next_elapse=Tue 2026-12-08 04:00:00 UTC }",
        )
        assert result.returncode == 1
        assert "cal=OnCalendar=*-*-*_04:00:00" in result.stderr
        assert "want=OnCalendar=*-*-*_00,06,12,18:00:00" in result.stderr

    def test_utah_keeps_daily_0400_schedule(self, tmp_path):
        result = self._run_feature_timer_command(
            tmp_path,
            "IMAGE_ID=utah\n",
            "active",
            "{ OnCalendar=*-*-* 04:00:00 ; next_elapse=Tue 2026-12-08 04:00:00 UTC }",
        )
        assert result.returncode == 0, result.stderr

    def test_inactive_timer_fails_with_stderr_diagnostic(self, tmp_path):
        result = self._run_feature_timer_command(
            tmp_path,
            "IMAGE_ID=dakota\n",
            "inactive",
            "{ OnCalendar=*-*-* 00,06,12,18:00:00 ; next_elapse=n/a }",
        )
        assert result.returncode == 1
        assert "active=inactive" in result.stderr

    def test_non_bluefin_image_skips_timer_schedule_assertion(self, tmp_path):
        result = self._run_feature_timer_command(
            tmp_path,
            "ID=org.gnome.os\n",
            "inactive",
            "",
        )
        assert result.returncode == 0, result.stderr

    def test_step_passes_when_uupd_installed_and_timer_enabled(self):
        with patch.object(
            system_health_steps,
            "_run_host",
            side_effect=[("Usage: uupd", 0, ""), ("enabled", 0, "")],
        ):
            system_health_steps.uupd_auto_updater_is_installed_and_configured(None)

    def test_step_skips_when_uupd_binary_missing(self):
        from types import SimpleNamespace
        from unittest.mock import MagicMock

        scenario = MagicMock()
        ctx = SimpleNamespace(scenario=scenario)
        with patch.object(
            system_health_steps,
            "_run_host",
            return_value=("", 127, "bash: uupd: command not found"),
        ):
            system_health_steps.uupd_auto_updater_is_installed_and_configured(ctx)
        scenario.skip.assert_called_once()

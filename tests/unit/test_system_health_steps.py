"""Behavior tests for tests/smoke/features/steps/system_health_steps.py."""

from unittest.mock import patch

import pytest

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


# systemd-modules-load lines from a dakota-nvidia testing boot in QEMU
# (juanresendiz813/testsuite run 49069121635, vm-serial log).
NVIDIA_MODULES_LOAD_JOURNAL = (
    "Using 4 probe threads\n"
    "Module 'msr' is built in\n"
    "Inserted module 'i2c_dev'\n"
    "Failed to insert module 'nvidia': No such device\n"
    "Failed to insert module 'nvidia_drm': Device or resource busy\n"
    "Failed to insert module 'nvidia_modeset': Device or resource busy\n"
    "Failed to insert module 'nvidia_uvm': Device or resource busy\n"
    "Inserted module 'uinput'\n"
)
# The unit's second run in the same kind of boot, where nvidia itself is busy
# (run 49073804097, GNOME smoke-a, systemd-modules-load[441]).
NVIDIA_MAIN_RUN_JOURNAL = (
    "Using 4 probe threads\n"
    "Module 'msr' is built in\n"
    "Failed to insert module 'nvidia': Device or resource busy\n"
    "Failed to insert module 'nvidia_uvm': Device or resource busy\n"
    "Failed to insert module 'nvidia_drm': Device or resource busy\n"
    "Failed to insert module 'nvidia_modeset': No such device\n"
)
QEMU_PCI_VENDORS = "0x8086\n0x1af4\n0x1b36\n0x1234\n"
MODULES_LOAD_FAILED = (
    "UNIT LOAD ACTIVE SUB DESCRIPTION\n"
    "systemd-modules-load.service loaded failed failed Load Kernel Modules\n"
    "1 loaded units listed."
)


class TestNvidiaModulesLoadExemption:
    def test_excuses_nvidia_only_failures_in_a_vm_without_nvidia_gpu(self):
        excused, reason = system_health_steps.nvidia_modules_load_exemption(
            True, "exit-code", QEMU_PCI_VENDORS, NVIDIA_MODULES_LOAD_JOURNAL
        )
        assert excused is True
        assert "nvidia_uvm" in reason

    def test_not_excused_outside_a_vm(self):
        excused, reason = system_health_steps.nvidia_modules_load_exemption(
            False, "exit-code", QEMU_PCI_VENDORS, NVIDIA_MODULES_LOAD_JOURNAL
        )
        assert excused is False
        assert "not running in a VM" in reason

    def test_not_excused_when_an_nvidia_device_is_present(self):
        excused, reason = system_health_steps.nvidia_modules_load_exemption(
            True, "exit-code", QEMU_PCI_VENDORS + "0x10DE\n", NVIDIA_MODULES_LOAD_JOURNAL
        )
        assert excused is False
        assert "NVIDIA PCI device is present" in reason

    def test_not_excused_when_pci_vendors_are_unreadable(self):
        excused, _ = system_health_steps.nvidia_modules_load_exemption(
            True, "exit-code", "", NVIDIA_MODULES_LOAD_JOURNAL
        )
        assert excused is False

    def test_not_excused_when_another_module_also_failed(self):
        journal = NVIDIA_MODULES_LOAD_JOURNAL + "Failed to find module 'vhost_vsock'\n"
        excused, reason = system_health_steps.nvidia_modules_load_exemption(
            True, "exit-code", QEMU_PCI_VENDORS, journal
        )
        assert excused is False
        assert "vhost_vsock" in reason

    def test_not_excused_for_a_failure_that_names_no_module(self):
        journal = NVIDIA_MODULES_LOAD_JOURNAL + "Failed to read configuration file: Permission denied\n"
        excused, reason = system_health_steps.nvidia_modules_load_exemption(
            True, "exit-code", QEMU_PCI_VENDORS, journal
        )
        assert excused is False
        assert "neither benign nor the no-GPU signature" in reason

    def test_not_excused_when_the_journal_names_no_failed_module(self):
        excused, reason = system_health_steps.nvidia_modules_load_exemption(
            True, "exit-code", QEMU_PCI_VENDORS, "Inserted module 'uinput'\n"
        )
        assert excused is False
        assert "no nvidia.conf module failed with 'No such device'" in reason

    def test_not_excused_for_an_empty_journal(self):
        excused, _ = system_health_steps.nvidia_modules_load_exemption(True, "exit-code", QEMU_PCI_VENDORS, "")
        assert excused is False

    @pytest.mark.parametrize("line", [
        "Failed to find module 'nvidia-uvm'",
        "Failed to look up module alias 'nvidia-drm': No such file or directory",
        "Module 'nvidia_modeset' is deny-listed (by kernel)",
        "Module 'nvidia_modeset' is deny-listed (by kmod)",
        "Failed to insert 'nvidia': No such device",
        "nvidia: module verification failed: signature and/or required key missing",
    ])
    def test_does_not_excuse_other_systemd_failure_wordings(self, line):
        journal = NVIDIA_MODULES_LOAD_JOURNAL + line + "\n"
        excused, reason = system_health_steps.nvidia_modules_load_exemption(
            True, "exit-code", QEMU_PCI_VENDORS, journal)
        assert excused is False
        assert line in reason

    @pytest.mark.parametrize("module", ["nvidia", "nvidia_drm", "nvidia_modeset", "nvidia_uvm"])
    @pytest.mark.parametrize("error", [
        "Exec format error",
        "Key was rejected by service",
        "Unknown symbol in module",
        "Invalid argument",
        "Operation not permitted",
        "No such file or directory",
    ])
    def test_does_not_excuse_a_broken_nvidia_kmod(self, module, error):
        prefix = f"Failed to insert module '{module}': "
        journal = "".join(
            (prefix + error if line.startswith(prefix) else line) + "\n"
            for line in NVIDIA_MODULES_LOAD_JOURNAL.splitlines()
        )
        assert prefix + error in journal
        excused, reason = system_health_steps.nvidia_modules_load_exemption(
            True, "exit-code", QEMU_PCI_VENDORS, journal)
        assert excused is False
        assert "the kmod itself may be broken" in reason
        assert f"{module}: {error}" in reason

    @pytest.mark.parametrize("no_gpu_module", ["nvidia", "nvidia_modeset", "nvidia_drm", "nvidia_uvm"])
    def test_excuses_the_real_runs_whichever_module_lost_the_race(self, no_gpu_module):
        # In the real runs any one of the four gets "No such device" and the
        # other three, nvidia included, get "Device or resource busy".
        journal = "Using 4 probe threads\nModule 'msr' is built in\n" + "".join(
            f"Failed to insert module '{module}': "
            f"{'No such device' if module == no_gpu_module else 'Device or resource busy'}\n"
            for module in ("nvidia", "nvidia_uvm", "nvidia_drm", "nvidia_modeset")
        )
        excused, reason = system_health_steps.nvidia_modules_load_exemption(
            True, "exit-code", QEMU_PCI_VENDORS, journal)
        assert excused is True, reason
        assert f"{no_gpu_module}: No such device" in reason

    def test_excuses_nvidia_failing_with_device_busy(self):
        excused, reason = system_health_steps.nvidia_modules_load_exemption(
            True, "exit-code", QEMU_PCI_VENDORS, NVIDIA_MAIN_RUN_JOURNAL)
        assert excused is True, reason
        assert "nvidia: Device or resource busy" in reason

    def test_not_excused_without_a_no_such_device_line(self):
        journal = "".join(
            line + "\n" for line in NVIDIA_MODULES_LOAD_JOURNAL.splitlines() if "No such device" not in line
        )
        excused, reason = system_health_steps.nvidia_modules_load_exemption(
            True, "exit-code", QEMU_PCI_VENDORS, journal)
        assert excused is False
        assert "no nvidia.conf module failed with 'No such device'" in reason

    def test_not_excused_when_every_module_fails_with_no_such_device(self):
        # systemd-modules-load does not fail the unit for "No such device", so
        # with no "Device or resource busy" line something unlogged failed it.
        journal = NVIDIA_MODULES_LOAD_JOURNAL.replace("Device or resource busy", "No such device")
        excused, reason = system_health_steps.nvidia_modules_load_exemption(
            True, "exit-code", QEMU_PCI_VENDORS, journal)
        assert excused is False
        assert "no nvidia.conf module failed with 'Device or resource busy'" in reason

    def test_does_not_excuse_the_nvidia_line_alone(self):
        excused, reason = system_health_steps.nvidia_modules_load_exemption(
            True, "exit-code", QEMU_PCI_VENDORS, "Failed to insert module 'nvidia': No such device\n")
        assert excused is False
        assert "'No such device' alone does not" in reason

    @pytest.mark.parametrize("line", [
        "Using 1 probe thread",
        "Using 16 probe threads",
        "Module 'msr' is built in",
        "Module 'uinput' is already loaded",
        "Inserted module 'i2c_dev'",
    ])
    def test_benign_lines_do_not_block_the_exemption(self, line):
        journal = line + "\n" + NVIDIA_MODULES_LOAD_JOURNAL
        excused, _ = system_health_steps.nvidia_modules_load_exemption(
            True, "exit-code", QEMU_PCI_VENDORS, journal)
        assert excused is True

    def test_lines_that_only_look_benign_are_not_excused(self):
        journal = NVIDIA_MODULES_LOAD_JOURNAL + "Inserted module 'i2c_dev' but then something else happened\n"
        excused, reason = system_health_steps.nvidia_modules_load_exemption(
            True, "exit-code", QEMU_PCI_VENDORS, journal)
        assert excused is False
        assert "something else happened" in reason

    def test_vm_check_excludes_containers(self):
        with patch.object(system_health_steps, "_run_host", return_value=("", 0, "")) as run_host:
            assert system_health_steps._is_virtual_machine() is True
        assert run_host.call_args.args[0] == "systemd-detect-virt --vm --quiet"
        with patch.object(system_health_steps, "_run_host", return_value=("", 1, "")):
            assert system_health_steps._is_virtual_machine() is False

    def test_step_ignores_the_nvidia_case_and_says_so(self, capsys):
        with patch.object(
            system_health_steps,
            "_run_host",
            side_effect=[
                (MODULES_LOAD_FAILED, 0, ""),
                ("kvm", 0, ""),
                ("kvm", 0, ""),
                ("exit-code", 0, ""),
                (QEMU_PCI_VENDORS, 0, ""),
                ("441", 0, ""),
                (NVIDIA_MAIN_RUN_JOURNAL, 0, ""),
            ],
        ) as run_host:
            system_health_steps.no_failed_systemd_units_at_boot(None)
        commands = [call.args[0] for call in run_host.call_args_list]
        assert system_health_steps.PCI_VENDORS_COMMAND in commands
        assert system_health_steps.MODULES_LOAD_PID_COMMAND in commands
        assert commands[-1] == "journalctl -b _PID=441 -t systemd-modules-load -o cat --no-pager -q"
        assert system_health_steps.MODULES_LOAD_RESULT_COMMAND in commands
        assert "Ignoring failed systemd-modules-load.service" in capsys.readouterr().out

    def test_step_fails_when_a_non_nvidia_module_failed(self):
        journal = NVIDIA_MODULES_LOAD_JOURNAL + "Failed to insert module 'br_netfilter': Invalid argument\n"
        with patch.object(
            system_health_steps,
            "_run_host",
            side_effect=[
                (MODULES_LOAD_FAILED, 0, ""),
                ("kvm", 0, ""),
                ("kvm", 0, ""),
                ("exit-code", 0, ""),
                (QEMU_PCI_VENDORS, 0, ""),
                ("441", 0, ""),
                (journal, 0, ""),
            ],
        ), pytest.raises(AssertionError, match="br_netfilter"):
            system_health_steps.no_failed_systemd_units_at_boot(None)

    def test_step_fails_outside_a_vm_without_reading_more(self):
        with patch.object(
            system_health_steps,
            "_run_host",
            side_effect=[(MODULES_LOAD_FAILED, 0, ""), ("none", 1, ""), ("none", 1, "")],
        ), pytest.raises(AssertionError, match="not running in a VM"):
            system_health_steps.no_failed_systemd_units_at_boot(None)

    def test_step_fails_when_the_journal_cannot_be_read(self):
        with patch.object(
            system_health_steps,
            "_run_host",
            side_effect=[
                (MODULES_LOAD_FAILED, 0, ""),
                ("kvm", 0, ""),
                ("kvm", 0, ""),
                ("exit-code", 0, ""),
                (QEMU_PCI_VENDORS, 0, ""),
                ("441", 0, ""),
                ("", 1, "No journal files were opened due to insufficient permissions."),
            ],
        ), pytest.raises(AssertionError, match="insufficient permissions"):
            system_health_steps.no_failed_systemd_units_at_boot(None)

    @pytest.mark.parametrize("pid_reply", [("", 1, "Failed to connect to bus"), ("0", 0, ""), ("", 0, ""),
                                           ("441; rm -rf /", 0, "")])
    def test_step_fails_without_reading_the_journal_when_the_pid_is_unusable(self, pid_reply):
        with patch.object(
            system_health_steps,
            "_run_host",
            side_effect=[
                (MODULES_LOAD_FAILED, 0, ""),
                ("kvm", 0, ""),
                ("kvm", 0, ""),
                ("exit-code", 0, ""),
                (QEMU_PCI_VENDORS, 0, ""),
                pid_reply,
            ],
        ) as run_host, pytest.raises(AssertionError, match="could not read the PID of the unit's last run"):
            system_health_steps.no_failed_systemd_units_at_boot(None)
        assert not any("journalctl" in call.args[0] for call in run_host.call_args_list)

    def test_journal_is_scoped_to_the_units_last_run(self):
        command = system_health_steps.modules_load_journal_command("441")
        assert command == "journalctl -b _PID=441 -t systemd-modules-load -o cat --no-pager -q"
        for bad in ("", "0", "-1", "441 ", "441;id", "$(id)"):
            with pytest.raises(ValueError):
                system_health_steps.modules_load_journal_command(bad)

    def test_modules_load_is_not_in_the_blanket_ignore_set(self):
        assert system_health_steps.MODULES_LOAD_UNIT not in system_health_steps.IGNORED_FAILED_UNITS_IN_VM

    @pytest.mark.parametrize("module", ["nvidiafb", "nvidia_wmi_ec_backlight", "nvidia-wmi-ec-backlight", "nvidia_peermem"])
    def test_not_excused_for_nvidia_modules_outside_nvidia_conf(self, module):
        journal = NVIDIA_MODULES_LOAD_JOURNAL + f"Failed to insert module '{module}': No such device\n"
        excused, reason = system_health_steps.nvidia_modules_load_exemption(
            True, "exit-code", QEMU_PCI_VENDORS, journal
        )
        assert excused is False
        assert "outside nvidia.conf" in reason

    @pytest.mark.parametrize("result", ["timeout", "signal", "core-dump", "success", ""])
    def test_not_excused_unless_the_unit_exited_with_an_error_code(self, result):
        excused, reason = system_health_steps.nvidia_modules_load_exemption(
            True, result, QEMU_PCI_VENDORS, NVIDIA_MODULES_LOAD_JOURNAL
        )
        assert excused is False
        assert "Result" in reason

    @pytest.mark.parametrize("name,normal", [
        ("nvidia", "nvidia"),
        ("nvidia-drm", "nvidia_drm"),
        ("/usr/lib/modules/6.18.0/extra/nvidia/nvidia-uvm.ko.xz", "nvidia_uvm"),
        ("/lib/modules/6.18.0/updates/nvidia_modeset.ko.zst", "nvidia_modeset"),
        ("nvidia.ko.gz", "nvidia"),
        ("nvidia.ko", "nvidia"),
        ("/lib/modules/x/kernel/drivers/video/fbdev/nvidia/nvidiafb.ko.xz", "nvidiafb"),
    ])
    def test_module_name_normalises_paths_and_dashes(self, name, normal):
        assert system_health_steps.module_name(name) == normal

    def test_excuses_modules_named_by_path(self):
        journal = (
            "Failed to insert module '/usr/lib/modules/6.18.0/extra/nvidia.ko.xz': No such device\n"
            "Failed to insert module '/usr/lib/modules/6.18.0/extra/nvidia-drm.ko.zst': Device or resource busy\n"
        )
        excused, _ = system_health_steps.nvidia_modules_load_exemption(True, "exit-code", QEMU_PCI_VENDORS, journal)
        assert excused is True

    def test_step_fails_when_the_result_is_not_exit_code(self):
        with patch.object(
            system_health_steps,
            "_run_host",
            side_effect=[(MODULES_LOAD_FAILED, 0, ""), ("kvm", 0, ""), ("kvm", 0, ""), ("timeout", 0, ""),
                         (QEMU_PCI_VENDORS, 0, ""), ("441", 0, ""), (NVIDIA_MODULES_LOAD_JOURNAL, 0, "")],
        ), pytest.raises(AssertionError, match="Result is 'timeout'"):
            system_health_steps.no_failed_systemd_units_at_boot(None)

    def test_step_fails_when_the_result_cannot_be_read(self):
        with patch.object(
            system_health_steps,
            "_run_host",
            side_effect=[(MODULES_LOAD_FAILED, 0, ""), ("kvm", 0, ""), ("kvm", 0, ""), ("", 1, "Failed to connect to bus")],
        ), pytest.raises(AssertionError, match="could not read the unit's Result"):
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

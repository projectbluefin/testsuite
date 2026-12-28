"""Unit tests for tests/lifecycle/features/steps/steps.py.

Tests pure helper functions without importing the full behave SSH stack.
"""

import sys
import types
from unittest.mock import MagicMock, call

import pytest


# ---------------------------------------------------------------------------
# Import helper (avoids behave decorator side effects)
# ---------------------------------------------------------------------------

def _import_lifecycle_steps():
    behave_stub = types.ModuleType("behave")
    behave_stub.step = lambda *a, **kw: (lambda f: f)
    sys.modules["behave"] = behave_stub

    ssh_stub = types.ModuleType("tests.shared.ssh_steps")
    ssh_stub.run_ssh = MagicMock()
    sys.modules["tests.shared.ssh_steps"] = ssh_stub

    if "tests.lifecycle.features.steps.steps" in sys.modules:
        del sys.modules["tests.lifecycle.features.steps.steps"]

    import tests.lifecycle.features.steps.steps as m
    return m


class TestRequiredLifecycleVerdict:
    """Targeted qualification must not turn skipped assertions into a pass."""

    def setup_method(self):
        # The environment imports SSH decorators; reuse the isolated step stub.
        _import_lifecycle_steps()
        sys.modules.pop("tests.lifecycle.features.environment", None)
        import tests.lifecycle.features.environment as environment
        self.mod = environment

    @staticmethod
    def scenario(status="passed", step_status="passed", required=True, tags=()):
        return types.SimpleNamespace(
            name="upgrade and rollback",
            effective_tags=list(tags),
            status=types.SimpleNamespace(name=status),
            steps=[types.SimpleNamespace(
                name=("bootc upgrade output indicates image was staged"
                      if required else "optional capability probe"),
                status=types.SimpleNamespace(name=step_status),
            )],
        )

    @staticmethod
    def features(*scenarios):
        return [types.SimpleNamespace(walk_scenarios=lambda: iter(scenarios))]

    def test_required_pass_with_optional_skip_qualifies(self):
        self.mod._assert_required_lifecycle_passed(self.features(
            self.scenario(), self.scenario("skipped", "skipped", required=False),
        ))

    @pytest.mark.parametrize("status", ["skipped", "untested", "failed", "undefined", "error"])
    def test_nonpassing_required_scenario_fails_even_with_other_passes(self, status):
        with pytest.raises(AssertionError, match="upgrade and rollback"):
            self.mod._assert_required_lifecycle_passed(self.features(
                self.scenario(), self.scenario(status),
            ))

    def test_skipped_required_step_cannot_hide_under_passing_scenario(self):
        with pytest.raises(AssertionError, match="skipped or incomplete"):
            self.mod._assert_required_lifecycle_passed(self.features(
                self.scenario(step_status="skipped"),
            ))

    @pytest.mark.parametrize("tag", ["pending", "future", "quarantine", "hardware_blocked"])
    def test_parked_required_scenario_is_not_required(self, tag):
        # A skip-tagged scenario never runs (tests/shared/quarantine.py), so its
        # skipped staging step must not fail a healthy targeted run.
        self.mod._assert_required_lifecycle_passed(self.features(
            self.scenario(), self.scenario("skipped", "skipped", tags=[tag]),
        ))

    def test_only_parked_required_scenarios_cannot_qualify(self):
        with pytest.raises(AssertionError, match="no required upgrade scenarios"):
            self.mod._assert_required_lifecycle_passed(self.features(
                self.scenario("skipped", "skipped", tags=["pending"]),
            ))

    def test_no_required_scenarios_cannot_qualify(self):
        with pytest.raises(AssertionError, match="no required upgrade scenarios"):
            self.mod._assert_required_lifecycle_passed(self.features(
                self.scenario(required=False),
            ))

    def test_targeted_run_checks_complete_model_including_filtered_scenarios(self, monkeypatch):
        monkeypatch.setenv("TARGET_IMAGE", "ghcr.io/projectbluefin/bluefin@sha256:candidate")
        context = types.SimpleNamespace(_runner=types.SimpleNamespace(
            features=self.features(self.scenario(), self.scenario("skipped")),
        ))
        with pytest.raises(AssertionError, match="Lifecycle qualification"):
            self.mod.after_all(context)

    @pytest.mark.parametrize("target, tags, skip, expected_rc", [
        ("candidate", [], True, 1),
        ("candidate", ["--tags", "~required"], True, 1),
        ("candidate", [], False, 0),
        ("", [], True, 0),
    ])
    def test_real_behave_exit_status(self, tmp_path, target, tags, skip, expected_rc):
        """An after_all failure must reach the existing workflow's exit code."""
        import os
        from pathlib import Path
        import subprocess

        root = Path(__file__).resolve().parents[1]
        features = tmp_path / "features"
        (features / "steps").mkdir(parents=True)
        (features / "environment.py").write_text(
            (root / "lifecycle/features/environment.py").read_text()
        )
        (features / "steps/probe.py").write_text(
            'from behave import step\n'
            '@step("a passing probe")\n'
            'def passed(context): pass\n'
            '@step("bootc upgrade output indicates image was staged")\n'
            'def skipped(context): '
            + ('context.scenario.skip("probe unavailable")\n' if skip else 'pass\n')
        )
        (features / "probe.feature").write_text(
            'Feature: verdict probe\n'
            '  Scenario: unrelated pass\n'
            '    * a passing probe\n'
        )
        (features / "required.feature").write_text(
            '@required\n'
            'Feature: required upgrade evidence\n'
            '  Scenario: required upgrade\n'
            '    * bootc upgrade output indicates image was staged\n'
        )
        env = {**os.environ, "TARGET_IMAGE": target, "PYTHONPATH": str(root.parent)}
        result = subprocess.run(
            [sys.executable, "-m", "behave", str(features), *tags],
            env=env, capture_output=True, text=True, timeout=30,
        )
        assert result.returncode == expected_rc, result.stdout + result.stderr
        if expected_rc:
            assert "Lifecycle qualification" in result.stdout + result.stderr

    @pytest.mark.parametrize("target", [None, "", " "])
    def test_exploratory_and_manual_runs_preserve_skips(self, monkeypatch, target):
        if target is None:
            monkeypatch.delenv("TARGET_IMAGE", raising=False)
        else:
            monkeypatch.setenv("TARGET_IMAGE", target)
        # No parsed model is needed for a non-qualification run.
        self.mod.after_all(types.SimpleNamespace())


class TestParseBootcStatus:
    def setup_method(self):
        self.mod = _import_lifecycle_steps()

    def test_returns_status_dict_from_command_stdout(self):
        context = MagicMock(command_stdout='{"status": {"booted": {"pinned": true}}}')

        status = self.mod._parse_bootc_status(context)

        assert status == {"booted": {"pinned": True}}

    def test_raises_when_command_stdout_missing(self):
        context = MagicMock(command_stdout="")

        with pytest.raises(AssertionError, match="No bootc status output available"):
            self.mod._parse_bootc_status(context)

    def test_raises_on_invalid_json(self):
        context = MagicMock(command_stdout="not-json")

        with pytest.raises(AssertionError, match="Invalid bootc status JSON"):
            self.mod._parse_bootc_status(context)

    def test_raises_when_status_is_missing_or_not_a_dict(self):
        missing_status = MagicMock(command_stdout='{"booted": {}}')
        wrong_status_type = MagicMock(command_stdout='{"status": []}')

        with pytest.raises(AssertionError, match="missing 'status' dict"):
            self.mod._parse_bootc_status(missing_status)

        with pytest.raises(AssertionError, match="missing 'status' dict"):
            self.mod._parse_bootc_status(wrong_status_type)


class TestSkipCurrentScenario:
    def setup_method(self):
        self.mod = _import_lifecycle_steps()

    def test_calls_skip_with_reason_when_available(self):
        scenario = MagicMock()
        context = MagicMock(scenario=scenario)

        self.mod._skip_current_scenario(context, "skip me")

        scenario.skip.assert_called_once_with("skip me")

    def test_falls_back_to_skip_without_reason_on_type_error(self):
        scenario = MagicMock()
        scenario.skip.side_effect = [TypeError("legacy skip"), None]
        context = MagicMock(scenario=scenario)

        self.mod._skip_current_scenario(context, "skip me")

        assert scenario.skip.call_args_list == [call("skip me"), call()]

    def test_raises_when_context_has_no_scenario(self):
        context = MagicMock()
        context.scenario = None

        with pytest.raises(AssertionError, match="skip me"):
            self.mod._skip_current_scenario(context, "skip me")


class TestParseOsRelease:
    def setup_method(self):
        self.mod = _import_lifecycle_steps()

    def test_parses_basic_key_value_pairs(self):
        raw = "ID=fedora\nVERSION_ID=42\nNAME=Fedora Linux\n"

        data = self.mod._parse_os_release(raw)

        assert data == {
            "ID": "fedora",
            "VERSION_ID": "42",
            "NAME": "Fedora Linux",
        }

    def test_strips_quotes_and_skips_comments_empty_and_invalid_lines(self):
        raw = (
            '# comment\n'
            '\n'
            'PRETTY_NAME="Bluefin Linux"\n'
            'VARIANT_ID=bluefin\n'
            'not-a-key-value-line\n'
        )

        data = self.mod._parse_os_release(raw)

        assert data == {
            "PRETTY_NAME": "Bluefin Linux",
            "VARIANT_ID": "bluefin",
        }

    def test_splits_only_on_first_equals_sign(self):
        data = self.mod._parse_os_release("KEY=a=b\n")

        assert data == {"KEY": "a=b"}

    def test_raises_on_empty_input(self):
        with pytest.raises(AssertionError, match="No /etc/os-release output available"):
            self.mod._parse_os_release("")


class TestValidFedoraVersion:
    def setup_method(self):
        self.mod = _import_lifecycle_steps()

    @pytest.mark.parametrize("version", ["40", "41", "42"])
    def test_accepts_numeric_version_strings(self, version):
        assert self.mod._valid_fedora_version(version) is True

    @pytest.mark.parametrize("version", ["40.1", "rawhide", "", None, "40a", "abc"])
    def test_rejects_non_numeric_version_strings(self, version):
        assert self.mod._valid_fedora_version(version) is False


class TestUpgradeOutputStaged:
    """The upgrade-staged step is a mandatory qualification gate: a no-op
    upgrade must fail hard, not skip, so a run cannot pass without exercising
    a real upgrade to a distinct candidate digest."""

    def setup_method(self):
        self.mod = _import_lifecycle_steps()

    def test_passes_when_a_new_image_was_queued(self):
        context = MagicMock(command_stdout="Queued for next boot: sha256:aaaa")

        # Must not raise — a real upgrade was staged.
        self.mod.upgrade_output_staged(context)

    def test_passes_when_staged_update_already_present(self):
        # bootc prints this when the staged deployment already matches the
        # fetched digest (prior scenario on same VM, or CI pre-staging).
        context = MagicMock(command_stdout="Staged update present, not changed\n")

        self.mod.upgrade_output_staged(context)

    def test_fails_when_no_update_available(self):
        context = MagicMock(command_stdout="No update available.")

        with pytest.raises(AssertionError, match="no-op"):
            self.mod.upgrade_output_staged(context)

    def test_fails_when_output_is_empty(self):
        context = MagicMock(command_stdout="")

        with pytest.raises(AssertionError, match="no-op"):
            self.mod.upgrade_output_staged(context)

    def test_failure_message_names_the_bootc_output(self):
        context = MagicMock(command_stdout="Already up to date.")

        with pytest.raises(AssertionError, match="Already up to date."):
            self.mod.upgrade_output_staged(context)


class TestMaybeRebootAfterUpgrade:
    def setup_method(self):
        self.mod = _import_lifecycle_steps()

    @pytest.mark.parametrize(
        "output",
        ["Queued for next boot: sha256:aaaa", "Staged update present, not changed"],
    )
    def test_reboots_on_any_staged_marker(self, monkeypatch, output):
        reboot = MagicMock()
        monkeypatch.setattr(self.mod, "reboot_and_wait", reboot)

        self.mod.maybe_reboot_after_upgrade(MagicMock(command_stdout=output))

        reboot.assert_called_once()

    def test_does_not_reboot_on_noop(self, monkeypatch):
        reboot = MagicMock()
        monkeypatch.setattr(self.mod, "reboot_and_wait", reboot)

        self.mod.maybe_reboot_after_upgrade(MagicMock(command_stdout="No update available."))

        reboot.assert_not_called()


def _bootc_status(booted, rollback=None, staged=None, staged_ref=None, booted_ref=None):
    def deployment(digest, ref=None):
        if digest is None:
            return None
        image = {"imageDigest": digest}
        if ref:
            image["image"] = {"image": ref, "transport": "registry"}
        return {"image": image}

    import json

    return json.dumps(
        {
            "status": {
                "booted": deployment(booted, booted_ref),
                "rollback": deployment(rollback),
                "staged": deployment(staged, staged_ref),
            }
        }
    )


class TestRestorePreUpgradeBaseline:
    """Lifecycle scenarios share one VM; each gated upgrade scenario must start
    from the pre-upgrade baseline so its bootc upgrade is a real upgrade."""

    @pytest.fixture(autouse=True)
    def _untargeted(self, monkeypatch):
        monkeypatch.delenv("TARGET_IMAGE", raising=False)

    def setup_method(self):
        self.mod = _import_lifecycle_steps()
        self.commands = []

    def _fake_run_ssh(self, statuses):
        statuses = list(statuses)

        def run_ssh(context, cmd, timeout=60):
            self.commands.append(cmd)
            if cmd == "sudo bootc status --format=json":
                out = statuses.pop(0)
            else:
                out = ""
            context.command_stdout = out
            return out, 0

        return run_ssh

    def _context(self, baseline):
        return types.SimpleNamespace(command_stdout="", lifecycle_baseline=baseline)

    def test_first_call_records_baseline_without_mutating(self, monkeypatch):
        monkeypatch.setattr(
            self.mod,
            "run_ssh",
            self._fake_run_ssh([_bootc_status("sha256:base", staged="sha256:cand", staged_ref="ghcr.io/x:cand")]),
        )
        reboot = MagicMock()
        monkeypatch.setattr(self.mod, "reboot_and_wait", reboot)
        context = self._context({})

        self.mod.restore_pre_upgrade_baseline(context)

        assert context.lifecycle_baseline == {"digest": "sha256:base"}
        assert self.commands == ["sudo bootc status --format=json"]
        reboot.assert_not_called()

    def test_noop_when_still_on_baseline(self, monkeypatch):
        monkeypatch.setattr(
            self.mod, "run_ssh", self._fake_run_ssh([_bootc_status("sha256:base", staged="sha256:cand")])
        )
        reboot = MagicMock()
        monkeypatch.setattr(self.mod, "reboot_and_wait", reboot)
        context = self._context({"digest": "sha256:base"})

        self.mod.restore_pre_upgrade_baseline(context)

        assert self.commands == ["sudo bootc status --format=json"]
        reboot.assert_not_called()

    def test_rolls_back_and_reboots_when_booted_on_candidate(self, monkeypatch):
        monkeypatch.setattr(
            self.mod,
            "run_ssh",
            self._fake_run_ssh(
                [
                    _bootc_status("sha256:cand", rollback="sha256:base"),
                    _bootc_status("sha256:base", rollback="sha256:cand"),
                ]
            ),
        )
        reboot = MagicMock()
        monkeypatch.setattr(self.mod, "reboot_and_wait", reboot)
        context = self._context({"digest": "sha256:base"})

        self.mod.restore_pre_upgrade_baseline(context)

        assert "sudo bootc rollback" in self.commands
        reboot.assert_called_once_with(context)
        assert not any("bootc switch" in c for c in self.commands)

    def test_targeted_run_points_booted_origin_at_target_after_rollback(self, monkeypatch):
        # After a rollback the booted origin is the baseline's own digest ref,
        # so bootc upgrade would be a no-op (run 43348477237). The step points
        # the origin back at the target without staging it.
        monkeypatch.setenv("TARGET_IMAGE", "ghcr.io/x@sha256:cand")
        monkeypatch.setattr(
            self.mod,
            "run_ssh",
            self._fake_run_ssh(
                [
                    _bootc_status("sha256:cand", rollback="sha256:base", booted_ref="ghcr.io/x@sha256:cand"),
                    _bootc_status("sha256:base", rollback="sha256:cand", booted_ref="ghcr.io/x@sha256:base"),
                ]
            ),
        )
        monkeypatch.setattr(self.mod, "reboot_and_wait", MagicMock())
        context = self._context({"digest": "sha256:base"})

        self.mod.restore_pre_upgrade_baseline(context)

        switches = [c for c in self.commands if "bootc switch" in c]
        assert switches == [self.mod.point_origin_command("ghcr.io/x@sha256:cand")]
        assert self.commands[-1] == switches[0]

    def test_targeted_run_points_origin_on_first_call(self, monkeypatch):
        monkeypatch.setenv("TARGET_IMAGE", "ghcr.io/x@sha256:cand")
        monkeypatch.setattr(
            self.mod,
            "run_ssh",
            self._fake_run_ssh([_bootc_status("sha256:base", booted_ref="ghcr.io/x@sha256:base")]),
        )
        monkeypatch.setattr(self.mod, "reboot_and_wait", MagicMock())
        context = self._context({})

        self.mod.restore_pre_upgrade_baseline(context)

        assert context.lifecycle_baseline == {"digest": "sha256:base"}
        assert self.commands[-1] == self.mod.point_origin_command("ghcr.io/x@sha256:cand")

    def test_targeted_run_leaves_origin_already_on_target(self, monkeypatch):
        monkeypatch.setenv("TARGET_IMAGE", "ghcr.io/x@sha256:cand")
        monkeypatch.setattr(
            self.mod,
            "run_ssh",
            self._fake_run_ssh([_bootc_status("sha256:base", booted_ref="ghcr.io/x@sha256:cand")]),
        )
        monkeypatch.setattr(self.mod, "reboot_and_wait", MagicMock())
        context = self._context({"digest": "sha256:base"})

        self.mod.restore_pre_upgrade_baseline(context)

        assert not any("bootc switch" in c for c in self.commands)

    def test_targeted_run_leaves_a_staged_target_alone(self, monkeypatch):
        monkeypatch.setenv("TARGET_IMAGE", "ghcr.io/x@sha256:cand")
        monkeypatch.setattr(
            self.mod,
            "run_ssh",
            self._fake_run_ssh(
                [
                    _bootc_status(
                        "sha256:base",
                        booted_ref="ghcr.io/x@sha256:base",
                        staged="sha256:cand",
                        staged_ref="ghcr.io/x@sha256:cand",
                    )
                ]
            ),
        )
        monkeypatch.setattr(self.mod, "reboot_and_wait", MagicMock())
        context = self._context({"digest": "sha256:base"})

        self.mod.restore_pre_upgrade_baseline(context)

        assert not any("bootc switch" in c for c in self.commands)

    def test_failed_origin_switch_fails_the_step(self, monkeypatch):
        monkeypatch.setenv("TARGET_IMAGE", "ghcr.io/x@sha256:cand")
        statuses = [_bootc_status("sha256:base", booted_ref="ghcr.io/x@sha256:base")]

        def run_ssh(context, cmd, timeout=60):
            self.commands.append(cmd)
            if cmd.startswith("sudo bootc status"):
                context.command_stdout = statuses.pop(0)
                return context.command_stdout, 0
            return "error: unknown flag", 2

        monkeypatch.setattr(self.mod, "run_ssh", run_ssh)
        context = self._context({"digest": "sha256:base"})

        with pytest.raises(AssertionError, match="mutate-in-place"):
            self.mod.restore_pre_upgrade_baseline(context)

    def test_fails_when_baseline_is_unreachable(self, monkeypatch):
        monkeypatch.setattr(
            self.mod,
            "run_ssh",
            self._fake_run_ssh([_bootc_status("sha256:cand", rollback="sha256:other")]),
        )
        monkeypatch.setattr(self.mod, "reboot_and_wait", MagicMock())
        context = self._context({"digest": "sha256:base"})

        with pytest.raises(AssertionError, match="Cannot restore pre-upgrade baseline"):
            self.mod.restore_pre_upgrade_baseline(context)

    def test_fails_when_rollback_does_not_land_on_baseline(self, monkeypatch):
        monkeypatch.setattr(
            self.mod,
            "run_ssh",
            self._fake_run_ssh(
                [
                    _bootc_status("sha256:cand", rollback="sha256:base"),
                    _bootc_status("sha256:cand", rollback="sha256:base"),
                ]
            ),
        )
        monkeypatch.setattr(self.mod, "reboot_and_wait", MagicMock())
        context = self._context({"digest": "sha256:base"})

        with pytest.raises(AssertionError, match="Rollback did not restore baseline"):
            self.mod.restore_pre_upgrade_baseline(context)


def test_point_origin_command_remounts_sysroot_in_a_private_namespace():
    # A booted system mounts /sysroot read-only, so a bare
    # `bootc switch --mutate-in-place` fails ("Writing origin: Read-only file
    # system", run 43504555365).
    import shlex

    mod = _import_lifecycle_steps()
    argv = shlex.split(mod.point_origin_command("ghcr.io/x@sha256:c d"))
    assert argv[:5] == ["sudo", "unshare", "-m", "--", "sh"]
    assert argv[5] == "-c"
    assert argv[6].startswith("mount -o remount,rw /sysroot && exec bootc switch --mutate-in-place")
    assert argv[7:] == ["sh", "ghcr.io/x@sha256:c d"]


def test_point_origin_command_rewrites_the_composefs_origin_directly(tmp_path):
    # `bootc switch --mutate-in-place` is ostree-only: on composefs it opens
    # /sysroot/ostree/deploy and fails "No such file or directory" (run
    # 44931663470). A composefs deployment id selects a direct origin rewrite.
    import shlex
    import subprocess

    mod = _import_lifecycle_steps()
    argv = shlex.split(mod.point_origin_command("ghcr.io/x@sha256:new", "abc123"))
    assert argv[:5] == ["sudo", "unshare", "-m", "--", "sh"]
    assert argv[5] == "-c"
    assert "--mutate-in-place" not in argv[6]
    assert argv[7:] == ["sh", "ghcr.io/x@sha256:new", "abc123"]

    # Run the script against a fake /sysroot laid out as bootc writes it.
    deploy = tmp_path / "state/deploy/abc123"
    deploy.mkdir(parents=True)
    origin = deploy / "abc123.origin"
    origin.write_text(
        "[origin]\n"
        "container-image-reference=ostree-unverified-image:docker://ghcr.io/x@sha256:old\n"
        "\n[boot]\nboot_type=bls\n"
    )
    script = (argv[6]
              .replace("mount -o remount,rw /sysroot || exit 1; ", "")
              .replace("/sysroot", str(tmp_path))
              .replace("/run/", f"{tmp_path}/"))
    out = subprocess.run(["sh", "-c", script, "sh", "ghcr.io/x@sha256:new", "abc123"],
                         capture_output=True, text=True, check=True)
    assert "Updated abc123 to pull from ghcr.io/x@sha256:new" in out.stdout
    assert origin.read_text() == (
        "[origin]\n"
        "container-image-reference=ostree-unverified-image:docker://ghcr.io/x@sha256:new\n"
        "\n[boot]\nboot_type=bls\n"
    )

    # bootc writes the origin with tini, which may put spaces around "="
    # (run 44933769711 found no "key=value" line to rewrite).
    origin.write_text(
        "[origin]\n"
        "container-image-reference = ostree-unverified-image:docker://ghcr.io/x@sha256:old\n"
    )
    subprocess.run(["sh", "-c", script, "sh", "ghcr.io/x@sha256:new", "abc123"],
                   capture_output=True, text=True, check=True)
    assert origin.read_text() == (
        "[origin]\n"
        "container-image-reference = ostree-unverified-image:docker://ghcr.io/x@sha256:new\n"
    )

    # An origin with no image reference fails and shows what it has.
    origin.write_text("[origin]\nrefspec = something\n")
    miss = subprocess.run(["sh", "-c", script, "sh", "ghcr.io/x@sha256:new", "abc123"],
                          capture_output=True, text=True)
    assert miss.returncode != 0 and "no container-image-reference to rewrite" in miss.stderr

    # A missing origin fails instead of reporting success.
    bad = subprocess.run(["sh", "-c", script, "sh", "ghcr.io/x@sha256:new", "nope"],
                         capture_output=True, text=True)
    assert bad.returncode != 0 and "no composefs origin" in bad.stderr


def test_point_origin_uses_the_booted_composefs_id(monkeypatch):
    mod = _import_lifecycle_steps()
    monkeypatch.setenv("TARGET_IMAGE", "ghcr.io/x@sha256:new")
    run = MagicMock(return_value=("Updated", 0))
    monkeypatch.setattr(mod, "run_ssh", run)
    status = {"booted": {"image": {"image": {"image": "ghcr.io/x@sha256:old"}},
                         "composefs": {"verity": "abc123"}}}
    mod._point_booted_origin_at_target(MagicMock(), status)
    assert run.call_args[0][1] == mod.point_origin_command("ghcr.io/x@sha256:new", "abc123")

    status = {"booted": {"image": {"image": {"image": "ghcr.io/x@sha256:old"}}, "ostree": {}}}
    mod._point_booted_origin_at_target(MagicMock(), status)
    assert run.call_args[0][1] == mod.point_origin_command("ghcr.io/x@sha256:new")


class TestIsDeploymentSettled:
    def setup_method(self):
        self.mod = _import_lifecycle_steps()

    def test_settled_with_booted_and_no_staged(self):
        raw = '{"status": {"booted": {"image": {"imageDigest": "sha256:abc"}}, "staged": null}}'
        settled, reason = self.mod._is_deployment_settled(raw)
        assert settled is True
        assert "deployment is settled" in reason

    def test_settled_with_booted_and_staged_omitted(self):
        raw = '{"status": {"booted": {"image": {"imageDigest": "sha256:abc"}}}}'
        settled, reason = self.mod._is_deployment_settled(raw)
        assert settled is True
        assert "deployment is settled" in reason

    def test_not_settled_when_staged_present(self):
        raw = '{"status": {"booted": {"image": {}}, "staged": {"image": {}}}}'
        settled, reason = self.mod._is_deployment_settled(raw)
        assert settled is False
        assert "staged deployment is present" in reason

    def test_not_settled_when_booted_missing(self):
        raw = '{"status": {"staged": null}}'
        settled, reason = self.mod._is_deployment_settled(raw)
        assert settled is False
        assert "missing or empty 'booted'" in reason

    def test_not_settled_when_booted_empty_dict(self):
        raw = '{"status": {"booted": {}}}'
        settled, reason = self.mod._is_deployment_settled(raw)
        assert settled is False
        assert "missing or empty 'booted'" in reason

    def test_not_settled_when_status_missing(self):
        raw = '{"booted": {"image": {}}}'
        settled, reason = self.mod._is_deployment_settled(raw)
        assert settled is False
        assert "missing 'status' dict" in reason

    def test_not_settled_when_status_not_a_dict(self):
        raw = '{"status": "ready"}'
        settled, reason = self.mod._is_deployment_settled(raw)
        assert settled is False
        assert "missing 'status' dict" in reason

    def test_not_settled_when_top_level_not_a_dict(self):
        raw = '["status"]'
        settled, reason = self.mod._is_deployment_settled(raw)
        assert settled is False
        assert "top-level JSON is list" in reason

    def test_not_settled_when_invalid_json(self):
        settled, reason = self.mod._is_deployment_settled("not-json")
        assert settled is False
        assert "invalid bootc status JSON" in reason

    def test_not_settled_when_empty_or_whitespace(self):
        settled, reason = self.mod._is_deployment_settled("")
        assert settled is False
        assert "output was empty" in reason

        settled, reason = self.mod._is_deployment_settled("   \n\t")
        assert settled is False
        assert "output was empty" in reason


class TestDeploymentIsSettled:
    def setup_method(self):
        self.mod = _import_lifecycle_steps()

    def test_settles_immediately_when_valid(self, monkeypatch):
        context = MagicMock()
        valid_json = '{"status": {"booted": {"image": "ref"}, "staged": null}}'
        self.mod.run_ssh.return_value = (valid_json, 0)
        sleep_mock = MagicMock()
        monkeypatch.setattr(self.mod, "sleep", sleep_mock)

        self.mod.deployment_is_settled(context, timeout=60)

        self.mod.run_ssh.assert_called_once_with(
            context, "sudo bootc status --format=json", timeout=15
        )
        sleep_mock.assert_not_called()

    def test_retries_and_succeeds_after_transient_states(self, monkeypatch):
        context = MagicMock()
        staged_json = '{"status": {"booted": {"image": "ref"}, "staged": {"image": "new"}}}'
        settled_json = '{"status": {"booted": {"image": "ref"}, "staged": null}}'
        self.mod.run_ssh.side_effect = [
            ("error: locked", 1),
            (staged_json, 0),
            (settled_json, 0),
        ]
        sleep_mock = MagicMock()
        monkeypatch.setattr(self.mod, "sleep", sleep_mock)

        self.mod.deployment_is_settled(context, timeout=60)

        assert self.mod.run_ssh.call_count == 3
        assert sleep_mock.call_count == 2

    def test_raises_assertion_error_on_deadline_expiration(self, monkeypatch):
        import subprocess

        context = MagicMock()
        self.mod.run_ssh.side_effect = subprocess.TimeoutExpired(cmd="ssh", timeout=15)
        sleep_mock = MagicMock()
        monkeypatch.setattr(self.mod, "sleep", sleep_mock)

        # Mock time progression to trigger deadline expiration
        times = [100.0, 105.0, 115.0]
        monkeypatch.setattr(self.mod, "time", lambda: times.pop(0) if times else 200.0)

        with pytest.raises(AssertionError, match="Deployment did not settle within 10s"):
            self.mod.deployment_is_settled(context, timeout=10)

    def test_deployment_is_settled_with_timeout(self, monkeypatch):
        context = MagicMock()
        valid_json = '{"status": {"booted": {"image": "ref"}}}'
        self.mod.run_ssh.return_value = (valid_json, 0)
        monkeypatch.setattr(self.mod, "sleep", MagicMock())

        self.mod.deployment_is_settled_with_timeout(context, timeout=45)

        self.mod.run_ssh.assert_called_once_with(
            context, "sudo bootc status --format=json", timeout=15
        )



class TestDigestVerification:
    """Missing evidence and same-image reboots must fail rather than skip."""

    original = "sha256:" + "a" * 64
    candidate = "sha256:" + "b" * 64

    def setup_method(self):
        self.mod = _import_lifecycle_steps()

    def context(self, booted=None, staged=None, original=None, expected=None):
        return types.SimpleNamespace(
            command_stdout=_bootc_status(booted, staged=staged),
            original_digest=original,
            expected_upgrade_digest=expected,
            scenario=MagicMock(),
        )

    def status_command(self, context, rc=0):
        self.mod.run_ssh.side_effect = lambda *a, **kw: (context.command_stdout, rc)

    @pytest.mark.parametrize("digest", [None, "", "sha256:abcd", "not-a-digest"])
    def test_original_capture_rejects_missing_or_invalid_digest(self, digest):
        context = self.context(booted=digest)
        self.status_command(context)
        with pytest.raises(AssertionError, match="booted imageDigest"):
            self.mod.capture_original_digest(context)
        assert context.original_digest is None

    def test_original_capture_checks_command_return_code(self):
        context = self.context(booted=self.original)
        self.status_command(context, rc=1)
        with pytest.raises(AssertionError, match="exited 1"):
            self.mod.capture_original_digest(context)
        assert context.original_digest is None

    def test_distinct_candidate_is_captured_and_verified_after_reboot(self):
        context = self.context(booted=self.original)
        self.status_command(context)
        self.mod.capture_original_digest(context)
        context.command_stdout = _bootc_status(self.original, staged=self.candidate)
        self.mod.capture_staged_digest(context)
        assert context.expected_upgrade_digest == self.candidate
        context.command_stdout = _bootc_status(self.candidate)
        self.mod.active_matches_target(context)
        context.command_stdout = _bootc_status(self.original)
        self.mod.active_matches_original(context)
        context.scenario.skip.assert_not_called()

    @pytest.mark.parametrize("staged", [None, "", "sha256:abcd", original])
    def test_candidate_capture_rejects_absent_invalid_or_unchanged_digest(self, staged):
        context = self.context(booted=self.original, staged=staged, original=self.original)
        self.status_command(context)
        with pytest.raises(AssertionError):
            self.mod.capture_staged_digest(context)
        assert context.expected_upgrade_digest is None

    def test_candidate_capture_requires_original_evidence(self):
        context = self.context(booted=self.original, staged=self.candidate)
        self.status_command(context)
        with pytest.raises(AssertionError, match="original_digest is not set"):
            self.mod.capture_staged_digest(context)

    def test_candidate_capture_checks_command_return_code(self):
        context = self.context(booted=self.original, staged=self.candidate, original=self.original)
        self.status_command(context, rc=1)
        with pytest.raises(AssertionError, match="exited 1"):
            self.mod.capture_staged_digest(context)
        assert context.expected_upgrade_digest is None

    @pytest.mark.parametrize("check", ["active_matches_target", "active_matches_original"])
    def test_verification_fails_without_expected_evidence(self, check):
        context = self.context(booted=self.original)
        with pytest.raises(AssertionError, match="is not set"):
            getattr(self.mod, check)(context)
        context.scenario.skip.assert_not_called()

    @pytest.mark.parametrize("check", ["active_matches_target", "active_matches_original"])
    def test_verification_rejects_wrong_running_digest(self, check):
        context = self.context(
            booted=self.candidate, original=self.original, expected=self.original,
        )
        with pytest.raises(AssertionError, match="Active digest"):
            getattr(self.mod, check)(context)
        context.scenario.skip.assert_not_called()


class TestOsReleaseBluefinIdentity:
    """dakota is Bluefin on GNOME OS (ID=bluefin-dakota, ID_LIKE=org.gnome.os);
    the step used to require a Fedora ID and failed it (run 43526626625)."""

    DAKOTA = (
        'NAME="Bluefin"\nID=bluefin-dakota\nID_LIKE=org.gnome.os\n'
        'PRETTY_NAME="Bluefin (Dakotaraptor)"\nVARIANT_ID=bluefin\n'
    )
    UTAH = 'NAME="Bluefin"\nID=bluefin\nID_LIKE=fedora\nVARIANT_ID=bluefin\nPRETTY_NAME="Bluefin"\n'
    UBUNTU = 'NAME="Ubuntu"\nID=ubuntu\nID_LIKE=debian\nPRETTY_NAME="Ubuntu 24.04"\n'
    OHIO = (
        'NAME="Ohio"\nID=ohio\nID_LIKE="org.gnome.os"\n'
        'PRETTY_NAME="Ohio"\nIMAGE_ID="ohio"\n'
    )
    OHIO_WRONG_IMAGE = 'NAME="Ohio"\nID=ohio\nIMAGE_ID="other"\n'

    def setup_method(self):
        self.mod = _import_lifecycle_steps()

    def _check(self, text):
        self.mod.os_release_reports_bluefin_identity(types.SimpleNamespace(command_stdout=text))

    def test_dakota_and_utah_pass(self):
        self._check(self.DAKOTA)
        self._check(self.UTAH)

    def test_ohio_passes(self):
        self._check(self.OHIO)

    @pytest.mark.parametrize("image_id", ["ohio-nvidia", "ohio-gaming", "ohio-nvidia-gaming"])
    def test_ohio_flavor_passes(self, image_id):
        self._check(self.OHIO.replace('IMAGE_ID="ohio"', f'IMAGE_ID="{image_id}"'))

    def test_ohio_wrong_image_id_fails(self):
        with pytest.raises(AssertionError, match="IMAGE_ID=ohio"):
            self._check(self.OHIO_WRONG_IMAGE)

    def test_non_bluefin_fails(self):
        with pytest.raises(AssertionError, match="Bluefin os-release identity"):
            self._check(self.UBUNTU)


class TestComposefsUpgradeStaged:
    """A composefs upgrade prints no "Queued for next boot" (bootc_composefs/
    update.rs), so on COMPOSEFS=true the gate reads bootc status (#1215)."""

    def setup_method(self):
        self.mod = _import_lifecycle_steps()

    def _status(self, monkeypatch, booted, staged):
        import json

        def deployment(digest):
            if digest is None:
                return None
            return {"image": {"imageDigest": digest}, "composefs": {"verity": "v" + digest[-4:]}}

        raw = json.dumps({"status": {"booted": deployment(booted), "staged": deployment(staged)}})

        def fake_run_ssh(context, command):
            context.command_stdout = raw
            return raw, 0

        monkeypatch.setattr(self.mod, "run_ssh", fake_run_ssh)

    def _context(self, output):
        return types.SimpleNamespace(command_stdout=output, ssh_rc=0, last_ssh_result=None)

    def test_silent_composefs_upgrade_with_a_distinct_staged_digest_passes(self, monkeypatch):
        monkeypatch.setenv("COMPOSEFS", "true")
        self._status(monkeypatch, "sha256:" + "a" * 64, "sha256:" + "b" * 64)
        context = self._context("")
        self.mod.upgrade_output_staged(context)
        # The status read does not replace the upgrade output.
        assert context.command_stdout == ""

    def test_update_already_staged_passes(self, monkeypatch):
        monkeypatch.setenv("COMPOSEFS", "true")
        self._status(monkeypatch, "sha256:" + "a" * 64, "sha256:" + "b" * 64)
        output = "Update already staged. To apply update run `bootc update --apply`"
        context = self._context(output)
        self.mod.upgrade_output_staged(context)
        assert context.command_stdout == output

    def test_composefs_noop_with_nothing_staged_fails(self, monkeypatch):
        monkeypatch.setenv("COMPOSEFS", "true")
        self._status(monkeypatch, "sha256:" + "a" * 64, None)
        with pytest.raises(AssertionError, match="no-op"):
            self.mod.upgrade_output_staged(self._context("No changes in: ghcr.io/x"))

    def test_staged_equal_to_booted_fails(self, monkeypatch):
        monkeypatch.setenv("COMPOSEFS", "true")
        self._status(monkeypatch, "sha256:" + "a" * 64, "sha256:" + "a" * 64)
        with pytest.raises(AssertionError, match="no-op"):
            self.mod.upgrade_output_staged(self._context(""))

    def test_ostree_never_reads_status(self, monkeypatch):
        monkeypatch.delenv("COMPOSEFS", raising=False)
        run = MagicMock()
        monkeypatch.setattr(self.mod, "run_ssh", run)
        with pytest.raises(AssertionError, match="no-op"):
            self.mod.upgrade_output_staged(self._context(""))
        run.assert_not_called()

    def test_conditional_reboot_follows_the_composefs_status(self, monkeypatch):
        monkeypatch.setenv("COMPOSEFS", "true")
        self._status(monkeypatch, "sha256:" + "a" * 64, "sha256:" + "b" * 64)
        reboot = MagicMock()
        monkeypatch.setattr(self.mod, "reboot_and_wait", reboot)
        self.mod.maybe_reboot_after_upgrade(self._context(""))
        reboot.assert_called_once()


class TestOstreeOnlyScenarios:
    def setup_method(self):
        _import_lifecycle_steps()
        sys.modules.pop("tests.lifecycle.features.environment", None)
        import tests.lifecycle.features.environment as environment
        self.mod = environment

    @staticmethod
    def scenario(tags, status="skipped"):
        return types.SimpleNamespace(
            name="ostree admin status reports at least two deployments after upgrade",
            effective_tags=list(tags),
            tags=list(tags),
            status=types.SimpleNamespace(name=status),
            steps=[types.SimpleNamespace(
                name="bootc upgrade output indicates image was staged",
                status=types.SimpleNamespace(name=status),
            )],
            skip=MagicMock(),
        )

    def test_skipped_with_a_reason_on_composefs(self, monkeypatch):
        monkeypatch.setenv("COMPOSEFS", "true")
        scenario = self.scenario(["lifecycle", "ostree", "ostree_only"])
        self.mod.before_scenario(types.SimpleNamespace(), scenario)
        scenario.skip.assert_called_once_with(self.mod.OSTREE_ONLY_SKIP_REASON)
        assert "ostree-only" in self.mod.OSTREE_ONLY_SKIP_REASON

    def test_not_required_on_composefs(self, monkeypatch):
        monkeypatch.setenv("COMPOSEFS", "true")
        passed = self.scenario(["lifecycle", "upgrade"], status="passed")
        skipped = self.scenario(["lifecycle", "ostree", "ostree_only"])
        self.mod._assert_required_lifecycle_passed(
            [types.SimpleNamespace(walk_scenarios=lambda: iter([passed, skipped]))])

    def test_still_runs_and_is_required_on_ostree(self, monkeypatch):
        monkeypatch.delenv("COMPOSEFS", raising=False)
        scenario = self.scenario(["lifecycle", "ostree", "ostree_only"])
        assert not self.mod._ostree_only_skipped(scenario)
        with pytest.raises(AssertionError, match="skipped or incomplete"):
            self.mod._assert_required_lifecycle_passed(
                [types.SimpleNamespace(walk_scenarios=lambda: iter([scenario]))])


def test_only_the_ostree_admin_scenarios_are_ostree_only():
    from pathlib import Path

    root = Path(__file__).resolve().parents[2] / "tests/lifecycle/features"
    tagged = []
    for feature in root.glob("*.feature"):
        lines = feature.read_text().splitlines()
        for i, line in enumerate(lines):
            if "@ostree_only" in line and line.strip().startswith("@"):
                tagged.append(lines[i + 1].strip())
    assert sorted(tagged) == [
        "Scenario: bootc can pin and unpin the current deployment",
        "Scenario: ostree admin status reports at least two deployments after upgrade",
    ]


class TestComposefsBaselineRestore:
    """composefs skips an upgrade to an image that is still the rollback
    deployment, so the restore deletes that candidate (run 44935806454)."""

    BASE = "sha256:" + "a" * 64
    CAND = "sha256:" + "b" * 64

    def setup_method(self):
        self.mod = _import_lifecycle_steps()
        self.commands = []

    @staticmethod
    def _status(booted, rollback=None):
        import json

        def dep(digest, verity):
            if digest is None:
                return None
            return {"image": {"imageDigest": digest}, "composefs": {"verity": verity}}

        return json.dumps({"status": {"booted": dep(booted, "vbase" if booted == TestComposefsBaselineRestore.BASE else "vcand"),
                                      "rollback": dep(rollback, "vcand" if rollback == TestComposefsBaselineRestore.CAND else "vbase"),
                                      "staged": None}})

    def _run_ssh(self, statuses):
        statuses = list(statuses)

        def run_ssh(context, cmd, timeout=60):
            self.commands.append(cmd)
            out = statuses.pop(0) if cmd == "sudo bootc status --format=json" else ""
            context.command_stdout = out
            return out, 0

        return run_ssh

    def test_rollback_then_delete_the_candidate(self, monkeypatch):
        monkeypatch.setenv("COMPOSEFS", "true")
        monkeypatch.delenv("TARGET_IMAGE", raising=False)
        monkeypatch.setattr(self.mod, "run_ssh", self._run_ssh([
            self._status(self.CAND, rollback=self.BASE),   # booted on the candidate
            self._status(self.BASE, rollback=self.CAND),   # after rollback + reboot
            self._status(self.BASE),                       # after the delete
        ]))
        monkeypatch.setattr(self.mod, "reboot_and_wait", MagicMock())
        context = types.SimpleNamespace(command_stdout="", lifecycle_baseline={"digest": self.BASE})
        self.mod.restore_pre_upgrade_baseline(context)
        assert "sudo bootc rollback" in self.commands
        assert "sudo bootc delete-deployment vcand" in self.commands
        assert self.commands.index("sudo bootc rollback") < self.commands.index("sudo bootc delete-deployment vcand")

    def test_never_deletes_the_baseline(self, monkeypatch):
        monkeypatch.setenv("COMPOSEFS", "true")
        monkeypatch.delenv("TARGET_IMAGE", raising=False)
        monkeypatch.setattr(self.mod, "run_ssh", self._run_ssh([
            self._status(self.BASE, rollback=self.BASE),
        ]))
        context = types.SimpleNamespace(command_stdout="", lifecycle_baseline={"digest": self.BASE})
        self.mod.restore_pre_upgrade_baseline(context)
        assert not any("delete-deployment" in c for c in self.commands)

    def test_ostree_never_deletes(self, monkeypatch):
        monkeypatch.delenv("COMPOSEFS", raising=False)
        monkeypatch.delenv("TARGET_IMAGE", raising=False)
        monkeypatch.setattr(self.mod, "run_ssh", self._run_ssh([
            self._status(self.CAND, rollback=self.BASE),
            self._status(self.BASE, rollback=self.CAND),
        ]))
        monkeypatch.setattr(self.mod, "reboot_and_wait", MagicMock())
        context = types.SimpleNamespace(command_stdout="", lifecycle_baseline={"digest": self.BASE})
        self.mod.restore_pre_upgrade_baseline(context)
        assert not any("delete-deployment" in c for c in self.commands)


class TestCancelStagedDeployment:
    def setup_method(self):
        self.mod = _import_lifecycle_steps()
        self.commands = []

    def _run_ssh(self, status_raw):
        def run_ssh(context, cmd, timeout=60):
            self.commands.append(cmd)
            out = status_raw if cmd == "sudo bootc status --format=json" else ""
            context.command_stdout = out
            return out, 0
        return run_ssh

    def test_ostree_cancels_with_bootc_rollback(self, monkeypatch):
        monkeypatch.delenv("COMPOSEFS", raising=False)
        monkeypatch.setattr(self.mod, "run_ssh", self._run_ssh(""))
        self.mod.cancel_staged_deployment(types.SimpleNamespace(command_stdout=""))
        assert self.commands == ["sudo bootc rollback"]

    def test_composefs_deletes_the_staged_deployment(self, monkeypatch):
        import json

        monkeypatch.setenv("COMPOSEFS", "true")
        raw = json.dumps({"status": {"booted": {"composefs": {"verity": "vbase"}},
                                     "staged": {"composefs": {"verity": "vcand"}}}})
        monkeypatch.setattr(self.mod, "run_ssh", self._run_ssh(raw))
        self.mod.cancel_staged_deployment(types.SimpleNamespace(command_stdout=""))
        assert self.commands[-1] == "sudo bootc delete-deployment vcand"

    def test_composefs_without_a_staged_deployment_fails(self, monkeypatch):
        import json

        monkeypatch.setenv("COMPOSEFS", "true")
        raw = json.dumps({"status": {"booted": {"composefs": {"verity": "vbase"}}, "staged": None}})
        monkeypatch.setattr(self.mod, "run_ssh", self._run_ssh(raw))
        with pytest.raises(AssertionError, match="No staged composefs deployment"):
            self.mod.cancel_staged_deployment(types.SimpleNamespace(command_stdout=""))

    def test_rollback_failure_is_reported(self, monkeypatch):
        monkeypatch.delenv("COMPOSEFS", raising=False)
        monkeypatch.setattr(self.mod, "run_ssh", lambda c, cmd, timeout=60: ("No rollback available", 1))
        with pytest.raises(AssertionError, match="sudo bootc rollback exited 1"):
            self.mod.cancel_staged_deployment(types.SimpleNamespace(command_stdout=""))

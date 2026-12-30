"""Unit tests for tests/common features step and environment helpers."""
import sys
import types
from unittest.mock import MagicMock

import pytest


# ---------------------------------------------------------------------------
# Import helper
# ---------------------------------------------------------------------------

def _import_common_steps():
    behave_stub = types.ModuleType("behave")
    behave_stub.step = lambda *a, **kw: (lambda f: f)
    sys.modules["behave"] = behave_stub

    ssh_steps_stub = types.ModuleType("tests.shared.ssh_steps")
    ssh_steps_stub.run_ssh = lambda *a, **kw: ("", 0)
    _ensure_tests_shared_package()
    sys.modules["tests.shared.ssh_steps"] = ssh_steps_stub

    for key in list(sys.modules):
        if "common.features.steps.steps" in key:
            del sys.modules[key]

    import tests.common.features.steps.steps as m  # noqa: PLC0415
    return m


def _ctx(**attrs):
    ctx = MagicMock()
    for k, v in attrs.items():
        setattr(ctx, k, v)
    return ctx


_ENVIRONMENT_STUB_KEYS = [
    "tests.shared.ssh_steps",
    "tests.shared.quarantine",
    "tests.shared.timing",
]


def _ensure_tests_shared_package():
    """Make sure `tests.shared` in sys.modules is the real package.

    `before_scenario` imports `tests.shared.quarantine` lazily, at call time
    rather than at module import. If `tests.shared` has been replaced by a
    plain `ModuleType` it carries no `__path__`, so that submodule import
    raises `ModuleNotFoundError: 'tests.shared' is not a package` — but only
    when this file runs in isolation, since a real import elsewhere in the
    suite otherwise leaves the genuine package cached.
    """
    cached = sys.modules.get("tests.shared")
    if cached is not None and not hasattr(cached, "__path__"):
        # A previous helper installed a non-package stub; drop it so the
        # import below resolves the real package from disk.
        del sys.modules["tests.shared"]

    import tests.shared  # noqa: PLC0415

    sys.modules["tests.shared"] = tests.shared

def _import_common_environment(*, run_ssh_returncode=0):
    ssh_steps_stub = types.ModuleType("tests.shared.ssh_steps")

    def _run_ssh(context, cmd, timeout=60):
        context.command_stdout = ""
        context.last_command_output = ""
        context.ssh_rc = run_ssh_returncode
        context.last_ssh_result = None
        return "", run_ssh_returncode

    ssh_steps_stub.run_ssh = _run_ssh

    # Save originals before overwriting — restored in teardown via the sentinel
    # dict stored on the returned module so callers can clean up.
    _saved = {k: sys.modules.get(k) for k in _ENVIRONMENT_STUB_KEYS}

    _ensure_tests_shared_package()
    sys.modules["tests.shared.ssh_steps"] = ssh_steps_stub

    quarantine_stub = types.ModuleType("tests.shared.quarantine")
    quarantine_stub.skip_quarantine = lambda scenario: False
    sys.modules["tests.shared.quarantine"] = quarantine_stub

    timing_stub = types.ModuleType("tests.shared.timing")
    timing_stub.record_start = lambda context: None
    timing_stub.record_end = lambda context, scenario: None
    sys.modules["tests.shared.timing"] = timing_stub

    for key in list(sys.modules):
        if key.endswith("common.features.environment"):
            del sys.modules[key]

    import tests.common.features.environment as m  # noqa: PLC0415

    # Restore sys.modules so the stub does not shadow the real timing module
    # for subsequent test files (e.g. test_timing.py).
    for k, v in _saved.items():
        if v is None:
            sys.modules.pop(k, None)
        else:
            sys.modules[k] = v

    return m


class _Scenario:
    def __init__(self, tags, name=""):
        self.tags = list(tags)
        self.effective_tags = list(tags)
        self.name = name
        self.skip_message = None

    def skip(self, message=None):
        self.skip_message = message


# ---------------------------------------------------------------------------
# last_command_exits_with_non_zero_status
# ---------------------------------------------------------------------------

class TestLastCommandExitsWithNonZeroStatus:
    def test_passes_when_rc_is_nonzero(self):
        m = _import_common_steps()
        ctx = _ctx(ssh_rc=1, last_ssh_result=None)
        m.last_command_exits_with_non_zero_status(ctx)  # should not raise

    def test_passes_when_rc_is_large_nonzero(self):
        m = _import_common_steps()
        ctx = _ctx(ssh_rc=127, last_ssh_result=None)
        m.last_command_exits_with_non_zero_status(ctx)  # should not raise

    def test_raises_when_rc_is_zero(self):
        m = _import_common_steps()
        ctx = _ctx(ssh_rc=0, last_ssh_result=None)
        with pytest.raises(AssertionError, match="non-zero"):
            m.last_command_exits_with_non_zero_status(ctx)

    def test_raises_when_rc_is_none(self):
        m = _import_common_steps()
        ctx = _ctx(ssh_rc=None, last_ssh_result=None)
        with pytest.raises(AssertionError):
            m.last_command_exits_with_non_zero_status(ctx)

    def test_raises_when_ssh_rc_missing(self):
        m = _import_common_steps()
        ctx = MagicMock(spec=[])  # no attributes at all
        with pytest.raises(AssertionError):
            m.last_command_exits_with_non_zero_status(ctx)

    def test_includes_stdout_in_error_message(self):
        m = _import_common_steps()
        last_result = MagicMock()
        last_result.stderr = ""
        last_result.stdout = "unexpected success output"
        ctx = _ctx(ssh_rc=0, last_ssh_result=last_result)
        with pytest.raises(AssertionError, match="unexpected success output"):
            m.last_command_exits_with_non_zero_status(ctx)

    def test_includes_stderr_in_error_message(self):
        m = _import_common_steps()
        last_result = MagicMock()
        last_result.stderr = "something went wrong but rc=0"
        last_result.stdout = ""
        ctx = _ctx(ssh_rc=0, last_ssh_result=last_result)
        with pytest.raises(AssertionError, match="something went wrong"):
            m.last_command_exits_with_non_zero_status(ctx)


class TestCommonEnvironmentRequiresBrew:
    def test_skips_requires_brew_when_brew_is_missing(self):
        m = _import_common_environment(run_ssh_returncode=1)
        context = _ctx(is_bluefin_image=True, has_brew=None)
        scenario = _Scenario(["requires_brew"])

        m.before_scenario(context, scenario)

        assert scenario.skip_message == "Homebrew not present on this image"
        assert context.has_brew is False

    def test_allows_requires_brew_when_brew_is_present(self):
        m = _import_common_environment(run_ssh_returncode=0)
        context = _ctx(is_bluefin_image=True, has_brew=None)
        scenario = _Scenario(["requires_brew"])

        m.before_scenario(context, scenario)

        assert scenario.skip_message is None
        assert context.has_brew is True


# ---------------------------------------------------------------------------
# _is_dakota_image / @dakota_only gating
# ---------------------------------------------------------------------------

class TestIsDakotaImage:
    @pytest.mark.parametrize(
        "image",
        [
            "ghcr.io/projectbluefin/dakota:testing",
            "ghcr.io/projectbluefin/dakota",
            "DAKOTA:latest",
            "ghcr.io/projectbluefin/dakota@sha256:abc123",
        ],
    )
    def test_matches_dakota_images(self, image):
        m = _import_common_environment()
        assert m._is_dakota_image(image) is True

    @pytest.mark.parametrize(
        "image",
        [
            "ghcr.io/projectbluefin/bluefin:testing",
            "ghcr.io/projectbluefin/bluefin-lts:latest",
            "ghcr.io/ublue-os/bazzite:stable",
            "",
        ],
    )
    def test_rejects_non_dakota_images(self, image):
        m = _import_common_environment()
        assert m._is_dakota_image(image) is False

    def test_org_name_alone_does_not_match(self):
        """Only the image name is inspected, so a dakota-named org cannot match."""
        m = _import_common_environment()
        assert m._is_dakota_image("ghcr.io/dakota/bluefin:testing") is False


@pytest.mark.parametrize(
    ("image", "runs"),
    [
        ("ghcr.io/projectbluefin/dakota-gaming:testing", True),
        ("dakota-nvidia-gaming@sha256:abc", True),
        ("dakota:gaming", False),
        ("dakota-nvidia:testing", False),
        ("utah-gaming:testing", False),
        ("", False),
    ],
)
def test_dakota_gaming_gate(image, runs):
    m = _import_common_environment()
    context = _ctx(image_under_test=image, is_container_target=False)
    scenario = _Scenario(["dakota_gaming", "vm_only"])

    m.before_scenario(context, scenario)

    assert (scenario.skip_message is None) == runs


class TestCommonEnvironmentDakotaOnly:
    def test_skips_dakota_only_on_non_dakota_image(self):
        m = _import_common_environment()
        context = _ctx(is_bluefin_image=True, is_dakota_image=False)
        scenario = _Scenario(["dakota_only"])

        m.before_scenario(context, scenario)

        assert "Skipping @dakota_only scenario" in scenario.skip_message

    def test_allows_dakota_only_on_dakota_image(self):
        m = _import_common_environment()
        context = _ctx(is_bluefin_image=True, is_dakota_image=True, has_brew=True)
        scenario = _Scenario(["dakota_only"])

        m.before_scenario(context, scenario)

        assert scenario.skip_message is None


class TestSkipCommonComposed:
    """Common's composed candidate image replaces the distro's uupd files (#1404).

    Common's PR and post-merge E2E publish ``dakota-common:e2e-*`` with
    Common's ``system_files`` copied over ``dakota:testing``. Its uupd timer
    fires four times a day and its config has no ``checks`` key, so the two
    scenarios that read the distro's files must skip there and keep running on
    ``dakota:testing`` and ``utah:testing``.
    """

    @staticmethod
    def _context(monkeypatch, image):
        m = _import_common_environment()
        monkeypatch.delenv("IMAGE", raising=False)
        monkeypatch.setenv("BASE_IMAGE", image)
        context = _ctx()
        context.config.userdata = {}
        m.before_all(context)
        return m, context

    @pytest.mark.parametrize(
        ("image", "expected_skip"),
        [
            ("ghcr.io/projectbluefin/dakota-common:e2e-pr-1745-abc123", True),
            ("ghcr.io/projectbluefin/dakota-e2e:e2e-main-5a3a2e2", True),
            ("ghcr.io/projectbluefin/dakota:testing", False),
            ("ghcr.io/projectbluefin/utah@sha256:abc123", False),
        ],
    )
    def test_shipped_uupd_checks_skip_only_on_the_composed_image(
        self, monkeypatch, image, expected_skip
    ):
        m, context = self._context(monkeypatch, image)
        scenario = _Scenario(["common", "bluefin", "skip_common_composed"])

        m.before_scenario(context, scenario)

        assert (scenario.skip_message is not None) is expected_skip, scenario.skip_message

    def test_untagged_uupd_check_still_runs_on_the_composed_image(self, monkeypatch):
        """Only the two timer/config scenarios opt out; the service check stays."""
        m, context = self._context(
            monkeypatch, "ghcr.io/projectbluefin/dakota-common:e2e-pr-1745-abc123"
        )
        scenario = _Scenario(["common", "bluefin"])

        m.before_scenario(context, scenario)

        assert scenario.skip_message is None


class TestCommonEnvironmentBluefinScenarios:
    def test_skips_bluefin_classic_scenario_on_dakota_image(self):
        m = _import_common_environment()
        context = _ctx(is_bluefin_image=False, is_dakota_image=True, has_brew=True)
        scenario = _Scenario(["bluefin", "bluefin_classic"])

        m.before_scenario(context, scenario)

        assert "Skipping @bluefin_classic scenario" in scenario.skip_message

    def test_allows_common_bluefin_scenario_on_dakota_image(self):
        m = _import_common_environment()
        context = _ctx(is_bluefin_image=False, is_dakota_image=True, has_brew=True)
        scenario = _Scenario(["bluefin"])

        m.before_scenario(context, scenario)

        assert scenario.skip_message is None

    def test_skips_bluefin_scenario_on_non_bluefin_non_dakota_image(self):
        m = _import_common_environment()
        context = _ctx(is_bluefin_image=False, is_dakota_image=False)
        scenario = _Scenario(["bluefin"])

        m.before_scenario(context, scenario)

        assert "Skipping @bluefin scenario" in scenario.skip_message


class TestCommonEnvironmentRequiresRpmOstree:
    def test_skips_when_rpm_ostree_is_absent(self):
        m = _import_common_environment(run_ssh_returncode=1)
        context = _ctx(is_bluefin_image=True, is_dakota_image=True, has_brew=True, has_rpm_ostree=None)
        scenario = _Scenario(["requires_rpm_ostree"])

        m.before_scenario(context, scenario)

        assert scenario.skip_message == "rpm-ostree not present on this image (no rpm-ostree by design)"
        assert context.has_rpm_ostree is False

    def test_runs_when_rpm_ostree_is_present(self):
        m = _import_common_environment(run_ssh_returncode=0)
        context = _ctx(is_bluefin_image=True, is_dakota_image=True, has_brew=True, has_rpm_ostree=None)
        scenario = _Scenario(["requires_rpm_ostree"])

        m.before_scenario(context, scenario)

        assert scenario.skip_message is None
        assert context.has_rpm_ostree is True

    def test_skips_on_utah_when_rpm_ostree_is_absent(self):
        # Utah updates with bootc and ships no rpm-ostree (utah#1329).
        m = _import_common_environment(run_ssh_returncode=1)
        context = _ctx(
            is_bluefin_image=True, is_dakota_image=False, is_utah_image=True,
            has_brew=True, has_rpm_ostree=None,
        )
        scenario = _Scenario(["requires_rpm_ostree"])

        m.before_scenario(context, scenario)

        assert scenario.skip_message == "rpm-ostree not present on this image (no rpm-ostree by design)"

    def test_non_dakota_image_never_skips_even_when_probe_fails(self):
        # A Fedora-based image with no rpm-ostree is broken; the integrity
        # check must run and fail rather than be skipped.
        m = _import_common_environment(run_ssh_returncode=1)
        calls = []
        m.run_ssh = lambda context, cmd, **kw: (calls.append(cmd), ("", 1))[1]
        context = _ctx(
            is_bluefin_image=True, is_dakota_image=False, is_utah_image=False,
            has_brew=True, has_rpm_ostree=None,
        )
        scenario = _Scenario(["requires_rpm_ostree"])

        m.before_scenario(context, scenario)

        assert scenario.skip_message is None
        assert not any("rpm-ostree" in c for c in calls)

    def test_untagged_scenarios_do_not_probe(self):
        m = _import_common_environment(run_ssh_returncode=1)
        calls = []
        m.run_ssh = lambda context, cmd, **kw: (calls.append(cmd), ("", 1))[1]
        context = _ctx(is_bluefin_image=True, has_brew=True, has_rpm_ostree=None)

        m.before_scenario(context, _Scenario(["bluefin"]))

        assert calls == []


class TestCommonEnvironmentRequiresToggleAction:
    def test_skips_when_recipe_lacks_action_value(self):
        m = _import_common_environment(run_ssh_returncode=1)
        context = _ctx(is_bluefin_image=True, has_brew=True, has_toggle_action=None)
        scenario = _Scenario(["requires_toggle_action"])

        m.before_scenario(context, scenario)

        assert scenario.skip_message == "ujust toggle-updates ACTION support not present on this image"
        assert context.has_toggle_action is False

    def test_allows_when_recipe_has_action_value(self):
        m = _import_common_environment(run_ssh_returncode=0)
        context = _ctx(is_bluefin_image=True, has_brew=True, has_toggle_action=None)
        scenario = _Scenario(["requires_toggle_action"])

        m.before_scenario(context, scenario)

        assert scenario.skip_message is None
        assert context.has_toggle_action is True

    def test_probes_recipe_definition_directly(self):
        m = _import_common_environment(run_ssh_returncode=0)
        calls = []
        m.run_ssh = lambda context, cmd, **kw: (calls.append(cmd), ("", 0))[1]
        context = _ctx(has_toggle_action=None)

        result = m._has_toggle_action(context)

        assert result is True
        assert calls == ["ujust --show toggle-updates 2>/dev/null | grep -q 'ACTION_VALUE'"]


class TestCommonEnvironmentRequiresCustomCommandList:
    @staticmethod
    def _stub_run_ssh(m, stdout, returncode, calls=None):
        def _run_ssh(context, cmd, **kwargs):
            if calls is not None:
                calls.append(cmd)
            return stdout, returncode

        m.run_ssh = _run_ssh

    def test_skips_on_ublue_os_image_when_extension_is_absent(self):
        """Classic (ghcr.io/ublue-os) predates the contract: the probe decides."""
        m = _import_common_environment()
        self._stub_run_ssh(m, "['logomenu@aryan_k']", 0)
        context = _ctx(
            is_bluefin_image=True, is_projectbluefin_image=False,
            has_brew=True, has_toggle_action=True, has_custom_command_list=None,
        )
        scenario = _Scenario(["requires_custom_command_list"])

        m.before_scenario(context, scenario)

        assert scenario.skip_message == "custom-command-list extension not enabled on this image"
        assert context.has_custom_command_list is False

    def test_does_not_skip_on_projectbluefin_image_when_extension_is_absent(self):
        """projectbluefin owns the contract: no probe, no skip, a regression fails loudly."""
        m = _import_common_environment()
        calls = []
        self._stub_run_ssh(m, "['logomenu@aryan_k']", 0, calls)
        context = _ctx(
            is_bluefin_image=True, is_projectbluefin_image=True,
            has_brew=True, has_toggle_action=True, has_custom_command_list=None,
        )
        scenario = _Scenario(["requires_custom_command_list"])

        m.before_scenario(context, scenario)

        assert scenario.skip_message is None
        assert calls == []
        assert context.has_custom_command_list is None

    def test_allows_when_image_enables_custom_command_list(self):
        m = _import_common_environment()
        self._stub_run_ssh(m, "['custom-command-list@storageb.github.com']", 0)
        context = _ctx(
            is_bluefin_image=True, is_projectbluefin_image=False,
            has_brew=True, has_toggle_action=True, has_custom_command_list=None,
        )
        scenario = _Scenario(["requires_custom_command_list"])

        m.before_scenario(context, scenario)

        assert scenario.skip_message is None
        assert context.has_custom_command_list is True

    def test_does_not_skip_when_gsettings_fails(self):
        """A broken gsettings is a defect, not a product gap: run the scenarios."""
        m = _import_common_environment()
        self._stub_run_ssh(m, "No such schema 'org.gnome.shell'", 1)
        context = _ctx(
            is_bluefin_image=True, is_projectbluefin_image=False,
            has_brew=True, has_toggle_action=True, has_custom_command_list=None,
        )
        scenario = _Scenario(["requires_custom_command_list"])

        m.before_scenario(context, scenario)

        assert scenario.skip_message is None
        assert context.has_custom_command_list is True

    def test_probes_enabled_extensions_without_shell_pipeline(self):
        m = _import_common_environment()
        calls = []
        self._stub_run_ssh(m, "['custom-command-list@storageb.github.com']", 0, calls)
        context = _ctx(has_custom_command_list=None)

        result = m._has_custom_command_list(context)

        assert result is True
        assert calls == ["gsettings get org.gnome.shell enabled-extensions"]


class TestIsProjectbluefinImage:
    @pytest.mark.parametrize(
        "image",
        [
            "ghcr.io/projectbluefin/bluefin:stable",
            "ghcr.io/projectbluefin/bluefin-lts@sha256:abc123",
            "ghcr.io/PROJECTBLUEFIN/dakota:testing",
            "projectbluefin/bluefin",
        ],
    )
    def test_matches_projectbluefin_org(self, image):
        m = _import_common_environment()
        assert m._is_projectbluefin_image(image) is True

    @pytest.mark.parametrize(
        "image",
        [
            "ghcr.io/ublue-os/bluefin:stable",
            "ghcr.io/ublue-os/bluefin@sha256:abc123",
            "ghcr.io/projectbluefin-fork/bluefin:stable",
            "bluefin:stable",
            "",
        ],
    )
    def test_rejects_other_orgs_and_unknown_refs(self, image):
        m = _import_common_environment()
        assert m._is_projectbluefin_image(image) is False

    @pytest.mark.parametrize(
        ("image", "expected"),
        [
            ("ghcr.io/projectbluefin/bluefin-lts@sha256:abc123", True),
            ("ghcr.io/ublue-os/bluefin:stable", False),
            (None, False),
        ],
    )
    def test_before_all_reads_the_image_ref_from_env(self, monkeypatch, image, expected):
        """An unknown image ref (no IMAGE, no userdata) is not projectbluefin."""
        m = _import_common_environment()
        monkeypatch.delenv("BASE_IMAGE", raising=False)
        if image is None:
            monkeypatch.delenv("IMAGE", raising=False)
        else:
            monkeypatch.setenv("IMAGE", image)
        context = _ctx()
        context.config.userdata = {}

        m.before_all(context)

        assert context.is_projectbluefin_image is expected


class TestBeforeAllPrefersBaseImage:
    """before_all reads BASE_IMAGE before IMAGE (#907).

    On composed runs IMAGE is ghcr.io/<owner>/testsuite-e2e:run-<id>, which
    carries neither the family nor the org of the image under test.
    """

    COMPOSED = "ghcr.io/projectbluefin/testsuite-e2e:run-123"

    @staticmethod
    def _run(monkeypatch, base_image=None, image=None, userdata=None):
        m = _import_common_environment()
        for name, value in (("BASE_IMAGE", base_image), ("IMAGE", image)):
            if value is None:
                monkeypatch.delenv(name, raising=False)
            else:
                monkeypatch.setenv(name, value)
        context = _ctx()
        context.config.userdata = userdata or {}
        m.before_all(context)
        return context

    def test_base_image_wins_over_image(self, monkeypatch):
        context = self._run(
            monkeypatch,
            base_image="ghcr.io/ublue-os/bluefin:stable",
            image="ghcr.io/projectbluefin/bluefin:stable",
        )

        assert context.is_projectbluefin_image is False
        assert context.is_bluefin_image is True

    @pytest.mark.parametrize("base_image", [None, ""])
    def test_image_is_used_when_base_image_is_unset_or_empty(self, monkeypatch, base_image):
        context = self._run(
            monkeypatch,
            base_image=base_image,
            image="ghcr.io/projectbluefin/dakota:testing",
        )

        assert context.is_projectbluefin_image is True
        assert context.is_dakota_image is True
        assert context.is_bluefin_image is False

    def test_userdata_image_is_the_fallback(self, monkeypatch):
        context = self._run(
            monkeypatch,
            userdata={"image": "ghcr.io/projectbluefin/bluefin:stable"},
        )

        assert context.is_projectbluefin_image is True
        assert context.is_bluefin_image is True

    def test_composed_run_detects_family_and_org_from_base_image(self, monkeypatch):
        context = self._run(
            monkeypatch,
            base_image="ghcr.io/projectbluefin/bluefin-lts@sha256:abc123",
            image=self.COMPOSED,
        )

        assert context.is_projectbluefin_image is True
        assert context.is_bluefin_image is True
        assert context.is_dakota_image is False

    def test_composed_run_under_projectbluefin_owner_does_not_gate_a_classic_base(
        self, monkeypatch
    ):
        """The composed ref's owner must not stand in for the base image's org."""
        context = self._run(
            monkeypatch,
            base_image="ghcr.io/ublue-os/bluefin:stable",
            image=self.COMPOSED,
        )

        assert context.is_projectbluefin_image is False
        assert context.is_bluefin_image is True

    def test_composed_ref_alone_has_no_family(self, monkeypatch):
        """Without BASE_IMAGE the composed ref is what #907 describes: no family, no org."""
        context = self._run(monkeypatch, image=self.COMPOSED)

        assert context.is_bluefin_image is False
        assert context.is_dakota_image is False

    @pytest.mark.parametrize(
        "base_image",
        [
            "ghcr.io/projectbluefin/utah@sha256:abc123",
            "ghcr.io/projectbluefin/common:e2e-pr-42-abc",
        ],
    )
    def test_common_layer_consumers_run_bluefin_scenarios(self, monkeypatch, base_image):
        """Utah and common PR e2e ship common's bluefin tree; skipping them was a false green (#1073)."""
        context = self._run(monkeypatch, base_image=base_image, image=self.COMPOSED)

        assert context.is_bluefin_image is True
        assert context.is_dakota_image is False


class TestCommonEnvironmentBootcUnifiedStorage:
    def test_restarts_service_when_result_is_not_success(self):
        m = _import_common_environment(run_ssh_returncode=0)
        calls = []

        def _fake_run_ssh(context, cmd, **kw):
            calls.append(cmd)
            if "Result --value" in cmd:
                return "signal\n", 0
            return "", 0

        m.run_ssh = _fake_run_ssh
        context = _ctx(is_bluefin_image=True, has_brew=True)
        scenario = _Scenario([], name="bootc unified storage service completed successfully")

        m.before_scenario(context, scenario)

        assert any("restart bootc-unified-storage.service" in c for c in calls)

    def test_does_not_restart_when_result_is_already_success(self):
        m = _import_common_environment(run_ssh_returncode=0)
        calls = []

        def _fake_run_ssh(context, cmd, **kw):
            calls.append(cmd)
            if "Result --value" in cmd:
                return "success\n", 0
            return "", 0

        m.run_ssh = _fake_run_ssh
        context = _ctx(is_bluefin_image=True, has_brew=True)
        scenario = _Scenario([], name="bootc unified storage service completed successfully")

        m.before_scenario(context, scenario)

        assert not any("restart bootc-unified-storage.service" in c for c in calls)


# ---------------------------------------------------------------------------
# Dakota ujust chooser / report mocks
# ---------------------------------------------------------------------------

def _captured_script(step_callable, *args):
    """Run a step with run_ssh stubbed and return the shell script it sent."""
    m = _import_common_steps()
    captured = {}

    def fake_run_ssh(context, command, **kwargs):
        captured["command"] = command
        return ("", 0)

    m.run_ssh = fake_run_ssh
    step_callable(m)(_ctx(), *args)
    return captured["command"]


def _extract_heredoc(script, marker):
    """Return the body of a ``<<'MARKER'`` heredoc embedded in a script."""
    start = script.index(f"<<'{marker}'\n") + len(f"<<'{marker}'\n")
    end = script.index(f"\n{marker}\n", start)
    return script[start:end]


class TestUjustChooseMockedFzf:
    def test_records_and_reports_fzf_invocation(self):
        script = _captured_script(
            lambda m: m.ujust_choose_mocked_fzf, "logs-this-boot"
        )
        assert "touch /tmp/fake-fzf-bin/invoked" in script
        assert "echo FZF_INVOKED=1" in script
        assert "echo FZF_INVOKED=0" in script

    def test_propagates_ujust_return_code(self):
        script = _captured_script(
            lambda m: m.ujust_choose_mocked_fzf, "logs-this-boot"
        )
        assert "ujust --choose || rc=$?" in script
        assert script.rstrip().endswith("exit $rc")

    def test_clears_stale_invocation_marker_first(self):
        script = _captured_script(
            lambda m: m.ujust_choose_mocked_fzf, "logs-this-boot"
        )
        assert script.index("rm -f /tmp/fake-fzf-bin/invoked") < script.index(
            "ujust --choose"
        )

    def test_quotes_the_recipe_name(self):
        script = _captured_script(lambda m: m.ujust_choose_mocked_fzf, "a b; rm -rf /")
        assert "'a b; rm -rf /'" in script


class TestUjustReportMocks:
    def _script(self):
        return _captured_script(lambda m: m.ujust_report_safe_mocks)

    def test_gum_choose_drives_the_real_prompts(self):
        script = self._script()
        assert 'echo "Skip"' not in script
        assert '"Update / boot"' in script
        assert '"Bug report"' in script
        assert '"No queue preference"' in script

    def test_reports_gist_and_issue_markers(self):
        script = self._script()
        assert "MOCK_GH_GIST_OK=1" in script
        assert "MOCK_GH_ISSUE_OK=1" in script

    def test_gh_is_only_ever_the_mock_on_path(self):
        """No real GitHub call can escape: gh is shadowed before ujust runs."""
        script = self._script()
        assert script.index('export PATH="$mock_dir:$PATH"') < script.index(
            "ujust report"
        )

    @pytest.mark.parametrize(
        "argv,expected_rc",
        [
            (["auth", "status"], 0),
            (["gist", "create", "--public", "--desc", "d", "FILE"], 0),
            (["gist", "list"], 1),
            (["gist", "create", "--public", "--desc", "d"], 1),
            (["gist", "create", "--public", "FILE"], 1),
            (["gist", "create", "--public", "--desc", "d", "missing.txt"], 1),
            (["issue", "create", "--title", "t"], 0),
            (["issue", "list"], 1),
            (["pr", "create"], 1),
        ],
    )
    def test_gh_mock_validates_the_invocation(self, tmp_path, argv, expected_rc):
        import subprocess  # noqa: PLC0415

        gh = tmp_path / "gh"
        gh.write_text(_extract_heredoc(self._script(), "GH_EOF"))
        gh.chmod(0o755)
        payload = tmp_path / "payload.md"
        payload.write_text("body\n")
        argv = [str(payload) if a == "FILE" else a for a in argv]

        result = subprocess.run(
            [str(gh), *argv],
            cwd=tmp_path,
            env={"MOCK_GH_LOG": str(tmp_path / "gh.log"), "PATH": "/usr/bin:/bin"},
            capture_output=True,
            text=True,
        )
        assert result.returncode == expected_rc, result.stderr

    def test_gh_mock_logs_a_successful_gist_upload(self, tmp_path):
        import subprocess  # noqa: PLC0415

        gh = tmp_path / "gh"
        gh.write_text(_extract_heredoc(self._script(), "GH_EOF"))
        gh.chmod(0o755)
        payload = tmp_path / "payload.md"
        payload.write_text("body\n")
        log = tmp_path / "gh.log"

        result = subprocess.run(
            [str(gh), "gist", "create", "--public", "--desc", "d", str(payload)],
            cwd=tmp_path,
            env={"MOCK_GH_LOG": str(log), "PATH": "/usr/bin:/bin"},
            capture_output=True,
            text=True,
        )

        assert result.returncode == 0
        assert "gist.github.com" in result.stdout
        assert "MOCK_GH_GIST_OK=1" in log.read_text()


# ---------------------------------------------------------------------------
# Bluefin GSettings wallpaper check (common_gsettings_defaults.feature)
# ---------------------------------------------------------------------------


def _wallpaper_ssh_command() -> str:
    """Extract the Run SSH command string for the wallpaper scenario."""
    import re  # noqa: PLC0415
    from pathlib import Path  # noqa: PLC0415

    feature = (
        Path(__file__).resolve().parents[1]
        / "common"
        / "features"
        / "common_gsettings_defaults.feature"
    )
    lines = feature.read_text().splitlines()
    for idx, line in enumerate(lines):
        if "Scenario: The wallpaper is a Bluefin monthly wallpaper that exists on disk" in line:
            for step_line in lines[idx + 1:]:
                match = re.match(r'^\s*\*\s+Run SSH command:\s+"(.*)"$', step_line)
                if match:
                    return match.group(1)
            break
    raise AssertionError("Wallpaper scenario SSH command not found")


def _run_wallpaper_check(tmp_path, *, image_id: str, picture_uri: str):
    """Run the feature file's wallpaper shell command against a tmp_path root."""
    import subprocess  # noqa: PLC0415

    root = str(tmp_path.resolve())
    etc_dir = tmp_path / "etc"
    etc_dir.mkdir(parents=True, exist_ok=True)
    (etc_dir / "os-release").write_text(f"IMAGE_ID={image_id}\n")

    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(parents=True, exist_ok=True)
    fake_gsettings = bin_dir / "gsettings"
    fake_gsettings.write_text(f"#!/bin/sh\nprintf \"%s\\n\" \"'{picture_uri}'\"\n")
    fake_gsettings.chmod(0o755)

    cmd = _wallpaper_ssh_command()
    # Relocate the three absolute system paths into tmp_path so the exact shell
    # command from the feature file runs without root privileges.
    for prefix in (
        "/etc/os-release",
        "/usr/share/backgrounds/bluefin",
        "/var/lib/bluefin/backgrounds",
    ):
        cmd = cmd.replace(prefix, f"{root}{prefix}")

    return subprocess.run(
        ["bash", "-c", cmd],
        env={"PATH": f"{bin_dir}:/usr/bin:/bin"},
        capture_output=True,
        text=True,
    )


class TestCommonGsettingsWallpaper:
    def test_command_has_no_escaped_double_quotes(self):
        assert '\\"' not in _wallpaper_ssh_command()

    @pytest.mark.parametrize("image_id,month", [("dakota", "12"), ("dakota-dx", "06")])
    def test_accepts_dakota_monthly_symlink_to_existing_xml(self, tmp_path, image_id, month):
        root = str(tmp_path.resolve())
        xml = tmp_path / "usr/share/backgrounds/bluefin" / f"{month}-bluefin.xml"
        xml.parent.mkdir(parents=True)
        xml.write_text("<background/>\n")

        link = tmp_path / "var/lib/bluefin/backgrounds/current-bluefin.xml"
        link.parent.mkdir(parents=True)
        link.symlink_to(xml)

        result = _run_wallpaper_check(
            tmp_path,
            image_id=image_id,
            picture_uri=f"file://{root}/var/lib/bluefin/backgrounds/current-bluefin.xml",
        )
        assert result.returncode == 0, result.stdout + result.stderr

    def test_accepts_utah_direct_monthly_xml(self, tmp_path):
        root = str(tmp_path.resolve())
        xml = tmp_path / "usr/share/backgrounds/bluefin/06-bluefin.xml"
        xml.parent.mkdir(parents=True)
        xml.write_text("<background/>\n")

        result = _run_wallpaper_check(
            tmp_path,
            image_id="utah",
            picture_uri=f"file://{root}/usr/share/backgrounds/bluefin/06-bluefin.xml",
        )
        assert result.returncode == 0, result.stdout + result.stderr

    def test_rejects_missing_dakota_symlink(self, tmp_path):
        root = str(tmp_path.resolve())
        result = _run_wallpaper_check(
            tmp_path,
            image_id="dakota",
            picture_uri=f"file://{root}/var/lib/bluefin/backgrounds/current-bluefin.xml",
        )
        assert result.returncode != 0

    def test_rejects_dangling_dakota_symlink(self, tmp_path):
        root = str(tmp_path.resolve())
        link = tmp_path / "var/lib/bluefin/backgrounds/current-bluefin.xml"
        link.parent.mkdir(parents=True)
        link.symlink_to(tmp_path / "usr/share/backgrounds/bluefin/12-bluefin.xml")

        result = _run_wallpaper_check(
            tmp_path,
            image_id="dakota",
            picture_uri=f"file://{root}/var/lib/bluefin/backgrounds/current-bluefin.xml",
        )
        assert result.returncode != 0

    def test_rejects_empty_target_xml(self, tmp_path):
        root = str(tmp_path.resolve())
        xml = tmp_path / "usr/share/backgrounds/bluefin/12-bluefin.xml"
        xml.parent.mkdir(parents=True)
        xml.write_text("")

        link = tmp_path / "var/lib/bluefin/backgrounds/current-bluefin.xml"
        link.parent.mkdir(parents=True)
        link.symlink_to(xml)

        result = _run_wallpaper_check(
            tmp_path,
            image_id="dakota",
            picture_uri=f"file://{root}/var/lib/bluefin/backgrounds/current-bluefin.xml",
        )
        assert result.returncode != 0

    def test_rejects_symlink_pointing_outside_bluefin_wallpapers(self, tmp_path):
        root = str(tmp_path.resolve())
        other = tmp_path / "usr/share/backgrounds/gnome/adwaita-l.xml"
        other.parent.mkdir(parents=True)
        other.write_text("<background/>\n")

        link = tmp_path / "var/lib/bluefin/backgrounds/current-bluefin.xml"
        link.parent.mkdir(parents=True)
        link.symlink_to(other)

        result = _run_wallpaper_check(
            tmp_path,
            image_id="dakota",
            picture_uri=f"file://{root}/var/lib/bluefin/backgrounds/current-bluefin.xml",
        )
        assert result.returncode != 0

    def test_rejects_non_bluefin_wallpaper_uri(self, tmp_path):
        result = _run_wallpaper_check(
            tmp_path,
            image_id="dakota",
            picture_uri="file:///usr/share/backgrounds/gnome/adwaita-l.jxl",
        )
        assert result.returncode != 0

    def test_skips_other_images(self, tmp_path):
        result = _run_wallpaper_check(
            tmp_path,
            image_id="bluefin",
            picture_uri="file:///usr/share/backgrounds/gnome/adwaita-l.jxl",
        )
        assert result.returncode == 0

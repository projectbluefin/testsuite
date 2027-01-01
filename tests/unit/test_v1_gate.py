"""Unit tests for the post-merge v1 gate decision (scripts/v1_gate.py)."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from scripts.v1_gate import UNGATED_SUITES, decide
from scripts.vm_validation_plan import plan

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT_PATH = REPO_ROOT / "scripts" / "v1_gate.py"


def test_docs_only_range_moves_without_booting():
    d = decide(plan(["README.md", "docs/skills/index.json"]))
    assert d["action"] == "move"
    assert d["suites"] == ""


def test_suite_change_gates_on_that_suite():
    d = decide(plan(["tests/smoke/features/steps/apps.py"]))
    assert d["action"] == "gate"
    assert d["suites"] == "smoke"
    assert d["ungated"] == ""


def test_reusable_workflow_change_boots_gui_and_ssh_but_reports_lifecycle():
    d = decide(plan([".github/workflows/e2e.yml"]))
    assert d["action"] == "gate"
    assert d["suites"] == "common,smoke"
    assert d["ungated"] == "lifecycle"
    assert "not gated: lifecycle" in d["reason"]


def test_unknown_path_fails_closed_to_a_gate_not_a_move():
    d = decide(plan(["something/new.txt"]))
    assert d["action"] == "gate"
    assert set(d["suites"].split(",")) == {"smoke", "common"}


def test_lifecycle_only_change_moves_and_says_why():
    d = decide(plan(["tests/lifecycle/features/steps/steps.py"]))
    assert d["action"] == "move"
    assert d["ungated"] == "lifecycle"
    assert "#706" in d["reason"]


def test_composite_action_change_runs_the_canary_instead_of_holding():
    d = decide(plan([".github/actions/gnome-e2e/action.yml"]))
    assert d["action"] == "canary"
    assert d["canary"] == "true"
    assert d["suites"] == ""
    assert "canary" in d["reason"]


def test_composite_action_and_suite_change_boots_and_runs_the_canary():
    d = decide(
        plan([".github/actions/gnome-e2e/action.yml", "tests/smoke/features/x.feature"])
    )
    assert d["action"] == "gate"
    assert d["suites"] == "smoke"
    assert d["canary"] == "true"


def test_action_lane_script_the_canary_does_not_run_still_holds():
    # The action's assert_passed.py gate step skips the gnomeos-canary suite
    # (action.yml `if: ... inputs.suite != 'gnomeos-canary'`), so a canary pass
    # says nothing about it.
    for paths in (
        ["scripts/assert_passed.py"],
        [".github/actions/gnome-e2e/action.yml", "scripts/assert_passed.py"],
    ):
        d = decide(plan(paths))
        assert d["action"] == "hold"
        assert d["canary"] == "false"
        assert "gnome-e2e-action" in d["reason"]


def test_extension_validation_is_covered_by_the_canary():
    # action.yml runs scripts/extension_validation.py for the canary suite too.
    d = decide(plan(["scripts/extension_validation.py"]))
    assert d["action"] == "canary"
    assert d["canary"] == "true"


def test_scripts_the_canary_runs_are_covered_by_the_canary():
    # action.yml runs guest_preflight.py for the extensions and canary suites,
    # and gnomeos_canary_behave.py for the canary suite.
    for path in ("scripts/guest_preflight.py", "scripts/gnomeos_canary_behave.py"):
        d = decide(plan([path]))
        assert d["action"] == "canary", path
        assert d["canary"] == "true", path
        assert d["suites"] == "", path


def test_isolated_session_scripts_run_extension_validation():
    # Only the isolated session runs these. suite=extensions forces it; the
    # gate's canary run is not isolated.
    for path in ("scripts/guest_accounts.py", "scripts/guest_session_isolation.py"):
        d = decide(plan([path]), extension_gaps=())
        assert d["action"] == "canary", path
        assert d["extensions"] == "true", path
        assert d["canary"] == "false", path
        assert d["suites"] == "", path


def test_changed_steps_the_canary_skips_keep_the_hold():
    d = decide(
        plan([".github/actions/gnome-e2e/action.yml"]),
        canary_gaps=("Mandatory-coverage gate",),
    )
    assert d["action"] == "hold"
    assert d["canary"] == "false"
    assert "Mandatory-coverage gate" in d["reason"]


def test_leading_dot_slash_paths_are_still_covered():
    d = decide(plan(["./.github/actions/gnome-e2e/action.yml"]))
    assert d["canary"] == "true"


def test_cli_reads_canary_gaps_from_the_environment():
    plan_json = json.dumps(plan([".github/actions/gnome-e2e/action.yml"]))
    result = subprocess.run(
        [sys.executable, str(REPO_ROOT / "scripts/v1_gate.py")],
        input=plan_json,
        capture_output=True,
        text=True,
        check=True,
        env={"V1_GATE_CANARY_GAPS": "Mandatory-coverage gate\nOther step", "PATH": "/usr/bin:/bin"},
    )
    assert "action=hold" in result.stdout.splitlines()
    assert "Other step" in result.stdout


def test_no_canary_without_an_action_change():
    for paths in (["README.md"], ["tests/common/features/steps/ssh.py"]):
        assert decide(plan(paths))["canary"] == "false"


def test_suite_without_hosted_lane_holds_v1():
    d = decide(plan(["tests/flatcar/features/boot.feature"]))
    assert d["action"] == "hold"
    assert "flatcar" in d["reason"]


def test_only_lifecycle_is_ungated():
    assert UNGATED_SUITES == frozenset({"lifecycle"})


def test_gate_script_itself_never_reaches_a_vm():
    assert decide(plan(["scripts/v1_gate.py"]))["action"] == "move"


def test_cli_prints_github_output_lines():
    stdin = json.dumps(plan(["tests/common/features/steps/ssh.py"]))
    out = subprocess.run(
        [sys.executable, str(SCRIPT_PATH)],
        input=stdin,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.splitlines()
    assert out[0] == "action=gate"
    assert "suites=common" in out
    assert "canary=false" in out
    assert all("=" in line for line in out)


# ---------------------------------------------------------------------------
# Extension-staging changes run extension-validation.yml (#1218)
# ---------------------------------------------------------------------------

EXTENSION_PATHS = [
    "scripts/stage_extension.py",
    "scripts/stage_price_fixtures.py",
    "tests/shared/price_fixtures.py",
    "tests/shared/price_fixture_server.py",
    "scripts/build_extension_artifact.py",
    ".github/workflows/extension-validation.yml",
    "tests/extensions/features/steps/lifecycle_steps.py",
    "tests/shared/gnome_extensions_artifacts.py",
]


def test_extension_staging_change_runs_extension_validation_not_a_hold():
    for path in EXTENSION_PATHS:
        d = decide(plan([path]), extension_gaps=())
        assert d["action"] == "canary", path
        assert d["extensions"] == "true", path
        assert d["canary"] == "false", path
        assert "extension validation" in d["reason"], path


def test_extension_and_action_change_run_both():
    d = decide(
        plan([".github/actions/gnome-e2e/action.yml", "scripts/stage_extension.py"]),
        extension_gaps=(),
    )
    assert d["action"] == "canary"
    assert d["canary"] == "true"
    assert d["extensions"] == "true"


def test_action_steps_only_the_extension_suite_runs_are_covered_by_it():
    # The canary skips an extensions-only step; an extension run executes it.
    d = decide(
        plan([".github/actions/gnome-e2e/action.yml"]),
        canary_gaps=("Stage the extension candidate",),
        extension_gaps=(),
    )
    assert d["action"] == "canary"
    assert d["canary"] == "true"
    assert d["extensions"] == "true"


def test_steps_neither_run_executes_still_hold():
    d = decide(
        plan([".github/actions/gnome-e2e/action.yml"]),
        canary_gaps=("Mandatory-coverage gate",),
        extension_gaps=("Mandatory-coverage gate",),
    )
    assert d["action"] == "hold"
    assert d["extensions"] == "false"
    assert "Mandatory-coverage gate" in d["reason"]


def test_hold_for_another_reason_lists_only_steps_no_run_executes():
    # assert_passed.py holds anyway; the reason must not also send the
    # maintainer to hand-check a step an extension run would execute.
    d = decide(
        plan([".github/actions/gnome-e2e/action.yml", "scripts/assert_passed.py"]),
        canary_gaps=("Stage the extension candidate", "Mandatory-coverage gate"),
        extension_gaps=("Mandatory-coverage gate",),
    )
    assert d["action"] == "hold"
    assert "Mandatory-coverage gate" in d["reason"]
    assert "Stage the extension candidate" not in d["reason"]


def test_without_extension_gaps_the_extension_run_covers_no_action_step():
    # An older caller that never computed --with-extensions keeps the hold.
    d = decide(
        plan([".github/actions/gnome-e2e/action.yml"]),
        canary_gaps=("Stage the extension candidate",),
    )
    assert d["action"] == "hold"


def test_no_extension_run_without_an_extension_change():
    d = decide(plan([".github/actions/gnome-e2e/action.yml"]), extension_gaps=())
    assert d["extensions"] == "false"
    d = decide(plan(["tests/smoke/features/x.feature"]), extension_gaps=())
    assert d["extensions"] == "false"
    assert d["canary"] == "false"


def test_extension_change_with_a_suite_change_gates_and_validates():
    d = decide(plan(["scripts/stage_extension.py", "tests/smoke/features/x.feature"]), extension_gaps=())
    assert d["action"] == "gate"
    assert d["suites"] == "smoke"
    assert d["extensions"] == "true"


def test_cli_reads_extension_gaps_from_the_environment():
    plan_json = json.dumps(plan([".github/actions/gnome-e2e/action.yml"]))
    result = subprocess.run(
        [sys.executable, str(REPO_ROOT / "scripts/v1_gate.py")],
        input=plan_json,
        capture_output=True,
        text=True,
        check=True,
        env={
            "V1_GATE_CANARY_GAPS": "Stage the extension candidate",
            "V1_GATE_EXTENSION_GAPS": "",
            "PATH": "/usr/bin:/bin",
        },
    )
    lines = result.stdout.splitlines()
    assert "action=canary" in lines
    assert "extensions=true" in lines


def test_chairlift_only_change_moves_v1_and_names_the_advisory_suite():
    for pr in (False, True):
        d = decide(plan(["tests/chairlift/features/steps/steps.py",
                         ".github/workflows/chairlift-scheduled.yml"], pr=pr))
        assert d["action"] == "move"
        assert d["suites"] == ""
        assert d["canary"] == "false"
        assert d["reason"].startswith("no changed path needs a gate VM; advisory, not booted: chairlift (gates nothing")


def test_chairlift_with_a_hosted_suite_gates_only_the_hosted_suite():
    d = decide(plan(["tests/chairlift/features/chairlift.feature", "tests/smoke/features/x.feature"]))
    assert d["action"] == "gate"
    assert d["suites"] == "smoke"
    assert d["reason"].startswith("boot smoke before moving v1; advisory, not booted: chairlift")
    held = decide(plan(["tests/chairlift/features/chairlift.feature", "tests/flatcar/features/x.feature"]))
    assert held["action"] == "hold"
    assert "(flatcar)" in held["reason"] and "chairlift (gates nothing" in held["reason"]


def test_hardware_and_security_changes_do_not_hold_v1_and_are_reported():
    for pr in (False, True):
        hw = decide(plan(["tests/hardware/features/udev_rules.feature"], pr=pr))
        assert hw["action"] == "move"
        assert hw["suites"] == ""
        assert hw["canary"] == "false"
        assert hw["extensions"] == "false"
        assert hw["reason"].startswith(
            "no changed path needs a gate VM; advisory, not booted: hardware (gates nothing"
        )
        assert "#1811" in hw["reason"]

        sec = decide(plan(["tests/security/features/apparmor.feature"], pr=pr))
        assert sec["action"] == "move"
        assert sec["suites"] == ""
        assert sec["canary"] == "false"
        assert sec["extensions"] == "false"
        assert sec["reason"].startswith(
            "no changed path needs a gate VM; advisory, not booted: security (gates nothing"
        )
        assert "#1760" in sec["reason"]

        both = decide(
            plan(
                [
                    "tests/hardware/features/udev_rules.feature",
                    "tests/security/features/apparmor.feature",
                ],
                pr=pr,
            )
        )
        assert both["action"] == "move"
        assert both["suites"] == ""
        assert both["reason"].startswith(
            "no changed path needs a gate VM; advisory, not booted: hardware ("
        )
        assert "; security (" in both["reason"]


def test_hardware_and_security_alongside_other_suites_keep_other_gates_intact():
    gated = decide(
        plan(
            [
                "tests/hardware/features/udev_rules.feature",
                "tests/security/features/apparmor.feature",
                "tests/smoke/features/x.feature",
            ]
        )
    )
    assert gated["action"] == "gate"
    assert gated["suites"] == "smoke"
    assert gated["reason"].startswith(
        "boot smoke before moving v1; advisory, not booted: hardware ("
    )
    assert "; security (" in gated["reason"]

    held = decide(
        plan(
            [
                "tests/hardware/features/udev_rules.feature",
                "tests/security/features/apparmor.feature",
                "tests/flatcar/features/boot.feature",
            ]
        )
    )
    assert held["action"] == "hold"
    assert "(flatcar)" in held["reason"]
    assert "advisory, not booted: hardware (" in held["reason"]
    assert "; security (" in held["reason"]


def test_nvidia_changes_do_not_hold_v1_and_are_reported():
    for pr in (False, True):
        alone = decide(plan(["tests/nvidia/features/gpu.feature"], pr=pr))
        assert alone["action"] == "move"
        assert alone["suites"] == ""
        assert alone["canary"] == "false"
        assert alone["extensions"] == "false"
        assert alone["reason"].startswith(
            "no changed path needs a gate VM; advisory, not booted: nvidia (gates nothing"
        )
        assert "#1837" in alone["reason"]

        gated = decide(
            plan(["tests/nvidia/features/gpu.feature", "tests/smoke/features/x.feature"], pr=pr)
        )
        assert gated["action"] == "gate"
        assert gated["suites"] == "smoke"
        assert "; advisory, not booted: nvidia (" in gated["reason"]

        held = decide(
            plan(["tests/nvidia/features/gpu.feature", "tests/flatcar/features/boot.feature"], pr=pr)
        )
        assert held["action"] == "hold"
        assert "(flatcar)" in held["reason"]
        assert "advisory, not booted: nvidia (" in held["reason"]


def test_reason_is_unchanged_without_an_advisory_suite():
    assert decide(plan(["README.md"]))["reason"] == "no changed path reaches a VM"
    assert decide(plan(["tests/smoke/features/x.feature"]))["reason"] == "boot smoke before moving v1"

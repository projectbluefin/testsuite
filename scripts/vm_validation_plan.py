#!/usr/bin/env python3
"""Change-path policy: which candidate-VM suites must a PR boot before v1?

Maps the files a pull request changes to the minimal representative set of
e2e.yml suites that must run against a real candidate image before the change
is distributed to consumers through the managed ``v1`` tag (testsuite#1027).

The policy is fail-closed: a path no rule recognises requires the full
representative set (GUI, SSH and bootc-lifecycle lanes) rather than nothing.
Docs, unit tests and repo-local tooling that never reaches a VM need no boot.

This script only computes the plan. It does not dispatch VMs, set statuses or
change required checks; wiring it into CI is a maintainer decision (#1027).

Usage:
    git diff --name-only BASE...HEAD | python3 scripts/vm_validation_plan.py
    python3 scripts/vm_validation_plan.py tests/smoke/features/steps/x.py

Prints JSON: {"vm_required": bool, "suites": [...], "no_hosted_lane": [...],
"composite_action": [...], "reasons": {path: [suite, ...]}}, plus
"advisory": {suite: why} when the change touches an advisory suite.

``composite_action`` lists pseudo-lanes for code e2e.yml never executes: the
gnome-e2e composite action and the extension-validation gate it alone runs
(e2e.yml neither uses the action nor sparse-checks-out that script). Booting
e2e.yml suites cannot validate those changes, so they are reported separately
and must be exercised through a workflow that calls the action at the PR ref.

``advisory`` lists suites that gate nothing (``ADVISORY_SUITES``). A change to
one is reported with the reason, never booted by a gate and never a hold; the
suite runs elsewhere instead.
"""

from __future__ import annotations

import fnmatch
import json
import sys

# Representative lanes. GUI exercises GNOME/AT-SPI startup inside the VM,
# SSH exercises runner-side probes, LIFECYCLE exercises bootc reboots.
GUI = "smoke"
SSH = "common"
LIFECYCLE = "lifecycle"
FULL = (GUI, SSH, LIFECYCLE)
# Pseudo-lane: needs a run of the gnome-e2e composite action, not e2e.yml.
ACTION = "gnome-e2e-action"
ACTION_LANES = frozenset({ACTION})
CANARY = "gnomeos-canary"
PR_CANARY_PATHS = (
    ".github/workflows/gnomeos-canary.yml",
    "container/Containerfile.gnomeos-harness",
    "container/gnomeos-harness-identity.py",
    "scripts/build-gnomeos-harness.sh",
    "scripts/configure_gnomeos_canary_shell.py",
    "tests/shared/gnomeos_canary.py",
)


# Suites e2e.yml can boot on hosted runners (its `suites` input).
HOSTED_SUITES = frozenset(
    {
        "smoke",
        "developer",
        "dx",
        "software",
        "vanilla-gnome",
        "bazzite",
        "common",
        "lifecycle",
        "installer",
        "kde-smoke",
    }
)

# Advisory suites gate nothing (#1326). A change under tests/<suite>/** boots
# no gate lane and never holds v1: the plan drops the suite from every lane
# and reports it under "advisory" with the reason below, which says where the
# suite runs instead (or, for temporary entries, when it blocks again). Never
# list one in HOSTED_SUITES.
ADVISORY_SUITES: dict[str, str] = {
    "copilot": (
        "gates nothing; a third-party app, run only by hand from Manual Test "
        "Run with suites=copilot (#1834)"
    ),
    "chairlift": (
        "gates nothing; runs daily on dakota:testing and utah:testing in "
        ".github/workflows/chairlift-scheduled.yml, which files its own alert issue"
    ),
    # Temporary (#1833): remove from ADVISORY_SUITES and add to HOSTED_SUITES in
    # the same change so hardware blocks v1 again once #1811 gives the test
    # machine emulated audio, TPM and USB devices and the gate can run the suite
    # automatically.
    "hardware": (
        "gates nothing for now (#1833); today's test machine lacks audio, TPM "
        "and USB devices — blocks again once #1811 adds them and the gate can "
        "run the suite"
    ),
    # Temporary (#1837): remove from ADVISORY_SUITES and add to HOSTED_SUITES in
    # the same change so nvidia blocks v1 again once the gate can run the suite
    # on a machine with an NVIDIA graphics card.
    "nvidia": (
        "gates nothing for now (#1837); the gate has no machine with an NVIDIA "
        "graphics card; blocks again once the gate can run the suite on one"
    ),
    # Temporary (#1833): remove from ADVISORY_SUITES and add to HOSTED_SUITES in
    # the same change so security blocks v1 again once Dakota images with
    # AppArmor can be tested automatically (#1760, projectbluefin/dakota#2271).
    "security": (
        "gates nothing for now (#1833); most scenarios check AppArmor, which "
        "Dakota does not ship yet (projectbluefin/dakota#2271) — blocks again "
        "once Dakota images with AppArmor can be tested automatically (#1760)"
    ),
    "server_installer": (
        "gates nothing; boots projectbluefin/server's own installer through that "
        "repo's harness on a KVM host, never a bootc candidate (#975)"
    ),
}

# Ordered (glob, suites) rules; first match wins. An empty tuple means the
# path never executes inside a candidate VM.
RULES: tuple[tuple[str, tuple[str, ...]], ...] = (
    # Never reach a VM: documentation, unit tests, repo-local tooling.
    ("*.md", ()),
    ("docs/*", ()),
    ("dashboard/*", ()),
    ("argocd/*", ()),
    ("tests/unit/*", ()),
    ("LICENSE", ()),
    ("renovate.json", ()),
    ("Justfile", ()),
    ("plans/*", ()),
    (".github/workflows/pr-validate.yml", ()),
    (".github/zizmor.yml", ()),
    (".github/workflows/unit-tests.yml", ()),
    (".github/workflows/docs-validate.yml", ()),
    (".github/workflows/publish-to-pages.yml", ()),
    (".github/workflows/update-v1-tag.yml", ()),
    (".github/workflows/ci-alert.yml", ()),
    ("scripts/validate_docs.py", ()),
    ("scripts/generate_skill_index.py", ()),
    ("scripts/update_coverage_snapshot.py", ()),
    ("scripts/generate_badges.py", ()),
    ("scripts/v1_gate.py", ()),
    ("scripts/v1_gate_compare.py", ()),
    ("scripts/v1_gate_extension_compare.py", ()),
    ("scripts/v1_gate_pins.py", ()),
    ("scripts/v1_gate_preexisting.py", ()),
    ("scripts/v1_gate_canary_scope.py", ()),
    ("scripts/vm_validation_plan.py", ()),
    # Quarantine bookkeeping: PR validation and a scheduled issue job only.
    ("scripts/quarantine_citations.py", ()),
    ("scripts/quarantine_followup.py", ()),
    (".github/workflows/quarantine-followup.yml", ()),
    # Post-merge Refs validation (#1406): plans and reports on the runner and
    # calls e2e.yml unchanged, like update-v1-tag.yml.
    (".github/workflows/refs-validation.yml", ()),
    ("scripts/refs_validation.py", ()),
    # Shared helpers: route by the path that imports them.
    ("tests/shared/kde_*", ("kde-smoke",)),
    # The extensions suite refuses to run outside a disposable GNOME OS guest
    # (-D disposable_guest=true), so only the gnome-e2e action can boot it.
    ("tests/shared/extension_*", (ACTION,)),
    ("tests/shared/gnome_extensions_*", (ACTION,)),
    ("tests/shared/price_fixture*", (ACTION,)),
    ("tests/shared/ssh_*", (SSH, LIFECYCLE)),
    ("tests/shared/*", (GUI, SSH)),
    # Runner images and the composed e2e overlay.
    ("container/Containerfile.kde-runner", ("kde-smoke",)),
    ("container/requirements.kde-runner.txt", ("kde-smoke",)),
    ("container/*", (GUI, SSH)),
    (".github/workflows/build-kde-runner.yml", ("kde-smoke",)),
    (".github/workflows/build-runner.yml", (GUI, SSH)),
    # Distributed workflow and composite action.
    (".github/actions/gnome-e2e/*", (ACTION,)),
    (".github/workflows/e2e.yml", FULL),
    (".github/workflows/manual.yml", FULL),
    (".github/workflows/iso-*.yml", ("installer",)),
    # The advisory suite's own scheduled caller (see ADVISORY_SUITES).
    (".github/workflows/chairlift-scheduled.yml", ("chairlift",)),
    # Helper scripts e2e.yml sparse-checks-out and runs per suite.
    ("scripts/install-kde-webdriver.sh", ("kde-smoke",)),
    # Also run inside the gnome-e2e composite action (mandatory-coverage gate).
    ("scripts/assert_passed.py", ("kde-smoke", GUI, ACTION)),
    # Run only inside the gnome-e2e composite action, never by e2e.yml.
    ("scripts/extension_validation.py", (ACTION,)),
    # Candidate build and staging (#909): only the action's extensions branch
    # runs them, and only extension-validation.yml calls the action that way.
    ("scripts/build_extension_artifact.py", (ACTION,)),
    ("scripts/stage_extension.py", (ACTION,)),
    ("scripts/stage_price_fixtures.py", (ACTION,)),
    (".github/workflows/extension-validation.yml", (ACTION,)),
    # Run only inside the gnome-e2e composite action, never by e2e.yml: guest
    # preflight and the canary's behave wrapper, and the isolated session's
    # accounts and isolation check (#908).
    ("scripts/guest_preflight.py", (ACTION,)),
    ("scripts/gnomeos_canary_behave.py", (ACTION,)),
    ("scripts/guest_accounts.py", (ACTION,)),
    ("scripts/guest_session_isolation.py", (ACTION,)),
    ("scripts/*", (GUI, SSH)),
    ("flatpak-app-list.txt", (GUI, SSH)),
)


def suites_for_path(path: str) -> tuple[str, ...]:
    """Return the suites one changed path requires (fail-closed default)."""
    path = path.strip().removeprefix("./")
    parts = path.split("/")
    # tests/<suite>/** — suite READMEs fall through to the *.md rule first.
    if (
        len(parts) >= 3
        and parts[0] == "tests"
        and parts[1] not in ("shared", "unit")
        and not path.endswith(".md")
    ):
        # The extensions suite runs only in the gnome-e2e action's disposable
        # guest; e2e.yml cannot boot it.
        return (ACTION,) if parts[1] == "extensions" else (parts[1],)
    for pattern, suites in RULES:
        if fnmatch.fnmatchcase(path, pattern):
            return suites
    return FULL


def plan(paths: list[str], *, pr: bool = False) -> dict:
    """Combine per-path requirements into one minimal plan."""
    reasons: dict[str, list[str]] = {}
    required: set[str] = set()
    for raw in paths:
        path = raw.strip()
        if not path:
            continue
        normalized = path.removeprefix("./")
        if pr and normalized == ".github/workflows/pr-vm-check.yml":
            suites = [*FULL, CANARY]
        elif pr and normalized in PR_CANARY_PATHS:
            suites = [CANARY]
        else:
            suites = list(suites_for_path(path))
        reasons[path] = suites
        required.update(suites)
    # The canary's own files flag the canary directly. Action-lane paths stay
    # in composite_action so scripts/v1_gate.py applies the same coverage rule
    # on a PR as after merge (canary_covers, canary gaps).
    canary = pr and CANARY in required
    if pr:
        required.discard(CANARY)
    advisory = sorted(required & ADVISORY_SUITES.keys())
    required.difference_update(advisory)
    result = {
        "vm_required": bool(required),
        "suites": sorted(required & HOSTED_SUITES),
        "no_hosted_lane": sorted(required - HOSTED_SUITES - ACTION_LANES),
        "composite_action": sorted(required & ACTION_LANES),
        "reasons": reasons,
    }
    if pr:
        result["canary"] = canary
    if advisory:
        result["advisory"] = {suite: ADVISORY_SUITES[suite] for suite in advisory}
    return result


def main(argv: list[str]) -> int:
    pr = len(argv) > 1 and argv[1] == "--pr"
    args = argv[2:] if pr else argv[1:]
    paths = args if args else sys.stdin.read().splitlines()
    print(json.dumps(plan(paths, pr=pr), indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))

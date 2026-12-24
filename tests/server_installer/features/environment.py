"""Hooks for the native Bluefin Server installer suite.

Runs on a KVM host next to a ``projectbluefin/server`` checkout, not against a
booted VM: no SSH, qecore or AT-SPI. A missing input aborts the run, because a
skipped installer case must never look like a tested one.
"""

import json
import os
from pathlib import Path

from tests.server_installer import evidence
from tests.shared.quarantine import skip_quarantine
from tests.shared.results_dir import resolve_results_dir
from tests.shared.timing import record_end, record_start


def _directory(variable):
    value = os.environ.get(variable)
    if not value or not Path(value).is_dir():
        raise RuntimeError(f"set {variable} to an existing directory")
    return Path(value).resolve()


def before_all(context):
    context.server = _directory("SERVER_CHECKOUT")
    context.artifacts = _directory("SERVER_ARTIFACTS")
    context.case_timeout = int(os.environ.get("SERVER_INSTALLER_CASE_TIMEOUT", "3600"))
    context.results = Path(resolve_results_dir(context))
    context.results.mkdir(parents=True, exist_ok=True)
    if (context.results / evidence.RUN_RECORD).exists():
        raise RuntimeError(f"{context.results} holds an earlier run; use an empty results directory")
    # dist/ is where Server's own harness runs keep their state, and is ignored
    # by its git. It needs room for disk images, so not a tmpfs.
    context.state_root = context.server / "dist" / "testsuite-installer"
    context.inventory = evidence.load_inventory()
    context.run_record = {
        "provenance": evidence.collect_provenance(context.server, context.artifacts),
        "cases": {},
        "checkpoints": [],
    }


def before_scenario(context, scenario):
    if skip_quarantine(scenario):
        return
    context.case = None
    record_start(context)


def after_scenario(context, scenario):
    record_end(context, scenario)


def after_all(context):
    record = getattr(context, "run_record", None)
    if record is None:
        return
    record["end_commits"] = [
        evidence._output("git", "-C", str(root), "rev-parse", "HEAD")
        for root in (context.server, evidence.REPO_ROOT)
    ]
    path = context.results / evidence.RUN_RECORD
    path.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")

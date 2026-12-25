"""Steps for the native Bluefin Server installer suite."""

import re

from behave import then, when

from tests.server_installer import evidence


def _log(context, name):
    path = context.state / name
    assert path.is_file(), f"the harness kept no {name} for {context.case}"
    return path.read_text(encoding="utf-8", errors="replace")


@then("the reviewed installer sources are unchanged")
def step_sources_unchanged(context):
    drift = evidence.source_drift(context.server, context.inventory)
    assert not drift, (
        "review the installer's questions against tests/server_installer/inventory.json, "
        "then update reviewed_sources: " + "; ".join(drift)
    )


@when('Server\'s installer harness runs the "{case}" case')
def step_run_case(context, case):
    env = context.inventory["cases"][case]["env"]
    context.case = case
    context.state = context.state_root / case
    status, output = evidence.run_harness(
        context.server, context.artifacts, context.state, env, context.case_timeout
    )
    tail = "\n".join(output.splitlines()[-30:])
    assert status == 0, f"the harness exited {status}:\n{tail}"
    assert "\nPASS: " in f"\n{output}", f"the harness exited 0 without a PASS line:\n{tail}"
    context.run_record["cases"][case] = env


@then('the "{log}" log shows "{text}"')
def step_log_shows(context, log, text):
    assert text in _log(context, log), f"{context.case}: {log} does not show {text!r}"


@then('a snapshot in the "{log}" log shows "{text}" on at least {count} lines')
def step_snapshot_shows(context, log, text, count):
    # The harness logs the whole screen each time it is read, so a line repeats
    # across snapshots: count within one snapshot, never across the log.
    snapshots = re.split(r"^=== screen .*$", _log(context, log), flags=re.MULTILINE)[1:]
    most = max((sum(line.startswith(text) for line in s.splitlines()) for s in snapshots), default=0)
    assert most >= int(count), (
        f"{context.case}: no snapshot in {log} shows {text!r} on {count} lines (most: {most})"
    )


@then('the "{log}" log never shows "{text}"')
def step_log_never_shows(context, log, text):
    assert text not in _log(context, log), f"{context.case}: {log} shows {text!r}"


@then("the screenshots of this case are saved")
def step_save_screenshots(context):
    saved = evidence.capture_checkpoints(
        context.inventory, context.case, context.state, context.results
    )
    assert saved, f"the inventory lists no screenshot for {context.case}"
    context.run_record["checkpoints"] += saved

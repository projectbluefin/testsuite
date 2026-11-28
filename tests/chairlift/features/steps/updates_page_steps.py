"""Steps for chairlift_updates_page.feature: the Updates page against the
system's own state (projectbluefin/testsuite#1326).

Each check compares what Control Center shows with what the guest reports
over SSH, so neither side is a fixed value: the Automatic Updates switch
against uupd.timer, the System Version row against ``bootc status``.
"""

import time

from behave import step

try:
    from steps import navigation_steps as nav
except ImportError:
    from tests.chairlift.features.steps import navigation_steps as nav

base = nav.base

AUTOMATIC_UPDATES = "Automatic Updates"
SYSTEM_VERSION = "System Version"


@step("The Automatic Updates switch matches the system's update timer")
def automatic_updates_switch_matches_the_timer(context) -> None:
    """ChairLift reads uupd.timer the way steps.classify_timer does (internal/autoupdate)."""
    readings = base.timer_readings(context)
    assert "enabled" in readings and "active" in readings, f"could not read {base.TIMER} over SSH: {readings}"
    state = base.classify_timer(readings["enabled"], readings["active"])
    assert state != "unavailable", (
        f"{base.TIMER} is not installed, so Control Center shows no {AUTOMATIC_UPDATES} switch: {readings}"
    )
    want = state == "on"

    def agrees():
        switch = base._row_switch(base._window(), AUTOMATIC_UPDATES)
        return bool(switch.checked) == want

    started = time.monotonic()
    try:
        base._poll(f"{AUTOMATIC_UPDATES!r} switch showing {state}", nav.CONTENT_TIMEOUT, agrees)
    except AssertionError as error:
        raise AssertionError(f"{error}; systemd says {readings}") from None
    print(
        f"CHAIRLIFT updates: the {AUTOMATIC_UPDATES} switch shows {state}, as {base.TIMER} is "
        f"({readings}), {time.monotonic() - started:.1f}s into this step",
        flush=True,
    )


def booted_version(status: dict) -> str:
    return (((status.get("booted") or {}).get("image") or {}).get("version") or "").strip()


def names_version(name: str, version: str) -> bool:
    """ChairLift's subtitle is "Version V." or "Version V, released D." (pageview.SystemVersionRow)."""
    return name == f"Version {version}." or name.startswith(f"Version {version}, released ")


@step("The System Version row names the version this system booted")
def system_version_names_the_booted_version(context) -> None:
    version = booted_version(nav.bootc_status(context))
    assert version, "bootc status reports no version for the booted image"

    def labels() -> list[str]:
        row = nav.row_node(base._window(), SYSTEM_VERSION)
        return [base._name(node) for node in nav._showing_named(row, nav.LABEL_ROLES)]

    nav._poll_content(
        f"the {SYSTEM_VERSION!r} row naming version {version}",
        lambda: any(names_version(name, version) for name in labels()),
        lambda: f"the row says {labels()}",
    )
    print(f"CHAIRLIFT updates: {SYSTEM_VERSION} names {version}, the version bootc reports as booted", flush=True)

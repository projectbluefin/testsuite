"""Behave hooks for the copilot suite (projectbluefin/testsuite#1834).

No qecore sandbox: the steps use SSH for Homebrew and GNOME Shell's Eval for
the app menu and windows.
"""
from tests.shared.quarantine import skip_quarantine
from tests.shared.screenshot import configure_screenshot_context, take_screenshot
from tests.shared.ssh_config import populate_ssh_context

SUITE_NAME = "copilot"


def before_all(context) -> None:
    populate_ssh_context(context)
    configure_screenshot_context(context, SUITE_NAME)


def before_scenario(context, scenario) -> None:
    if skip_quarantine(scenario):
        return
    context.scenario = scenario
    configure_screenshot_context(context, SUITE_NAME, scenario.name)


def after_scenario(context, scenario) -> None:
    if scenario.status == "failed":
        take_screenshot("failure", context)

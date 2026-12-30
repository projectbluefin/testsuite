"""Steps for the CLI tools Dakota builds into the image (dakota_cli_tools.feature)."""

import shlex
from functools import partial

from behave import step

from tests.shared.dakota_tools import is_installed, skip_on_modular_or_fail, with_sbin
from tests.shared.ssh_steps import run_ssh


def _check_invocation(context, command: str, code: int, marker: str) -> None:
    output, rc = run_ssh(context, with_sbin(f"{command} 2>&1"))
    assert rc == code and marker in output, (
        f"{command!r} exited {rc} (expected {code}) and should print {marker!r}\n{output}"
    )


@step('Dakota CLI tool "{command}" exits {code:d} and prints "{marker}"')
def dakota_cli_tool_runs(context, command, code, marker):
    tool = shlex.split(command)[0]
    assert is_installed(partial(run_ssh, context), tool), f"{tool} is not installed"
    _check_invocation(context, command, code, marker)


@step('Native-build Dakota CLI tool "{command}" exits {code:d} and prints "{marker}"')
def native_dakota_cli_tool_runs(context, command, code, marker):
    tool = shlex.split(command)[0]
    run = partial(run_ssh, context)
    if not is_installed(run, tool):
        skip_on_modular_or_fail(context, run, tool)
        return
    _check_invocation(context, command, code, marker)

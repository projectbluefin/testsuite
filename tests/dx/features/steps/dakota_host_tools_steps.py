"""Steps for the host developer and Wayland tools (dakota_host_tools.feature)."""

import shlex
import subprocess
from functools import partial

from behave import step

from tests.shared.dakota_tools import is_installed, skip_on_modular_or_fail, with_sbin
from tests.shared.ssh_config import ssh_argv


def _run(context, command: str) -> tuple[str, int]:
    result = subprocess.run(
        ssh_argv(context, quiet=True) + [command],
        capture_output=True,
        text=True,
        timeout=60,
    )
    return result.stdout.strip(), result.returncode


def _check_output(context, command: str, marker: str) -> None:
    output, rc = _run(context, with_sbin(f"{command} 2>&1"))
    assert rc == 0 and marker in output, (
        f"{command!r} exited {rc} (expected 0) and should print {marker!r}\n{output}"
    )


@step('Dakota host tool "{command}" prints "{marker}"')
def dakota_host_tool_runs(context, command, marker):
    tool = shlex.split(command)[0]
    assert is_installed(partial(_run, context), tool), f"{tool} is not installed"
    _check_output(context, command, marker)


@step('Native-build Dakota host tool "{command}" prints "{marker}"')
def native_dakota_host_tool_runs(context, command, marker):
    tool = shlex.split(command)[0]
    run = partial(_run, context)
    if not is_installed(run, tool):
        skip_on_modular_or_fail(context, run, tool)
        return
    _check_output(context, command, marker)

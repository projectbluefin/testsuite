"""Steps for the CLI tools Dakota builds into the image (dakota_cli_tools.feature)."""

import shlex

from behave import step

from tests.shared.ssh_steps import run_ssh

# Present on modular (sysext) builds (/usr/lib/dakota-catalog or merged
# extensions under /usr/lib/extension-release.d/). A native Dakota image has
# neither.
MODULAR_SYSEXT_PROBE = (
    "test -d /usr/lib/dakota-catalog -o -x /usr/libexec/dakota-catalog "
    "&& echo dakota-catalog || ls /usr/lib/extension-release.d/extension-release.*"
)


def _with_sbin(command: str) -> str:
    return f'PATH="$PATH:/usr/sbin" {command}'


def _is_installed(context, tool: str) -> bool:
    output, rc = run_ssh(context, _with_sbin(f"command -v {shlex.quote(tool)}"))
    # Any other code means the probe itself did not run (ssh exits 255).
    assert rc in (0, 1, 127), f"Could not look up {tool}: rc={rc}, output={output!r}"
    return rc == 0


def _check_invocation(context, command: str, code: int, marker: str) -> None:
    output, rc = run_ssh(context, _with_sbin(f"{command} 2>&1"))
    assert rc == code and marker in output, (
        f"{command!r} exited {rc} (expected {code}) and should print {marker!r}\n{output}"
    )


@step('Dakota CLI tool "{command}" exits {code:d} and prints "{marker}"')
def dakota_cli_tool_runs(context, command, code, marker):
    tool = shlex.split(command)[0]
    assert _is_installed(context, tool), f"{tool} is not installed"
    _check_invocation(context, command, code, marker)


@step('Native-build Dakota CLI tool "{command}" exits {code:d} and prints "{marker}"')
def native_dakota_cli_tool_runs(context, command, code, marker):
    tool = shlex.split(command)[0]
    if not _is_installed(context, tool):
        extensions, rc = run_ssh(context, MODULAR_SYSEXT_PROBE)
        if rc == 0 and extensions:
            context.scenario.skip(
                f"{tool} is built into native Dakota images only, and this is a "
                f"modular (sysext) system: {' '.join(extensions.split())}"
            )
            return
        raise AssertionError(f"{tool} is not installed and no system extension is merged")
    _check_invocation(context, command, code, marker)

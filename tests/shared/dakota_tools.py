"""Probes for the tools Dakota builds into the image.

Defines no steps, so any suite can import it. ``run`` is the suite's own
``command -> (output, return code)`` SSH runner.
"""

import shlex

# Present on modular (sysext) builds (/usr/lib/dakota-catalog or merged
# extensions under /usr/lib/extension-release.d/). A native Dakota image has
# neither.
MODULAR_SYSEXT_PROBE = (
    "test -d /usr/lib/dakota-catalog -o -x /usr/libexec/dakota-catalog "
    "&& echo dakota-catalog || ls /usr/lib/extension-release.d/extension-release.*"
)


def with_sbin(command: str) -> str:
    return f'PATH="$PATH:/usr/sbin" {command}'


def is_installed(run, tool: str) -> bool:
    output, rc = run(with_sbin(f"command -v {shlex.quote(tool)}"))
    # Any other code means the probe itself did not run (ssh exits 255).
    assert rc in (0, 1, 127), f"Could not look up {tool}: rc={rc}, output={output!r}"
    return rc == 0


def skip_on_modular_or_fail(context, run, tool: str) -> None:
    """For a native-build tool that is missing: skip a modular host, else fail."""
    extensions, rc = run(MODULAR_SYSEXT_PROBE)
    if rc == 0 and extensions:
        context.scenario.skip(
            f"{tool} is built into native Dakota images only, and this is a "
            f"modular (sysext) system: {' '.join(extensions.split())}"
        )
        return
    raise AssertionError(f"{tool} is not installed and no system extension is merged")

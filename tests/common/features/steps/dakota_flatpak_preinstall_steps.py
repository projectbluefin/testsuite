"""Steps for Dakota's Flatpak preinstall declarations (see startup_evidence)."""

import shlex

from behave import step

from tests.shared.ssh_steps import run_ssh
from tests.shared.startup_evidence import declared_preinstalls, parse_sections

# /etc comes last: it overrides /usr by file name (flatpak-preinstall(5)).
PREINSTALL_FILES_COMMAND = (
    "for f in /usr/share/flatpak/preinstall.d/*.preinstall "
    "/etc/flatpak/preinstall.d/*.preinstall; do "
    '[ -f "$f" ] || continue; echo "@@ preinstall-file $f"; cat "$f" || exit 1; echo; '
    "done"
)


@step('Dakota declares a Flatpak preinstall for "{app_id}"')
def dakota_declares_flatpak_preinstall(context, app_id):
    output, rc = run_ssh(context, PREINSTALL_FILES_COMMAND)
    assert rc == 0, f"Could not read preinstall.d (rc={rc}): {output}"
    declared = declared_preinstalls(parse_sections(output))
    assert app_id in declared, (
        f"{app_id} is not declared in any preinstall.d file. "
        f"Declared: {', '.join(sorted(declared)) or 'nothing'}"
    )


@step('Dakota preinstalled Flatpak "{app_id}" is installed unless preinstalling is masked')
def dakota_preinstalled_flatpak_installed(context, app_id):
    output, rc = run_ssh(context, f"flatpak info --system {shlex.quote(app_id)}")
    if rc == 0:
        return
    state, state_rc = run_ssh(
        context, "systemctl show flatpak-preinstall.service --property=LoadState --value"
    )
    assert state_rc == 0, f"Could not query flatpak-preinstall.service (rc={state_rc}): {state}"
    if state == "masked":
        context.scenario.skip(
            f"flatpak-preinstall.service is masked and {app_id} was not seeded"
        )
        return
    raise AssertionError(
        f"{app_id} is not installed system-wide (flatpak info rc={rc}: {output}); "
        f"flatpak-preinstall.service LoadState={state!r}"
    )


@step('Dakota host ships the evolution-data-server calendar backend "{module}"')
def dakota_host_ships_calendar_backend(context, module):
    # The library directory differs by architecture and layout, so search for it.
    pattern = shlex.quote(f"*/evolution-data-server/calendar-backends/{module}")
    output, _ = run_ssh(context, f"find /usr/lib /usr/lib64 -path {pattern} 2>/dev/null")
    assert output.strip(), f"{module} not found in any evolution-data-server calendar-backends directory"

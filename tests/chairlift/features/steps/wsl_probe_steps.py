"""Step definitions for step 1 of WSL Mode testing (projectbluefin/testsuite#1525).

Runs a read-only SSH probe in the guest VM to check whether nested
virtualization is available (/dev/kvm, CPU vmx|svm flags, and ``nsl doctor``
when ``nsl`` is present) and prints a single ``CHAIRLIFT wsl:`` evidence line.
"""

from __future__ import annotations

from behave import step

try:
    from steps import steps as base
except ImportError:
    from tests.chairlift.features.steps import steps as base

WSL_PROBE_TIMEOUT = 60
NSL_DOCTOR_TIMEOUT = 30

_KVM_BEGIN = "__KVM_BEGIN__"
_KVM_RC = "__KVM_RC__="
_CPUINFO_VMX_SVM = "__CPUINFO_VMX_SVM__="
_NSL_BIN = "__NSL_BIN__="
_NSL_DOCTOR_BEGIN = "__NSL_DOCTOR_BEGIN__"
_NSL_DOCTOR_RC = "__NSL_DOCTOR_RC__="
_PROBE_DONE = "__PROBE_DONE__=yes"

WSL_NESTED_VM_PROBE = (
    f'export PATH="$PATH:{base.BREW_PREFIX}/bin:{base.BREW_PREFIX}/sbin"; '
    f"printf '%s\\n' '{_KVM_BEGIN}'; "
    "ls -l /dev/kvm 2>&1; kvm_rc=$?; "
    f"printf '\\n{_KVM_RC}%s\\n' \"$kvm_rc\"; "
    "vmx_count=$(grep -c -E 'vmx|svm' /proc/cpuinfo 2>/dev/null || true); "
    f"printf '{_CPUINFO_VMX_SVM}%s\\n' \"${{vmx_count:-unknown}}\"; "
    "nsl_bin=$(command -v nsl 2>/dev/null || true); "
    f"printf '{_NSL_BIN}%s\\n' \"$nsl_bin\"; "
    f"printf '%s\\n' '{_NSL_DOCTOR_BEGIN}'; "
    'if [ -n "$nsl_bin" ]; then '
    "if command -v timeout >/dev/null 2>&1; then "
    f'timeout {NSL_DOCTOR_TIMEOUT} "$nsl_bin" doctor 2>&1; '
    'else "$nsl_bin" doctor 2>&1; fi; '
    "nsl_rc=$?; "
    f"printf '\\n{_NSL_DOCTOR_RC}%s\\n' \"$nsl_rc\"; "
    f"else printf '{_NSL_DOCTOR_RC}absent\\n'; fi; "
    f"printf '%s\\n' '{_PROBE_DONE}'"
)


def _collapse_lines(lines: list[str]) -> str:
    """Join non-empty lines into a single whitespace-normalised string."""
    parts = [" ".join(line.split()) for line in lines if line.strip()]
    return " | ".join(parts)


def parse_wsl_nested_vm_probe(output: str) -> dict[str, str]:
    """Parse structured output from ``WSL_NESTED_VM_PROBE``."""
    lines = output.splitlines()
    if _PROBE_DONE not in {line.strip() for line in lines}:
        raise AssertionError(
            f"WSL nested-VM probe output was incomplete (missing {_PROBE_DONE}): {output[-1000:]}"
        )

    section: str | None = None
    kvm_lines: list[str] = []
    doctor_lines: list[str] = []
    kvm_rc = ""
    vmx_svm = ""
    nsl_bin = ""
    nsl_doctor_rc = ""

    for raw in lines:
        stripped = raw.strip()
        if stripped == _KVM_BEGIN:
            section = "kvm"
            continue
        if stripped.startswith(_KVM_RC):
            section = None
            kvm_rc = stripped[len(_KVM_RC):]
            continue
        if stripped.startswith(_CPUINFO_VMX_SVM):
            section = None
            vmx_svm = stripped[len(_CPUINFO_VMX_SVM):]
            continue
        if stripped.startswith(_NSL_BIN):
            section = None
            nsl_bin = stripped[len(_NSL_BIN):]
            continue
        if stripped == _NSL_DOCTOR_BEGIN:
            section = "doctor"
            continue
        if stripped.startswith(_NSL_DOCTOR_RC):
            section = None
            nsl_doctor_rc = stripped[len(_NSL_DOCTOR_RC):]
            continue
        if stripped == _PROBE_DONE:
            section = None
            continue
        if section == "kvm":
            kvm_lines.append(raw)
        elif section == "doctor":
            doctor_lines.append(raw)

    return {
        "kvm_rc": kvm_rc or "unknown",
        "kvm_ls": _collapse_lines(kvm_lines) or "(no output)",
        "vmx_svm": vmx_svm or "unknown",
        "nsl_bin": nsl_bin,
        "nsl_doctor_rc": nsl_doctor_rc or "unknown",
        "nsl_doctor": _collapse_lines(doctor_lines),
    }


def format_wsl_evidence(probe: dict[str, str]) -> str:
    """Format one ``CHAIRLIFT wsl:`` evidence line from parsed probe data."""
    kvm_part = f"dev_kvm=(rc={probe['kvm_rc']}) {probe['kvm_ls']}"
    cpu_part = f"cpuinfo_vmx_svm={probe['vmx_svm']}"
    if probe["nsl_bin"]:
        doctor_out = probe["nsl_doctor"] or "(no output)"
        nsl_part = (
            f"nsl={probe['nsl_bin']}; "
            f"nsl_doctor=(rc={probe['nsl_doctor_rc']}) {doctor_out}"
        )
    else:
        nsl_part = "nsl=not installed; nsl_doctor=not installed"
    line = f"CHAIRLIFT wsl: {kvm_part}; {cpu_part}; {nsl_part}"
    return " ".join(line.splitlines())


@step("Record guest nested virtualization readiness for WSL Mode")
def record_wsl_nested_vm_readiness(context) -> None:
    """Run the guest nested-VM probe over SSH and print one evidence line."""
    out, rc = base.run_ssh(context, WSL_NESTED_VM_PROBE, timeout=WSL_PROBE_TIMEOUT)
    assert rc == 0, f"WSL nested-VM probe failed over SSH (rc={rc}): {out[-1000:]}"
    probe = parse_wsl_nested_vm_probe(out)
    context.chairlift_wsl_probe = probe
    print(format_wsl_evidence(probe), flush=True)

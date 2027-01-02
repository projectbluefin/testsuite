"""The hardware suite gets emulated TPM 2.0, USB, and null-backend audio (#1811).

Every other suite boots QEMU without swtpm and without those extra devices so
their VM configuration stays unchanged.
"""

from pathlib import Path
import stat
import subprocess

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]


def _steps() -> dict[str, dict]:
    workflow = yaml.safe_load((ROOT / ".github" / "workflows" / "e2e.yml").read_text())
    return {step.get("name"): step for step in workflow["jobs"]["e2e"]["steps"]}


def _run_boot_step(
    tmp_path: Path,
    suite_dir: str,
    *,
    firmware_boot: str = "false",
    create_swtpm_socket: bool = True,
) -> tuple[subprocess.CompletedProcess[str], list[str], list[str]]:
    """Execute the `Boot VM with QEMU + KVM` script in a fake-tool sandbox."""
    boot_script = _steps()["Boot VM with QEMU + KVM"]["run"]
    subprocess.run(["bash", "-n"], input=boot_script, text=True, check=True)

    swtpm_log = tmp_path / "swtpm.log"
    qemu_log = tmp_path / "qemu.log"
    swtpm_dir = tmp_path / "swtpm"
    swtpm_pid = tmp_path / "swtpm.pid"
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()

    def write_exec(name: str, body: str) -> None:
        path = bin_dir / name
        path.write_text(body)
        path.chmod(path.stat().st_mode | stat.S_IEXEC)

    # Fake sudo delegates directly to the command without elevating.
    write_exec(
        "sudo",
        "#!/usr/bin/env bash\n"
        'if [ "$1" = "cat" ] && [ "$2" = "/tmp/qemu.pid" ]; then\n'
        '  echo "12345"\n'
        "  exit 0\n"
        "fi\n"
        'if [ "$1" = "chmod" ]; then\n'
        "  exit 0\n"
        "fi\n"
        'exec "$@"\n',
    )

    if create_swtpm_socket:
        swtpm_body = (
            "#!/usr/bin/env bash\n"
            f'printf \'%s\\n\' "$*" >> "{swtpm_log}"\n'
            'sock=""\n'
            'for arg in "$@"; do\n'
            '  case "$arg" in\n'
            '    type=unixio,path=*) sock="${arg#type=unixio,path=}" ;;\n'
            "  esac\n"
            "done\n"
            'if [ -n "$sock" ]; then\n'
            '  python3 -c \'import socket, sys; s = socket.socket(socket.AF_UNIX); s.bind(sys.argv[1])\' "$sock"\n'
            "fi\n"
            "exit 0\n"
        )
    else:
        swtpm_body = (
            "#!/usr/bin/env bash\n"
            f'printf \'%s\\n\' "$*" >> "{swtpm_log}"\n'
            "exit 0\n"
        )
    write_exec("swtpm", swtpm_body)

    write_exec(
        "qemu-system-x86_64",
        "#!/usr/bin/env bash\n"
        f'printf \'%s\\n\' "$@" > "{qemu_log}"\n'
        "exit 0\n",
    )

    # Speed up the socket-wait loops in the failure test without modifying the script.
    write_exec("sleep", "#!/usr/bin/env bash\nexit 0\n")

    if firmware_boot == "true":
        # Fake cp for OVMF_VARS_4M.fd when testing lifecycle firmware boot.
        write_exec(
            "cp",
            "#!/usr/bin/env bash\n"
            'if [ "$1" = "/usr/share/OVMF/OVMF_VARS_4M.fd" ]; then\n'
            '  touch "$2"\n'
            "  exit 0\n"
            "fi\n"
            'exec /bin/cp "$@"\n',
        )

    env = {
        "PATH": f"{bin_dir}:/usr/bin:/bin",
        "SUITE_DIR": suite_dir,
        "FIRMWARE_BOOT": firmware_boot,
        "KERNEL_ARGS": "root=UUID=test rw console=ttyS0",
        "SWTPM_DIR": str(swtpm_dir),
        "SWTPM_PID": str(swtpm_pid),
    }
    proc = subprocess.run(
        ["bash", "-e", "-c", boot_script],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
    )
    swtpm_calls = swtpm_log.read_text().splitlines() if swtpm_log.exists() else []
    qemu_args = qemu_log.read_text().splitlines() if qemu_log.exists() else []
    return proc, swtpm_calls, qemu_args


def test_only_hardware_suite_installs_swtpm():
    packages = _steps()["Free disk space"]["with"]["apt-packages"]
    assert "matrix.suite == 'hardware' && 'qemu-system-x86 swtpm'" in packages
    assert packages.count("swtpm") == 1
    assert "matrix.suite == 'lifecycle' && 'qemu-system-x86 ovmf'" in packages
    assert packages.count("ovmf") == 1


def test_hardware_suite_starts_swtpm_and_attaches_tpm_usb_and_audio(tmp_path):
    proc, swtpm_calls, qemu_args = _run_boot_step(tmp_path, "hardware")
    assert proc.returncode == 0, proc.stderr

    assert len(swtpm_calls) == 1
    swtpm_cmd = swtpm_calls[0]
    assert swtpm_cmd.startswith("socket ")
    assert f"--tpmstate dir={tmp_path / 'swtpm'}" in swtpm_cmd
    assert f"--ctrl type=unixio,path={tmp_path / 'swtpm' / 'swtpm-sock'}" in swtpm_cmd
    assert "--tpm2" in swtpm_cmd
    assert "--daemon" in swtpm_cmd

    # TPM 2.0 via swtpm chardev + tpm-tis
    assert "-chardev" in qemu_args
    assert f"socket,id=chrtpm,path={tmp_path / 'swtpm' / 'swtpm-sock'}" in qemu_args
    assert "-tpmdev" in qemu_args
    assert "emulator,id=tpm0,chardev=chrtpm" in qemu_args
    assert "tpm-tis,tpmdev=tpm0" in qemu_args

    # USB xHCI controller
    assert "qemu-xhci" in qemu_args

    # Audio controller + duplex codec with null host backend
    assert "-audiodev" in qemu_args
    assert "none,id=snd0" in qemu_args
    assert "ich9-intel-hda" in qemu_args
    assert "hda-duplex,audiodev=snd0" in qemu_args


@pytest.mark.parametrize(
    ("suite_dir", "firmware_boot"),
    [
        ("smoke", "false"),
        ("common", "false"),
        ("lifecycle", "true"),
        ("chairlift", "false"),
        ("kde-smoke", "false"),
    ],
)
def test_non_hardware_suites_get_no_swtpm_or_extra_devices(
    tmp_path, suite_dir, firmware_boot
):
    proc, swtpm_calls, qemu_args = _run_boot_step(
        tmp_path, suite_dir, firmware_boot=firmware_boot
    )
    assert proc.returncode == 0, proc.stderr
    assert swtpm_calls == []
    assert qemu_args
    for forbidden in (
        "-chardev",
        "-tpmdev",
        "tpm-tis,tpmdev=tpm0",
        "qemu-xhci",
        "-audiodev",
        "ich9-intel-hda",
        "hda-duplex,audiodev=snd0",
    ):
        assert forbidden not in qemu_args


def test_hardware_suite_fails_loud_if_swtpm_socket_never_appears(tmp_path):
    proc, swtpm_calls, qemu_args = _run_boot_step(
        tmp_path, "hardware", create_swtpm_socket=False
    )
    assert proc.returncode != 0
    assert "swtpm socket did not appear" in proc.stderr
    assert len(swtpm_calls) == 1
    assert qemu_args == []

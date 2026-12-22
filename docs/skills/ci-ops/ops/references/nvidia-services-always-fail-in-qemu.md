---
name: nvidia-services-always-fail-in-qemu
description: "Deep dive: NVIDIA services always fail in QEMU"
metadata:
  type: reference
  audience: agents
  maturity: stable
---
# Nvidia Services Always Fail In Qemu

## NVIDIA services always fail in QEMU

`nvidia-persistenced.service` and `ublue-nvctk-cdi.service` require a physical GPU. Both are in `IGNORED_FAILED_UNITS_IN_VM` in `system_health_steps.py`. Do not remove them.

---

## systemd-modules-load.service on NVIDIA images

Dakota's NVIDIA images (`dakota-nvidia`, `dakota-nvidia-gaming`) force-load
`nvidia`, `nvidia-modeset`, `nvidia-drm` and `nvidia-uvm` through
`/etc/modules-load.d/nvidia.conf`. With no NVIDIA GPU in the guest they cannot
load, and `systemd-modules-load.service` fails.

What the journal shows (16 runs on dakota-nvidia and dakota-nvidia-gaming,
testsuite runs 49073804097 and 49073809731 on the fork): the unit loads with
several probe threads, so the four modules race to load `nvidia`. The one
whose thread runs nvidia's probe fails with `No such device`; that is any of
the four, `nvidia` itself in 9 of the 16 runs. systemd-modules-load logs it at
notice level and does not count it. The other three were waiting on that load
and fail with `Device or resource busy`, logged as errors; those fail the
unit. A run with only `No such device` lines would not fail the unit.

Do not add it to `IGNORED_FAILED_UNITS_IN_VM`: it loads every module on the
image, and a blanket ignore would hide any other module failure. The smoke
step excuses it only when all of these hold (`nvidia_modules_load_exemption()`
in `system_health_steps.py`):

- `systemd-detect-virt --vm` says the guest is a VM (a container does not
  count);
- `systemctl show -p Result --value systemd-modules-load.service` is
  `exit-code` (a timeout or signal is not this case);
- no PCI device in `/sys/bus/pci/devices/*/vendor` is NVIDIA (`0x10de`);
- the journal of the unit's last run (`journalctl -b _PID=<ExecMainPID>
  -t systemd-modules-load`, so not the initrd's run) is exactly the no-GPU
  signature:
  - `nvidia`, `nvidia_modeset`, `nvidia_drm` and `nvidia_uvm` fail only with
    `No such device` or `Device or resource busy`;
  - at least one fails with `No such device` (the missing GPU) and at least
    one with `Device or resource busy` (what failed the unit);
  - every other line is benign: `Using N probe threads`,
    `Inserted module '…'`, `Module '…' is built in` or
    `Module '…' is already loaded`.

  Names are compared after taking the basename, dropping
  `.ko[.xz|.zst|.gz]` and writing `-` as `_`.

Anything else still fails the scenario, with the reason in the message:
`nvidiafb`, `nvidia_wmi_ec_backlight` or any non-NVIDIA module; any other
wording (`Failed to find module`, `Failed to look up module alias`,
`is deny-listed`); any other error (`Exec format error`, `Key was rejected by
service`, `No such file or directory` for unknown symbols), because those mean
the kmod itself is broken and real NVIDIA users would get no driver; a journal
with only `No such device` lines or only `Device or resource busy` lines; and
an unreadable journal, Result or PID.

This check cannot see a kmod that loads in the VM but is broken on real
hardware, or one whose insert fails with `No such device` for another reason.
A positive check of the installed module (vermagic against the running
kernel, a signer present) would cover that; it is not in place yet.

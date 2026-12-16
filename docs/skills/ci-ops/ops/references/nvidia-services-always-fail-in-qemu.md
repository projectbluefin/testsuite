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
`/etc/modules-load.d/nvidia.conf`. With no NVIDIA GPU in the guest the kernel
answers `No such device`, so `systemd-modules-load.service` fails.

Do not add it to `IGNORED_FAILED_UNITS_IN_VM`: it loads every module on the
image, and a blanket ignore would hide any other module failure. The smoke
step excuses it only when all of these hold (`nvidia_modules_load_exemption()`
in `system_health_steps.py`):

- `systemd-detect-virt --vm` says the guest is a VM (a container does not
  count);
- `systemctl show -p Result --value systemd-modules-load.service` is
  `exit-code` (a timeout or signal is not this case);
- no PCI device in `/sys/bus/pci/devices/*/vendor` is NVIDIA (`0x10de`);
- `journalctl -b -t systemd-modules-load` is exactly the no-GPU signature:
  - `Failed to insert module 'nvidia': No such device` is present;
  - `nvidia_modeset`, `nvidia_drm` and `nvidia_uvm` fail only with
    `No such device` or `Device or resource busy`;
  - every other line is benign: `Using N probe threads`,
    `Inserted module '…'`, `Module '…' is built in` or
    `Module '…' is already loaded`.

  Names are compared after taking the basename, dropping
  `.ko[.xz|.zst|.gz]` and writing `-` as `_`.

Anything else still fails the scenario, with the reason in the message:
`nvidiafb`, `nvidia_wmi_ec_backlight` or any non-NVIDIA module; any other
wording (`Failed to find module`, `Failed to look up module alias`,
`is deny-listed`); any other error (`Exec format error`, `Key was rejected by
service`, `Unknown symbol in module`), because those mean the kmod itself is
broken and real NVIDIA users would get no driver; a journal with no `nvidia`
line; and an unreadable journal or Result.

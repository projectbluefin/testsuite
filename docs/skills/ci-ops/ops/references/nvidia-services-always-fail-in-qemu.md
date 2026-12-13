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

- `systemd-detect-virt` says the guest is a VM;
- `systemctl show -p Result --value systemd-modules-load.service` is
  `exit-code` (a timeout or signal is not this case);
- no PCI device in `/sys/bus/pci/devices/*/vendor` is NVIDIA (`0x10de`);
- every failure line in `journalctl -b -t systemd-modules-load` names a module,
  and every named module is one `nvidia.conf` lists: `nvidia`,
  `nvidia_modeset`, `nvidia_drm`, `nvidia_uvm`. Names are compared after
  taking the basename, dropping `.ko[.xz|.zst|.gz]` and writing `-` as `_`.

Anything else (`nvidiafb`, `nvidia_wmi_ec_backlight`, a non-NVIDIA module, a
failure that names no module, an unreadable journal or Result) still fails
the scenario, with the reason in the message.

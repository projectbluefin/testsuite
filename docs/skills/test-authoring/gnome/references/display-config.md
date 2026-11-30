---
name: display-config
description: "MIME, display, and session configuration in containerized tests."
metadata:
  type: reference
  audience: agents
  maturity: stable
---
# Display Config

## xdg-mime in container mode

`_xdg_mime_default(mime_type)` in smoke steps.py runs `xdg-mime query default`
to check MIME handler registration. When `_IN_CONTAINER` is True (runner
container SSHing into the VM), `xdg-mime` is not installed on the container
host — it lives in the Bluefin VM. Always route through `_ssh_run` in that
case.

**Critical**: SSH sessions do NOT inherit the GNOME user session `XDG_DATA_DIRS`.
Flatpak apps (Firefox, Papers, Loupe, Showtime) register MIME handlers under
`/var/lib/flatpak/exports/share/applications/`. Without this path in
`XDG_DATA_DIRS`, `xdg-mime query default` returns empty for Flatpak MIME types.

**Keep allowlists synced to the OOTB set**: the `DOCUMENT_VIEWERS` /
`IMAGE_VIEWERS` / `TEXT_EDITORS` / `VIDEO_PLAYERS` sets in smoke `steps.py`
must match what `flatpak_permissions.feature` says the image actually ships.
Bluefin ships `org.gnome.Showtime` as its OOTB video player — a stale
allowlist (e.g. Celluloid-only) blocks the matching mimeapps.list default in
projectbluefin/common from ever passing.

Always set `XDG_DATA_DIRS` explicitly in the SSH call:

```python
from app_support import _IN_CONTAINER, _ssh_run
if _IN_CONTAINER:
    result = _ssh_run(
        "XDG_DATA_DIRS=/var/lib/flatpak/exports/share"
        ":/home/bluefin-test/.local/share/flatpak/exports/share"
        ":/usr/local/share:/usr/share "
        f"xdg-mime query default {mime_type}"
    )
    return result.stdout.strip()
```

`xdg-mime query default` does NOT require a running D-Bus session.

### Raw `xdg-mime` steps in a feature file

Dakota and Utah ship **no** `xdg-mime` (`xdg_open.feature` keeps its resolution
scenarios `@bluefin` for that reason), and Bluefin's PDF viewer is a Flatpak
whose `.desktop` file only exists under `/var/lib/flatpak/exports/share` once
the preinstall has run. Utah's browser has no native RPM at all: the image
declares `org.mozilla.firefox` as a default Flatpak, and once any install has
run only its exported desktop entry names `text/html` (testsuite#1466). A `Run
SSH command:` step that calls `xdg-mime query default` therefore cannot be the
only check: it fails on those images with an empty result, which reads like a
missing handler even though `/etc/xdg/mimeapps.list` still declares one (common
suite PDF scenario, seen on `dakota:testing` after
projectbluefin/dakota#1914).

**An exported Flatpak entry is not image evidence on its own.** CI masks the
image's first-boot installers and installs its own copy of the image's default
Flatpaks, so the export proves the harness installed the app, not that the
image ships it. This is the same requirement
[flatpak-permissions](../../behave/references/flatpak-permissions.md#flatpak-delivered-image-apps)
applies to `flatpak info`: accept the app only when the image's own defaults
list its id — `/usr/share/flatpak/preinstall.d/*.preinstall` or
`/usr/share/ublue-os/homebrew/system-flatpaks.Brewfile`.

Check the shipped declaration first, then the resolution, then a native desktop
file, then an export whose app the image declares:

```gherkin
* Run SSH command: "handled=0; grep -q '^application/pdf=.*\.desktop' /etc/xdg/mimeapps.list 2>/dev/null && handled=1; [ $handled = 0 ] && xdg-mime query default application/pdf 2>/dev/null | grep -q . && handled=1; [ $handled = 0 ] && grep -rql 'application/pdf' /usr/share/applications/*.desktop 2>/dev/null && handled=1; if [ $handled = 0 ]; then for f in /var/lib/flatpak/exports/share/applications/*.desktop $HOME/.local/share/flatpak/exports/share/applications/*.desktop; do [ -f "$f" ] || continue; grep -q 'application/pdf' "$f" || continue; id=$(basename "$f" .desktop); if grep -rqsF "$id" /usr/share/flatpak/preinstall.d /etc/flatpak/preinstall.d /usr/share/ublue-os/homebrew/system-flatpaks.Brewfile; then handled=1; break; fi; done; fi; [ $handled = 1 ]"
```

Pipe the query through `grep -q .`: some `xdg-mime` builds exit `0` with empty
output when no default resolves, which a bare `cmd || fallback` treats as
success. Keep the shell's double quotes unescaped in the step text: behave
captures the argument verbatim, so `\"$f\"` arrives at the remote shell as a
literal quote and the export loop never matches a real file.

`tests/unit/test_feature_mime_handlers.py` fails a raw `xdg-mime` step that has
no `/etc/xdg/mimeapps.list` fallback, does not read the Flatpak export
directories, or reads an export without also checking the image's Flatpak
declarations. It also executes the HTML and PDF commands against a temporary
filesystem: a declared export must satisfy the check and an undeclared one must
not.

The Flatpak-aware form of the resolution query (`XDG_DATA_DIRS` above) belongs
in the Python helpers that assert a *specific* desktop id; a feature step that
only asks whether any handler is registered greps the export directories
instead, so it needs neither the desktop session's environment nor a
`xdg-mime` binary.

## Power panel on hardware-free VMs

The smoke tag `@requires_vm_power_supply` skips before the Settings Background
only when the DUT is a VM (`systemd-detect-virt --vm`) and its
`/sys/class/power_supply` directory is empty. The probe uses `_run_host`, not
runner-local sysfs. Bare metal and VMs exposing any power supply retain the
normal accessibility assertion; probe failures fail rather than skip.

In testsuite#1153, both attempts of run 43010304130 show Settings opening
`gnome-control-center power`, followed by a 25-second D-Bus activation timeout
for `org.freedesktop.UPower.PowerProfiles`. The service starts only near shutdown;
the captured serial logs do not show a Settings coredump. Boot also reports an
empty power-supply directory. This supports a narrow hardware-free VM exclusion,
not a claim that Settings crashes on physical hardware or that all Power panel
failures are harmless. Do not raise the AT-SPI timeout or quarantine the whole
feature. Revisit this exclusion when the VM's power-service activation is fixed;
a successful Power panel run on a hardware-free VM is the removal evidence.

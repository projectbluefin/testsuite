@common @bluefin
Feature: Bluefin common desktop entry validation
  Checks common-layer desktop integration artifacts over SSH.

  Background:
    * Bluefin VM is booted and reachable over SSH

  # gnome-control-center's gnome-wifi-panel.desktop ships a Keywords[sr@latin]
  # translation with an empty keyword, which desktop-file-validate reports as
  # an error on dakota:testing; the image ships GNOME's file unchanged. Sort
  # the sample so two runs on the same image digest check the same files.
  # quarantine: projectbluefin/testsuite#1564 upstream sr@latin translation in gnome-wifi-panel.desktop fails desktop-file-validate
  @quarantine
  Scenario: Sample of installed desktop files passes validation
    * Run SSH command: "errors=$(find /usr/share/applications -name '*.desktop' | sort | head -20 | xargs desktop-file-validate 2>&1 | grep -i '^[^:]*: error:'); [ -z "$errors" ] || { echo "$errors"; false; }"
    * SSH command return code is "0"

  # The sample above is quarantined on an upstream GNOME translation bug, so it
  # cannot catch a broken launcher that Common ships. Validate every desktop
  # entry from projectbluefin/common's system_files/{shared,bluefin}/usr/share/
  # applications by name, independent of the base image and of directory order.
  # Dakota and Utah drop the System Update, Community and Documentation
  # launchers that duplicate Control Center (projectbluefin/dakota
  # elements/bluefin/common.bst, projectbluefin/utah configure-services.sh), so
  # require exactly the set the booted image is meant to ship. Add the file name
  # to the expected list when Common adds a desktop entry.
  Scenario: Every desktop entry Common ships passes validation
    * Run SSH command: ". /etc/os-release; case $IMAGE_ID in dakota*|utah) set -- bluefin-help.desktop noop.desktop io.projectbluefin.Report.desktop io.projectbluefin.chairlift.desktop ;; *) set -- bluefin-help.desktop discourse.desktop documentation.desktop noop.desktop system-update.desktop io.projectbluefin.Report.desktop io.projectbluefin.chairlift.desktop ;; esac; rc=0; for name do f=/usr/share/applications/$name; if [ ! -f $f ]; then echo missing:$f; rc=1; continue; fi; desktop-file-validate $f 2>&1 | grep -i '^[^:]*: error:' && rc=1; done; exit $rc"
    * SSH command return code is "0"

  Scenario: Bluefin-specific desktop entries are present
    * Run SSH command: "test -f /usr/share/applications/bluefin-help.desktop && xdg-terminal-exec --print-id"
    * SSH command return code is "0"

  Scenario: GNOME Files application desktop entry is present
    * Run SSH command: "test -f /usr/share/applications/org.gnome.Nautilus.desktop"
    * SSH command return code is "0"

  Scenario: GNOME Settings application desktop entry is present
    * Run SSH command: "test -f /usr/share/applications/org.gnome.Settings.desktop"
    * SSH command return code is "0"

  # The shipped mimeapps.list default is checked first: Dakota and Utah ship no
  # xdg-mime, so a resolution query alone fails there. Utah also ships no native
  # browser RPM: the image declares org.mozilla.firefox as a default Flatpak,
  # and once any install has run its exported desktop entry is the only file
  # naming text/html. CI masks the image's installers and installs its own copy
  # of those Flatpaks, so an exported entry proves only that the harness
  # installed the app. Accept it only when the image's own defaults
  # (preinstall.d or system-flatpaks.Brewfile) list the app id; see
  # docs/skills/test-authoring/behave/references/flatpak-permissions.md.
  @bluefin_classic
  Scenario: HTML MIME type has a default handler registered
    * Run SSH command: "handled=0; grep -q '^text/html=.*\.desktop' /etc/xdg/mimeapps.list 2>/dev/null && handled=1; [ $handled = 0 ] && xdg-mime query default text/html 2>/dev/null | grep -q . && handled=1; [ $handled = 0 ] && grep -rql 'text/html' /usr/share/applications/*.desktop 2>/dev/null && handled=1; if [ $handled = 0 ]; then for f in /var/lib/flatpak/exports/share/applications/*.desktop $HOME/.local/share/flatpak/exports/share/applications/*.desktop; do [ -f "$f" ] || continue; grep -q 'text/html' "$f" || continue; id=$(basename "$f" .desktop); if grep -rqsF "$id" /usr/share/flatpak/preinstall.d /etc/flatpak/preinstall.d /usr/share/ublue-os/homebrew/system-flatpaks.Brewfile; then handled=1; break; fi; done; fi; [ $handled = 1 ]"
    * SSH command return code is "0"

  # Dakota delivers Papers as a Flatpak preinstall, so its desktop file is not
  # in /usr/share/applications before flatpak-preinstall.service runs (masked
  # in CI). Check the shipped mimeapps.list default first, then the images that
  # still resolve the handler through a native or exported Flatpak desktop file.
  # A Flatpak export counts only when the image's own defaults list its app id.
  Scenario: PDF MIME type has a default handler registered
    * Run SSH command: "handled=0; grep -q '^application/pdf=.*\.desktop' /etc/xdg/mimeapps.list 2>/dev/null && handled=1; [ $handled = 0 ] && xdg-mime query default application/pdf 2>/dev/null | grep -q . && handled=1; [ $handled = 0 ] && grep -rql 'application/pdf' /usr/share/applications/*.desktop 2>/dev/null && handled=1; if [ $handled = 0 ]; then for f in /var/lib/flatpak/exports/share/applications/*.desktop $HOME/.local/share/flatpak/exports/share/applications/*.desktop; do [ -f "$f" ] || continue; grep -q 'application/pdf' "$f" || continue; id=$(basename "$f" .desktop); if grep -rqsF "$id" /usr/share/flatpak/preinstall.d /etc/flatpak/preinstall.d /usr/share/ublue-os/homebrew/system-flatpaks.Brewfile; then handled=1; break; fi; done; fi; [ $handled = 1 ]"
    * SSH command return code is "0"

  Scenario: XDG icon theme directories are present
    * Run SSH command: "test -d /usr/share/icons/hicolor && test -d /usr/share/pixmaps"
    * SSH command return code is "0"

  Scenario: Installed desktop applications count is reasonable
    * Run SSH command: "cnt=$(find /usr/share/applications -name '*.desktop' | wc -l); [ $cnt -ge 10 ] && echo ok || echo fail"
    * SSH command output "is" "ok"

@common @bluefin
Feature: Bluefin common desktop entry validation
  Checks common-layer desktop integration artifacts over SSH.

  Background:
    * Bluefin VM is booted and reachable over SSH

  Scenario: Sample of installed desktop files passes validation
    * Run SSH command: "find /usr/share/applications -name '*.desktop' | head -20 | xargs desktop-file-validate 2>&1 | grep -i '^[^:]*: error:' | wc -l | tr -d '[:space:]'"
    * SSH command output "is" "0"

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
  # browser RPM: CI installs org.mozilla.firefox as a system Flatpak, and the
  # exported desktop entry is then the only file naming text/html. Papers is a
  # Flatpak on Dakota too (projectbluefin/dakota#1914). The desktop-file clause
  # therefore reads the Flatpak export directories as well.
  @bluefin_classic
  Scenario: HTML MIME type has a default handler registered
    * Run SSH command: "grep -q '^text/html=.*\.desktop' /etc/xdg/mimeapps.list 2>/dev/null || xdg-mime query default text/html 2>/dev/null | grep -q . || grep -rql 'text/html' /usr/share/applications/*.desktop /var/lib/flatpak/exports/share/applications/*.desktop $HOME/.local/share/flatpak/exports/share/applications/*.desktop 2>/dev/null"
    * SSH command return code is "0"

  # Dakota delivers Papers as a Flatpak preinstall, so its desktop file is not
  # in /usr/share/applications before flatpak-preinstall.service runs (masked
  # in CI). Check the shipped mimeapps.list default first, then the images that
  # still resolve the handler through a native or exported Flatpak desktop file.
  Scenario: PDF MIME type has a default handler registered
    * Run SSH command: "grep -q '^application/pdf=.*\.desktop' /etc/xdg/mimeapps.list 2>/dev/null || xdg-mime query default application/pdf 2>/dev/null | grep -q . || grep -rql 'application/pdf' /usr/share/applications/*.desktop /var/lib/flatpak/exports/share/applications/*.desktop $HOME/.local/share/flatpak/exports/share/applications/*.desktop 2>/dev/null"
    * SSH command return code is "0"

  Scenario: XDG icon theme directories are present
    * Run SSH command: "test -d /usr/share/icons/hicolor && test -d /usr/share/pixmaps"
    * SSH command return code is "0"

  Scenario: Installed desktop applications count is reasonable
    * Run SSH command: "cnt=$(find /usr/share/applications -name '*.desktop' | wc -l); [ $cnt -ge 10 ] && echo ok || echo fail"
    * SSH command output "is" "ok"

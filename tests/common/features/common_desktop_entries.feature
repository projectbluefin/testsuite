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

  @bluefin_classic
  Scenario: HTML MIME type has a default handler registered
    * Run SSH command: "xdg-mime query default text/html 2>/dev/null || grep -r 'text/html' /usr/share/applications/*.desktop | grep -c 'MimeType' | grep -v '^0$'"
    * SSH command return code is "0"

  # Dakota ships no xdg-mime, so the fallback reads the default from
  # /etc/xdg/mimeapps.list. Since projectbluefin/dakota#1914 that default,
  # org.gnome.Papers.desktop, is the preinstalled Papers Flatpak, whose desktop
  # file lives under /var/lib/flatpak/exports, not /usr/share/applications.
  Scenario: PDF MIME type has a default handler registered
    * Run SSH command: "xdg-mime query default application/pdf 2>/dev/null || { h=$(grep -m1 '^application/pdf=' /etc/xdg/mimeapps.list | cut -d= -f2 | cut -d';' -f1); ls /usr/share/applications/${h:-none} /var/lib/flatpak/exports/share/applications/${h:-none} 2>/dev/null | grep -q .; }"
    * SSH command return code is "0"

  Scenario: XDG icon theme directories are present
    * Run SSH command: "test -d /usr/share/icons/hicolor && test -d /usr/share/pixmaps"
    * SSH command return code is "0"

  Scenario: Installed desktop applications count is reasonable
    * Run SSH command: "cnt=$(find /usr/share/applications -name '*.desktop' | wc -l); [ $cnt -ge 10 ] && echo ok || echo fail"
    * SSH command output "is" "ok"

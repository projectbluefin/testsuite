@smoke_suite
Feature: xdg-open MIME type handler registration
  Verifies Bluefin's MIME handler assignments. The defaults shipped in
  /etc/xdg/mimeapps.list are checked on Dakota and Utah. Dakota ships no
  xdg-mime, so the xdg-mime resolution checks keep @bluefin and skip there.
  Runner: qecore-headless (local to VM).

  @mime @appimage @dakota_family
  Scenario: AppImage files are assigned to the shipped no-op handler
    * Run command on VM: "grep -qx 'application/vnd.appimage=noop.desktop' /etc/xdg/mimeapps.list && grep -qx 'Exec=/usr/bin/true' /usr/share/applications/noop.desktop"
    * VM command return code is "0"

  @mime @pdf @bluefin
  Scenario: PDF files open in Papers (GNOME Papers)
    * xdg-mime query default for "application/pdf" returns a document viewer

  @mime @image @dakota_family
  Scenario: PNG images are assigned to Loupe
    * Run command on VM: "grep -qx 'image/png=org.gnome.Loupe.desktop' /etc/xdg/mimeapps.list"
    * VM command return code is "0"

  @mime @text_editor @bluefin
  Scenario: Plain text opens in GNOME Text Editor
    * xdg-mime query default for "text/plain" returns a text editor

  @mime @video @dakota_family
  Scenario: Video files are assigned to Showtime
    * Run command on VM: "grep -qx 'video/mp4=org.gnome.Showtime.desktop' /etc/xdg/mimeapps.list"
    * VM command return code is "0"

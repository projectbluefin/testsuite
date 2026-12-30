@common @dakota_only
Feature: Dakota desktop integrations and guest agents
  Dakota ships input, thumbnail, file manager and printer add-ons, a welcome
  banner, first-boot units and guest agents for virtual machines. It also
  sends the app chooser's software search to Bazaar and keeps the PC speaker
  out of desktop audio. Each scenario checks one of these.

  Background:
    * Bluefin VM is booted and reachable over SSH

  Scenario: The Rime input method is registered with IBus
    * Run SSH command: "bin=$(sed -n 's/.*<exec>\([^ <]*\).*/\1/p' /usr/share/ibus/component/rime.xml); [[ -x $bin ]] || { echo missing engine $bin; exit 1; }; libs=$(ldd $bin) && ! grep 'not found' <<<$libs"
    * SSH command return code is "0"

  Scenario: EPUB books have a thumbnailer
    * Run SSH command: "f=/usr/share/thumbnailers/gnome-epub-thumbnailer.thumbnailer; grep -q '^MimeType=.*application/epub+zip' $f || exit 1; bin=$(sed -n 's/^Exec=\([^ ]*\).*/\1/p' $f); command -v $bin"
    * SSH command return code is "0"

  Scenario: Nautilus can load Python extensions
    * Run SSH command: "so=$(find /usr/lib /usr/lib64 -path '*/nautilus/extensions-4/libnautilus-python.so' 2>/dev/null | head -n1); [[ -n $so ]] || { echo missing libnautilus-python.so; exit 1; }; libs=$(ldd $so) && ! grep 'not found' <<<$libs"
    * SSH command return code is "0"

  Scenario: The Brother laser printer driver is installed for CUPS
    * Run SSH command: "f=$(find /usr/lib /usr/libexec -path '*/cups/filter/rastertobrlaser' 2>/dev/null | head -n1); [[ -x $f ]] || { echo missing rastertobrlaser; exit 1; }; grep -q rastertobrlaser /usr/share/cups/drv/brlaser.drv"
    * SSH command return code is "0"

  Scenario: The terminal welcome banner is installed and hooked into shells
    * Run SSH command: "command -v uwelcome && test -r /etc/uwelcome/config.toml && grep -qw uwelcome /etc/profile.d/uwelcome.sh"
    * SSH command return code is "0"

  @vm_only
  Scenario: The installation date recorder is waiting for a synchronized clock
    * Run SSH command: "test -x /usr/bin/ublue-firstboot-date && systemctl cat ublue-firstboot-date.service >/dev/null && systemctl is-active ublue-firstboot-date.path"
    * SSH command return code is "0"

  Scenario: The installer removal service is shipped
    * Run SSH command: "systemctl cat bluefin-remove-installer.service >/dev/null 2>&1 || systemctl --user cat bluefin-remove-installer.service >/dev/null"
    * SSH command return code is "0"

  # Guest agents only start under their own hypervisor, so these check that the
  # unit is shipped and never that it is active.
  Scenario: The QEMU guest agent unit is shipped
    * Run SSH command: "systemctl cat qemu-guest-agent.service >/dev/null"
    * SSH command return code is "0"

  # The kernel ships the Hyper-V daemons without units, so the unit names are
  # each distribution's own.
  Scenario: The Hyper-V key-value and volume snapshot units are shipped
    * Run SSH command: "units=$(systemctl list-unit-files --no-legend --type=service) || exit 1; for d in kvp vss; do grep -Eq '^(hv[-_]'$d'[-_]daemon|hyperv'$d'd)@?\.service' <<<$units || { echo missing Hyper-V $d unit; exit 1; }; done"
    * SSH command return code is "0"

  # open-vm-tools is an x86_64 only element. The unit is vmtoolsd.service or
  # open-vm-tools.service depending on the packaging.
  Scenario: The VMware guest tools unit is shipped on x86_64
    * Run SSH command: "[[ $(uname -m) == x86_64 ]] || exit 0; command -v vmtoolsd && { systemctl cat vmtoolsd.service >/dev/null 2>&1 || systemctl cat open-vm-tools.service >/dev/null; }"
    * SSH command return code is "0"

  # A stand-in flatpak records the call, so no window is opened.
  Scenario: The app chooser's software search opens Bazaar
    * Run SSH command: "d=$(mktemp -d) || exit 1; printf '#!/bin/sh\necho $*\n' >$d/flatpak; chmod +x $d/flatpak; out=$(PATH=$d:$PATH /usr/bin/gnome-software --search=application/x-foo); rm -rf $d; echo $out; [[ $out == 'run --command=bazaar-daemon io.github.kolunmi.Bazaar --search-for=foo' ]]"
    * SSH command return code is "0"

  # The rule is only needed while the kernel provides the PC speaker sound
  # driver.
  Scenario: The PC speaker cannot become the audio output
    * Run SSH command: "command -v modinfo >/dev/null || exit 1; modinfo snd_pcsp >/dev/null 2>&1 || exit 0; f=/usr/share/wireplumber/wireplumber.conf.d/51-disable-pcsp.conf; grep -q alsa_card.platform-pcspkr $f && grep -q 'device.disabled = true' $f"
    * SSH command return code is "0"

  Scenario: The umotd command is installed
    * Run SSH command: "command -v umotd"
    * SSH command return code is "0"

@common @security @dakota_only
Feature: Dakota boot hardening, swap and login security
  Checks the kernel lockdown, Secure Boot, kexec, swap, PAM and smart card
  settings Dakota ships. common_system_defaults.feature already checks that
  kexec is off, that zram0 is absent and that the swapfile is in use.

  Checks that depend on firmware skip where the guest does not have it: CI
  starts the kernel directly, without UEFI or the image's kernel arguments.

  Background:
    * Bluefin VM is booted and reachable over SSH

  Scenario: A signed image requests kernel lockdown and signs every module
    * This check needs "a signed image"
    * Run SSH command: "grep -Eq '^kargs *=.*[^a-z]lockdown=integrity[^a-z]' /usr/lib/bootc/kargs.d/20-lockdown.toml"
    * SSH command return code is "0"
    * Run SSH command: "cn=$(openssl x509 -inform DER -in /usr/lib/dakota/secure-boot/dakota-secure-boot.der -noout -subject -nameopt multiline | sed -n 's/^ *commonName *= *//p'); d=/usr/lib/modules/$(uname -r); total=$(find $d -type f -name '*.ko*' | wc -l); signed=$(find $d -type f -name '*.ko*' -print0 | xargs -0 -r -n 64 modinfo -F signer | grep -Fxc -e "$cn"); echo $signed of $total modules signed by $cn; [[ -n $cn && $total -gt 0 && $signed -eq $total ]]"
    * SSH command return code is "0"

  @vm_only
  Scenario: Kernel lockdown is active in integrity mode
    * This check needs "a signed image"
    * This check needs "UEFI boot"
    * Run SSH command: "grep -qw 'lockdown=integrity' /proc/cmdline"
    * SSH command return code is "0"
    * Run SSH command: "sudo -n cat /sys/kernel/security/lockdown"
    * SSH command output contains "[integrity]"

  Scenario: The Secure Boot command line tools can run
    * Run SSH command: "for b in mokutil efibootmgr; do p=$(command -v $b) || { echo missing $b; exit 1; }; libs=$(ldd $p) || exit 1; ! grep 'not found' <<<$libs || exit 1; $b --version || exit 1; done"
    * SSH command return code is "0"

  @vm_only
  Scenario: The Dakota key is enrolled when Secure Boot is on
    * This check needs "a signed image"
    * This check needs "Secure Boot"
    * Run SSH command: "sudo -n mokutil --test-key /usr/lib/dakota/secure-boot/dakota-secure-boot.der | grep -E 'already (enrolled|in db|in the built-in trusted keyring)'"
    * SSH command return code is "0"

  @vm_only
  Scenario: kexec is configured off and cannot be turned back on
    * Run SSH command: "grep -Eqx 'kernel.kexec_load_disabled *= *1' /usr/lib/sysctl.d/60-kexec-disable.conf"
    * SSH command return code is "0"
    * Run SSH command: "sudo -n true || exit 1; ! echo 0 | sudo -n tee /proc/sys/kernel/kexec_load_disabled >/dev/null 2>&1 && grep -qx 1 /proc/sys/kernel/kexec_load_disabled"
    * SSH command return code is "0"

  Scenario: The zram configuration is empty and the GNOME OS zswap generator is gone
    * Run SSH command: "conf=$(systemd-analyze cat-config systemd/zram-generator.conf) || exit 1; ! grep -E '^[[:space:]]*[^#;[:space:]]' <<<$conf"
    * SSH command return code is "0"
    * Run SSH command: "for f in /usr/lib/systemd/system-generators/zswap-generator /usr/lib/zswap-generator /usr/lib/sysctl.d/50-zswap.conf; do [[ ! -e $f ]] || { echo unexpected $f; exit 1; }; done"
    * SSH command return code is "0"

  @vm_only
  Scenario: The swapfile is private and is the only swap device
    * Run SSH command: "systemctl is-active var-swap-swapfile.swap"
    * SSH command output "is" "active"
    * Run SSH command: "sudo -n stat -c '%a %U' /var/swap/swapfile"
    * SSH command output "is" "600 root"
    * Run SSH command: "awk 'NR > 1 { print $1 }' /proc/swaps"
    * SSH command output "is" "/var/swap/swapfile"

  @vm_only
  Scenario: The memory reclaim settings for zswap are applied
    * Run SSH command: "cd /proc/sys/vm && echo $(cat swappiness watermark_scale_factor watermark_boost_factor)"
    * SSH command output "is" "100 200 0"

  Scenario: The image requests zswap at boot
    * Run SSH command: "for k in enabled=1 compressor=zstd max_pool_percent=20 shrinker_enabled=1; do grep -Eq '^[^#]*[^a-z]zswap[.]'$k'[^0-9a-z]' /usr/lib/bootc/kargs.d/20-zswap.toml || { echo missing zswap.$k; exit 1; }; done"
    * SSH command return code is "0"

  @vm_only
  Scenario: zswap is active with the requested settings
    * This check needs "UEFI boot"
    * Run SSH command: "cd /sys/module/zswap/parameters && echo $(sudo -n cat enabled compressor max_pool_percent shrinker_enabled)"
    * SSH command output "is" "Y zstd 20 Y"

  Scenario: The security key, fingerprint and keyring PAM modules can load
    * Run SSH command: "for m in pam_u2f pam_fprintd pam_oo7; do so=$(find /usr/lib /usr/lib64 -path '*/security/'$m.so 2>/dev/null | head -n1); [[ -n $so ]] || { echo missing $m.so; exit 1; }; libs=$(ldd $so 2>/dev/null) || exit 1; ! grep 'not found' <<<$libs || exit 1; done; command -v pamu2fcfg"
    * SSH command return code is "0"

  Scenario: Security keys stay opt-in for logins
    * Run SSH command: "grep -rl pam_u2f /etc/pam.d /usr/lib/pam.d; [[ $? -eq 1 ]]"
    * SSH command return code is "0"

  # A finger is offered first, but it never replaces the password.
  Scenario: A fingerprint is accepted with the password as a fallback
    * Run SSH command: "echo $(awk '$1 ~ /^-?auth$/ && $3 ~ /^pam_(fprintd|unix|deny)[.]so$/ { print $2, $3 }' /etc/pam.d/system-auth)"
    * SSH command output "is" "sufficient pam_fprintd.so sufficient pam_unix.so required pam_deny.so"

  # Without authinfo_unavail=done the login screen restarts the fingerprint
  # prompt every few seconds for users with no enrolled finger.
  Scenario: The fingerprint login stops when no finger is enrolled
    * Run SSH command: "grep -Eq '^auth[[:space:]]+[[][^]]*authinfo_unavail=done[^]]*[]][[:space:]]+pam_fprintd[.]so' /etc/pam.d/fingerprint-auth"
    * SSH command return code is "0"

  # Under include, a successful pam_unix ends the stack before pam_oo7 runs.
  Scenario: Changing a password also updates the login keyring
    * Run SSH command: "echo $(awk '$1 ~ /^-?password$/ { print $2, $3, $4 }' /etc/pam.d/passwd)"
    * SSH command output "is" "substack system-auth optional pam_oo7.so use_authtok"

  # Connects the way a Flatpak app does. The built-in trust tokens answer when no
  # card is present. The socket ships off, so it is stopped again afterwards.
  @vm_only
  Scenario: The smart card server for Flatpak apps answers a client
    * Run SSH command: "s=p11-kit-server; systemctl --user is-active -q $s.socket || trap 'systemctl --user stop '$s'.service '$s'.socket' EXIT; systemctl --user start $s.socket || exit 1; c=$(find /usr/lib /usr/lib64 -name p11-kit-client.so 2>/dev/null | head -n1); export P11_KIT_SERVER_ADDRESS=unix:path=$XDG_RUNTIME_DIR/p11-kit/pkcs11; timeout 20 p11-kit list-tokens --provider $c pkcs11:"
    * SSH command return code is "0"
    * SSH command output contains "token: "

  Scenario: The rule that hides the system image from file managers is valid
    * Run SSH command: "f=/usr/lib/udev/rules.d/90-hide-composefs-loop.rules; udevadm verify --no-style $f && grep -Eq '^[^#]*KERNEL==.loop[*].*ENV[{]UDISKS_IGNORE[}]=.1' $f"
    * SSH command return code is "0"

  @vm_only
  Scenario: The system image loop device is hidden from file managers
    * This check needs "an erofs loop device"
    * Run SSH command: "for d in $(losetup --noheadings --output NAME); do [[ $(sudo -n blkid -p -s TYPE -o value $d) == erofs ]] || continue; udevadm info --query=property --name=$d | grep -qx UDISKS_IGNORE=1 || { echo $d is visible; exit 1; }; done"
    * SSH command return code is "0"

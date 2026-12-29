# systemd-homed activation, LUKS, PAM, and separate /var storage require a
# booted VM; nested containers wedge systemd-homed in creating/inactive.
@common @dakota_only @vm_only
Feature: systemd-homed encrypted (LUKS) accounts on Dakota
  A homed account with LUKS storage keeps its home in an encrypted image
  file, /home/USER.home, with a btrfs file system inside. The account's
  password opens it, deactivation closes it, and it can be locked
  (suspended) while open. homed picks LUKS when no storage is given. Each
  scenario creates a throwaway account with a small image and removes it
  again when the scenario ends, pass or fail. A locked home is never read:
  its device is suspended, and a read would wait until it is unlocked.

  Background:
    * Bluefin VM is booted and reachable over SSH
    * systemd-homed test user "hm-enc" with password "Hm-Enc-6Rt3-qa58" is absent now and removed again when the scenario ends

  Scenario: A LUKS account records strong encryption and keeps its home in an image file
    * systemd-homed test user "hm-enc" is created with password "Hm-Enc-6Rt3-qa58" and homectl options "--storage=luks --disk-size=256M"
    * SSH command return code is "0"
    * Run SSH command: "sudo -n timeout 60 homectl inspect hm-enc | sed -n 's/^ *Storage: //p'"
    * SSH command output stripped "is" "luks (strong encryption)"
    * Run SSH command: "sudo -n timeout 60 homectl inspect hm-enc | sed -n 's/^ *Image Path: //p'"
    * SSH command output stripped "is" "/home/hm-enc.home"
    * Run SSH command: "sudo -n timeout 60 homectl inspect hm-enc | sed -n 's/^ *File System: //p'"
    * SSH command output stripped "is" "btrfs"
    * Run SSH command: "sudo -n test -f /home/hm-enc.home && echo present"
    * SSH command output stripped "is" "present"

  Scenario: Activating a LUKS account mounts its encrypted btrfs file system on the home directory
    * systemd-homed test user "hm-enc" is created with password "Hm-Enc-6Rt3-qa58" and homectl options "--storage=luks --disk-size=256M"
    * SSH command return code is "0"
    * homectl "activate" runs for systemd-homed test user "hm-enc" with password "Hm-Enc-6Rt3-qa58"
    * SSH command return code is "0"
    * Run SSH command: "sudo -n busctl --json=short call org.freedesktop.home1 /org/freedesktop/home1 org.freedesktop.home1.Manager GetHomeByName s hm-enc | jq -r '.data[1]'"
    * SSH command output stripped "is" "active"
    * Run SSH command: "findmnt -n -o FSTYPE --mountpoint /home/hm-enc"
    * SSH command output stripped "is" "btrfs"
    * Run SSH command: "findmnt -n -o SOURCE --mountpoint /home/hm-enc"
    * SSH command output stripped "is" "/dev/mapper/home-hm-enc[/hm-enc]"

  Scenario: A wrong password does not open a LUKS home
    * systemd-homed test user "hm-enc" is created with password "Hm-Enc-6Rt3-qa58" and homectl options "--storage=luks --disk-size=256M"
    * SSH command return code is "0"
    * Run SSH command: "sudo -n busctl --timeout=180 call org.freedesktop.home1 /org/freedesktop/home1 org.freedesktop.home1.Manager ActivateHome ss hm-enc '{"password":["not-the-password"]}' 2>&1"
    * Last command exits with non-zero status
    * SSH command output contains "Password for home hm-enc is incorrect or not sufficient for authentication"
    * Run SSH command: "sudo -n busctl --json=short call org.freedesktop.home1 /org/freedesktop/home1 org.freedesktop.home1.Manager GetHomeByName s hm-enc | jq -r '.data[1]'"
    * SSH command output stripped "is" "inactive"
    * Run SSH command: "findmnt -n --mountpoint /home/hm-enc; echo rc=$?"
    * SSH command output stripped "is" "rc=1"

  Scenario: Locking a LUKS home suspends its device and unlocking it with the password resumes it
    * systemd-homed test user "hm-enc" is created with password "Hm-Enc-6Rt3-qa58" and homectl options "--storage=luks --disk-size=256M"
    * SSH command return code is "0"
    * homectl "activate" runs for systemd-homed test user "hm-enc" with password "Hm-Enc-6Rt3-qa58"
    * SSH command return code is "0"
    * Run SSH command: "printf hm-enc-marker | sudo -n tee /home/hm-enc/hm-note.txt >/dev/null && echo written"
    * SSH command output stripped "is" "written"
    * Run SSH command: "sudo -n timeout 60 homectl lock hm-enc </dev/null 2>&1"
    * SSH command return code is "0"
    * Run SSH command: "sudo -n busctl --json=short call org.freedesktop.home1 /org/freedesktop/home1 org.freedesktop.home1.Manager GetHomeByName s hm-enc | jq -r '.data[1]'"
    * SSH command output stripped "is" "locked"
    * Run SSH command: "sudo -n dmsetup info -c 2>&1 | grep -E '^home-hm-enc '"
    * SSH command output contains "L-sw"
    * SSH command output contains "CRYPT-LUKS2-"
    * homectl "unlock" runs for systemd-homed test user "hm-enc" with password "Hm-Enc-6Rt3-qa58"
    * SSH command return code is "0"
    * Run SSH command: "sudo -n busctl --json=short call org.freedesktop.home1 /org/freedesktop/home1 org.freedesktop.home1.Manager GetHomeByName s hm-enc | jq -r '.data[1]'"
    * SSH command output stripped "is" "active"
    * Run SSH command: "sudo -n timeout 20 cat /home/hm-enc/hm-note.txt"
    * SSH command output stripped "is" "hm-enc-marker"

  Scenario: A file in a LUKS home is kept across deactivation and is not stored as plain text in the image
    * systemd-homed test user "hm-enc" is created with password "Hm-Enc-6Rt3-qa58" and homectl options "--storage=luks --disk-size=256M"
    * SSH command return code is "0"
    * homectl "activate" runs for systemd-homed test user "hm-enc" with password "Hm-Enc-6Rt3-qa58"
    * SSH command return code is "0"
    * Run SSH command: "printf hm-enc-marker | sudo -n tee /home/hm-enc/hm-note.txt >/dev/null && sudo -n sync && echo written"
    * SSH command output stripped "is" "written"
    * Run SSH command: "sudo -n timeout 120 homectl deactivate hm-enc </dev/null 2>&1"
    * SSH command return code is "0"
    * Run SSH command: "findmnt -n --mountpoint /home/hm-enc; echo rc=$?"
    * SSH command output stripped "is" "rc=1"
    * Run SSH command: "sudo -n grep -q hm-enc-marker /home/hm-enc.home; echo rc=$?"
    * SSH command output stripped "is" "rc=1"
    * homectl "activate" runs for systemd-homed test user "hm-enc" with password "Hm-Enc-6Rt3-qa58"
    * SSH command return code is "0"
    * Run SSH command: "sudo -n cat /home/hm-enc/hm-note.txt"
    * SSH command output stripped "is" "hm-enc-marker"

  Scenario: Removing a LUKS account removes its image file and its record
    * systemd-homed test user "hm-enc" is created with password "Hm-Enc-6Rt3-qa58" and homectl options "--storage=luks --disk-size=256M"
    * SSH command return code is "0"
    * Run SSH command: "sudo -n test -f /home/hm-enc.home && echo present"
    * SSH command output stripped "is" "present"
    * Run SSH command: "sudo -n timeout 120 homectl remove hm-enc </dev/null 2>&1"
    * SSH command return code is "0"
    * Run SSH command: "sudo -n test -e /home/hm-enc.home; echo rc=$?"
    * SSH command output stripped "is" "rc=1"
    * Run SSH command: "sudo -n busctl call org.freedesktop.home1 /org/freedesktop/home1 org.freedesktop.home1.Manager GetHomeByName s hm-enc 2>&1"
    * Last command exits with non-zero status
    * SSH command output contains "No home for user hm-enc known"

  Scenario: With no storage given, homed makes an encrypted LUKS home
    * systemd-homed test user "hm-enc" is created with password "Hm-Enc-6Rt3-qa58" and homectl options "--disk-size=512M"
    * SSH command return code is "0"
    * Run SSH command: "sudo -n timeout 60 homectl inspect hm-enc | sed -n 's/^ *Storage: //p'"
    * SSH command output stripped "is" "luks (strong encryption)"
    * Run SSH command: "sudo -n timeout 60 homectl inspect hm-enc | sed -n 's/^ *Image Path: //p'"
    * SSH command output stripped "is" "/home/hm-enc.home"

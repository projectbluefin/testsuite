@developer_suite @dakota_only @plain_ssh
Feature: Dakota developer tools
  Exercise the command-line tools on the guest without a terminal or a container pull.

  Scenario: Podman lists the user's containers
    * Run SSH command: "podman ps --all"
    * SSH command return code is "0"

  Scenario: Distrobox reports its version
    * Run SSH command: "distrobox --version"
    * SSH command return code is "0"
    * SSH command output is not empty

  # CI masks brew-setup.service, so the archive is still packed.
  Scenario: Homebrew ships its archive and setup service
    * Run SSH command: "test -s /usr/share/homebrew.tar.zst && test -s /usr/lib/systemd/system/brew-setup.service"
    * SSH command return code is "0"

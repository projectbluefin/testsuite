@dakota_only
Feature: Dakota virtualization stack
  Dakota ships libvirt, QEMU and their helpers so people can run virtual
  machines. Every libvirt unit is off until something asks for it, so each
  scenario starts what it needs and puts the machine back as it found it.

  @plain_ssh
  Scenario: Every modular libvirt daemon starts and answers
    * Dakota virtualization: the modular libvirt daemons start and answer queries

  @plain_ssh
  Scenario: Virtual machines run as the unprivileged qemu user
    * Dakota virtualization: a test virtual machine runs as qemu:qemu

  @plain_ssh
  Scenario: The libvirt group manages virtual machines without a password
    * Dakota virtualization: polkit lets only libvirt group members manage virtual machines

  @plain_ssh
  Scenario: Folder sharing and virtual TPM helpers run
    * Dakota virtualization: virtiofsd and swtpm run

  @plain_ssh
  Scenario: Stored libvirt secrets get an encryption key
    * Dakota virtualization: the secret daemon starts with its encryption key

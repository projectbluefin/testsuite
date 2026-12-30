@security @apparmor @dakota_only @vm_only
Feature: Dakota container confinement and compatibility with older boxes

  Background:
    * Require a Dakota VM for the container checks
    * Bluefin VM is booted and reachable over SSH
    * Monitor AppArmor denials through container cleanup

  Scenario: Podman reports AppArmor enabled and SELinux disabled
    * Rootful Podman reports the Dakota security settings

  Scenario: Rootful builds work with Dakota's hooks and runs enforce the default profile
    * Build a local probe with Dakota's Podman hooks installed
    * Rootful Podman runs the probe under an enforced containers-default profile
    * Rootful Podman honors the explicit AppArmor opt-out

  Scenario: A saved SELinux bind mount is removed only at container start
    * Build a local probe with Dakota's Podman hooks installed
    * A legacy container starts without its saved SELinux mount

  @requires_cached_image
  Scenario: Rootless Podman runs unconfined without user namespace denials
    * Rootless Podman runs "registry.fedoraproject.org/fedora-toolbox:latest" unconfined

  @requires_cached_image
  Scenario: A rootless Distrobox runs unconfined without user namespace denials
    * Distrobox runs "registry.fedoraproject.org/fedora-toolbox:latest" unconfined

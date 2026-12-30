@dakota_only
Feature: Dakota Distrobox and Podman workflows
  Dakota ships Distrobox 2 and Podman so people can build and use containers.
  Each scenario removes what it creates, also when it fails.

  @plain_ssh
  Scenario: Distrobox 2 is installed and keeps the version 1 command names
    * Dakota containers: Distrobox 2 and its version 1 command names are installed

  @plain_ssh
  Scenario: A user builds and runs an image with rootless Podman
    * Dakota containers: rootless Podman builds an image and runs it

  @plain_ssh
  Scenario: An administrator builds and runs an image with rootful Podman
    * Dakota containers: rootful Podman builds an image and runs it

  # Skips until the image is in the SSH user's Podman store (#501).
  @plain_ssh @requires_cached_image
  Scenario: A Distrobox box can be created, entered and export a program
    * Dakota containers: a box from "registry.fedoraproject.org/fedora-toolbox:latest" can be entered and export a program

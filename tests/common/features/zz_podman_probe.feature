@common @bluefin
Feature: podman probe on the booted image (throwaway spike, not for merge)
  Records, for package TS-05, what podman really does for the test user on
  Dakota and Utah: its version, podman info and the facts a corrected
  common_container.feature would pin, the containers configuration files,
  the user and system podman units as found, podman run with a root
  filesystem built from files already on the machine, podman --remote with
  the user socket off and on, distrobox, and how long each step took. It
  uses no network and pulls no image. The file name sorts last, so the
  podman socket scenario of common_portals.feature has already run; the
  record shows from the journal who started the user socket and when. It
  puts the user socket back as found, removes its own temporary root
  filesystems and shows that no image or container was left. It writes
  podman-probe.txt beside results/results.json in the uploaded results and
  prints it to the job log. Its one step never fails, so the scenario
  passes whenever it ran.

  Scenario: Record what podman does for the test user on the booted image
    * the podman probe records podman, its storage, its user socket and distrobox

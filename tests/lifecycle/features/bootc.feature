@lifecycle @bluefin
Feature: bootc upgrade and rollback lifecycle
  Validates that atomic updates via bootc work correctly on Bluefin.
  Tests the most critical user journey: upgrade, verify, rollback.
  Runner: plain SSH behave (no qecore — no GUI interaction needed).

  # Requires: a second image tag to upgrade TO (pinned digest or test tag).
  # Requires: VM reboot capability (virtctl restart or guest systemctl reboot).
  # See QA-REVIEW.md Epic E06 for full design.

  Background:
    * Bluefin VM is booted and reachable over SSH

  @lifecycle @status
  Scenario: bootc status shows expected image and is not dirty
    * Run SSH command: "sudo bootc status --format=json"
    * SSH command return code is "0"
    * Capture booted image digest for rollback verification

  # @composefs_only: runs where e2e.yml installed the image with
  # --composefs-backend (dakota). The upgrade and rollback checks read the
  # composefs deployment id, so prove bootc reports one (#1768).
  @lifecycle @status @composefs_only
  Scenario: bootc status reports a composefs deployment
    * Run SSH command: "sudo bootc status --format=json"
    * SSH command return code is "0"
    * Booted deployment is composefs-native
    * bootc status image digest is a valid sha256

  # Settled-deployment barrier ensures the staged-deployment writer and
  # early-boot finalization have completed before mutating pin state.
  # @ostree_only: pinning is `ostree admin pin`; bootc has no pin command and a
  # composefs deployment has no ostree deployment to pin (#1215).
  @lifecycle @pin @ostree_only
  Scenario: bootc can pin and unpin the current deployment
    * Bluefin VM is booted and reachable over SSH
    * Deployment is settled
    # bootc has no pin subcommand; pinning is ostree's (`ostree admin pin`),
    # and bootc status reports it as booted.pinned. Index 0 is the first
    # deployment, which is the booted one once the deployment is settled.
    * Run SSH command: "sudo ostree admin pin 0"
    * SSH command return code is "0"
    * Run SSH command: "sudo bootc status --format=json"
    * bootc status shows deployment is pinned
    * Run SSH command: "sudo ostree admin pin --unpin 0"
    * SSH command return code is "0"
    * Run SSH command: "sudo bootc status --format=json"
    * bootc status shows deployment is not pinned

  @lifecycle @upgrade
  Scenario: bootc upgrade stages a new deployment
    # Needs: target image with a different digest than the currently booted one.
    * VM is restored to the pre-upgrade baseline deployment
    * Capture booted image digest for rollback verification
    * Run long SSH command: "sudo bootc upgrade"
    * SSH command return code is "0"
    * bootc upgrade output indicates image was staged
    * Run SSH command: "sudo bootc status --format=json"
    * Staged deployment is present in bootc status

  @lifecycle @upgrade @reboot
  Scenario: VM boots into upgraded deployment after reboot
    * VM is restored to the pre-upgrade baseline deployment
    * Capture booted image digest for rollback verification
    * Run long SSH command: "sudo bootc upgrade"
    * SSH command return code is "0"
    * bootc upgrade output indicates image was staged
    * Run SSH command: "sudo bootc status --format=json"
    * Capture staged image digest as upgrade target
    * Reboot VM and wait for SSH
    * Run SSH command: "sudo bootc status --format=json"
    * Active deployment matches upgrade target digest

  @lifecycle @rollback
  Scenario: bootc rollback reverts to previous deployment
    * VM is restored to the pre-upgrade baseline deployment
    * Capture booted image digest for rollback verification
    * Run long SSH command: "sudo bootc upgrade"
    * SSH command return code is "0"
    * bootc upgrade output indicates image was staged
    * Run SSH command: "sudo bootc status --format=json"
    * Capture staged image digest as upgrade target
    * Reboot VM and wait for SSH
    * Run SSH command: "sudo bootc status --format=json"
    * Active deployment matches upgrade target digest
    * Run SSH command: "sudo bootc rollback"
    * SSH command return code is "0"
    * Reboot VM and wait for SSH
    * Run SSH command: "sudo bootc status --format=json"
    * Active deployment matches original image digest

  @lifecycle @etc_merge
  Scenario: /etc customizations survive upgrade
    # Write a sentinel, upgrade, reboot, verify file survives AND digest changed.
    * VM is restored to the pre-upgrade baseline deployment
    * Capture booted image digest for rollback verification
    * Run SSH command: "echo 'testsuite-marker' | sudo tee /etc/bluefin-test-marker"
    * Run long SSH command: "sudo bootc upgrade"
    * SSH command return code is "0"
    * bootc upgrade output indicates image was staged
    * Run SSH command: "sudo bootc status --format=json"
    * Staged deployment is present in bootc status
    * Capture staged image digest as upgrade target
    * Reboot VM and wait for SSH
    * Run SSH command: "cat /etc/bluefin-test-marker"
    * SSH command output "is" "testsuite-marker"
    * Run SSH command: "sudo bootc status --format=json"
    * Active deployment matches upgrade target digest

  # @ostree_only: `ostree admin status` lists ostree deployments only; on
  # composefs the same booted + rollback pair is checked through bootc status by
  # the rollback scenarios (#1215).
  @lifecycle @ostree @ostree_only
  Scenario: ostree admin status reports at least two deployments after upgrade
    # Run after an upgrade + reboot so both booted and rollback deployments are present.
    * VM is restored to the pre-upgrade baseline deployment
    * Run long SSH command: "sudo bootc upgrade"
    * SSH command return code is "0"
    * bootc upgrade output indicates image was staged
    * Reboot VM and wait for SSH
    * Run SSH command: "ostree admin status"
    * SSH command return code is "0"
    * ostree status shows two deployments

  @lifecycle @upgrade @version
  Scenario: os-release version changes are tracked after upgrade
    * VM is restored to the pre-upgrade baseline deployment
    * Capture booted image digest for rollback verification
    * Capture current os-release VERSION_ID via SSH
    * Run long SSH command: "sudo bootc upgrade"
    * SSH command return code is "0"
    * bootc upgrade output indicates image was staged
    * Run SSH command: "sudo bootc status --format=json"
    * Capture staged image digest as upgrade target
    * Reboot VM and wait for SSH
    * Capture current os-release VERSION_ID via SSH
    * os-release VERSION_ID is tracked across upgrade
    * Run SSH command: "sudo bootc status --format=json"
    * Active deployment matches upgrade target digest
    * bootc status image reference starts with "ghcr.io/"

  @lifecycle @status @version
  Scenario: bootc status shows image reference format is valid
    * Run SSH command: "sudo bootc status --format=json"
    * SSH command return code is "0"
    * bootc status image reference starts with "ghcr.io/"
    * bootc status image digest is a valid sha256
    * Capture current os-release VERSION_ID via SSH
    * Captured VERSION_ID is a valid Fedora version number

  @lifecycle @status @version
  Scenario: Bluefin version is tracked in os-release
    * Run SSH command: "cat /etc/os-release"
    * SSH command return code is "0"
    * os-release reports Bluefin identity

  @lifecycle @upgrade @idempotent
  Scenario: bootc upgrade is idempotent when already at latest
    * Run long SSH command: "sudo bootc upgrade"
    * SSH command return code is "0"
    * If bootc upgrade output indicates image was staged, reboot VM and wait for SSH
    * Run long SSH command: "sudo bootc upgrade"
    * SSH command return code is "0"
    * Run SSH command: "sudo bootc status --format=json"
    * No staged deployment is present in bootc status

  # Needs an alternate image: runs only when MIGRATION_TARGET (the e2e.yml
  # migration-target input) names one, and never in a TARGET_IMAGE run. See
  # bootc_switch_skip_reason() in environment.py (#1768).
  @lifecycle @switch
  Scenario: bootc switch boots an alternate image and rollback returns
    * VM is restored to the pre-upgrade baseline deployment
    * Capture booted image digest for rollback verification
    * Switch to migration target
    * SSH command return code is "0"
    * Run SSH command: "sudo bootc status --format=json"
    * Staged deployment tracks the migration target
    * Capture staged image digest as upgrade target
    * Reboot VM and wait for SSH
    * Run SSH command: "sudo bootc status --format=json"
    * Active deployment matches upgrade target digest
    * Active deployment tracks the migration target
    * bootc status rollback deployment matches original image digest
    * Run SSH command: "sudo bootc rollback"
    * SSH command return code is "0"
    * Reboot VM and wait for SSH
    * Run SSH command: "sudo bootc status --format=json"
    * Active deployment matches original image digest
    * Discard the switched deployment left by the rollback

  @lifecycle @autoupdate
  Scenario: Auto-update timer is present and not masked
    * Bluefin VM is booted and reachable over SSH
    # uupd.timer is checked by its symlink: composefs runs mask it at boot.
    * Run SSH command: "systemctl list-timers --all --no-pager | grep -q 'bootc\|ostree' || { test -e /etc/systemd/system/timers.target.wants/uupd.timer && test $(readlink -f /etc/systemd/system/uupd.timer) != /dev/null; }"
    * SSH command return code is "0"

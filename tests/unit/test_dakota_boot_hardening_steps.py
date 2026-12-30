"""Unit tests for tests/common/features/steps/dakota_boot_hardening_steps.py.

The SSH transport is stubbed. The PR VM check runs the scenarios on dakota:testing.
"""
import re
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from tests.common.features.steps import dakota_boot_hardening_steps as m

FEATURE = Path(__file__).parents[1] / "common/features/dakota_boot_hardening.feature"


def _check(output, rc, capability="UEFI boot"):
    context = MagicMock()
    with patch.object(m, "run_ssh", return_value=(output, rc)):
        m.check_needs_capability(context, capability)
    return context.scenario.skip


def test_runs_when_the_guest_has_the_capability():
    _check("", 0).assert_not_called()


def test_skips_with_the_reason_when_the_capability_is_absent():
    skip = _check("", 1)
    skip.assert_called_once()
    assert "UEFI boot" in skip.call_args.args[0]


@pytest.mark.parametrize("rc", [2, 127, 255])
def test_a_broken_probe_fails_instead_of_skipping(rc):
    with pytest.raises(AssertionError, match=f"exited {rc}"):
        _check("boom", rc)


def test_feature_uses_only_known_capabilities():
    used = set(re.findall(r'This check needs "([^"]+)"', FEATURE.read_text()))
    assert used == set(m.CAPABILITIES)

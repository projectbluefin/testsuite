"""The auto-update scenario must fail for a masked or missing uupd.timer."""

import re
import subprocess
from pathlib import Path

import pytest

FEATURE = Path(__file__).resolve().parents[1] / "lifecycle/features/bootc.feature"


def _uupd_check() -> str:
    text = FEATURE.read_text()
    scenario = text.split("Scenario: Auto-update timer is present and not masked", 1)[1]
    command = re.search(r'\* Run SSH command: "(.*)"', scenario).group(1)
    return command.split("||", 1)[1]


@pytest.mark.parametrize(
    "state, passes",
    [("enabled", True), ("not_enabled", False), ("masked", False), ("not_shipped", False)],
)
def test_uupd_timer_check(tmp_path, state, passes):
    etc = tmp_path / "etc/systemd/system"
    wants = etc / "timers.target.wants"
    unit = tmp_path / "usr/lib/systemd/system/uupd.timer"
    wants.mkdir(parents=True)
    unit.parent.mkdir(parents=True)
    if state != "not_shipped":
        unit.write_text("[Timer]\n")
    if state != "not_enabled":
        (wants / "uupd.timer").symlink_to(unit)
    if state == "masked":
        (etc / "uupd.timer").symlink_to("/dev/null")
    command = _uupd_check().replace("/etc/systemd/system", str(etc))
    result = subprocess.run(["bash", "-c", command], check=False)
    assert (result.returncode == 0) is passes

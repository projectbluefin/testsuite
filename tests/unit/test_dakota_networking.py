"""Run the polkit scenario's actual SSH steps against a simulated guest journal."""

import os
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace

import pytest
from behave import step_registry
from behave.parser import parse_file

from tests.shared import ssh_steps


@pytest.mark.parametrize("record, expected", [
    ("Loaded 50-network.rules", 0),
    ("Syntax error in 50-network.rules", 1),
    ("Error in /etc/polkit-1/rules.d/50-network.rules", 1),
    ("Error in another.rules", 0),
])
def test_networkmanager_polkit_rules(tmp_path, monkeypatch, record, expected):
    path = Path(__file__).resolve().parents[1] / "common/features/dakota_networking.feature"
    feature = parse_file(str(path))
    scenario = next(s for s in feature.scenarios if s.name.startswith("NetworkManager polkit rules"))
    for name, output in {
        "pkaction": "",
        "systemctl": "",
        "sudo": """if [[ $2 == grep ]]; then
    echo /etc/polkit-1/rules.d/50-network.rules
else
    echo 'Started polkitd'
    echo "$RECORD"
fi""",
    }.items():
        executable = tmp_path / name
        executable.write_text(f"#!/bin/bash\n{output}\n")
        executable.chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path}:{os.environ['PATH']}")
    monkeypatch.setenv("RECORD", record)
    monkeypatch.setattr(ssh_steps, "_is_local_target", lambda context: True)
    context = SimpleNamespace(use_with_user_mode=nullcontext)
    command, assertion = scenario.steps
    step_registry.registry.find_match(command).run(context)
    assert context.ssh_rc == expected, context.last_ssh_result
    check = step_registry.registry.find_match(assertion)
    if expected:
        with pytest.raises(AssertionError, match="bad rule"):
            check.run(context)
    else:
        check.run(context)

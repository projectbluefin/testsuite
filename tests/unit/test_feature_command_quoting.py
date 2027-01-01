"""Reject escaped double quotes that Gherkin passes through to the shell."""

import re
from pathlib import Path

TESTS = Path(__file__).resolve().parents[1]
COMMAND = re.compile(
    r'^\s*(?:\*|Given|When|Then|And|But)\s+Run (?:.* )?'
    r'(?:SSH command|command on VM): "(.*)"\s*$'
)
ANSI_C_QUOTED = re.compile(r"\$'(?:[^'\\]|\\.)*'")


def test_feature_commands_do_not_escape_double_quotes():
    violations = []
    for path in sorted(TESTS.glob("*/features/**/*.feature")):
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            match = COMMAND.match(line)
            # Bash resolves escaped quotes inside ANSI-C strings.
            if match and r'\"' in ANSI_C_QUOTED.sub("", match[1]):
                violations.append(f"{path.relative_to(TESTS)}:{number}")

    assert not violations, r'Use a bare " instead of \" in: ' + ", ".join(violations)

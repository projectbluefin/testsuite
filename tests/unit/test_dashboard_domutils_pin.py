"""The dashboard lockfile must not resolve a vulnerable domutils."""

import json
from pathlib import Path

LOCK = Path(__file__).resolve().parents[2] / "dashboard" / "package-lock.json"


def test_domutils_is_patched():
    packages = json.loads(LOCK.read_text())["packages"]
    versions = [
        meta["version"]
        for path, meta in packages.items()
        if path.endswith("node_modules/domutils")
    ]
    for version in versions:
        # GHSA-42h4-gpjh-8xhf and related advisories cover every release <= 4.0.2.
        assert tuple(int(part) for part in version.split(".")[:3]) >= (4, 1, 0), version

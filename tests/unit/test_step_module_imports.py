"""Behave modules must import in the guest and the PR dry-run container.

``.github/actions/gnome-e2e/action.yml`` stages ``tests/<suite>``,
``tests/shared`` and ``tests/__init__.py`` into the guest, and
``pr-validate.yml``'s dry-run container installs only behave, qecore, dogtail
and selenium. A step module that imports ``scripts.*`` or PyYAML at module
scope therefore fails to load there, and behave reports every step it defines
as undefined (#1433). Options needed only by one code path belong inside the
function that uses them.
"""

from __future__ import annotations

import ast
from pathlib import Path

REPO = Path(__file__).parents[2]
BEHAVE_MODULES = sorted((REPO / "tests").glob("*/features/**/*.py"))
FORBIDDEN = {"scripts", "yaml"}


def _module_scope_imports(path: Path) -> set[str]:
    """Top-level (non-lazy) imports of ``path``, by root module name."""
    found: set[str] = set()
    for node in ast.parse(path.read_text()).body:
        if isinstance(node, ast.Import):
            found.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            found.add(node.module.split(".")[0])
    return found


def test_behave_modules_avoid_guest_only_imports():
    assert BEHAVE_MODULES, "no behave modules found — check the glob"
    offenders = {
        str(path.relative_to(REPO)): sorted(FORBIDDEN & _module_scope_imports(path))
        for path in BEHAVE_MODULES
        if FORBIDDEN & _module_scope_imports(path)
    }
    assert not offenders, (
        "these behave modules import modules the guest/dry-run container does "
        f"not provide at load time: {offenders}"
    )

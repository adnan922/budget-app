"""AST-level enforcement of ARCHITECTURE.md Section 5 module boundaries."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

APP_DIR = Path(__file__).resolve().parent.parent / "app"

ALLOWED_DEPS: dict[str, set[str]] = {
    "platform": set(),
    "ledger": {"platform"},
    "auth": {"platform"},
    "recurring": {"platform", "ledger"},
    "backup": {"platform", "ledger"},
    "web": {"platform", "ledger", "recurring", "auth", "backup"},
}


def _imported_app_targets(py_file: Path) -> list[str]:
    tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
    targets: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name.startswith("app."):
                    targets.append(alias.name)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module and node.module.startswith("app."):
            targets.append(node.module)
    return targets


@pytest.mark.unit
def test_module_dependency_direction_and_public_interface_only() -> None:
    violations: list[str] = []
    for module_name, allowed in ALLOWED_DEPS.items():
        mod_dir = APP_DIR / module_name
        assert mod_dir.is_dir(), f"Missing module directory: {mod_dir}"
        for py_file in sorted(mod_dir.rglob("*.py")):
            rel = py_file.relative_to(APP_DIR.parent)
            for target in _imported_app_targets(py_file):
                parts = target.split(".")
                if len(parts) < 2:
                    continue
                target_mod = parts[1]
                if target_mod == module_name:
                    continue
                if target_mod == "main":
                    violations.append(f"{rel}: must not import composition root '{target}'")
                    continue
                if target_mod not in allowed:
                    violations.append(f"{rel}: forbidden dependency '{module_name}' -> '{target_mod}' ({target})")
                    continue
                if len(parts) > 2:
                    violations.append(f"{rel}: must import from public 'app.{target_mod}', not internal '{target}'")
    assert not violations, "Module boundary violations:\n" + "\n".join(violations)

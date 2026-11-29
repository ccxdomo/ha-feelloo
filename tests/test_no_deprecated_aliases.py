"""Guard against deprecated Home Assistant import aliases.

Runs with stdlib only (ast, pathlib, sys) — no Home Assistant install,
no pytest, no network. Exit 0 when clean, exit 1 with actionable
messages otherwise. Also compatible with pytest if available.

Usage: python3 tests/test_no_deprecated_aliases.py  (from repo root)
"""

from __future__ import annotations

import ast
import sys
from pathlib import Path

COMPONENT_DIR = Path(__file__).resolve().parent.parent / "custom_components" / "feelloo"

# Exact deprecated module paths that must never be imported from.
# To extend: append an entry + one-line reason + the HA version that
# removes it.
DENY_LIST = [
    # Deprecated alias shim; removed in HA 2027.6 (audit 049, research.md §1)
    "homeassistant.components.device_tracker.config_entry",
]


def find_violations() -> list[str]:
    """Return a human-readable message for every forbidden import."""
    violations: list[str] = []
    for py_file in sorted(COMPONENT_DIR.rglob("*.py")):
        if "__pycache__" in py_file.parts:
            continue
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                targets = [alias.name for alias in node.names]
            elif (
                isinstance(node, ast.ImportFrom)
                and isinstance(node.module, str)
                and node.module.startswith("homeassistant")
            ):
                targets = [node.module]
            else:
                continue
            for target in targets:
                if not target.startswith("homeassistant"):
                    continue
                # R1: any <X>.config_entry shim is a deprecated alias.
                parts = target.split(".")
                if (
                    len(parts) >= 4
                    and parts[0] == "homeassistant"
                    and parts[1] == "components"
                    and parts[-1] == "config_entry"
                ) or target in DENY_LIST:  # R2
                    line = getattr(node, "lineno", 0)
                    violations.append(
                        f"{py_file}:{line}: deprecated alias import "
                        f"'{target}' — import from the component's public "
                        f"__init__ instead "
                        f"(e.g. 'from {target.rsplit('.', 1)[0]} import ...')"
                    )
    return violations


def test_no_deprecated_aliases() -> None:
    assert not find_violations(), "Deprecated HA aliases found:\n" + "\n".join(
        find_violations()
    )


if __name__ == "__main__":
    problems = find_violations()
    if problems:
        print("FAIL: deprecated Home Assistant alias imports detected:")
        for problem in problems:
            print(f"  {problem}")
        sys.exit(1)
    print("OK: no deprecated Home Assistant alias imports in custom_components/feelloo")

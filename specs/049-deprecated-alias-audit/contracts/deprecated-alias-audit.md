# Contract 049 — Deprecated Alias Fix & Import Audit (BINDING)

**Repo:** `ha-feelloo` (HACS custom component), branch `main`, pinned at commit `1ac23fb` (v1.9.1).
**Target release:** 1.9.2.
**Status:** BINDING for Coder and Reviewer. Any deviation must be justified in writing and approved by the orchestrator before implementation.
**Evidence base:** `research.md` (HA Core 2026.11.3 source audit, verified 2026-11-29). The audit result is frozen: **one deprecated import** (`device_tracker.py:10`), **zero others**; one advisory (`FlowResult`) that is out of scope.

---

## 1. Scope

**In scope**
- The one-line import fix in `device_tracker.py` (§2).
- The regression guard file `tests/test_no_deprecated_aliases.py` (§5).
- The version bump in `manifest.json` (§4).
- Spec artifacts in `specs/049-deprecated-alias-audit/`.

**Out of scope / must NOT change**
- Any behavior: entity classes, unique_ids, states, attributes, coordinator logic, config flow, translations, services.
- `config_flow.py` (the `FlowResult` annotation stays; advisory §3 of research.md is a separate, optional item).
- `hacs.json` (proven no-need: no version field, no minimum-HA change).
- Any import reordering/linting sweep beyond the single line in §2.
- CI/GitHub Actions, test frameworks, dependencies of any kind.

## 2. The fix (exact)

`custom_components/feelloo/device_tracker.py`, line 10, current:

```python
from homeassistant.components.device_tracker.config_entry import TrackerEntity
```

replaced by:

```python
from homeassistant.components.device_tracker import TrackerEntity
```

**Constraints (all binding):**
- This is the **only** source-file diff. Line 9 (`from homeassistant.components.device_tracker import SourceType`) is left exactly as-is; do NOT merge the two imports into one line (the two-line same-module import is acceptable; the priority is a minimal, obvious diff).
- No other line of any `custom_components/feelloo/*.py` file changes. The resulting diff against `1ac23fb` in `custom_components/` is **exactly one line** (plus the `manifest.json` version digit and the new `tests/` file).
- Behavior identity is guaranteed by the audit: the aliased symbol and the public symbol are the same class (`research.md §1`).

## 3. Version & release

- `custom_components/feelloo/manifest.json`: `"version": "1.9.1"` → `"1.9.2"`. No other key changes.
- `hacs.json`: **unchanged**.
- READMEs: no version references exist; a changelog line is optional. If added, add to BOTH README.md and README_FR.md, one line each.
- Commit (conventional, repo style): `fix: import TrackerEntity from its public module (HA 2027.6 alias removal)`.
- Tag: `v1.9.2`.

## 4. What the audit freezes (no second fix hidden in this one)

- The `research.md §2` table is the complete `homeassistant.*` import inventory at `1ac23fb`. The Coder must not "fix" anything else — in particular:
  - `config_flow.py` `FlowResult` annotations stay as they are (public, non-deprecated; tidy-up is a separate decision).
  - No deprecated `SUPPORT_*`/`ATTR_*`/legacy-platform symbols exist in the component (audit-frozen); nothing to sweep.
- If the Coder discovers an import NOT in the table, they stop and report it; they do not silently fix it in this release.

## 5. Regression guard — design (binding)

**Decision: INTRODUCE the minimal guard.** Rationale: the failure mode is a static import path; the guard needs only stdlib `ast`; it runs on the dev host (no HA install, no pytest, no network); it never ships to HACS users (`content_in_root: false`); and it converts a silent-2027.6-bomb into a pre-release check command. Cost is one small file; benefit is blocking the exact regression class permanently. The alternative (release checklist only) depends on human memory and was rejected for a repo whose spec history shows versioned, reviewable artifacts.

**File:** `tests/test_no_deprecated_aliases.py` (new, top-level `tests/` directory).

**Behavior (all binding):**
1. Stdlib only: `ast`, `pathlib`, `sys`. Must run as `python3 tests/test_no_deprecated_aliases.py` from the repo root (or via its own path resolution) and exit `0` when clean, `1` with a clear per-violation message when not. Also pytest-compatible: plain `test_*` functions with asserts and no pytest import.
2. Walks every `custom_components/feelloo/*.py` file (no `__pycache__`), parses with `ast.parse`, and inspects every `ImportFrom` / `Import` node whose module starts with `homeassistant`.
3. **Deny rules:**
   - **R1 (module-family rule):** fail on any import from `homeassistant.components.<X>.config_entry` for any `<X>` — this is the known deprecated-alias shim family (device_tracker audit, `research.md §1`).
   - **R2 (deny-list rule):** fail on any import from an explicit deny-list of exact module paths; seeded with `homeassistant.components.device_tracker.config_entry`. The list is a module-level constant with a comment explaining how to extend it (new entry + one-line reason + HA removal version when known).
4. Failure messages include file, line, the offending module path, and the fix hint (import from the component's public `__init__`).
5. The guard must **fail on the pre-fix tree** (a `git stash`/pre-state sanity the Coder verifies once) and **pass on the fixed tree** — this self-test is part of the acceptance criteria, recorded in `verification.md`.
6. No changes to any packaging metadata; `tests/` must not be referenced from `custom_components/`.

## 6. Verification

Per `verification.md`: static checks (py_compile, guard, greps) + owner live matrix (HACS update, restart, warning absent, behavior identical, version 1.9.2). All matrix rows must PASS before release tagging; the live rows are executed by the owner on 2026.11.3.

## 7. Data safety

No destructive or irreversible operations anywhere in this spec: one import path change, one version digit, one new pure-stdlib file. Nothing touches credentials, `entry.data`/`entry.options`, the Feelloo cloud account, or HA state.

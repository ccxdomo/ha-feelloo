# Spec 049 — ha-feelloo: Deprecated Alias Fix & Import Audit

**Component:** `custom_components/feelloo/` (HACS custom component), version 1.9.1 → 1.9.2
**Repo:** `ha-feelloo`, pinned at commit `1ac23fb`, remote `ccxdomo/ha-feelloo`
**HA version in scope:** Home Assistant Core **2026.11.3** (the version that produced the warning)
**Style:** follows specs 047/048 artifact layout, scaled down to the size of this fix.

## 1. Problem

Home Assistant Core 2026.11.3 logs the following warning at integration setup:

```
The deprecated alias TrackerEntity was used from feelloo. It will be removed in HA Core 2027.6.
Use homeassistant.components.device_tracker.TrackerEntity instead, please report it to the
author of the 'feelloo' custom integration
```

(raise site: `homeassistant/helpers/deprecation.py:297`.)

**Root cause (verified, PROUVE):** `custom_components/feelloo/device_tracker.py:10` imports
`TrackerEntity` from `homeassistant.components.device_tracker.config_entry` — an internal
module that HA Core 2026.11.3 keeps only as a deprecated-alias compatibility layer
(`_DEPRECATED_TrackerEntity = DeprecatedAlias(..., "homeassistant.components.device_tracker.TrackerEntity", "2027.6")`).
If nothing changes, the integration **breaks at HA Core 2027.6** when the alias is removed.

The class `FeellooDeviceTracker(CoordinatorEntity, TrackerEntity)` (`device_tracker.py:56`)
uses only `TrackerEntity`'s public entity semantics; the public symbol in
`homeassistant.components.device_tracker` is the exact same class, so switching the import
path is behavior-neutral.

## 2. Scope decisions (made by the Architect; binding)

1. **Fix:** change exactly one line — `device_tracker.py:10` — to
   `from homeassistant.components.device_tracker import TrackerEntity`. No other diff in any
   source file. No behavior change, no entity/unique_id/state impact.
2. **Audit:** exhaustive inventory of every `homeassistant.*` import in
   `custom_components/feelloo/*.py`, each verified **dated and sourced** against HA Core
   2026.11.3 (not from memory) — see `research.md §2`. Result: the deprecated
   `TrackerEntity` alias is the **only** deprecated/internal-path import in the component.
   One advisory (non-warning, non-blocking) item exists (`FlowResult` type annotation in
   `config_flow.py`) and is deliberately **not** bundled into this fix.
3. **Regression guard:** introduce a minimal, dependency-free AST check
   (`tests/test_no_deprecated_aliases.py`, stdlib only) that fails if any component file
   imports from a deprecated/internal module path again. Rationale and design in
   `contracts/deprecated-alias-audit.md §5`. This does not affect HACS packaging
   (`content_in_root: false` → only `custom_components/feelloo/` ships).
4. **Version:** bump `manifest.json` 1.9.1 → **1.9.2** (corrective patch). `hacs.json` is
   **not** touched (no version field, no minimum-HA change needed — the public import path
   exists in every HA version the component supports). READMEs contain no version
   references; no doc update is required by this fix (optional changelog line allowed if
   the Coder adds one, both languages).
5. **Release:** tag `v1.9.2`, conventional commit `fix: import TrackerEntity from its public
   module (HA 2027.6 alias removal)`.

## 3. Requirements

### FR-1 Import fix (the core fix)
- `device_tracker.py:10` becomes `from homeassistant.components.device_tracker import TrackerEntity`.
- Line 9 (`from homeassistant.components.device_tracker import SourceType`) is left
  untouched; merging the two imports into one line is explicitly **not** required — the
  binding requirement is the single-line diff, not isort aesthetics.
- No other statement in any `custom_components/feelloo/*.py` file changes.

### FR-2 Exhaustive import audit (evidence artifact)
- Every `homeassistant.*` symbol imported by the component is listed in `research.md §2`
  with: file:line, symbol, source module, and status at HA Core 2026.11.3
  (PROUVE = verified against the actual HA source at that tag; date of verification recorded).
- Any symbol at risk (deprecated alias, internal path, announced removal) is listed with its
  removal version. The audit found exactly one (the `TrackerEntity` alias) plus one advisory
  (`FlowResult`, public and non-deprecated — documented only).

### FR-3 Regression guard
- New `tests/test_no_deprecated_aliases.py`: stdlib-only (ast + pathlib), no HA install, no
  pytest required (plain `python3 tests/test_no_deprecated_aliases.py` exits non-zero on
  violation; pytest-compatible if a harness ever appears). Design contract in
  `contracts/deprecated-alias-audit.md §5`.
- The check walks `custom_components/feelloo/*.py` and fails on imports from
  `homeassistant.components.*.config_entry` (the known deprecated-alias module family for
  tracker-style platforms) and from an explicit deny-list of module paths
  (seeded with `homeassistant.components.device_tracker.config_entry`).

### FR-4 Version & release metadata
- `manifest.json` `"version": "1.9.1"` → `"1.9.2"`. Nothing else in the manifest changes.
- `hacs.json`: unchanged (proven no-need: no version field; public path is older than the
  declared minimum HA 2024.12.0).
- README.md / README_FR.md: no version references exist; optional symmetric changelog note.

### FR-5 Verification
- Static: `python3 -m py_compile` over the touched file; the AST guard passes;
  `grep` commands return no hits for the deprecated path.
- Live (owner): update via HACS (or manual copy) + full HA restart, confirm the warning no
  longer appears in the log, tracker entities behave as before, integration version
  shows 1.9.2. Matrix in `verification.md`.

## 4. Success criteria

- Zero occurrences of `device_tracker.config_entry` (and any `*.config_entry` import) in
  `custom_components/feelloo/` after the fix.
- The deprecated-alias warning is absent from the HA log on 2026.11.3 after restart.
- Behavior byte-identical: same entities, unique_ids, states, attributes; no reload/migration.
- The AST guard exists, passes on the fixed tree, and would fail on the pre-fix tree.
- `manifest.json` reads 1.9.2; tag `v1.9.2` exists; `hacs.json` untouched.

## 5. Non-goals

- No behavior change, no new feature, no new entity, no translation change (nothing
  user-visible changes).
- No switch to `ConfigFlowResult` in `config_flow.py` (advisory only — separate, optional
  tidy-up; `FlowResult` is public and non-deprecated at 2026.11.3; see `research.md §3`).
- No CI/GitHub Actions introduction (the guard runs locally; CI is a separate decision).
- No test framework beyond the single stdlib guard file; no `hacs.json` change.
- No sweeping import reordering/linting pass over the codebase.

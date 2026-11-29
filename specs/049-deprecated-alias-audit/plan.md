# Plan 049 — Implementation Plan (for the Coder)

Binding reference: `specs/049-deprecated-alias-audit/contracts/deprecated-alias-audit.md`. Evidence: `research.md`. Base: `1ac23fb` (v1.9.1). The whole change is deliberately tiny — resist scope creep; the contract §4 forbids fixing anything beyond §2.

## Task order and acceptance criteria

### T1 — The import fix
- `custom_components/feelloo/device_tracker.py:10`: change the module path from
  `homeassistant.components.device_tracker.config_entry` to `homeassistant.components.device_tracker`
  (imported symbol `TrackerEntity` unchanged). Nothing else in the file changes; line 9 stays separate.
**Accept:** `git diff 1ac23fb -- custom_components/` shows exactly one changed line (line 10).

### T2 — Regression guard
- Create `tests/test_no_deprecated_aliases.py` per contract §5: stdlib-only AST checker,
  deny rules R1 (`homeassistant.components.*.config_entry`) and R2 (explicit deny-list seeded
  with the device_tracker shim), per-violation messages with fix hint, exit 0/1, pytest-compatible
  function names without importing pytest.
**Accept:**
- `python3 tests/test_no_deprecated_aliases.py` exits 0 on the fixed tree;
- verified once that it exits 1 with a clear message on the pre-fix `device_tracker.py` (e.g. temporary revert or `git stash` round-trip; record the output in `verification.md`);
- no third-party imports anywhere in the file; `python3 -m py_compile tests/test_no_deprecated_aliases.py` passes.

### T3 — Version bump
- `custom_components/feelloo/manifest.json`: `"version": "1.9.2"`. No other key touched.
**Accept:** `git diff 1ac23fb -- custom_components/feelloo/manifest.json` shows exactly the version line; JSON parses (`python3 -c "import json; print(json.load(open('custom_components/feelloo/manifest.json'))['version'])"` → `1.9.2`).

### T4 — Static verification sweep
Run and record outputs (all must be clean):
- `python3 -m py_compile custom_components/feelloo/device_tracker.py`
- `grep -rn "config_entry import\|\.config_entry\b" custom_components/ --include="*.py"` → **no hits** (note: `config_entries` — plural — will and should match nothing under this grep pattern with `import`; if your grep variant catches `config_entries`, refine to `\.config_entry[^s]` or the contract's exact rule and document the chosen command)
- `python3 tests/test_no_deprecated_aliases.py`
**Accept:** all green; exact commands + outputs copied into `verification.md`.

### T5 — Release artifacts
- Commit message: `fix: import TrackerEntity from its public module (HA 2027.6 alias removal)` (conventional style, repo history).
- Optional (only if it fits the release notes flow): one changelog line in BOTH README.md and README_FR.md. If in doubt, omit — no version references exist in the READMEs today.
- Tag `v1.9.2` at release time (after owner's live verification).
**Accept:** tag points at the fix commit; no `hacs.json` change in the diff.

## Notes for Reviewer

- The diff against `1ac23fb` in `custom_components/` must be exactly: one line in `device_tracker.py` + one digit in `manifest.json`. Anything else is a deviation requiring written approval.
- Do NOT accept: import merging with line 9, `config_flow.py` touches, isort-style reordering, translation edits, `hacs.json` edits.
- The guard must fail on the pre-fix tree — ask the Coder for the recorded output proving the self-test (contract §5.5).
- Confirm the guard walks only `custom_components/feelloo/` (not the whole repo) and ignores `__pycache__`.

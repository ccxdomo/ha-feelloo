# Verification Record 049 — Deprecated Alias Fix

**Release:** 1.9.2 (base `1ac23fb` = v1.9.1)
**Contract reference:** `specs/049-deprecated-alias-audit/contracts/deprecated-alias-audit.md`
**Evidence base:** `research.md` (HA Core 2026.11.3 source audit, verified 2026-11-29)
**Environment:** dev host = Raspberry Pi, no HA install (same constraint as spec 047 verification §1) → static checks local, live rows executed by the owner on HA 2026.11.3.

## 1. Static checks (Coder — run on the fixed tree, record exact outputs)

| # | Check | Command | Expected |
|---|-------|---------|----------|
| S1 | Touched file compiles | `python3 -m py_compile custom_components/feelloo/device_tracker.py` | clean |
| S2 | Deprecated path gone | `grep -rn "device_tracker.config_entry" custom_components/` | **no output** |
| S3 | No `.config_entry` shim imports anywhere | `grep -rnE "\.config_entry import" custom_components/ --include="*.py"` | **no output** |
| S4 | Guard passes | `python3 tests/test_no_deprecated_aliases.py` | exit 0, "no deprecated alias imports" message |
| S5 | Guard self-test (negative) | run the guard once against the pre-fix `device_tracker.py` (temporary revert or stash round-trip) | exit 1, message naming `device_tracker.py:10` + fix hint; **record the output here** |
| S6 | Version bump | `python3 -c "import json; print(json.load(open('custom_components/feelloo/manifest.json'))['version'])"` | `1.9.2` |
| S7 | Diff scope | `git diff 1ac23fb --stat` | exactly: `device_tracker.py` (1 line), `manifest.json` (1 line), `tests/test_no_deprecated_aliases.py` (new), `specs/049-*` (docs) — nothing else |
| S8 | hacs.json untouched | `git diff 1ac23fb -- hacs.json` | empty |

## 2. Live matrix (owner — HA Core 2026.11.3, after HACS update + full restart)

| # | Case | Steps | Expected | Result |
|---|------|-------|----------|--------|
| L1 | Warning gone | Settings → System → Logs → search `deprecated alias` | no `TrackerEntity`/`feelloo` entry after the restart timestamp | PENDING LIVE |
| L2 | Version shown | Settings → Devices & Services → Feelloo | version 1.9.2 | PENDING LIVE |
| L3 | Tracker behavior | open `device_tracker.<cat>` entity | map position, `last_seen`/`precision_meter` attributes, entity picture — identical to 1.9.1 | PENDING LIVE |
| L4 | Hub entities intact | Feelloo device page | all entities present with same names/ids (polling switch, intervals, refresh button, last-update sensor, activity/territory entities) | PENDING LIVE |
| L5 | Log-level noise check | scan the full startup log for the integration | no new errors/warnings from `custom_components.feelloo` | PENDING LIVE |
| L6 | Post-restart persistence | restart HA once more | L1-L4 still hold (no first-boot-only luck) | PENDING LIVE |

## 3. Acceptance

- All static rows S1–S8 recorded with real command outputs; S5's negative-run output included.
- All live rows L1–L6 PASS (owner), then the Coder/orchestrator tags `v1.9.2`.
- Any FAIL: stop, do not tag; report the exact row + log excerpt. Rollback = HACS pin to v1.9.1 (works until HA Core 2027.6).

## 4. Notes

- The runtime warning fires only once per alias per integration (HA `helpers/deprecation.py`) — that's why the audit in `research.md` is source-based, not warning-based; a "no more warnings" log check alone would not prove the absence of other alias imports.
- The audit found exactly one deprecated import and one advisory (`FlowResult`, public and non-deprecated — no warning fires for it, by design). No other alias imports exist in the component at `1ac23fb`; nothing else should appear in the logs after this fix. If a *new* alias warning appears after a future HA upgrade, it means HA deprecated a symbol we use — handle it as a new spec/lot, never a hot-edit of this release.

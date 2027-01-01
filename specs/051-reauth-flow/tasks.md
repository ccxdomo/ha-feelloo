# Tasks: Feelloo Reauthentication Flow

**Input**: Design documents from `/specs/051-reauth-flow/`

**Prerequisites**: plan.md (required), spec.md (required), research.md, contracts/reauth-flow.md (binding)

**Tests**: The spec explicitly requests a stdlib-only static regression guard (FR-011), so test tasks are included and must run RED before implementation.

**Organization**: Tasks are grouped by user story. US1 (P1) is the MVP; US2 (P2) is delivered by the same patch because the maintainer review blocks on the whole flow.

**Format**: `[ID] [P?] [Story] Description`

- **[P]**: Can run in parallel (different files, no dependencies)
- **[Story]**: US1 = restore an expired login (P1), US2 = understand and retry a failed attempt (P2)
- Base commit: `d002e3c`, manifest `1.9.7`. Target manifest: `1.9.8`.

## Touch Set (binding — any file outside this list returns to the orchestrator)

- `custom_components/feelloo/config_flow.py`
- `custom_components/feelloo/translations/en.json`
- `custom_components/feelloo/translations/fr.json`
- `custom_components/feelloo/manifest.json`
- `tests/test_reauth_flow.py` (new)
- `specs/051-reauth-flow/tasks.md` (new, this file)

Explicit non-changes: `coordinator.py`, `__init__.py`, `FeellooOptionsFlowHandler`, `AUTH_SCHEMA`, `async_step_user`, `tests/test_no_deprecated_aliases.py`, any other spec file. No `strings.json`.

---

## Phase 1: Setup (Shared Infrastructure)

**Purpose**: Confirm the base tree and establish the failing guard.

- [x] T001 Confirm clean tree at `d002e3c` on `main`, manifest `1.9.7`, no reauth step in `FeellooConfigFlow`
- [x] T002 [P] [US1] Create `tests/test_reauth_flow.py`: stdlib-only (`ast`, `json`, `pathlib`, `sys`) AST/JSON guard per plan.md §1 items 1-6, with `test_reauth_flow_contract()` and a `__main__` block
- [x] T003 [US1] Run `python3 tests/test_reauth_flow.py` on the base tree and record the RED output (missing `async_step_reauth` / `async_step_reauth_confirm`)

**Checkpoint**: Guard exists and fails on the base tree with actionable messages. No assertion may be edited after implementation.

---

## Phase 2: User Story 1 — Restore an expired Feelloo login (P1) 🎯 MVP

**Goal**: `ConfigEntryAuthFailed` opens a password-only reauthentication form that updates and reloads the existing entry.

**Independent Test**: Start with an entry holding an invalid password, open its reauthentication prompt, submit the valid password, and observe a reload of the same entry with no duplicate (live L1 + L4 in quickstart.md; statically guarded by T002).

### Implementation for User Story 1

- [x] T004 [US1] In `custom_components/feelloo/config_flow.py`, add `from collections.abc import Mapping` next to the existing typing imports
- [x] T005 [US1] Add `async_step_reauth(self, entry_data: Mapping[str, Any]) -> FlowResult` to `FeellooConfigFlow`: only `await self.async_step_reauth_confirm()`; no data mutation, no unique-id change, no entry creation
- [x] T006 [US1] Add `async_step_reauth_confirm(self, user_input: dict[str, Any] | None = None) -> FlowResult`: resolve `reauth_entry = self._get_reauth_entry()`, read `email = reauth_entry.data[CONF_EMAIL]`
- [x] T007 [US1] On submission, call `_async_test_credentials(self.hass, email, user_input[CONF_PASSWORD])` (no duplicated Firebase logic)
- [x] T008 [US1] On success call `result = self.async_update_and_abort(reauth_entry, data_updates={CONF_PASSWORD: password})` and `return result`; it is a synchronous `@callback` and must NOT be awaited. Before the update call, compute `password_changed = reauth_entry.data[CONF_PASSWORD] != password`. The entry's update listener reloads it only on a real change (upstream `async_update_entry` does not notify listeners when nothing changed); add `self.hass.config_entries.async_schedule_reload(reauth_entry.entry_id)` under `if not reauth_entry.update_listeners or not password_changed:` so an unchanged valid password still reloads once. Never `async_update_reload_and_abort` (second reload plus report diagnostic). `data_updates`, no replacement title/unique id/options
- [x] T009 [US1] On initial display and failed submissions show `step_id="reauth_confirm"`, `data_schema=vol.Schema({vol.Required(CONF_PASSWORD): str})`, `errors=errors`, `description_placeholders={CONF_EMAIL: email}`; no password default, no logging in either method
- [x] T010 [US1] Add `config.step.reauth_confirm` (`title`, `description` with `{email}` exactly once, `data.password`) to `custom_components/feelloo/translations/en.json` and `fr.json` using the exact strings in contracts/reauth-flow.md §5
- [x] T011 [US1] Change only `version` in `custom_components/feelloo/manifest.json` from `1.9.7` to `1.9.8`

**Checkpoint**: `python3 tests/test_reauth_flow.py` exits `0` with the unmodified guard; manifest is `1.9.8`.

---

## Phase 3: User Story 2 — Understand and retry a failed attempt (P2)

**Goal**: Wrong password and unreachable service each show a translated, retryable error without mutating the entry.

**Independent Test**: Submit an invalid password, then repeat while connectivity is unavailable; each attempt returns the same form with the matching translated error and no entry mutation (live L2 + L3 in quickstart.md; statically guarded by T002/T013).

### Tests for User Story 2

- [x] T013 [US2] Guard asserts both locales define `config.error.invalid_auth` and `config.error.cannot_connect` and that reauth key sets match across `en`/`fr` (covered by `tests/test_reauth_flow.py`, must stay RED until T014 lands)

### Implementation for User Story 2

- [x] T014 [US2] In `async_step_reauth_confirm`, on validation failure set `errors["base"] = error_key or "invalid_auth"` and fall through to the same form; never update or reload on this path
- [x] T015 [P] [US2] Add `config.error.cannot_connect` to `custom_components/feelloo/translations/en.json` and `fr.json` with the contract strings; keep existing `invalid_auth`; no `password_required` or local `reauth_successful` key in `config`

**Checkpoint**: Both failure branches re-display `reauth_confirm`; only the success branch calls the update helper and the reload fallback (no listener, or unchanged password).

---

## Phase 4: Polish & Cross-Cutting Concerns

- [x] T016 Run `python3 tests/test_reauth_flow.py && python3 tests/test_no_deprecated_aliases.py && python3 -m py_compile custom_components/feelloo/config_flow.py tests/test_reauth_flow.py` from the repo root
- [x] T017 Validate `manifest.json`, `translations/en.json`, `translations/fr.json` parse as JSON and the manifest reports `1.9.8`
- [x] T018 Run `git diff --check`, `git status --short`, `git diff --stat`; confirm the diff stays inside the touch set, `coordinator.py`/`__init__.py`/Options flow are untouched, and no password or log output appears in the diff
- [x] T019 Prove the guard still fails on regressions using temporary copies under `/tmp`, not the repo: method removed, delegation dropped, credential check dropped, translation key removed, awaited `async_update_and_abort`, unconditional `async_schedule_reload`, `async_update_reload_and_abort` reused, fallback reload dropped, fallback guarded only by the listener check, `password_changed` computed after the update call or not derived from stored vs submitted password, result not returned
- [ ] T020 Run quickstart.md §1 static verification (DONE by the Coder, exit 0); runtime HA behaviour (quickstart §2-3, including L4b unchanged-password recovery) is owner-only and NOT RUN in the development environment

---

## Follow-ups (deliberate, non-blocking)

- Empty password sent through a non-UI path: Firebase answers `MISSING_PASSWORD`, which the untouched `_async_test_credentials` does not classify, so the user sees `cannot_connect` instead of `invalid_auth`. The entry is not mutated and the form stays retryable. Fixing it means editing `_async_test_credentials`, outside this spec's touch set; deferred to a follow-up.

---

## Dependencies & Execution Order

### Phase Dependencies

- **Phase 1**: No dependencies. T002 -> T003 (the guard must be written and observed RED first).
- **Phase 2 (US1)**: Depends on T003 (RED observed). T004 -> T005 -> T006 -> T007 -> T008 -> T009 (same file, sequential). T010/T011 depend on T002 only and may be done in any order after T003, but must land in the same commit.
- **Phase 3 (US2)**: T014 is the failure branch of the method introduced in T006-T009 (same file, after T009). T015 is a separate file and can run in parallel with T005-T009.
- **Phase 4**: Depends on T002-T015.

### Within Each Story

- Tests MUST be written and FAIL before implementation (T003 before any component edit)
- The single `config_flow.py` edit is done in one pass (T004-T009, T014)
- The implementation commit contains T004-T015 and the manifest bump together (orchestrator commits; the Coder does not commit)

### Parallel Opportunities

- T010/T011/T015 touch different files from `config_flow.py` and may run in parallel
- All guard checks live in one file (T002) and are authored as one unit

---

## Implementation Strategy

**MVP First (User Story 1)**

1. Phase 1: guard written, RED observed
2. Phase 2: both async steps + translations + manifest bump, guard GREEN
3. **STOP and VALIDATE**: static verification passes; owner runs live L1/L4

**Incremental Delivery**

1. US1 delivered as above (MVP: recovery path)
2. US2 delivered in the same patch: translated `invalid_auth` / `cannot_connect` retry errors (the maintainer review covers the whole flow)

---

## Notes

- Home Assistant is not installed in the workspace: all local checks are static proof (AST/JSON/py_compile). Never claim runtime behaviour was tested.
- Do not commit, push, tag, or release — the orchestrator owns that after Reviewer approval.
- Any need to touch a file outside the touch set means stop and report.

# Implementation Plan: Feelloo Reauthentication Flow

**Branch**: `main` / Spec `051-reauth-flow` | **Date**: 2027-01-01 | **Spec**: [spec.md](spec.md)  
**Base**: `d002e3c` | **Binding contract**: [contracts/reauth-flow.md](contracts/reauth-flow.md)

## Summary

Add the two standard Home Assistant reauthentication steps to `FeellooConfigFlow`. Reuse the configured email and `_async_test_credentials`, request only a new password, and on success merge that password into the existing entry with `async_update_and_abort`; the entry is reloaded exactly once (its update listener on a real password change; otherwise an `async_schedule_reload` fallback for entries without a listener or with an unchanged password). Add English/French form and connectivity strings, a stdlib-only AST/JSON regression guard, and the `1.9.8` patch-version bump. Do not touch the coordinators or Options flow.

## Technical Context

**Language/Version**: Python 3.13.5 in the workspace; async Home Assistant config-flow API  
**Primary Dependencies**: existing Home Assistant, aiohttp, and voluptuous runtime APIs; no new dependency  
**Storage**: existing Home Assistant config-entry `data`; only `CONF_PASSWORD` is updated  
**Testing**: Python stdlib `ast`, `json`, `pathlib`, and `sys`; direct script execution, pytest-compatible if desired  
**Target Platform**: Home Assistant 2026.x custom integration distributed through HACS  
**Project Type**: targeted corrective patch to one custom component  
**Performance Goals**: no additional background work; one existing Firebase credential check per submission  
**Constraints**: no HA import in tests, no password logging, no duplicate entries, no email field in reauth, minimal diff  
**Scale/Scope**: two flow methods, one new static test file, two translation files, one manifest version

## Constitution Check

**Gate: PASS.** The design follows the supplied constraints: English artifacts, exact maintainer scope, existing helpers, no credentials, no unrelated refactor, no new runtime dependency, and no task-list creation by the Architect. The Coder must preserve this touch set; any expansion returns to the orchestrator before implementation.

## Project Structure

### Documentation (this feature)

```text
specs/051-reauth-flow/
├── spec.md
├── plan.md
├── research.md
├── quickstart.md
└── contracts/
    └── reauth-flow.md
```

`data-model.md` is unnecessary because no model is added. `tasks.md` is deliberately left to the Coder.

### Source Code (repository root)

```text
custom_components/feelloo/
├── config_flow.py          # add reauth steps and Mapping import
├── manifest.json           # 1.9.7 -> 1.9.8 only
└── translations/
    ├── en.json             # reauth form + cannot_connect
    └── fr.json             # same keys and placeholders
tests/
├── test_no_deprecated_aliases.py  # unchanged regression guard
└── test_reauth_flow.py            # new stdlib-only structural guard
```

## Implementation Order

### 1. Add the failing static regression guard

Create `tests/test_reauth_flow.py` using only stdlib imports. It must parse `config_flow.py` with `ast.parse` and both translation files with `json.load`; it must never import `homeassistant` or the component.

The guard must report actionable violations for all of the following:

1. `FeellooConfigFlow.async_step_reauth` and `.async_step_reauth_confirm` exist as `ast.AsyncFunctionDef` nodes.
2. `async_step_reauth` awaits a call to `self.async_step_reauth_confirm`.
3. `async_step_reauth_confirm` resolves `self._get_reauth_entry()` and awaits `_async_test_credentials` with the configured email and submitted password.
4. The success path calls and returns the non-awaited `self.async_update_and_abort(...)` for that entry with `data_updates` containing `CONF_PASSWORD`; `async_update_reload_and_abort` is rejected; any `async_schedule_reload` call must sit under `if not <entry>.update_listeners or not <changed>:`, where `<changed> = <entry>.data[CONF_PASSWORD] != <password>` is assigned before the update call; neither reauth method contains `async_create_entry`.
5. The form uses literal step id `reauth_confirm`, a required `CONF_PASSWORD` field, `errors`, and an email description placeholder. It has no email input field.
6. Both locales contain the required reauth step labels and both `invalid_auth` and `cannot_connect` config errors. Their descriptions contain `{email}` and their key sets agree for this feature.

Prefer AST structure over raw source substring matching so formatting and comments do not control the result. Keep a `test_reauth_flow_contract()` function for pytest compatibility and a `__main__` block that prints each violation and exits `1`, or prints one success line and exits `0`.

Run it before implementation and record the expected failure (missing methods), then implement until the same unmodified guard passes. Do not weaken assertions to match an alternate design.

### 2. Implement the two flow methods

In `custom_components/feelloo/config_flow.py`:

1. Add `Mapping` from `collections.abc` for the reauth entry-data annotation; retain the existing `Any` and `FlowResult` conventions.
2. Add `async_step_reauth(self, entry_data: Mapping[str, Any]) -> FlowResult` to `FeellooConfigFlow`. Its only responsibility is to enter `await self.async_step_reauth_confirm()`. Do not initiate a flow, mutate data, or set a new unique id.
3. Add `async_step_reauth_confirm(self, user_input: dict[str, Any] | None = None) -> FlowResult`.
4. At the start of confirmation, resolve `reauth_entry = self._get_reauth_entry()` and read `email = reauth_entry.data[CONF_EMAIL]`.
5. For a submission, pass that email and `user_input[CONF_PASSWORD]` to `_async_test_credentials`. Do not duplicate Firebase HTTP logic.
6. If invalid, set `errors["base"]` to `error_key or "invalid_auth"` and fall through to the same form. Do not update or reload on this path.
7. If valid, call `result = self.async_update_and_abort(reauth_entry, data_updates={CONF_PASSWORD: password})` and return it; it is a synchronous `@callback`, so do not await it. Use `data_updates`, not replacement `data`, so email and unrelated keys survive. Do not pass a replacement title, unique id, or options. Before the update call, compute `password_changed = reauth_entry.data[CONF_PASSWORD] != password`. Upstream `async_update_entry` does not notify listeners when nothing changed, so the entry's update listener (registered in `__init__.py`) reloads the entry only on a real password change. Call `self.hass.config_entries.async_schedule_reload(reauth_entry.entry_id)` under `if not reauth_entry.update_listeners or not password_changed:` — a listener check alone would never reload an unchanged valid password (e.g. reauth triggered by a revoked token). Do not use `async_update_reload_and_abort`: with the listener registered it reloads a second time and logs a report diagnostic.
8. For initial display and failed submissions, show `step_id="reauth_confirm"` with `vol.Schema({vol.Required(CONF_PASSWORD): str})`, the current `errors`, and `description_placeholders={CONF_EMAIL: email}`.
9. Add no password default and no logging in either method. Leave `AUTH_SCHEMA`, `async_step_user`, and `FeellooOptionsFlowHandler` unchanged.

### 3. Add only the required translations

In both `custom_components/feelloo/translations/en.json` and `fr.json`:

- add `config.step.reauth_confirm` with `title`, `description`, and `data.password`;
- use `{email}` exactly once in each description;
- add `config.error.cannot_connect`;
- retain the existing `config.error.invalid_auth` and all other content.

Do not add `password_required` to config errors: unlike Options, blank has no keep-current semantics and the required credential is still tested. Do not add a component-local `reauth_successful` abort string: the selected HA helper uses Home Assistant's standard success translation. Do not create `strings.json`.

Use the exact English/French strings in the binding contract so placeholder parity is reviewable.

### 4. Bump the release version

Change only `custom_components/feelloo/manifest.json`'s `version` to `1.9.8`. Keep domain, requirements, dependencies, and every other key byte-for-byte equivalent in meaning and ordering. Include this bump in the same implementation commit as the flow fix.

### 5. Verify and review

Run all commands in [quickstart.md](quickstart.md) from the repository root. At minimum:

```bash
python3 tests/test_reauth_flow.py
python3 tests/test_no_deprecated_aliases.py
python3 -m py_compile custom_components/feelloo/config_flow.py tests/test_reauth_flow.py
python3 -c "import json; from pathlib import Path; p=Path('custom_components/feelloo'); [json.load(open(p / f, encoding='utf-8')) for f in ('manifest.json','translations/en.json','translations/fr.json')]"
git diff --check
```

Also confirm the manifest reports `1.9.8`, inspect the diff for accidental password/log output, and confirm no change under `coordinator.py`, `__init__.py`, or the Options flow. Static checks cannot prove runtime HA behavior; the owner performs the live matrix in quickstart before release acceptance.

### 6. Merge, release, and re-request review

After Reviewer approval and owner live verification, merge the single patch commit, publish release/tag `v1.9.8`, and re-request review on `hacs/default` PR #17865. Release notes should state that expired Feelloo credentials now open a reauthentication prompt and that successful validation updates/reloads the existing entry. Do not publish the release before merge.

## Explicit Non-Changes

- `custom_components/feelloo/coordinator.py`: both `ConfigEntryAuthFailed` raise sites remain as-is.
- `custom_components/feelloo/__init__.py`: setup and update-listener logic remain as-is.
- `FeellooOptionsFlowHandler`: no change; it already covers deliberate email/password changes.
- No `strings.json`, README, changelog, workflow, dependency, or test-framework addition.

## Reviewer Checklist

- [ ] Both required async methods exist and reauth immediately delegates to confirmation.
- [ ] Stored normalized email is reused; only password is requested and submitted to the existing helper.
- [ ] Every failure redisplays the form with a translated base error and performs no mutation.
- [ ] Success uses `data_updates` on the entry from `_get_reauth_entry()` with the non-awaited `async_update_and_abort`; `async_update_reload_and_abort` is absent, the entry is reloaded exactly once in every case (update listener on a real password change; otherwise `async_schedule_reload` under `if not reauth_entry.update_listeners or not password_changed:`, with `password_changed` computed before the update call).
- [ ] No entry creation, unique-id reassignment, email/title/options replacement, or password logging occurs.
- [ ] English/French keys and `{email}` placeholders match; no `strings.json` was introduced.
- [ ] The new test is stdlib-only, fails on the base tree, and passes on the fixed tree without modification.
- [ ] Existing static guard, syntax checks, JSON parsing, and `git diff --check` pass.
- [ ] Manifest is exactly `1.9.8`; the product diff stays within the declared touch set.
- [ ] Live reauth success, invalid password, connectivity failure, and no-duplicate checks are recorded before release.

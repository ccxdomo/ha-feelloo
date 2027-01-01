# Research: Feelloo Reauthentication Flow

**Date**: 2027-01-01  
**Base**: `d002e3c`  
**Status labels**: **PROUVE** means directly supported by repository evidence, the maintainer request, or cited current Home Assistant material. **SUPPOSE** marks an assumption that static evidence cannot prove and that live verification must close.

## Sources Consulted

1. HACS maintainer request on `hacs/default` PR #17865 (supplied verbatim in the task).
2. Repository `config_flow.py`, `coordinator.py`, `__init__.py`, translations, manifest, tests, and workflows at `d002e3c`.
3. Home Assistant developer documentation, **Reauthentication needs to be available via the UI**:  
   https://developers.home-assistant.io/docs/integration-quality-scale/rules/reauthentication-flow/  
   Source inspected: `docs/core/integration-quality-scale/rules/reauthentication-flow.md`.
4. Home Assistant developer documentation, **Integration config flow**:  
   https://developers.home-assistant.io/docs/config_entries_config_flow_handler/
5. Home Assistant developer documentation, **Translations**:  
   https://developers.home-assistant.io/docs/internationalization/core/
6. Current Home Assistant `config_entries.py` source for `async_update_reload_and_abort` and `_get_reauth_entry`:  
   https://github.com/home-assistant/core/blob/dev/homeassistant/config_entries.py

## 1. Trigger Path and Step Signatures

- **PROUVE**: The coordinator raises `ConfigEntryAuthFailed` at the two supplied locations. The maintainer explicitly identifies the missing reauth flow as the defect. The config-flow documentation lists `reauth` as the source used when an integration reports that credentials no longer work.
- **PROUVE**: The official reauthentication-quality example uses `async_step_reauth(self, entry_data: Mapping[str, Any])` and delegates to `async_step_reauth_confirm()`; confirmation accepts optional user input and shows `step_id="reauth_confirm"`.
- **PROUVE**: Current HA source implements `_get_reauth_entry()` from the entry id in the reauth flow context and requires the reauth source. This is preferable to trusting a copied entry object or a password stored on the flow.

**Decision**: leave both coordinator raises untouched. Home Assistant owns creation of the `SourceType.REAUTH`/reauth-source flow after `ConfigEntryAuthFailed`; Feelloo does not import a source enum or call `flow.async_init` itself. `async_step_reauth` only delegates. Confirmation resolves the target with `_get_reauth_entry()` on every invocation.

**Unique-id decision**: do not call `async_set_unique_id`, `_abort_if_unique_id_configured`, or `_abort_if_unique_id_mismatch` in this password-only flow. The email/account cannot change, the flow updates the context-linked entry, and it never creates an entry, so the existing email-derived unique id remains consistent and duplicates are impossible by construction. The official example's wrong-account check is necessary when a newly supplied credential can identify another account; that case is excluded here.

## 2. Reuse Email or Ask for Email + Password

- **PROUVE**: Initial setup normalizes email with `.strip().casefold()`, sets it as the entry unique id, and stores it in `entry.data`. Reauthentication can therefore use a trusted configured email rather than normalize a second copy.
- **PROUVE**: The existing Options flow accepts email and password, validates changed credentials with `_async_test_credentials`, updates entry data, and finishes its options update. The update listener in `__init__.py` reloads when entry data differs from its active credential snapshot.

**Decision**: reauth displays the stored email through `{email}` and asks only for a required new password. This minimizes error and prevents switching the entry to a different account during recovery. If the user intentionally changed the account email, the existing Options flow is the supported path; no second email editor is added to reauth and Options remains unchanged.

- **SUPPOSE**: A real Feelloo account that changed only its password can authenticate through the same Firebase sign-in helper with stored email + new password. Live success verification closes this assumption; the helper's setup behavior already supports it structurally.

## 3. Update + Reload Mechanism

- **PROUVE**: The official reauthentication example returns `async_update_reload_and_abort(self._get_reauth_entry(), data_updates={...})` after credential validation.
- **PROUVE**: Current HA source documents that this helper updates the entry, schedules its reload, and finishes the flow. `data_updates` merges/overrides selected keys rather than replacing the full mapping. With no explicit reason, a reauth flow aborts as `reauth_successful` and uses Home Assistant's translation domain.
- **PROUVE**: A manual `async_update_entry` plus `async_reload` would duplicate behavior already encapsulated by the official helper and would require a separately managed success abort result.

**Decision (revised after review)**: use `self.async_update_and_abort(reauth_entry, data_updates={CONF_PASSWORD: password})`, returning its result without `await` (it is a synchronous `@callback`; with no reason it aborts as `reauth_successful` under Home Assistant's translation domain). **PROUVE** from current HA source: `async_update_reload_and_abort` also calls `async_schedule_reload` and emits a `report_usage("has an update listener and should use it for scheduling a reload")` diagnostic. Because Feelloo registers an update listener that reloads on credential changes, that helper would reload the entry twice. **PROUVE** from current HA source: `async_update_entry` returns early (`if not changed: return False`) without notifying update listeners when the data is unchanged, so the listener cannot reload an entry whose password was re-submitted unchanged. The listener therefore owns the reload only for a real password change with a registered listener; `self.hass.config_entries.async_schedule_reload(reauth_entry.entry_id)` runs under `if not reauth_entry.update_listeners or not password_changed:` (no listener because setup failed early, or `password_changed = reauth_entry.data[CONF_PASSWORD] != password` computed before the update call is false). Do not additionally call `async_update_entry` or `async_reload`, and do not change the existing update listener.

- **SUPPOSE**: The installed HA 2026.x runtime used for acceptance exposes the same helper behavior as the official 2026 documentation/current source. The live test must confirm one clean recovery without a reload loop. No compatibility fallback is added speculatively.

## 4. Translation Contract and Validator Expectations

- **PROUVE**: The existing English/French files have `config.step.user`, `config.error.invalid_auth`, and Options strings but no reauth keys. `_async_test_credentials` can already return `cannot_connect`, so adding that config error benefits both setup and reauth.
- **PROUVE**: Official translation documentation states: “Custom integrations do not use strings.json”; they ship completed `translations/<language>.json` files, with `en.json` required as fallback. It also states that hassfest validates a custom integration's `translations/en.json`.
- **PROUVE**: `.github/workflows/validate.yaml` runs `hacs/action@main`; `.github/workflows/hassfest.yaml` separately runs `home-assistant/actions/hassfest@master`. No workflow change is needed.

**Decision**: add these keys to both existing locale files:

```text
config.step.reauth_confirm.title
config.step.reauth_confirm.description       (with {email})
config.step.reauth_confirm.data.password
config.error.cannot_connect
```

Reuse existing `config.error.invalid_auth`. Do not add `config.error.password_required`: required input is still validated, and reauth has no blank-means-keep-current branch. Do not add a local `config.abort.reauth_successful`, because the selected helper explicitly selects Home Assistant's standard success translation. Do not create `strings.json`.

- **SUPPOSE**: The exact proposed wording is understandable in the HA frontend in both languages. JSON/key/placeholder checks are local; final visual confirmation is part of live verification.

## 5. Stdlib-Only Regression Test

- **PROUVE**: Home Assistant is not installed in the workspace. The existing test is directly executable, stdlib-only, AST-based, and optionally pytest-compatible. A test importing the real config flow would therefore require a new stub/dependency framework disproportionate to this patch.
- **PROUVE**: Python AST can structurally prove the presence of async methods, awaited delegation, helper calls, update-helper keywords, form literals, and absence of entry creation. JSON parsing can prove required keys and placeholder parity.

**Decision**: add `tests/test_reauth_flow.py`. It parses rather than imports the component and checks the detailed contract in plan.md. It fails on the base tree because both methods are absent, and specifically fails if a later refactor removes either step or replaces `_async_test_credentials` with unvalidated persistence. It also guards the no-duplicate and translation requirements.

Run from repository root:

```bash
python3 tests/test_reauth_flow.py
```

Then retain the existing guard:

```bash
python3 tests/test_no_deprecated_aliases.py
```

- **SUPPOSE**: Static structure is not a substitute for executing Home Assistant's flow manager. It cannot prove actual reload timing, frontend rendering, or Firebase behavior; the manual matrix remains mandatory. No mock-based runtime test is justified for this small patch unless the owner later supplies a Home Assistant test environment.

## 6. Options Flow Coverage

- **PROUVE**: `FeellooOptionsFlowHandler.async_step_init` already distinguishes credential changes, enforces a password when email changes, validates new credentials, updates entry data/options, and preserves polling-only behavior. The existing update listener reloads on credential changes.

**Decision**: make zero Options-flow changes. Password-only reauth handles coordinator-triggered expiry; Options handles deliberate email and/or password changes. Extending reauth to email editing would duplicate that path and add wrong-account/unique-id cases not requested by the maintainer. Any pre-existing Options unique-id behavior is outside this corrective patch and must not be silently rewritten.

## Final Design Conclusion

All six open questions are resolved without owner arbitration. The implementation is a password-only, same-entry reauth flow using the existing credential helper and modern update/abort primitive with a listener-owned reload, with two locale updates, one static guard, and a patch-version bump. Only live HA/Firebase behavior remains to be proven after implementation.

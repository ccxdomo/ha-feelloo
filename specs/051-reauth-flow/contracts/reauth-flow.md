# Contract: Feelloo Reauthentication Flow

**Feature**: Spec 051  
**Handler**: `custom_components.feelloo.config_flow.FeellooConfigFlow`  
**Target**: the existing entry returned by `self._get_reauth_entry()`

## 1. Trigger and Entry Identity

| Item | Contract |
|---|---|
| Trigger | Existing `ConfigEntryAuthFailed` from the coordinator; Home Assistant starts the reauth-source flow. |
| Initial input | `entry_data: Mapping[str, Any]` supplied by Home Assistant to `async_step_reauth`. |
| Target lookup | `self._get_reauth_entry()`; do not locate an entry by email or create one. |
| Account | `reauth_entry.data[CONF_EMAIL]`, already stripped/casefolded by setup. |
| Unique id | Inherited and unchanged. No unique-id reset, duplicate check, or wrong-account branch is needed because email cannot change here. |

## 2. Step Contract

### `reauth`

- **Method**: `async_step_reauth(self, entry_data: Mapping[str, Any]) -> FlowResult`.
- **Input**: Home Assistant-provided entry data.
- **Action**: await `self.async_step_reauth_confirm()` with no submission.
- **Side effects**: none.

### `reauth_confirm`

- **Method**: `async_step_reauth_confirm(self, user_input: dict[str, Any] | None = None) -> FlowResult`.
- **Schema**: exactly one input, `vol.Required(CONF_PASSWORD): str`; no email field and no default password.
- **Display**: step id `reauth_confirm`, current `errors`, and `description_placeholders={CONF_EMAIL: configured_email}`.
- **Validation**: `_async_test_credentials(self.hass, configured_email, submitted_password)` for every submission.
- **Credential storage**: password exists only in the local submission/validation call and, on success, entry data. Never log or display it.

## 3. Inputs and Outcomes

| Situation | Credential check | Result | Entry mutation/reload |
|---|---|---|---|
| Initial reauth step | None | Delegate to `reauth_confirm` | None |
| Confirmation opened without input | None | Show password-only form | None |
| Submitted credentials accepted | `(True, None)` | Call and return `async_update_and_abort` (no `await`) with `data_updates={CONF_PASSWORD: password}`; standard reason `reauth_successful` | Existing entry password updated; reloaded exactly once: by the update listener on a real password change, otherwise by `async_schedule_reload` (no listener, or unchanged password); flow finished |
| Firebase rejects credentials | `(False, "invalid_auth")` | Show same form, `errors={"base": "invalid_auth"}` | None |
| Timeout/client/other connection failure | `(False, "cannot_connect")` | Show same form, `errors={"base": "cannot_connect"}` | None |
| Helper unexpectedly returns false without key | `(False, None)` | Show same form, `errors={"base": "invalid_auth"}` | None |
| Blank/empty submitted password | Existing helper result | Retryable form error; never treat blank as “keep old password” | None |
| User cancels | None | Flow ends without success | None |

A user may retry after either error. No failure path may call either update helper, the reload fallback, or `async_create_entry`.

## 4. Success Invariants

After successful validation:

- the entry id is the context-linked existing entry id;
- `CONF_PASSWORD` becomes the submitted password;
- `CONF_EMAIL` and every unrelated data key are preserved by `data_updates`;
- title, unique id, options, polling settings, entities, and platforms are unchanged;
- no new entry is created;
- the entry is reloaded exactly once in every case: by its existing update listener on a real password change, otherwise by `async_schedule_reload` under `if not reauth_entry.update_listeners or not password_changed:` (upstream `async_update_entry` does not notify listeners when nothing changed, so a registered listener plus an unchanged password needs the explicit fallback; no listener needs it because nothing else reloads). `async_update_reload_and_abort` is never used (it would add a second reload and a `has an update listener` report diagnostic);
- `password_changed` is computed from the stored and submitted password before the update call;
- the standard successful-reauthentication abort result is returned.

## 5. Translation Keys

Add the same structure to `translations/en.json` and `translations/fr.json`.

| Key | English | French |
|---|---|---|
| `config.step.reauth_confirm.title` | `Reauthenticate Feelloo` | `Réauthentifier Feelloo` |
| `config.step.reauth_confirm.description` | `Enter the new password for {email} to reconnect Feelloo.` | `Saisissez le nouveau mot de passe pour {email} afin de reconnecter Feelloo.` |
| `config.step.reauth_confirm.data.password` | `New password` | `Nouveau mot de passe` |
| `config.error.invalid_auth` | Existing: `Invalid email or password.` | Existing: `Email ou mot de passe invalide.` |
| `config.error.cannot_connect` | `Could not connect to Feelloo. Check your internet connection and try again.` | `Impossible de se connecter à Feelloo. Vérifiez votre connexion Internet et réessayez.` |

Both descriptions must retain exactly the `{email}` placeholder. No password placeholder is permitted. No `password_required` or component-local `reauth_successful` key is required. No `strings.json` is created.

## 6. Static Contract Test

`tests/test_reauth_flow.py` must use only the Python standard library and must fail when any of these regressions occurs:

- either async reauth method is removed or changed to synchronous;
- initial reauth no longer awaits confirmation;
- confirmation no longer resolves the context entry or awaits `_async_test_credentials` with stored email/submitted password;
- success no longer calls and returns the non-awaited `async_update_and_abort` with password `data_updates`, or uses `async_update_reload_and_abort` again;
- the fallback `async_schedule_reload` is removed, or no longer guarded by `if not reauth_entry.update_listeners or not password_changed:` (a listener check alone leaves an unchanged password unreloaded);
- `password_changed` is not derived from the stored and submitted password, or is computed after the update call;
- either method creates an entry;
- the form loses `reauth_confirm`, required password-only input, errors, or email placeholder data;
- either locale loses a required key or the `{email}` placeholder.

**Command**: `python3 tests/test_reauth_flow.py` from repository root.  
**Runtime limitation**: this is a structural guard, not an HA runtime test; quickstart live verification is binding for actual frontend, Firebase, and reload behavior.

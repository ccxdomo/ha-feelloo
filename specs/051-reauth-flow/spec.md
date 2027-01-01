# Feature Specification: Feelloo Reauthentication Flow

**Feature Branch**: `main` / Spec `051-reauth-flow`  
**Created**: 2027-01-01  
**Status**: Draft  
**Base**: `d002e3c`, manifest `1.9.7` → `1.9.8`  
**Input**: HACS review on `hacs/default` PR #17865; add the missing reauth steps requested by the maintainer.

## Problem

`custom_components/feelloo/coordinator.py` raises `ConfigEntryAuthFailed` when saved credentials stop working, but `FeellooConfigFlow` has no reauthentication steps. Home Assistant therefore has no UI flow through which the user can supply a working password. The fix must close that gap without redesigning setup, options, authentication, or coordinators.

## User Scenarios & Testing

### User Story 1 — Restore an expired Feelloo login (Priority: P1)

As a Feelloo user whose password is no longer valid, I want Home Assistant to prompt me for the new password and reconnect my existing Feelloo entry, so that I do not have to delete and recreate the integration.

**Why this priority**: This is the maintainer-blocking defect and restores every cloud-backed entity for an existing installation.

**Independent Test**: Start with an entry holding an invalid password, open its reauthentication prompt, submit the valid current password, and observe a successful reload of the same entry with no duplicate.

**Acceptance Scenarios**:

1. **Given** a configured entry and a coordinator that raises `ConfigEntryAuthFailed`, **When** Home Assistant starts reauthentication, **Then** `async_step_reauth` delegates to a form whose step id is `reauth_confirm`.
2. **Given** the reauthentication form, **When** it is displayed, **Then** it identifies the configured email and asks only for the new password; it does not ask the user to re-enter the email.
3. **Given** a submitted password that Firebase accepts for the configured email, **When** validation succeeds, **Then** only that password is merged into the existing entry data, the entry is reloaded, and the flow aborts with the standard successful-reauthentication outcome.
4. **Given** a successful reauthentication, **When** the entry reload finishes, **Then** its entry id, email, unique id, title, and options remain unchanged and no new entry is created.

### User Story 2 — Understand and retry a failed attempt (Priority: P2)

As a user recovering access, I want a clear localized error when my new password is wrong or Feelloo cannot be reached, so that I can correct the problem without losing the existing configuration.

**Why this priority**: Error handling makes the recovery flow usable, but has no value without the P1 recovery path.

**Independent Test**: Start reauthentication and submit an invalid password, then repeat while connectivity is unavailable; each attempt must return the same form with the corresponding translated error and must not mutate the entry.

**Acceptance Scenarios**:

1. **Given** Firebase rejects the configured email/submitted password pair, **When** validation returns `invalid_auth`, **Then** the `reauth_confirm` form is shown again with `errors["base"] = "invalid_auth"`.
2. **Given** Firebase times out or a client/connection error occurs, **When** validation returns `cannot_connect`, **Then** the same form is shown again with `errors["base"] = "cannot_connect"`.
3. **Given** either failure, **When** the form is redisplayed, **Then** the stored password and all other entry state remain unchanged and the user can submit again.
4. **Given** Home Assistant is using English or French, **When** the form or either error is displayed, **Then** all added text comes from the corresponding translation file with the same `{email}` placeholder.

### Edge Cases

- **Blank password**: it is never written to the entry. The required password field and existing credential test reject the attempt and return a retryable error; no special blank-means-keep behavior exists in reauth.
- **Changed account email**: reauthentication is password-only for the account already attached to the entry. A genuine email change uses the existing Options flow, which accepts and validates email plus password.
- **Repeated submissions**: every submission is validated afresh; only a successful one updates and reloads the entry.
- **Cancellation**: abandoning the flow leaves the entry unchanged; Home Assistant may surface authentication again while the coordinator still reports invalid credentials.
- **Additional entry data/options**: password merging must preserve unrelated data keys and all options rather than replacing the whole data mapping.
- **Reload after validation**: the normal entry setup/retry behavior owns any later connectivity failure; reauthentication does not add retry loops or fallback credentials.
- **Multiple failures**: failed attempts create neither entries nor additional coordinators.

## Requirements

### Functional Requirements

- **FR-001**: `FeellooConfigFlow` MUST implement `async_step_reauth(self, entry_data)` and delegate to `async_step_reauth_confirm` without creating a new entry.
- **FR-002**: Home Assistant's existing `ConfigEntryAuthFailed` handling MUST remain the trigger; the integration MUST NOT add a parallel/manual reauth initiator or change coordinator exceptions.
- **FR-003**: `async_step_reauth_confirm` MUST obtain the target with `self._get_reauth_entry()` and reuse its normalized `CONF_EMAIL` value.
- **FR-004**: The confirmation form MUST use step id `reauth_confirm`, contain one required `CONF_PASSWORD` string field, and pass the configured email as the `{email}` description placeholder.
- **FR-005**: Every submitted password MUST be checked with the existing module-level `_async_test_credentials(self.hass, email, password)` helper before persistence.
- **FR-006**: Validation failures MUST redisplay `reauth_confirm` with the helper's `invalid_auth` or `cannot_connect` error key (falling back to `invalid_auth`) and MUST NOT update or reload the entry.
- **FR-007**: Validation success MUST call `self.async_update_and_abort(reauth_entry, data_updates={CONF_PASSWORD: submitted_password})` on the existing entry and return its result without awaiting it (it is a synchronous callback). The entry's existing update listener reloads it when a real credential change is saved (upstream `async_update_entry` does not notify listeners when nothing changed); `self.hass.config_entries.async_schedule_reload(reauth_entry.entry_id)` MUST run when `reauth_entry.update_listeners` is empty or the submitted password equals the stored one, so the entry is reloaded exactly once in every case; `password_changed` MUST be computed from the stored and submitted password before the update call. `async_update_reload_and_abort` MUST NOT be used: with the update listener registered it reloads the entry a second time and logs a report diagnostic.
- **FR-008**: Reauthentication MUST NOT change the email, unique id, title, options, polling configuration, coordinator code, or number of config entries.
- **FR-009**: Passwords MUST NOT be logged, included in translation placeholders, or committed to any artifact.
- **FR-010**: English and French translations MUST define `config.step.reauth_confirm.title`, `.description`, and `.data.password`, plus `config.error.cannot_connect`; existing `config.error.invalid_auth` is reused.
- **FR-011**: A stdlib-only static regression test MUST guard the two async steps, delegation, credential-helper call, password-only schema, the non-awaited `async_update_and_abort` with password `data_updates`, the reload fallback guarded by the no-listener-or-unchanged-password condition with its pre-update `password_changed` comparison, the absence of `async_update_reload_and_abort`, failure form, and translation contract without importing Home Assistant.
- **FR-012**: `custom_components/feelloo/manifest.json` MUST change only its patch version from `1.9.7` to `1.9.8` in the same implementation commit.

### Key Entities

- **Existing config entry**: the sole object mutated on success. Its identity, email, unique id, title, options, and unrelated data are invariant; only its password changes.
- **Reauthentication flow**: a Home Assistant-owned flow linked to that entry by context entry id. It has step ids `reauth` and `reauth_confirm` and never calls entry creation.
- **Credential validation result**: the existing `(success, error_key)` result, where `error_key` is `None`, `invalid_auth`, or `cannot_connect`.

## Success Criteria

### Measurable Outcomes

- **SC-001**: In a real HA instance, an entry with rejected credentials produces a reachable `reauth_confirm` prompt instead of a missing-flow failure.
- **SC-002**: One valid submission updates the existing entry and reloads it; the post-flow entry count is unchanged and Feelloo entities recover when the service is otherwise available.
- **SC-003**: Invalid and unreachable-service attempts each show the correct English/French error and produce zero entry mutations; a subsequent valid attempt can succeed in the same flow.
- **SC-004**: `python3 tests/test_reauth_flow.py` and the pre-existing static guard both exit `0`; removing either reauth method or the `_async_test_credentials` call makes the new guard fail.
- **SC-005**: The merged fix identifies itself as manifest version `1.9.8`; a corresponding release is published after merge and review is re-requested on HACS PR #17865.

## Scope and Non-Goals

- No coordinator, API client, Firebase payload, polling, entity, service, or platform change.
- No Options flow rewrite. Its existing credential-change path already validates changed email/password data and the existing update listener reloads on credential changes.
- No reconfigure flow, migration, new dependency, new test framework, or Home Assistant installation in the development environment.
- No root-level `strings.json`: this custom integration ships finished translation files directly.
- No README, release automation, HACS workflow, or hassfest workflow redesign.

## Assumptions

- The configured email remains the account identifier for this reauthentication flow.
- Firebase accepts the same email/password validation path during reauthentication as during initial setup.
- Home Assistant 2026.x provides the documented reauth entry accessor and the `async_update_and_abort` update helper.
- The owner performs live verification in a real HA instance because Home Assistant is unavailable in this workspace.

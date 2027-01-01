# Quickstart: Verify Feelloo Reauthentication

## 1. Static Verification (Workspace or CI Shell)

From the repository root, on the implemented `1.9.8` tree:

```bash
python3 tests/test_reauth_flow.py
python3 tests/test_no_deprecated_aliases.py
python3 -m py_compile custom_components/feelloo/config_flow.py tests/test_reauth_flow.py
python3 - <<'PY'
import json
from pathlib import Path

root = Path("custom_components/feelloo")
manifest = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
assert manifest["version"] == "1.9.8", manifest["version"]
for locale in ("en", "fr"):
    data = json.loads((root / "translations" / f"{locale}.json").read_text(encoding="utf-8"))
    step = data["config"]["step"]["reauth_confirm"]
    assert "{email}" in step["description"]
    assert step["data"]["password"]
    assert data["config"]["error"]["invalid_auth"]
    assert data["config"]["error"]["cannot_connect"]
print("OK: manifest 1.9.8 and reauth translations parse")
PY
git diff --check
```

Expected result: every command exits `0`; the new guard prints its success line and the JSON check prints `OK`. Also inspect `git diff --stat` and `git diff` to confirm the declared minimal touch set and absence of credentials.

The new test must have failed on the base tree before implementation. Do not edit its assertions after implementation merely to make them pass.

## 2. Live Test Setup

Use a real Home Assistant 2026.x instance with the candidate build installed and a Feelloo test account whose password can be changed safely.

1. Record the configured email, config-entry title, entity count, and polling options. Do not record the old or new password in notes.
2. Confirm the entry initially works.
3. Change the password at Feelloo, then reload the Feelloo entry or restart Home Assistant so the integration must authenticate with its stale stored password. If an existing provider token remains valid temporarily, wait for it to expire/revoke; do not label the trigger tested until `ConfigEntryAuthFailed` actually starts reauthentication.

For a controlled disposable HA test instance only, an alternative is to stop HA, back up `.storage`, replace the Feelloo entry's stored password with a non-secret invalid value in `.storage/core.config_entries`, and start HA. Never perform this storage edit on a live production instance or while HA is running.

## 3. Live Acceptance Matrix

### L1 — Prompt and account reuse

1. Open the authentication/repair notification for Feelloo.
2. Confirm the title is the localized reauthentication title.
3. Confirm the description displays the configured email.
4. Confirm the only requested credential is **New password**; there is no email input and no pre-filled old password.

**Pass**: the flow opens at `reauth_confirm` with no missing-flow error.

### L2 — Invalid password can be retried

1. Submit a deliberately incorrect password.
2. Confirm **Invalid email or password.** (or the French equivalent) appears on the same form.
3. Confirm the existing entry and its options still exist and no duplicate was added.

**Pass**: failed validation performs no successful update/reload and the form remains available for another submission.

### L3 — Connectivity error can be retried

1. With another reauth attempt open, temporarily block the test instance's outbound access to Firebase/Feelloo.
2. Submit a password and confirm the localized `cannot_connect` message appears.
3. Restore connectivity and keep the flow available for L4.

**Pass**: timeout/client failure is distinguished from invalid credentials and does not destroy or duplicate the entry. If a controlled network block is unavailable, mark L3 **NOT RUN**, not passed.

### L4 — Successful recovery

1. Submit the valid new password.
2. Confirm Home Assistant reports successful reauthentication.
3. Confirm the entry reloads, entities become available/refresh, and cloud data resumes.
4. Confirm entry id, configured email, title, unique id, polling options, and entry/entity counts are unchanged.
5. Confirm exactly one reload of the entry was observed (no second reload from the flow) and that the log contains no `has an update listener` report_usage diagnostic. Inspect logs for unexpected reload loops, missing translation keys, or authentication errors. Verify no password is logged.

**Pass**: the same existing entry recovers with the new password and no duplicate or configuration loss.

### L4b — Unchanged valid password recovery

Trigger reauthentication while the stored password is still valid (for example a revoked or expired token reported by the coordinator), then submit that same password unchanged.

1. Confirm Home Assistant reports successful reauthentication.
2. Confirm exactly one reload of the entry was observed and the entry recovers; the log contains no `has an update listener` report_usage diagnostic.

**Pass**: an unchanged valid password still produces one reload and recovery. If this trigger cannot be produced, mark L4b **NOT RUN**, not passed.

### L5 — French rendering

Switch the HA user language to French and inspect the reauth form through a repeated test attempt, or run the matrix with a second test entry/profile. Confirm the title, description, password label, and invalid-auth error are French and `{email}` is replaced rather than shown literally.

**Pass**: no raw translation key or unresolved placeholder is visible. If only one language is exercised live, record the other as statically checked only.

### L6 — Existing Options Regression (Password/Email Change)

Open Feelloo Options and verify the existing credential-change form still validates a deliberate email + password change and retains polling settings. This checks that adding reauth did not alter the separate account-change path. Do not expand the patch to redesign Options.

## 4. Release Gate

- Coder/Reviewer: all static checks pass, the new guard's base-tree failure was observed, and the diff matches the plan.
- Owner: L1, L2, and L4 pass; L4b (unchanged valid password) passes or is explicitly recorded as not run; L3 and L5 are either passed or explicitly recorded as not run for reviewer visibility. No reload loop or secret logging is present.
- Orchestrator: after approval and merge, publish `v1.9.8`, then re-request review on `hacs/default` PR #17865 with a link to the release.

Do not claim runtime verification from the AST test alone.

# Quickstart 049 — Deprecated Alias Fix (owner guide)

Release **1.9.2** removes the warning Home Assistant 2026.11.3 logs at startup:

```
The deprecated alias TrackerEntity was used from feelloo. It will be removed in HA Core 2027.6.
```

Nothing changes for you: same entities, same names, same states. It's an internal import-path
fix so the integration keeps working when HA Core 2027.6 removes the old alias.

## Why you can ignore it safely — until you can't

The warning is HA telling us the integration imports a class through a path HA promised to
delete in **2027.6**. Until then everything works; at 2027.6 the integration would fail to
load. 1.9.2 imports the exact same class from its public, supported path. No configuration,
no migration, no re-auth needed.

## Install the fix

1. HACS → **Feelloo** → update to **1.9.2** (or copy `custom_components/feelloo/` from tag
   `v1.9.2` manually).
2. **Restart Home Assistant** (a full restart is the reliable check — reloading the
   integration can reuse an already-imported module and would not prove anything).

## Verify the warning is gone

1. After restart, open **Settings → System → Logs** (or the full log download).
2. Search for `deprecated alias`. The `TrackerEntity` warning from `feelloo` must be gone.
   - Note: HA logs each deprecated alias **once** per integration. If you see the warning
     with an old timestamp from before the update, clear the log / reload the log view.
3. Sanity-check the integration: **Settings → Devices & Services → Feelloo** shows version
   **1.9.2**, and your cat's `device_tracker.*` entity still shows the map position with
   its picture and attributes.

## Optional command-line check (on the HA host)

From the repo root (or wherever your copy of the integration lives):

```bash
grep -rn "device_tracker.config_entry" custom_components/
# → must return nothing

python3 tests/test_no_deprecated_aliases.py
# → "OK: no deprecated alias imports found" (exit 0)
```

Any hit = something re-imported a deprecated path; report it before updating.

## If something looks wrong

- **Entities missing after restart:** that would NOT be this fix (the imported class is
  identical — verified against HA source). Check the log for a different error and report it;
  rolling back to v1.9.1 is always possible via HACS, and 1.9.1 will keep working until
  HA Core 2027.6.
- **Warning still present after the update:** confirm you actually restarted (not just
  reloaded) and that HACS installed 1.9.2 (Settings → Devices & Services → Feelloo shows
  the version).

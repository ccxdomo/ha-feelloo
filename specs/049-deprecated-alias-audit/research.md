# Research 049 — Import Audit (ha-feelloo @ 1ac23fb)

**Verification date:** 2026-11-29
**Reference version:** Home Assistant Core **2026.11.3** (GitHub `home-assistant/core`, tag `2026.11.3`, raw `homeassistant/…` files fetched 2026-11-29)
**Method:** every statement below was checked against the actual HA source at that tag (or the repo at commit `1ac23fb`), never from memory. Status key: **PROUVE** = verified against source; **SUPPOSE** = unverified assumption (none remained at the end of the audit).

## 1. The warning's exact source

HA log line (owner's install, Core 2026.11.3, `helpers/deprecation.py:297`):

```
The deprecated alias TrackerEntity was used from feelloo. It will be removed in HA Core 2027.6.
```

Verified in `homeassistant/components/device_tracker/config_entry.py` @ 2026.11.3:

```python
_DEPRECATED_TrackerEntity = DeprecatedAlias(
    _TrackerEntity, "homeassistant.components.device_tracker.TrackerEntity", "2027.6"
)
```

The module is a pure compatibility shim: it re-imports from `device_tracker/__init__.py`
(`_TrackerEntity` line 16) and exposes everything via the deprecated-alias machinery
(`__getattr__ = partial(check_if_deprecated_constant, …)`). Same-module deprecated aliases:
`TrackerEntity`, `BaseTrackerEntity`, `TrackerEntityDescription`, `SourceType` —
**all removal 2027.6** (PROUVE, `config_entry.py:20-38`).

The canonical, public symbol exists in `homeassistant/components/device_tracker/__init__.py`
@ 2026.11.3: `TrackerEntity` is defined there (imported into `__init__` from the same
package internals, lines 49-53) and exported in `__all__` (line 110). `SourceType` is
likewise exported (line 109; defined in `device_tracker/const.py:21`). **The only trigger in
the repo is `device_tracker.py:10`.**

Note: the runtime warning reports only the **first** deprecated alias encountered per
importing integration, which is why a naive grep for "one hit is enough" is not a valid
audit method — hence the full inventory below.

## 2. Exhaustive `homeassistant.*` import inventory

All `custom_components/feelloo/*.py` files, every `homeassistant.*` import (file:line →
symbol ← source module → status at HA Core 2026.11.3, PROUVE = source-verified):

| File:line | Symbol | Source module | Status @ 2026.11.3 |
|---|---|---|---|
| `device_tracker.py:9` | `SourceType` | `components.device_tracker.__init__` | PROUVE public (`__all__` :109; class in `device_tracker/const.py:21`) |
| `device_tracker.py:10` | `TrackerEntity` | `components.device_tracker.config_entry` | **PROUVE DEPRECATED** — alias shim, **removal 2027.6** (the fix) |
| `device_tracker.py:11` | `ConfigEntry` | `config_entries` | PROUVE public (class @ `config_entries.py:441`) |
| `device_tracker.py:12` | `HomeAssistant`, `callback` | `core` | PROUVE public (`core.py`; no deprecation) |
| `device_tracker.py:13` | `AddEntitiesCallback` | `helpers.entity_platform` | PROUVE public (`entity_platform.py:137`, Protocol) |
| `device_tracker.py:14` | `CoordinatorEntity` | `helpers.update_coordinator` | PROUVE public (`update_coordinator.py:706`) |
| `device_tracker.py:15` | `slugify` | `util` | PROUVE public (`util/__init__.py`) |
| `binary_sensor.py:7-10` | `BinarySensorEntity`, `BinarySensorDeviceClass` | `components.binary_sensor.__init__` | PROUVE public (exported; no deprecated markers in module) |
| `binary_sensor.py:11` | `ConfigEntry` | `config_entries` | PROUVE public |
| `binary_sensor.py:12` | `HomeAssistant` | `core` | PROUVE public |
| `binary_sensor.py:13` | `AddEntitiesCallback` | `helpers.entity_platform` | PROUVE public |
| `binary_sensor.py:14` | `CoordinatorEntity` | `helpers.update_coordinator` | PROUVE public |
| `button.py:8` | `ButtonEntity` | `components.button.__init__` | PROUVE public |
| `button.py:9` | `ConfigEntry` | `config_entries` | PROUVE public |
| `button.py:10` | `HomeAssistant` | `core` | PROUVE public |
| `button.py:11` | `HomeAssistantError` | `exceptions` | PROUVE public (`exceptions.py:33`) |
| `button.py:12` | `AddEntitiesCallback` | `helpers.entity_platform` | PROUVE public |
| `button.py:13` | `CoordinatorEntity` | `helpers.update_coordinator` | PROUVE public |
| `config_flow.py:12` | `ConfigFlow`, `ConfigEntry`, `OptionsFlow` | `config_entries` | PROUVE public (classes @ :3230 / :441 / :4211; module's deprecated constants are `CONN_CLASS_*` only, :253-258, unused here) |
| `config_flow.py:13` | `callback` | `core` | PROUVE public |
| `config_flow.py:14` | `FlowResult` | `data_entry_flow` | PROUVE public & **not deprecated** (`data_entry_flow.py:169`, generic TypedDict; no alias machinery in module) — advisory, see §3 |
| `config_flow.py:15` | `cv` (module) — used: `cv.boolean` | `helpers.config_validation` | PROUVE public (`config_validation.py:217`; module's deprecation helpers are for YAML keys, not these validators) |
| `config_flow.py:16` | `async_get_clientsession` | `helpers.aiohttp_client` | PROUVE public (`aiohttp_client.py:221`; no deprecation) |
| `coordinator.py:10` | `HomeAssistant`, `callback` | `core` | PROUVE public |
| `coordinator.py:11` | `ConfigEntry` | `config_entries` | PROUVE public |
| `coordinator.py:12` | `ConfigEntryAuthFailed` | `exceptions` | PROUVE public (`exceptions.py:264`) |
| `coordinator.py:13` | `DataUpdateCoordinator`, `UpdateFailed` | `helpers.update_coordinator` | PROUVE public (`:72` / `:48`; no deprecated aliases in module) |
| `coordinator.py:14` | `async_track_time_interval` | `helpers.event` | PROUVE public (`event.py:1519`; no deprecation) |
| `coordinator.py:15` | `async_get` | `helpers.device_registry` | PROUVE public (`device_registry.py:4837`; module deprecations concern multi-entry device-info properties, unused here) |
| `coordinator.py:16` | `async_get_clientsession` | `helpers.aiohttp_client` | PROUVE public |
| `coordinator.py:17` | `dt` (module, `dt_util`) | `util.dt` | PROUVE public (`util/dt.py`) |
| `__init__.py:6` | `ConfigEntry` | `config_entries` | PROUVE public |
| `__init__.py:7` | `Platform` | `const` | PROUVE public (`const.py:35` explicit reexport `Platform = EntityPlatforms`; no deprecation) |
| `__init__.py:8` | `HomeAssistant` | `core` | PROUVE public |
| `__init__.py:9` | `HomeAssistantError` | `exceptions` | PROUVE public |
| `__init__.py:10` | `cv` (module) — used: `cv.positive_int` (:34) | `helpers.config_validation` | PROUVE public (`config_validation.py:184`) |
| `__init__.py:11` | `UpdateFailed` | `helpers.update_coordinator` | PROUVE public |
| `number.py:7` | `NumberEntity` | `components.number.__init__` | PROUVE public |
| `number.py:8` | `ConfigEntry` | `config_entries` | PROUVE public |
| `number.py:9` | `EntityCategory` | `const` | PROUVE public (`const.py:1026`, StrEnum; module's deprecated constants are `ATTR_VIA_DEVICE`/`CONCENTRATION_*`, unused here) |
| `number.py:10` | `HomeAssistant`, `callback` | `core` | PROUVE public |
| `number.py:11` | `AddEntitiesCallback` | `helpers.entity_platform` | PROUVE public |
| `number.py:12` | `CoordinatorEntity` | `helpers.update_coordinator` | PROUVE public |
| `sensor.py:9` | `SensorEntity`, `SensorDeviceClass`, `SensorStateClass` | `components.sensor.__init__` | PROUVE public |
| `sensor.py:10` | `ConfigEntry` | `config_entries` | PROUVE public |
| `sensor.py:11` | `EntityCategory` | `const` | PROUVE public |
| `sensor.py:12` | `HomeAssistant` | `core` | PROUVE public |
| `sensor.py:13` | `AddEntitiesCallback` | `helpers.entity_platform` | PROUVE public |
| `sensor.py:14` | `CoordinatorEntity` | `helpers.update_coordinator` | PROUVE public |
| `switch.py:7` | `SwitchEntity` | `components.switch.__init__` | PROUVE public |
| `switch.py:8` | `ConfigEntry` | `config_entries` | PROUVE public |
| `switch.py:9` | `EntityCategory` | `const` | PROUVE public |
| `switch.py:10` | `HomeAssistant`, `callback` | `core` | PROUVE public |
| `switch.py:11` | `HomeAssistantError` | `exceptions` | PROUVE public |
| `switch.py:12` | `AddEntitiesCallback` | `helpers.entity_platform` | PROUVE public |
| `switch.py:13` | `async_get` | `helpers.entity_registry` | PROUVE public (`entity_registry.py:2765`; the module's 2027.2 deprecation is `async_get_available_entity_id`, unused here) |
| `switch.py:14-15` | `CoordinatorEntity`, `UpdateFailed` | `helpers.update_coordinator` | PROUVE public |

**Non-`homeassistant` imports** (`asyncio`, `logging`, `math`, `os`, `datetime`, `typing`, `aiohttp`, `voluptuous`) are stdlib/PyPI and out of HA-deprecation scope.

**Verdict: exactly one deprecated-alias import exists in the component** —
`device_tracker.py:10`. No `SUPPORT_*`/`ATTR_*` legacy constants, no legacy platform imports,
no `helpers.*` deprecated reexports are used anywhere.

## 3. Advisory (non-blocking, not bundled into this fix)

`config_flow.py:14` — `from homeassistant.data_entry_flow import FlowResult`, used only as
return-type annotations (`config_flow.py:90`, `:128`). **PROUVE public and non-deprecated at
2026.11.3** — it is the generic flow-result TypedDict, still used by HA core itself
(`data_entry_flow.py:169`, `FlowManager` machinery). However, the HA developer convention
since 2024.3 is to annotate config/options flows with `ConfigFlowResult`
(`config_entries.py:327`), the config-flow-specific subtype. This is a **type-annotation
tidiness item, not a deprecation**: no runtime warning, no removal date. Recommendation:
report separately, fold into any future config_flow work; do **not** mix into the 1.9.2
one-line fix (keep the diff reviewable and the behavior provably untouched).

## 4. Public-path availability for supported HA range

`hacs.json` declares minimum HA `2024.12.0`. `TrackerEntity` has been exported from
`homeassistant/components/device_tracker/__init__.py` since long before 2024.12 (the
`config_entry` shim predates the split that created this warning). **PROUVE for 2026.11.3
(§2); SUPPOSE-free reasoning for older versions:** no minimum-version bump is required and
`hacs.json` must not change. If the Coder wants belt-and-braces evidence, a raw fetch of
`device_tracker/__init__.py` at tag `2024.12.0` showing `TrackerEntity` in `__all__` closes
the historical range (optional; the 2026.11.3 target is the one that emitted the warning).

## 5. Release traces in the repo (what holds the version)

- `custom_components/feelloo/manifest.json` — `"version": "1.9.1"`: the **only** version
  field in the integration. Bump to 1.9.2 here (PROUVE by inspection @ `1ac23fb`).
- `hacs.json` — no version field (name, content_in_root, country, `homeassistant: 2024.12.0`,
  render_readme, iot_class). Nothing to update (PROUVE).
- `README.md` / `README_FR.md` — no version references (grep verified @ `1ac23fb`). Optional
  changelog line only; not required.
- Git conventions: tags `v1.x.y` up to `v1.9.1`; commits conventional (`fix:`, `feat:`,
  `chore:`). Release = commit + tag `v1.9.2`.

## 6. Regression-guard feasibility notes

- The repo has **no** `tests/`, no pytest config, no CI (verified @ `1ac23fb`, same state as
  specs 047/048 documented). The dev host has no HA install (047 verification.md §1) — so
  any guard must not import `homeassistant`.
- Python's stdlib `ast` is sufficient: the failure mode is a **static import path**, fully
  visible in the AST. No HA runtime, no mocking, no fixtures needed.
- HACS packaging: `content_in_root: false` → HACS installs only `custom_components/feelloo/`.
  A top-level `tests/` directory is never shipped to users; zero packaging risk.
- Cost: ~60 lines, single file, zero dependencies. Benefit: the exact 2027.6 breakage class
  (silent alias warnings → hard break on removal) is caught before release by a command the
  owner can run on the Pi: `python3 tests/test_no_deprecated_aliases.py`.

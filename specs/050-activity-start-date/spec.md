# Spec 050 — Activity API `start_date` Format

**Component:** `custom_components/feelloo/` (HACS custom component), version 1.9.2 → 1.9.3  
**Repository:** `ccxdomo/ha-feelloo`, branch `main`, pinned at commit `5f3a761` (`v1.9.2`)  
**Source issue:** [ccxdomo/ha-feelloo#3](https://github.com/ccxdomo/ha-feelloo/issues/3), opened by `Its-my-right` on 2026-12-28  
**Binding contract:** `contracts/activity-start-date.md`  
**Change class:** targeted corrective patch; no entity, configuration, polling, or endpoint redesign

## 1. Problem

The daily `rest`, `calm`, and `active` activity sensors remain at `0` in Home Assistant while the official Feelloo application reports real values. GPS, battery, and ring functionality are unaffected.

The issue reporter observed the official application calling:

```text
GET /users/cats/0/activity?period_type=day&start_date=Mon+Dec+28+2026
```

The integration currently sends `start_date=2026-12-28`. The API accepts that value without an HTTP error but returns zero averages and an empty `history`, making this a silent data-format failure rather than an availability failure.

At base commit `5f3a761`, all three activity coordinators use ISO formatting in `custom_components/feelloo/coordinator.py`:

| Coordinator | Base location | Period | Selected date | Current value |
|---|---:|---|---|---|
| `FeellooActivityCoordinator` | `:585` | `day` | `dt_util.now()` | `%Y-%m-%d` |
| `FeellooActivityWeekCoordinator` | `:630` | `week` | Monday of the current week | `%Y-%m-%d` |
| `FeellooActivityMonthCoordinator` | `:675` | `month` | First day of the current month | `%Y-%m-%d` |

Only the serialization of those selected dates is defective. Date selection, request cadence, response handling, and sensors are outside the root cause.

## 2. User story

> As a Feelloo user viewing my cat in Home Assistant, I want daily, weekly, and monthly activity requests to use the same English date representation as the official application, so that rest/calm/active percentages and activity history contain the real cloud data regardless of the Home Assistant host locale.

## 3. Binding scope decisions

1. **One deterministic formatter.** Add one private helper in `coordinator.py`, using fixed English weekday and month tables. Do not use locale-sensitive `%a`/`%b`, `calendar.day_abbr`, `calendar.month_abbr`, or process-locale mutation.
2. **Minimal product diff.** Reuse that helper at exactly the three existing activity call sites. Do not add a product module, configuration option, entity, dependency, or API abstraction for this patch.
3. **Date selection is frozen.** Day remains today according to `dt_util.now()`; week remains `now - timedelta(days=now.weekday())`; month remains `now.replace(day=1)`. No UTC conversion or new timezone rule.
4. **One observed format, two explicit assumptions.** The application format is observed for `day` only. Applying it to `week` and `month` is required by this spec but remains an assumption until live verification. Two-digit, zero-padded day-of-month is inferred from JavaScript `Date.toDateString()` semantics and must also be checked live on a month start.
5. **Stdlib verification.** Extend the existing `specs/047-polling-control/verification-harness.py`; it already stubs Home Assistant/aiohttp and imports the real coordinator. Prove both formatter output and the exact `params` dictionaries passed by all three coordinators. Do not introduce pytest, HA test fixtures, network access, or a new dependency.
6. **Documentation.** The READMEs already describe the intended activity behavior and need no wire-format implementation detail. Do not create a CHANGELOG file solely for this fix. Use the 1.9.3 release notes and issue #3 closure to record the user-visible correction.

## 4. Numbered acceptance criteria

### AC1 — Exact, deterministic date representation

For every valid `datetime.date` or `datetime.datetime` supplied to the formatter, the result is exactly:

```text
<Eee> <Mmm> <DD> <YYYY>
```

Example: `Mon Dec 28 2026`. Weekday and month names are fixed English abbreviations, the day of month is two digits (`01` through `31`), the year is four digits, and separators are single ASCII spaces. The returned params value contains literal spaces, never pre-encoded `+` or `%20`.

### AC2 — Locale independence

Formatter output is byte-identical under English, French, German, C, and any other process `LC_TIME` locale. The implementation performs no locale lookup and calls no locale-sensitive formatting API. A French HA process must still produce `Mon Dec 28 2026`, never `lun. déc. 28 2026`.

### AC3 — Daily coordinator

`FeellooActivityCoordinator._async_update_data` passes the formatter the unchanged result of `dt_util.now()` and sends:

```python
{"period_type": "day", "start_date": "Mon Dec 28 2026"}
```

when `dt_util.now()` is frozen to 2026-12-28. The endpoint remains `ENDPOINT_ACTIVITY.format(cat_id=cat_id)` and the method remains `GET`.

### AC4 — Weekly coordinator

`FeellooActivityWeekCoordinator` still subtracts `now.weekday()` days to select Monday, then formats that date with the same helper. With `now = 2027-01-03` (Sunday), it sends `start_date = "Mon Dec 28 2026"`, proving both Sunday boundary handling and cross-year behavior. `period_type=week` and all other request behavior remain unchanged.

### AC5 — Monthly coordinator

`FeellooActivityMonthCoordinator` still uses `now.replace(day=1)`, then formats that date with the same helper. With `now = 2026-12-28`, it sends `start_date = "Tue Dec 01 2026"`. `period_type=month` and all other request behavior remain unchanged.

### AC6 — No collateral behavior change

No endpoint, query-parameter name, period value, HTTP method, payload parsing, cat iteration, exception handling, sensor/unique_id, entity availability, polling interval, polling setting, refresh behavior, authentication, translation, or config-entry schema changes. `hacs.json` remains untouched.

### AC7 — Formatter tests

The existing stdlib harness gains deterministic cases covering:

- the issue example (`2026-12-28` → `Mon Dec 28 2026`);
- every weekday Monday through Sunday with exact expected strings;
- every month January through December with exact expected strings;
- single-digit day zero-padding;
- Monday and Sunday boundaries;
- December/January and year rollover;
- leap-day input (`2028-02-29`);
- both `date` and aware `datetime` inputs;
- locale invariance for every available test locale, with unavailable locales explicitly skipped rather than silently reported as tested;
- a structural check that the helper does not call `strftime`, `locale`, or `calendar` APIs.

### AC8 — Dynamic coordinator request tests

With HA stubbed and `homeassistant.util.dt.now` frozen, the harness executes the real `_async_update_data` methods and captures `FeellooAuthManager.async_api_request` arguments. It proves the exact method, activity endpoint, and complete params dictionary for day, week, and month. At minimum, it runs the Monday 2026-12-28 and Sunday 2027-01-03 scenarios from AC3–AC5. Empty captures or checking only a formatter in isolation do not satisfy this criterion.

### AC9 — Regression suite

The following complete successfully on the fixed tree:

```bash
python3 tests/test_no_deprecated_aliases.py
python3 specs/047-polling-control/verification-harness.py
python3 -m py_compile custom_components/feelloo/coordinator.py specs/047-polling-control/verification-harness.py
```

All pre-existing harness checks must remain green; the Coder records the new total rather than reusing the historical `403/403` count.

### AC10 — Live day → week → month validation

After installing 1.9.3 and restarting HA, the owner validates in order:

1. daily averages/history agree with the official app and are no longer the spurious zero/empty response;
2. weekly rest/calm/action values agree with the official app for the week beginning Monday;
3. monthly rest/calm/action values agree with the official app for the month beginning day `01`.

The week/month checks close the explicitly unobserved-format assumption. If day passes but either other period fails, release acceptance stops and the official application traffic for that period must be captured before changing the formatter again.

### AC11 — Version and release record

`custom_components/feelloo/manifest.json` changes only from `1.9.2` to `1.9.3`. Release notes state that activity dates now match the official app and credit/reference issue #3. README.md and README_FR.md remain unchanged because their documented user-facing behavior is already correct; no standalone CHANGELOG exists or is introduced.

### AC12 — Reviewable diff and evidence

The implementation touch set is limited to:

- `custom_components/feelloo/coordinator.py`;
- `custom_components/feelloo/manifest.json`;
- `specs/047-polling-control/verification-harness.py`;
- this `specs/050-activity-start-date/` artifact set, including recorded verification results.

The Coder records exact commands and outputs in `verification.md`; the Reviewer can trace every AC to code or test evidence.

## 5. Non-goals

- No ISO-date support elsewhere, generalized date library, or new public utility module.
- No changes to activity sensor parsing, clamping, averaging, history, names, or unique_ids.
- No retry, workaround for zero responses, response validation, or synthetic fallback values.
- No polling cadence or request-count change.
- No manual URL encoding and no change to `aiohttp` params handling.
- No timezone refactor, locale configuration, or HA minimum-version change.
- No migration, reload behavior change, new service, new platform, or new test framework.
- No speculative alternate week/month format if live evidence is missing; gather evidence first.

## 6. Definition of done

AC1–AC9 and AC11–AC12 are proven locally and reviewed. AC10 is initially **PENDING LIVE** and must be completed by the owner before final release acceptance. The patch restores real activity data while leaving every non-activity behavior byte-for-byte or semantically unchanged.

# Research 050 — Activity `start_date`

**Repository base:** `5f3a761` (`v1.9.2`)  
**Research date:** 2026-12-28  
**Primary evidence:** [issue #3](https://github.com/ccxdomo/ha-feelloo/issues/3), author `Its-my-right`  
**Evidence labels:** **VERIFIED** = directly inspected; **REPORTED** = supplied by the issue reporter; **INFERRED** = a reasoned assumption requiring live closure.

## 1. Issue evidence and symptom

The reporter states that rest, calm, and active activity values stay at zero in HA while the official application displays values; GPS, battery, and ring still work. The official application was observed calling (**REPORTED**, issue body read on 2026-12-28):

```text
/users/cats/0/activity?period_type=day&start_date=Mon+Dec+28+2026
```

The reporter also states that the ISO date used by the integration returns no API error but zero averages and an empty `history`, and that locally applying the proposed correction makes the sensors report correctly (**REPORTED**). No issue comments or additional packet captures existed when this research was written (**VERIFIED** via the issue API).

The `+` characters are ordinary application/x-www-form-urlencoded representations of spaces in a URL query. The Python params value is therefore `Mon Dec 28 2026`, not a string containing plus signs.

## 2. Faulty code inventory at `5f3a761`

All three request sites are in `custom_components/feelloo/coordinator.py` (**VERIFIED**):

### Day — base `:585`

```python
today = dt_util.now().strftime("%Y-%m-%d")
...
params={"period_type": "day", "start_date": today}
```

### Week — base `:624-630`

```python
now = dt_util.now()
monday = now - timedelta(days=now.weekday())
start_date = monday.strftime("%Y-%m-%d")
...
params={"period_type": "week", "start_date": start_date}
```

### Month — base `:673-675`

```python
now = dt_util.now()
first_day = now.replace(day=1)
start_date = first_day.strftime("%Y-%m-%d")
...
params={"period_type": "month", "start_date": start_date}
```

The endpoint is built from the same `ENDPOINT_ACTIVITY` constant in each class and passed to `auth.async_api_request("GET", ...)` (**VERIFIED**). `async_api_request` passes `params` directly to `aiohttp` at base `:151` (and the auth-retry path at `:156`). Consequently, no manual query escaping belongs in this fix (**VERIFIED**).

## 3. Why fixed English tables are required

Python's `strftime("%a %b %d %Y")` delegates abbreviated weekday/month names to the process `LC_TIME` locale. Home Assistant installations commonly run under a non-English locale; a French locale can yield abbreviated names such as `lun.` and `déc.`. That would not reproduce the observed ASCII English API value.

A deterministic implementation instead indexes immutable tuples:

```text
weekday(): 0..6 → Mon, Tue, Wed, Thu, Fri, Sat, Sun
month:    1..12 → Jan, Feb, Mar, Apr, May, Jun, Jul, Aug, Sep, Oct, Nov, Dec
```

The helper needs only the input's `weekday()`, `month`, `day`, and `year`. It does not read or mutate global locale state. `datetime` is a subclass of `date`, so one `date`-annotated helper accepts both existing aware `dt_util.now()` values and plain test dates.

## 4. Day-of-month padding and JavaScript relationship

The sole captured example uses day `28`, so it cannot distinguish `Dec 01 2026` from `Dec 1 2026` (**VERIFIED limitation**).

The observed shape matches JavaScript `Date.prototype.toDateString()`: weekday, month, two-digit day, four-digit year. A local Node runtime check on 2026-12-28 produced (**VERIFIED** for the runtime, not a new app capture):

```text
2026-12-28T12:00:00Z Mon Dec 28 2026
2026-01-01T12:00:00Z Thu Jan 01 2026
2026-12-01T12:00:00Z Tue Dec 01 2026
2026-12-31T12:00:00Z Thu Dec 31 2026
```

The contract therefore uses zero-padded `DD`. This is **INFERRED** for Feelloo, and monthly live verification is important because every monthly request exercises day `01`.

## 5. Date-selection behavior that must not change

The integration already asks HA's `dt_util.now()` for the current local aware datetime. This spec does not replace it with `date.today()`, `utcnow()`, or a new timezone conversion.

| Period | Existing selected date | Reason to preserve |
|---|---|---|
| Day | Current local date | Matches the integration's established HA-local reporting day |
| Week | `now - timedelta(days=now.weekday())` | Python Monday=0 makes this Monday for every weekday, including Sunday and cross-year weeks |
| Month | `now.replace(day=1)` | Preserves local timezone while selecting the first day; formatter discards time fields |

Changing only the final serialization minimizes risk and directly addresses the reported root cause.

## 6. Verification infrastructure found in the repository

- `tests/test_no_deprecated_aliases.py` is stdlib-only and can run directly with `python3`; no pytest or HA installation is required (**VERIFIED**).
- `specs/047-polling-control/verification-harness.py` is the repository's established stdlib integration harness. It installs stubs for `homeassistant`, `aiohttp`, and `voluptuous`, imports the real integration modules, provides fake HA entries/coordinators, and runs through `asyncio` (**VERIFIED**).
- Its `homeassistant.util.dt.now` stub can be temporarily replaced with a fixed aware datetime. Its activity coordinators can be built through `setup_secondaries()`, with the main coordinator and cat list registered in `hass.data` exactly as expected by `_async_update_data` (**VERIFIED**).
- A scripted auth double can capture the complete `(method, endpoint, json_payload, params)` invocation. Existing `FakeAuth.calls` tuples are consumed by older tests; the 050 addition must preserve their shape and add a separate capture channel or use a dedicated subclass rather than weakening old assertions.
- The harness has a hard-coded repository path and makes no network calls. The new tests must preserve both properties.

This infrastructure makes an AST-only guard unnecessary: the actual coordinator methods can be executed and their real request params asserted without installing HA.

## 7. Documentation and release metadata

- `manifest.json` is `1.9.2` at `5f3a761`; the patch release is `1.9.3` (**VERIFIED**).
- `hacs.json` has no integration version field and requires no change (**VERIFIED in spec 049 and unchanged at this base**).
- README.md and README_FR.md already advertise rest/calm/action activity values and history. They do not document the ISO wire format, so no existing statement becomes false after this fix (**VERIFIED**).
- There is no CHANGELOG file at repository root (**VERIFIED**). Release notes plus the linked issue are the appropriate user-facing record; creating a new documentation system would be scope creep.

## 8. Open unknowns and closure plan

| Unknown | Current decision | Closure evidence |
|---|---|---|
| Does the official app use the same shape for `week`? | Yes; use the shared formatter (**INFERRED**) | Live weekly values agree with app; capture app request only if this fails |
| Does it use the same shape for `month`? | Yes; use the shared formatter (**INFERRED**) | Live monthly values agree with app |
| Is day `01` zero-padded by the app/API? | Yes, matching JS `toDateString()` (**INFERRED**) | Monthly request for day `01` returns app-consistent data |
| Does URL encoding matter beyond normal params encoding? | No; pass literal spaces to aiohttp (**VERIFIED code path**, standard query encoding) | Dynamic params test plus live day result |

A zero response can be legitimate for a cat with no activity. Live comparisons must therefore use the same cat and period close in time to the official app; “nonzero” alone is not the acceptance oracle. App-consistent zeros are valid, while zero averages plus empty history in HA alongside nonzero app data reproduce the bug.

## 9. Research conclusion

The evidence supports a single-purpose serialization patch at three known call sites. Fixed English tables eliminate locale dependence; existing date arithmetic and aiohttp params handling stay intact. The existing stdlib harness can provide strong dynamic proof, while the two unobserved period formats remain honestly marked pending live verification rather than being presented as confirmed API facts.

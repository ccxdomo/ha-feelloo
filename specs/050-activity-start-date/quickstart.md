# Quickstart 050 — Verify Activity Dates in 1.9.3

Release **1.9.3** changes the date sent to Feelloo's activity API from ISO (`2026-12-28`) to the official application's English form (`Mon Dec 28 2026`). It affects only daily, weekly, and monthly activity requests. Your entities, settings, polling intervals, GPS, battery, and ring behavior do not change.

## Install

1. Update Feelloo to **1.9.3** through HACS, or copy the release's `custom_components/feelloo/` directory manually.
2. Perform a full Home Assistant restart.
3. Confirm the integration reports version **1.9.3**.

No re-authentication, options migration, entity recreation, or locale change is needed.

## Verify in this order: day → week → month

Use the same cat in Feelloo and Home Assistant, and compare values close in time so normal activity changes do not create false mismatches. The **Refresh Data** button can fetch all periods on demand.

### 1. Daily activity

1. Open the cat's daily **Activity Rest**, **Activity Calm**, and **Activity Action** sensors in HA.
2. Compare their percentages with the current day in the official app.
3. Open the activity sensor's `history` attribute where available.

**Pass:** HA reflects the app; the previous failure signature (zero averages with empty history while the app has data) is gone. If the app itself reports zero, matching zeros are valid.

**Fail:** daily values still show the old zero/empty-history signature. Do not treat a successful HTTP request as sufficient; capture sanitized logs and report issue #3.

### 2. Weekly activity

1. Compare the cat's weekly rest/calm/action percentages with the official app.
2. Ensure both views represent the current week beginning Monday.

**Pass:** weekly values agree with the app. This confirms the previously unobserved week-date assumption.

**Fail:** daily works but weekly remains zero/empty while the app has data. Stop release acceptance for week and capture the official app's weekly request, especially its `start_date`. Do not guess another format.

### 3. Monthly activity

1. Compare the cat's monthly rest/calm/action percentages with the official app.
2. Ensure both views represent the current month beginning on day 1.

**Pass:** monthly values agree with the app. This confirms both the month-date assumption and the accepted `01` day padding.

**Fail:** daily works but monthly remains zero/empty while the app has data. Stop release acceptance for month and capture the official app's monthly request.

### 4. Regression sanity check

Confirm that:

- GPS position and battery still update as before;
- the ring action still works when supported by the cat/tag;
- existing activity entity names and IDs are unchanged;
- polling controls retain their configured values;
- no new Feelloo warnings/errors appear in the HA log.

## What the request should look like

For Monday 2026-12-28, the params passed by the integration are:

```text
day    → period_type=day,   start_date=Mon Dec 28 2026
week   → period_type=week,  start_date=Mon Dec 28 2026
month  → period_type=month, start_date=Tue Dec 01 2026
```

On the URL wire, spaces may appear as `+` or `%20`; both are normal query encoding. The integration deliberately passes literal spaces to aiohttp and does not build an encoded date string itself.

English abbreviations are intentional even on a French Home Assistant host. Do not translate `Mon`, `Dec`, etc.

## Optional local checks for a developer

From the repository root, with no Home Assistant installation or credentials required:

```bash
python3 tests/test_no_deprecated_aliases.py
python3 specs/047-polling-control/verification-harness.py
```

The harness freezes time and captures the real coordinator request params. It makes no Feelloo or Firebase network calls.

## Rollback and reporting

HACS can restore **1.9.2**, but that version retains the activity-date bug. Before reporting a failure, note:

- whether day, week, or month fails;
- whether the official app has nonzero data for the same cat/period;
- a sanitized HA log excerpt;
- for week/month only, the official app's captured `start_date` if available.

Never post credentials, bearer tokens, personal location data, or complete private response payloads.

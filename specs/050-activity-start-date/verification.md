# Verification Record 050 — Activity `start_date`

**Base:** `5f3a761` (`v1.9.2`)  
**Target:** 1.9.3  
**Contract:** `specs/050-activity-start-date/contracts/activity-start-date.md`  
**Status:** LOCAL COMPLETE — local checks recorded below by the Coder; nothing committed or pushed  
**Live status:** PENDING OWNER; week/month formats are assumptions until L2/L3 pass

## 1. Environment and scope

- Implementation date: 2026-12-28; Python 3.13.5 (stdlib only).
- No Home Assistant installation, pytest, credentials, or network access was needed; no Feelloo/Firebase call was made.
- Locales available on this host (`locale -a`): `C`, `C.utf8`, `en_GB.utf8`, `POSIX`.
  - Exercised for `LC_TIME`: `en_GB.UTF-8`, `C.utf8`, `C`.
  - Skipped (not installed): `fr_FR.UTF-8`, `de_DE.UTF-8`, `es_ES.UTF-8`, `it_IT.UTF-8`, `nl_NL.UTF-8`.
- Files changed against `5f3a761` (authorized touch set only):
  - `custom_components/feelloo/coordinator.py` — helper + `date` import + three serialization replacements
  - `custom_components/feelloo/manifest.json` — `1.9.2` → `1.9.3`
  - `specs/047-polling-control/verification-harness.py` — Spec 050 suites, docstring, runner
  - `specs/050-activity-start-date/**` — spec artifacts (untracked, this record)
- Deviations from the contract: none in the product code. One proof limitation is recorded in §3.1 (F6, non-English locale not installed).

## 2. Static and dynamic local checks

| # | Check | Command / method | Expected | Actual result |
|---|---|---|---|---|
| S1 | Compile | `python3 -m py_compile custom_components/feelloo/coordinator.py specs/047-polling-control/verification-harness.py` | exit 0 | exit 0 |
| S2 | Existing import guard | `python3 tests/test_no_deprecated_aliases.py` | exit 0, no deprecated alias | exit 0, `OK: no deprecated Home Assistant alias imports in custom_components/feelloo` |
| S3 | Full stdlib harness | `python3 specs/047-polling-control/verification-harness.py` | exit 0; every old + new check passes | exit 0, `=== 425/425 checks passed ===` (403 pre-existing + 22 Spec 050) |
| S4 | Version | parse `custom_components/feelloo/manifest.json` | `1.9.3` | `1.9.3` |
| S5 | Old activity serialization absent | `grep -n 'strftime("%Y-%m-%d")' custom_components/feelloo/coordinator.py` | no activity-date hit | no output, exit 1 |
| S6 | Whitespace | `git diff --check 5f3a761` | no output, exit 0 | no output, exit 0 |
| S7 | Frozen files | `git diff 5f3a761 -- hacs.json README.md README_FR.md` | empty | empty |
| S8 | Diff scope | `git diff --stat 5f3a761` | only authorized files | 3 files: coordinator.py, manifest.json, verification-harness.py |

Real terminal output:

```text
## S1
exit=0
## S2
OK: no deprecated Home Assistant alias imports in custom_components/feelloo
exit=0
## S3
=== 425/425 checks passed ===
exit=0
## S4
1.9.3
## S5
exit=1 (1 = no hit)
## S5b any strftime in coordinator:
exit=1
## S6
exit=0
## S7
[end S7]
## S8
 custom_components/feelloo/coordinator.py          |  21 +-
 custom_components/feelloo/manifest.json           |   2 +-
 specs/047-polling-control/verification-harness.py | 272 +++++++++++++++++++++-
 3 files changed, 289 insertions(+), 6 deletions(-)
## manifest diff
-  "version": "1.9.2",
+  "version": "1.9.3",
```

### 2.1 Red/green proof (same harness file, run before and after the product change)

Before the coordinator change (helper missing, ISO serialization still in place):

```text
[FAIL] S050 F1: _format_activity_start_date exists in coordinator — helper missing
[FAIL] S050 A Monday 2026-12-28 day: ... with exact params {'period_type': 'day', 'start_date': 'Mon Dec 28 2026'} — [... 'start_date': '2026-12-28'}]
[FAIL] S050 A Monday 2026-12-28 week: ... — [... 'start_date': '2026-12-28'}]
[FAIL] S050 A Monday 2026-12-28 month: ... 'start_date': 'Tue Dec 01 2026'} — [... 'start_date': '2026-12-01'}]
[FAIL] S050 B Sunday 2027-01-03 day: ... — [... 'start_date': '2027-01-03'}]
[FAIL] S050 B Sunday 2027-01-03 week: ... — [... 'start_date': '2027-01-03'}]
[FAIL] S050 B Sunday 2027-01-03 month: ... 'start_date': 'Fri Jan 01 2027'} — [... 'start_date': '2027-01-01'}]
=== 406/413 checks passed ===   (exit 1; 7 failed, all Spec 050; the formatter suite stops at its first check)
```

After the change: `=== 425/425 checks passed ===` (exit 0). The 7 red checks are the 7 old serialization results the fix replaces.

## 3. Required Spec 050 harness evidence

### 3.1 Formatter matrix

| Group | Required evidence | Result |
|---|---|---|
| F1 | Issue example `2026-12-28` → `Mon Dec 28 2026` | PASS |
| F2 | Seven exact Monday–Sunday outputs (2026-12-21 … 2026-12-27) | PASS |
| F3 | Twelve exact January–December outputs (first of each month, 2026) | PASS |
| F4 | `01` padding, leap day `Tue Feb 29 2028`, non-leap `Sun Feb 28 2027`, Dec 31 → Jan 1 rollover, `Fri Jan 09 2026` | PASS |
| F5 | Plain `date` (26 cases) and aware `datetime` inputs, including `2027-01-03 00:30 UTC+1` → `Sun Jan 03 2027` (UTC conversion would give Jan 2) | PASS |
| F6 | Locale invariance; locales tested and skipped | PASS — tested `en_GB.UTF-8`, `C.utf8`, `C`; skipped (not installed) `fr_FR`, `de_DE`, `es_ES`, `it_IT`, `nl_NL`; original `LC_TIME` restored |
| F7 | No `strftime`/`locale`/`calendar` use in helper code (AST, docstring excluded); fixed Monday-first and January-first literal tables; output matches the wire grammar | PASS |

F6 limitation (to re-prove where possible): this host has no non-English locale, so the
`strftime("%a %b %d %Y")` control could only be run under English locales, where it
matches the required strings (0 mismatches under `en_GB.UTF-8`, `C.utf8`, `C`). The plan's
"fails under a non-English locale" acceptance is therefore **not demonstrated here**;
the mandatory structural guard F7 is the compensating proof. An ad hoc probe of the same
guard logic (outside the repo, deleted afterwards) reported `['strftime']` for a
strftime variant and `['calendar']` for a `calendar.day_abbr` variant, and `[]` for the
real helper.

### 3.2 Real coordinator request capture

Real `_async_update_data` methods, one-cat fixture (`cat_id` 7), `dt.now` frozen to an aware local time and restored in `finally`, requests captured by a dedicated auth double.

| Frozen now | Period | Expected `start_date` | Exact params + GET + endpoint verified | Result |
|---|---|---|---|---|
| Monday 2026-12-28 14:00 UTC+1 | day | `Mon Dec 28 2026` | yes | PASS |
| Monday 2026-12-28 14:00 UTC+1 | week | `Mon Dec 28 2026` | yes | PASS |
| Monday 2026-12-28 14:00 UTC+1 | month | `Tue Dec 01 2026` | yes | PASS |
| Sunday 2027-01-03 14:00 UTC+1 | day | `Sun Jan 03 2027` | yes | PASS |
| Sunday 2027-01-03 14:00 UTC+1 | week | `Mon Dec 28 2026` | yes | PASS |
| Sunday 2027-01-03 14:00 UTC+1 | month | `Fri Jan 01 2027` | yes | PASS |

Harness lines (scenario B shown; scenario A equivalent):

```text
[PASS] S050 A Monday 2026-12-28 day: exactly one GET /users/cats/7/activity with exact params {'period_type': 'day', 'start_date': 'Mon Dec 28 2026'}
[PASS] S050 A Monday 2026-12-28 week: exactly one GET /users/cats/7/activity with exact params {'period_type': 'week', 'start_date': 'Mon Dec 28 2026'}
[PASS] S050 A Monday 2026-12-28 month: exactly one GET /users/cats/7/activity with exact params {'period_type': 'month', 'start_date': 'Tue Dec 01 2026'}
[PASS] S050 B Sunday 2027-01-03 day: exactly one GET /users/cats/7/activity with exact params {'period_type': 'day', 'start_date': 'Sun Jan 03 2027'}
[PASS] S050 B Sunday 2027-01-03 week: exactly one GET /users/cats/7/activity with exact params {'period_type': 'week', 'start_date': 'Mon Dec 28 2026'}
[PASS] S050 B Sunday 2027-01-03 month: exactly one GET /users/cats/7/activity with exact params {'period_type': 'month', 'start_date': 'Fri Jan 01 2027'}
[PASS] S050: 6 period/scenario combinations asserted on the full params dict
```

- Request count per coordinator: exactly one per period for the one-cat fixture (3 per scenario, asserted non-empty and exact).
- The complete params dict was asserted (record equality on method + endpoint + params), not only `start_date`; literal spaces, no manual `+`/`%20`.
- Negative control: with the helper temporarily replaced at runtime by `v.strftime("%Y-%m-%d")`, the capture observed `['2026-12-28', '2026-12-28', '2026-12-01']` for day/week/month, which differ from the required strings; the real helper was then restored in `finally` and re-checked (`Mon Dec 28 2026`). The control is not left installed.
- All pre-existing harness checks remained enabled: 403 before this spec, still 403 inside the 425 total.

## 4. Live matrix — owner, after 1.9.3 install + full HA restart

Compare the same cat and period close in time with the official app. Do not record tokens, credentials, private location payloads, or other secrets.

| # | Case | Steps | Pass condition | Result / sanitized evidence |
|---|---|---|---|---|
| L1 | Day fix | Refresh Data; compare daily rest/calm/action and history with app | App-consistent values; old spurious zero averages + empty history gone | PENDING LIVE |
| L2 | Week assumption | Compare current Monday-based week's rest/calm/action with app | App-consistent values; confirms shared format for week | PENDING LIVE |
| L3 | Month + `01` padding | Compare current month's rest/calm/action with app | App-consistent values; confirms shared format and day `01` | PENDING LIVE |
| L4 | Unaffected behavior | Check GPS, battery, supported ring action, entity IDs, polling controls | Same behavior/settings; no new Feelloo errors | PENDING LIVE |
| L5 | Restart persistence | Restart once more and refresh activity | L1–L4 still hold; no one-boot-only behavior | PENDING LIVE |

If the app legitimately reports zero, matching HA zeros are valid. If HA remains zero/empty while the app has data, mark the period FAIL.

## 5. Acceptance and release gate

- [ ] AC1–AC9 pass with recorded local evidence.
- [ ] AC11 version/release metadata is correct.
- [ ] AC12 diff contains no unauthorized file or behavior change.
- [ ] L1 day passes.
- [ ] L2 week passes, closing the week-format unknown.
- [ ] L3 month passes, closing the month-format and padding unknowns.
- [ ] L4/L5 pass.
- [ ] Release notes reference issue #3; tag `v1.9.3` is created only through the normal release flow after acceptance.

**Failure rule:** if day fails, reject the core fix. If day passes but week/month fails, stop that period's acceptance and capture the official app's corresponding request before changing code. No speculative production trial-and-error.

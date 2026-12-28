# Plan 050 — Activity `start_date` Implementation

**For:** Coder, then Reviewer  
**Base:** `5f3a761` (`v1.9.2`)  
**Binding details:** `contracts/activity-start-date.md`  
**Principle:** change serialization only; use the existing stdlib harness for dynamic proof.

## T1 — Add the deterministic formatter

In `custom_components/feelloo/coordinator.py`:

1. Add `date` to the existing datetime import if using the contract's type annotation.
2. Add fixed Monday-first weekday and January-first month abbreviation tuples.
3. Add `_format_activity_start_date(value: date) -> str` with exact `Eee Mmm DD YYYY` output, zero-padded day and four-digit year.
4. Keep the helper pure and independent of locale, HA language, clock, and timezone conversion.

**Accept:** contract §1 examples pass by inspection; helper source contains no `strftime`, `locale`, `calendar`, network, or global-state mutation.

## T2 — Rewire exactly three activity call sites

Apply contract §2 verbatim:

- day: format `dt_util.now()`;
- week: leave Monday arithmetic unchanged and format `monday`;
- month: leave first-day logic unchanged and format `first_day`.

Do not edit `FeellooAuthManager.async_api_request`; it already passes params to aiohttp correctly.

**Accept:** `git diff 5f3a761 -- custom_components/feelloo/coordinator.py` contains only the import/helper additions and three serialization replacements. Endpoint, method, params keys, date arithmetic, loops, response handling, and polling code are unchanged. No `strftime("%Y-%m-%d")` remains in the three activity methods.

## T3 — Add formatter verification to the existing harness

Extend `specs/047-polling-control/verification-harness.py`, not a new stub framework:

1. Update the module docstring with Spec 050 coverage.
2. Add the exact issue example, all seven weekdays, all twelve months, zero padding, leap day, year rollover, `date` and aware `datetime` cases.
3. Add locale probes with guaranteed restoration of the original `LC_TIME`; report locales actually available/tested.
4. Add the structural prohibition on `strftime`/`locale`/`calendar` in the helper.
5. Use literal expected strings independent of the implementation.

**Accept:** the suite fails for `%Y-%m-%d` and for `%a %b %d %Y` under a non-English locale; all exact expected strings pass for the fixed-table helper. No third-party import or network access is introduced.

## T4 — Add dynamic coordinator request verification

Using the harness's existing stubs and one-cat fixture:

1. Freeze `homeassistant.util.dt.now` to a fixed aware datetime, restoring it in `finally`.
2. Execute each real activity `_async_update_data` method.
3. Capture `method`, `endpoint`, and the complete `params` dict via a dedicated auth capture or additive field; preserve old `FakeAuth.calls` behavior.
4. Run contract Scenario A (Monday 2026-12-28) and Scenario B (Sunday 2027-01-03).
5. Assert request counts, `GET`, `/users/cats/7/activity`, and exact params for all three periods.
6. Register the suites in `main()` so a normal harness run always executes them.

**Accept:** the output proves these six exact period/scenario combinations:

```text
A day   → Mon Dec 28 2026
A week  → Mon Dec 28 2026
A month → Tue Dec 01 2026
B day   → Sun Jan 03 2027
B week  → Mon Dec 28 2026
B month → Fri Jan 01 2027
```

An isolated formatter test without these captured request assertions is incomplete.

## T5 — Version and documentation decision

1. Change `manifest.json` from `1.9.2` to `1.9.3`; no other manifest key changes.
2. Leave README.md and README_FR.md unchanged: they already describe working activity sensors and never promised ISO wire format.
3. Do not create a CHANGELOG. Prepare release text referencing #3 and the restored daily/weekly/monthly activity data.
4. Leave `hacs.json`, translations, config schema, entities, and dependencies untouched.

**Accept:** manifest JSON parses and reports `1.9.3`; `git diff 5f3a761 -- hacs.json README.md README_FR.md` is empty.

## T6 — Run and record local verification

Run from the repository root:

```bash
python3 -m py_compile custom_components/feelloo/coordinator.py specs/047-polling-control/verification-harness.py
python3 tests/test_no_deprecated_aliases.py
python3 specs/047-polling-control/verification-harness.py
python3 -c "import json; print(json.load(open('custom_components/feelloo/manifest.json'))['version'])"
grep -n 'strftime("%Y-%m-%d")' custom_components/feelloo/coordinator.py
git diff --check 5f3a761
git diff --stat 5f3a761
```

The grep must produce no activity-date hit (ideally no output at all). Record actual output and the new harness total in `specs/050-activity-start-date/verification.md`. Do not copy the historical 403 count.

**Negative-control proof:** temporarily replace the helper at runtime with ISO formatting in a focused harness check or equivalent non-destructive control, and demonstrate that the captured day/week/month values differ from the required strings. Restore the real helper in `finally`. This proves the test setup observes the request values rather than passing vacuously. Do not leave the negative control installed.

**Accept:** all commands have expected exit status; all old and new checks pass; verification.md includes the negative-control result and the locale list actually tested.

## T7 — Review and live handoff

1. Reviewer traces AC1–AC12 and rejects any out-of-scope product diff.
2. Owner installs 1.9.3, restarts HA, and performs `quickstart.md` day → week → month validation.
3. Record sanitized live outcomes in verification.md L1–L5.
4. Only after live acceptance, finalize release/tag `v1.9.3` and close/reference issue #3 through the normal orchestrator release flow.

**Accept:** live daily data is restored and weekly/monthly assumptions are either confirmed or explicitly block release pending official-app captures.

## Reviewer checklist

- [ ] Exact fixed English tables and zero-padded day; no locale-sensitive API.
- [ ] Literal spaces in params; no manual `+`/`%20` encoding.
- [ ] Today/Monday/first-day arithmetic unchanged.
- [ ] Dynamic tests execute real coordinator methods and assert complete params for both frozen-date scenarios.
- [ ] Existing harness assertions remain enabled and green; no test-framework or network dependency.
- [ ] No sensor, entity, polling, auth, endpoint, translation, README, or hacs.json diff.
- [ ] Manifest is exactly 1.9.3.
- [ ] verification.md contains real output, not expected-output placeholders.
- [ ] Week/month live assumptions are not described as confirmed until L2/L3 pass.

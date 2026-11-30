# Merry Crate v15.2.1 — Stage B Checkpoint (COMPLETE for the requirements as understood)

Base: `Merry_Crate_v15_2_1_Stage_B_INTERIM_wip.zip` (the only upload). Nothing was rebuilt from v15.2.

## 1. Input inspection — what was actually in the interim ZIP
No earlier Stage A ZIP or checkpoint was supplied this session, so a byte diff was impossible. I compared by file timestamps, code markers and by running the tests.
- Files edited *after* the old "PARTIAL" report (03:24) contained real, unreported WIP: `messaging.py` (03:29: TZ helpers `tz_for/set_tz/now_dt/now/today`, `phone_check`), `followups.py` (03:31: `promo_optin`, `gate`, `record_failure/run_prepare/health`, `validate_setting`, `audit_consent`, `attention_list`), `crm.py` (03:33: uses `messaging` clock), `server.py` (03:34: tz-aware `now()`, giveaway consent audit, VIP PATCH route, PATCH-customers rewrite).
- The old `V15_2_1_STAGE_B_REPORT.md` said FU/BR/REG/TZ were "not done". That was stale; the interim code had most of the backend.
- The only Stage B test file present covered CSV/XSS (5 tests). **No tests existed for FU/BR/REG/TZ, and the four failing enquiry-flow tests were not in the ZIP.**
- Baseline on the interim ZIP before any change: crm 38 OK, followups 52 OK, stage A 35 OK, stage B 5 OK (130).

## 2. Preserved (verified present and still passing)
Stage A security suite (35 tests). Both CSV formula-injection fixes (`csvSafe`/`csvCell` in `owner.html`, used by both `crmExportSegment` builders). The `luxe.js` XSS fix (escaped message log). Numeric `escOwner` hardening.

## 3. Requirement status
Requirement text for FU/BR/REG/TZ was not supplied; I worked from your one-line descriptions plus the `FU-0x/BR-0x/REG-01/TZ-01` comments left in the code. **BR-01..03 wording is my interpretation** (marked below). Please confirm.

| ID | Meaning used | Status before this session | Done this session |
|---|---|---|---|
| FU-01 phone validation | strict Indian/international check, one normaliser | present (`phone_check`) | tests added; wired and verified at enquiry, order, giveaway, manual add, PATCH |
| FU-02 scheduler | serialised, rolled back on failure, logged + persisted, visible | present | **bug fixed:** a failure in the same second as a success produced no owner warning (`lea > ls`). Now `>=`, and a later success clears the error stamp. Tests added |
| FU-03 consent | promo needs explicit opt-in + timestamp; entry/service consent never creates promo consent; audited | present | tests added |
| FU-04 invalid WhatsApp numbers | no wa.me link, held for owner, attention list | present | tests added |
| FU-05 PATCH | only supplied fields written; consent change needs reason, audit with actor; opt-out guard | present | tests added |
| BR-01 *(interpreted)* restore validates settings | `validate_setting` existed but **was not wired**; restore wrote any key blindly | not wired | **implemented** `validate_restore_settings`: follow-up settings validated, runtime keys (`fu_last_*`, `tz_sql_modifier`) skipped, any invalid value rejects the whole restore with 400 before anything is written |
| BR-02 *(interpreted)* restore atomic | not atomic | missing | **implemented** SAVEPOINT; any failure rolls back everything, returns 500 "rolled back" and logs the traceback |
| BR-03 *(interpreted)* backups round-trip | config backup had no `data` key so `/restore` rejected it; export included runtime keys | broken | **fixed:** config backup restorable; runtime keys excluded from both exports; consent audit round-trips and re-restore is idempotent |
| REG-01 owner VIP toggle + routes | admin route and legacy route | backend present, UI used legacy route with no error handling and had no visible toggle | **added** "Make VIP / Remove VIP" button per customer using `/api/admin/customers/<id>/vip` via `api()` with error toast; editor now asks for a reason when promotional consent changes (previously the UI would hit a 400 with no way to supply one) |
| TZ-01 one business timezone | Asia/Kolkata default, setting `fu_timezone` | Python side done | **fixed remaining UTC/system-local sources:** SQL `date('now','localtime')` (4 places, dashboard follow-ups/orders due) → `mc_today()`; `date.today()` → business date; CRM timeline triggers' `CURRENT_TIMESTAMP` → business-offset time; changing timezone (settings or restore) now syncs SQL offset. Triggers are dropped/recreated so existing DBs pick this up |

## 4. The four masked-500 enquiry-flow tests
**I could not reproduce them and cannot honestly name the root cause.** Those tests were not in the ZIP, and every enquiry, order, corporate and referral path I exercised returns correct 2xx/4xx (valid, +91/0/00 formats, international, repeat customer with opt-in, legacy customers with junk phone values, IST and New York zones, scheduler run after enquiry).
What I did instead: every masked 500 handler (`POST`, follow-ups, CRM, VIP PATCH) now logs the full traceback via `merry_crate` logger while the client still gets the generic message, and the enquiry tests assert no ERROR is logged. If the failing tests come back, the exception will be in the log. The likely class (restore/PATCH/consent paths changing under the WIP) is now covered by tests, but that is inference, not a trace. No test was weakened or removed.

## 5. Tests
| Suite | Result |
|---|---|
| test_v15_crm.py | 38 OK |
| test_v15_2_followups.py | 52 OK |
| test_v15_2_1_stage_a.py | 35 OK |
| test_v15_2_1_stage_b.py (CSV/XSS static) | 5 OK |
| test_v15_2_1_stage_b_functional.py (new: enquiry 5, FU 13, BR 5, REG 3, TZ 3) | 29 OK |
| **Total** | **159, 0 failures** |
Method: server-side HTTP tests against an isolated temp DB, plus static-source and Node syntax checks. No real browser was used, so the new VIP button and reason prompt are verified by source checks and `node --check`, not clicked.

## 6. Files changed vs the interim ZIP
`server.py` (traceback logging, restore validation/atomicity, backup fixes, `mc_today()`, `date.today`), `messaging.py` (SQL tz offset sync), `followups.py` (health fix, tz sync), `crm.py` (`mc_today()`, business-time triggers), `static/owner.html` (VIP toggle, reason prompt), `test_v15_2_1_stage_b.py` (docstring), `test_v15_2_1_stage_b_functional.py` (new), this report.

## 7. Known limits / not done
- Trigger timestamps use a fixed UTC offset snapshot (`tz_sql_modifier`); for a DST zone it is correct until the next restart/settings change after a DST switch. Asia/Kolkata has no DST.
- `crmExportSegment` is still defined twice in `owner.html` (left for Stage C).
- Restore still merges rather than replaces (existing behaviour, unchanged).
- Items marked *(interpreted)* need your confirmation against the original spec.

Stage C has not been started.

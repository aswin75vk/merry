# Merry Crate v15.1 — Stage 1 Test Report

## Executed results

**Python integration suite: 26 passed, 0 failed.** Command:

```bash
python -m unittest -v test_v15_crm.py
```

The tests run against an isolated copy of the packaged SQLite database and a temporary empty database where applicable. They do not modify the source ZIP's bundled database.

### Test coverage

| Area | Executed checks | Result |
|---|---|---:|
| Existing data and migration | Existing table record counts preserved; empty-database migration; timeline table and indexes initialized | Pass |
| Segmentation | Individual/combined criteria, purchase count, spend, value category, search by name/phone, last purchase after and before | Pass |
| Pagination and export data | Page slicing, total counts, export mode returns the full active filtered result set | Pass |
| Timeline | Customer/lead/order/coupon/corporate/referral/review/note/interaction/follow-up events; chronological order; duplicate status-event prevention | Pass |
| Event-write tolerance | Simulated suppressed timeline insert does not prevent the source order insert | Pass |
| Customer profile | Related records scoped by customer ID; empty/partial sections returned without failure | Pass |
| API regression | Customer create/edit; lead create/status update; order create/status update/cancel; coupon redemption; corporate conversion; owner authorization | Pass |
| Backup and restore | New timeline table included in JSON backup and compatible restore path | Pass |
| Existing app smoke checks | Storefront, health, store, dashboard, customers, leads, orders, corporate, rewards, settings, reports and actions endpoints | Pass |

## Syntax checks

- Python: `py_compile` completed for `server.py`, `crm.py`, `messaging.py`, `build_owner.py` and `test_v15_crm.py` — **5 files passed**.
- JavaScript: `node --check` completed for **6 inline script blocks** extracted from HTML and **3 external JavaScript files** — **9 blocks/files passed**.

## Browser test status

A Playwright Chromium desktop/mobile UI test was attempted. Navigation to the local test server was blocked by the execution environment with `net::ERR_BLOCKED_BY_ADMINISTRATOR`. Therefore, real browser interaction, responsive layout and visual behavior are **not verified** in this report.

## Warnings observed

The existing HTTP integration test harness emits Python `ResourceWarning` messages for unclosed SQLite connections during some request smoke tests. The suite still completed with 25/25 tests passing. The warning source was not refactored as part of Stage 1.

## Not claimed as tested

- Full manual visual review on real desktop and mobile browsers.
- Live deployment against a production business database.
- Recovery from physical disk-full or SQLite I/O failure during timeline trigger execution.
- Historical status changes that were not recorded in the source database before this migration; these are intentionally not fabricated.

# Merry Crate v15 — Test Report

Date: 29 November 2026  
Base: supplied `Merry_Crate_v14.3.zip` only  
Test environment: Python 3.13, SQLite, Node.js 22.16.0, Playwright package and system Chromium

## Executed v15 CRM integration tests

**19/19 tests passed; 0 failed.** The test suite is `test_v15_crm.py` and uses a temporary copy of the packaged SQLite database. It does not mutate the packaged business database.

Coverage:

1. Existing customer, order, lead, reward, referral and review record counts preserved by migration.
2. Historical customer value excludes cancelled orders and calculates order count/AOV from qualifying statuses.
3. Live repeat, never-purchased and pending-enquiry segments use actual records.
4. Activity event duplicate prevention.
5. Follow-up creation and deterministic duplicate prevention.
6. Follow-up rescheduling and completion.
7. Customer profile and unified timeline retrieval.
8. Anonymous session activity is associated only after server-side customer identification.
9. CRM owner endpoints reject unauthenticated requests and accept valid owner sessions.
10. Public anonymous activity endpoint and authenticated follow-up list.
11. Reactivation workflow saves a WhatsApp campaign draft.
12. CRM inactivity/value settings can be updated.
13. Full JSON export includes all four CRM tables.
14. Invalid event types and unlinked reminders are rejected.
15. Storefront/health and existing dashboard, customer, lead, order, corporate, rewards, settings, report and action API smoke tests.
16. Additive JSON restore accepts CRM data.
17. Existing manual customer creation and customer editing workflow.
18. Existing manual lead, manual order and corporate conversion workflows.
19. Empty-database startup creates CRM tables without requiring pre-existing customer records.

## Syntax checks

- Python syntax: **5/5 modules passed** (`server.py`, `crm.py`, `messaging.py`, `build_owner.py`, `test_v15_crm.py`).
- Inline JavaScript syntax: **6/6 inline script blocks passed** across the inspected storefront/owner pages.
- Existing standalone JavaScript files: **3/3 syntax checks passed** (`premium.js`, `gate.js`, `luxe.js`); those files were not modified.

## Database preservation

The test suite records existing table counts before startup migration and verifies the counts are unchanged afterwards. CRM migration uses additive `CREATE TABLE IF NOT EXISTS` and index creation. The packaged `merry_crate.db` was not modified during tests.

## Browser testing

A Playwright/Chromium browser test was attempted against the local application. Chromium blocked navigation to the local server with `net::ERR_BLOCKED_BY_ADMINISTRATOR`; therefore **desktop/mobile visual browser testing is not claimed as passed**. No screenshots or visual regression results are claimed.

## Not tested / external dependencies

- Live WhatsApp delivery, provider callbacks, read receipts and reply webhooks were not tested; provider credentials and approval were not supplied. Owners can manually record message actions.
- Automatic bulk WhatsApp sending is not part of v15.
- Production hosting, HTTPS reverse proxy, persistent-volume failure recovery and load testing were not executed in this environment.
- The v14.3 historical report records 52/52 regression assertions and 20/20 corporate-conversion assertions for that earlier release. Those historical counts are not represented as newly rerun v15 tests; v15 ran the 19 tests listed above, including existing-route smoke checks.

## Known limitations

- The application remains a single-business installation, not a multi-tenant SaaS platform.
- The current account model is single-owner; staff assignment is not active.
- Discount totals cannot be reliably reconstructed from every v14.3 order, so the CRM marks them unavailable rather than estimating.
- Anonymous checkout sessions are counted as anonymous; they are not attributed to customers unless a visitor later voluntarily identifies through a service form in an analytics-enabled session.

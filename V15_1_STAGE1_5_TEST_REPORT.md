# Merry Crate v15.1 Stage 1.5 — Test Report

## Result

**38/38 automated tests passed.**

The complete Stage 1 CRM suite (26 tests) and 12 added Stage 1.5 giveaway tests passed together using `python -m unittest -v test_v15_crm.py` against an isolated copy of the bundled database.

## Stage 1.5 test coverage

1. Public `/giveaway` page and campaign endpoint load without login.
2. Owner giveaway management endpoint rejects unauthenticated access.
3. Valid participant registration.
4. Existing customer association by normalized phone without overwriting existing customer profile information.
5. Invalid phone rejected.
6. Missing mandatory consent rejected.
7. Duplicate normalized phone rejected within the same campaign.
8. Marketing consent and consent timestamp recorded when opted in.
9. Source mapping and raw attribution stored.
10. Registration and mandatory-consent timestamps stored.
11. Giveaway lead is created with customer ID, campaign ID, entry ID, campaign name and giveaway source label.
12. Owner can view campaign and participant records.
13. Draw blocked before campaign closing.
14. Ineligible entries excluded; exactly one eligible winner selected using secure random selection.
15. A second draw is rejected.
16. Draw record remains after database initialization/restart simulation.
17. JSON backup contains campaign, entry, draw, draw-history and audit tables; restore endpoint accepts it.
18. Winner correction requires exact owner confirmation and reason; prior draw history and audit record remain.
19. Backup restore into a fresh initialized database remaps and preserves giveaway customer, lead, campaign, entry and draw relationships.
20. Owner can create another campaign and update participant eligibility with an audit event.
21. Existing Christmas Pass enquiry, coupon validation/redemption and public order placement still work.
22. Giveaway lead appears in the existing customer profile relationships.
23. Existing Stage 1 regression tests cover CRM filters, timelines, follow-ups, manual customers/leads/orders, corporate conversion, existing endpoints, and backup/restore.

## Static and syntax checks

- Python syntax compilation: `server.py`, `crm.py`, `messaging.py`, `build_owner.py`, and `test_v15_crm.py`.
- JavaScript syntax: all inline script blocks in `static/owner.html` and `static/giveaway.html`, plus the three existing external JavaScript files, checked with `node --check` (11 total).
- Archive integrity: verified after packaging.

## Browser testing

No real browser/Playwright visual acceptance test is claimed in this report. HTTP integration tests exercised the public landing page route and registration APIs. A prior Stage 1 browser attempt was blocked by the environment; visual/mobile rendering should be checked on the deployment host and actual phones before advertising.

## Known warnings and limitations

- Existing Stage 1 tests emit Python `ResourceWarning` messages for SQLite connections in older code paths. They did not fail the test suite and are not introduced as a giveaway assertion failure.
- The supplied project assets contain no standalone Christmas cake image. The landing page uses the existing configured product image if one is set; otherwise it uses a cake illustration fallback.
- Campaign date comparisons use the server's local clock. The deployment host timezone must be checked and campaign times configured accordingly.
- No WhatsApp message is sent by this feature. The owner opens a prefilled WhatsApp draft/link and must review and send it manually.
- Automated HTTP tests do not replace a production rehearsal, browser visual review, security review, or legal review of giveaway terms and local promotional rules.

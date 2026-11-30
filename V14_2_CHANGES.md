# Merry Crate v14.2 — Final Correction Release

Release date: 29 November 2026  
Development base: supplied `Merry_Crate_v14.1.zip` only

## Corrections

1. **Corporate conversion transaction safety**
   - Corporate enquiry ID is validated before use.
   - Quantity is validated as a whole number from 1 through 50 before any customer or order insert.
   - Delivery date is required and validated against the configured `delivery_start` and `delivery_end` dates before writes.
   - Agreed amount must parse as a finite number greater than zero before writes; malformed, zero, negative, NaN and infinity are rejected.
   - Customer creation/reuse, order creation and corporate enquiry status update run under one SQLite savepoint. Any exception during those writes rolls the complete conversion back.
   - Existing customers are reused by the existing phone lookup; no duplicate customer is created on successful conversion.

2. **Customer Vault selection correctness**
   - Filtering clears selection on rows that become hidden.
   - Bulk deletion additionally limits its submitted IDs to currently visible checked rows.
   - The interface shows the live selected-customer count and disables deletion when the count is zero.
   - Existing confirmation and backend linked-order/linked-lead protection remain intact.

3. **Documentation**
   - README now identifies the package as v14.2 and setup instructions reference `Merry_Crate_v14.2.zip`.
   - v14.2 change log and test report replace the v14.1 release report for this package.

## Preserved

- Storefront and Owner Dashboard design and existing routes/features.
- Existing SQLite database records and owner settings (no schema migration introduced).
- Christmas Pass, coupon ownership, expiry, validation and redemption logic.
- Customer, lead, order, corporate enquiry, referral and review workflows.
- Existing exports, backups and restore features.
- No manual payment-history ledger and no CSV import workflow.

## Files changed from v14.1

- `server.py` — corporate conversion pre-validation and savepoint transaction.
- `static/owner.html` — selection clearing, visible-only deletion, selected count and disabled empty-selection action.
- `README.md` — v14.2 release identity and package setup instructions.
- `V14_2_CHANGES.md` — this change log.
- `TEST_REPORT.md` — v14.2 test report.

No other application files were intentionally modified.

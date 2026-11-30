# Merry Crate v14.3 — Corporate Conversion UX Fix

Release date: 29 November 2026  
Development base: supplied `Merry_Crate_v14.2.zip` only

## Changes

### Corporate conversion owner experience
- The Convert action now asks for the agreed total order amount and then the delivery date.
- The delivery-date prompt is pre-filled with the date saved on the corporate enquiry.
- If the enquiry has no saved date, the owner can enter one.
- The prompt explains the allowed delivery window using the current `delivery_start` and `delivery_end` values from Owner Settings.
- Closing either prompt cancels without submitting the conversion request.
- Backend errors are caught and shown to the owner in a clear alert.

### Backend validation and persistence
- Corporate enquiry IDs accept only positive whole-number JSON integers or digit-only ID strings. Booleans, floats, zero, negative values and malformed strings are rejected.
- The backend uses the submitted delivery date when present; otherwise it falls back to the saved enquiry date.
- Missing, malformed or out-of-window effective delivery dates are rejected before customer/order writes.
- The validated ISO delivery date is saved on the resulting order and returned in the success response.
- Existing quantity (1–50) and finite positive agreed-amount validation remain in place.
- Existing SQLite `SAVEPOINT corporate_conversion` transaction is preserved. Customer creation/reuse, order creation and enquiry status update still commit together or roll back together.

## Preserved
- Storefront and Owner Dashboard design and functionality.
- Customer Vault and all existing APIs, routes, reports, exports, backup and restore.
- Christmas Pass, coupon ownership, expiry, validation and redemption.
- Referral and review workflows.
- Existing SQLite database records and owner settings; no database schema change or migration was introduced.
- No manual payment history and no CSV import.

## Files changed from v14.2
- `server.py` — corporate conversion ID/date validation and date persistence.
- `static/owner.html` — corporate conversion prompts, saved-date prefill, configured-window guidance and error display.
- `README.md` — v14.3 release identity and package setup instructions.
- `DEPLOY.md` — v14.3 package reference.
- `V14_3_CHANGES.md` — this change log.
- `TEST_REPORT.md` — v14.3 test results.

No other application files were intentionally modified.

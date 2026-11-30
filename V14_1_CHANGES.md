# Merry Crate v14.1 — Change log

Release date: 29 November 2026  
Development base: supplied `Merry_Crate_v14(1).zip` only

## Bug fixes and improvements

1. **Backend delivery-date validation**
   - `/api/order` and `/api/gift` parse the submitted ISO date and compare it with the current `delivery_start` and `delivery_end` Owner Settings.
   - Owner-created manual orders and corporate-order conversions also reject supplied delivery dates outside the configured window.
   - Missing, malformed, earlier-than-start and later-than-end dates are rejected before a customer record or order is created.
   - The storefront remains driven by the configured date range.

2. **Backend quantity enforcement**
   - Public standard and gift orders reject quantities below 1 or above 50.
   - Fractional, malformed and boolean quantities are rejected; values are not silently clamped.
   - Owner-created manual orders, lead conversions and corporate-order conversions also enforce the 1–50 quantity limit.

3. **Gift recipient validation**
   - Gift orders require a non-empty recipient name and a valid recipient phone number.
   - The storefront makes both recipient fields required when the gift checkbox is selected.
   - The backend independently enforces the same requirement.

4. **Occasion reminders**
   - The Owner campaign/reminder response now includes custom occasion dates as well as recurring birthdays and anniversaries.
   - Custom reminders are labelled with the saved occasion name.
   - Existing marketing-consent filtering remains in place.

5. **WhatsApp-first customer contact**
   - Removed the public corporate-enquiry email input and email submission field.
   - The corporate enquiry continues to collect a contact name and phone number for WhatsApp follow-up.
   - Existing stored email columns and historical data are retained for compatibility and owner records.

6. **Customer Vault bulk deletion**
   - Added per-customer selection checkboxes and select-all for currently visible rows.
   - Replaced manual ID entry in the Customer Vault with a selected-record action.
   - Added an explicit confirmation prompt and clear server error feedback.
   - The backend continues to reject deletion if any selected customer has linked leads or orders.
   - Bulk ID parsing now rejects invalid/non-positive IDs and removes duplicate IDs.

## Preserved

- Existing Owner Dashboard pages, controls and routes.
- Customer Vault add/edit, timelines, customer history and exports.
- Leads, orders, corporate enquiries, products, campaigns, reports, spend, rewards, referrals and reviews.
- Settings, Shop Swap profiles, exports, full business backup and additive restore.
- Christmas Pass claim and customer-owned coupon generation.
- Coupon ownership checks, expiry checks, one-time redemption and order discount recording.
- Existing SQLite records and owner settings.
- No manual payment-history ledger was introduced.
- No CSV import workflow was introduced.

## Files changed

- `server.py` — server-side validation, occasion reminder and bulk-delete input hardening.
- `static/index.html` — WhatsApp-first public corporate enquiry and conditional gift-recipient validation.
- `static/owner.html` — Customer Vault selectable rows and selected bulk deletion.
- `README.md`, `TEST_REPORT.md` — release documentation and actual test results.
- `V14_1_CHANGES.md` — this change log.

No database migration or schema change was required for v14.1.

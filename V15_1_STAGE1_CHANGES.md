# Merry Crate v15.1 — Stage 1 Change Log

## Development base

`Merry_Crate_v15_Advanced_CRM.zip` only. Stage 1 extends the v15 source; no Stage 2 work is included.

## Customer segmentation and filtering

- Added combined AND filtering for purchase count, spend, registration dates, last-purchase dates, customer source, value category, activity in the last 30 days, and customer name/phone search.
- Fixed the missing `last_purchase_after` request parameter in the CRM segment interface.
- Added filter clearing, server-backed pagination, total result counts, and export of the complete active filtered result set.
- Retained the existing segment criteria and database-backed calculations.

## Persistent customer timeline

- Added `crm_timeline_events` with a unique event key, customer foreign key, source record reference, timestamp, origin, event type and details.
- Added idempotent SQLite event triggers for customer creation, lead creation/status changes, order placement/status changes/cancellation, coupon issue/redemption, corporate enquiry creation/conversion, referral creation/completion/reward eligibility, review submission, private notes, interactions, follow-ups and identified customer activity.
- Added one-time backfill for reliable historical creation timestamps and coupon redemption timestamps. Historical status changes are not inferred where the source database has no status history.
- Retained pre-migration `activity_log` items in the timeline without duplicating them as newly stored events.
- Added timeline events to JSON backup and restore.

## Customer profile

The existing customer ID and related tables remain the source of truth. The profile response now includes customer-scoped corporate enquiries and interactions, stored timeline events, and all previously supported customer-linked records. The CRM profile UI separates customer information, value, purchases and delivery, leads, corporate enquiries, coupons, referrals, reviews, private notes, interactions, follow-ups and timeline into individual sections with empty states.

Owner-entered private notes now persist in the existing `notes` table.

## Database migration

- Additive, idempotent migration executed through the existing `init_crm()` startup path.
- New table: `crm_timeline_events`.
- New indexes: `idx_crm_timeline_customer_date`, `idx_crm_timeline_type_date`.
- New SQLite triggers: `crm_tl_customer_insert`, `crm_tl_customer_corporate_link`, `crm_tl_lead_insert`, `crm_tl_lead_update`, `crm_tl_order_insert`, `crm_tl_order_update`, `crm_tl_reward_insert`, `crm_tl_reward_update`, `crm_tl_corporate_insert`, `crm_tl_corporate_update`, `crm_tl_referral_insert`, `crm_tl_referral_update`, `crm_tl_review_insert`, `crm_tl_note_insert`, `crm_tl_followup_insert`, `crm_tl_followup_update`, `crm_tl_interaction_insert`, `crm_tl_activity_insert`, and `crm_tl_activity_link`.
- Existing tables and columns are not destructively altered.

## Files changed

- `crm.py`
- `server.py`
- `static/owner.html`
- `test_v15_crm.py`
- `README.md`
- `V15_1_STAGE1_CHANGES.md`
- `V15_1_STAGE1_TEST_REPORT.md`

## Known limitations

- Existing corporate enquiries are associated with a customer by the existing exact phone-number relationship; the v15 schema does not contain a corporate enquiry `customer_id` foreign key.
- Existing records can establish creation and coupon redemption dates, but cannot reconstruct historical lead/order/referral status transitions when those transitions were not recorded previously.
- Browser-based UI validation was attempted but local navigation was blocked by the execution environment (`ERR_BLOCKED_BY_ADMINISTRATOR`). Desktop/mobile browser behavior therefore remains to be independently verified.
- SQLite event triggers use `INSERT OR IGNORE` and run in the same transaction as the source write. Duplicate/ignored timeline insert attempts do not abort the business write; hard database/storage failures cannot be independently fault-injected in this test environment.

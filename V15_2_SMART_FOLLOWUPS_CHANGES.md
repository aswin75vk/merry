# Merry Crate v15.2 — Smart Follow-ups & Daily Customer Engagement

Additive extension of `Merry_Crate_v15.1_Stage1.5_Giveaway.zip`. Nothing was rebuilt or removed; the bundled `merry_crate.db` is byte-for-byte unchanged.

## 1. Files

**Added:** `followups.py` (all logic), `test_v15_2_followups.py` (52 tests), `V15_2_SMART_FOLLOWUPS_CHANGES.md`, `V15_2_TEST_REPORT.md`.

**Modified:**
- `server.py` — `import followups`; `followups.init_followups(c)` inside `init_db()`; GET/POST routing for `/api/admin/followups/*` (owner session required, same `require()` as CRM); `followups.start(connect)` background thread at start-up; the three new tables added to JSON export and restore (with ID remapping).
- `static/owner.html` — "Smart Follow-ups" navigation button, four screens, and a small "Today's prepared messages" card on Overview. `renderOwner` was wrapped (original body kept as `renderOwnerCore`).
- `README.md` — short v15.2 section.

Untouched: storefront, Christmas Pass, giveaway page/draw, CRM, messaging queue, orders, reviews, rewards, authentication.

## 2. Database migration (additive, idempotent)
`init_db()` now also creates (`CREATE TABLE IF NOT EXISTS`):
- `fu_messages` — the persistent queue: dedupe key (UNIQUE), customer/lead/corporate-lead/order links, category, event, reason, priority, consent class (`service` / `marketing` / `owner`), recipient + phone snapshot, **message body snapshot**, scheduled date/time, status, status/attention reason, opened/resolved timestamps, created/updated timestamps. `customer_id` is `ON DELETE SET NULL`, so existing customer deletion is not blocked.
- `fu_consent_audit` — who/when/why for every consent correction.
- `fu_festivals` — owner-added festivals.

Also: adds `customers.opted_out` and `rewards.discount_percent` **only if missing** (same definitions `messaging.init` already uses), and `INSERT OR IGNORE`s `fu_*` defaults into the existing `settings` table. No column or table is dropped; no data is reset. Reused rather than duplicated: `settings` (configuration + templates), `crm_interactions` (an owner-confirmed send is logged on the customer's CRM timeline), `messaging.norm` (phone normalisation).

Backup/restore: `fu_messages`, `fu_consent_audit`, `fu_festivals` and all `fu_*` settings are in the JSON export; restore remaps customer/lead/corporate-lead IDs and is duplicate-safe. Dedupe keys are built from normalised phone numbers and order codes (not numeric IDs), so restoring into a database with different IDs does not cause messages to be regenerated.

## 3. How it works
- **Scheduler:** `followups.start()` runs a daemon thread (every 15 min, plus at start-up). Each run: reconcile (cancel outdated) → promote → generate today's messages (only after the configured preparation time, default 08:00, in the business time zone, default Asia/Kolkata) → insert with `INSERT OR IGNORE` on the dedupe key. Opening the Today screen also triggers an (idempotent) run, so a host that was asleep catches up when the owner logs in. Rows are only ever scheduled for today or later.
- **Priority & protection:** order-service messages (priority 10) always pass; then at most **one** other message per customer per day (lead 20 → review/reward 30 → care 35 → birthday wish 45 → reminders 50 → repeat/reactivation 60 → festival 70); lower-priority candidates are *deferred* (retried the next day while still in their window), not sent. Marketing frequency gap (Balanced 7 days, Minimal 21; birthday/anniversary wishes exempt) and a **daily promotional limit** (default 15).
- **Suppression of outdated messages:** a new completed purchase cancels pending repeat/inactivity messages; converted/closed/not-interested leads, cancelled/completed orders, received reviews, redeemed rewards, withdrawn consent/opt-out all cancel pending rows with a recorded reason. Rows not actioned expire (wishes next day, others after 3 days).
- **Consent:** marketing class requires `customers.marketing_consent=1` and not `opted_out`; unknown = excluded. Giveaway participants are only messaged as promotions if they separately opted in (the mandatory giveaway-administration consent is never used). Service class requires a recorded `service_consent_at`; otherwise, or if the customer opted out, the item becomes a **"needs attention"** row (not sendable) for owner review. Consent is never changed by the scheduler. Owner corrections need a reason and write `fu_consent_audit`.

## 4. Automations implemented
Birthday/anniversary/other-occasion (7-day reminder, same-day wish, valid dates only, never invented) · first-purchase thank-you + review request (one consolidated message) · 7-day check-in (first-time buyers) · 15-day (repeat/VIP only), 30-day repeat reminders · 60/90-day reactivation · lead/corporate sequence (1, 3, 7 days; stops on conversion) with owner "awaiting response" items · collection/delivery reminders, ready, not-collected, delivery-overdue · review reminder (only if the first request was confirmed sent) · negative review → owner attention · reward earned / expiring · referral-reward eligible · festival calendar (New Year, Valentine's, Mother's, Father's, Friendship Day, Diwali, Christmas + custom) with **owner approval required**.

## 5. Free WhatsApp workflow — and its limitation
"SEND TODAY'S MESSAGES" opens **one** `wa.me` draft at a time. A `wa.me` link only pre-fills a draft; **the owner must press Send inside WhatsApp**, return, and tap **I sent it / Skip / Failed**. A message is marked *Sent — owner confirmed* only by that tap; "Opened in WhatsApp" is a separate status. If the browser blocks the pop-up the screen shows a tap-link and a Copy button. Progress ("4 of 12"), pause/resume and the current message persist in the database across closing the page or restarting the server. The history screen never claims delivery, read receipts or replies — the free workflow cannot know them. No browser bots, WhatsApp-Web scraping or auto-sending exist in the code.

## 6. Owner instructions
1. Log in → **Smart Follow-ups** (also a card on Overview). *Today's Messages* is the default screen.
2. Press **SEND TODAY'S MESSAGES**. For each customer: WhatsApp opens → check/edit the text → press Send in WhatsApp → back here tap **I sent it** (or **Skip** / **Failed**). Pause any time; resume later.
3. Rows marked ⚠ *Needs attention* are not sent automatically (e.g. consent not recorded, enquiry unanswered, negative review). Record consent or mark reviewed.
4. **Upcoming:** birthdays/anniversaries, expected follow-ups, collections, festivals. For a festival press **Prepare**, review the sample message and audience, then **Approve and schedule**.
5. **Settings:** on/off, preparation time, daily promotional limit, quiet hours, time zone, Balanced/Minimal, pause categories, edit templates (placeholders: `{customer_name} {business_name} {order_date} {collection_date} {product_name} {reward_name} {offer_name} {occasion_name} {festival_name}`), consent corrections.

## 7. Known limitations & deployment requirements
- **Hosting:** messages are prepared only while the server process runs. A sleeping/stopped host (free tiers, laptop off) prepares nothing until it wakes; opening the Today screen catches up. Continuous preparation needs an always-on host.
- **Not browser-tested** (see test report). Click through the screens before go-live.
- **Existing quirk, not changed:** the existing `get_customer()` stamps `service_consent_at` for returning customers even when the service-consent box was not ticked. The service-message gate relies on that field, so legacy data may under-flag. Review it.
- **Assumptions:** "completed purchase" = order status `Delivered`, dated by `delivery_date` (if past) else `updated_at` else `created_at`; an order with no delivery address is treated as **collection**; no corporate "quotation sent" status exists in the app today, so quotation templates trigger only if such a status (containing "quot") is added; Christmas Pass coupons are excluded from reward messages (the existing messaging flow already notifies them).
- **Diwali** dates are a built-in 2026–2030 table marked "approximate — verify"; add a custom festival to correct. Other festival dates are computed.
- No owner "promotion exception" button: a second promotional message to the same customer on one day is simply not generated.
- Deferred candidates can age out of their window if a customer is crowded out for several days (by design: no stale messages).
- Restore does not remap `order_id` (existing restore does not remap orders either); duplicates are prevented by order-code-based dedupe keys.
- 10-digit numbers are treated as Indian (+91) by the existing `messaging.norm`.
- History timestamps are business-time-zone local times without offset.
- Back up the database before deploying; let `init_db()` migrate the live DB. Do not replace it with the bundled demo DB. On Windows, `pip install tzdata` if a non-default time zone is rejected (Asia/Kolkata works without it).

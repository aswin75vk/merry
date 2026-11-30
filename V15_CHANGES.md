# Merry Crate v15 — Advanced CRM

Release date: 29 November 2026  
Development base: supplied `Merry_Crate_v14.3.zip` only

## Summary

v15 extends the existing Python + SQLite application and the existing Owner Dashboard. It reuses `customers.id`, existing orders, leads, corporate enquiries, rewards, referrals, reviews, notes, campaigns and activity records. It does not create a second customer database, a shared tenant database, a payment ledger or a CSV import feature.

## Added functionality

### 1. Advanced customer segmentation

The CRM provides live, database-derived segments for all customers, new customers, repeat customers, VIP customers, high spenders, inactive customers, never-purchased customers, recent purchasers, upcoming birthdays, upcoming anniversaries, corporate customers and customers with open enquiries. Segments are recalculated when opened; they are not stored snapshots.

Segment definitions:

- New: customer registered within the last 30 days.
- Repeat: at least two qualifying orders.
- VIP: existing `vip` flag or lifetime spend at/above the configured VIP threshold.
- High spending: qualifying lifetime spend at/above the configured high-value threshold.
- Inactive: has purchased before and the last qualifying purchase is at least the configured number of days old.
- Never purchased: no qualifying orders.
- Recent purchaser: last qualifying purchase within 30 days.
- Birthday / anniversary: saved date falls within the next 30 days.
- Corporate: an existing corporate enquiry matches the customer's saved phone, or a linked corporate order exists.
- Pending enquiry: an open customer lead or corporate enquiry exists.

Filters can be combined for purchase count, spend, last purchase date, registration date and source. The selected result can be exported to CSV. WhatsApp reactivation selection is restricted to customers with recorded marketing consent.

### 2. Customer lifetime value and analytics

Historical spending is calculated from actual orders in these qualifying order statuses: `Confirmed`, `Paid`, `Preparing`, `Ready for delivery`, and `Delivered`. `Cancelled`, `New`, `Contacted` and `Enquiry` are excluded. The app does not use payment status as a substitute for order status. Average order value is qualifying spending divided by qualifying order count. Customer value is historical qualifying spend; no future revenue is forecast.

Default value thresholds (configurable in CRM):

- VIP: ₹10,000 and above
- High value: ₹5,000 and above
- Medium value: ₹2,000 and above
- Low: below ₹2,000 when at least one qualifying order exists
- No purchase: no qualifying order

The CRM dashboard calculates total historical customer spending, repeat-customer revenue, average value among purchasing customers, repeat-purchase rate, single-purchase versus repeat purchaser counts and highest-value customers. Repeat-purchase rate is repeat purchasers divided by all purchasers.

The v14.3 order schema does not expose a consistently reliable discount total for every legacy order. Discount totals are therefore shown as unavailable, not estimated.

### 3. Unified customer timeline and profile

The CRM profile uses the existing customer ID and aggregates customer creation, leads, orders, corporate enquiries matched by phone, rewards/coupons, referrals, reviews, owner notes, recorded interactions, reminders, recorded storefront activity and legacy customer activity. The timeline is sorted newest first. Owner-entered notes/interactions are private to the owner interface.

The existing Customer Vault now links directly to the CRM profile. The existing edit, creation and activity functions remain available.

### 4. Follow-up manager

Owners can create, reschedule, complete and cancel reminders from customer profiles, leads, corporate enquiries and the reminder manager. Supported types are WhatsApp, phone call, corporate enquiry, payment-status check, repeat purchase, birthday, anniversary and general follow-up. Priorities are Low, Normal, High and Urgent. Pending reminders are grouped into due today, overdue and upcoming. Deterministic request keys prevent repeated identical reminders from being created accidentally.

The installation currently has one owner account model. `assigned_to` is reserved for a future multi-staff extension and is not presented as active assignment functionality.

### 5. Privacy-conscious storefront activity

The storefront offers an optional analytics choice. Activity is not recorded unless the visitor allows it. Supported events include website visit, product view/open, product enquiry start, Christmas Pass claim, coupon view, checkout start, successful order placement and corporate enquiry receipt. Events contain an anonymous session token, allowed event type, optional product ID and timestamp—not passwords, payment data, message contents or arbitrary form fields.

If the visitor later voluntarily submits a service request containing their phone number, the server can associate that consented session's earlier events with the existing customer record. No customer identity is inferred from an anonymous visit. Event keys, event-type validation, per-session rate limits and indexes reduce duplicates and excess recording.

The dashboard displays recorded recent activity, product view counts, actual coupon claims without a qualifying purchase and anonymous checkout sessions without a recorded order. Anonymous checkout sessions are explicitly not presented as known customers.

### 6. CRM intelligence and reactivation

Smart recommendations explain why a customer may need attention: inactivity, upcoming saved occasions or an unconverted enquiry. Owners can record WhatsApp draft opened, manually sent, customer replied, follow-up required/completed, phone call, in-person interaction and private note events.

Reactivation creates a saved WhatsApp campaign draft in the existing campaigns table. The owner selects marketing-consented customers, reviews the individual contact links and opens WhatsApp drafts one by one. The system does not send bulk messages automatically and does not claim delivery when a draft is merely opened.

## Database migration

Startup runs `CREATE TABLE IF NOT EXISTS` for:

- `crm_followups`
- `crm_interactions`
- `crm_activity`
- `crm_segment_settings`

It also creates indexes for follow-up due dates, customer history, activity date/session, and customer/order/lead lookup. Existing tables are not dropped or renamed. Existing customer, lead, order, reward, referral, review and corporate records are retained.

The CRM tables are included in the full JSON business export and additive restore. Restore maps customer, lead and corporate enquiry IDs so CRM references remain linked where the corresponding source record can be matched. As with the existing app, use a backup from the same business installation; this is not a cross-business data merge facility.

## New owner API routes

All `/api/admin/crm...` routes require the existing owner session:

- `GET /api/admin/crm`
- `GET /api/admin/crm/segments`
- `GET /api/admin/crm/customer/{customer_id}`
- `GET /api/admin/crm/followups`
- `GET /api/admin/crm/activity?days=...`
- `GET /api/admin/crm/recommendations`
- `POST /api/admin/crm/followups`
- `PATCH /api/admin/crm/followups/{id}`
- `POST /api/admin/crm/interactions`
- `POST /api/admin/crm/settings`
- `POST /api/admin/crm/reactivation`

`POST /api/activity` is the limited public event-ingestion route. It accepts only the allow-listed event types and anonymous session identifiers.

## Known limitations

- No WhatsApp provider webhook integration is added for message read/delivery/reply verification. Owners manually record sent/replied events. Opening a draft is not delivery.
- No automatic bulk WhatsApp sending is included.
- The CRM is for a single business installation. It is not a multi-tenant SaaS platform; each client must receive a separate installation and database.
- Multi-staff assignment is not active because the current application has a single owner account.
- Discount totals are unavailable where the legacy order record cannot establish them reliably.
- Customer matching of an anonymous activity session occurs only after a voluntary service form submission with an analytics-enabled session. Anonymous sessions that never identify remain anonymous.
- Automated desktop/mobile browser visual testing could not be completed in the build environment; see `TEST_REPORT.md`.

## Changed files

- `server.py` — CRM migration startup, authenticated CRM routes, public event ingestion, session association, and full JSON backup/restore integration.
- `crm.py` — new CRM calculation, segmentation, timeline, reminder, interaction, activity and reactivation services.
- `static/owner.html` — Advanced CRM navigation, dashboard, segment/profile views, reminders, recommendations and WhatsApp workflows.
- `static/index.html` — optional anonymous analytics notice and consent-aware first-party storefront event tracking.
- `README.md` — v15 feature and local-run documentation.
- `DEPLOY.md` — v15 upgrade and deployment instructions.
- `V15_CHANGES.md` — this release record.
- `TEST_REPORT.md` — actual test coverage and limitations.
- `test_v15_crm.py` — isolated CRM integration/regression test suite.

All other v14.3 application files are retained unchanged.

# Merry Crate v15.1 — Stage 1.5: Christmas Giveaway & Lead Generation

## Development base

Built as an additive extension of `Merry_Crate_v15.1_Stage1.zip`. Existing storefront, Christmas Pass/coupon flows, CRM, orders, corporate enquiries, timeline, referrals, reviews, authentication, exports and backup/restore code were retained.

## Public giveaway

- Public mobile-first landing page: `/giveaway` (also `/christmas-giveaway`). It does not require an owner session.
- Exact campaign headline and participant confirmation copy are present.
- Form collects full name, mobile/WhatsApp number, mandatory giveaway-administration consent and separate optional promotional WhatsApp consent. No email or account is required.
- Campaign details and terms load from the active campaign record. The page disables entry outside the campaign window.
- A configured product image is used when the existing store product has an image. The supplied Stage 1 database has no local cake/product image asset, so the page falls back to a festive cake illustration.
- `source` query values are attribution labels only. Recognized values include `instagram_reel`, `instagram_ad`, `facebook_ad`, `instagram`, and `facebook`. Unknown raw values are retained as raw attribution but are not trusted as proof of an ad impression.

## CRM integration

- Valid registrations create a lead in the existing `leads` table and associate it with a customer in the existing `customers` table.
- Existing customers are matched using normalized mobile number. Existing customer name, phone, source and other profile fields are not overwritten. A positive promotional opt-in is recorded as consent; an unchecked option does not revoke or overwrite a prior opt-in.
- Lead `source` is labelled `Christmas Giveaway · <source>` and `campaign` stores the campaign name. Additive lead columns store `giveaway_campaign_id` and `giveaway_entry_id`.
- Giveaway entry stores campaign, customer, lead, submitted name, normalized phone, source/raw attribution, registration time, mandatory consent and timestamp, optional marketing consent and timestamp, eligibility state and withdrawal timestamp.
- A unique constraint on `(campaign_id, phone_normalized)` prevents duplicate entries for a campaign.
- Giveaway participants appear in the existing Leads page, with source labels and a campaign filter. The existing customer profile and timeline are reused.

## Campaign and winner workflow

- Owner-only navigation item: **Christmas Giveaway**.
- Owners can configure campaign name, prize, start, close, announcement date and terms; create further campaigns; view registration totals and entry/source details; and mark an entry Eligible, Ineligible or Withdrawn with a reason.
- The draw is blocked until the closing date/time has passed.
- The winner is selected with Python's `secrets.randbelow` from currently eligible, non-withdrawn entries.
- A unique campaign constraint prevents a second accidental draw. The draw stores the winning entry, customer, lead, eligible count, winner-name snapshot and timestamp.
- Draw history and audit records are retained. A winner correction is an explicit owner-only action requiring the exact phrase `CONFIRM WINNER CORRECTION` and a reason; it preserves the prior history and writes an audit event. No silent rerun is provided.
- The owner can prepare a WhatsApp winner-notification link. The application does not send a message or claim that one was sent.
- No participant phone number is returned by the public campaign endpoint.

## Additive database migration

`init_db()` creates these tables with `CREATE TABLE IF NOT EXISTS` and indexes with `CREATE INDEX IF NOT EXISTS`:

- `giveaway_campaigns`
- `giveaway_entries`
- `giveaway_draws`
- `giveaway_draw_history`
- `giveaway_audit`

Two nullable columns are added to the existing `leads` table when absent:

- `giveaway_campaign_id INTEGER`
- `giveaway_entry_id INTEGER`

A default Christmas Cake Giveaway 2026 campaign is inserted only when no giveaway campaign exists. Re-running initialization does not recreate it or duplicate the schema. The migration does not replace the database or delete existing records.

## Backup and restore

JSON export and restore now include all five giveaway tables. Customer, lead, campaign, entry and draw IDs are remapped when restoring into a database with conflicting IDs; restore also avoids duplicating matching entries and audit/history events. As with existing restore behavior, restore is additive and ignores conflicting records rather than overwriting them.

## Files changed

- `server.py` — additive schema/migration, public and owner APIs, registration, draw, correction audit, backup/restore inclusion.
- `static/giveaway.html` — new public giveaway landing page.
- `static/owner.html` — owner navigation, campaign management, participant register, eligibility, draw, correction and WhatsApp draft UI; lead campaign filter.
- `test_v15_crm.py` — Stage 1.5 registration, validation, attribution, owner access, draw, correction, persistence and backup regression tests.
- `README.md` — Stage 1.5 setup and operating notes.
- `V15_1_STAGE1_5_GIVEAWAY_CHANGES.md` — this change log.
- `V15_1_STAGE1_5_TEST_REPORT.md` — test report.

## Operational notes

1. Back up the production database before deploying. Deploy the code and let `init_db()` run its additive migration against the existing live database.
2. Configure the campaign dates, prize and terms in Owner → Christmas Giveaway before promoting the public link.
3. Use links such as `/giveaway?source=instagram_reel`, `/giveaway?source=instagram_ad`, and `/giveaway?source=facebook_ad`.
4. Confirm local time/time-zone configuration on the host. Campaign timestamps are compared to the server's local `datetime.now()`.
5. The initial seeded campaign is a convenience default for this release; owner must review and save the actual campaign dates and terms before advertising.
6. Do not replace the live database with the ZIP's bundled demo database.

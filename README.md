# Merry Crate v15 — Advanced CRM

Merry Crate v14.3 is the corporate conversion UX correction release, developed from the supplied Merry_Crate_v14.2.zip package. It is a mobile-first Christmas gifting storefront with a Python standard-library HTTP server and SQLite database. The v14 build uses v13 as its base, keeps its Christmas Pass conversion journey and full Owner Dashboard, and restores the v12 customer referral, review and occasion-collection workflows.


## Inherited v14.3 corporate conversion behavior

v14.3 preserves the v14.2 storefront, Owner Dashboard, API surface, database, Christmas Pass and coupon workflows. Corporate conversion now collects the agreed amount and delivery date, pre-fills the saved enquiry date, explains the configured delivery window, and validates the date before the existing SQLite savepoint transaction. Corporate enquiry IDs are strictly validated. See `V14_3_CHANGES.md` and `TEST_REPORT.md` for this release’s change log and actual test results.



## v15 — Advanced CRM upgrade

v15 extends the supplied v14.3 application without replacing the storefront or Owner Dashboard. It adds a dedicated **Advanced CRM** section that works against the existing Customer Vault IDs and existing SQLite records.

Highlights:

- Twelve live customer segments with combined purchase, spend, date and source filters, CSV export and consent-aware WhatsApp selection.
- Historical customer value, repeat-purchase analytics, value categories and configurable thresholds.
- A unified customer relationship timeline and expanded CRM customer profile inside the existing Customer Vault.
- Follow-up reminders linked to customers, leads and corporate enquiries, with due/overdue/upcoming/completed views.
- Optional anonymous first-party storefront analytics, with an Allow/No thanks choice and identity association only after a visitor voluntarily submits a service form.
- Smart customer recommendations, owner-recorded WhatsApp interaction events and saved reactivation campaign drafts. No automatic bulk WhatsApp sending is performed.

See `V15_CHANGES.md` for segment definitions, qualifying order statuses, privacy behaviour, migration details, API routes and limitations. See `TEST_REPORT.md` for actual test counts. Run the isolated CRM suite with:

```bash
python test_v15_crm.py
```

## Requirements

- Windows 10/11, macOS or Linux
- Python 3.9 or newer
- No third-party Python packages required for the application

## Windows local setup

1. Extract `Merry_Crate_v15_Advanced_CRM.zip` to a folder such as `C:\MerryCrate`.
2. Open the extracted `merry_crate_demo` folder in File Explorer.
3. In that folder, click the address bar, type `cmd`, and press Enter.
4. Create the first owner account:

   ```bat
   python server.py --create-admin
   ```

   Enter a username and a password of at least 12 characters when prompted.

5. Start the application:

   ```bat
   python server.py
   ```

6. Open `http://127.0.0.1:8000` for the storefront or `http://127.0.0.1:8000/admin` for the Owner Dashboard.

Stop the server with `Ctrl+C`. The app creates `merry_crate.db` if it does not exist and applies safe additive schema upgrades on startup. Sessions are random tokens stored only as hashes in the database (12-hour expiry); there is no separate session-secret file to protect. Protect the database itself.

## What is included in v14.3

### Customer storefront

- v13 Christmas Pass claim flow, locally saved Pass and customer-specific coupon.
- WhatsApp-first customer contact and order-confirmation draft.
- Product catalogue loaded from the database.
- Self-order and gift-order flows, recipient details, handwritten gift message, delivery date and address.
- Corporate gifting enquiry.
- Coupon code auto-fill for a claimed Pass and live discount preview after server-side coupon validation.
- Responsive sticky mobile order CTA, FAQ and Christmas delivery countdown.
- Restored **Refer a Friend** and **Leave a Review** forms.
- Birthday, anniversary, named special occasion and occasion date are optional during Pass registration. Customers can update these in the Owner Dashboard.
- Service consent is separate from optional marketing consent.

### Owner Dashboard

The v13 Owner Dashboard is retained, including:

- Overview and operational action list.
- Customer Vault: visible Add Customer action, edit profile, search, filters, purchase totals, customer timeline, order history, lead history, coupon/reward history, birthdays, anniversaries and CSV export.
- Customer classifications: repeat customers, new customers (created within 30 days) and customers with no purchases.
- Leads: manual creation, status updates, follow-up dates, WhatsApp drafts and conversion to orders.
- Orders: manual creation, order status and order-level payment status, delivery partner, tracking code, tracking URL and delivery notes.
- Products: add/edit product, price, description, active state and image URL/upload.
- Corporate enquiries: manual creation, WhatsApp response draft and conversion to an order.
- Rewards and referrals: coupon/reward listing, validation and redemption.
- Campaign drafts and opted-in birthday/anniversary lists.
- Reports, source analytics, advertising-spend entry and daily report.
- Business settings, product configuration and Shop Swap profiles.
- CSV exports, date-range exports, JSON business export/backup, additive JSON restore and bulk deletion.

Customer email is optional and is not required for the Customer Vault. WhatsApp/mobile number is the primary contact. No manual payment-history ledger or CSV import workflow has been added.

## WhatsApp and messaging

The storefront opens prefilled WhatsApp drafts for customer actions; opening a draft is **not** the same as sending a message. The server messaging module supports a simulated queue by default. Live WhatsApp delivery requires approved WhatsApp Business Platform credentials and configuration (`WA_TOKEN`, `WA_PHONE_ID`, and any required webhook settings). SMS similarly requires provider credentials. Check `MESSAGING.md` before enabling live delivery. The Owner Dashboard reports the current messaging mode; do not treat simulated/queued messages as delivered.

## Coupon rules

- Coupons are unique, customer-owned codes with an expiry date.
- A coupon is checked against the registered customer's WhatsApp number.
- Expired, unknown, already redeemed and other-customer coupons are rejected.
- Redemption is recorded against the order, including the coupon code and discount amount.
- Owner settings control the coupon percentage and validity days. Percentage and validity are bounded to safe ranges when a coupon is issued.
- Minimum-order and maximum-discount rules are not configured in this build; do not advertise them.

## Owner settings

The Settings screen exposes business configuration and product catalogue fields, including business name, brand colours, logo URL, customer-facing WhatsApp number, owner/test WhatsApp numbers, delivery/order dates, coupon percentage/validity, commission settings, storefront announcement, hero offer copy, Pass introduction/terms, optional free-gift conditions, corporate offer copy and delivery conditions. WhatsApp destinations start blank until the owner configures real numbers.

The owner can manage these values without editing source code. Product images may be uploaded through the authenticated product-image endpoint (PNG/JPEG/WEBP/GIF, maximum 5 MB) or supplied as an image URL. The logo field is a URL; logo file hosting is not included.

## Database, upgrades and backups

- The supplied v14.1 SQLite database is retained in the v14.3 ZIP; existing records and owner settings are not overwritten by this release.
- Schema changes use `CREATE TABLE IF NOT EXISTS` and guarded `ALTER TABLE` additions.
- Startup migration remains additive; the v14.3 correction introduces no database migration and does not delete customer/order records.
- Use **Data Centre → Export all JSON** for the full business export compatible with additive restore.
- The smaller configuration backup contains settings and products only; it is not a full business-data backup.
- Restore is additive and skips incompatible/duplicate rows. Back up the database before restoring.
- Customer deletion is protected when related business records exist; bulk deletion is intended for selected operational records.

## Deployment

For local use, keep the default bind address `127.0.0.1`. For hosted use:

1. Deploy behind a maintained HTTPS reverse proxy; do not expose Python's development HTTP server directly to the public internet.
2. Set `HOST=127.0.0.1` behind the proxy (or bind only on a private interface), `MERRY_COOKIE_SECURE=1`, and `MERRY_TRUSTED_PROXIES` (the proxy's IP) so login and form rate limits see real client IPs. See `DEPLOY.md` → *Security configuration (v15.2.1)*.
3. Protect secrets and the SQLite database with file permissions and encrypted backups.
4. Configure TLS, firewalling, monitoring, rate limiting/WAF and a privacy notice/retention process.
5. Configure and test the real WhatsApp Business API before enabling live sends.
6. Verify product prices, offer terms, delivery dates, WhatsApp number, logo and public-facing copy before launch.
7. Payment processing is not integrated. The owner updates the existing order payment status after payment is confirmed through the chosen external method.

The included server is a small single-instance application, not a hardened multi-tenant hosting platform. Shop Swap profiles change storefront configuration only; they do not isolate customer/order data between businesses.

## Historical feature comparison: v12 vs v13 vs v14 (v14.3 retains this feature set)

| Area | v12 | v13 | v14 |
|---|---|---|---|
| Storefront | Earlier enquiry-led storefront | Christmas Pass and conversion-led ordering | Keeps v13 journey and adds restored engagement tools |
| Christmas Pass | Not present | Present | Preserved |
| Coupon ownership/redemption | Earlier reward implementation | Customer-owned coupon logic | Preserved and validated for live discount preview |
| Product ordering/gifting | Earlier order forms | Updated self/gift checkout | Preserved |
| Corporate enquiries | Present | Present | Preserved; owner response draft added |
| Referrals | Customer-facing form | Backend/owner support remains, storefront form absent | Customer-facing form restored |
| Reviews | Customer-facing form | Backend/owner support remains, storefront form absent | Customer-facing form restored |
| Birthday/anniversary | Customer collection | Birthday captured during Pass | Birthday, anniversary and named occasion collection |
| Owner Dashboard | Full owner system | Full owner system with updated styling | Preserved; Vault filters and reward history improved |
| Customer Vault | Add/edit/search/export/history foundations | Updated Vault | Preserved and extended with new/no-purchase filters and coupon history |
| Lead conversion | Earlier conversion handling | Auto-converts open customer leads after an order | Preserved |
| Messaging | WhatsApp-first drafts and queue foundation | Same messaging module | WhatsApp-primary; explicit draft vs sent distinction |
| Database | SQLite | Same base schema and records | v13 database retained; additive migrations only |

## Features restored or added in the v14 line (retained in v14.3)

**Restored from v12**
- Refer a Friend storefront form.
- Customer review submission form.
- Birthday and anniversary collection.
- Special occasion and occasion-date collection.

**Added or improved**
- Customer Vault filters for new customers and no-purchase customers.
- Coupon/reward history in the customer activity timeline.
- Server-side coupon validation endpoint for accurate live discount previews.
- Equivalent-phone matching across local/international number formats.
- Safer coupon percentage/validity bounds and longer unique coupon codes.
- Owner-configurable storefront announcement, hero copy, Pass terms, corporate offer text, delivery conditions and optional free-gift conditions.
- Removed unimplemented Pass value claims (birthday discount, free delivery and limited free cookie tin) from the advertised offer. Only implemented benefits are shown.
- WhatsApp response draft in corporate enquiry management.

## Known limitations (unchanged in v14.3)

- No payment gateway, automated payment reconciliation, invoicing/tax engine or payment-history ledger.
- WhatsApp and SMS automatic delivery require external provider credentials and approval. Without them, the system is in simulated mode; customer links open drafts only.
- No CSV import. JSON restore is additive.
- Coupon minimum order and maximum discount caps are not implemented/configured.
- Referral reward eligibility is tracked but not automatically fulfilled or converted into a discount.
- Reviews are submitted to the owner system; public review moderation/display is not implemented.
- Birthday/anniversary reminders are surfaced in Owner Campaigns for opted-in customers; no unattended scheduler sends them automatically.
- Product image uploads are supported; logo image hosting is URL-based.
- The storefront has responsive CSS and a mobile sticky CTA, but automated real-device visual testing is not included in this delivery.
- Currency formatting is primarily INR/₹. Changing the currency setting does not fully localise every view.
- Shop Swap is not tenant isolation; use separate databases for separate live businesses.

## Test results

See `TEST_REPORT.md` for the actual API, syntax and smoke-test results, including tests not run and remaining limitations.

## v15.1 Stage 1 — Core CRM Corrections

This release adds the Stage 1 customer filtering, persistent CRM timeline and expanded Customer Vault profile corrections. On startup, `init_crm()` creates the additive `crm_timeline_events` table, indexes and idempotent event triggers, then backfills only reliable historical source timestamps. Existing database tables and customer IDs are retained.

**Before upgrading a live installation:** stop the application and create a full JSON backup from Owner Dashboard → Data Centre. Keep a separate copy of the SQLite database. Deploy the updated source package and start the app; the additive migration runs automatically. Verify the Owner Dashboard and CRM before returning the storefront to normal operation. Do not replace a live database with the ZIP's bundled demonstration database.

The new timeline table is included in JSON backup and restore. Details of the migration, supported event types, test results and known limitations are in `V15_1_STAGE1_CHANGES.md` and `V15_1_STAGE1_TEST_REPORT.md`.

## v15.1 Stage 1.5 — Christmas Giveaway

- Public giveaway page: `http://localhost:8000/giveaway` (also `/christmas-giveaway`). It is public and does not require customer login.
- Owner management: sign in, then open **Christmas Giveaway** in the owner navigation.
- Configure campaign name, prize, start/closing/announcement dates and terms before sharing the page.
- Attribution examples: `/giveaway?source=instagram_reel`, `/giveaway?source=instagram_ad`, `/giveaway?source=facebook_ad`.
- Every valid entry creates an existing CRM lead and links to an existing or newly created customer. Entries and consent are stored in giveaway-specific tables; source labels are visible in Leads.
- The owner draw is blocked until after campaign close and can only be completed once. Winner corrections require an explicit confirmation phrase and reason, with audit history preserved.
- WhatsApp winner contact is a prefilled draft link only; it is not automatically sent.
- Additive migration creates `giveaway_campaigns`, `giveaway_entries`, `giveaway_draws`, `giveaway_draw_history`, and `giveaway_audit`, plus two nullable giveaway link fields on `leads`.
- Back up the live database before deployment. Never replace the live database with the bundled demo database.
- See `V15_1_STAGE1_5_GIVEAWAY_CHANGES.md` and `V15_1_STAGE1_5_TEST_REPORT.md` for full details.

## v15.2 — Smart Follow-ups
Owner → **Smart Follow-ups**: a daily, prepared WhatsApp queue (free `wa.me` draft workflow; the owner presses Send in WhatsApp and confirms). See `V15_2_SMART_FOLLOWUPS_CHANGES.md` and `V15_2_TEST_REPORT.md`. Run `python test_v15_2_followups.py` and `python test_v15_crm.py`.

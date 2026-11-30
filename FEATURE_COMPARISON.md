# Merry Crate v12 / v13 / v14 — feature audit and comparison

## Audit findings

Both ZIPs contain 25–26 archive entries (v12 includes an unnecessary `__pycache__/server.cpython-313.pyc`). The functional source files are almost identical except for the storefront and two small v13 changes:

- `server.py`: v13 adds automatic conversion of a customer's open lead(s) to `Converted` after a successful order. Retained in v14.
- `static/owner.html`: v13 adds a claret header style. Retained in v14.
- `static/index.html`: v12 is the earlier enquiry-led storefront; v13 replaces it with the Christmas Pass, catalogue-first and self/gift order conversion journey.
- `merry_crate.db`: v12 and v13 database files are byte-identical (106,496 bytes). All table definitions and the supplied starter data are retained from v13.
- `messaging.py`, `gate.js`, `premium.js`, `luxe.js`, CSS files, links/path pages, `build_owner.py`, `PITCH.md`, `MESSAGING.md`, `SHOP_SWAP_V9.md`, robots and sitemap are byte-identical between the two ZIPs.
- v13 adds `V13_CHANGES.md`; it records the storefront rebuild and explicitly notes that some original Pass perks were not enforced by the system.

## Feature inventory by area

| Area | v12 | v13 | v14 |
|---|---|---|---|
| Customer acquisition | Earlier enquiry form and reward code | Christmas Pass capture | v13 Pass capture retained |
| Storefront shopping | Product cards and order/gift form | Premium conversion flow and dynamic catalogue | v13 flow retained |
| Coupon | Reward issue/check/redeem backend | Customer-owned discount coupon and checkout use | Server-side validation for live preview, ownership, expiry and redemption |
| Customer details | Birthday, anniversary and occasion capture | Birthday field on Pass | Birthday, anniversary, named occasion and occasion date |
| Referral | Customer-facing form and API | Backend and Owner support remain; customer form absent | Customer form restored |
| Review | Customer-facing form and API | Backend and Owner support remain; customer form absent | Customer form restored |
| Corporate gifting | Customer enquiry | Bulk quote form | Retained; owner WhatsApp response draft |
| Owner overview | Present | Present | Preserved |
| Customer Vault | Search/add/edit/export and occasion data | Refreshed customer Vault with editor and timeline | Preserved; filters, rewards history and no-purchase/new classifications added |
| Leads | Manual management and follow-up | Manual management and auto-conversion on order | Preserved |
| Orders | Manual management and status/payment | Manual management, payment status and tracking fields | Preserved |
| Products | Catalogue management | Catalogue management and image upload | Preserved |
| Corporate leads | Management and conversion | Management and conversion | Preserved |
| Rewards/referrals | Redeem, referrals | Redeem, referrals | Preserved; coupon drafts |
| Campaigns/reminders | Campaigns and occasion dates | WhatsApp/SMS queue, opted-in occasions | Preserved; email customer draft UI removed |
| Reports/settings/data | Export, reports, settings, backup/restore, Shop Swap | Same | Preserved |
| Security | Session/auth and rate limiting | Same | Preserved; admin API authentication smoke-tested |

## v14 changes

### Restored from v12
- Refer a Friend customer form.
- Review submission customer form.
- Anniversary and special-occasion data collection.
- Occasion date capture.

### Added/improved
- New-customer and no-purchase filters in Customer Vault.
- Coupon/reward history in the customer activity timeline.
- Phone matching across equivalent 10-digit and +91 formats.
- Coupon validation endpoint to drive an accurate live discount preview.
- Coupon percentage and validity-day bounds; longer unique coupon identifiers.
- Configurable storefront announcement, hero offer, Pass intro/terms, optional free-gift conditions, corporate offer and delivery conditions.
- WhatsApp draft actions for orders, coupons and corporate enquiries.
- Campaign UI now prioritises WhatsApp and SMS rather than customer email drafts.
- Explicit distinction between a WhatsApp draft, a queued message and a message delivered by a configured provider.
- Removed unsupported claims for a ₹100 birthday discount, free doorstep delivery and a first-50-orders cookie tin. These were described in the v13 `CFG.stack` but were not enforced by code.
- Removed v12's `__pycache__` from the delivered ZIP.

## Data and compatibility

- v14 starts from the v13 source and v13 SQLite file.
- v12 and v13 databases are identical, so no v12-only table needed to be merged.
- Startup uses additive table/column migrations and does not delete existing customer, lead, order, product, reward or referral records.
- Existing owner APIs remain behind authenticated sessions. Public customer submission endpoints remain rate-limited.
- Full JSON business export (`/api/admin/export-all`) is the restore-compatible export. The smaller `/api/admin/backup` is a settings/products configuration backup only.

## Known gaps retained or clarified

- No payment gateway or payment-history ledger; only order-level payment status is managed.
- No CSV import.
- No coupon minimum-order threshold or maximum-discount cap is configured.
- Referral reward eligibility is recorded but no automatic reward fulfilment is implemented.
- Reviews are saved for owner review; no public review display/moderation workflow is implemented.
- No unattended birthday/anniversary scheduler.
- WhatsApp/SMS live sending requires approved provider credentials; simulated queue mode does not deliver.
- Store Swap is configuration switching, not multi-tenant data isolation.
- Production deployment requires HTTPS reverse proxy, operational hardening, privacy/retention processes and tested backups.

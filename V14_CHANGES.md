# Merry Crate v14 changes

- v13 remains the primary base: Christmas Pass, catalogue, self/gift ordering, corporate enquiries, responsive storefront, countdown, mobile sticky CTA and the complete Owner Dashboard are retained.
- Restored customer-facing referral and review forms from v12.
- Added optional birthday, anniversary, named occasion and occasion date capture to Pass registration.
- Added equivalent phone-format matching for customer lookup, referrals and reviews.
- Added coupon validation for live discount preview; the order endpoint independently validates coupon ownership, expiry and redemption.
- Bounded coupon percentage to 1–100 and validity to 1–365 days; coupon identifiers are longer and collision-checked.
- Extended Customer Vault filters (new customers, no purchases) and customer timeline coupon/reward details.
- Added WhatsApp draft links for order confirmations, coupon messages and corporate enquiry responses.
- Clarified simulated vs live WhatsApp behavior; no UI claims that a draft has been sent.
- Made branding, colours, logo URL, storefront copy, Pass terms, free-gift conditions, corporate offer text and delivery conditions editable in Owner Settings.
- Removed unsupported Pass benefit claims that were not enforced by checkout.
- Hardened logo/product image URL validation and left customer-facing WhatsApp destination blank until the owner configures it.
- Added `FEATURE_COMPARISON.md`, updated `README.md`, `DEPLOY.md` and `MESSAGING.md`, and replaced the stale test report.
- Removed `__pycache__`, `.pyc`, local session secrets and temporary test artifacts from the delivery.

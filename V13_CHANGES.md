> Historical v13 notes. For the current v14 implementation, use `V14_CHANGES.md`, `FEATURE_COMPARISON.md` and `README.md`.

# v13: Christmas conversion rebuild

## Storefront (static/index.html, replaces v12; old one is not shipped)
- Offer above the fold: "Christmas Pass" value stack (5 perks, total shown) + a "Merry promise" guarantee.
- Name/phone wall removed. Visitors see the offer and boxes first; the Pass form (name, WhatsApp, optional birthday) is the lead capture.
- Pass code is saved on the phone, auto-filled at order, price summary shows the discount live.
- One order sheet for self or gift orders (/api/order or /api/gift), delivery date picker from Owner > Settings dates, WhatsApp confirm link with the order code.
- Sticky mobile CTA, FAQ, bulk quote form, real countdown ("X days left"), light snow in the hero only.
- Raw dates like 2026-12-22 now show as "22 Dec".

## Edit per shop (top of the <script> in index.html: const CFG)
city, stack (perk text + rupee value), guarantee, reviews (empty = section hidden), sample (footer label "Sample storefront").
Prices, deadline, delivery dates, WhatsApp number, coupon % come from Owner > Settings.

## Before you show or run it for a real shop
- Every perk in CFG.stack must be something that shop will honour. Edit or delete the rest. "First 50 orders" is a rule the owner enforces by hand; the system does not count it.
- Add real product photos (Owner > Settings > product image). Until then the page uses simple drawings.
- Add real reviews to CFG.reviews only after real customers say them. Never invent them.
- Set CFG.sample=false once the page belongs to a real shop.
- Owner > Settings > WhatsApp number is currently the test number from v12. Change it per shop.

## Owner
- Fix: when a customer places an order, their open leads now flip to "Converted" (before, the owner kept seeing them under "Leads to contact").
- Header colour matches the storefront.

## Known owner gaps (not changed)
- Fresh install shows all zeros, so a demo looks empty until a few test orders exist.
- Delivery dates in the Orders table show as 2026-12-22.
- Same person claiming twice creates a second lead row.
- Top card says PAID REVENUE while the by-source table shows order value; label could confuse.

# Merry Crate v9 — Shop Swap

## What changed
- Owner → Settings now has a reusable shop profile area.
- Save the current shop configuration under a shop name.
- Browse saved profiles and apply one to the active storefront.
- Export a saved profile as JSON or import a JSON profile (import saves and applies it).
- Profile storage is SQLite-backed and available through authenticated owner API routes.
- Shop profile data includes storefront settings and product catalogue only; customer, lead, order, campaign and payment data are intentionally excluded.

## Verification performed
- `server.py` passed Python compilation in the project environment.
- Inline scripts in `static/index.html` passed Node syntax checks.
- Local API smoke test: admin setup/login, save profile, list profile, apply profile, retrieve profile detail, and public storefront configuration all returned successfully.

## Important deployment boundary
This is configuration swapping for a single active storefront/database. It is **not** multi-tenant data isolation. Do not host multiple live shops with shared customer/order tables on the assumption that profiles isolate them. Before shared multi-shop production, add tenant-scoped data access or separate databases per shop.

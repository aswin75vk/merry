# Merry Crate v15 deployment guide

Merry Crate v15 remains a Python standard-library + SQLite application. No third-party runtime packages are required for the app.

## Local setup — Windows

1. Extract `Merry_Crate_v15_Advanced_CRM.zip`.
2. Open the extracted `merry_crate_demo` folder.
3. Open Command Prompt in that folder.
4. Create the first owner account:

   ```bat
   python server.py --create-admin
   ```

   Use a username of 3+ characters and a password of at least 12 characters.

5. Start the server:

   ```bat
   python server.py
   ```

6. Visit `http://127.0.0.1:8000` for the storefront or `http://127.0.0.1:8000/admin` for the Owner Dashboard.
7. Open **Advanced CRM** in the Owner Dashboard.

Stop with `Ctrl+C`. Python 3.9+ is required. The application creates/updates `merry_crate.db` and applies additive CRM migrations at startup. Protect the database file (and every export or backup made from it): it holds customer personal data. There is no session-secret file; sessions are random tokens stored hashed in the database.

## Existing installation upgrade

1. Stop the v14.3 application.
2. Make a complete copy of the existing `merry_crate.db`, `static/uploads/` folder and deployment environment/secrets.
3. Extract v15 into a new release folder; do not overwrite the only copy of v14.3.
4. Copy the existing v14.3 `merry_crate.db` into the v15 application folder if the release folder does not already contain the business database. Do not replace an existing live database with the demo database from the ZIP.
5. Start v15. Startup creates the four CRM tables and indexes if missing. Existing tables and rows are retained.
6. Sign in, open Advanced CRM and verify the customer count and order history.
7. Create a fresh full JSON business export and a filesystem backup before going live.

## Hosted deployment

- Use a persistent writable disk for `merry_crate.db` and `static/uploads/`.
- Run behind a maintained HTTPS reverse proxy; do not expose Python's built-in development server directly to the public internet.
- Set `HOST` to a private interface, `MERRY_COOKIE_SECURE=1`, and `MERRY_TRUSTED_PROXIES` set to your reverse proxy's IP address.
- Set a temporary `MERRY_SETUP_TOKEN` only for first-admin provisioning, then remove it.
- Protect database files, uploads, backups and environment variables with least-privilege access.
- Use separate app instances and separate SQLite databases for separate businesses. Shop Swap only changes storefront branding/products; it is not tenant isolation.
- Configure WhatsApp Business Platform credentials only if live messaging is intended. A generated WhatsApp link is a draft; it is not a sent or delivered message.
- Confirm customer communication consent, the optional anonymous analytics notice, data retention/deletion procedures, offer terms, delivery dates, prices and public contact details before launch.
- Back up SQLite regularly and test the full JSON export/restore workflow. Keep encrypted off-site backups.

## CRM operations

- Segments are calculated from the current database each time they are opened.
- Historical spending counts `Confirmed`, `Paid`, `Preparing`, `Ready for delivery` and `Delivered` orders; cancelled, new, contacted and enquiry statuses are excluded.
- Change inactivity and value thresholds in Advanced CRM → CRM value settings.
- Promotional reactivation is restricted to customers with recorded marketing consent and opens individual WhatsApp drafts; owners send manually.
- Customer activity tracking is optional and starts only after the visitor selects Allow. If the visitor declines, no activity events are recorded.

## Deployment limitations

This is a single-instance starter application, not a hardened multi-tenant SaaS platform. It has no payment gateway, no payment ledger, no automatic WhatsApp bulk sender and no multi-staff assignment system. Use a production WSGI/ASGI server or managed process supervisor and a hardened reverse proxy for a public deployment; the included `http.server` runtime is intended for local/demo operation.

## Security configuration (v15.2.1, Stage A)

**Not production-ready.** Stage A closes the audited security findings only; see the Stage A report for what remains open.

| Setting | Purpose |
|---|---|
| `MERRY_COOKIE_SECURE=1` | Adds `Secure` to the admin cookie. Required when the site is served over HTTPS. |
| `MERRY_TRUSTED_PROXIES` | Comma-separated IPs/CIDRs of YOUR reverse proxy (e.g. `127.0.0.1` or `10.0.0.0/8`). `X-Forwarded-For` / `X-Forwarded-Proto` are honoured **only** when the connection comes from one of these. Empty (default) = headers ignored, the TCP peer address is used. Without this setting behind a proxy, every visitor appears to share the proxy's IP. |
| `MERRY_EXTRA_SOURCES` | Optional comma-separated extra campaign `src` values (letters, digits, `_`, `-`) to accept from public links. Unknown public `source` values are stored as `Other`. |

- **HSTS** (`Strict-Transport-Security`) is sent only when the request arrives from a trusted proxy that reports `X-Forwarded-Proto: https`. Your proxy must set that header and must overwrite (not append to) any client-supplied `X-Forwarded-*` headers.
- **Content-Security-Policy** allows inline scripts (`'unsafe-inline'`) because the owner page uses inline handlers. It is a second line of defence, not a replacement for output escaping.
- **Login limits:** failed logins are counted per username+IP (8 per 10 minutes) and per IP (40 per 10 minutes); a successful login clears the username+IP counter. Public form limits are a separate bucket.
- **Public reviews** now require the order code from the customer's confirmation. The reply is identical for an unknown phone, a wrong code and success.
- **Public referrals** now return the same generic reply whether or not the phone belongs to a customer; the referral code is no longer shown to the visitor (owners see it in Rewards & referrals).

### Backup and export security (SEC-09)

- `Export all data (JSON)` and the CSV exports contain customers' names, phone numbers, birthdays and consent records **in plain text**. Treat every downloaded file as confidential: store it encrypted, restrict access, and delete copies you no longer need.
- Never commit databases, exports or backups to source control. `.gitignore` excludes `*.db`, SQLite journals, `merry-crate-*.json/csv`, `*backup*.json`, `*export*.json`, `backups/`, `.env*` and key files. If you keep a git checkout, create the database by running the app once (the shipped `merry_crate.db` is demo data only).
- Every export/backup download is recorded in the activity log (who and when).
- The server does not encrypt backups. Use disk encryption and encrypted off-site storage.

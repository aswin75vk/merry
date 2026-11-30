"""v15.2.1 Stage A security regression tests. Run: python test_v15_2_1_stage_a.py

All tests run against an isolated temporary copy of the demo database. No real data is touched.
These are server-side / static-source / Node-engine checks. NO real browser is used.
"""
import csv, hashlib, http.client, io, json, re, shutil, sqlite3, subprocess, tempfile, threading, unittest
from pathlib import Path
import server

ROOT = Path(__file__).resolve().parent
TEMP = Path(tempfile.mkdtemp(prefix='merry-crate-stage-a-'))
DB = TEMP / 'merry_crate_test.db'
shutil.copy2(ROOT / 'merry_crate.db', DB)
server.DB = DB
server.init_db()
# Isolated static root so directory-listing tests never touch the project tree.
STATIC_COPY = TEMP / 'static'
shutil.copytree(ROOT / 'static', STATIC_COPY)
(STATIC_COPY / 'uploads').mkdir()
(STATIC_COPY / 'uploads' / 'sample.png').write_bytes(b'\x89PNG\r\n\x1a\n' + b'0' * 16)
server.STATIC = STATIC_COPY
import messaging
messaging.init(server.connect)   # creates the legacy queue table so notify() does not log noise

PW = 'StrongTestPassword123'
XSS = ['<img src=x onerror=alert(1)>', '<script>alert(1)</script>', '"><svg onload=alert(1)>', "');alert(1);//", 'javascript:alert(1)']


class StageA(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.http = server.ThreadingHTTPServer(('127.0.0.1', 0), server.Handler)
        cls.port = cls.http.server_port
        threading.Thread(target=cls.http.serve_forever, daemon=True).start()
        cls.token = 'stage-a-session'
        with server.connect() as c:
            c.execute('INSERT OR IGNORE INTO admins(username,password_hash,created_at) VALUES(?,?,?)', ('owner-a', server.pw_hash(PW), server.now()))
            aid = c.execute('SELECT id FROM admins WHERE username=?', ('owner-a',)).fetchone()['id']
            c.execute('INSERT OR REPLACE INTO sessions VALUES(?,?,?,?)', (hashlib.sha256(cls.token.encode()).hexdigest(), aid, '2099-01-01T00:00:00', server.now()))

    @classmethod
    def tearDownClass(cls):
        cls.http.shutdown(); cls.http.server_close(); shutil.rmtree(TEMP, ignore_errors=True)

    def setUp(self):
        server.TRUSTED_PROXIES = []
        with server.connect() as c: c.execute('DELETE FROM rate_limits')

    def tearDown(self):
        server.TRUSTED_PROXIES = []

    # ---- helpers ----
    def req(self, path, method='GET', body=None, auth=False, headers=None):
        h = dict(headers or {})
        data = None
        if body is not None:
            data = json.dumps(body).encode(); h['Content-Type'] = 'application/json'
        if auth: h['Cookie'] = 'mc_session=' + self.token
        conn = http.client.HTTPConnection('127.0.0.1', self.port, timeout=10)
        conn.request(method, path, body=data, headers=h)
        r = conn.getresponse(); raw = r.read(); hdrs = r.msgs if hasattr(r, 'msgs') else r.headers
        conn.close()
        if method != 'GET': self.settle()
        try: parsed = json.loads(raw)
        except Exception: parsed = None
        return r.status, r.headers, raw, parsed

    @staticmethod
    def settle():
        # Several v15.2 routes reply before their transaction commits (known, documented). BEGIN IMMEDIATE waits for that commit.
        with server.connect() as c:
            c.execute('BEGIN IMMEDIATE'); c.rollback()

    def login(self, user='owner-a', pw=PW, xff=None):
        h = {'X-Forwarded-For': xff} if xff else {}
        return self.req('/api/admin/login', 'POST', {'username': user, 'password': pw}, headers=h)

    def make_customer(self, phone, name='Stage A Customer', **kw):
        with server.connect() as c:
            cur = c.execute('INSERT INTO customers(name,phone,source,created_at,is_demo,marketing_consent) VALUES(?,?,?,?,0,?)',
                            (name, phone, 'Direct', server.now(), kw.get('marketing', 0)))
            return cur.lastrowid

    def make_order(self, cid, code):
        with server.connect() as c:
            c.execute('INSERT INTO orders(order_code,customer_id,offer,amount,status,payment_status,created_at,is_demo) VALUES(?,?,?,?,?,?,?,0)',
                      (code, cid, 'Test box', 100, 'Delivered', 'Paid', server.now()))

    def enquiry(self, **kw):
        body = {'name': 'Stage A Visitor', 'phone': kw.pop('phone', '9876543210'), 'offer': 'Christmas enquiry', 'service_consent': True}
        body.update(kw)
        return self.req('/api/enquiry', 'POST', body)

    # ================= TASK 1: stored XSS (SEC-01) =================
    def test_01_public_source_is_restricted_to_approved_values(self):
        for i, payload in enumerate(XSS):
            st, _, _, j = self.enquiry(phone=f'98765432{i:02d}', source=payload)
            self.assertEqual(st, 201, j)
        with server.connect() as c:
            srcs = {r[0] for r in c.execute("SELECT source FROM leads WHERE offer='Christmas enquiry'")}
            csrc = {r[0] for r in c.execute("SELECT source FROM customers WHERE name='Stage A Visitor'")}
        self.assertEqual(srcs, {'Other'}); self.assertEqual(csrc, {'Other'})

    def test_02_known_sources_and_missing_source_are_preserved(self):
        cases = [('reel-cakes', 'reel-cakes'), ('Instagram', 'Instagram'), ('FACEBOOK', 'Facebook'), ('  whatsapp-status ', 'whatsapp-status'), ('', 'Direct / Unknown'), (None, 'Direct / Unknown')]
        for i, (raw, want) in enumerate(cases):
            body = {} if raw is None else {'source': raw}
            self.assertEqual(self.enquiry(phone=f'97654321{i:02d}', **body)[0], 201)
            with server.connect() as c:
                got = c.execute("SELECT source FROM leads ORDER BY id DESC LIMIT 1").fetchone()[0]
            self.assertEqual(got, want, (raw, got))

    def test_03_campaign_tags_are_sanitised_everywhere(self):
        for payload in XSS:
            self.assertEqual(self.enquiry(phone='9123456780', campaign=payload)[0], 201)
            with server.connect() as c:
                camp = c.execute('SELECT campaign FROM leads ORDER BY id DESC LIMIT 1').fetchone()[0]
            self.assertFalse(set('<>"\'`;()') & set(camp), camp)
            self.assertLessEqual(len(camp), 60)
        self.assertEqual(server.safe_campaign('christmas2026'), 'christmas2026')
        self.assertEqual(server.safe_campaign('X' * 500), 'X' * 60)

    def test_04_tracking_object_and_other_public_routes_are_sanitised(self):
        st, _, _, _ = self.enquiry(phone='9123456781', source='ok', _tracking={'src': '<img src=x onerror=1>', 'campaign': '<b>c</b>'})
        self.assertEqual(st, 201)
        with server.connect() as c:
            r = c.execute('SELECT source,campaign FROM leads ORDER BY id DESC LIMIT 1').fetchone()
        self.assertEqual((r[0], r[1]), ('Other', 'bcb'))
        st, _, _, j = self.req('/api/corporate', 'POST', {'company': 'ACME', 'contact': 'Sam', 'phone': '9123456782', 'quantity': 12, 'service_consent': True, 'source': XSS[0], 'campaign': XSS[1]})
        self.assertEqual(st, 201, j)
        with server.connect() as c:
            r = c.execute('SELECT source,campaign FROM corporate_leads ORDER BY id DESC LIMIT 1').fetchone()
        self.assertEqual(r[0], 'Other'); self.assertNotIn('<', r[1])
        st, _, _, j = self.req('/api/giveaway/register', 'POST', {'name': 'Gift Entry', 'phone': '9123456783', 'service_consent': True, 'source': XSS[0]})
        self.assertIn(st, (201, 410), j)
        with server.connect() as c:
            raw = [r[0] for r in c.execute('SELECT source_raw FROM giveaway_entries')]
        self.assertTrue(all(not (set('<>"\'()') & set(x)) for x in raw), raw)

    def test_05_admin_manual_sources_still_free_text(self):
        st, _, _, j = self.req('/api/admin/leads/manual', 'POST', {'name': 'Walk In', 'phone': '+919123456790', 'offer': 'x', 'source': 'Walk-in'}, auth=True)
        self.assertEqual(st, 201, j)
        with server.connect() as c:
            self.assertEqual(c.execute('SELECT source FROM customers WHERE phone=?', ('+919123456790',)).fetchone()[0], 'Walk-in')

    def test_06_daily_report_output_is_escaped_in_a_real_js_engine(self):
        html = (ROOT / 'static' / 'owner.html').read_text()
        esc = re.search(r'^function esc\(s\)\{.*\}$', html, re.M).group(0)
        rep = re.search(r'^function reportText\(d\)\{.*\}$', html, re.M).group(0)
        script = esc + '\n' + rep + '''
const d={date:'2026-11-30',leads:'<b>1</b>',orders:2,revenue:3,payments:4,pending:5,followups:6,actions:7,top_source:'<img src=x onerror="window.__x=1">'};
process.stdout.write(reportText(d));'''
        out = subprocess.run(['node', '-e', script], capture_output=True, text=True, timeout=20)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertNotIn('<img', out.stdout); self.assertNotIn('<b>', out.stdout)
        self.assertIn('&lt;img src=x onerror=&quot;window.__x=1&quot;&gt;', out.stdout)
        # Fixed sink: loadReport must not use textContent/innerText of an already-escaped string
        self.assertIn("getElementById('reportText').innerHTML=reportText(d)", html)
        self.assertIn('value="${esc(d.date)}"', html)

    def test_07_no_inline_handler_interpolates_untrusted_strings_into_js(self):
        html = (ROOT / 'static' / 'owner.html').read_text()
        bad = [m.group(0) for m in re.finditer(r'on[a-z]+="[^"]*\'\$\{[^"]*"', html)]
        # The only remaining quoted interpolations are fixed in-code literals (segment key, tab id), never database values.
        allowed = {'onclick="crmLoadSegment(\'${k}\')"', 'onclick="fuTab(\'${t[0]}\')"'}
        self.assertEqual(set(bad) - allowed, set(), bad)
        self.assertIn('data-o="${escOwner(x.offer)}" onclick="convertLead(${x.id},this.dataset.o)"', html)
        self.assertIn('Skip' if False else 'this.dataset.k', html)

    def test_08_links_page_escapes_dynamic_html(self):
        html = (ROOT / 'static' / 'links.html').read_text()
        self.assertIn("<code>'+esc(l)+'</code>", html)
        self.assertIn("data-l=\"'+esc(l)+'\"", html)

    def test_09_hostile_values_in_every_public_text_field_never_cause_server_errors(self):
        cid = self.make_customer('+919000000901'); self.make_order(cid, 'MC-XSS0001')
        for p in XSS:
            for path, body in [
                ('/api/enquiry', {'name': 'Visitor ' + str(abs(hash(p)))[:4], 'phone': '9000000902', 'offer': p, 'note': p, 'source': p, 'campaign': p, 'service_consent': True}),
                ('/api/corporate', {'company': p, 'contact': p, 'phone': '9000000903', 'quantity': 10, 'location': p, 'customisation': p, 'note': p, 'budget': p, 'service_consent': True}),
                ('/api/review', {'phone': '+919000000901', 'order_code': 'MC-XSS0001', 'rating': 5, 'review': p, 'service_consent': True}),
                ('/api/referral', {'phone': '+919000000901', 'referred_name': p, 'referred_phone': '9000000904', 'service_consent': True}),
            ]:
                st, hdr, _, _ = self.req(path, 'POST', body)
                self.assertLess(st, 500, (path, p, st))
        # Owner API returns the hostile text only as JSON data (never as HTML)
        st, hdr, raw, j = self.req('/api/admin/leads', auth=True)
        self.assertEqual(st, 200); self.assertTrue(hdr['Content-Type'].startswith('application/json'))
        self.assertEqual(hdr['X-Content-Type-Options'], 'nosniff')

    # ================= TASK 2: security headers (SEC-02) =================
    def test_10_security_headers_on_admin_storefront_and_api(self):
        for path in ('/admin', '/', '/giveaway', '/api/health', '/api/store'):
            st, h, _, _ = self.req(path)
            self.assertEqual(st, 200, path)
            csp = h['Content-Security-Policy']
            for frag in ("default-src 'self'", "object-src 'none'", "frame-ancestors 'none'", "base-uri 'self'", "form-action 'self'"):
                self.assertIn(frag, csp, (path, frag))
            self.assertEqual(h['X-Frame-Options'], 'DENY'); self.assertEqual(h['Referrer-Policy'], 'strict-origin-when-cross-origin')
            self.assertEqual(len(h.get_all('X-Content-Type-Options')), 1, path); self.assertEqual(h['X-Content-Type-Options'], 'nosniff')
            self.assertEqual(len(h.get_all('Content-Security-Policy')), 1)

    def test_11_admin_page_is_noindex_and_uncached(self):
        st, h, raw, _ = self.req('/admin')
        self.assertIn('noindex', h['X-Robots-Tag']); self.assertEqual(h['Cache-Control'], 'no-store')
        html = (ROOT / 'static' / 'owner.html').read_text()
        self.assertIn('<meta name="robots" content="noindex,nofollow">', html)
        self.assertNotIn('content="index,follow"', html)

    def test_12_csp_does_not_block_existing_script_sources(self):
        csp = server.CSP
        self.assertIn("script-src 'self' 'unsafe-inline'", csp)  # required by existing inline handlers (documented limitation)
        for f in ROOT.glob('static/*.html'):
            for src in re.findall(r'<script[^>]+src="([^"]+)"', f.read_text()):
                self.assertTrue(src.startswith('/'), (f.name, src))  # same-origin only
        self.assertIn('https://fonts.googleapis.com', csp); self.assertIn('https://fonts.gstatic.com', csp)

    def test_13_hsts_only_over_https_from_a_trusted_proxy(self):
        xf = {'X-Forwarded-Proto': 'https'}
        st, h, _, _ = self.req('/api/health', headers=xf); self.assertIsNone(h['Strict-Transport-Security'])      # no trusted proxies configured
        server.TRUSTED_PROXIES = server.parse_proxies('127.0.0.1')
        st, h, _, _ = self.req('/api/health', headers=xf); self.assertIn('max-age=', h['Strict-Transport-Security'])
        st, h, _, _ = self.req('/api/health'); self.assertIsNone(h['Strict-Transport-Security'])                 # trusted proxy but plain http
        st, h, _, _ = self.req('/api/health', headers={'X-Forwarded-Proto': 'http'}); self.assertIsNone(h['Strict-Transport-Security'])
        server.TRUSTED_PROXIES = server.parse_proxies('10.9.9.9')
        st, h, _, _ = self.req('/api/health', headers=xf); self.assertIsNone(h['Strict-Transport-Security'])      # peer is not the trusted proxy

    def test_14_session_cookie_secure_flag_follows_https_or_setting(self):
        st, h, _, _ = self.login(); self.assertEqual(st, 200)
        self.assertIn('HttpOnly', h['Set-Cookie']); self.assertNotIn('Secure', h['Set-Cookie'])
        server.TRUSTED_PROXIES = server.parse_proxies('127.0.0.1')
        st, h, _, _ = self.req('/api/admin/login', 'POST', {'username': 'owner-a', 'password': PW}, headers={'X-Forwarded-Proto': 'https', 'X-Forwarded-For': '198.51.100.1'})
        self.assertEqual(st, 200); self.assertIn('Secure', h['Set-Cookie'])

    # ================= TASK 3: rate limiting (SEC-03) =================
    def test_15_forwarded_headers_ignored_without_trusted_proxy(self):
        for i in range(8):
            self.assertEqual(self.login(pw='wrong', xff=f'203.0.113.{i}')[0], 401)   # rotating the header must not evade the limit
        self.assertEqual(self.login(pw='wrong', xff='203.0.113.99')[0], 429)

    def test_16_trusted_proxy_uses_real_client_ip_and_isolates_users(self):
        server.TRUSTED_PROXIES = server.parse_proxies('127.0.0.1')
        for _ in range(8): self.assertEqual(self.login(pw='wrong', xff='203.0.113.7')[0], 401)
        self.assertEqual(self.login(pw='wrong', xff='203.0.113.7')[0], 429)
        self.assertEqual(self.login(xff='203.0.113.8')[0], 200)   # real owner on another IP is NOT locked out

    def test_17_forwarded_for_parsing_rules(self):
        server.TRUSTED_PROXIES = server.parse_proxies('127.0.0.1,10.0.0.0/8')
        class Fake(server.Handler):
            def __init__(s, peer, xff): s.client_address = (peer, 1); s.headers = {'X-Forwarded-For': xff} if xff is not None else {}
        class H(dict):
            def get(self, k, d=''): return dict.get(self, k, d)
        def ip(peer, xff):
            f = Fake.__new__(Fake); f.client_address = (peer, 1); f.headers = H({'X-Forwarded-For': xff} if xff is not None else {}); return f.ip()
        self.assertEqual(ip('127.0.0.1', '203.0.113.5'), '203.0.113.5')
        self.assertEqual(ip('127.0.0.1', '6.6.6.6, 203.0.113.5'), '203.0.113.5')           # spoofed left-hand entry ignored
        self.assertEqual(ip('127.0.0.1', '203.0.113.5, 10.1.2.3'), '203.0.113.5')           # trailing trusted hop skipped
        self.assertEqual(ip('127.0.0.1', 'not-an-ip'), '127.0.0.1')                          # malformed header ignored
        self.assertEqual(ip('127.0.0.1', '203.0.113.5, garbage'), '127.0.0.1')
        self.assertEqual(ip('127.0.0.1', None), '127.0.0.1')
        self.assertEqual(ip('192.0.2.50', '203.0.113.5'), '192.0.2.50')                      # peer not trusted: header ignored
        self.assertEqual(server.parse_proxies('bogus, 127.0.0.1 ,'), server.parse_proxies('127.0.0.1'))

    def test_18_login_counts_failures_only_and_success_resets(self):
        for _ in range(5): self.assertEqual(self.login(pw='wrong')[0], 401)
        self.assertEqual(self.login()[0], 200)
        for _ in range(5): self.assertEqual(self.login(pw='wrong')[0], 401)    # would be 429 if the success had not cleared the counter
        for _ in range(5): self.assertEqual(self.login()[0], 200)              # successful logins never lock the owner

    def test_19_username_plus_ip_bucket_and_per_ip_ceiling(self):
        for _ in range(8): self.assertEqual(self.login(user='alice', pw='x')[0], 401)
        self.assertEqual(self.login(user='alice', pw='x')[0], 429)
        self.assertEqual(self.login()[0], 200)                                  # different username, same IP: still allowed
        with server.connect() as c: c.execute('DELETE FROM rate_limits')
        for i in range(40): self.assertEqual(self.login(user=f'ghost{i}', pw='x')[0], 401)
        self.assertEqual(self.login(user='ghost-new', pw='x')[0], 429)           # username spraying hits the per-IP ceiling

    def test_20_public_form_and_admin_login_limits_are_separate(self):
        for i in range(10): self.assertEqual(self.enquiry(phone=f'96000000{i:02d}')[0], 201)
        self.assertEqual(self.enquiry(phone='9600000099')[0], 429)
        self.assertEqual(self.login()[0], 200)                                  # exhausted public form bucket does not touch login
        with server.connect() as c: c.execute('DELETE FROM rate_limits')
        for _ in range(8): self.login(pw='wrong')
        self.assertEqual(self.login(pw='wrong')[0], 429)
        self.assertEqual(self.enquiry(phone='9600000100')[0], 201)              # locked login does not block customers
        with server.connect() as c:
            keys = [r[0] for r in c.execute('SELECT k FROM rate_limits')]
        self.assertTrue(any(k.startswith('login:') for k in keys) and any(k.startswith('pub:') for k in keys), keys)

    # ================= TASK 4: CSV formula injection (SEC-04) =================
    def test_21_csv_safe_unit(self):
        f = server.csv_safe
        for bad in ['=HYPERLINK("http://evil","x")', '+cmd|calc', '-cmd', '@SUM(1)', '\tTAB', '\rCR', '=1+1', '+1+cmd', '-2+3+cmd|x']:
            self.assertEqual(f(bad), "'" + bad, bad)
        for ok in ['+91 98765 43210', '+919876543210', '+1 (415) 555-0100', '-5', '12.5', '+3', 'Plain', '', 'a=b', 'x@y.com']:
            self.assertEqual(f(ok), ok, ok)
        self.assertEqual(f(42), 42); self.assertEqual(f(-3.5), -3.5); self.assertIsNone(f(None))

    def test_22_exports_neutralise_formulas_but_keep_phones_and_numbers(self):
        evil = ['=HYPERLINK("http://evil","x")', '+cmd|calc', '-2+3', '@SUM(1)', '\tTAB', '\rCR']
        with server.connect() as c:
            for i, name in enumerate(evil):
                c.execute('INSERT INTO customers(name,phone,email,source,campaign,notes,created_at,is_demo) VALUES(?,?,?,?,?,?,?,0)', (name, f'+9190000{i:05d}', '=cmd@x.com', 'Direct', '@camp', '-5', server.now()))
            c.execute('INSERT INTO customers(name,phone,created_at,is_demo) VALUES(?,?,?,0)', ('Real Person', '+91 98765 43210', server.now()))
            cid = c.execute("SELECT id FROM customers WHERE name='Real Person'").fetchone()[0]
            c.execute('INSERT INTO leads(customer_id,offer,note,created_at,is_demo) VALUES(?,?,?,?,0)', (cid, '=1+1', '@x', server.now()))
            c.execute('INSERT INTO corporate_leads(company,contact,phone,created_at) VALUES(?,?,?,?)', ('=Corp', '+cmd', '+91 90000 00000', server.now()))
        for path in ('/api/admin/export', '/api/admin/export/customers', '/api/admin/export/leads', '/api/admin/export/corporate'):
            st, h, raw, _ = self.req(path, auth=True)
            self.assertEqual(st, 200, path); self.assertIn('csv', h['Content-Type'])
            rows = list(csv.reader(io.StringIO(raw.decode('utf-8-sig'))))
            for row in rows[1:]:
                for cell in row:
                    if cell and cell[0] in '=+-@\t\r':
                        self.assertRegex(cell, r'^(\+[0-9][0-9 ()\-]{6,}|[+-]?[0-9]+(\.[0-9]+)?)$', (path, cell))
        raw = self.req('/api/admin/export/customers', auth=True)[2].decode('utf-8-sig')
        self.assertIn("'=HYPERLINK", raw); self.assertIn('+91 98765 43210', raw); self.assertNotIn("'+91 98765 43210", raw)
        self.assertIn(',-5,', raw)      # ordinary numeric text unchanged
        self.assertIn("'=1+1", self.req('/api/admin/export/leads', auth=True)[2].decode('utf-8-sig'))

    # ================= TASK 5: public review privacy (SEC-05) =================
    def test_23_review_responses_identical_for_unknown_wrong_code_and_success(self):
        cid = self.make_customer('+919000001001'); self.make_order(cid, 'MC-REV0001')
        other = self.make_customer('+919000001002'); self.make_order(other, 'MC-REV0002')
        base = {'rating': 5, 'review': 'Lovely cake', 'service_consent': True}
        with server.connect() as c: before = c.execute('SELECT COUNT(*) FROM reviews').fetchone()[0]
        results = [
            self.req('/api/review', 'POST', dict(base, phone='+919000001001', order_code='MC-REV0001')),   # success
            self.req('/api/review', 'POST', dict(base, phone='+919000009999', order_code='MC-REV0001')),   # unknown phone
            self.req('/api/review', 'POST', dict(base, phone='+919000001001', order_code='MC-WRONG99')),   # wrong code
            self.req('/api/review', 'POST', dict(base, phone='+919000001001', order_code='MC-REV0002')),   # someone else's order
        ]
        self.assertEqual({r[0] for r in results}, {202}); self.assertEqual(len({r[2] for r in results}), 1)   # same status AND identical bytes
        with server.connect() as c:
            self.assertEqual(c.execute('SELECT COUNT(*) FROM reviews').fetchone()[0], before + 1)
            self.assertEqual(c.execute('SELECT customer_id FROM reviews ORDER BY id DESC LIMIT 1').fetchone()[0], cid)

    def test_24_review_requires_order_code_and_validation_is_independent_of_customer(self):
        self.make_customer('+919000001003')
        base = {'rating': 5, 'review': 'x', 'service_consent': True}
        known = self.req('/api/review', 'POST', dict(base, phone='+919000001003'))
        unknown = self.req('/api/review', 'POST', dict(base, phone='+919000009998'))
        self.assertEqual((known[0], known[2]), (400, unknown[2])); self.assertEqual(unknown[0], 400)    # no code: same 400 for both
        self.assertEqual(self.req('/api/review', 'POST', {'phone': '+919000001003', 'order_code': 'MC-A', 'rating': 5, 'review': 'x'})[0], 400)   # consent still required
        self.assertEqual(self.req('/api/review', 'POST', dict(base, phone='+919000001003', order_code='MC-A', rating=9))[0], 400)

    def test_25_review_guessing_is_rate_limited_per_phone_for_known_and_unknown(self):
        self.make_customer('+919000001004')
        for phone in ('+919000001004', '+919000009997'):
            with server.connect() as c: c.execute('DELETE FROM rate_limits')   # separate the shared per-IP public-form bucket from the per-phone bucket under test
            codes = [self.req('/api/review', 'POST', {'phone': phone, 'order_code': f'MC-G{i}', 'rating': 5, 'review': 'x', 'service_consent': True})[0] for i in range(7)]
            self.assertEqual(codes, [202] * 5 + [429] * 2, phone)

    def test_26_coupon_validate_does_not_reveal_customer_existence(self):
        owner = self.make_customer('+919000001005')
        with server.connect() as c:
            c.execute("INSERT INTO rewards(customer_id,code,reward_type,reward_value,discount_percent,expires_at,created_at,is_demo) VALUES(?,?,?,?,?,?,?,0)", (owner, 'STAGEA-1', 'Coupon', '10% off', 10, '2099-01-01', server.now()))
        known_other = self.make_customer('+919000001006')
        a = self.req('/api/coupon/validate', 'POST', {'phone': '+919000001006', 'code': 'STAGEA-1'})      # real customer, not the owner of the code
        b = self.req('/api/coupon/validate', 'POST', {'phone': '+919000007777', 'code': 'STAGEA-1'})      # no such customer
        self.assertEqual((a[0], a[2]), (b[0], b[2])); self.assertEqual(a[0], 400)
        c_ = self.req('/api/coupon/validate', 'POST', {'phone': '+919000001005', 'code': 'STAGEA-1'})
        self.assertEqual(c_[0], 200); self.assertTrue(c_[3]['valid'])

    def test_27_referral_responses_do_not_reveal_customer_existence(self):
        ref = self.make_customer('+919000001007')
        known = self.req('/api/referral', 'POST', {'phone': '+919000001007', 'referred_name': 'Friend One', 'referred_phone': '9000001101', 'service_consent': True})
        unknown = self.req('/api/referral', 'POST', {'phone': '+919000008888', 'referred_name': 'Friend Two', 'referred_phone': '9000001102', 'service_consent': True})
        dup = self.req('/api/referral', 'POST', {'phone': '+919000001007', 'referred_name': 'Friend One', 'referred_phone': '9000001101', 'service_consent': True})
        self.assertEqual({known[0], unknown[0], dup[0]}, {202}); self.assertEqual(len({known[2], unknown[2], dup[2]}), 1)
        self.assertNotIn('referral_code', known[2].decode())
        with server.connect() as c:
            self.assertEqual(c.execute('SELECT COUNT(*) FROM referrals WHERE referrer_id=?', (ref,)).fetchone()[0], 1)
            self.assertEqual(c.execute("SELECT COUNT(*) FROM referrals WHERE referred_name='Friend Two'").fetchone()[0], 0)
        bad1 = self.req('/api/referral', 'POST', {'phone': '+919000001007', 'referred_name': '', 'referred_phone': 'x', 'service_consent': True})
        bad2 = self.req('/api/referral', 'POST', {'phone': '+919000008888', 'referred_name': '', 'referred_phone': 'x', 'service_consent': True})
        self.assertEqual((bad1[0], bad1[2]), (bad2[0], bad2[2])); self.assertEqual(bad1[0], 400)

    def test_28_review_form_in_storefront_collects_order_code(self):
        for fn in ('index.html', 'owner.html'):
            self.assertIn('name="order_code"', (ROOT / 'static' / fn).read_text(), fn)   # the review form field itself

    # ================= TASK 6: other fixes =================
    def test_29_invalid_customer_ids_are_handled_safely(self):
        for q, want in [('1%20OR%201=1', 400), ('abc', 400), ('1.5', 400), ('%27', 400), ('', 404), ('0', 404), ('-1', 404), ('99999999', 404)]:
            st, _, _, j = self.req('/api/admin/activity?customer_id=' + q, auth=True)
            self.assertEqual(st, want, (q, st, j))
        cid = self.make_customer('+919000001010')
        self.assertEqual(self.req(f'/api/admin/activity?customer_id={cid}', auth=True)[0], 200)
        self.assertEqual(self.req('/api/admin/activity?customer_id=1', auth=False)[0], 401)
        with server.connect() as c: self.assertEqual(c.execute('SELECT COUNT(*) FROM admins').fetchone()[0] >= 1, True)

    def test_30_uploads_directory_listing_is_disabled_but_files_still_served(self):
        for path in ('/uploads/', '/uploads', '/uploads//', '/'):
            st, _, raw, _ = self.req(path)
            if path == '/': self.assertEqual(st, 200); continue
            self.assertIn(st, (301, 404), path)
            self.assertNotIn(b'sample.png', raw, path)
        st, _, raw, _ = self.req('/uploads/'); self.assertEqual(st, 404); self.assertNotIn(b'Directory listing', raw)
        st, h, raw, _ = self.req('/uploads/sample.png'); self.assertEqual(st, 200); self.assertTrue(raw.startswith(b'\x89PNG'))
        self.assertEqual(h['X-Content-Type-Options'], 'nosniff')

    def test_31_database_secrets_and_source_are_not_served(self):
        for path in ('/merry_crate.db', '/../merry_crate.db', '/%2e%2e/merry_crate.db', '/.session_secret', '/server.py', '/followups.py', '/..%2fserver.py', '/static/../server.py'):
            st, _, raw, _ = self.req(path)
            self.assertEqual(st, 404, path)

    def test_32_sec08_unused_session_secret_is_gone_from_code_and_docs(self):
        self.assertFalse(hasattr(server, 'SECRET'))
        src = (ROOT / 'server.py').read_text()
        self.assertNotIn("secret_file", src); self.assertNotIn("write_text(SECRET", src)
        for fn in ('README.md', 'DEPLOY.md', 'MESSAGING.md'):
            txt = (ROOT / fn).read_text()
            self.assertNotIn('MERRY_SESSION_SECRET', txt, fn); self.assertNotIn('.session_secret', txt.replace('There is no session-secret file', ''), fn)
        self.assertIn('MERRY_TRUSTED_PROXIES', (ROOT / 'DEPLOY.md').read_text())

    def test_33_backups_and_exports_require_auth_are_uncacheable_and_audited(self):
        for path in ('/api/admin/export-all', '/api/admin/backup', '/api/admin/export', '/api/admin/export/customers'):
            self.assertEqual(self.req(path)[0], 401, path)
        with server.connect() as c: before = c.execute("SELECT COUNT(*) FROM activity_log WHERE entity_type='backup'").fetchone()[0]
        for path, name in (('/api/admin/export-all', 'merry-crate-business-export.json'), ('/api/admin/backup', 'merry-crate-config-backup.json')):
            st, h, raw, j = self.req(path, auth=True)
            self.assertEqual(st, 200); self.assertEqual(h['Cache-Control'], 'no-store'); self.assertIn('attachment', h['Content-Disposition']); self.assertIn(name, h['Content-Disposition'])
            self.assertNotIn('password_hash', raw.decode()); self.assertNotIn('token_hash', raw.decode())
        self.assertEqual(self.req('/api/admin/export/customers', auth=True)[0], 200)
        with server.connect() as c:
            rows = c.execute("SELECT action,details FROM activity_log WHERE entity_type='backup' ORDER BY id").fetchall()
        self.assertEqual(len(rows) - before, 3)
        self.assertTrue(all(r['details'] == 'by owner-a' for r in rows[-3:]))

    def test_34_gitignore_protects_database_backups_and_secrets(self):
        lines = {l.strip() for l in (ROOT / '.gitignore').read_text().splitlines()}
        for need in ['*.db', '*.db-wal', '*.db-shm', '*.sqlite3', 'merry-crate-*.json', 'merry-crate-*.csv', '*backup*.json', 'backups/', '.env', '.session_secret', '__pycache__/', 'static/uploads/*']:
            self.assertIn(need, lines, need)

    def test_35_existing_public_flow_still_works_after_hardening(self):
        st, _, _, j = self.enquiry(phone='9555000001', source='reel-cakes', campaign='christmas2026'); self.assertEqual(st, 201); self.assertTrue(j['reward_code'])
        self.assertEqual(self.req('/api/admin/me', auth=True)[3]['user'], 'owner-a')
        self.assertEqual(self.req('/api/admin/me')[0], 401)
        self.assertEqual(self.req('/api/store')[0], 200)


if __name__ == '__main__':
    unittest.main(verbosity=2)

"""v15.2.1 Stage B functional tests: FU-01..05, BR-01..03, REG-01, TZ-01 and the enquiry-flow 500 regression.
Isolated temp DB. Server-side + static-source checks; NO real browser. Run: python -m unittest test_v15_2_1_stage_b_functional"""
import hashlib, http.client, json, logging, re, shutil, sqlite3, subprocess, tempfile, threading, unittest
from datetime import datetime, timedelta
from pathlib import Path
import server, messaging, followups

ROOT = Path(__file__).resolve().parent
TEMP = Path(tempfile.mkdtemp(prefix='merry-crate-stage-b-'))
DB = TEMP / 't.db'; shutil.copy2(ROOT / 'merry_crate.db', DB)
server.DB = DB; server.init_db(); messaging.init(server.connect)
PW = 'StrongTestPassword123'

class Capture(logging.Handler):
    def __init__(s): super().__init__(); s.records = []
    def emit(s, r): s.records.append(r)

class StageBFunctional(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.http = server.ThreadingHTTPServer(('127.0.0.1', 0), server.Handler); cls.port = cls.http.server_port
        threading.Thread(target=cls.http.serve_forever, daemon=True).start(); cls.token = 'stage-b-session'
        with server.connect() as c:
            c.execute('INSERT OR IGNORE INTO admins(username,password_hash,created_at) VALUES(?,?,?)', ('owner-b', server.pw_hash(PW), server.now()))
            aid = c.execute('SELECT id FROM admins WHERE username=?', ('owner-b',)).fetchone()['id']; cls.aid = aid
            c.execute('INSERT OR REPLACE INTO sessions VALUES(?,?,?,?)', (hashlib.sha256(cls.token.encode()).hexdigest(), aid, '2099-01-01T00:00:00', server.now()))
    @classmethod
    def tearDownClass(cls): cls.http.shutdown(); cls.http.server_close(); shutil.rmtree(TEMP, ignore_errors=True)
    def setUp(self):
        server.TRUSTED_PROXIES = []
        with server.connect() as c: c.execute('DELETE FROM rate_limits'); messaging.set_tz('Asia/Kolkata'); c.execute("INSERT OR REPLACE INTO settings VALUES('fu_timezone','Asia/Kolkata')")
        self.cap = Capture(); logging.getLogger('merry_crate').addHandler(self.cap)
    def tearDown(self): logging.getLogger('merry_crate').removeHandler(self.cap)
    def req(self, path, method='GET', body=None, auth=False):
        h = {}; data = None
        if body is not None: data = json.dumps(body).encode(); h['Content-Type'] = 'application/json'
        if auth: h['Cookie'] = 'mc_session=' + self.token
        conn = http.client.HTTPConnection('127.0.0.1', self.port, timeout=10); conn.request(method, path, body=data, headers=h)
        r = conn.getresponse(); raw = r.read(); conn.close()
        if method != 'GET':
            with server.connect() as c: c.execute('BEGIN IMMEDIATE'); c.rollback()
        try: j = json.loads(raw)
        except Exception: j = None
        return r.status, j
    def cust(self, phone, name='B Cust', **kw):
        with server.connect() as c:
            cols = dict(name=name, phone=phone, source='Direct', created_at=server.now(), is_demo=0); cols.update(kw)
            return c.execute('INSERT INTO customers(%s) VALUES(%s)' % (','.join(cols), ','.join('?' * len(cols))), list(cols.values())).lastrowid
    def row(self, cid):
        with server.connect() as c: return dict(c.execute('SELECT * FROM customers WHERE id=?', (cid,)).fetchone())
    def no_500_logged(self): self.assertEqual([r for r in self.cap.records if r.levelno >= logging.ERROR], [])

    # ---------- enquiry flow (the four masked-500 regression) ----------
    def enquiry(self, phone, **kw):
        b = {'name': 'Visitor', 'phone': phone, 'offer': 'Christmas enquiry', 'service_consent': True}; b.update(kw); return self.req('/api/enquiry', 'POST', b)
    def test_e1_enquiry_valid_creates_lead_and_no_error_logged(self):
        st, j = self.enquiry('9811100001'); self.assertEqual(st, 201, j); self.assertTrue(j['reward_code']); self.no_500_logged()
    def test_e2_enquiry_international_and_formatted_numbers(self):
        for i, p in enumerate(['+91 98111 00002', '09811100003', '919811100004', '+1 415 555 2671']):
            st, j = self.enquiry(p); self.assertEqual(st, 201, (p, j))
        self.no_500_logged()
    def test_e3_enquiry_repeat_customer_with_promotional_optin_is_audited(self):
        self.assertEqual(self.enquiry('9811100005')[0], 201)
        st, j = self.enquiry('9811100005', marketing_consent=True); self.assertEqual(st, 201, j); self.no_500_logged()
        with server.connect() as c:
            cu = c.execute("SELECT * FROM customers WHERE phone='9811100005'").fetchone(); self.assertEqual((cu['marketing_consent'], bool(cu['consent_at'])), (1, True))
            self.assertEqual(c.execute('SELECT COUNT(*) FROM fu_consent_audit WHERE customer_id=?', (cu['id'],)).fetchone()[0], 1)
    def test_e4_enquiry_then_followup_preparation_does_not_fail(self):
        self.assertEqual(self.enquiry('9811100006')[0], 201)
        with server.connect() as c: res = followups.run_prepare(c, followups.current(c), force=True, raise_errors=True)
        self.assertNotIn('error', res); self.no_500_logged()
    def test_e5_enquiry_rejects_invalid_numbers_with_400_not_500(self):
        for p in ['12345', 'abcdefghij', '0000000000', '9999999999', '0221234567', '']:
            st, j = self.enquiry(p); self.assertEqual(st, 400, (p, j))
        self.no_500_logged()

    # ---------- FU-01 phone validation ----------
    def test_fu01_phone_check_matrix(self):
        ok = {'9876543210': '919876543210', '+91 98765 43210': '919876543210', '09876543210': '919876543210', '0091 9876543210': '919876543210', '919876543210': '919876543210', '+14155552671': '14155552671'}
        for raw, norm in ok.items(): self.assertEqual(messaging.phone_check(raw), {'ok': True, 'norm': norm, 'reason': ''}, raw)
        for raw in ['', None, '12345', '5876543210', '2223334444', '9999999999', '0123456789', '98765x3210', '+91 12345 67890', '98765+43210', '+919876543', '00000000000', '1234567890123456']:
            r = messaging.phone_check(raw); self.assertFalse(r['ok'], raw); self.assertEqual(r['norm'], ''); self.assertTrue(r['reason'])
    def test_fu01_manual_customer_and_patch_reject_invalid_phone(self):
        st, j = self.req('/api/admin/customers/manual', 'POST', {'name': 'Landline', 'phone': '02212345678'}, auth=True); self.assertEqual(st, 400, j)
        cid = self.cust('9811100010'); st, j = self.req(f'/api/admin/customers/{cid}', 'PATCH', {'phone': '12345'}, auth=True); self.assertEqual(st, 400, j)
        self.assertEqual(self.row(cid)['phone'], '9811100010')
    def test_fu01_giveaway_rejects_invalid_number(self):
        st, j = self.req('/api/giveaway/register', 'POST', {'name': 'Gift Er', 'phone': '1234567890', 'service_consent': True}); self.assertNotIn(st, (201, 500), j)

    # ---------- FU-02 scheduler ----------
    def test_fu02_failure_is_rolled_back_logged_persisted_and_visible(self):
        cid = self.cust('9811100020', service_consent_at=server.now(), marketing_consent=1, consent_at=server.now())
        orig = followups.prepare
        def boom(c, now=None, force=False):
            c.execute("INSERT INTO fu_festivals(name,month,day,year,created_at) VALUES('PARTIAL',1,1,2099,'x')"); raise RuntimeError('boom-fu02')
        followups.prepare = boom
        try:
            with server.connect() as c:
                res = followups.run_prepare(c, followups.current(c), force=True, where='test'); self.assertIn('boom-fu02', res['error'])
                self.assertIsNone(c.execute("SELECT 1 FROM fu_festivals WHERE name='PARTIAL'").fetchone())      # partial work rolled back
                self.assertEqual(c.execute("SELECT COUNT(*) FROM followup_scheduler_log WHERE ok=0 AND error LIKE '%boom-fu02%'").fetchone()[0], 1)
                h = followups.health(c, followups.current(c)); self.assertIn('prep_failed', [w['code'] for w in h['warnings']])
                with self.assertRaises(followups.PrepareFailed): followups.run_prepare(c, followups.current(c), force=True, raise_errors=True)
        finally: followups.prepare = orig
        self.assertTrue(any('boom-fu02' in r.getMessage() and r.exc_info for r in self.cap.records))             # logged with traceback
        with server.connect() as c: self.assertNotIn('error', followups.run_prepare(c, followups.current(c), force=True))
    def test_fu02_scheduler_tick_never_raises_and_concurrent_runs_dont_duplicate(self):
        self.cust('9811100021'); self.assertTrue(followups.scheduler_tick(server.connect))
        def go(): followups.scheduler_tick(server.connect)
        ts = [threading.Thread(target=go) for _ in range(4)]; [t.start() for t in ts]; [t.join() for t in ts]
        with server.connect() as c: self.assertEqual(c.execute('SELECT COUNT(*)-COUNT(DISTINCT dedupe_key) FROM fu_messages').fetchone()[0], 0)

    # ---------- FU-03 consent ----------
    def test_fu03_promo_optin_requires_explicit_consent_and_timestamp(self):
        base = {'phone': '9811100030', 'opted_out': 0, 'marketing_consent': 1, 'consent_at': '2026-11-01T10:00:00'}
        self.assertTrue(followups.promo_optin(base))
        for ch in ({'marketing_consent': None}, {'marketing_consent': 0}, {'consent_at': ''}, {'consent_at': None}, {'opted_out': 1}): self.assertFalse(followups.promo_optin({**base, **ch}), ch)
        self.assertFalse(followups.gate({**base, 'consent_at': ''}, 'marketing')[0])
        self.assertFalse(followups.gate({**base, 'phone': '123'}, 'marketing')[0])
        self.assertFalse(followups.gate({**base, 'service_consent_at': ''}, 'service')[0])
    def test_fu03_enquiry_entry_consent_never_creates_promotional_consent(self):
        self.assertEqual(self.enquiry('9811100031')[0], 201)
        with server.connect() as c: cu = c.execute("SELECT * FROM customers WHERE phone='9811100031'").fetchone()
        self.assertEqual((cu['marketing_consent'], cu['consent_at']), (0, '')); self.assertTrue(cu['service_consent_at'])
    def test_fu03_owner_consent_change_needs_reason_and_is_audited_with_actor(self):
        cid = self.cust('9811100032', service_consent_at=server.now())
        st, j = self.req('/api/admin/followups/consent', 'POST', {'customer_id': cid, 'marketing_consent': True}, auth=True); self.assertEqual(st, 400, j)
        st, j = self.req('/api/admin/followups/consent', 'POST', {'customer_id': cid, 'marketing_consent': True, 'reason': 'Customer asked in shop'}, auth=True); self.assertEqual(st, 200, j)
        with server.connect() as c: a = c.execute('SELECT * FROM fu_consent_audit WHERE customer_id=?', (cid,)).fetchone()
        self.assertEqual((a['field_name'], a['new_value'], a['actor_id'], a['reason']), ('marketing_consent', '1', self.aid, 'Customer asked in shop')); self.assertTrue(a['created_at'])
        self.assertTrue(followups.promo_optin(self.row(cid)))

    # ---------- FU-04 invalid WhatsApp numbers ----------
    def test_fu04_invalid_numbers_get_no_link_and_appear_in_attention_list(self):
        cid = self.cust('0221234567', name='Bad Number', service_consent_at=server.now())
        with server.connect() as c:
            c.execute("INSERT INTO fu_messages(dedupe_key,customer_id,category,event_type,consent_class,recipient_name,phone,body,template_key,scheduled_for,scheduled_at,status,created_at,updated_at) VALUES('t-fu04',?,'reviews','review_request','service','Bad Number','0221234567','hello','x',?,?,'Ready',?,?)", (cid, messaging.today().isoformat(), server.now(), server.now(), server.now()))
            followups.reconcile(c, followups.current(c))
            m = dict(c.execute("SELECT * FROM fu_messages WHERE dedupe_key='t-fu04'").fetchone()); self.assertEqual(m['status'], 'Due'); self.assertIn('Invalid WhatsApp number', m['attention_reason'])
            self.assertEqual(followups.public_message(c, m)['wa_link'] if hasattr(followups, 'public_message') else '', '')
        st, j = self.req('/api/admin/followups/attention', auth=True); self.assertEqual(st, 200, j)
        self.assertIn(cid, [x['customer_id'] for x in j['invalid_numbers']]); self.assertTrue(all(x['reason'] for x in j['invalid_numbers']))
        self.assertEqual(followups.wa_link('0221234567', 'x'), '')

    # ---------- FU-05 PATCH ----------
    def test_fu05_patch_only_changes_supplied_fields(self):
        cid = self.cust('9811100040', name='Keep Me', vip=1, notes='secret note', marketing_consent=1, consent_at='2026-11-01T10:00:00', service_consent_at='2026-11-01T10:00:00', email='a@b.co')
        st, j = self.req(f'/api/admin/customers/{cid}', 'PATCH', {'email': 'new@b.co'}, auth=True); self.assertEqual(st, 200, j)
        r = self.row(cid); self.assertEqual((r['vip'], r['notes'], r['marketing_consent'], r['consent_at'], r['service_consent_at'], r['name'], r['email']), (1, 'secret note', 1, '2026-11-01T10:00:00', '2026-11-01T10:00:00', 'Keep Me', 'new@b.co'))
    def test_fu05_patch_consent_change_needs_reason_audited_and_optout_guard(self):
        cid = self.cust('9811100041', marketing_consent=0, service_consent_at=server.now())
        self.assertEqual(self.req(f'/api/admin/customers/{cid}', 'PATCH', {'marketing_consent': True}, auth=True)[0], 400)
        self.assertEqual(self.row(cid)['marketing_consent'], 0)
        st, j = self.req(f'/api/admin/customers/{cid}', 'PATCH', {'marketing_consent': True, 'reason': 'Signed paper form'}, auth=True); self.assertEqual(st, 200, j)
        r = self.row(cid); self.assertEqual(r['marketing_consent'], 1); self.assertTrue(r['consent_at'])
        with server.connect() as c: self.assertEqual(c.execute("SELECT actor_id FROM fu_consent_audit WHERE customer_id=? AND source='Owner customer edit'", (cid,)).fetchone()[0], self.aid)
        oid = self.cust('9811100042', opted_out=1); self.assertEqual(self.req(f'/api/admin/customers/{oid}', 'PATCH', {'marketing_consent': True, 'reason': 'trying anyway'}, auth=True)[0], 409)
    def test_fu05_patch_validation(self):
        cid = self.cust('9811100043'); other = self.cust('9811100044')
        for body, code in (({'name': ''}, 400), ({'vip': 'yes'}, 400), ({'phone': '9811100044'}, 409), ({'marketing_consent': 'true', 'reason': 'xxxxxx'}, 400)):
            self.assertEqual(self.req(f'/api/admin/customers/{cid}', 'PATCH', body, auth=True)[0], code, body)
        self.assertEqual(self.req('/api/admin/customers/99999999', 'PATCH', {'name': 'x'}, auth=True)[0], 404)
        self.assertEqual(self.req(f'/api/admin/customers/{cid}', 'PATCH', {'name': 'x'})[0], 401)

    # ---------- BR-01..03 backup & restore ----------
    def test_br01_restore_validates_settings_and_rejects_bad_backup_untouched(self):
        with server.connect() as c: before = c.execute('SELECT COUNT(*) FROM customers').fetchone()[0]
        bad = {'backup_type': 'merry-crate-owner-backup', 'data': {'customers': [{'name': 'ShouldNotExist', 'phone': '9811100050', 'created_at': 'x', 'source': 'Direct'}]}}
        for k, v in (('fu_timezone', 'Mars/Phobos'), ('fu_prep_time', '25:99'), ('fu_enabled', 'maybe'), ('fu_frequency', 'wild'), ('fu_templates', '{"bogus_key":"x"}'), ('fu_paused_categories', '["nope"]')):
            st, j = self.req('/api/admin/restore', 'POST', {**bad, 'settings': {k: v}}, auth=True); self.assertEqual(st, 400, (k, j))
        with server.connect() as c:
            self.assertEqual(c.execute('SELECT COUNT(*) FROM customers').fetchone()[0], before); self.assertIsNone(c.execute("SELECT 1 FROM customers WHERE phone='9811100050'").fetchone())
    def test_br01_runtime_state_settings_are_not_restored(self):
        st, j = self.req('/api/admin/restore', 'POST', {'backup_type': 'merry-crate-owner-backup', 'data': {}, 'settings': {'fu_last_error': 'planted', 'tz_sql_modifier': '+999 minutes', 'fu_prep_time': '09:15'}}, auth=True); self.assertEqual(st, 200, j)
        with server.connect() as c:
            self.assertEqual(messaging.setting(c, 'fu_prep_time'), '09:15'); self.assertNotEqual(messaging.setting(c, 'fu_last_error'), 'planted'); self.assertNotEqual(messaging.setting(c, 'tz_sql_modifier'), '+999 minutes')
            c.execute("UPDATE settings SET value='08:00' WHERE key='fu_prep_time'")
    def test_br02_restore_is_atomic_on_failure(self):
        with server.connect() as c: before = c.execute('SELECT COUNT(*) FROM customers').fetchone()[0]; tz0 = messaging.setting(c, 'fu_timezone', 'Asia/Kolkata')
        orig = messaging.load_tz
        def boom(c): raise RuntimeError('restore-boom')
        messaging.load_tz = boom
        try: st, j = self.req('/api/admin/restore', 'POST', {'backup_type': 'merry-crate-owner-backup', 'data': {'customers': [{'name': 'Atomic', 'phone': '9811100051', 'created_at': 'x', 'source': 'Direct'}]}, 'settings': {'fu_prep_time': '07:07'}}, auth=True)
        finally: messaging.load_tz = orig
        self.assertEqual(st, 500, j); self.assertIn('rolled back', j['error'])
        with server.connect() as c:
            self.assertEqual(c.execute('SELECT COUNT(*) FROM customers').fetchone()[0], before); self.assertNotEqual(messaging.setting(c, 'fu_prep_time'), '07:07'); self.assertEqual(messaging.setting(c, 'fu_timezone', 'Asia/Kolkata'), tz0)
    def test_br03_export_restore_roundtrip_keeps_consent_audit_and_is_idempotent(self):
        cid = self.cust('9811100052', name='Round Trip', marketing_consent=1, consent_at='2026-11-02T10:00:00', service_consent_at='2026-11-02T10:00:00', vip=1)
        self.assertEqual(self.req('/api/admin/followups/consent', 'POST', {'customer_id': cid, 'opted_out': True, 'reason': 'Asked to stop messages'}, auth=True)[0], 200)
        conn = http.client.HTTPConnection('127.0.0.1', self.port); conn.request('GET', '/api/admin/export-all', headers={'Cookie': 'mc_session=' + self.token}); r = conn.getresponse(); export = json.loads(r.read()); conn.close()
        self.assertEqual(r.status, 200); self.assertIn('fu_consent_audit', export['data']); self.assertNotIn('tz_sql_modifier', export['settings'])
        with server.connect() as c: c.execute('DELETE FROM customers WHERE id=?', (cid,))
        for _ in range(2):
            st, j = self.req('/api/admin/restore', 'POST', export, auth=True); self.assertEqual(st, 200, j)
        with server.connect() as c:
            rows = c.execute("SELECT * FROM customers WHERE phone='9811100052'").fetchall(); self.assertEqual(len(rows), 1)
            self.assertEqual((rows[0]['vip'], rows[0]['opted_out'], rows[0]['marketing_consent']), (1, 1, 0))
            n = c.execute("SELECT COUNT(*) FROM fu_consent_audit WHERE customer_id=? AND field_name='opted_out'", (rows[0]['id'],)).fetchone()[0]; self.assertEqual(n, 1)
    def test_br03_config_backup_is_itself_restorable(self):
        conn = http.client.HTTPConnection('127.0.0.1', self.port); conn.request('GET', '/api/admin/backup', headers={'Cookie': 'mc_session=' + self.token}); r = conn.getresponse(); b = json.loads(r.read()); conn.close()
        self.assertIsInstance(b.get('data'), dict); self.assertEqual(self.req('/api/admin/restore', 'POST', b, auth=True)[0], 200)

    # ---------- REG-01 VIP ----------
    def test_reg01_vip_toggle_admin_and_legacy_routes(self):
        cid = self.cust('9811100060', vip=0)
        for path in (f'/api/admin/customers/{cid}/vip', f'/api/customer/{cid}/vip'):
            for val in (True, False):
                st, j = self.req(path, 'PATCH', {'vip': val}, auth=True); self.assertEqual((st, j['vip']), (200, val), path); self.assertEqual(self.row(cid)['vip'], int(val))
        with server.connect() as c: self.assertGreaterEqual(c.execute("SELECT COUNT(*) FROM activity_log WHERE entity_id=? AND action='VIP status changed'", (cid,)).fetchone()[0], 4)
    def test_reg01_vip_validation_auth_and_demo_protection(self):
        cid = self.cust('9811100061'); p = f'/api/admin/customers/{cid}/vip'
        self.assertEqual(self.req(p, 'PATCH', {'vip': True})[0], 401)
        for bad in ({'vip': 'true'}, {'vip': 1}, {}, {'x': 1}): self.assertEqual(self.req(p, 'PATCH', bad, auth=True)[0], 400, bad)
        self.assertEqual(self.req('/api/admin/customers/99999999/vip', 'PATCH', {'vip': True}, auth=True)[0], 404)
        demo = self.cust('9811100062', is_demo=1); self.assertEqual(self.req(f'/api/admin/customers/{demo}/vip', 'PATCH', {'vip': True}, auth=True)[0], 404)
        self.assertEqual(self.row(cid)['vip'], 0)
    def test_reg01_owner_ui_has_vip_toggle_on_admin_route_with_error_handling(self):
        s = (ROOT / 'static/owner.html').read_text(encoding='utf-8')
        self.assertIn("toggleVip(${x.id},${x.vip?0:1})", s); fn = re.search(r'async function toggleVip\(.*', s).group(0).split('\n')[0]
        self.assertIn("/api/admin/customers/'+Number(id)+'/vip", fn); self.assertIn('catch(e)', fn); self.assertIn('api(', fn)
        self.assertIn('d.reason=why', s)   # editor asks for a reason when promotional consent changes

    # ---------- TZ-01 ----------
    def test_tz01_one_business_timezone_everywhere(self):
        self.assertEqual(messaging.tz_name(), 'Asia/Kolkata')
        for tz in ('Asia/Kolkata', 'America/New_York', 'Pacific/Auckland'):
            self.assertTrue(messaging.set_tz(tz)); real = datetime.now(messaging.get_tz()).replace(tzinfo=None)
            for stamp in (messaging.now(), server.now()): self.assertLess(abs((datetime.fromisoformat(stamp) - real).total_seconds()), 5, tz)
            self.assertEqual(messaging.today(), real.date())
        self.assertFalse(messaging.set_tz('Not/AZone')); self.assertEqual(messaging.tz_name(), 'Pacific/Auckland')
    def test_tz01_settings_change_propagates_to_sql_and_triggers(self):
        st, j = self.req('/api/admin/followups/settings', 'POST', {'timezone': 'America/New_York'}, auth=True); self.assertEqual(st, 200, j)
        try:
            self.assertEqual(messaging.tz_name(), 'America/New_York')
            with server.connect() as c:
                self.assertEqual(messaging.setting(c, 'tz_sql_modifier'), messaging.sql_modifier()); self.assertRegex(messaging.sql_modifier(), r'^-\d+ minutes$')
                self.assertEqual(c.execute('SELECT mc_today()').fetchone()[0], messaging.today().isoformat())
                cid = self.cust('9811100070'); ev = c.execute("SELECT created_at FROM crm_timeline_events WHERE customer_id=? LIMIT 1", (cid,)).fetchone()
                self.assertIsNotNone(ev)
        finally: self.req('/api/admin/followups/settings', 'POST', {'timezone': 'Asia/Kolkata'}, auth=True)
        self.assertEqual(messaging.tz_name(), 'Asia/Kolkata')
    def test_tz01_trigger_timestamps_use_business_offset(self):
        with server.connect() as c:
            messaging.set_tz('Asia/Kolkata'); messaging.sync_sql_tz(c)
            cid = c.execute('INSERT INTO customers(name,phone,source,created_at,is_demo) VALUES(?,?,?,?,0)', ('TZ Ref', '9811100071', 'Direct', server.now())).lastrowid
            c.execute("INSERT INTO referrals(referrer_id,referred_name,referred_phone,status,created_at) VALUES(?,?,?,?,?)", (cid, 'R', '9811100072', 'Pending', server.now()))
            r = c.execute("SELECT created_at FROM crm_timeline_events WHERE customer_id=? AND source_table='referrals' ORDER BY id DESC LIMIT 1", (cid,)).fetchone()
        self.assertIsNotNone(r)
        ts = datetime.fromisoformat(r[0].replace(' ', 'T')); self.assertLess(abs((ts - datetime.now(messaging.get_tz()).replace(tzinfo=None)).total_seconds()), 10)
    def test_tz01_no_utc_or_system_local_time_sources_remain(self):
        for f in ('server.py', 'crm.py', 'followups.py', 'messaging.py'):
            src = (ROOT / f).read_text(encoding='utf-8')
            for pat in (r'utcnow\(', r'date\.today\(', r"date\('now'", r"datetime\('now'\s*,\s*'localtime'"): self.assertIsNone(re.search(pat, src.replace("datetime('now',COALESCE((SELECT value FROM settings WHERE key='tz_sql_modifier')", '')), (f, pat))

if __name__ == '__main__': unittest.main()

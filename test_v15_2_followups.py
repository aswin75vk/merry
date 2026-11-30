"""Isolated Smart Follow-ups (v15.2) tests. Run: python test_v15_2_followups.py
Every test runs against a throw-away copy of the bundled database; the real database is never touched."""
import hashlib, json, shutil, sqlite3, tempfile, threading, unittest, urllib.error, urllib.request, subprocess, py_compile, re
from datetime import date, datetime, timedelta
from pathlib import Path
import server, followups, messaging

ROOT = Path(__file__).resolve().parent
TEMP = Path(tempfile.mkdtemp(prefix='merry-crate-v15-2-tests-'))
DB = TEMP / 'fu_test.db'
shutil.copy2(ROOT / 'merry_crate.db', DB)
server.DB = DB
server.init_db()
TODAY = date(2026, 12, 1)
S_SENT = followups.S_SENT

def at(day, hour=10, minute=0):
    with server.connect() as c: tz = followups.tzinfo(c)
    return datetime(day.year, day.month, day.day, hour, minute, tzinfo=tz)
NOW = at(TODAY)
def iso(d): return d.isoformat()
_phone = [9000000000]
def newphone():
    _phone[0] += 1; return f'+91{_phone[0]}'

def mk(name='Test Customer', marketing=0, service=True, opted=0, demo=0, **kw):
    ph = kw.pop('phone', newphone())
    cols = dict(name=name, phone=ph, source='Test', created_at=server.now(), marketing_consent=marketing, consent_at=server.now() if marketing else '',
                service_consent_at=server.now() if service else '', opted_out=opted, is_demo=demo); cols.update(kw)
    with server.connect() as c:
        return c.execute(f'INSERT INTO customers({",".join(cols)}) VALUES({",".join("?"*len(cols))})', list(cols.values())).lastrowid
def order(cid, status='Delivered', delivery=None, offer='Plum cake box', address='', code=None, created=None, updated=''):
    with server.connect() as c:
        return c.execute('INSERT INTO orders(order_code,customer_id,offer,amount,status,payment_status,delivery_date,delivery_address,created_at,updated_at,is_demo) VALUES(?,?,?,?,?,?,?,?,?,?,0)',
                         (code or f'T-{cid}-{status[:3]}-{delivery}', cid, offer, 900, status, 'Paid', iso(delivery) if delivery else '', address, created or (iso(delivery) if delivery else iso(TODAY)) + 'T09:00:00', updated)).lastrowid
def lead(cid, status='New', created=None, giveaway_entry=None, offer='Hamper'):
    with server.connect() as c:
        return c.execute('INSERT INTO leads(customer_id,offer,status,created_at,giveaway_entry_id,is_demo) VALUES(?,?,?,?,?,0)', (cid, offer, status, (created or iso(TODAY)) + 'T09:00:00', giveaway_entry)).lastrowid
def prep(now=NOW, force=False):
    with server.connect() as c: return followups.prepare(c, now, force)
def rows(cid, **where):
    with server.connect() as c:
        q = 'SELECT * FROM fu_messages WHERE customer_id=?'; a = [cid]
        for k, v in where.items(): q += f' AND {k}=?'; a.append(v)
        return [dict(r) for r in c.execute(q + ' ORDER BY id', a)]
def events(cid, **w): return sorted(r['event_type'] for r in rows(cid, **w))
def q1(sql, *a):
    with server.connect() as c: return c.execute(sql, a).fetchone()
def setting(**d):
    with server.connect() as c: followups.settings_save(c, d)

class SmartFollowupTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.http = server.ThreadingHTTPServer(('127.0.0.1', 0), server.Handler)
        threading.Thread(target=cls.http.serve_forever, daemon=True).start()
        cls.base = f'http://127.0.0.1:{cls.http.server_port}'; cls.token = 'fu-test-session'
        with server.connect() as c:
            c.execute('INSERT OR IGNORE INTO admins(username,password_hash,created_at) VALUES(?,?,?)', ('fu-test', server.pw_hash('StrongTestPassword123'), server.now()))
            aid = c.execute('SELECT id FROM admins WHERE username=?', ('fu-test',)).fetchone()['id']
            c.execute('INSERT OR REPLACE INTO sessions VALUES(?,?,?,?)', (hashlib.sha256(cls.token.encode()).hexdigest(), aid, '2099-01-01T00:00:00', server.now()))
        cls.before = {t: q1(f'SELECT COUNT(*) FROM {t}')[0] for t in ['customers', 'orders', 'leads', 'rewards', 'reviews', 'referrals', 'giveaway_campaigns', 'campaigns']}
    @classmethod
    def tearDownClass(cls): cls.http.shutdown(); cls.http.server_close(); shutil.rmtree(TEMP, ignore_errors=True)
    def setUp(self): followups.CLOCK = None; setting(enabled=True, promo_limit=15, frequency='balanced', paused_categories=[], prep_time='08:00', quiet_start='21:00', quiet_end='09:00', timezone='Asia/Kolkata')

    def req(self, path, method='GET', body=None, auth=True, clock=None):
        followups.CLOCK = (lambda tz: clock) if clock else None
        data = json.dumps(body).encode() if body is not None else None; h = {}
        if data is not None: h['Content-Type'] = 'application/json'
        if auth: h['Cookie'] = 'mc_session=' + self.token
        try:
            r = urllib.request.urlopen(urllib.request.Request(self.base + path, data=data, headers=h, method=method), timeout=10)
            return r.status, json.loads(r.read()) if 'json' in r.headers.get('Content-Type', '') else r.read()
        except urllib.error.HTTPError as e: return e.code, json.loads(e.read() or b'{}')
        finally: followups.CLOCK = None

    # ---- 4/5 occasions
    def test_01_birthday_reminder_7_days_before_and_wish_on_day(self):
        a = mk('Asha Rao', marketing=1, birthday=iso(TODAY + timedelta(days=7)).replace(iso(TODAY + timedelta(days=7))[:4], '1990'))
        b = mk('Bala', marketing=1, birthday='1985-' + iso(TODAY)[5:])
        prep(); self.assertEqual(events(a), ['birthday_reminder']); self.assertEqual(events(b), ['birthday_wish'])
        self.assertIn('birthday', rows(a)[0]['body'].lower()); self.assertTrue(rows(b)[0]['body'].startswith('Happy Birthday, Bala'))
    def test_02_anniversary_reminder_and_wish_and_other_occasion(self):
        a = mk('Anu', marketing=1, anniversary='2015-' + iso(TODAY + timedelta(days=6))[5:])
        b = mk('Bhim', marketing=1, anniversary='--' + iso(TODAY)[5:])
        c_ = mk('Chitra', marketing=1, occasion='Housewarming', occasion_date=iso(TODAY + timedelta(days=5)))
        d = mk('Dev', marketing=1, occasion='Trip', occasion_date='not-a-date', birthday='garbage')
        prep(); self.assertEqual(events(a), ['anniversary_reminder']); self.assertEqual(events(b), ['anniversary_wish'])
        self.assertEqual(events(c_), ['occasion_reminder']); self.assertIn('Housewarming', rows(c_)[0]['body']); self.assertEqual(rows(d), [])
    def test_03_no_invented_occasion_dates_and_no_duplicates_for_same_occasion(self):
        a = mk('NoDates', marketing=1); b = mk('Once', marketing=1, birthday='1990-' + iso(TODAY + timedelta(days=7))[5:])
        for _ in range(4): prep()
        self.assertEqual(rows(a), []); self.assertEqual(len(rows(b)), 1)

    # ---- 6/7 purchase follow-ups
    def test_04_first_purchase_thanks_and_review_request_are_consolidated(self):
        a = mk('Fiona'); order(a, 'Delivered', TODAY - timedelta(days=1)); prep()
        r = rows(a); self.assertEqual([x['event_type'] for x in r], ['review_request']); self.assertEqual(r[0]['template_key'], 'first_purchase_thanks_review')
        self.assertEqual(r[0]['consent_class'], 'service'); self.assertEqual(r[0]['status'], 'Ready')
    def test_05_seven_day_followup_for_first_time_buyers_only(self):
        a = mk('Gita'); order(a, 'Delivered', TODAY - timedelta(days=8))
        b = mk('Hari'); order(b, 'Delivered', TODAY - timedelta(days=8), code='H1'); order(b, 'Delivered', TODAY - timedelta(days=40), code='H0')
        prep(); self.assertEqual(events(a), ['post_purchase_7d']); self.assertNotIn('post_purchase_7d', events(b))
    def test_06_repeat_reminders_30_day_and_15_day_rules(self):
        a = mk('Ira', marketing=1); order(a, 'Delivered', TODAY - timedelta(days=31))
        b = mk('Jay', marketing=1); order(b, 'Delivered', TODAY - timedelta(days=16))
        c_ = mk('Kala', marketing=1); order(c_, 'Delivered', TODAY - timedelta(days=16), code='K1'); order(c_, 'Delivered', TODAY - timedelta(days=100), code='K0')
        prep(); self.assertEqual(events(a), ['repeat_30']); self.assertEqual(events(b), []); self.assertEqual(events(c_), ['repeat_15'])
    def test_07_inactivity_60_and_90_day_detection(self):
        a = mk('Lal', marketing=1); order(a, 'Delivered', TODAY - timedelta(days=61)); b = mk('Mani', marketing=1); order(b, 'Delivered', TODAY - timedelta(days=91))
        c_ = mk('NoConsent', marketing=0); order(c_, 'Delivered', TODAY - timedelta(days=61))
        prep(); self.assertEqual(events(a), ['inactive_60']); self.assertEqual(events(b), ['inactive_90']); self.assertEqual(events(c_), [])
        self.assertIn('welcome you back', rows(a)[0]['body'])
    def test_08_new_purchase_suppresses_outdated_inactivity_message(self):
        a = mk('Nia', marketing=1); order(a, 'Delivered', TODAY - timedelta(days=62), code='N0'); prep()
        self.assertEqual(events(a), ['inactive_60']); order(a, 'Delivered', TODAY, code='N1'); prep()
        r = [x for x in rows(a) if x['event_type'] == 'inactive_60'][0]; self.assertEqual(r['status'], 'Cancelled'); self.assertIn('purchased again', r['status_reason'])
        b = mk('Om', marketing=1); order(b, 'Delivered', TODAY - timedelta(days=62), code='O0'); order(b, 'Delivered', TODAY - timedelta(days=3), code='O1'); prep()
        self.assertNotIn('inactive_60', events(b))
    def test_09_order_in_progress_blocks_reactivation(self):
        a = mk('Pia', marketing=1); order(a, 'Delivered', TODAY - timedelta(days=61), code='P0'); order(a, 'Preparing', TODAY + timedelta(days=5), code='P1'); prep()
        self.assertNotIn('inactive_60', events(a))

    # ---- 8-10 leads
    def test_10_new_enquiry_followup_and_owner_attention(self):
        a = mk('Qadir'); lead(a, 'New', iso(TODAY - timedelta(days=1))); prep()
        self.assertEqual(events(a), ['enquiry_awaiting_response', 'enquiry_followup_1'])
        att = [x for x in rows(a) if x['event_type'] == 'enquiry_awaiting_response'][0]; self.assertEqual((att['status'], att['consent_class']), ('Due', 'owner')); self.assertTrue(att['attention_reason'])
    def test_11_followup_sequence_1_3_7_days_and_stops(self):
        a = mk('Rani'); lead(a, 'Interested', iso(TODAY - timedelta(days=1)), offer='Party Package'); prep()
        def mark(n, d):
            with server.connect() as c: c.execute("UPDATE fu_messages SET status=?,resolved_at=? WHERE customer_id=? AND event_type=?", (S_SENT, iso(d) + 'T10:00:00', a, f'enquiry_followup_{n}'))
        self.assertEqual([x['event_type'] for x in rows(a) if 'followup' in x['event_type']], ['enquiry_followup_1']); mark(1, TODAY)
        prep(at(TODAY + timedelta(days=1))); self.assertNotIn('enquiry_followup_2', events(a))
        prep(at(TODAY + timedelta(days=2))); self.assertIn('enquiry_followup_2', events(a)); mark(2, TODAY + timedelta(days=2))
        prep(at(TODAY + timedelta(days=5))); self.assertNotIn('enquiry_followup_3', events(a))
        prep(at(TODAY + timedelta(days=7))); self.assertIn('enquiry_followup_3', events(a)); self.assertEqual(rows(a, event_type='enquiry_followup_3')[0]['template_key'], 'lead_final')
        prep(at(TODAY + timedelta(days=20))); self.assertEqual(len([x for x in events(a) if 'followup' in x]), 3)
    def test_12_lead_conversion_stops_further_followups(self):
        a = mk('Sana'); l = lead(a, 'New', iso(TODAY - timedelta(days=1))); prep(); self.assertEqual(rows(a, event_type='enquiry_followup_1')[0]['status'], 'Ready')
        with server.connect() as c: c.execute("UPDATE leads SET status='Converted' WHERE id=?", (l,))
        prep(); self.assertEqual(rows(a, event_type='enquiry_followup_1')[0]['status'], 'Cancelled'); prep(at(TODAY + timedelta(days=9))); self.assertEqual(len([x for x in events(a) if 'followup' in x]), 1)
        b = mk('Tara'); lead(b, 'New', iso(TODAY - timedelta(days=2)), offer='x'); prep(); order(b, 'Confirmed', TODAY + timedelta(days=9), created=iso(TODAY) + 'T11:00:00'); prep()
        self.assertEqual(rows(b, event_type='enquiry_followup_1')[0]['status'], 'Cancelled')
        c_ = mk('Uma'); lead(c_, 'Not interested', iso(TODAY - timedelta(days=3))); prep(); self.assertEqual(rows(c_), [])
    def test_13_corporate_enquiry_followup_awaiting_response(self):
        ph = newphone(); a = mk('Corp Contact', phone=ph)
        with server.connect() as c: c.execute("INSERT INTO corporate_leads(company,contact,phone,quantity,status,created_at,is_demo) VALUES('Acme','Corp Contact',?,25,'New',?,0)", (ph, iso(TODAY - timedelta(days=2)) + 'T09:00:00'))
        prep(); self.assertEqual(events(a), ['enquiry_awaiting_response', 'enquiry_followup_1'])
        with server.connect() as c: c.execute("UPDATE corporate_leads SET status='Converted' WHERE phone=?", (ph,))
        prep(); self.assertEqual(rows(a, event_type='enquiry_followup_1')[0]['status'], 'Cancelled')
    def test_14_giveaway_participant_needs_separate_marketing_opt_in(self):
        st, _ = self.req('/api/giveaway/register', 'POST', {'name': 'Gw NoMkt', 'phone': '9876500101', 'service_consent': True, 'marketing_consent': False, 'source': 'instagram_reel'}, auth=False); self.assertIn(st, (200, 201))
        st, _ = self.req('/api/giveaway/register', 'POST', {'name': 'Gw Mkt', 'phone': '9876500102', 'service_consent': True, 'marketing_consent': True, 'source': 'instagram_ad'}, auth=False); self.assertIn(st, (200, 201))
        with server.connect() as c:
            c.execute("UPDATE leads SET created_at=? WHERE giveaway_entry_id IS NOT NULL", (iso(TODAY - timedelta(days=2)) + 'T09:00:00',))
            no, yes = [c.execute('SELECT id,marketing_consent FROM customers WHERE phone LIKE ?', ('%' + p,)).fetchone() for p in ('9876500101', '9876500102')]
        self.assertEqual(no['marketing_consent'], 0); self.assertEqual(yes['marketing_consent'], 1)
        prep(); self.assertEqual(rows(no['id']), []); self.assertEqual(events(yes['id']), ['giveaway_followup_1']); self.assertEqual(rows(yes['id'])[0]['consent_class'], 'marketing')

    # ---- 11-13 orders, reviews, rewards
    def test_15_order_collection_ready_and_not_collected_reminders(self):
        a = mk('Vik'); order(a, 'Confirmed', TODAY + timedelta(days=1), code='V1')
        b = mk('Wen'); order(b, 'Ready for delivery', TODAY + timedelta(days=2), code='W1')
        c_ = mk('Xan'); order(c_, 'Ready for delivery', TODAY - timedelta(days=2), code='X1')
        d = mk('Yog'); order(d, 'Confirmed', TODAY + timedelta(days=1), address='12 Main Rd', code='Y1')
        e = mk('Zed'); order(e, 'Cancelled', TODAY + timedelta(days=1), code='Z1'); f = mk('Ann'); order(f, 'Delivered', TODAY, code='A1')
        prep(); self.assertEqual(events(a), ['collection_upcoming']); self.assertEqual(events(b), ['order_ready']); self.assertEqual(events(c_), ['order_not_collected'])
        self.assertEqual(events(d), ['delivery_upcoming']); self.assertEqual(events(e), []); self.assertNotIn('collection_upcoming', events(f))
        self.assertIn(iso(TODAY + timedelta(days=1)), rows(a)[0]['body']); prep(); prep(); self.assertEqual(len(rows(a)), 1)
    def test_16_cancelled_or_collected_orders_cancel_pending_reminders(self):
        a = mk('Bea'); o = order(a, 'Confirmed', TODAY + timedelta(days=1), code='B1'); prep(); self.assertEqual(rows(a)[0]['status'], 'Ready')
        with server.connect() as c: c.execute("UPDATE orders SET status='Cancelled' WHERE id=?", (o,))
        prep(); self.assertEqual(rows(a)[0]['status'], 'Cancelled')
        b = mk('Cy'); o = order(b, 'Ready for delivery', TODAY, code='C1'); prep()
        with server.connect() as c: c.execute("UPDATE orders SET status='Delivered' WHERE id=?", (o,))
        prep(); self.assertTrue(all(x['status'] == 'Cancelled' for x in rows(b) if x['category'] == 'orders'))
    def test_17_review_request_stops_after_review_and_reminder_logic(self):
        a = mk('Dia'); order(a, 'Delivered', TODAY - timedelta(days=1), code='D1'); prep(); self.assertEqual(events(a), ['review_request'])
        with server.connect() as c: c.execute('INSERT INTO reviews(customer_id,rating,review,status,created_at,is_demo) VALUES(?,5,?,?,?,0)', (a, 'Lovely', 'Received', iso(TODAY) + 'T12:00:00'))
        prep(); self.assertEqual(rows(a)[0]['status'], 'Cancelled'); self.assertIn('Review received', rows(a)[0]['status_reason'])
        b = mk('Eli'); order(b, 'Delivered', TODAY - timedelta(days=5), code='E1'); d0 = TODAY - timedelta(days=5); prep(at(d0))
        with server.connect() as c: c.execute("UPDATE fu_messages SET status=?,resolved_at=? WHERE customer_id=?", (S_SENT, iso(d0) + 'T10:00:00', b))
        prep(); self.assertEqual(events(b), ['review_reminder', 'review_request'])
        e = mk('Fay'); order(e, 'Delivered', TODAY - timedelta(days=5), code='F1'); prep(at(d0))   # never confirmed sent -> no reminder
        prep(); self.assertEqual(events(e), ['review_request'])
    def test_18_negative_review_creates_owner_attention_not_promotion(self):
        a = mk('Gus', marketing=1)
        with server.connect() as c: c.execute('INSERT INTO reviews(customer_id,rating,review,status,created_at,is_demo) VALUES(?,1,?,?,?,0)', (a, 'Bad', 'Received', iso(TODAY) + 'T08:00:00'))
        prep(); r = rows(a); self.assertEqual([(x['event_type'], x['consent_class'], x['body']) for x in r], [('negative_review', 'owner', '')]); self.assertTrue(r[0]['attention_reason'])
    def test_19_reward_earned_expiring_and_coupon_exclusion(self):
        a = mk('Hema'); b = mk('Ian'); c_ = mk('Jo'); d = mk('Kim')
        with server.connect() as c:
            for cid, code, val, exp, red, disc in [(a, 'R-A', 'Free cookie box', '', 0, 0), (b, 'R-B', 'Gift wrap', iso(TODAY + timedelta(days=2)), 0, 0), (c_, 'R-C', 'Used', '', 1, 0), (d, 'R-D', '10% coupon', '', 0, 10)]:
                c.execute('INSERT INTO rewards(customer_id,code,reward_type,reward_value,expires_at,redeemed,created_at,is_demo,discount_percent) VALUES(?,?,?,?,?,?,?,0,?)', (cid, code, 'Gift', val, exp, red, iso(TODAY) + 'T08:00:00', disc))
            ref = c.execute('INSERT INTO customers(name,phone,created_at,service_consent_at,is_demo) VALUES(?,?,?,?,0)', ('Referrer', newphone(), server.now(), server.now())).lastrowid
            c.execute("INSERT INTO referrals(referrer_id,referred_name,referred_phone,code,status,reward_eligible,created_at,is_demo) VALUES(?,?,?,?,?,1,?,0)", (ref, 'Friend', newphone(), 'REF-T1', 'Pending', iso(TODAY) + 'T08:00:00'))
            ref2 = c.execute('INSERT INTO customers(name,phone,created_at,service_consent_at,is_demo) VALUES(?,?,?,?,0)', ('Referrer2', newphone(), server.now(), server.now())).lastrowid
            c.execute("INSERT INTO referrals(referrer_id,referred_name,referred_phone,code,status,reward_eligible,created_at,is_demo) VALUES(?,?,?,?,?,0,?,0)", (ref2, 'F2', newphone(), 'REF-T2', 'Pending', iso(TODAY) + 'T08:00:00'))
        prep(); self.assertEqual(events(a), ['reward_earned']); self.assertEqual(events(b), ['reward_expiring']); self.assertEqual(events(c_), []); self.assertEqual(events(d), [])
        self.assertEqual(events(ref), ['referral_reward']); self.assertEqual(events(ref2), []); self.assertIn('Free cookie box', rows(a)[0]['body'])
        with server.connect() as c: c.execute("UPDATE rewards SET redeemed=1 WHERE code='R-A'")
        prep(); self.assertEqual(rows(a)[0]['status'], 'Cancelled')

    # ---- 14-16 consent
    def test_20_marketing_opt_in_enforced_and_opted_out_excluded(self):
        yes = mk('Yes', marketing=1, birthday='1990-' + iso(TODAY)[5:]); no = mk('No', marketing=0, birthday='1990-' + iso(TODAY)[5:])
        out = mk('Out', marketing=1, opted=1, birthday='1990-' + iso(TODAY)[5:]); unk = mk('Unknown', marketing=None, birthday='1990-' + iso(TODAY)[5:])
        prep(); self.assertEqual(events(yes), ['birthday_wish']); self.assertEqual((rows(no), rows(out), rows(unk)), ([], [], []))
    def test_21_withdrawn_consent_cancels_pending_marketing(self):
        a = mk('Wd', marketing=1, birthday='1990-' + iso(TODAY)[5:]); prep(); self.assertEqual(rows(a)[0]['status'], 'Ready')
        with server.connect() as c: c.execute('UPDATE customers SET marketing_consent=0,opted_out=1 WHERE id=?', (a,))
        prep(); self.assertEqual(rows(a)[0]['status'], 'Cancelled'); st, _ = self.req(f'/api/admin/followups/messages/{rows(a)[0]["id"]}/open', 'POST', {}); self.assertEqual(st, 409)
    def test_22_service_message_without_consent_or_with_opt_out_is_flagged_not_prepared(self):
        a = mk('NoSvc', service=False); order(a, 'Confirmed', TODAY + timedelta(days=1), code='NS1')
        b = mk('OptSvc', opted=1); order(b, 'Confirmed', TODAY + timedelta(days=1), code='NS2')
        prep()
        for cid in (a, b):
            r = rows(cid)[0]; self.assertEqual((r['status'], r['consent_class']), ('Due', 'service')); self.assertTrue(r['attention_reason'])
            st, _ = self.req(f'/api/admin/followups/messages/{r["id"]}/open', 'POST', {}); self.assertEqual(st, 409)
        st, res = self.req('/api/admin/followups/consent', 'POST', {'customer_id': a, 'service_consent': True, 'reason': 'Customer confirmed on phone'}); self.assertEqual(st, 200)
        prep(); self.assertEqual(rows(a)[0]['status'], 'Ready'); self.assertEqual(rows(a)[0]['attention_reason'], '')
    def test_23_consent_correction_requires_reason_and_writes_audit(self):
        a = mk('Cc', marketing=0)
        self.assertEqual(self.req('/api/admin/followups/consent', 'POST', {'customer_id': a, 'marketing_consent': True})[0], 400)
        st, r = self.req('/api/admin/followups/consent', 'POST', {'customer_id': a, 'marketing_consent': True, 'reason': 'Replied YES on WhatsApp'}); self.assertEqual(st, 200)
        self.assertTrue(r['marketing_consent']); self.assertEqual(r['audit'][0]['field_name'], 'marketing_consent'); self.assertEqual(r['audit'][0]['old_value'], '0'); self.assertTrue(r['consent_at'])
        b = mk('Opted', marketing=0, opted=1)
        self.assertEqual(self.req('/api/admin/followups/consent', 'POST', {'customer_id': b, 'marketing_consent': True, 'reason': 'Says they re-subscribed'})[0], 400)
        st, r = self.req('/api/admin/followups/consent', 'POST', {'customer_id': b, 'marketing_consent': True, 'clear_opt_out': True, 'reason': 'Says they re-subscribed'}); self.assertEqual(st, 200); self.assertFalse(r['opted_out'])
        st, r = self.req(f'/api/admin/followups/consent?customer_id={a}'); self.assertEqual(st, 200); self.assertEqual(len(r['audit']), 1)
    def test_24_existing_consent_never_silently_changed_by_scheduler(self):
        a = mk('Keep', marketing=1, birthday='1990-' + iso(TODAY)[5:]); b = mk('Keep2', marketing=0)
        for _ in range(3): prep()
        self.assertEqual((q1('SELECT marketing_consent,opted_out FROM customers WHERE id=?', a)[:]), (1, 0)); self.assertEqual(q1('SELECT marketing_consent FROM customers WHERE id=?', b)[0], 0)
        self.assertEqual(q1('SELECT COUNT(*) FROM fu_consent_audit WHERE customer_id IN (?,?)', a, b)[0], 0)

    # ---- 17/18 duplicates, multi-segment protection
    def test_25_repeated_scheduler_runs_are_idempotent(self):
        a = mk('Idem', marketing=1, birthday='1990-' + iso(TODAY + timedelta(days=7))[5:]); order(a, 'Delivered', TODAY - timedelta(days=1), code='ID1'); lead(a, 'New', iso(TODAY - timedelta(days=2)))
        prep(); first = len(rows(a))
        for _ in range(6): prep(); prep(force=True)
        self.assertEqual(len(rows(a)), first)
    def test_26_multiple_segments_send_at_most_one_promotional_message_per_day(self):
        a = mk('Multi', marketing=1, birthday='1990-' + iso(TODAY + timedelta(days=7))[5:]); order(a, 'Delivered', TODAY - timedelta(days=61), code='MU1'); prep()
        r = rows(a); self.assertEqual(len(r), 1); self.assertEqual(r[0]['event_type'], 'birthday_reminder')   # higher priority wins; inactivity is deferred, not sent
        with server.connect() as c: c.execute("UPDATE fu_messages SET status=?,resolved_at=? WHERE customer_id=?", (S_SENT, iso(TODAY) + 'T10:00:00', a))
        prep(at(TODAY + timedelta(days=1))); self.assertEqual(len(rows(a)), 1)   # frequency gap: balanced = 7 days between promotions
    def test_27_order_service_messages_take_priority_over_marketing(self):
        a = mk('Prio', marketing=1, birthday='1990-' + iso(TODAY)[5:]); order(a, 'Ready for delivery', TODAY + timedelta(days=3), code='PR1'); prep()
        self.assertEqual(sorted(events(a)), ['birthday_wish', 'order_ready'])
        with server.connect() as c: first = c.execute("SELECT event_type FROM fu_messages WHERE customer_id=? ORDER BY priority,id", (a,)).fetchone()[0]
        self.assertEqual(first, 'order_ready')
        b = mk('Svc2', marketing=1, birthday='1990-' + iso(TODAY + timedelta(days=7))[5:]); l = lead(b, 'New', iso(TODAY - timedelta(days=1))); prep()
        self.assertIn('enquiry_followup_1', events(b)); self.assertNotIn('birthday_reminder', events(b))   # service lead message wins the day
    def test_28_daily_promotional_limit(self):
        d = date(2027, 3, 1); setting(promo_limit=2)
        ids = [mk(f'Lim{i}', marketing=1, birthday='1990-03-01') for i in range(5)]; prep(at(d))
        with server.connect() as c: n = c.execute("SELECT COUNT(*) FROM fu_messages WHERE consent_class='marketing' AND scheduled_for=? AND status!='Cancelled'", (iso(d),)).fetchone()[0]
        self.assertEqual(n, 2); prep(at(d), force=True); prep(at(d))
        with server.connect() as c: self.assertEqual(c.execute("SELECT COUNT(*) FROM fu_messages WHERE consent_class='marketing' AND scheduled_for=? AND status!='Cancelled'", (iso(d),)).fetchone()[0], 2)
        setting(promo_limit=0); d2 = date(2027, 3, 2); mk('Lim0', marketing=1, birthday='1990-03-02'); prep(at(d2))
        with server.connect() as c: self.assertEqual(c.execute("SELECT COUNT(*) FROM fu_messages WHERE consent_class='marketing' AND scheduled_for=?", (iso(d2),)).fetchone()[0], 0)

    # ---- 20 templates / personalisation / links
    def test_29_personalisation_and_missing_data_handling(self):
        self.assertEqual(followups.render('Hi {customer_name}! {reward_name} at {business_name} {collection_date}', {'customer_name': '', 'business_name': 'Merry Crate'}), 'Hi there! your reward at Merry Crate the agreed date')
        self.assertEqual(followups.render('X {nonsense} Y', {}), 'X Y'); self.assertNotIn('{', followups.render(followups.TEMPLATES['order_ready'], {}))
        a = mk('', marketing=1, birthday='1990-' + iso(TODAY)[5:], name_fix=None) if False else mk('   ', marketing=1, birthday='1990-' + iso(TODAY)[5:]); prep(); self.assertTrue(rows(a)[0]['body'].startswith('Happy Birthday, there'))
        b = mk('Raj Kumar', marketing=1, birthday='1990-' + iso(TODAY)[5:]); prep(); self.assertIn('Raj', rows(b)[0]['body']); self.assertNotIn('Kumar', rows(b)[0]['body'])
        c_ = mk('Evil\nName', marketing=1, birthday='1990-' + iso(TODAY)[5:]); prep(); self.assertNotIn('\n', rows(c_)[0]['body'])
    def test_30_owner_template_edits_validated_and_applied(self):
        self.assertEqual(self.req('/api/admin/followups/settings', 'POST', {'templates': {'birthday_wish': 'Hi {bogus}'}})[0], 400)
        self.assertEqual(self.req('/api/admin/followups/settings', 'POST', {'templates': {'nope': 'x'}})[0], 400)
        st, r = self.req('/api/admin/followups/settings', 'POST', {'templates': {'birthday_wish': 'Cheers {customer_name}, from {business_name}!'}}); self.assertEqual(st, 200)
        a = mk('Tmpl', marketing=1, birthday='1990-' + iso(TODAY)[5:]); prep(); self.assertTrue(rows(a)[0]['body'].startswith('Cheers Tmpl')); self.req('/api/admin/followups/settings', 'POST', {'templates': {'birthday_wish': ''}})
        self.assertFalse([t for t in self.req('/api/admin/followups/settings')[1]['templates'] if t['key'] == 'birthday_wish'][0]['edited'])
    def test_31_whatsapp_link_generation(self):
        l = followups.wa_link('98765 43210', 'Hi & hello "there"!\nLine 2'); self.assertTrue(l.startswith('https://wa.me/919876543210?text=')); self.assertNotIn(' ', l); self.assertNotIn('\n', l); self.assertIn('%26', l)
        self.assertEqual(followups.wa_link('abc', 'x'), ''); self.assertEqual(followups.wa_link('+91 98765-43210', 'x').split('?')[0], 'https://wa.me/919876543210')

    # ---- 22-26 queue workflow
    def _queue_fixture(self, n=3):
        with server.connect() as c:   # move everything from earlier tests into the past so this test sees a clean queue
            c.execute("UPDATE fu_messages SET status=CASE WHEN status IN ('Ready','Opened in WhatsApp','Due') THEN 'Cancelled' ELSE status END,scheduled_for='2000-01-01',resolved_at=CASE WHEN resolved_at!='' THEN '2000-01-01T00:00:00' ELSE '2000-01-01T00:00:00' END")
        ids = [mk(f'Q{i}', marketing=1, birthday='1990-' + iso(TODAY)[5:]) for i in range(n)]; prep()
        with server.connect() as c:   # drop deferred rows of other customers that became eligible after the reset
            c.execute(f"UPDATE fu_messages SET status='Cancelled',status_reason='test isolation' WHERE status IN ('Ready','Due','Opened in WhatsApp') AND customer_id NOT IN ({','.join('?'*len(ids))})", ids)
        return ids
    def test_32_queue_is_sequential_and_opened_is_not_sent(self):
        ids = self._queue_fixture(3); clock = NOW
        st, s = self.req('/api/admin/followups/queue/start', 'POST', {}, clock=clock); self.assertEqual(st, 200); self.assertEqual(s['queue']['status'], 'running'); self.assertEqual(s['progress'], {'done': 0, 'total': 3})
        cur = s['current']; self.assertTrue(cur['wa_link'].startswith('https://wa.me/'))
        st, o = self.req(f'/api/admin/followups/messages/{cur["id"]}/open', 'POST', {}, clock=clock); self.assertEqual(st, 200); self.assertEqual(o['status'], 'Opened in WhatsApp'); self.assertIn('Press Send', o['note'])
        self.assertEqual(q1('SELECT status,resolved_at FROM fu_messages WHERE id=?', cur['id'])[:], ('Opened in WhatsApp', ''))     # opened != sent
        self.assertEqual(q1("SELECT COUNT(*) FROM crm_interactions WHERE request_key=?", f'fu:{cur["id"]}:sent')[0], 0)
        st, n = self.req('/api/admin/followups/queue/next', 'POST', {}, clock=clock); self.assertEqual(n['current']['id'], cur['id'])   # still the same: must be resolved first
        st, r = self.req(f'/api/admin/followups/messages/{cur["id"]}/resolve', 'POST', {'outcome': 'sent'}, clock=clock); self.assertEqual(st, 200); self.assertEqual(r['status'], S_SENT)
        self.assertEqual(r['progress'], {'done': 1, 'total': 3}); self.assertNotEqual(r['current']['id'], cur['id'])
        row = q1('SELECT status,resolved_at,status_reason FROM fu_messages WHERE id=?', cur['id']); self.assertEqual(row['status'], S_SENT); self.assertTrue(row['resolved_at'])
        self.assertEqual(q1("SELECT outcome FROM crm_interactions WHERE request_key=?", f'fu:{cur["id"]}:sent')['outcome'], 'Owner confirmed the message was sent in WhatsApp')
        self.assertEqual(q1('SELECT COUNT(*) FROM crm_interactions WHERE customer_id=? AND interaction_type=?', cur['customer_id'], 'WhatsApp')[0], 1)
    def test_33_skip_failure_retry_and_pause_resume(self):
        ids = self._queue_fixture(3); clock = NOW
        st, s = self.req('/api/admin/followups/queue/start', 'POST', {}, clock=clock); a = s['current']['id']
        st, r = self.req(f'/api/admin/followups/messages/{a}/resolve', 'POST', {'outcome': 'skipped', 'reason': 'Customer asked to wait'}, clock=clock); self.assertEqual(r['status'], 'Skipped'); self.assertEqual(r['status_reason'], 'Customer asked to wait')
        b = r['current']['id']; st, r = self.req(f'/api/admin/followups/messages/{b}/resolve', 'POST', {'outcome': 'failed'}, clock=clock); self.assertEqual(r['status'], 'Failed'); self.assertTrue(r['status_reason'])
        self.assertEqual(r['progress'], {'done': 2, 'total': 3}); st, p = self.req('/api/admin/followups/queue/pause', 'POST', {}, clock=clock); self.assertEqual(p['queue']['status'], 'paused')
        st, p = self.req('/api/admin/followups/queue/resume', 'POST', {}, clock=clock); self.assertEqual(p['queue']['status'], 'running')
        st, rt = self.req(f'/api/admin/followups/messages/{b}/retry', 'POST', {}, clock=clock); self.assertEqual(rt['status'], 'Ready')
        self.assertEqual(self.req(f'/api/admin/followups/messages/{a}/resolve', 'POST', {'outcome': 'sent'}, clock=clock)[0], 409)      # already closed
        self.assertEqual(self.req(f'/api/admin/followups/messages/{b}/resolve', 'POST', {'outcome': 'bogus'}, clock=clock)[0], 400)
        st, h = self.req('/api/admin/followups/history?status=Skipped'); self.assertTrue(any(m['id'] == a for m in h['messages']))
    def test_34_queue_progress_survives_restart(self):
        ids = self._queue_fixture(2); clock = NOW; self.req('/api/admin/followups/queue/start', 'POST', {}, clock=clock)
        st, s = self.req('/api/admin/followups/queue/next', 'POST', {}, clock=clock); rid = s['current']['id']; self.req(f'/api/admin/followups/messages/{rid}/open', 'POST', {}, clock=clock)
        self.req('/api/admin/followups/queue/pause', 'POST', {}, clock=clock)
        server.init_db(); server.init_db(); prep(); prep()      # simulated restart: schema init + scheduler re-run
        st, s = self.req('/api/admin/followups/queue', clock=clock); self.assertEqual(s['queue']['status'], 'paused'); self.assertEqual(s['current']['id'], rid); self.assertEqual(s['current']['status'], 'Opened in WhatsApp')
        self.assertEqual(q1("SELECT COUNT(*) FROM fu_messages WHERE customer_id IN (?,?)", *ids)[0], 2)
    def test_35_quiet_hours_and_business_timezone(self):
        self._queue_fixture(1); late = at(TODAY, 22, 30); early = at(TODAY, 6, 15)
        st, e = self.req('/api/admin/followups/queue/start', 'POST', {}, clock=late); self.assertEqual(st, 409); self.assertIn('Quiet hours', e['error'])
        self.assertEqual(self.req('/api/admin/followups/queue/start', 'POST', {}, clock=early)[0], 409)
        st, t = self.req('/api/admin/followups/today', clock=late); self.assertTrue(t['quiet_hours']); self.assertEqual(self.req('/api/admin/followups/queue/start', 'POST', {}, clock=at(TODAY, 10))[0], 200)
        with server.connect() as c:
            self.assertEqual(followups.tzinfo(c).utcoffset(datetime(2026, 12, 1)).total_seconds(), 19800); followups.settings_save(c, {'timezone': 'UTC'}); self.assertEqual(followups.tzinfo(c).utcoffset(datetime(2026, 12, 1)).total_seconds(), 0)
        self.assertEqual(self.req('/api/admin/followups/settings', 'POST', {'timezone': 'Mars/Olympus'})[0], 400); setting(timezone='Asia/Kolkata')
        a = mk('Prep', marketing=1, birthday='1990-' + iso(date(2027, 5, 5))[5:]); self.assertEqual(prep(at(date(2027, 5, 5), 7, 0))['created'], 0); self.assertEqual(rows(a), [])   # before preparation time
        prep(at(date(2027, 5, 5), 8, 30)); self.assertEqual(events(a), ['birthday_wish'])
        setting(quiet_start='00:00', quiet_end='00:00')
        with server.connect() as c: self.assertFalse(followups.in_quiet(c, at(TODAY, 23)))
        setting(quiet_start='21:00', quiet_end='09:00')

    # ---- 27-28 screens
    def test_36_today_screen_data_groups_counts_and_default_screen(self):
        self._queue_fixture(2); a = mk('Att'); lead(a, 'New', iso(TODAY - timedelta(days=3))); prep()
        st, t = self.req('/api/admin/followups/today', clock=NOW); self.assertEqual(st, 200)
        self.assertEqual(list(t['categories'].values()), ['Birthday & Anniversary', 'Customer Follow-ups', 'Orders & Collection', 'Reviews & Rewards', 'Special Offers'])
        self.assertGreaterEqual(t['counts']['ready'], 3); self.assertGreaterEqual(t['counts']['attention'], 1); self.assertEqual(t['counts']['completed'], 0); self.assertIn('Free WhatsApp', t['mode_note'])
        row = t['groups']['occasions'][0]; self.assertTrue({'recipient_name', 'phone', 'reason', 'preview', 'status', 'wa_link'} <= set(row))
    def test_37_upcoming_screen_data(self):
        a = mk('UpB', marketing=1, birthday='1990-' + iso(TODAY + timedelta(days=4))[5:]); b = mk('UpA', anniversary='2010-' + iso(TODAY + timedelta(days=9))[5:])
        c_ = mk('UpC'); order(c_, 'Confirmed', TODAY + timedelta(days=3), code='UP1'); d = mk('UpD'); lead(d, 'New', iso(TODAY - timedelta(days=1)))
        st, u = self.req('/api/admin/followups/upcoming', clock=NOW); self.assertEqual(st, 200)
        self.assertIn(iso(TODAY + timedelta(days=4)), [x['date'] for x in u['birthdays']]); self.assertIn(iso(TODAY + timedelta(days=9)), [x['date'] for x in u['anniversaries']])
        self.assertIn(iso(TODAY + timedelta(days=2)), [x['date'] for x in u['collections']]); self.assertTrue(all(x['count'] == len(x['customers']) for x in u['collections']))
        self.assertTrue(any(f['name'] == 'Christmas' and f['date'] == '2026-12-25' for f in u['festivals']))
    def test_38_history_screen_filters_and_no_delivery_claims(self):
        self._queue_fixture(2); clock = NOW; st, s = self.req('/api/admin/followups/queue/start', 'POST', {}, clock=clock)
        self.req(f'/api/admin/followups/messages/{s["current"]["id"]}/resolve', 'POST', {'outcome': 'sent'}, clock=clock)
        st, h = self.req('/api/admin/followups/history?status=' + urllib.request.quote(S_SENT)); self.assertEqual(st, 200); self.assertTrue(h['messages']); self.assertTrue(all(m['status'] == S_SENT for m in h['messages']))
        self.assertNotIn('delivered', json.dumps(h['messages']).lower().replace('delivery', '')); self.assertIn('not tracked', h['note'])
        self.assertEqual(self.req('/api/admin/followups/history?status=Bogus')[0], 400); self.assertEqual(self.req('/api/admin/followups/history?from=zzz')[0], 400)
        st, h = self.req('/api/admin/followups/history?from=1999-01-01&to=1999-01-02'); self.assertEqual(h['messages'], [])
        st, h = self.req('/api/admin/followups/history'); self.assertTrue(all(m['status'] in followups.FINAL for m in h['messages']))

    # ---- festivals
    def test_39_festival_calendar_custom_festival_and_owner_approval(self):
        with server.connect() as c: f26 = {f['key']: f['date'] for f in followups.festivals_for(c, 2026)}
        self.assertEqual((f26['mothers-day'], f26['fathers-day'], f26['friendship-day']), (date(2026, 5, 10), date(2026, 6, 21), date(2026, 8, 2))); self.assertEqual(set(f26) >= {'new-year', 'valentines-day', 'diwali', 'christmas'}, True)
        a = mk('FestYes', marketing=1); order(a, 'Delivered', TODAY - timedelta(days=3), code='FE1'); b = mk('FestNo', marketing=0); order(b, 'Delivered', TODAY - timedelta(days=3), code='FE2')
        before = q1("SELECT COUNT(*) FROM fu_messages WHERE category='offers'")[0]; prep(); self.assertEqual(q1("SELECT COUNT(*) FROM fu_messages WHERE category='offers'")[0], before)    # nothing automatic
        st, pr = self.req('/api/admin/followups/festivals/prepare', 'POST', {'key': 'christmas', 'year': 2026, 'offer_name': 'festive hampers'}, clock=NOW); self.assertEqual(st, 200); self.assertIn('FestYes'.split()[0][:4], ' '.join(pr['audience_preview'])); self.assertNotIn('FestNo', pr['audience_preview'])
        self.assertEqual(self.req('/api/admin/followups/festivals/approve', 'POST', {'key': 'christmas', 'year': 2026}, clock=NOW)[0], 400)     # approval flag required
        st, ap = self.req('/api/admin/followups/festivals/approve', 'POST', {'key': 'christmas', 'year': 2026, 'approve': True, 'offer_name': 'festive hampers'}, clock=NOW); self.assertEqual(st, 200); self.assertGreaterEqual(ap['scheduled'], 1)
        r = rows(a, category='offers'); self.assertEqual(len(r), 1); self.assertIn('Christmas', r[0]['body']); self.assertIn('festive hampers', r[0]['body']); self.assertEqual(rows(b, category='offers'), [])
        self.req('/api/admin/followups/festivals/approve', 'POST', {'key': 'christmas', 'year': 2026, 'approve': True}, clock=NOW); self.assertEqual(len(rows(a, category='offers')), 1)
        self.assertEqual(self.req('/api/admin/followups/festivals', 'POST', {'name': 'Founders Day', 'date': '09-15'})[0], 200); self.req('/api/admin/followups/festivals', 'POST', {'name': 'Founders Day', 'date': '09-15'})
        self.assertEqual(q1("SELECT COUNT(*) FROM fu_festivals WHERE name='Founders Day'")[0], 1); self.assertEqual(self.req('/api/admin/followups/festivals', 'POST', {'name': 'Bad', 'date': 'zzz'})[0], 400)
    def test_40_festival_audience_paced_by_daily_limit(self):
        setting(promo_limit=2); ids = [mk(f'Pace{i}', marketing=1) for i in range(5)]
        for i in ids: order(i, 'Delivered', TODAY - timedelta(days=3), code=f'PC{i}')
        with server.connect() as c: c.execute("UPDATE fu_messages SET status='Cancelled' WHERE category='offers'")
        st, ap = self.req('/api/admin/followups/festivals/approve', 'POST', {'key': 'christmas', 'year': 2026, 'approve': True, 'offer_name': 'x'}, clock=NOW)
        with server.connect() as c: per = [r[0] for r in c.execute("SELECT COUNT(*) FROM fu_messages WHERE category='offers' AND status!='Cancelled' AND dedupe_key LIKE 'fest:christmas:2026:%' GROUP BY scheduled_for")]
        self.assertTrue(per and max(per) <= 2); self.assertTrue(any(r['status'] == 'Due' and r['scheduled_for'] > iso(TODAY) for i in ids for r in rows(i, category='offers')) or len(ids) <= 2)

    # ---- settings / pause / disable / invalid data / stale
    def test_41_settings_validation_pause_category_and_disable(self):
        for bad in ({'prep_time': '25:99'}, {'promo_limit': -1}, {'promo_limit': 'many'}, {'frequency': 'wild'}, {'paused_categories': ['nope']}, {'quiet_start': '9pm'}): self.assertEqual(self.req('/api/admin/followups/settings', 'POST', bad)[0], 400, bad)
        a = mk('Paused'); order(a, 'Confirmed', TODAY + timedelta(days=1), code='PA1'); self.assertEqual(self.req('/api/admin/followups/settings', 'POST', {'paused_categories': ['orders']})[0], 200); prep(); self.assertEqual(rows(a), [])
        setting(paused_categories=[]); prep(); self.assertEqual(events(a), ['collection_upcoming'])
        setting(enabled=False); b = mk('Dis', marketing=1, birthday='1990-' + iso(TODAY)[5:]); self.assertEqual(prep(), {'enabled': False, 'created': 0}); self.assertEqual(rows(b), [])
        self.assertEqual(self.req('/api/admin/followups/queue/start', 'POST', {}, clock=NOW)[0], 409); setting(enabled=True); prep(); self.assertEqual(events(b), ['birthday_wish'])
    def test_42_minimal_frequency_profile_is_quieter(self):
        a = mk('Min', marketing=1, birthday='1990-' + iso(TODAY + timedelta(days=7))[5:]); b = mk('Min2', marketing=1); order(b, 'Delivered', TODAY - timedelta(days=16), code='MN1'); c_ = mk('Min3', marketing=1); order(c_, 'Delivered', TODAY - timedelta(days=31), code='MN2')
        setting(frequency='minimal'); prep(); self.assertEqual((rows(a), rows(b)), ([], [])); self.assertEqual(events(c_), ['repeat_30']); setting(frequency='balanced')
    def test_43_demo_rows_invalid_data_and_missing_phone_are_safe(self):
        a = mk('Demo', marketing=1, demo=1, birthday='1990-' + iso(TODAY)[5:]); b = mk('BadPhone', marketing=1, phone='12', birthday='1990-' + iso(TODAY)[5:]); c_ = mk('BadSvc', phone='abc'); order(c_, 'Confirmed', TODAY + timedelta(days=1), code='BP1')
        d = mk('BadDates', marketing=1, birthday='2026-13-45', anniversary='31-02', occasion_date='0000-00-00'); order(d, 'Delivered', 'garbage' and TODAY - timedelta(days=1), code='BD1')
        with server.connect() as c: c.execute("UPDATE orders SET delivery_date='garbage',updated_at='',created_at='garbage' WHERE order_code='BD1'")
        prep(); self.assertEqual((rows(a), rows(b)), ([], [])); r = rows(c_)[0]; self.assertEqual(r['status'], 'Due'); self.assertIn('No valid WhatsApp number', r['attention_reason'])
        self.assertEqual([x for x in events(d) if x != 'review_request'], [])
    def test_44_stale_messages_expire_and_rows_are_never_scheduled_in_the_past(self):
        a = mk('Stale', marketing=1, birthday='1990-' + iso(TODAY)[5:]); b = mk('Stale2'); order(b, 'Confirmed', TODAY + timedelta(days=1), code='ST1'); prep()
        self.assertTrue(all(r['scheduled_for'] == iso(TODAY) for r in rows(a) + rows(b)))
        prep(at(TODAY + timedelta(days=1))); self.assertEqual(rows(a)[0]['status'], 'Cancelled'); self.assertIn('Expired', rows(a)[0]['status_reason']); self.assertEqual(rows(b)[0]['status'], 'Ready')
        prep(at(TODAY + timedelta(days=5)))
        self.assertEqual(rows(b)[0]['status'], 'Cancelled'); self.assertTrue(all(r['scheduled_for'] >= iso(TODAY) for r in rows(a) + rows(b)))
    def test_45_edit_message_before_sending(self):
        a = mk('Edit', marketing=1, birthday='1990-' + iso(TODAY)[5:]); prep(); rid = rows(a)[0]['id']
        st, r = self.req(f'/api/admin/followups/messages/{rid}/edit', 'POST', {'body': 'Custom text for Edit'}); self.assertEqual(r['body'], 'Custom text for Edit'); self.assertIn('Custom%20text', r['wa_link'])
        self.assertEqual(self.req(f'/api/admin/followups/messages/{rid}/edit', 'POST', {'body': ''})[0], 400)

    # ---- security
    def test_46_all_management_endpoints_require_owner_authentication(self):
        for path in ('/api/admin/followups', '/api/admin/followups/today', '/api/admin/followups/upcoming', '/api/admin/followups/history', '/api/admin/followups/settings', '/api/admin/followups/queue', '/api/admin/followups/consent?customer_id=1', '/api/admin/followups/festivals'):
            self.assertEqual(self.req(path, auth=False)[0], 401, path)
        for path in ('/api/admin/followups/refresh', '/api/admin/followups/settings', '/api/admin/followups/queue/start', '/api/admin/followups/queue/next', '/api/admin/followups/queue/pause', '/api/admin/followups/queue/resume',
                     '/api/admin/followups/messages/1/open', '/api/admin/followups/messages/1/resolve', '/api/admin/followups/messages/1/edit', '/api/admin/followups/messages/1/retry', '/api/admin/followups/consent',
                     '/api/admin/followups/festivals', '/api/admin/followups/festivals/prepare', '/api/admin/followups/festivals/approve'):
            self.assertEqual(self.req(path, 'POST', {}, auth=False)[0], 401, path)
        self.assertEqual(self.req('/api/admin/followups/nothing')[0], 404); self.assertEqual(self.req('/api/admin/followups/messages/999999/open', 'POST', {})[0], 404)
    def test_47_public_endpoints_do_not_expose_followup_data_or_phones(self):
        a = mk('Pub', marketing=1, birthday='1990-' + iso(TODAY)[5:], phone='+919123456789'); prep()
        for path in ('/api/giveaway/current', '/api/store', '/api/health'):
            st, body = self.req(path, auth=False); txt = json.dumps(body); self.assertNotIn('9123456789', txt); self.assertNotIn('fu_messages', txt)
    def test_48_no_unofficial_whatsapp_automation_in_code(self):
        src = (ROOT / 'followups.py').read_text(); self.assertIsNone(re.search(r'selenium|pywhatkit|pyautogui|webbrowser|requests\.|urlopen|subprocess|playwright|web\.whatsapp', src, re.I))
        self.assertNotIn("'Sent'", src.replace(S_SENT, ''))

    # ---- backup / restore
    def test_49_backup_and_restore_include_followup_data_and_remap_relationships(self):
        a = mk('Bk', marketing=1, birthday='1990-' + iso(TODAY)[5:], phone='+919555000001'); order(a, 'Delivered', TODAY - timedelta(days=1), code='BK1'); prep()
        with server.connect() as c: c.execute('INSERT OR IGNORE INTO fu_consent_audit(customer_id,field_name,old_value,new_value,reason,created_at) VALUES(?,?,?,?,?,?)', (a, 'marketing_consent', '0', '1', 'test', '2026-12-01T10:00:00'))
        st, raw = self.req('/api/admin/export-all'); self.assertEqual(st, 200); data = raw if isinstance(raw, dict) else json.loads(raw)
        for t in ('fu_messages', 'fu_consent_audit', 'fu_festivals'): self.assertIn(t, data['data'])
        mine = [r for r in data['data']['fu_messages'] if r['customer_id'] == a]; self.assertTrue(mine)
        self.assertIn('fu_enabled', data['settings']); n_src = q1('SELECT COUNT(*) FROM fu_messages')[0]
        db2 = TEMP / 'restore_target.db'; shutil.copy2(ROOT / 'merry_crate.db', db2); orig = server.DB; server.DB = db2
        try:
            server.init_db()
            with server.connect() as c:
                for i in range(7): c.execute("INSERT INTO customers(name,phone,created_at,is_demo) VALUES(?,?,?,0)", (f'Shift{i}', f'+9188000000{i}', server.now()))
            st, _ = self.req('/api/admin/restore', 'POST', data)
            self.assertEqual(st, 401)  # target DB has no session: add one
            with server.connect() as c:
                aid = c.execute("INSERT INTO admins(username,password_hash,created_at) VALUES('r2',?,?)", (server.pw_hash('StrongTestPassword123'), server.now())).lastrowid
                c.execute('INSERT INTO sessions VALUES(?,?,?,?)', (hashlib.sha256(self.token.encode()).hexdigest(), aid, '2099-01-01T00:00:00', server.now()))
            st, _ = self.req('/api/admin/restore', 'POST', data); self.assertEqual(st, 200)
            with server.connect() as c:
                restored = c.execute("SELECT m.*,c.phone cphone FROM fu_messages m JOIN customers c ON c.id=m.customer_id WHERE m.dedupe_key LIKE 'occ:919555000001%' OR m.dedupe_key LIKE 'order:BK1%'").fetchall()
                self.assertTrue(restored); self.assertTrue(all(r['cphone'] == '+919555000001' and r['phone'] == '+919555000001' for r in restored))
                self.assertGreaterEqual(c.execute('SELECT COUNT(*) FROM fu_messages').fetchone()[0], len(mine)); total = c.execute('SELECT COUNT(*) FROM fu_messages').fetchone()[0]
                self.assertEqual(c.execute('SELECT COUNT(*) FROM fu_consent_audit WHERE reason=?', ('test',)).fetchone()[0], 1)
            self.req('/api/admin/restore', 'POST', data)      # restoring twice must not duplicate
            with server.connect() as c:
                self.assertEqual(c.execute('SELECT COUNT(*) FROM fu_messages').fetchone()[0], total); self.assertEqual(c.execute('SELECT COUNT(*) FROM fu_consent_audit WHERE reason=?', ('test',)).fetchone()[0], 1)
                followups.prepare(c, NOW); self.assertEqual(c.execute('SELECT COUNT(*) FROM fu_messages').fetchone()[0], total)    # no duplicates regenerated after restore
        finally: server.DB = orig

    # ---- regression / technical
    def test_50_additive_migration_preserves_existing_data_and_is_repeatable(self):
        server.init_db(); server.init_db()
        with server.connect() as c:
            tables = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            self.assertTrue({'fu_messages', 'fu_consent_audit', 'fu_festivals', 'giveaway_campaigns', 'crm_followups'} <= tables)
            self.assertEqual(c.execute('SELECT COUNT(*) FROM giveaway_campaigns').fetchone()[0], self.before['giveaway_campaigns'])
            self.assertEqual(c.execute('SELECT COUNT(*) FROM settings WHERE key=?', ('fu_prep_time',)).fetchone()[0], 1)
            self.assertIsNone(c.execute("SELECT 1 FROM sqlite_master WHERE name LIKE 'fu_%' AND type='table' AND name NOT IN ('fu_messages','fu_consent_audit','fu_festivals')").fetchone())
    def test_51_existing_owner_endpoints_still_work_alongside_followups(self):
        for path in ('/api/admin/dashboard', '/api/admin/customers', '/api/admin/leads', '/api/admin/orders', '/api/admin/giveaways', '/api/admin/crm/segments'):
            self.assertEqual(self.req(path)[0], 200, path)
        self.assertEqual(self.req('/api/store', auth=False)[0], 200); self.assertEqual(self.req('/giveaway', auth=False)[0], 200)
    def test_52_python_and_javascript_syntax(self):
        for f in ('server.py', 'followups.py', 'crm.py', 'messaging.py', 'test_v15_2_followups.py', 'test_v15_crm.py'): py_compile.compile(str(ROOT / f), doraise=True)
        html = (ROOT / 'static' / 'owner.html').read_text(encoding='utf-8'); scripts = re.findall(r'<script(?![^>]*src)[^>]*>(.*?)</script>', html, re.S); self.assertTrue(scripts)
        js = TEMP / 'owner_check.js'; js.write_text('\n'.join(scripts), encoding='utf-8')
        try: res = subprocess.run(['node', '--check', str(js)], capture_output=True, text=True, timeout=60)
        except FileNotFoundError: self.skipTest('node not installed')
        self.assertEqual(res.returncode, 0, res.stderr)
        for needle in ('Smart Follow-ups', "SEND TODAY'S MESSAGES", 'renderFollowups'): self.assertIn(needle, html)

if __name__ == '__main__':
    unittest.main(verbosity=2)

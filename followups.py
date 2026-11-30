"""Merry Crate v15.2 - Smart Follow-ups & daily customer engagement.

Additive module. Reuses: settings table (configuration + templates), customers/orders/leads/corporate_leads/
reviews/rewards/referrals (read-only), crm_interactions (owner-confirmed sends are logged there) and
messaging.norm (phone normalisation). Adds one queue table (fu_messages), one consent-audit table and one
custom-festival table. FREE WhatsApp workflow only: a wa.me link opens a DRAFT; nothing is ever sent
automatically and nothing is marked Sent unless the owner confirms it.
"""
import json, logging, re, threading, time, traceback
from datetime import datetime, date, timedelta, timezone
from urllib.parse import quote
import messaging

try:
    from zoneinfo import ZoneInfo
except Exception:  # pragma: no cover
    ZoneInfo = None

CATEGORIES = {'occasions': 'Birthday & Anniversary', 'followups': 'Customer Follow-ups', 'orders': 'Orders & Collection',
              'reviews_rewards': 'Reviews & Rewards', 'offers': 'Special Offers'}
S_SENT = 'Sent — owner confirmed'
ACTIVE = ('Due', 'Ready', 'Opened in WhatsApp')
FINAL = (S_SENT, 'Skipped', 'Failed', 'Cancelled')
OPEN_LEAD = ('New', 'Contacted', 'Follow-up required', 'Interested')
LIVE_ORDER = ('Confirmed', 'Paid', 'Preparing', 'Ready for delivery')
P_ORDER, P_OWNER, P_LEAD, P_REVIEW, P_CARE, P_WISH, P_REMIND, P_BUY, P_FEST = 10, 5, 20, 30, 35, 45, 50, 60, 70
log = logging.getLogger('merry_crate')
_LOCK = threading.RLock()   # FU-02: one preparation run at a time inside this process
CLOCK = None  # tests may set a callable(tzinfo)->aware datetime

class Conflict(Exception):
    """Action is not allowed right now (quiet hours, consent withdrawn, wrong state)."""

# ---------------------------------------------------------------- templates
PLACEHOLDERS = ('customer_name', 'business_name', 'order_date', 'collection_date', 'product_name', 'reward_name',
                'offer_name', 'occasion_name', 'festival_name')
FALLBACK = {'customer_name': 'there', 'business_name': 'us', 'order_date': 'your last order', 'collection_date': 'the agreed date',
            'product_name': 'your order', 'reward_name': 'your reward', 'offer_name': 'our latest offers',
            'occasion_name': 'your special occasion', 'festival_name': 'the festive season'}
TEMPLATES = {
    'birthday_reminder': 'Hi {customer_name}! Your birthday is coming up. We\'d love to help you celebrate with something special. Let us know if you\'d like to pre-book!',
    'birthday_wish': 'Happy Birthday, {customer_name}! 🎂 Wishing you a wonderful day from all of us at {business_name}.',
    'anniversary_reminder': 'Hi {customer_name}! Your anniversary is coming up. We\'d love to help you celebrate with a thoughtful gift. Let us know if you\'d like to pre-book!',
    'anniversary_wish': 'Happy Anniversary, {customer_name}! 💐 Wishing you both a lovely day from {business_name}.',
    'occasion_reminder': 'Hi {customer_name}! {occasion_name} is coming up. We\'d love to help you celebrate. Let us know if you\'d like to pre-book!',
    'occasion_wish': 'Hi {customer_name}! Wishing you a wonderful {occasion_name} from all of us at {business_name}.',
    'first_purchase_thanks_review': 'Hi {customer_name}! Thank you for your first order from {business_name}. We\'d really appreciate your feedback about your experience.',
    'order_thanks_review': 'Hi {customer_name}! Thank you for ordering from {business_name}. We\'d really appreciate your feedback about your experience.',
    'review_reminder': 'Hi {customer_name}! A gentle reminder: we\'d love to hear how you enjoyed your order from {business_name}. Your feedback helps us a lot.',
    'post_purchase_7d': 'Hi {customer_name}! Hope you\'re enjoying your order from {business_name}. Please let us know if you need anything.',
    'repeat_15': 'Hi {customer_name}! Hope you enjoyed your last order from {business_name}. We\'d love to help with your next celebration!',
    'repeat_30': 'Hi {customer_name}! Hope you enjoyed your last order from {business_name}. We\'d love to help with your next celebration!',
    'inactive_60': 'Hi {customer_name}! It\'s been a while since your last order. We\'d love to welcome you back!',
    'inactive_90': 'Hi {customer_name}! It\'s been a while since your last order. We\'d love to welcome you back to {business_name}!',
    'lead_1': 'Hi {customer_name}! Thanks for your enquiry with {business_name}. Please let us know if you have any questions about {product_name}.',
    'lead_2': 'Hi {customer_name}! Just following up on your enquiry about {product_name}. We\'re happy to help with any details.',
    'lead_final': 'Hi {customer_name}! This is a final follow-up on your enquiry with {business_name}. Reply any time if you\'d like to go ahead.',
    'quote_followup': 'Hi {customer_name}! Following up on the quotation we shared for {product_name}. Please let us know if you\'d like any changes.',
    'giveaway_followup': 'Hi {customer_name}! Thanks for joining the {business_name} giveaway. Take a look at {offer_name} when you have a moment.',
    'collection_upcoming': 'Hi {customer_name}! A reminder that your order is due for collection on {collection_date}. Please contact us if you need any assistance.',
    'delivery_upcoming': 'Hi {customer_name}! Your order from {business_name} is scheduled for delivery on {collection_date}. Please contact us if you need any assistance.',
    'order_ready': 'Hi {customer_name}! Your order is ready for collection on {collection_date}. Please contact us if you need any assistance.',
    'order_ready_delivery': 'Hi {customer_name}! Your order is packed and ready. Delivery is planned for {collection_date}.',
    'order_not_collected': 'Hi {customer_name}! Your order was ready for collection on {collection_date}. Please let us know when you can collect it.',
    'reward_earned': 'Hi {customer_name}! You\'ve earned a reward from {business_name}: {reward_name}. Message us to redeem it.',
    'reward_expiring': 'Hi {customer_name}! Your reward {reward_name} from {business_name} is expiring soon. Message us to use it in time.',
    'referral_reward': 'Hi {customer_name}! Thank you for referring a friend to {business_name}. You\'re eligible for a referral reward — message us to claim it.',
    'festival': 'Hi {customer_name}! {festival_name} is coming up. {business_name} has {offer_name} ready for you. Reply to pre-book!',
}
TEMPLATE_LABELS = {k: k.replace('_', ' ').capitalize() for k in TEMPLATES}

DEFAULTS = {'fu_enabled': '1', 'fu_prep_time': '08:00', 'fu_promo_limit': '15', 'fu_quiet_start': '21:00', 'fu_quiet_end': '09:00',
            'fu_timezone': 'Asia/Kolkata', 'fu_frequency': 'balanced', 'fu_paused_categories': '[]', 'fu_templates': '{}',
            'fu_last_run': '', 'fu_queue_state': '{"status":"idle"}',
            'fu_last_success': '', 'fu_last_error': '', 'fu_last_error_at': '', 'fu_heartbeat': ''}
PROFILES = {
    'balanced': {'gap': 7, 'buy': (15, 30, 60, 90), 'leads': ((1, 1), (3, 2), (7, 3)), 'reminders': True, 'd7': True, 'review2': True},
    'minimal': {'gap': 21, 'buy': (30, 90), 'leads': ((1, 1), (7, 3)), 'reminders': False, 'd7': False, 'review2': False},
}

def ts(dt): return dt.replace(tzinfo=None).isoformat(timespec='seconds')
def S(c, k):
    r = c.execute('SELECT value FROM settings WHERE key=?', (k,)).fetchone()
    return r[0] if r and r[0] != '' else DEFAULTS.get(k, '')
def set_setting(c, k, v): c.execute('INSERT OR REPLACE INTO settings(key,value) VALUES(?,?)', (k, str(v)))

def tzinfo(c):
    """Business timezone (setting fu_timezone, default Asia/Kolkata). Same zone messaging.now() / server.now() use."""
    tz = messaging.tz_for(S(c, 'fu_timezone') or messaging.DEFAULT_TZ) or messaging.tz_for(messaging.DEFAULT_TZ)
    messaging.set_tz(S(c, 'fu_timezone') or messaging.DEFAULT_TZ)
    return tz
def current(c):
    tz = tzinfo(c)
    return CLOCK(tz) if CLOCK else datetime.now(tz)
def hm(v, default='00:00'):
    m = re.fullmatch(r'([01]?\d|2[0-3]):([0-5]\d)', str(v or '')) or re.fullmatch(r'([01]?\d|2[0-3]):([0-5]\d)', default)
    return int(m.group(1)), int(m.group(2))
def in_quiet(c, now):
    s, e = hm(S(c, 'fu_quiet_start'), '21:00'), hm(S(c, 'fu_quiet_end'), '09:00')
    cur = (now.hour, now.minute)
    if s == e: return False
    return (cur >= s or cur < e) if s > e else (s <= cur < e)

def config(c):
    try: paused = [x for x in json.loads(S(c, 'fu_paused_categories')) if x in CATEGORIES]
    except Exception: paused = []
    freq = S(c, 'fu_frequency')
    try: limit = max(0, int(S(c, 'fu_promo_limit')))
    except Exception: limit = 15
    return {'enabled': S(c, 'fu_enabled') != '0', 'paused': paused, 'freq': freq if freq in PROFILES else 'balanced',
            'limit': limit, 'brand': S(c, 'brand_name') or 'our shop'}
def templates(c):
    out = dict(TEMPLATES)
    try:
        for k, v in json.loads(S(c, 'fu_templates')).items():
            if k in TEMPLATES and isinstance(v, str) and v.strip(): out[k] = v
    except Exception: pass
    return out

def render(tpl, vars):
    def r(m):
        k = m.group(1)
        if k not in PLACEHOLDERS: return ''
        v = re.sub(r'[\x00-\x1f]+', ' ', str(vars.get(k) or '')).strip()[:80]
        return v or FALLBACK[k]
    return re.sub(r'[ \t]{2,}', ' ', re.sub(r'\{(\w+)\}', r, tpl)).strip()
def wa_link(phone, body):
    n = messaging.norm(phone)
    return f'https://wa.me/{n}?text={quote(body or "")}' if n else ''

# ---------------------------------------------------------------- schema
def init_followups(c):
    c.executescript('''
    CREATE TABLE IF NOT EXISTS fu_messages(
      id INTEGER PRIMARY KEY AUTOINCREMENT, dedupe_key TEXT NOT NULL UNIQUE, ckey TEXT DEFAULT '',
      customer_id INTEGER, lead_id INTEGER, corporate_lead_id INTEGER, order_id INTEGER,
      category TEXT NOT NULL, event_type TEXT NOT NULL, trigger_ref TEXT DEFAULT '', reason TEXT DEFAULT '',
      priority INTEGER NOT NULL DEFAULT 50, consent_class TEXT NOT NULL DEFAULT 'service',
      recipient_name TEXT DEFAULT '', phone TEXT DEFAULT '', body TEXT DEFAULT '', template_key TEXT DEFAULT '',
      scheduled_for TEXT NOT NULL, scheduled_at TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'Ready',
      status_reason TEXT DEFAULT '', attention_reason TEXT DEFAULT '', opened_at TEXT DEFAULT '', resolved_at TEXT DEFAULT '',
      created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
      FOREIGN KEY(customer_id) REFERENCES customers(id) ON DELETE SET NULL);
    CREATE INDEX IF NOT EXISTS idx_fu_messages_status_date ON fu_messages(status,scheduled_for);
    CREATE INDEX IF NOT EXISTS idx_fu_messages_customer ON fu_messages(customer_id,scheduled_for);
    CREATE TABLE IF NOT EXISTS fu_consent_audit(
      id INTEGER PRIMARY KEY AUTOINCREMENT, customer_id INTEGER, field_name TEXT NOT NULL, old_value TEXT DEFAULT '',
      new_value TEXT DEFAULT '', source TEXT DEFAULT 'Owner correction', reason TEXT DEFAULT '', actor_id INTEGER,
      created_at TEXT NOT NULL, UNIQUE(customer_id,field_name,new_value,created_at),
      FOREIGN KEY(customer_id) REFERENCES customers(id) ON DELETE SET NULL);
    CREATE TABLE IF NOT EXISTS followup_scheduler_log(
      id INTEGER PRIMARY KEY AUTOINCREMENT, ran_at TEXT NOT NULL, source TEXT DEFAULT '', ok INTEGER NOT NULL DEFAULT 0,
      error TEXT DEFAULT '', detail TEXT DEFAULT '');
    CREATE TABLE IF NOT EXISTS fu_festivals(
      id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, month INTEGER NOT NULL, day INTEGER NOT NULL, year INTEGER,
      created_at TEXT NOT NULL, UNIQUE(name,month,day,year));
    ''')
    if 'opted_out' not in {r[1] for r in c.execute('PRAGMA table_info(customers)')}:
        c.execute('ALTER TABLE customers ADD COLUMN opted_out INTEGER DEFAULT 0')
    if 'discount_percent' not in {r[1] for r in c.execute('PRAGMA table_info(rewards)')}:  # normally added by messaging.init; same definition
        c.execute('ALTER TABLE rewards ADD COLUMN discount_percent REAL DEFAULT 0')
    for k, v in DEFAULTS.items(): c.execute('INSERT OR IGNORE INTO settings(key,value) VALUES(?,?)', (k, v))

# ---------------------------------------------------------------- date helpers
def pdate(v):
    try: return date.fromisoformat(str(v or '').strip()[:10])
    except ValueError: return None
def md(v):
    s = str(v or '').strip()
    d = pdate(s) if len(s) >= 10 else None
    if d: return d.month, d.day, d.year
    m = re.fullmatch(r'(?:--)?(\d{2})-(\d{2})', s)
    if m:
        try: date(2024, int(m.group(1)), int(m.group(2))); return int(m.group(1)), int(m.group(2)), None
        except ValueError: return None
    return None
def occ_date(m, d, y):
    try: return date(y, m, d)
    except ValueError: return date(y, 2, 28)
def completed_date(o, today):
    d = pdate(o['delivery_date'])
    if d and d <= today: return d
    return pdate(o['updated_at']) or pdate(o['created_at']) or today
def slug(s): return re.sub(r'[^a-z0-9]+', '-', str(s or '').lower()).strip('-')[:40] or 'occasion'
def first_name(n): return (str(n or '').strip().split() or [''])[0]

def nth_weekday(y, month, weekday, n):
    d = date(y, month, 1)
    d += timedelta(days=(weekday - d.weekday()) % 7)
    return d + timedelta(weeks=n - 1)
DIWALI = {2026: (11, 8), 2027: (10, 29), 2028: (10, 17), 2029: (11, 5), 2030: (10, 26)}  # approximate; owner should verify
def festivals_for(c, year):
    out = [{'key': 'new-year', 'name': 'New Year', 'date': date(year, 1, 1)}, {'key': 'valentines-day', 'name': "Valentine's Day", 'date': date(year, 2, 14)},
           {'key': 'mothers-day', 'name': "Mother's Day", 'date': nth_weekday(year, 5, 6, 2)}, {'key': 'fathers-day', 'name': "Father's Day", 'date': nth_weekday(year, 6, 6, 3)},
           {'key': 'friendship-day', 'name': 'Friendship Day', 'date': nth_weekday(year, 8, 6, 1)}, {'key': 'christmas', 'name': 'Christmas', 'date': date(year, 12, 25)}]
    if year in DIWALI: out.append({'key': 'diwali', 'name': 'Diwali', 'date': date(year, *DIWALI[year]), 'approximate': True})
    for r in c.execute('SELECT * FROM fu_festivals WHERE year IS NULL OR year=?', (year,)):
        try: out.append({'key': f'custom-{r["id"]}', 'name': r['name'], 'date': occ_date(r['month'], r['day'], year), 'custom': True})
        except ValueError: pass
    return sorted(out, key=lambda x: x['date'])

# ---------------------------------------------------------------- consent gate
def _g(cu, k):
    try: return cu[k] if k in cu.keys() else None
    except Exception: return None
def promo_optin(cu):
    """FU-03: valid promotional WhatsApp opt-in = explicit marketing_consent=1 WITH a recorded consent timestamp, and not opted out.
    Unknown (NULL / blank), opted-out and service-only customers are never promotional recipients."""
    try: mc = int(_g(cu, 'marketing_consent') or 0)
    except (TypeError, ValueError): mc = 0
    return mc == 1 and not _g(cu, 'opted_out') and bool(str(_g(cu, 'consent_at') or '').strip())
def marketing_ok(cu):
    return promo_optin(cu) and bool(messaging.norm(_g(cu, 'phone')))
# Transactional/service vs promotional classes are fixed per event type, never inferred from consent flags.
EVENT_CLASS = {'review_request': 'service', 'review_reminder': 'service', 'post_purchase_7d': 'service', 'collection_upcoming': 'service',
               'delivery_upcoming': 'service', 'order_ready': 'service', 'order_not_collected': 'service', 'reward_earned': 'service',
               'reward_expiring': 'service', 'referral_reward': 'service', 'festival': 'marketing'}
def gate(cu, klass):
    """Returns (ok, attention). attention '__skip' means silently excluded (never contact)."""
    if klass == 'owner': return True, ''
    if klass == 'marketing':
        if not promo_optin(cu): return False, '__skip'          # unknown / opted-out / no opt-in timestamp
        if not messaging.norm(_g(cu, 'phone')): return False, '__skip'   # never generated; visible in the owner attention list instead
        return True, ''
    if not messaging.norm(_g(cu, 'phone')): return False, 'No valid WhatsApp number on file'
    if _g(cu, 'opted_out'): return False, 'Customer has opted out — contact only if essential'
    if not (_g(cu, 'service_consent_at') or ''): return False, 'Service-message consent not recorded — owner review needed'
    return True, ''

# ---------------------------------------------------------------- candidate generation
def build_candidates(c, today, cf):
    prof, brand, out = PROFILES[cf['freq']], cf['brand'], []
    custs = {r['id']: r for r in c.execute('SELECT * FROM customers WHERE COALESCE(is_demo,0)=0')}
    ex = {r['dedupe_key']: r for r in c.execute('SELECT dedupe_key,status,scheduled_for,resolved_at FROM fu_messages')}
    orders_by, reviews_by = {}, {}
    for o in c.execute("SELECT * FROM orders WHERE COALESCE(is_demo,0)=0 AND customer_id IS NOT NULL"): orders_by.setdefault(o['customer_id'], []).append(o)
    for r in c.execute("SELECT * FROM reviews WHERE COALESCE(is_demo,0)=0 AND customer_id IS NOT NULL"): reviews_by.setdefault(r['customer_id'], []).append(r)
    def ck(cu): return messaging.norm(cu['phone']) or f"c{cu['id']}"
    def add(cu, key, cat, event, prio, klass, tpl, vars, reason, **kw):
        v = {'customer_name': first_name(cu['name']), 'business_name': brand}; v.update(vars)
        out.append(dict(cu=cu, key=key, category=cat, event=event, priority=prio, klass=klass, template=tpl, vars=v, reason=reason, ckey=ck(cu), **kw))
    # A. birthdays, anniversaries, other occasions (always marketing class; never invented)
    for cu in custs.values():
        items = [('birthday', cu['birthday'], True, ''), ('anniversary', cu['anniversary'], True, '')]
        if cu['occasion_date']: items.append(('occasion', cu['occasion_date'], False, cu['occasion'] or 'Your special occasion'))
        for kind, raw, recurring, label in items:
            p = md(raw)
            if not p: continue
            m, d, y = p
            if kind == 'occasion' and y is None: recurring = True
            if recurring:
                dt = occ_date(m, d, today.year)
                if dt < today: dt = occ_date(m, d, today.year + 1)
            else: dt = occ_date(m, d, y)
            du = (dt - today).days
            if du < 0 or du > 7: continue
            nm = label if kind == 'occasion' else kind
            tk = 'occasion' if kind == 'occasion' else kind
            tag = slug(label) if kind == 'occasion' else kind
            if du == 0:
                add(cu, f'occ:{ck(cu)}:{tag}:{dt.isoformat()}:wish', 'occasions', f'{kind}_wish', P_WISH, 'marketing', f'{tk}_wish',
                    {'occasion_name': nm}, f'{kind.capitalize()} is today', time_critical=True)
            elif du >= 5 and prof['reminders']:
                add(cu, f'occ:{ck(cu)}:{tag}:{dt.isoformat()}:remind', 'occasions', f'{kind}_reminder', P_REMIND, 'marketing', f'{tk}_reminder',
                    {'occasion_name': nm}, f'{kind.capitalize()} in {du} days ({dt.isoformat()})')
    # B. purchases: care messages, repeat reminders, reactivation
    for cid, ords in orders_by.items():
        cu = custs.get(cid)
        if not cu: continue
        done = [(completed_date(o, today), o) for o in ords if o['status'] == 'Delivered']
        if not done: continue
        done.sort(key=lambda x: (x[0], x[1]['id']))
        n = len(done)
        revs = reviews_by.get(cid, [])
        for cd, o in done:
            code = o['order_code'] or f"id{o['id']}"; age = (today - cd).days
            has_review = any((pdate(r['created_at']) or date.min) >= cd for r in revs)
            if has_review: continue
            first = n == 1
            tpl = 'first_purchase_thanks_review' if first else 'order_thanks_review'
            base = dict(order_id=o['id'], trigger_ref=cd.isoformat())
            if 0 <= age <= 4:
                add(cu, f'order:{code}:review', 'reviews_rewards', 'review_request', P_REVIEW, 'service', tpl, {'product_name': o['offer'], 'order_date': cd.isoformat()},
                    ('First purchase' if first else 'Order') + f' completed {age} day(s) ago — thank-you and review request', **base)
            rq = ex.get(f'order:{code}:review')
            if prof['review2'] and rq and rq['status'] == S_SENT:
                sd = pdate(rq['resolved_at']) or today
                if 4 <= (today - sd).days <= 8:
                    add(cu, f'order:{code}:review2', 'reviews_rewards', 'review_reminder', P_REVIEW, 'service', 'review_reminder', {'product_name': o['offer']},
                        'Review requested earlier and none received — gentle reminder', **base)
            if prof['d7'] and first and 7 <= age <= 10:
                add(cu, f'order:{code}:d7', 'followups', 'post_purchase_7d', P_CARE, 'service', 'post_purchase_7d', {'product_name': o['offer']},
                    f'First purchase completed {age} days ago — 7-day check-in', **base)
        L, lo = done[-1]
        live = any(o['status'] in LIVE_ORDER or o['status'] == 'New' for o in ords)
        days = (today - L).days
        if not live:
            for m in sorted(prof['buy'], reverse=True):
                if m <= days <= m + 3:
                    if m == 15 and not (n >= 2 or cu['vip']): break
                    ev = f'repeat_{m}' if m < 60 else f'inactive_{m}'
                    add(cu, f'buy:{ck(cu)}:{L.isoformat()}:{m}', 'followups', ev, P_BUY, 'marketing', ev, {'order_date': L.isoformat()},
                        f'Last order {days} days ago' + (' — repeat-purchase reminder' if m < 60 else ' — reactivation'), trigger_ref=L.isoformat())
                    break
    # C. leads and corporate enquiries (sequence by step; stops on conversion / closure / opt-out)
    steps = prof['leads']
    def lead_step(cu, kind_key, anchor, ident, klass, status_lower, extra, label, allow_attention):
        age = (today - anchor).days
        n = None
        for i in range(1, len(steps) + 1):
            if f'{kind_key}:{i}' not in ex: n = i; break
            if ex[f'{kind_key}:{i}']['status'] in ACTIVE: return
        if n is None: return
        a, g = steps[n - 1]
        if age < a: return
        if n > 1:
            pr = ex[f'{kind_key}:{n-1}']; pd = pdate(pr['resolved_at']) or pdate(pr['scheduled_for']) or today
            if (today - pd).days < g: return
        tpl = 'giveaway_followup' if extra.get('giveaway') else 'quote_followup' if 'quot' in status_lower else ('lead_final' if n == len(steps) else f'lead_{n}')
        v = {'product_name': extra.get('offer') or '', 'offer_name': extra.get('offer') or ''}
        add(cu, f'{kind_key}:{n}', 'followups', f'{"giveaway" if extra.get("giveaway") else "quote" if "quot" in status_lower else "enquiry"}_followup_{n}', P_LEAD, klass, tpl, v,
            f'{label} — follow-up {n} of {len(steps)} ({age} days since enquiry)', **ident)
    for l in c.execute(f"SELECT * FROM leads WHERE COALESCE(is_demo,0)=0 AND customer_id IS NOT NULL AND status IN ({','.join('?'*len(OPEN_LEAD))})", OPEN_LEAD):
        cu = custs.get(l['customer_id'])
        created = pdate(l['created_at'])
        if not cu or not created: continue
        if any((pdate(o['created_at']) or date.min) >= created and o['status'] != 'Cancelled' for o in orders_by.get(cu['id'], [])): continue  # converted by purchase
        gw = l['giveaway_entry_id'] is not None
        kk = f'lead:{ck(cu)}:{l["created_at"][:19]}'
        lab = 'Giveaway participant who opted in to promotions' if gw else ('Interested lead who has not purchased' if l['status'] == 'Interested' else 'New enquiry not yet converted')
        lead_step(cu, kk, created, dict(lead_id=l['id']), 'marketing' if gw else 'service', l['status'].lower(), {'giveaway': gw, 'offer': l['offer']}, lab, True)
        if not gw and l['status'] == 'New' and (today - created).days >= 1:
            add(cu, kk + ':owner', 'followups', 'enquiry_awaiting_response', P_OWNER, 'owner', '', {}, f'Enquiry for {l["offer"] or "an offer"} is still awaiting your response',
                attention=f'Enquiry from {cu["name"]} has had no response for {(today-created).days} day(s)', lead_id=l['id'])
    for l in c.execute(f"SELECT * FROM corporate_leads WHERE COALESCE(is_demo,0)=0 AND converted_order_id IS NULL AND status IN ({','.join('?'*len(OPEN_LEAD))})", OPEN_LEAD):
        created = pdate(l['created_at'])
        key = messaging.norm(l['phone'])
        if not created or not key: continue
        cu = next((x for x in custs.values() if messaging.norm(x['phone']) == key), None)
        if cu is None:
            cu = {'id': None, 'name': l['contact'] or l['company'] or 'there', 'phone': l['phone'], 'opted_out': 0, 'marketing_consent': 0, 'service_consent_at': '', 'vip': 0}
        kk = f'corp:{key}:{l["created_at"][:19]}'
        lead_step(cu, kk, created, dict(corporate_lead_id=l['id']), 'service', (l['status'] or '').lower(), {'offer': f'{l["quantity"] or ""} corporate gift boxes'.strip()}, 'Corporate enquiry not yet converted', True)
        if l['status'] == 'New' and (today - created).days >= 1:
            add(cu, kk + ':owner', 'followups', 'enquiry_awaiting_response', P_OWNER, 'owner', '', {}, f'Corporate enquiry from {l["company"] or l["contact"]} is awaiting your response',
                attention=f'Corporate enquiry from {l["company"] or l["contact"]} has had no response for {(today-created).days} day(s)', corporate_lead_id=l['id'])
    # D. orders / collection
    for cid, ords in orders_by.items():
        cu = custs.get(cid)
        if not cu: continue
        for o in ords:
            code = o['order_code'] or f"id{o['id']}"; dd = pdate(o['delivery_date']); st = o['status']
            if st not in LIVE_ORDER or not dd: continue
            coll = not (o['delivery_address'] or '').strip()
            du = (dd - today).days; base = dict(order_id=o['id'], trigger_ref=dd.isoformat()); v = {'collection_date': dd.isoformat(), 'product_name': o['offer']}
            if du in (0, 1):
                add(cu, f'order:{code}:upcoming', 'orders', 'collection_upcoming' if coll else 'delivery_upcoming', P_ORDER, 'service',
                    'collection_upcoming' if coll else 'delivery_upcoming', v, ('Collection' if coll else 'Delivery') + f' {"today" if du == 0 else "tomorrow"} ({dd.isoformat()})', **base)
            if st == 'Ready for delivery' and du >= 0:
                add(cu, f'order:{code}:ready', 'orders', 'order_ready', P_ORDER, 'service', 'order_ready' if coll else 'order_ready_delivery', v, 'Order is ready' + (' for collection' if coll else ' for delivery'), **base)
            if coll and st == 'Ready for delivery' and -3 <= du <= -1:
                add(cu, f'order:{code}:uncollected', 'orders', 'order_not_collected', P_ORDER, 'service', 'order_not_collected', v, f'Order not collected {-du} day(s) after the expected date', **base)
            if not coll and du < 0 and du >= -3:
                add(cu, f'order:{code}:overdue', 'orders', 'delivery_overdue', P_OWNER, 'owner', '', {}, f'Delivery date passed for order {code}',
                    attention=f'Order {code} for {cu["name"]} is past its delivery date and not marked Delivered', order_id=o['id'])
    # E (negative reviews) -> owner attention only
    for cid, revs in reviews_by.items():
        cu = custs.get(cid)
        for r in revs:
            d = pdate(r['created_at'])
            if cu and d and (r['rating'] or 5) <= 2 and 0 <= (today - d).days <= 14:
                add(cu, f'review:{ck(cu)}:{r["created_at"][:19]}:negative', 'reviews_rewards', 'negative_review', P_OWNER, 'owner', '', {}, f'{r["rating"]}-star review received',
                    attention=f'{cu["name"]} left a {r["rating"]}-star review — please respond personally')
    # F. rewards / referrals (existing data only; Christmas Pass coupons use the existing messaging flow)
    for r in c.execute("SELECT * FROM rewards WHERE COALESCE(is_demo,0)=0 AND customer_id IS NOT NULL AND redeemed=0 AND COALESCE(discount_percent,0)=0"):
        cu = custs.get(r['customer_id'])
        if not cu: continue
        exp, cr = pdate(r['expires_at']), pdate(r['created_at']); name = r['reward_value'] or r['reward_type'] or ''
        if exp and exp < today: continue
        if exp and 0 <= (exp - today).days <= 3:
            add(cu, f'reward:{r["code"]}:expiring', 'reviews_rewards', 'reward_expiring', P_REVIEW, 'service', 'reward_expiring', {'reward_name': name}, f'Reward expires on {exp.isoformat()}', trigger_ref=r['code'])
        elif cr and 0 <= (today - cr).days <= 3:
            add(cu, f'reward:{r["code"]}:earned', 'reviews_rewards', 'reward_earned', P_REVIEW, 'service', 'reward_earned', {'reward_name': name}, 'Reward earned', trigger_ref=r['code'])
    for r in c.execute("SELECT * FROM referrals WHERE COALESCE(is_demo,0)=0 AND reward_eligible=1 AND status NOT IN ('Rejected','Cancelled','Expired')"):
        cu, cr = custs.get(r['referrer_id']), pdate(r['created_at'])
        if cu and cr and 0 <= (today - cr).days <= 30:
            add(cu, f'referral:{r["code"] or r["id"]}:eligible', 'reviews_rewards', 'referral_reward', P_REVIEW, 'service', 'referral_reward', {}, 'Referral is reward-eligible', trigger_ref=str(r['code'] or r['id']))
    return out

# ---------------------------------------------------------------- selection (priority, duplicates, frequency, limits)
def plan(c, today, cf, dry=False):
    day = today.isoformat()
    keys = {r[0] for r in c.execute('SELECT dedupe_key FROM fu_messages')}
    day_rows = c.execute("SELECT ckey,priority,consent_class,attention_reason,status FROM fu_messages WHERE scheduled_for=? AND status!='Cancelled'", (day,)).fetchall()
    busy = {r['ckey'] for r in day_rows if r['priority'] > P_ORDER and r['consent_class'] != 'owner' and not r['attention_reason']}
    promo_today = sum(1 for r in day_rows if r['consent_class'] == 'marketing')
    gap = PROFILES[cf['freq']]['gap']; last_mkt = {}
    for r in c.execute("SELECT ckey,COALESCE(NULLIF(resolved_at,''),opened_at) d FROM fu_messages WHERE consent_class='marketing' AND status IN (?,?)", (S_SENT, 'Opened in WhatsApp')):
        d = pdate(r['d'])
        if d and (r['ckey'] not in last_mkt or d > last_mkt[r['ckey']]): last_mkt[r['ckey']] = d
    buckets = {}
    for k in build_candidates(c, today, cf):
        if k['key'] in keys or k['category'] in cf['paused']: continue
        if k['klass'] == 'owner': k['exempt'] = True
        else:
            ok, attn = gate(k['cu'], k['klass'])
            if attn == '__skip': continue
            if not ok: k['attention'] = attn; k['exempt'] = True
        buckets.setdefault(k['ckey'], []).append(k)
    chosen = []
    for ck_, lst in buckets.items():
        chosen += [k for k in lst if k.get('exempt')]
        rest = sorted([k for k in lst if not k.get('exempt')], key=lambda k: (k['priority'], k['key']))
        chosen += [k for k in rest if k['priority'] <= P_ORDER]
        non_order = [k for k in rest if k['priority'] > P_ORDER]
        if ck_ in busy: continue
        for k in non_order:
            if k['klass'] == 'marketing' and not k.get('time_critical') and ck_ in last_mkt and (today - last_mkt[ck_]).days < gap: continue
            chosen.append(k); break
    mk = sorted([k for k in chosen if k['klass'] == 'marketing' and not k.get('exempt')], key=lambda k: (k['priority'], k['key']))
    allowed = max(0, cf['limit'] - promo_today)
    drop = {id(k) for k in mk[allowed:]}
    return [k for k in chosen if id(k) not in drop]

def insert(c, k, day, stamp, tpls, status=None):
    attn = k.get('attention', '')
    body = '' if k['klass'] == 'owner' else render(tpls[k['template']], k['vars'])
    cu = k['cu']; st = status or ('Ready' if not attn else 'Due')
    cur = c.execute('''INSERT OR IGNORE INTO fu_messages(dedupe_key,ckey,customer_id,lead_id,corporate_lead_id,order_id,category,event_type,trigger_ref,reason,priority,consent_class,
        recipient_name,phone,body,template_key,scheduled_for,scheduled_at,status,attention_reason,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)''',
        (k['key'], k['ckey'], cu['id'], k.get('lead_id'), k.get('corporate_lead_id'), k.get('order_id'), k['category'], k['event'], k.get('trigger_ref', ''), k['reason'], k['priority'],
         k['klass'], cu['name'], cu['phone'], body, k['template'], day, stamp, st, attn, stamp, stamp))
    return cur.rowcount

# ---------------------------------------------------------------- reconcile (suppress outdated messages)
def reconcile(c, now):
    n = 0; today = now.date(); stamp = ts(now)
    def cancel(r, why):
        nonlocal n
        c.execute("UPDATE fu_messages SET status='Cancelled',status_reason=?,resolved_at=?,updated_at=? WHERE id=? AND status IN ('Due','Ready')", (why, stamp, stamp, r['id'])); n += 1
    for r in c.execute("SELECT * FROM fu_messages WHERE status IN ('Due','Ready')").fetchall():
        cu = c.execute('SELECT * FROM customers WHERE id=?', (r['customer_id'],)).fetchone() if r['customer_id'] else None
        sd = pdate(r['scheduled_for']) or today; ev = r['event_type']
        if sd < today and r['consent_class'] != 'owner':
            if 'wish' in ev: cancel(r, 'Expired — not sent on the day'); continue
            if (today - sd).days > 3: cancel(r, 'Expired — not actioned within 3 days'); continue
        if r['consent_class'] == 'marketing' and (cu is None or not promo_optin(cu)): cancel(r, 'Marketing consent missing or withdrawn'); continue
        if r['consent_class'] != 'owner' and not messaging.norm(r['phone']) and r['status'] in ('Due', 'Ready') and (r['status'] == 'Ready' or not r['attention_reason']):
            c.execute("UPDATE fu_messages SET status='Due',attention_reason='Invalid WhatsApp number — correct it before contacting this customer',updated_at=? WHERE id=?", (stamp, r['id'])); continue
        if r['consent_class'] == 'service' and cu is not None and cu['opted_out'] and not r['attention_reason']:
            c.execute("UPDATE fu_messages SET status='Due',attention_reason='Customer has opted out — contact only if essential',updated_at=? WHERE id=?", (stamp, r['id'])); continue
        if r['consent_class'] == 'service' and r['attention_reason'] and r['status'] == 'Due' and cu is not None and gate(cu, 'service')[0]:
            c.execute("UPDATE fu_messages SET attention_reason='',updated_at=? WHERE id=?", (stamp, r['id'])); continue
        if ev.startswith(('repeat_', 'inactive_')) and cu is not None:
            row = c.execute("SELECT status,delivery_date,updated_at,created_at FROM orders WHERE customer_id=? AND COALESCE(is_demo,0)=0 AND status IN ('Delivered','New','Confirmed','Paid','Preparing','Ready for delivery') ORDER BY id DESC", (cu['id'],)).fetchall()
            latest = max([completed_date(o, today) for o in row if o['status'] == 'Delivered'] or [date.min])
            if any(o['status'] != 'Delivered' for o in row) or (pdate(r['trigger_ref']) and latest > pdate(r['trigger_ref'])): cancel(r, 'Customer purchased again or has an order in progress'); continue
        if r['lead_id']:
            l = c.execute('SELECT * FROM leads WHERE id=?', (r['lead_id'],)).fetchone()
            if not l or l['status'] not in OPEN_LEAD: cancel(r, 'Lead converted or closed'); continue
            if cu is not None and c.execute("SELECT 1 FROM orders WHERE customer_id=? AND status!='Cancelled' AND substr(created_at,1,19)>=substr(?,1,19) LIMIT 1", (cu['id'], l['created_at'])).fetchone(): cancel(r, 'Lead converted by purchase'); continue
        if r['corporate_lead_id']:
            l = c.execute('SELECT * FROM corporate_leads WHERE id=?', (r['corporate_lead_id'],)).fetchone()
            if not l or l['status'] not in OPEN_LEAD or l['converted_order_id']: cancel(r, 'Enquiry converted or closed'); continue
        if r['order_id']:
            o = c.execute('SELECT status FROM orders WHERE id=?', (r['order_id'],)).fetchone()
            if not o or o['status'] == 'Cancelled': cancel(r, 'Order cancelled'); continue
            if ev in ('collection_upcoming', 'delivery_upcoming', 'order_ready', 'order_not_collected', 'delivery_overdue') and o['status'] == 'Delivered': cancel(r, 'Order already completed'); continue
            if ev in ('review_request', 'review_reminder') and cu is not None and c.execute('SELECT 1 FROM reviews WHERE customer_id=? AND substr(created_at,1,10)>=? LIMIT 1', (cu['id'], r['trigger_ref'] or '0000')).fetchone(): cancel(r, 'Review received'); continue
        if ev.startswith('reward_'):
            w = c.execute('SELECT redeemed,expires_at FROM rewards WHERE code=?', (r['trigger_ref'],)).fetchone()
            if not w or w['redeemed']: cancel(r, 'Reward redeemed or removed'); continue
    return n

def promote(c, today, stamp=None):
    c.execute("UPDATE fu_messages SET status='Ready',updated_at=? WHERE status='Due' AND attention_reason='' AND consent_class!='owner' AND scheduled_for<=?", (stamp or messaging.now(), today.isoformat()))

# ---------------------------------------------------------------- scheduler
def prepare(c, now=None, force=False):
    cf = config(c)
    now = now or current(c); today = now.date()
    if not cf['enabled']: return {'enabled': False, 'created': 0}
    cancelled = reconcile(c, now); promote(c, today, ts(now))
    created = 0
    if force or (now.hour, now.minute) >= hm(S(c, 'fu_prep_time'), '08:00'):
        tpls, stamp, day = templates(c), ts(now), today.isoformat()
        for k in plan(c, today, cf): created += insert(c, k, day, stamp, tpls)
        set_setting(c, 'fu_last_run', stamp)
    return {'enabled': True, 'created': created, 'cancelled': cancelled, 'date': today.isoformat()}

def _err(e): return f'{type(e).__name__}: {e}'[:300]
def record_failure(c, where, e):
    """FU-02: failures are logged (with traceback) AND persisted so the owner can see them."""
    stamp = ts(messaging.now_dt()); msg = _err(e)
    log.error('Smart Follow-ups %s failed: %s', where, msg, exc_info=(type(e), e, e.__traceback__))
    set_setting(c, 'fu_last_error', msg); set_setting(c, 'fu_last_error_at', stamp)
    c.execute('INSERT INTO followup_scheduler_log(ran_at,source,ok,error,detail) VALUES(?,?,0,?,?)',
              (stamp, where, msg, ''.join(traceback.format_exception(type(e), e, e.__traceback__))[-2000:]))
    c.execute('DELETE FROM followup_scheduler_log WHERE id NOT IN (SELECT id FROM followup_scheduler_log ORDER BY id DESC LIMIT 200)')
class PrepareFailed(Exception):
    pass
def run_prepare(c, now=None, force=False, where='request', raise_errors=False):
    """Serialised, all-or-nothing preparation. A failure rolls back partial work, is logged + persisted, and is never swallowed."""
    with _LOCK:
        c.execute('SAVEPOINT fu_prepare')
        try:
            res = prepare(c, now, force)
            c.execute('RELEASE fu_prepare')
            if res.get('enabled'): set_setting(c, 'fu_last_success', ts(messaging.now_dt())); set_setting(c, 'fu_last_error_at', '')   # recovered: the failure stays in followup_scheduler_log
            return res
        except Exception as e:
            c.execute('ROLLBACK TO fu_prepare'); c.execute('RELEASE fu_prepare')
            record_failure(c, where, e); c.commit()
            if raise_errors: raise PrepareFailed(_err(e)) from e
            return {'enabled': True, 'created': 0, 'cancelled': 0, 'error': _err(e)}
def ensure_prepared(c):
    """Idempotent: safe to call on every start-up, timer tick or owner page load. Never raises; failures are recorded."""
    return run_prepare(c, current(c), where='request')
def health(c, now):
    """Owner-facing scheduler status: failed preparation, or no successful preparation for over an hour."""
    cf = config(c)
    out = {'enabled': cf['enabled'], 'warnings': [], 'last_success': S(c, 'fu_last_success'), 'last_error': S(c, 'fu_last_error'),
           'last_error_at': S(c, 'fu_last_error_at'), 'heartbeat': S(c, 'fu_heartbeat')}
    if not cf['enabled']: out['ok'] = True; return out
    ls, lea, hb, naive = out['last_success'], out['last_error_at'], out['heartbeat'], now.replace(tzinfo=None)
    def age(v):
        try: return (naive - datetime.fromisoformat(v)).total_seconds()
        except Exception: return None
    if lea and (not ls or lea >= ls):
        out['warnings'].append({'code': 'prep_failed', 'message': 'Follow-up preparation failed: ' + (out['last_error'] or 'unknown error') + f' (at {lea}). Messages may be missing until this is fixed.'})
    if not ls: out['warnings'].append({'code': 'never_run', 'message': 'Follow-up preparation has not run yet.'})
    elif (age(ls) or 0) > 3600: out['warnings'].append({'code': 'stale', 'message': f'Follow-up preparation has not run for over an hour (last success {ls}).'})
    if hb and (age(hb) or 0) > 3600: out['warnings'].append({'code': 'scheduler_stopped', 'message': f'The background scheduler has not reported in for over an hour (last heartbeat {hb}).'})
    out['ok'] = not out['warnings']; return out
def scheduler_tick(connect):
    """One background iteration (also used by tests). Errors are logged and persisted, never swallowed."""
    try:
        with connect() as c:
            set_setting(c, 'fu_heartbeat', ts(messaging.now_dt()))
            run_prepare(c, current(c), where='scheduler')
        return True
    except Exception as e:
        log.exception('Smart Follow-ups scheduler tick crashed')
        try:
            with connect() as c: record_failure(c, 'scheduler', e)
        except Exception: log.exception('Could not persist the scheduler failure')
        return False
def start(connect, interval=900):
    """Background preparation loop. Idempotent; runs while the server process is running."""
    def loop():
        while True:
            scheduler_tick(connect)
            time.sleep(interval)
    threading.Thread(target=loop, daemon=True, name='followups-scheduler').start()

# ---------------------------------------------------------------- API helpers
def row_out(r):
    d = {k: r[k] for k in ('id', 'customer_id', 'category', 'event_type', 'reason', 'priority', 'consent_class', 'recipient_name', 'phone', 'body', 'status',
                           'status_reason', 'attention_reason', 'scheduled_for', 'opened_at', 'resolved_at')}
    d['category_label'] = CATEGORIES.get(r['category'], r['category']); d['preview'] = (r['body'] or '')[:110]
    chk = messaging.phone_check(r['phone'])
    d['phone_valid'] = chk['ok']; d['phone_issue'] = '' if chk['ok'] else chk['reason']
    d['wa_link'] = wa_link(r['phone'], r['body']) if (r['body'] and chk['ok'] and not r['attention_reason']) else ''   # FU-04: never a link for invalid numbers
    return d
def today_rows(c, today):
    day = today.isoformat()
    return c.execute("SELECT * FROM fu_messages WHERE (scheduled_for<=? AND status IN ('Due','Ready','Opened in WhatsApp')) OR (status IN (?,?,'Failed') AND substr(resolved_at,1,10)=?) ORDER BY priority,id", (day, S_SENT, 'Skipped', day)).fetchall()
def progress(rows):
    send = [r for r in rows if r['consent_class'] != 'owner' and not r['attention_reason']]
    return {'done': sum(1 for r in send if r['status'] in (S_SENT, 'Skipped', 'Failed')), 'total': len(send)}
def queue_state(c):
    try: st = json.loads(S(c, 'fu_queue_state'))
    except Exception: st = {}
    return st if st.get('status') in ('idle', 'running', 'paused') else {'status': 'idle'}
def get_row(c, rid):
    r = c.execute('SELECT * FROM fu_messages WHERE id=?', (int(rid),)).fetchone()
    if not r: raise LookupError('Message not found.')
    return r
def revalidate(c, r, stamp):
    if r['consent_class'] == 'marketing':
        cu = c.execute('SELECT * FROM customers WHERE id=?', (r['customer_id'],)).fetchone() if r['customer_id'] else None
        if cu is None or not marketing_ok(cu):
            c.execute("UPDATE fu_messages SET status='Cancelled',status_reason='Marketing consent missing or withdrawn',resolved_at=?,updated_at=? WHERE id=?", (stamp, stamp, r['id']))
            raise Conflict('Marketing consent is missing or withdrawn — this message was cancelled.')
def next_row(c, today):
    day = today.isoformat()
    for st in ('Opened in WhatsApp', 'Ready'):
        r = c.execute("SELECT * FROM fu_messages WHERE status=? AND scheduled_for<=? AND consent_class!='owner' AND attention_reason='' ORDER BY priority,id LIMIT 1", (st, day)).fetchone()
        if r: return r
def queue_payload(c, today):
    rows = today_rows(c, today); r = next_row(c, today); st = queue_state(c)
    if not r and st['status'] != 'idle': st = {'status': 'idle'}; set_setting(c, 'fu_queue_state', json.dumps(st))
    return {'queue': st, 'current': row_out(r) if r else None, 'progress': progress(rows), 'finished': r is None}

def log_sent(c, r, now):
    if r['customer_id']:
        c.execute('INSERT OR IGNORE INTO crm_interactions(customer_id,interaction_type,title,details,outcome,owner_id,created_at,request_key) VALUES(?,?,?,?,?,?,?,?)',
                  (r['customer_id'], 'WhatsApp', f'Smart follow-up: {CATEGORIES.get(r["category"], r["category"])}', (r['body'] or '')[:500], 'Owner confirmed the message was sent in WhatsApp', None, ts(now), f'fu:{r["id"]}:sent'))
        c.execute('UPDATE customers SET last_interaction=? WHERE id=?', (ts(now), r['customer_id']))

# ---------------------------------------------------------------- festivals (owner approval required)
def audience(c, today, cf):
    gap = PROFILES[cf['freq']]['gap']; out = []
    last = {r[0]: pdate(r[1]) for r in c.execute("SELECT ckey,MAX(COALESCE(NULLIF(resolved_at,''),opened_at)) FROM fu_messages WHERE consent_class='marketing' AND status IN (?,?) GROUP BY ckey", (S_SENT, 'Opened in WhatsApp'))}
    for cu in c.execute('SELECT * FROM customers WHERE COALESCE(is_demo,0)=0'):
        if not marketing_ok(cu): continue
        has = c.execute("SELECT 1 FROM orders WHERE customer_id=? AND status!='Cancelled' LIMIT 1", (cu['id'],)).fetchone() or c.execute('SELECT 1 FROM leads WHERE customer_id=? LIMIT 1', (cu['id'],)).fetchone() \
            or c.execute('SELECT 1 FROM crm_interactions WHERE customer_id=? LIMIT 1', (cu['id'],)).fetchone()
        ck_ = messaging.norm(cu['phone'])
        if has and not (last.get(ck_) and (today - last[ck_]).days < gap): out.append(cu)
    return out
def find_festival(c, key, year):
    for f in festivals_for(c, year):
        if f['key'] == key: return f
    raise LookupError('Festival not found.')
def festival_prepare(c, d, today, cf):
    f = find_festival(c, str(d.get('key') or ''), int(d.get('year') or today.year)); aud = audience(c, today, cf)
    tpl = templates(c)['festival']; offer = str(d.get('offer_name') or '').strip()[:100]
    sample = render(tpl, {'customer_name': first_name(aud[0]['name']) if aud else '', 'business_name': cf['brand'], 'festival_name': f['name'], 'offer_name': offer}) if aud else ''
    return {'festival': {**f, 'date': f['date'].isoformat()}, 'audience_count': len(aud), 'sample_message': sample, 'audience_preview': [a['name'] for a in aud[:20]],
            'note': 'Nothing is scheduled until you approve. Only customers with promotional WhatsApp consent are included.'}
def festival_approve(c, d, today, cf, now):
    if d.get('approve') is not True: raise ValueError('Owner approval is required.')
    f = find_festival(c, str(d.get('key') or ''), int(d.get('year') or today.year))
    if f['date'] < today: raise ValueError('This festival date has already passed.')
    offer = str(d.get('offer_name') or '').strip()[:100]; tpl = templates(c)['festival']; stamp = ts(now); made = 0; unscheduled = 0
    if 'offers' in cf['paused']: raise Conflict('The Special Offers category is paused in Settings.')
    horizon = (f['date'] - today).days
    per_day = {}; busy = {}
    for r in c.execute("SELECT scheduled_for,ckey,priority,consent_class FROM fu_messages WHERE scheduled_for>=? AND scheduled_for<=? AND status!='Cancelled'", (today.isoformat(), f['date'].isoformat())):
        if r['consent_class'] == 'marketing': per_day[r['scheduled_for']] = per_day.get(r['scheduled_for'], 0) + 1
        if r['priority'] > P_ORDER and r['consent_class'] != 'owner': busy.setdefault(r['scheduled_for'], set()).add(r['ckey'])
    for cu in audience(c, today, cf):
        ck_ = messaging.norm(cu['phone']); key = f'fest:{f["key"]}:{f["date"].year}:{ck_}'
        if c.execute('SELECT 1 FROM fu_messages WHERE dedupe_key=?', (key,)).fetchone(): continue
        placed = False
        for i in range(horizon + 1):
            dd = (today + timedelta(days=i)).isoformat()
            if per_day.get(dd, 0) >= cf['limit'] or ck_ in busy.get(dd, set()): continue
            body = render(tpl, {'customer_name': first_name(cu['name']), 'business_name': cf['brand'], 'festival_name': f['name'], 'offer_name': offer})
            k = dict(cu=cu, key=key, ckey=ck_, category='offers', event='festival', priority=P_FEST, klass='marketing', template='festival', vars={}, reason=f'{f["name"]} campaign (owner approved)', trigger_ref=f['date'].isoformat())
            # insert() renders from template; use the festival body directly
            made += c.execute('''INSERT OR IGNORE INTO fu_messages(dedupe_key,ckey,customer_id,category,event_type,trigger_ref,reason,priority,consent_class,recipient_name,phone,body,template_key,
                scheduled_for,scheduled_at,status,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)''',
                (key, ck_, cu['id'], 'offers', 'festival', f['date'].isoformat(), k['reason'], P_FEST, 'marketing', cu['name'], cu['phone'], body, 'festival', dd, stamp,
                 'Ready' if i == 0 else 'Due', stamp, stamp)).rowcount
            per_day[dd] = per_day.get(dd, 0) + 1; busy.setdefault(dd, set()).add(ck_); placed = True; break
        if not placed: unscheduled += 1
    return {'ok': True, 'scheduled': made, 'not_scheduled_within_limit': unscheduled, 'festival': f['name']}

# ---------------------------------------------------------------- upcoming
def upcoming(c, today, cf):
    occ = {'birthdays': [], 'anniversaries': []}
    for cu in c.execute('SELECT * FROM customers WHERE COALESCE(is_demo,0)=0'):
        for kind, raw, bucket in (('birthday', cu['birthday'], 'birthdays'), ('anniversary', cu['anniversary'], 'anniversaries'), ('occasion', cu['occasion_date'], 'anniversaries')):
            p = md(raw)
            if not p: continue
            m, d, y = p
            dt = occ_date(m, d, today.year)
            if dt < today: dt = occ_date(m, d, today.year + 1)
            if kind == 'occasion' and y is not None: dt = occ_date(m, d, y)
            if 0 <= (dt - today).days <= 14: occ[bucket].append((dt.isoformat(), cu['name'] + (f' ({cu["occasion"]})' if kind == 'occasion' and cu['occasion'] else '')))
    def group(lst):
        g = {}
        for d_, n in lst: g.setdefault(d_, []).append(n)
        return [{'date': d_, 'count': len(v), 'customers': v} for d_, v in sorted(g.items())]
    fol, col = {}, {}
    for i in range(1, 8):
        day = today + timedelta(days=i)
        for k in plan(c, day, cf, dry=True):
            if k['klass'] == 'owner': continue
            tgt = col if k['category'] == 'orders' else fol if k['category'] in ('followups', 'reviews_rewards') else None
            if tgt is not None: tgt.setdefault(day.isoformat(), []).append(k['cu']['name'])
    fest = []; aud_n = len(audience(c, today, cf))
    for yr in (today.year, today.year + 1):
        for f in festivals_for(c, yr):
            if 0 <= (f['date'] - today).days <= 60:
                made = c.execute("SELECT COUNT(*) FROM fu_messages WHERE dedupe_key LIKE ?", (f'fest:{f["key"]}:{f["date"].year}:%',)).fetchone()[0]
                fest.append({'key': f['key'], 'name': f['name'], 'date': f['date'].isoformat(), 'year': f['date'].year, 'approximate': bool(f.get('approximate')), 'audience_count': aud_n, 'approved_messages': made})
    return {'birthdays': group(occ['birthdays']), 'anniversaries': group(occ['anniversaries']),
            'followups': [{'date': d_, 'count': len(v), 'customers': v} for d_, v in sorted(fol.items())],
            'collections': [{'date': d_, 'count': len(v), 'customers': v} for d_, v in sorted(col.items())], 'festivals': fest,
            'note': 'Estimates based on current records; the final list is prepared on the day.'}

# ---------------------------------------------------------------- settings
def settings_out(c):
    cf = config(c); tp = templates(c)
    return {'enabled': cf['enabled'], 'prep_time': S(c, 'fu_prep_time'), 'promo_limit': cf['limit'], 'quiet_start': S(c, 'fu_quiet_start'), 'quiet_end': S(c, 'fu_quiet_end'),
            'timezone': S(c, 'fu_timezone'), 'frequency': cf['freq'], 'paused_categories': cf['paused'], 'categories': CATEGORIES,
            'templates': [{'key': k, 'label': TEMPLATE_LABELS[k], 'text': tp[k], 'default': TEMPLATES[k], 'edited': tp[k] != TEMPLATES[k]} for k in TEMPLATES], 'placeholders': list(PLACEHOLDERS),
            'last_run': S(c, 'fu_last_run'), 'scheduler_note': 'Messages are prepared only while the server is running. A sleeping or stopped host cannot prepare them.'}
def settings_save(c, d):
    if 'enabled' in d: set_setting(c, 'fu_enabled', '1' if d['enabled'] is True or d['enabled'] == 1 else '0')
    for k, name in (('prep_time', 'fu_prep_time'), ('quiet_start', 'fu_quiet_start'), ('quiet_end', 'fu_quiet_end')):
        if k in d:
            if not re.fullmatch(r'([01]\d|2[0-3]):[0-5]\d', str(d[k])): raise ValueError(f'{k.replace("_", " ").capitalize()} must be HH:MM (24-hour).')
            set_setting(c, name, d[k])
    if 'promo_limit' in d:
        if isinstance(d['promo_limit'], bool) or not re.fullmatch(r'\d{1,3}', str(d['promo_limit'])): raise ValueError('Daily promotional limit must be a whole number from 0 to 999.')
        set_setting(c, 'fu_promo_limit', int(d['promo_limit']))
    if 'timezone' in d:
        name = str(d['timezone']).strip()
        ok = False
        if ZoneInfo:
            try: ZoneInfo(name); ok = True
            except Exception: pass
        ok = ok or messaging.valid_tz(name)
        if not ok: raise ValueError('Unknown time zone. Use a name such as Asia/Kolkata.')
        set_setting(c, 'fu_timezone', name); messaging.set_tz(name); messaging.sync_sql_tz(c)
    if 'frequency' in d:
        if d['frequency'] not in PROFILES: raise ValueError('Follow-up frequency must be Balanced or Minimal.')
        set_setting(c, 'fu_frequency', d['frequency'])
    if 'paused_categories' in d:
        if not isinstance(d['paused_categories'], list) or any(x not in CATEGORIES for x in d['paused_categories']): raise ValueError('Unknown category.')
        set_setting(c, 'fu_paused_categories', json.dumps(d['paused_categories']))
    if 'templates' in d:
        if not isinstance(d['templates'], dict): raise ValueError('Templates must be an object.')
        cur = {}
        try: cur = json.loads(S(c, 'fu_templates'))
        except Exception: pass
        for k, v in d['templates'].items():
            if k not in TEMPLATES: raise ValueError(f'Unknown template: {k}')
            v = str(v or '').strip()
            if not v: cur.pop(k, None); continue
            if len(v) > 1000: raise ValueError('A template can have at most 1000 characters.')
            bad = [p for p in re.findall(r'\{(\w+)\}', v) if p not in PLACEHOLDERS]
            if bad: raise ValueError('Unknown placeholder: {' + bad[0] + '}')
            if '{' in re.sub(r'\{\w+\}', '', v) or '}' in re.sub(r'\{\w+\}', '', v): raise ValueError('Use placeholders only in the form {customer_name}.')
            cur[k] = v
        set_setting(c, 'fu_templates', json.dumps(cur))

# ---------------------------------------------------------------- BR-01: validate a single follow-up setting for restore
RESTORABLE = ('fu_enabled', 'fu_prep_time', 'fu_promo_limit', 'fu_quiet_start', 'fu_quiet_end', 'fu_timezone', 'fu_frequency', 'fu_paused_categories', 'fu_templates')
def validate_setting(key, value):
    """Returns the normalised string to store, or raises ValueError. Unknown keys raise too."""
    v = '' if value is None else value
    if key == 'fu_enabled':
        if str(v) not in ('0', '1'): raise ValueError('fu_enabled must be 0 or 1')
        return str(v)
    if key in ('fu_prep_time', 'fu_quiet_start', 'fu_quiet_end'):
        if not re.fullmatch(r'([01]\d|2[0-3]):[0-5]\d', str(v)): raise ValueError(f'{key} must be HH:MM')
        return str(v)
    if key == 'fu_promo_limit':
        if not re.fullmatch(r'\d{1,3}', str(v)): raise ValueError('fu_promo_limit must be 0-999')
        return str(int(v))
    if key == 'fu_timezone':
        if not messaging.valid_tz(str(v).strip()): raise ValueError('unknown time zone')
        return str(v).strip()
    if key == 'fu_frequency':
        if v not in PROFILES: raise ValueError('unknown frequency')
        return v
    if key == 'fu_paused_categories':
        try: lst = json.loads(v) if isinstance(v, str) else v
        except Exception: raise ValueError('fu_paused_categories must be a JSON list')
        if not isinstance(lst, list) or any(x not in CATEGORIES for x in lst): raise ValueError('unknown category in fu_paused_categories')
        return json.dumps(lst)
    if key == 'fu_templates':
        try: obj = json.loads(v) if isinstance(v, str) else v
        except Exception: raise ValueError('fu_templates must be a JSON object')
        if not isinstance(obj, dict): raise ValueError('fu_templates must be a JSON object')
        for k, t in obj.items():
            if k not in TEMPLATES or not isinstance(t, str) or len(t) > 1000: raise ValueError('invalid template entry')
            rest = re.sub(r'\{\w+\}', '', t)
            if any(p not in PLACEHOLDERS for p in re.findall(r'\{(\w+)\}', t)) or '{' in rest or '}' in rest: raise ValueError('invalid template placeholders')
        return json.dumps(obj)
    raise ValueError('not a restorable follow-up setting')
def audit_consent(c, cid, field, old, new, source, reason, actor, stamp):
    """FU-05: who (actor_id), when (created_at), why (reason) for every consent change."""
    c.execute('INSERT OR IGNORE INTO fu_consent_audit(customer_id,field_name,old_value,new_value,source,reason,actor_id,created_at) VALUES(?,?,?,?,?,?,?,?)',
              (cid, field, str(old), str(new), source, reason, actor, stamp))

# ---------------------------------------------------------------- consent management
def consent_info(c, cid):
    cu = c.execute('SELECT * FROM customers WHERE id=?', (int(cid),)).fetchone()
    if not cu: raise LookupError('Customer not found.')
    gw = c.execute('SELECT marketing_consent,marketing_consent_at FROM giveaway_entries WHERE customer_id=? AND marketing_consent=1 ORDER BY id DESC LIMIT 1', (cu['id'],)).fetchone()
    audit = c.execute('SELECT field_name,old_value,new_value,source,reason,created_at FROM fu_consent_audit WHERE customer_id=? ORDER BY id DESC', (cu['id'],)).fetchall()
    src = 'Owner correction' if audit and audit[0]['field_name'] == 'marketing_consent' else 'Giveaway optional promotional opt-in' if gw and cu['marketing_consent'] else 'Recorded at sign-up (source not stored)' if cu['marketing_consent'] else ''
    return {'customer_id': cu['id'], 'name': cu['name'], 'marketing_consent': bool(cu['marketing_consent']), 'opted_out': bool(cu['opted_out']), 'consent_at': cu['consent_at'] or (gw['marketing_consent_at'] if gw else ''),
            'consent_source': src, 'service_consent_at': cu['service_consent_at'] or '', 'audit': [dict(a) for a in audit]}
def consent_set(c, d, actor, now):
    cu = c.execute('SELECT * FROM customers WHERE id=?', (int(d.get('customer_id') or 0),)).fetchone()
    if not cu: raise LookupError('Customer not found.')
    reason = str(d.get('reason') or '').strip()[:300]
    if len(reason) < 5: raise ValueError('Please give a reason for the consent change (at least 5 characters).')
    stamp = ts(now); changes = []
    if 'marketing_consent' in d:
        new = 1 if d['marketing_consent'] is True else 0
        if new == 1 and cu['opted_out'] and d.get('clear_opt_out') is not True: raise ValueError('This customer opted out. Confirm that they have re-subscribed to clear the opt-out.')
        if new != int(cu['marketing_consent'] or 0):
            c.execute('UPDATE customers SET marketing_consent=?,consent_at=? WHERE id=?', (new, stamp if new else cu['consent_at'], cu['id'])); changes.append(('marketing_consent', str(int(cu['marketing_consent'] or 0)), str(new)))
        if new == 1 and cu['opted_out'] and d.get('clear_opt_out') is True:
            c.execute('UPDATE customers SET opted_out=0 WHERE id=?', (cu['id'],)); changes.append(('opted_out', '1', '0'))
    if d.get('opted_out') is True and not cu['opted_out']:
        c.execute('UPDATE customers SET opted_out=1,marketing_consent=0 WHERE id=?', (cu['id'],)); changes.append(('opted_out', '0', '1'))
        if int(cu['marketing_consent'] or 0): changes.append(('marketing_consent', '1', '0'))
    if d.get('service_consent') is True and not (cu['service_consent_at'] or ''):
        c.execute('UPDATE customers SET service_consent_at=? WHERE id=?', (stamp, cu['id'])); changes.append(('service_consent_at', '', stamp))
    for f, o, n in changes:
        c.execute('INSERT OR IGNORE INTO fu_consent_audit(customer_id,field_name,old_value,new_value,source,reason,actor_id,created_at) VALUES(?,?,?,?,?,?,?,?)', (cu['id'], f, o, n, 'Owner correction', reason, actor, stamp))
    reconcile(c, now); promote(c, now.date(), stamp)
    return consent_info(c, cu['id'])

# ---------------------------------------------------------------- invalid-number attention list (FU-04)
def attention_list(c):
    """Customers / corporate enquiries whose number cannot be used for WhatsApp, with the reason. No links are ever produced."""
    out = []
    for cu in c.execute('SELECT * FROM customers WHERE COALESCE(is_demo,0)=0 ORDER BY id'):
        chk = messaging.phone_check(cu['phone'])
        if chk['ok']: continue
        pend = c.execute("SELECT COUNT(*) FROM fu_messages WHERE customer_id=? AND status IN ('Due','Ready','Opened in WhatsApp','Held')", (cu['id'],)).fetchone()[0]
        out.append({'kind': 'customer', 'id': cu['id'], 'customer_id': cu['id'], 'name': cu['name'], 'phone': cu['phone'], 'reason': chk['reason'], 'pending_messages': pend})
    for l in c.execute("SELECT * FROM corporate_leads WHERE status IN ('New','Contacted','Follow-up required','Interested') ORDER BY id"):
        chk = messaging.phone_check(l['phone'])
        if not chk['ok']: out.append({'kind': 'corporate', 'id': l['id'], 'customer_id': None, 'name': l['contact'] or l['company'], 'phone': l['phone'], 'reason': chk['reason'], 'pending_messages': 0})
    return {'invalid_numbers': out, 'count': len(out)}

# ---------------------------------------------------------------- routing
def get(c, p, q):
    base = '/api/admin/followups'
    if p != base and not p.startswith(base + '/'): return None
    sub = p[len(base):].strip('/'); cf = config(c); now = current(c); today = now.date()
    if sub in ('', 'today'):
        pre = health(c, now)
        ensure_prepared(c)
        post_h = health(c, now)
        seen = {w['code'] for w in post_h['warnings']}
        post_h['warnings'] += [w for w in pre['warnings'] if w['code'] not in seen and w['code'] != 'never_run']
        post_h['ok'] = not post_h['warnings']
        rows = today_rows(c, today); groups = {k: [] for k in CATEGORIES}
        for r in rows: groups.setdefault(r['category'], []).append(row_out(r))
        send = [r for r in rows if r['consent_class'] != 'owner']
        counts = {'due_today': len(rows), 'ready': sum(1 for r in rows if r['status'] == 'Ready'), 'opened': sum(1 for r in rows if r['status'] == 'Opened in WhatsApp'),
                  'completed': sum(1 for r in rows if r['status'] == S_SENT), 'skipped': sum(1 for r in rows if r['status'] == 'Skipped'), 'failed': sum(1 for r in rows if r['status'] == 'Failed'),
                  'attention': sum(1 for r in rows if r['attention_reason'] and r['status'] == 'Due'), 'held': c.execute("SELECT COUNT(*) FROM fu_messages WHERE status='Held'").fetchone()[0]}
        att = attention_list(c); counts['invalid_numbers'] = att['count']
        qp = queue_payload(c, today)
        return {'date': today.isoformat(), 'enabled': cf['enabled'], 'counts': counts, 'categories': CATEGORIES, 'groups': groups, 'quiet_hours': in_quiet(c, now), 'quiet_end': S(c, 'fu_quiet_end'),
                'queue': qp['queue'], 'progress': qp['progress'], 'scheduler': post_h, 'attention_list': att, 'mode_note': 'Free WhatsApp workflow: WhatsApp opens a draft. You must press Send inside WhatsApp and then confirm here.', 'last_run': S(c, 'fu_last_run')}
    if sub == 'upcoming': return upcoming(c, today, cf)
    if sub == 'history':
        st = (q.get('status') or [''])[0]; f, t = (q.get('from') or [''])[0], (q.get('to') or [''])[0]
        sql, args = "SELECT * FROM fu_messages WHERE status IN (?,?,?,?)", [S_SENT, 'Skipped', 'Failed', 'Cancelled']
        if st:
            if st not in FINAL: raise ValueError('Unknown status filter.')
            sql, args = 'SELECT * FROM fu_messages WHERE status=?', [st]
        if f:
            if not pdate(f): raise ValueError('Invalid from-date.')
            sql += " AND substr(COALESCE(NULLIF(resolved_at,''),updated_at),1,10)>=?"; args.append(f)
        if t:
            if not pdate(t): raise ValueError('Invalid to-date.')
            sql += " AND substr(COALESCE(NULLIF(resolved_at,''),updated_at),1,10)<=?"; args.append(t)
        rows = [row_out(r) for r in c.execute(sql + " ORDER BY COALESCE(NULLIF(resolved_at,''),updated_at) DESC,id DESC LIMIT 500", args)]
        for r in rows: r['wa_link'] = ''
        return {'messages': rows, 'note': 'Sent means the owner confirmed it. WhatsApp delivery, read receipts and replies are not tracked by the free link workflow.'}
    if sub == 'settings': return settings_out(c)
    if sub == 'health': return health(c, now)
    if sub == 'attention': return attention_list(c)
    if sub == 'queue': return queue_payload(c, today)
    if sub == 'consent': return consent_info(c, (q.get('customer_id') or ['0'])[0])
    if sub == 'festivals':
        return {'festivals': [{**f, 'date': f['date'].isoformat()} for f in festivals_for(c, today.year)]}
    return None

def post(c, p, d, actor):
    base = '/api/admin/followups'
    if p != base and not p.startswith(base + '/'): return None
    sub = p[len(base):].strip('/'); cf = config(c); now = current(c); today = now.date(); parts = sub.split('/')
    if sub == 'refresh': return run_prepare(c, now, force=True, where='manual refresh', raise_errors=True)
    if sub == 'settings': settings_save(c, d); return settings_out(c)
    if sub == 'consent': return consent_set(c, d, actor, now)
    if sub == 'festivals':
        name = str(d.get('name') or '').strip()[:60]; m = md(d.get('date'))
        if not name or not m: raise ValueError('Enter a festival name and a valid date (YYYY-MM-DD or MM-DD).')
        mm, dd, yy = m
        yr = yy if (d.get('one_time') and yy) else None
        if not c.execute('SELECT 1 FROM fu_festivals WHERE name=? AND month=? AND day=? AND year IS ?', (name, mm, dd, yr)).fetchone():
            c.execute('INSERT INTO fu_festivals(name,month,day,year,created_at) VALUES(?,?,?,?,?)', (name, mm, dd, yr, ts(now)))
        return {'ok': True}
    if sub == 'festivals/prepare': return festival_prepare(c, d, today, cf)
    if sub == 'festivals/approve': return festival_approve(c, d, today, cf, now)
    if parts[0] == 'queue' and len(parts) == 2:
        st = queue_state(c); act = parts[1]
        if act == 'start':
            if in_quiet(c, now): raise Conflict(f'Quiet hours are active until {S(c, "fu_quiet_end")}. Messages can be sent after that.')
            if not cf['enabled']: raise Conflict('Smart Follow-ups is turned off in Settings.')
            set_setting(c, 'fu_queue_state', json.dumps({'status': 'running', 'started_at': ts(now)}))
        elif act == 'pause': set_setting(c, 'fu_queue_state', json.dumps({**st, 'status': 'paused'}))
        elif act == 'resume':
            if in_quiet(c, now): raise Conflict(f'Quiet hours are active until {S(c, "fu_quiet_end")}.')
            set_setting(c, 'fu_queue_state', json.dumps({**st, 'status': 'running'}))
        elif act != 'next': raise LookupError('Unknown queue action.')
        return queue_payload(c, today)
    if parts[0] == 'messages' and len(parts) == 3:
        r = get_row(c, parts[1]); act = parts[2]; stamp = ts(now)
        if act == 'edit':
            body = str(d.get('body') or '').strip()
            if r['status'] not in ACTIVE or r['consent_class'] == 'owner': raise Conflict('This message can no longer be edited.')
            if not body or len(body) > 1000: raise ValueError('Message must be 1 to 1000 characters.')
            c.execute('UPDATE fu_messages SET body=?,updated_at=? WHERE id=?', (body, stamp, r['id'])); return row_out(get_row(c, r['id']))
        if act == 'open':
            if r['status'] not in ('Ready', 'Opened in WhatsApp') or r['attention_reason'] or r['consent_class'] == 'owner': raise Conflict('This message is not ready to open.')
            if in_quiet(c, now): raise Conflict(f'Quiet hours are active until {S(c, "fu_quiet_end")}.')
            revalidate(c, r, stamp)
            if not messaging.norm(r['phone']): raise ValueError('No valid WhatsApp number for this customer. This message cannot be opened.')
            c.execute("UPDATE fu_messages SET status='Opened in WhatsApp',opened_at=?,updated_at=? WHERE id=?", (stamp, stamp, r['id']))
            out = row_out(get_row(c, r['id'])); out['note'] = 'WhatsApp opens a draft only. Press Send inside WhatsApp, then confirm here.'; return out
        if act == 'resolve':
            outcome = str(d.get('outcome') or '').lower(); reason = str(d.get('reason') or '').strip()[:300]
            if r['status'] in FINAL: raise Conflict('This message is already closed.')
            m = {'sent': S_SENT, 'skipped': 'Skipped', 'failed': 'Failed', 'cancelled': 'Cancelled'}
            if outcome not in m: raise ValueError('Outcome must be sent, skipped, failed or cancelled.')
            if outcome == 'sent' and (r['status'] not in ('Ready', 'Opened in WhatsApp') or r['attention_reason'] or r['consent_class'] == 'owner'): raise Conflict('Only a prepared message can be confirmed as sent.')
            if outcome == 'sent' and not messaging.norm(r['phone']): raise Conflict('This number is not a valid WhatsApp number, so the message cannot be marked as sent.')
            if outcome == 'failed' and not reason: reason = 'WhatsApp could not be opened or the message was not sent'
            if outcome == 'skipped' and not reason: reason = 'Skipped by owner'
            if outcome == 'cancelled' and not reason: reason = 'Cancelled by owner'
            c.execute('UPDATE fu_messages SET status=?,status_reason=?,resolved_at=?,updated_at=? WHERE id=?', (m[outcome], reason if outcome != 'sent' else (reason or 'Owner confirmed sending in WhatsApp'), stamp, stamp, r['id']))
            if outcome == 'sent': log_sent(c, get_row(c, r['id']), now)
            return {**row_out(get_row(c, r['id'])), **queue_payload(c, today)}
        if act == 'retry':
            if r['status'] != 'Failed': raise Conflict('Only failed messages can be retried.')
            revalidate(c, r, stamp)
            c.execute("UPDATE fu_messages SET status='Ready',status_reason='',resolved_at='',updated_at=? WHERE id=?", (stamp, r['id'])); return row_out(get_row(c, r['id']))
    return None

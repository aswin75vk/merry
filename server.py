#!/usr/bin/env python3
"""Merry Crate Co. local business system. Python standard library + SQLite."""
from http.server import ThreadingHTTPServer, SimpleHTTPRequestHandler
from urllib.parse import urlparse, parse_qs
from pathlib import Path
from datetime import datetime, date, timedelta
import logging
import messaging
import crm
import followups
import sqlite3, json, os, uuid, csv, io, hashlib, hmac, secrets, re, sys, getpass, base64, mimetypes, ipaddress

BASE=Path(__file__).resolve().parent; DB=BASE/'merry_crate.db'; STATIC=BASE/'static'
PORT=int(os.environ.get('PORT','8000')); HOST=os.environ.get('HOST','127.0.0.1'); COOKIE_SECURE=os.environ.get('MERRY_COOKIE_SECURE','0')=='1'
# v15.2.1 (SEC-08): sessions are random tokens stored hashed in the database. The former MERRY_SESSION_SECRET /
# .session_secret value was never used to sign or protect anything, so it is no longer created or read.

def parse_proxies(raw):
    """Parse a comma-separated list of proxy IPs or CIDR ranges. Invalid entries are ignored."""
    nets=[]
    for part in str(raw or '').split(','):
        part=part.strip()
        if not part: continue
        try: nets.append(ipaddress.ip_network(part,strict=False))
        except ValueError: pass
    return nets
# Forwarded headers (X-Forwarded-For / X-Forwarded-Proto) are honoured ONLY when the TCP peer is one of these.
TRUSTED_PROXIES=parse_proxies(os.environ.get('MERRY_TRUSTED_PROXIES',''))
def ip_in(addr,nets):
    try: a=ipaddress.ip_address(str(addr).strip())
    except ValueError: return False
    return any(a in n for n in nets if n.version==a.version)

# SEC-01: public "source" values are restricted to an approved list; anything else is stored as "Other".
_LINK_SLUGS=['reel-cakes','reel-gifts','reel-events','ad-local','whatsapp-status','instagram-bio','corporate-email','shop-qr']
PUBLIC_SOURCES={'direct':'Direct','direct / unknown':'Direct / Unknown','instagram':'Instagram','facebook':'Facebook','whatsapp':'WhatsApp','google':'Google','youtube':'YouTube','email':'Email','sms':'SMS','referral':'Referral','walk-in':'Walk-in','website':'Website','manual entry':'Manual entry'}
PUBLIC_SOURCES.update({x:x for x in _LINK_SLUGS})
for _x in os.environ.get('MERRY_EXTRA_SOURCES','').split(','):
    _x=re.sub(r'[^a-z0-9_-]','',_x.strip().lower())[:40]
    if _x: PUBLIC_SOURCES.setdefault(_x,_x)
def safe_source(raw):
    return PUBLIC_SOURCES.get(re.sub(r'\s+',' ',str(raw or '').strip().lower())[:80],'Other') if str(raw or '').strip() else 'Direct / Unknown'
def safe_campaign(raw):
    return re.sub(r'[^A-Za-z0-9 _.\-]','',str(raw or ''))[:60].strip()
def csv_safe(v):
    """SEC-04: neutralise spreadsheet formulas. Real numbers, numeric strings and phone-number shapes are kept as they are."""
    if not isinstance(v,str) or not v: return v
    if v[0] in ('=','@','\t','\r') or (v[0] in '+-' and not re.fullmatch(r'[+-]?[0-9]+(\.[0-9]+)?',v) and not re.fullmatch(r'\+[0-9][0-9 ()\-]{6,}',v)): return "'"+v
    return v
def csv_row(w,row): w.writerow([csv_safe(x) for x in row])

def now(): return messaging.now()   # TZ-01: business-local time (default Asia/Kolkata); never UTC or system-local
def connect():
    c=sqlite3.connect(DB,timeout=15); c.row_factory=sqlite3.Row; c.create_function('mc_today',0,lambda: messaging.today().isoformat()); c.execute('PRAGMA foreign_keys=ON'); c.execute('PRAGMA journal_mode=WAL'); return c
def columns(c,t): return {r['name'] for r in c.execute(f'PRAGMA table_info({t})')}
def addcol(c,t,n,typ):
    if n not in columns(c,t): c.execute(f'ALTER TABLE {t} ADD COLUMN {n} {typ}')
def init_db():
    with connect() as c:
        c.executescript('''
        CREATE TABLE IF NOT EXISTS admins(id INTEGER PRIMARY KEY,username TEXT UNIQUE NOT NULL,password_hash TEXT NOT NULL,created_at TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS sessions(token_hash TEXT PRIMARY KEY,admin_id INTEGER NOT NULL,expires_at TEXT NOT NULL,created_at TEXT NOT NULL,FOREIGN KEY(admin_id) REFERENCES admins(id) ON DELETE CASCADE);
        CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY,value TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS shop_profiles(id INTEGER PRIMARY KEY AUTOINCREMENT,name TEXT NOT NULL UNIQUE,payload_json TEXT NOT NULL,updated_at TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS products(id INTEGER PRIMARY KEY AUTOINCREMENT,name TEXT NOT NULL,description TEXT DEFAULT '',price REAL NOT NULL,active INTEGER DEFAULT 1,image TEXT DEFAULT '',tag TEXT DEFAULT '',updated_at TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS customers(id INTEGER PRIMARY KEY AUTOINCREMENT,name TEXT NOT NULL,phone TEXT NOT NULL UNIQUE,email TEXT DEFAULT '',birthday TEXT DEFAULT '',anniversary TEXT DEFAULT '',occasion TEXT DEFAULT '',occasion_date TEXT DEFAULT '',source TEXT DEFAULT 'Direct / Unknown',campaign TEXT DEFAULT '',marketing_consent INTEGER DEFAULT 0,consent_at TEXT DEFAULT '',vip INTEGER DEFAULT 0,notes TEXT DEFAULT '',created_at TEXT NOT NULL,last_interaction TEXT DEFAULT '');
        CREATE TABLE IF NOT EXISTS leads(id INTEGER PRIMARY KEY AUTOINCREMENT,customer_id INTEGER,offer TEXT DEFAULT '',note TEXT DEFAULT '',status TEXT DEFAULT 'New',source TEXT DEFAULT 'Direct / Unknown',campaign TEXT DEFAULT '',follow_up TEXT DEFAULT '',created_at TEXT NOT NULL,updated_at TEXT DEFAULT '',FOREIGN KEY(customer_id) REFERENCES customers(id));
        CREATE TABLE IF NOT EXISTS orders(id INTEGER PRIMARY KEY AUTOINCREMENT,order_code TEXT UNIQUE,customer_id INTEGER,offer TEXT NOT NULL,amount REAL NOT NULL,quantity INTEGER DEFAULT 1,delivery_date TEXT DEFAULT '',delivery_address TEXT DEFAULT '',recipient_name TEXT DEFAULT '',recipient_phone TEXT DEFAULT '',gift_message TEXT DEFAULT '',special_instructions TEXT DEFAULT '',payment_status TEXT DEFAULT 'Pending',status TEXT DEFAULT 'New',source TEXT DEFAULT 'Direct / Unknown',campaign TEXT DEFAULT '',kind TEXT DEFAULT 'Standard',created_at TEXT NOT NULL,updated_at TEXT DEFAULT '',FOREIGN KEY(customer_id) REFERENCES customers(id));
        CREATE TABLE IF NOT EXISTS corporate_leads(id INTEGER PRIMARY KEY AUTOINCREMENT,company TEXT,contact TEXT,phone TEXT,email TEXT,quantity INTEGER,budget TEXT,delivery_date TEXT,location TEXT,customisation TEXT,note TEXT,status TEXT DEFAULT 'New',source TEXT DEFAULT 'Direct / Unknown',campaign TEXT DEFAULT '',created_at TEXT NOT NULL,converted_order_id INTEGER,FOREIGN KEY(converted_order_id) REFERENCES orders(id));
        CREATE TABLE IF NOT EXISTS rewards(id INTEGER PRIMARY KEY AUTOINCREMENT,customer_id INTEGER,code TEXT UNIQUE NOT NULL,reward_type TEXT DEFAULT 'Gift',reward_value TEXT DEFAULT 'Greeting card',expires_at TEXT DEFAULT '',redeemed INTEGER DEFAULT 0,redeemed_at TEXT DEFAULT '',created_at TEXT NOT NULL,FOREIGN KEY(customer_id) REFERENCES customers(id));
        CREATE TABLE IF NOT EXISTS referrals(id INTEGER PRIMARY KEY AUTOINCREMENT,referrer_id INTEGER,referred_name TEXT,referred_phone TEXT,code TEXT UNIQUE,status TEXT DEFAULT 'Pending',reward_eligible INTEGER DEFAULT 0,created_at TEXT NOT NULL,FOREIGN KEY(referrer_id) REFERENCES customers(id));
        CREATE TABLE IF NOT EXISTS reviews(id INTEGER PRIMARY KEY AUTOINCREMENT,customer_id INTEGER,rating INTEGER,review TEXT,status TEXT DEFAULT 'Received',created_at TEXT NOT NULL,FOREIGN KEY(customer_id) REFERENCES customers(id));
        CREATE TABLE IF NOT EXISTS notes(id INTEGER PRIMARY KEY AUTOINCREMENT,customer_id INTEGER,body TEXT NOT NULL,created_at TEXT NOT NULL,FOREIGN KEY(customer_id) REFERENCES customers(id));
        CREATE TABLE IF NOT EXISTS spend(id INTEGER PRIMARY KEY AUTOINCREMENT,channel TEXT NOT NULL,campaign TEXT DEFAULT '',amount REAL NOT NULL,spend_date TEXT NOT NULL,created_at TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS rate_limits(k TEXT PRIMARY KEY,window_start INTEGER NOT NULL,count INTEGER NOT NULL);
        CREATE TABLE IF NOT EXISTS campaigns(id INTEGER PRIMARY KEY AUTOINCREMENT,name TEXT NOT NULL,channel TEXT NOT NULL,message TEXT NOT NULL,audience TEXT DEFAULT 'consented',created_at TEXT NOT NULL,status TEXT DEFAULT 'Draft');
        CREATE TABLE IF NOT EXISTS activity_log(id INTEGER PRIMARY KEY AUTOINCREMENT,entity_type TEXT NOT NULL,entity_id INTEGER NOT NULL,action TEXT NOT NULL,details TEXT DEFAULT '',created_at TEXT NOT NULL);
        ''')
        # Safe upgrades for the supplied demo database.
        for t,defs in {'customers':[('marketing_consent','INTEGER DEFAULT 0'),('consent_at',"TEXT DEFAULT ''"),('service_consent_at',"TEXT DEFAULT ''"),('campaign',"TEXT DEFAULT ''"),('notes',"TEXT DEFAULT ''"),('last_interaction',"TEXT DEFAULT ''")], 'leads':[('source',"TEXT DEFAULT 'Direct / Unknown'"),('campaign',"TEXT DEFAULT ''"),('follow_up',"TEXT DEFAULT ''"),('updated_at',"TEXT DEFAULT ''")], 'orders':[('order_code','TEXT'),('delivery_address',"TEXT DEFAULT ''"),('special_instructions',"TEXT DEFAULT ''"),('payment_status',"TEXT DEFAULT 'Pending'"),('source',"TEXT DEFAULT 'Direct / Unknown'"),('campaign',"TEXT DEFAULT ''"),('kind',"TEXT DEFAULT 'Standard'"),('updated_at',"TEXT DEFAULT ''"),('delivery_partner',"TEXT DEFAULT ''"),('tracking_code',"TEXT DEFAULT ''"),('tracking_url',"TEXT DEFAULT ''"),('delivery_notes',"TEXT DEFAULT ''")], 'rewards':[('reward_type',"TEXT DEFAULT 'Gift'"),('reward_value',"TEXT DEFAULT 'Greeting card'"),('expires_at',"TEXT DEFAULT ''"),('redeemed_at',"TEXT DEFAULT ''")], 'referrals':[('code','TEXT'),('reward_eligible','INTEGER DEFAULT 0')]} .items():
            for n,typ in defs: addcol(c,t,n,typ)
        for t in ['customers','leads','orders','rewards','referrals','reviews','corporate_leads']:
            addcol(c,t,'is_demo','INTEGER DEFAULT 0')
        crm.init_crm(c)
        followups.init_followups(c)  # v15.2 Smart Follow-ups: additive, idempotent
        messaging.load_tz(c)
        # Stage 1.5: additive, idempotent Christmas giveaway schema.
        addcol(c,'leads','giveaway_campaign_id','INTEGER')
        addcol(c,'leads','giveaway_entry_id','INTEGER')
        c.executescript('''
        CREATE TABLE IF NOT EXISTS giveaway_campaigns(
          id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, prize_description TEXT NOT NULL DEFAULT 'Christmas Cake',
          start_at TEXT NOT NULL, close_at TEXT NOT NULL, announce_at TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'Active',
          terms TEXT NOT NULL DEFAULT 'One entry per person per campaign. Entries close on the published closing date. One eligible participant will be selected at random. No purchase is necessary.',
          created_at TEXT NOT NULL, updated_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS giveaway_entries(
          id INTEGER PRIMARY KEY AUTOINCREMENT, campaign_id INTEGER NOT NULL, customer_id INTEGER NOT NULL, lead_id INTEGER NOT NULL,
          full_name TEXT NOT NULL, phone_normalized TEXT NOT NULL, source TEXT NOT NULL, source_raw TEXT NOT NULL DEFAULT '',
          registered_at TEXT NOT NULL, service_consent INTEGER NOT NULL, service_consent_at TEXT NOT NULL,
          marketing_consent INTEGER NOT NULL DEFAULT 0, marketing_consent_at TEXT NOT NULL DEFAULT '',
          eligibility_status TEXT NOT NULL DEFAULT 'Eligible', eligibility_reason TEXT NOT NULL DEFAULT '', withdrawn_at TEXT NOT NULL DEFAULT '',
          FOREIGN KEY(campaign_id) REFERENCES giveaway_campaigns(id), FOREIGN KEY(customer_id) REFERENCES customers(id), FOREIGN KEY(lead_id) REFERENCES leads(id),
          UNIQUE(campaign_id,phone_normalized)
        );
        CREATE TABLE IF NOT EXISTS giveaway_draws(
          id INTEGER PRIMARY KEY AUTOINCREMENT, campaign_id INTEGER NOT NULL UNIQUE, entry_id INTEGER NOT NULL,
          customer_id INTEGER NOT NULL, lead_id INTEGER NOT NULL, eligible_count INTEGER NOT NULL,
          drawn_at TEXT NOT NULL, draw_status TEXT NOT NULL DEFAULT 'Winner selected', winner_name_snapshot TEXT NOT NULL,
          correction_of INTEGER, FOREIGN KEY(campaign_id) REFERENCES giveaway_campaigns(id),
          FOREIGN KEY(entry_id) REFERENCES giveaway_entries(id), FOREIGN KEY(customer_id) REFERENCES customers(id), FOREIGN KEY(lead_id) REFERENCES leads(id)
        );
        CREATE TABLE IF NOT EXISTS giveaway_draw_history(
          id INTEGER PRIMARY KEY AUTOINCREMENT, campaign_id INTEGER NOT NULL, entry_id INTEGER NOT NULL, customer_id INTEGER NOT NULL, lead_id INTEGER NOT NULL,
          eligible_count INTEGER NOT NULL, action TEXT NOT NULL, actor_admin_id INTEGER, drawn_at TEXT NOT NULL, winner_name_snapshot TEXT NOT NULL,
          FOREIGN KEY(campaign_id) REFERENCES giveaway_campaigns(id), FOREIGN KEY(entry_id) REFERENCES giveaway_entries(id)
        );
        CREATE TABLE IF NOT EXISTS giveaway_audit(
          id INTEGER PRIMARY KEY AUTOINCREMENT, campaign_id INTEGER NOT NULL, action TEXT NOT NULL,
          actor_admin_id INTEGER, details_json TEXT NOT NULL DEFAULT '{}', created_at TEXT NOT NULL,
          FOREIGN KEY(campaign_id) REFERENCES giveaway_campaigns(id)
        );
        CREATE INDEX IF NOT EXISTS idx_giveaway_entries_campaign ON giveaway_entries(campaign_id,registered_at);
        CREATE INDEX IF NOT EXISTS idx_giveaway_entries_customer ON giveaway_entries(customer_id);
        CREATE INDEX IF NOT EXISTS idx_giveaway_audit_campaign ON giveaway_audit(campaign_id,created_at);
        ''')
        # Seed one configurable campaign for the current Christmas promotion only once.
        if c.execute('SELECT COUNT(*) FROM giveaway_campaigns').fetchone()[0] == 0:
            c.execute("INSERT INTO giveaway_campaigns(name,prize_description,start_at,close_at,announce_at,status,created_at,updated_at) VALUES(?,?,?,?,?,'Active',?,?)",
                      ('Christmas Cake Giveaway 2026','One Christmas cake',(messaging.now_dt().replace(tzinfo=None)-timedelta(days=1)).isoformat(timespec='minutes'),'2026-12-20T23:59','2026-12-24T12:00',now(),now()))
        marker=c.execute("SELECT value FROM settings WHERE key='legacy_demo_rows_tagged'").fetchone()
        if not marker:
            for t in ['customers','leads','orders','rewards','referrals','reviews']:
                c.execute(f'UPDATE {t} SET is_demo=1')
            c.execute("INSERT INTO settings(key,value) VALUES('legacy_demo_rows_tagged','1')")
        defaults={'brand_name':'Merry Crate Co.','primary_colour':'#5b1a2c','secondary_colour':'#12372a','currency':'INR','order_deadline':'2026-12-19','delivery_start':'2026-12-22','delivery_end':'2026-12-24','whatsapp_number':'','commission_percent':'0','commission_basis':'paid_revenue','marketing_spend_note':'','store_tagline':'Wrapped with joy. Shared with love.','logo_url':'','storefront_announcement':'Christmas 2026 · Hand-packed in Chennai','storefront_offer_text':'Plum cake, cookies and hampers, hand-packed with a handwritten note and delivered to the door on 22–24 December.','pass_intro':'Takes 15 seconds. No payment. Your code is shown here and saved on this phone.','christmas_pass_terms':'One unique coupon per customer. It is linked to the WhatsApp number used to claim the Pass and can be redeemed once before expiry.','free_gift_conditions':'','corporate_offer_text':'Corporate gifting enquiries start at 10 boxes. Share your quantity and delivery needs for a WhatsApp follow-up.','delivery_conditions':'Delivery dates shown at checkout are subject to confirmation on WhatsApp.'}
        for k,v in defaults.items(): c.execute('INSERT OR IGNORE INTO settings(key,value) VALUES(?,?)',(k,v))
        c.execute("UPDATE settings SET value='#5b1a2c' WHERE key='primary_colour' AND value='#d91f32'")
        c.execute("UPDATE settings SET value='#12372a' WHERE key='secondary_colour' AND value='#116b45'")
        if c.execute('SELECT COUNT(*) FROM products').fetchone()[0]==0:
            for n,d,p,t in [('Plum Cake + Cookie Box','A festive plum cake paired with a crunchy cookie selection.',899,'BEST FOR SHARING'),('Family Hamper','A generous festive bundle made for cosy moments together.',1499,'FAMILY FAVOURITE'),('Party Package','Bring the cheer to your gathering. Custom quantities available.',9999,"LET’S CELEBRATE")]: c.execute('INSERT INTO products(name,description,price,tag,updated_at) VALUES(?,?,?,?,?)',(n,d,p,t,now()))
        # Generate order codes for legacy demo orders.
        for r in c.execute("SELECT id FROM orders WHERE order_code IS NULL OR order_code='' ").fetchall(): c.execute('UPDATE orders SET order_code=? WHERE id=?',(f'MC-{r[0]:05d}',r[0]))
        # Preserve original source for legacy records where no tracking existed.
        c.execute("UPDATE customers SET source='Direct / Unknown' WHERE source IS NULL OR source='' OR source='Website'")
        c.execute("UPDATE leads SET source=(SELECT source FROM customers WHERE customers.id=leads.customer_id) WHERE source IS NULL OR source='' OR source='Direct / Unknown'")
        c.execute("UPDATE orders SET source=(SELECT source FROM customers WHERE customers.id=orders.customer_id) WHERE source IS NULL OR source='' OR source='Direct / Unknown'")

def pw_hash(pw,salt=None):
    salt=salt or secrets.token_bytes(16); dk=hashlib.pbkdf2_hmac('sha256',pw.encode(),salt,310000); return salt.hex()+':'+dk.hex()
def pw_ok(pw,stored):
    try: salt,h=stored.split(':'); return hmac.compare_digest(pw_hash(pw,bytes.fromhex(salt)).split(':')[1],h)
    except: return False
def clean(v,n=2000): return str(v or '').strip()[:n]
def valid_phone(p): return bool(re.fullmatch(r'\+?[0-9][0-9 ()-]{7,18}[0-9]',p or ''))
def order_quantity(value=1):
    if value is None or value=='': value=1
    raw=str(value).strip()
    if isinstance(value,bool) or not re.fullmatch(r'[0-9]+',raw): raise ValueError('Quantity must be a whole number between 1 and 50.')
    qty=int(raw)
    if qty<1 or qty>50: raise ValueError('Quantity must be between 1 and 50.')
    return qty
RESTORE_SKIP_SETTINGS={'tz_sql_modifier','fu_last_run','fu_last_success','fu_last_error','fu_last_error_at'}   # runtime state, never restored
def validate_restore_settings(raw):
    """BR-01: returns {key: value} safe to write. Follow-up settings are validated with followups.validate_setting;
    runtime state keys are skipped; anything malformed raises ValueError so the whole restore is rejected untouched."""
    if raw is None: return {}
    if not isinstance(raw,dict): raise ValueError('settings must be an object')
    out={}
    for k,v in raw.items():
        k=clean(k,100)
        if not k or not re.fullmatch(r'[A-Za-z0-9_.-]+',k): raise ValueError('invalid setting name')
        if k in RESTORE_SKIP_SETTINGS: continue
        if isinstance(v,(dict,list)) and not k.startswith('fu_'): raise ValueError(k+' must be a text value')
        if k.startswith('fu_'):
            if k not in followups.RESTORABLE: continue
            v=followups.validate_setting(k,v)
        else: v=clean(v,5000)
        out[k]=v
    return out
def delivery_window_error(c, raw):
    try:
        requested=date.fromisoformat(clean(raw,20))
        settings={r['key']:r['value'] for r in c.execute('SELECT key,value FROM settings WHERE key IN (?,?)',('delivery_start','delivery_end'))}
        start_date=date.fromisoformat(settings.get('delivery_start',''))
        end_date=date.fromisoformat(settings.get('delivery_end',''))
    except (TypeError,ValueError):
        return 'Choose a valid delivery date within the configured delivery window.'
    if requested < start_date or requested > end_date:
        return f'Delivery is available only from {start_date.isoformat()} to {end_date.isoformat()}.'
    return ''
def source_info(d,public=True):
    q=d.get('_tracking') if isinstance(d.get('_tracking'),dict) else {}
    raw_src=q.get('src') or d.get('source') or 'Direct / Unknown'; raw_camp=q.get('campaign') or d.get('campaign') or ''
    if public: return safe_source(raw_src),safe_campaign(raw_camp)
    return clean(raw_src,80),clean(raw_camp,160)
def customer_by_phone(c,phone):
    key=messaging.norm(phone)
    if not key: return None
    exact=c.execute('SELECT * FROM customers WHERE phone=?',(clean(phone,30),)).fetchone()
    if exact: return exact
    # Match equivalent local/international formats without rewriting stored customer data.
    for row in c.execute('SELECT * FROM customers'):
        if messaging.norm(row['phone'])==key: return row
    return None

def get_customer(c,d,public=True):
    name=clean(d.get('name') or d.get('purchaser_name'),120); phone=clean(d.get('phone') or d.get('purchaser_phone'),30)
    if not name or not valid_phone(phone) or not messaging.norm(phone): raise ValueError('Enter a name and a valid mobile number.')
    src,camp=source_info(d,public); row=customer_by_phone(c,phone); marketing=1 if d.get('marketing_consent') is True else 0; stamp=now() if marketing else ''; service_stamp=now() if d.get('service_consent') is True else ''
    if row:
        c.execute('UPDATE customers SET name=?,email=COALESCE(NULLIF(?,\'\'),email),birthday=COALESCE(NULLIF(?,\'\'),birthday),anniversary=COALESCE(NULLIF(?,\'\'),anniversary),occasion=COALESCE(NULLIF(?,\'\'),occasion),occasion_date=COALESCE(NULLIF(?,\'\'),occasion_date),last_interaction=?,marketing_consent=CASE WHEN ?=1 AND COALESCE(opted_out,0)=0 THEN 1 ELSE marketing_consent END,consent_at=CASE WHEN ?=1 AND COALESCE(opted_out,0)=0 AND COALESCE(marketing_consent,0)!=1 THEN ? ELSE consent_at END,service_consent_at=CASE WHEN ?!=\'\' AND COALESCE(service_consent_at,\'\')=\'\' THEN ? ELSE service_consent_at END WHERE id=?',(name,clean(d.get('email'),180),clean(d.get('birthday'),10),clean(d.get('anniversary'),10),clean(d.get('occasion'),80),clean(d.get('occasion_date'),20),now(),marketing,marketing,stamp,service_stamp,service_stamp,row['id']))
        if marketing and not row['opted_out'] and not int(row['marketing_consent'] or 0): followups.audit_consent(c,row['id'],'marketing_consent','0','1','Customer form opt-in','Customer ticked the promotional WhatsApp checkbox',None,stamp)
        return row['id'],row['source'],row['campaign']
    cur=c.execute('INSERT INTO customers(name,phone,email,birthday,anniversary,occasion,occasion_date,source,campaign,marketing_consent,consent_at,service_consent_at,created_at,last_interaction) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)',(name,phone,clean(d.get('email'),180),clean(d.get('birthday'),10),clean(d.get('anniversary'),10),clean(d.get('occasion'),80),clean(d.get('occasion_date'),20),src,camp,marketing,stamp,service_stamp,now(),now())); return cur.lastrowid,src,camp

log=logging.getLogger('merry_crate')
def send(h,status,obj,headers=None):
    b=json.dumps(obj,ensure_ascii=False,default=str).encode(); h.send_response(status); h.send_header('Content-Type','application/json; charset=utf-8'); h.send_header('Content-Length',str(len(b))); h.send_header('Cache-Control','no-store'); h.send_header('X-Content-Type-Options','nosniff');
    for k,v in (headers or {}).items(): h.send_header(k,v)
    h.end_headers(); h.wfile.write(b)
CSP=("default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
     "font-src 'self' https://fonts.gstatic.com data:; img-src 'self' data: https:; connect-src 'self'; object-src 'none'; "
     "base-uri 'self'; form-action 'self'; frame-ancestors 'none'")
class Handler(SimpleHTTPRequestHandler):
    def __init__(self,*a,**kw): super().__init__(*a,directory=str(STATIC),**kw)
    def log_message(self,*a): pass
    def body(self):
        n=int(self.headers.get('Content-Length','0'))
        limit=7*1024*1024 if urlparse(self.path).path=='/api/admin/upload' else 1000000
        if n>limit: raise ValueError('Request too large.')
        return json.loads(self.rfile.read(n) or b'{}')
    # ---- v15.2.1 security helpers ----
    def peer(self): return self.client_address[0]
    def via_trusted_proxy(self): return bool(TRUSTED_PROXIES) and ip_in(self.peer(),TRUSTED_PROXIES)
    def ip(self):
        """Client IP. X-Forwarded-For is used only when the TCP peer is a configured trusted proxy (SEC-03)."""
        peer=self.peer()
        if not self.via_trusted_proxy(): return peer
        hops=[x.strip() for x in self.headers.get('X-Forwarded-For','').split(',') if x.strip()]
        for h in reversed(hops):
            try: ipaddress.ip_address(h)
            except ValueError: return peer          # malformed header: ignore it entirely
            if not ip_in(h,TRUSTED_PROXIES): return h
        return peer
    def https_trusted(self):
        return self.via_trusted_proxy() and self.headers.get('X-Forwarded-Proto','').strip().lower()=='https'
    def send_response(self,*a,**kw):
        self._sent_hdrs=set(); return super().send_response(*a,**kw)
    def send_header(self,k,v):
        if not hasattr(self,'_sent_hdrs'): self._sent_hdrs=set()
        self._sent_hdrs.add(k.lower()); return super().send_header(k,v)
    def end_headers(self):
        """SEC-02: security headers on every response (static pages, API, errors). Not duplicated if already set."""
        have=getattr(self,'_sent_hdrs',set()); p=urlparse(self.path).path
        def add(k,v):
            if k.lower() not in have: super(Handler,self).send_header(k,v); have.add(k.lower())
        add('X-Content-Type-Options','nosniff'); add('X-Frame-Options','DENY'); add('Referrer-Policy','strict-origin-when-cross-origin')
        add('Content-Security-Policy',CSP)
        add('Permissions-Policy','camera=(), microphone=(), geolocation=()')
        if p.startswith('/api/') or p in ('/admin','/owner','/owner.html'): add('Cache-Control','no-store')
        if p in ('/admin','/owner','/owner.html') or p.startswith('/api/'): add('X-Robots-Tag','noindex, nofollow')
        if self.https_trusted(): add('Strict-Transport-Security','max-age=31536000')
        super().end_headers()
    def list_directory(self,path):
        """SEC-07: no directory listings (e.g. /uploads/)."""
        self.send_error(404,'Not found'); return None
    def audit_download(self,what):
        try:
            who=(self.auth() or {})['username'] if self.auth() else 'unknown'
            with connect() as c: c.execute("INSERT INTO activity_log(entity_type,entity_id,action,details,created_at) VALUES('backup',0,?,?,?)",(what,'by '+who,now()))
        except Exception: pass
    # Rate limiting: read-only check, record, clear. Namespaced keys keep login and public-form buckets separate.
    def rl_blocked(self,key,limit,seconds):
        with connect() as c:
            r=c.execute('SELECT * FROM rate_limits WHERE k=?',(key,)).fetchone(); ts=int(datetime.now().timestamp())
            return bool(r and ts-r['window_start']<=seconds and r['count']>=limit)
    def rl_hit(self,key,seconds):
        with connect() as c:
            ts=int(datetime.now().timestamp()); r=c.execute('SELECT * FROM rate_limits WHERE k=?',(key,)).fetchone()
            if not r or ts-r['window_start']>seconds: c.execute('INSERT OR REPLACE INTO rate_limits VALUES(?,?,1)',(key,ts))
            else: c.execute('UPDATE rate_limits SET count=count+1 WHERE k=?',(key,))
    def rl_clear(self,key):
        with connect() as c: c.execute('DELETE FROM rate_limits WHERE k=?',(key,))
    def limited(self,key,limit=12,seconds=300):
        with connect() as c:
            ts=int(datetime.now().timestamp()); r=c.execute('SELECT * FROM rate_limits WHERE k=?',(key,)).fetchone()
            if not r or ts-r['window_start']>seconds: c.execute('INSERT OR REPLACE INTO rate_limits VALUES(?,?,1)',(key,ts)); return False
            if r['count']>=limit: return True
            c.execute('UPDATE rate_limits SET count=count+1 WHERE k=?',(key,)); return False
    def auth(self):
        token=''
        for x in self.headers.get('Cookie','').split(';'):
            if x.strip().startswith('mc_session='): token=x.strip().split('=',1)[1]
        if not token: return None
        with connect() as c: return c.execute('SELECT a.id,a.username FROM sessions s JOIN admins a ON a.id=s.admin_id WHERE s.token_hash=? AND s.expires_at>?',(hashlib.sha256(token.encode()).hexdigest(),now())).fetchone()
    def require(self):
        a=self.auth()
        if not a: send(self,401,{'error':'Please sign in to continue.'}); return None
        return a
    def do_OPTIONS(self): self.send_response(204); self.send_header('Allow','GET, POST, PATCH, OPTIONS'); self.end_headers()
    def do_GET(self):
        p=urlparse(self.path).path
        if p in ('/admin','/owner'): self.path='/owner.html'; p='/owner.html'
        if p in ('/giveaway','/christmas-giveaway'): self.path='/giveaway.html'; p='/giveaway.html'
        if p=='/api/health': return send(self,200,{'ok':True,'app':'Merry Crate Co.'})
        if p=='/api/giveaway/current':
            with connect() as c:
                row=c.execute("SELECT * FROM giveaway_campaigns WHERE status='Active' ORDER BY id DESC LIMIT 1").fetchone()
                if not row: return send(self,404,{'error':'No active giveaway campaign.'})
                campaign={k:row[k] for k in ['id','name','prize_description','start_at','close_at','announce_at','terms','status']}
                campaign['accepting_entries']=row['start_at']<=now()<=row['close_at']
                return send(self,200,{'campaign':campaign})
        if p=='/api/store':
            with connect() as c:
                all_settings={r['key']:r['value'] for r in c.execute('SELECT * FROM settings')}; s={k:all_settings.get(k,'') for k in ['brand_name','primary_colour','secondary_colour','currency','order_deadline','delivery_start','delivery_end','whatsapp_number','store_tagline','logo_url','coupon_percent','coupon_valid_days','storefront_announcement','storefront_offer_text','pass_intro','christmas_pass_terms','free_gift_conditions','corporate_offer_text','delivery_conditions']}; products=[dict(r) for r in c.execute('SELECT id,name,description,price,tag,image FROM products WHERE active=1 ORDER BY id')]
            return send(self,200,{'settings':s,'products':products,'messaging_mode':messaging.mode('WhatsApp')})
        if p.startswith('/api/admin/') or (p.startswith('/api/') and p!='/api/activity'):
            if not self.require(): return
        if p.startswith('/api/admin/followups'):
            try:
                q=parse_qs(urlparse(self.path).query)
                with connect() as c: result=followups.get(c,p,q)
                if result is not None: return send(self,200,result)
                return send(self,404,{'error':'Not found.'})
            except LookupError as e: return send(self,404,{'error':str(e)})
            except (ValueError,TypeError,sqlite3.Error) as e: return send(self,400,{'error':str(e)})
        if p.startswith('/api/admin/crm'):
            try:
                q=parse_qs(urlparse(self.path).query)
                with connect() as c: result=crm.get(c,p,q)
                if result is not None: return send(self,200,result)
            except LookupError as e: return send(self,404,{'error':str(e)})
            except (ValueError,TypeError,sqlite3.Error) as e: return send(self,400,{'error':str(e)})
        if p=='/api/admin/me': return send(self,200,{'user':self.auth()['username']})
        if p=='/api/admin/giveaways':
            with connect() as c:
                campaigns=[]
                for g in c.execute('SELECT * FROM giveaway_campaigns ORDER BY id DESC'):
                    x=dict(g); x['total_entries']=c.execute('SELECT COUNT(*) FROM giveaway_entries WHERE campaign_id=?',(g['id'],)).fetchone()[0]; x['eligible_entries']=c.execute("SELECT COUNT(*) FROM giveaway_entries WHERE campaign_id=? AND eligibility_status='Eligible' AND withdrawn_at=''",(g['id'],)).fetchone()[0]; x['draw']=dict(c.execute('SELECT * FROM giveaway_draws WHERE campaign_id=?',(g['id'],)).fetchone() or {})
                    x['draw_history']=[dict(h) for h in c.execute('SELECT * FROM giveaway_draw_history WHERE campaign_id=? ORDER BY id',(g['id'],))]
                    campaigns.append(x)
                return send(self,200,{'campaigns':campaigns})
        if p.startswith('/api/admin/giveaways/') and p.endswith('/entries'):
            try: gid=int(p.split('/')[-2])
            except ValueError: return send(self,400,{'error':'Invalid campaign.'})
            with connect() as c:
                rows=[dict(r) for r in c.execute('SELECT e.*,c.name customer_name,c.phone,l.status lead_status FROM giveaway_entries e JOIN customers c ON c.id=e.customer_id JOIN leads l ON l.id=e.lead_id WHERE e.campaign_id=? ORDER BY e.id DESC',(gid,))]
                return send(self,200,{'entries':rows})
        if p=='/api/admin/dashboard':
            with connect() as c:
                def one(sql,args=()): return c.execute(sql,args).fetchone()[0]
                data={'customers':one('SELECT COUNT(*) FROM customers WHERE is_demo=0'),'leads':one('SELECT COUNT(*) FROM leads WHERE is_demo=0')+one('SELECT COUNT(*) FROM corporate_leads WHERE is_demo=0'),'orders':one('SELECT COUNT(*) FROM orders WHERE is_demo=0'),'revenue':one("SELECT COALESCE(SUM(amount),0) FROM orders WHERE is_demo=0 AND status NOT IN ('Cancelled')"),'paid_revenue':one("SELECT COALESCE(SUM(amount),0) FROM orders WHERE is_demo=0 AND payment_status='Paid' AND status!='Cancelled'"),'pending_payments':one("SELECT COALESCE(SUM(amount),0) FROM orders WHERE is_demo=0 AND payment_status!='Paid' AND status!='Cancelled'"),'repeat_customers':one('SELECT COUNT(*) FROM (SELECT customer_id FROM orders WHERE is_demo=0 GROUP BY customer_id HAVING COUNT(*)>1)'),'aov':one('SELECT COALESCE(AVG(amount),0) FROM orders WHERE is_demo=0 AND status!=\'Cancelled\''),'unanswered':one("SELECT COUNT(*) FROM leads WHERE is_demo=0 AND status='New'"),'followups':one("SELECT COUNT(*) FROM leads WHERE is_demo=0 AND follow_up<=mc_today() AND follow_up!='' AND status NOT IN ('Converted','Lost','Not interested')"),'deliveries':one("SELECT COUNT(*) FROM orders WHERE is_demo=0 AND delivery_date=mc_today() AND status NOT IN ('Delivered','Cancelled')"),'demo_records':sum(one(f'SELECT COUNT(*) FROM {t} WHERE is_demo=1') for t in ['customers','leads','orders'])}
                data['recent_leads']=[dict(r) for r in c.execute('SELECT l.*,c.name,c.phone FROM leads l LEFT JOIN customers c ON c.id=l.customer_id WHERE l.is_demo=0 ORDER BY l.id DESC LIMIT 12')]; data['recent_orders']=[dict(r) for r in c.execute('SELECT o.*,c.name,c.phone FROM orders o LEFT JOIN customers c ON c.id=o.customer_id WHERE o.is_demo=0 ORDER BY o.id DESC LIMIT 12')]
            return send(self,200,data)
        if p=='/api/admin/leads':
            with connect() as c: rows=[dict(r) for r in c.execute('SELECT l.*,c.name,c.phone,c.email FROM leads l LEFT JOIN customers c ON c.id=l.customer_id WHERE l.is_demo=0 ORDER BY l.id DESC')]
            return send(self,200,{'leads':rows})
        if p=='/api/admin/orders':
            with connect() as c: rows=[dict(r) for r in c.execute('SELECT o.*,c.name,c.phone,c.email FROM orders o LEFT JOIN customers c ON c.id=o.customer_id WHERE o.is_demo=0 ORDER BY o.id DESC')]
            return send(self,200,{'orders':rows})
        if p=='/api/admin/customers':
            with connect() as c: rows=[dict(r) for r in c.execute('SELECT c.*, (SELECT COUNT(*) FROM orders o WHERE o.is_demo=0 AND o.customer_id=c.id) total_orders,(SELECT COALESCE(SUM(amount),0) FROM orders o WHERE o.is_demo=0 AND o.customer_id=c.id AND o.status!=\'Cancelled\') total_spending FROM customers c WHERE c.is_demo=0 ORDER BY c.id DESC')]
            return send(self,200,{'customers':rows})
        if p=='/api/admin/corporate':
            with connect() as c: rows=[dict(r) for r in c.execute('SELECT * FROM corporate_leads ORDER BY id DESC')]
            return send(self,200,{'corporate':rows})
        if p=='/api/admin/rewards':
            with connect() as c:
                rows=[dict(r) for r in c.execute('SELECT r.*,c.name,c.phone FROM rewards r LEFT JOIN customers c ON c.id=r.customer_id ORDER BY r.id DESC')]
                refs=[dict(r) for r in c.execute('SELECT r.*,c.name referrer_name,c.phone referrer_phone FROM referrals r LEFT JOIN customers c ON c.id=r.referrer_id ORDER BY r.id DESC')]
            return send(self,200,{'rewards':rows,'referrals':refs})
        if p=='/api/admin/settings':
            with connect() as c: s={r['key']:r['value'] for r in c.execute('SELECT * FROM settings')}; products=[dict(r) for r in c.execute('SELECT * FROM products ORDER BY id')]
            return send(self,200,{'settings':s,'products':products})
        if p=='/api/admin/shop-profiles':
            with connect() as c: rows=[dict(r) for r in c.execute('SELECT id,name,updated_at FROM shop_profiles ORDER BY name COLLATE NOCASE')]
            return send(self,200,{'profiles':rows})
        if p.startswith('/api/admin/shop-profiles/'):
            try: pid=int(p.rsplit('/',1)[1])
            except ValueError: return send(self,400,{'error':'Invalid profile id.'})
            with connect() as c: row=c.execute('SELECT id,name,payload_json,updated_at FROM shop_profiles WHERE id=?',(pid,)).fetchone()
            if not row: return send(self,404,{'error':'Profile not found.'})
            return send(self,200,{'profile':{'id':row['id'],'name':row['name'],'payload':json.loads(row['payload_json']),'updated_at':row['updated_at']}})
        if p=='/api/admin/messaging':
            with connect() as c: return send(self,200,messaging.status(c))
        if p=='/api/wa/webhook':
            q=parse_qs(urlparse(self.path).query); tok=os.environ.get('WA_VERIFY_TOKEN','')
            if tok and q.get('hub.verify_token',[''])[0]==tok and q.get('hub.mode',[''])[0]=='subscribe':
                ch=q.get('hub.challenge',[''])[0].encode(); self.send_response(200); self.send_header('Content-Type','text/plain'); self.send_header('Content-Length',str(len(ch))); self.end_headers(); self.wfile.write(ch); return
            return send(self,403,{'error':'Forbidden'})
        if p=='/api/admin/campaigns':
            with connect() as c:
                rows=[dict(r) for r in c.execute('SELECT * FROM campaigns ORDER BY id DESC')]; people=[dict(r) for r in c.execute("SELECT id,name,phone,email,birthday,anniversary,marketing_consent FROM customers WHERE is_demo=0 AND marketing_consent=1 ORDER BY name")]
                upcoming=[]
                today=messaging.today()
                for r in c.execute("SELECT id,name,phone,email,birthday,anniversary,occasion,occasion_date FROM customers WHERE is_demo=0 AND marketing_consent=1"):
                    for field,label,recurring in [('birthday','Birthday',True),('anniversary','Anniversary',True),('occasion_date',('Custom: '+(r['occasion'] or 'Special occasion')),False)]:
                        raw=r[field] or ''
                        try:
                            dt=date.fromisoformat(raw)
                            if recurring:
                                nxt=dt.replace(year=today.year)
                                if nxt<today: nxt=nxt.replace(year=today.year+1)
                            else:
                                nxt=dt
                            if 0 <= (nxt-today).days <= 30:
                                upcoming.append({'id':r['id'],'name':r['name'],'phone':r['phone'],'email':r['email'],'occasion':label,'date':nxt.isoformat(),'days':(nxt-today).days})
                        except (TypeError,ValueError): pass
            return send(self,200,{'campaigns':rows,'customers':people,'upcoming':sorted(upcoming,key=lambda x:x['date'])})
        if p=='/api/admin/results':
            with connect() as c:
                # Correct per-source aggregates calculated independently to avoid join multiplication.
                names={r['source'] for r in c.execute('SELECT source FROM leads WHERE is_demo=0 UNION SELECT source FROM corporate_leads WHERE is_demo=0 UNION SELECT source FROM orders WHERE is_demo=0')}; sources=[]
                for s in names:
                    leads=c.execute('SELECT (SELECT COUNT(*) FROM leads WHERE is_demo=0 AND source=?)+(SELECT COUNT(*) FROM corporate_leads WHERE is_demo=0 AND source=?)',(s,s)).fetchone()[0]; orders=c.execute("SELECT COUNT(*) FROM orders WHERE is_demo=0 AND source=? AND status!='Cancelled'",(s,)).fetchone()[0]; rev=c.execute("SELECT COALESCE(SUM(amount),0) FROM orders WHERE is_demo=0 AND source=? AND status!='Cancelled'",(s,)).fetchone()[0]; sources.append({'source':s,'leads':leads,'orders':orders,'revenue':rev,'conversion':round(orders/leads*100,1) if leads else 0})
                spend=[dict(r) for r in c.execute('SELECT * FROM spend ORDER BY spend_date DESC')]; total_spend=sum(x['amount'] for x in spend); paid=c.execute("SELECT COALESCE(SUM(amount),0) FROM orders WHERE is_demo=0 AND payment_status='Paid' AND status!='Cancelled'").fetchone()[0]; settings={r['key']:r['value'] for r in c.execute('SELECT * FROM settings')}; pct=float(settings.get('commission_percent','0') or 0); basis=paid if settings.get('commission_basis')=='paid_revenue' else c.execute("SELECT COALESCE(SUM(amount),0) FROM orders WHERE is_demo=0 AND status IN ('Confirmed','Preparing','Ready for delivery','Delivered')").fetchone()[0]
            return send(self,200,{'sources':sources,'spend':spend,'ad_spend':total_spend,'paid_revenue':paid,'cpl':round(total_spend/sum(x['leads'] for x in sources),2) if sum(x['leads'] for x in sources) else 0,'cpo':round(total_spend/sum(x['orders'] for x in sources),2) if sum(x['orders'] for x in sources) else 0,'commission':round(basis*pct/100,2),'commission_basis':settings.get('commission_basis'),'commission_rate':pct})
        if p=='/api/admin/actions':
            with connect() as c:
                leads=[dict(r) for r in c.execute("SELECT l.id,l.status,l.follow_up,c.name,c.phone,l.offer FROM leads l LEFT JOIN customers c ON c.id=l.customer_id WHERE l.is_demo=0 AND (l.status='New' OR (l.follow_up!='' AND l.follow_up<=mc_today() AND l.status NOT IN ('Converted','Lost','Not interested'))) ORDER BY l.follow_up LIMIT 40")]; orders=[dict(r) for r in c.execute("SELECT o.id,o.order_code,o.status,o.payment_status,o.delivery_date,o.amount,c.name,c.phone FROM orders o LEFT JOIN customers c ON c.id=o.customer_id WHERE o.is_demo=0 AND (o.status IN ('New','Contacted','Confirmed','Paid','Preparing','Ready for delivery') OR o.payment_status!='Paid') ORDER BY o.id DESC LIMIT 40")]; dates=[dict(r) for r in c.execute("SELECT name,phone,occasion,occasion_date FROM customers WHERE is_demo=0 AND occasion_date!='' ORDER BY occasion_date LIMIT 30")]
            return send(self,200,{'leads':leads,'orders':orders,'occasions':dates})
        if p=='/api/admin/report':
            day=parse_qs(urlparse(self.path).query).get('date',[messaging.today().isoformat()])[0]
            with connect() as c:
                def n(sql): return c.execute(sql,(day,) if '?' in sql else ()).fetchone()[0]
                data={'date':day,'leads':n('SELECT COUNT(*) FROM leads WHERE is_demo=0 AND date(created_at)=?')+n('SELECT COUNT(*) FROM corporate_leads WHERE is_demo=0 AND date(created_at)=?'),'orders':n('SELECT COUNT(*) FROM orders WHERE is_demo=0 AND date(created_at)=?'),'revenue':n("SELECT COALESCE(SUM(amount),0) FROM orders WHERE is_demo=0 AND date(created_at)=? AND status!='Cancelled'"),'payments':n("SELECT COALESCE(SUM(amount),0) FROM orders WHERE is_demo=0 AND date(updated_at)=? AND payment_status='Paid'"),'pending':n("SELECT COALESCE(SUM(amount),0) FROM orders WHERE is_demo=0 AND payment_status!='Paid' AND status!='Cancelled'"),'followups':n("SELECT COUNT(*) FROM leads WHERE is_demo=0 AND follow_up<=? AND follow_up!='' AND status NOT IN ('Converted','Lost','Not interested')"),'actions':n("SELECT COUNT(*) FROM orders WHERE is_demo=0 AND status IN ('New','Contacted','Confirmed','Paid','Preparing','Ready for delivery')"),'top_source':c.execute('SELECT source,COUNT(*) n FROM (SELECT source FROM leads WHERE is_demo=0 AND date(created_at)=? UNION ALL SELECT source FROM corporate_leads WHERE is_demo=0 AND date(created_at)=?) GROUP BY source ORDER BY n DESC LIMIT 1',(day,day)).fetchone()}
            data['top_source']=data['top_source']['source'] if data['top_source'] else 'No leads'; return send(self,200,data)
        if p=='/api/admin/export':
            self.audit_download('Customer CSV exported')
            with connect() as c: rows=c.execute('SELECT name,phone,email,source,campaign,marketing_consent,consent_at,vip,birthday,anniversary,occasion,occasion_date,created_at FROM customers WHERE is_demo=0 ORDER BY id').fetchall()
            out=io.StringIO(); w=csv.writer(out); w.writerow(rows[0].keys() if rows else ['name','phone']); [csv_row(w,list(r)) for r in rows]; b=out.getvalue().encode('utf-8-sig'); self.send_response(200); self.send_header('Content-Type','text/csv'); self.send_header('Content-Disposition','attachment; filename="merry-crate-customers.csv"'); self.send_header('Content-Length',str(len(b))); self.end_headers(); self.wfile.write(b); return
        if p.startswith('/api/admin/export/'):
            typ=p.rsplit('/',1)[1]
            specs={'leads':('SELECT l.id,c.name,c.phone,c.email,l.offer,l.note,l.status,l.source,l.campaign,l.follow_up,l.created_at FROM leads l LEFT JOIN customers c ON c.id=l.customer_id WHERE l.is_demo=0 ORDER BY l.id DESC','merry-crate-leads.csv'),
                   'orders':('SELECT o.id,o.order_code,c.name,c.phone,o.offer,o.quantity,o.amount,o.delivery_date,o.status,o.payment_status,o.source,o.campaign,o.created_at FROM orders o LEFT JOIN customers c ON c.id=o.customer_id WHERE o.is_demo=0 ORDER BY o.id DESC','merry-crate-orders.csv'),
                   'corporate':('SELECT company,contact,phone,email,quantity,budget,delivery_date,location,status,source,campaign,created_at FROM corporate_leads ORDER BY id DESC','merry-crate-corporate.csv'),
                   'products':('SELECT id,name,description,price,tag,active,image FROM products ORDER BY id','merry-crate-products.csv'),
                   'customers':('SELECT name,phone,email,source,campaign,marketing_consent,consent_at,vip,birthday,anniversary,occasion,occasion_date,notes,created_at FROM customers WHERE is_demo=0 ORDER BY id','merry-crate-customers.csv')}
            if typ not in specs: return send(self,404,{'error':'Unknown export type.'})
            self.audit_download('CSV exported: '+typ)
            q=parse_qs(urlparse(self.path).query); date_from=(q.get('from') or [''])[0]; date_to=(q.get('to') or [''])[0]
            sql=specs[typ][0]; args=[]
            if typ in ('customers','leads','orders','corporate') and (date_from or date_to):
                sql=f"SELECT * FROM ({sql}) AS export_rows WHERE 1=1"
                if date_from: sql+=" AND date(created_at)>=date(?)"; args.append(date_from)
                if date_to: sql+=" AND date(created_at)<=date(?)"; args.append(date_to)
                sql+=" ORDER BY created_at DESC"
            with connect() as c: rows=c.execute(sql,args).fetchall()
            out=io.StringIO(); w=csv.writer(out); w.writerow(rows[0].keys() if rows else ['No records']); [csv_row(w,list(r)) for r in rows]; b=out.getvalue().encode('utf-8-sig')
            self.send_response(200); self.send_header('Content-Type','text/csv; charset=utf-8'); self.send_header('Content-Disposition',f'attachment; filename="{specs[typ][1]}"'); self.send_header('Content-Length',str(len(b))); self.end_headers(); self.wfile.write(b); return
        if p=='/api/admin/export-all':
            self.audit_download('Full JSON export downloaded')
            with connect() as c:
                tables=['customers','leads','orders','corporate_leads','products','campaigns','rewards','referrals','reviews','spend','activity_log','crm_followups','crm_interactions','crm_activity','crm_segment_settings','crm_timeline_events','giveaway_campaigns','giveaway_entries','giveaway_draws','giveaway_draw_history','giveaway_audit','fu_messages','fu_consent_audit','fu_festivals']
                payload={'exported_at':now(),'format_version':1,'backup_type':'merry-crate-owner-backup','data':{}}
                for t in tables:
                    payload['data'][t]=[dict(r) for r in c.execute(f'SELECT * FROM {t}'+(' WHERE is_demo=0' if t in ('customers','leads','orders') else '')+(' ORDER BY key' if t=='crm_segment_settings' else ' ORDER BY id'))]
                payload['settings']={r['key']:r['value'] for r in c.execute('SELECT * FROM settings') if r['key'] not in RESTORE_SKIP_SETTINGS}
            b=json.dumps(payload,ensure_ascii=False,indent=2).encode('utf-8')
            self.send_response(200); self.send_header('Content-Type','application/json; charset=utf-8'); self.send_header('Content-Disposition','attachment; filename="merry-crate-business-export.json"'); self.send_header('Content-Length',str(len(b))); self.end_headers(); self.wfile.write(b); return
        if p=='/api/admin/backup':
            self.audit_download('Config backup downloaded')
            with connect() as c:
                prods=[dict(r) for r in c.execute('SELECT * FROM products')]; payload={'backup_type':'merry-crate-owner-backup','version':1,'format_version':1,'created_at':now(),'settings':{r['key']:r['value'] for r in c.execute('SELECT * FROM settings') if r['key'] not in RESTORE_SKIP_SETTINGS},'products':prods,'data':{'products':prods}}   # BR-03: restorable by /api/admin/restore
            b=json.dumps(payload,ensure_ascii=False,indent=2).encode('utf-8')
            self.send_response(200); self.send_header('Content-Type','application/json'); self.send_header('Content-Disposition','attachment; filename="merry-crate-config-backup.json"'); self.send_header('Content-Length',str(len(b))); self.end_headers(); self.wfile.write(b); return
        if p=='/api/admin/activity':
            q=parse_qs(urlparse(self.path).query)
            try: cid=int((q.get('customer_id') or ['0'])[0] or 0)
            except (TypeError,ValueError): return send(self,400,{'error':'Invalid customer id.'})
            with connect() as c:
                rows=[dict(r) for r in c.execute('SELECT * FROM activity_log WHERE entity_type=? AND entity_id=? ORDER BY id DESC LIMIT 100',('customer',cid))]
                customer=c.execute('SELECT * FROM customers WHERE id=? AND is_demo=0',(cid,)).fetchone()
                leads=[dict(r) for r in c.execute('SELECT * FROM leads WHERE customer_id=? ORDER BY id DESC',(cid,))]
                orders=[dict(r) for r in c.execute('SELECT * FROM orders WHERE customer_id=? ORDER BY id DESC',(cid,))]
                rewards=[dict(r) for r in c.execute('SELECT id,code,reward_type,reward_value,expires_at,redeemed,redeemed_at,created_at FROM rewards WHERE customer_id=? ORDER BY id DESC',(cid,))]
            if not customer: return send(self,404,{'error':'Customer not found.'})
            return send(self,200,{'customer':dict(customer),'activity':rows,'leads':leads,'orders':orders,'rewards':rewards})
        if p=='/api/admin/rewards/validate':
            code=parse_qs(urlparse(self.path).query).get('code',[''])[0].upper()
            with connect() as c: r=c.execute('SELECT r.*,c.name FROM rewards r LEFT JOIN customers c ON c.id=r.customer_id WHERE r.code=?',(code,)).fetchone()
            if not r: return send(self,404,{'valid':False,'error':'Code not found.'})
            expired=bool(r['expires_at'] and r['expires_at']<messaging.today().isoformat()); return send(self,200,{'valid':not r['redeemed'] and not expired,'expired':expired,'reward':dict(r)})
        return super().do_GET()
    def do_POST(self):
        p=urlparse(self.path).path
        try: d=self.body()
        except Exception as e: return send(self,400,{'error':str(e)})
        if p.startswith('/api/admin/followups'):
            actor=self.require()
            if not actor: return
            try:
                with connect() as c:
                    try: result=followups.post(c,p,d,actor['id'])
                    except followups.Conflict as e:
                        c.commit(); return send(self,409,{'error':str(e)})
                if result is not None: return send(self,200,result)
                return send(self,404,{'error':'Not found.'})
            except LookupError as e: return send(self,404,{'error':str(e)})
            except (ValueError,TypeError,sqlite3.Error) as e: return send(self,400,{'error':str(e)})
            except Exception:
                log.exception('Unhandled error in POST %s',p); return send(self,500,{'error':'Smart Follow-ups request could not be completed.'})
        if p=='/api/activity' or p.startswith('/api/admin/crm/'):
            if p.startswith('/api/admin/'):
                actor=self.require()
                if not actor:return
            else: actor=None
            try:
                with connect() as c:
                    result=crm.post(c,p,d,actor['id'] if actor else None)
                if result is not None:return send(self,201 if p.endswith('/followups') or p.endswith('/interactions') or p.endswith('/reactivation') else 200,result)
            except LookupError as e:return send(self,404,{'error':str(e)})
            except (ValueError,TypeError,sqlite3.IntegrityError) as e:return send(self,400,{'error':str(e)})
            except Exception:
                log.exception('Unhandled error in POST %s',p); return send(self,500,{'error':'CRM request could not be completed.'})
        if p=='/api/giveaway/register':
            if self.limited('pub:'+self.ip()+'/api/giveaway/register',12,600): return send(self,429,{'error':'Too many entries from this connection. Please try again later.'})
            name=clean(d.get('name'),120); phone=clean(d.get('phone'),30)
            if not name or len(name)<2 or not re.fullmatch(r"[\w][\w .'-]{1,118}",name,re.UNICODE): return send(self,400,{'error':'Enter your full name.'})
            if not valid_phone(phone) or not messaging.norm(phone): return send(self,400,{'error':'Enter a valid WhatsApp/mobile number.'})
            if d.get('service_consent') is not True: return send(self,400,{'error':'Consent is required to administer the giveaway.'})
            raw_source=re.sub(r'[^a-z0-9_ .-]','',clean(d.get('source'),80).lower())
            allowed_sources={'instagram_reel':'Instagram Reel','instagram_ad':'Instagram Ad','facebook_ad':'Facebook Ad','instagram':'Instagram','facebook':'Facebook'}
            source=allowed_sources.get(raw_source,'Social / Direct')
            with connect() as c:
                campaign=c.execute("SELECT * FROM giveaway_campaigns WHERE status='Active' ORDER BY id DESC LIMIT 1").fetchone()
                if not campaign: return send(self,410,{'error':'This giveaway is not currently accepting entries.'})
                current=now()
                if current < campaign['start_at'] or current > campaign['close_at']: return send(self,410,{'error':'This giveaway is not currently accepting entries.'})
                normalized=messaging.norm(phone)
                if c.execute('SELECT id FROM giveaway_entries WHERE campaign_id=? AND phone_normalized=?',(campaign['id'],normalized)).fetchone(): return send(self,409,{'error':'This WhatsApp number has already entered this campaign.'})
                customer=customer_by_phone(c,phone)
                if customer:
                    cid=customer['id']
                    # FU-03: entry consent never creates service/promotional consent. Only the separate optional promotional box can, and only for
                    # customers who are not already opted in / opted out; the change is audited.
                    if d.get('marketing_consent') is True and not int(customer['marketing_consent'] or 0) and not customer['opted_out']:
                        c.execute('UPDATE customers SET marketing_consent=1,consent_at=? WHERE id=?',(current,cid))
                        followups.audit_consent(c,cid,'marketing_consent','0','1','Giveaway optional promotional opt-in','Ticked the optional promotional box on the giveaway entry form',None,current)
                else:
                    cur=c.execute('INSERT INTO customers(name,phone,source,campaign,marketing_consent,consent_at,service_consent_at,created_at,last_interaction) VALUES(?,?,?,?,?,?,?,?,?)',
                                  (name,phone,source,campaign['name'],1 if d.get('marketing_consent') is True else 0,current if d.get('marketing_consent') is True else '','',current,current)); cid=cur.lastrowid
                marketing=1 if d.get('marketing_consent') is True else 0
                lead=c.execute('INSERT INTO leads(customer_id,offer,note,status,source,campaign,follow_up,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?)',
                               (cid,'Christmas Cake Giveaway','Giveaway participant · Campaign #'+str(campaign['id']),'New','Christmas Giveaway · '+source,campaign['name'],'',current,current))
                cur=c.execute('INSERT INTO giveaway_entries(campaign_id,customer_id,lead_id,full_name,phone_normalized,source,source_raw,registered_at,service_consent,service_consent_at,marketing_consent,marketing_consent_at) VALUES(?,?,?,?,?,?,?,?,1,?,?,?)',
                              (campaign['id'],cid,lead.lastrowid,name,normalized,source,raw_source,current,current,marketing,current if marketing else ''))
                c.execute('UPDATE leads SET giveaway_campaign_id=?,giveaway_entry_id=? WHERE id=?',(campaign['id'],cur.lastrowid,lead.lastrowid))
                c.execute("INSERT INTO activity_log(entity_type,entity_id,action,details,created_at) VALUES('customer',?,?,?,?)",(cid,'Giveaway entry',campaign['name']+' · '+source,current))
                c.commit()
                return send(self,201,{'ok':True,'entry_id':cur.lastrowid,'message':"You're officially entered! Your Christmas Cake Giveaway entry has been received. One lucky winner will be selected after the campaign closes. Good luck!"})
        if p in ['/api/enquiry','/api/order','/api/gift','/api/corporate','/api/referral','/api/review'] and d.get('service_consent') is not True: return send(self,400,{'error':'Please agree to the use of your details to process this request.'})
        if p in ['/api/enquiry','/api/order','/api/gift','/api/corporate','/api/referral','/api/review'] and self.limited('pub:'+self.ip()+p,10): return send(self,429,{'error':'Too many attempts. Please try again shortly.'})
        if p=='/api/admin/login':
            uname=clean(d.get('username'),80); ip_=self.ip(); k_user='login:'+uname.lower()+'|'+ip_; k_ip='login-ip:'+ip_
            # Only FAILED attempts count. Per username+IP (8 / 10 min) plus a wider per-IP ceiling (40 / 10 min) against username spraying.
            if self.rl_blocked(k_user,8,600) or self.rl_blocked(k_ip,40,600): return send(self,429,{'error':'Too many login attempts. Wait before trying again.'})
            with connect() as c:
                a=c.execute('SELECT * FROM admins WHERE username=?',(uname,)).fetchone()
                if not a or not pw_ok(clean(d.get('password'),200),a['password_hash']):
                    self.rl_hit(k_user,600); self.rl_hit(k_ip,600)
                    return send(self,401,{'error':'Invalid username or password.'})
                self.rl_clear(k_user)
                token=secrets.token_urlsafe(32); c.execute('INSERT INTO sessions VALUES(?,?,?,?)',(hashlib.sha256(token.encode()).hexdigest(),a['id'],(messaging.now_dt().replace(tzinfo=None)+timedelta(hours=12)).isoformat(timespec='seconds'),now()))
            return send(self,200,{'ok':True},{'Set-Cookie':f'mc_session={token}; HttpOnly; SameSite=Strict; Path=/; Max-Age=43200'+('; Secure' if (COOKIE_SECURE or self.https_trusted()) else '')})
        if p=='/api/admin/reset-password':
            # Temporary recovery route: requires both a deployment toggle and the private setup token.
            if os.environ.get('MERRY_PASSWORD_RESET_ENABLED')!='1': return send(self,404,{'error':'Password recovery is disabled.'})
            with connect() as c:
                if c.execute("SELECT value FROM settings WHERE key='password_reset_used'").fetchone(): return send(self,403,{'error':'Recovery has already been used. Disable the recovery environment variable.'})
            if not os.environ.get('MERRY_SETUP_TOKEN') or not hmac.compare_digest(clean(d.get('setup_token'),200),os.environ['MERRY_SETUP_TOKEN']): return send(self,403,{'error':'Invalid recovery token.'})
            username=clean(d.get('username'),80); password=clean(d.get('password'),200)
            if not re.fullmatch(r'[A-Za-z0-9_.-]{3,80}',username) or len(password)<12: return send(self,400,{'error':'Username must be 3+ characters; password must be at least 12 characters.'})
            with connect() as c:
                a=c.execute('SELECT id FROM admins WHERE username=?',(username,)).fetchone()
                if not a: return send(self,404,{'error':'Administrator not found.'})
                c.execute('UPDATE admins SET password_hash=? WHERE username=?',(pw_hash(password),username))
                c.execute("INSERT INTO settings(key,value) VALUES('password_reset_used','1') ON CONFLICT(key) DO UPDATE SET value='1'")
            return send(self,200,{'ok':True,'message':'Password changed. Disable MERRY_PASSWORD_RESET_ENABLED now.'})
        if p=='/api/admin/setup':
            if not os.environ.get('MERRY_SETUP_TOKEN') or not hmac.compare_digest(clean(d.get('setup_token'),200),os.environ['MERRY_SETUP_TOKEN']): return send(self,403,{'error':'Set MERRY_SETUP_TOKEN in your environment before first-admin setup.'})
            username=clean(d.get('username'),80); password=clean(d.get('password'),200)
            if not re.fullmatch(r'[A-Za-z0-9_.-]{3,80}',username) or len(password)<12: return send(self,400,{'error':'Username must be 3+ characters; password must be at least 12 characters.'})
            with connect() as c:
                if c.execute('SELECT COUNT(*) FROM admins').fetchone()[0]: return send(self,409,{'error':'An administrator already exists. Use the admin account.'})
                c.execute('INSERT INTO admins(username,password_hash,created_at) VALUES(?,?,?)',(username,pw_hash(password),now()))
            return send(self,201,{'ok':True})
        if p=='/api/wa/webhook':
            tok=os.environ.get('WA_VERIFY_TOKEN',''); q=parse_qs(urlparse(self.path).query)
            if not tok or q.get('k',[''])[0]!=tok: return send(self,403,{'error':'Forbidden'})
            return send(self,200,{'ok':True,'opted_out':messaging.webhook_optout(connect,d)})
        if p=='/api/admin/upload' and not self.require(): return
        if p.startswith('/api/admin/') and not self.require(): return
        try:
            with connect() as c:
                if p=='/api/admin/giveaways/campaign':
                    actor=self.auth()
                    if not actor: return send(self,401,{'error':'Please sign in to continue.'})
                    name=clean(d.get('name'),160); prize=clean(d.get('prize_description'),500); start=clean(d.get('start_at'),20); close=clean(d.get('close_at'),20); announce=clean(d.get('announce_at'),20); terms=clean(d.get('terms'),3000)
                    try:
                        for value in (start,close,announce): datetime.fromisoformat(value)
                    except ValueError: return send(self,400,{'error':'Enter valid campaign start, closing and announcement dates.'})
                    if not name or not prize or start>=close or announce<close: return send(self,400,{'error':'Check campaign name, prize, closing date and announcement date.'})
                    gid=d.get('id')
                    if gid:
                        existing=c.execute('SELECT * FROM giveaway_campaigns WHERE id=?',(int(gid),)).fetchone()
                        if not existing: return send(self,404,{'error':'Campaign not found.'})
                        if c.execute('SELECT 1 FROM giveaway_draws WHERE campaign_id=?',(gid,)).fetchone(): return send(self,409,{'error':'A drawn campaign is locked. Create a new campaign rather than editing its dates or prize.'})
                        c.execute('UPDATE giveaway_campaigns SET name=?,prize_description=?,start_at=?,close_at=?,announce_at=?,terms=?,updated_at=? WHERE id=?',(name,prize,start,close,announce,terms or existing['terms'],now(),int(gid)))
                        action='campaign_updated'
                    else:
                        cur=c.execute("INSERT INTO giveaway_campaigns(name,prize_description,start_at,close_at,announce_at,status,terms,created_at,updated_at) VALUES(?,?,?,?,?,'Active',?,?,?)",(name,prize,start,close,announce,terms or 'One entry per person per campaign. One eligible winner will be selected randomly.',now(),now())); gid=cur.lastrowid; action='campaign_created'
                    c.execute('INSERT INTO giveaway_audit(campaign_id,action,actor_admin_id,details_json,created_at) VALUES(?,?,?,?,?)',(int(gid),action,actor['id'],json.dumps({'name':name,'prize_description':prize,'start_at':start,'close_at':close,'announce_at':announce}),now()))
                    c.commit()
                    return send(self,200,{'ok':True,'campaign_id':int(gid)})
                if p=='/api/admin/giveaways/draw':
                    actor=self.auth()
                    if not actor: return send(self,401,{'error':'Please sign in to continue.'})
                    gid=int(d.get('campaign_id') or 0); g=c.execute('SELECT * FROM giveaway_campaigns WHERE id=?',(gid,)).fetchone()
                    if not g: return send(self,404,{'error':'Campaign not found.'})
                    if now()<=g['close_at']: return send(self,409,{'error':'The draw is locked until the campaign closing date and time has passed.'})
                    if c.execute('SELECT 1 FROM giveaway_draws WHERE campaign_id=?',(gid,)).fetchone(): return send(self,409,{'error':'This campaign already has a recorded winner. A second draw is blocked.'})
                    eligible=c.execute("SELECT * FROM giveaway_entries WHERE campaign_id=? AND eligibility_status='Eligible' AND withdrawn_at='' ORDER BY id",(gid,)).fetchall()
                    if not eligible: return send(self,409,{'error':'There are no eligible entries to draw from.'})
                    winner=eligible[secrets.randbelow(len(eligible))]
                    cur=c.execute('INSERT INTO giveaway_draws(campaign_id,entry_id,customer_id,lead_id,eligible_count,drawn_at,winner_name_snapshot) VALUES(?,?,?,?,?,?,?)',(gid,winner['id'],winner['customer_id'],winner['lead_id'],len(eligible),now(),winner['full_name']))
                    c.execute("INSERT INTO giveaway_draw_history(campaign_id,entry_id,customer_id,lead_id,eligible_count,action,actor_admin_id,drawn_at,winner_name_snapshot) VALUES(?,?,?,?,?,'winner_drawn',?,?,?)",(gid,winner['id'],winner['customer_id'],winner['lead_id'],len(eligible),actor['id'],now(),winner['full_name']))
                    c.execute('INSERT INTO giveaway_audit(campaign_id,action,actor_admin_id,details_json,created_at) VALUES(?,?,?,?,?)',(gid,'winner_drawn',actor['id'],json.dumps({'draw_id':cur.lastrowid,'entry_id':winner['id'],'customer_id':winner['customer_id'],'lead_id':winner['lead_id'],'eligible_count':len(eligible)}),now()))
                    c.commit()
                    return send(self,200,{'ok':True,'draw_id':cur.lastrowid,'winner':{'name':winner['full_name'],'customer_id':winner['customer_id'],'lead_id':winner['lead_id'],'phone':c.execute('SELECT phone FROM customers WHERE id=?',(winner['customer_id'],)).fetchone()['phone'],'eligible_count':len(eligible)}})
                if p=='/api/admin/giveaways/correct-winner':
                    actor=self.auth()
                    if not actor: return send(self,401,{'error':'Please sign in to continue.'})
                    gid=int(d.get('campaign_id') or 0); eid=int(d.get('entry_id') or 0)
                    if d.get('confirmation')!='CONFIRM WINNER CORRECTION': return send(self,400,{'error':'Type CONFIRM WINNER CORRECTION to authorize this change.'})
                    if not clean(d.get('reason'),500): return send(self,400,{'error':'A correction reason is required.'})
                    current=c.execute('SELECT * FROM giveaway_draws WHERE campaign_id=?',(gid,)).fetchone()
                    replacement=c.execute("SELECT * FROM giveaway_entries WHERE id=? AND campaign_id=? AND eligibility_status='Eligible' AND withdrawn_at=''",(eid,gid)).fetchone()
                    if not current or not replacement: return send(self,404,{'error':'Existing draw or eligible replacement entry not found.'})
                    if replacement['id']==current['entry_id']: return send(self,400,{'error':'The selected entry is already the recorded winner.'})
                    previous={'entry_id':current['entry_id'],'customer_id':current['customer_id'],'lead_id':current['lead_id'],'winner_name':current['winner_name_snapshot'],'drawn_at':current['drawn_at']}
                    c.execute("INSERT INTO giveaway_draw_history(campaign_id,entry_id,customer_id,lead_id,eligible_count,action,actor_admin_id,drawn_at,winner_name_snapshot) VALUES(?,?,?,?,?,'winner_corrected',?,?,?)",(gid,replacement['id'],replacement['customer_id'],replacement['lead_id'],current['eligible_count'],actor['id'],now(),replacement['full_name']))
                    original_history=c.execute("SELECT id FROM giveaway_draw_history WHERE campaign_id=? AND action='winner_drawn' ORDER BY id LIMIT 1",(gid,)).fetchone()
                    c.execute('UPDATE giveaway_draws SET entry_id=?,customer_id=?,lead_id=?,drawn_at=?,winner_name_snapshot=?,correction_of=? WHERE id=?',(replacement['id'],replacement['customer_id'],replacement['lead_id'],now(),replacement['full_name'],original_history['id'] if original_history else None,current['id']))
                    c.execute('INSERT INTO giveaway_audit(campaign_id,action,actor_admin_id,details_json,created_at) VALUES(?,?,?,?,?)',(gid,'winner_corrected',actor['id'],json.dumps({'previous':previous,'replacement_entry_id':replacement['id'],'replacement_customer_id':replacement['customer_id'],'replacement_lead_id':replacement['lead_id'],'reason':clean(d.get('reason'),500)}),now()))
                    c.commit()
                    return send(self,200,{'ok':True,'winner_name':replacement['full_name'],'history_preserved':True})
                if p=='/api/admin/giveaways/eligibility':
                    actor=self.auth()
                    if not actor: return send(self,401,{'error':'Please sign in to continue.'})
                    eid=int(d.get('entry_id') or 0); status=clean(d.get('status'),20); reason=clean(d.get('reason'),500)
                    if status not in ('Eligible','Ineligible','Withdrawn'): return send(self,400,{'error':'Invalid eligibility status.'})
                    row=c.execute('SELECT campaign_id FROM giveaway_entries WHERE id=?',(eid,)).fetchone()
                    if not row: return send(self,404,{'error':'Entry not found.'})
                    if c.execute('SELECT 1 FROM giveaway_draws WHERE campaign_id=?',(row['campaign_id'],)).fetchone(): return send(self,409,{'error':'Entries are locked after the draw.'})
                    c.execute('UPDATE giveaway_entries SET eligibility_status=?,eligibility_reason=?,withdrawn_at=? WHERE id=?',(status,reason,now() if status=='Withdrawn' else '',eid))
                    c.execute('INSERT INTO giveaway_audit(campaign_id,action,actor_admin_id,details_json,created_at) VALUES(?,?,?,?,?)',(row['campaign_id'],'eligibility_changed',actor['id'],json.dumps({'entry_id':eid,'status':status,'reason':reason}),now()))
                    c.commit()
                    return send(self,200,{'ok':True})
                if p=='/api/coupon/validate':
                    if self.limited('pub:'+self.ip()+'/api/coupon/validate',30): return send(self,429,{'error':'Too many coupon checks. Please wait a moment.'})
                    code=clean(d.get('code'),40).upper(); phone=clean(d.get('phone'),30)
                    customer=customer_by_phone(c,phone)
                    # Unknown phone is treated exactly like a phone that does not own the code (no customer enumeration).
                    valid,detail=messaging.check_coupon(c,code,customer['id'] if customer else -1)
                    if not valid: return send(self,400,{'error':detail})
                    reward=c.execute('SELECT expires_at FROM rewards WHERE code=?',(code,)).fetchone()
                    return send(self,200,{'valid':True,'discount_percent':float(detail),'expires_at':reward['expires_at']})
                if p=='/api/admin/restore':
                    if d.get('backup_type')!='merry-crate-owner-backup' or not isinstance(d.get('data'),dict): return send(self,400,{'error':'This is not a valid Merry Crate backup.'})
                    allowed={'customers','leads','orders','corporate_leads','products','campaigns','rewards','referrals','reviews','spend','activity_log','crm_followups','crm_interactions','crm_activity','crm_segment_settings','crm_timeline_events','giveaway_campaigns','giveaway_entries','giveaway_draws','giveaway_draw_history','giveaway_audit','fu_messages','fu_consent_audit','fu_festivals'}
                    data=d['data']; maps={'customers':{},'leads':{},'corporate_leads':{},'giveaway_campaigns':{},'giveaway_entries':{},'giveaway_draws':{}}
                    # BR-01: validate every settings value BEFORE writing anything. BR-02: restore is all-or-nothing (savepoint + rollback).
                    try: restore_settings=validate_restore_settings(d.get('settings'))
                    except ValueError as e: return send(self,400,{'error':'Backup rejected: '+str(e)})
                    c.execute('SAVEPOINT restore_backup')
                    try:
                        # Restore parent records first and preserve their source IDs where possible.
                        for table in ['customers','leads','corporate_leads']:
                            valid_cols=columns(c,table)
                            for rec in data.get(table,[]) if isinstance(data.get(table,[]),list) else []:
                                if not isinstance(rec,dict): continue
                                old_id=rec.get('id'); row=None
                                if table=='customers' and rec.get('phone'):
                                    row=c.execute('SELECT id FROM customers WHERE phone=?',(clean(rec.get('phone'),30),)).fetchone()
                                elif table=='leads' and rec.get('customer_id'):
                                    mapped=maps['customers'].get(rec.get('customer_id'),rec.get('customer_id'))
                                    row=c.execute('SELECT id FROM leads WHERE customer_id=? AND offer=? AND created_at=?',(mapped,rec.get('offer'),rec.get('created_at'))).fetchone()
                                elif table=='corporate_leads' and rec.get('phone'):
                                    row=c.execute('SELECT id FROM corporate_leads WHERE phone=? AND company=? AND created_at=?',(rec.get('phone'),rec.get('company'),rec.get('created_at'))).fetchone()
                                if row:
                                    if old_id is not None: maps[table][old_id]=row['id']
                                    continue
                                clean_rec={k:v for k,v in rec.items() if k in valid_cols}
                                if table=='leads' and clean_rec.get('customer_id') in maps['customers']:
                                    clean_rec['customer_id']=maps['customers'][clean_rec['customer_id']]
                                if not clean_rec: continue
                                keys=list(clean_rec); sql=f"INSERT INTO {table} ({','.join(keys)}) VALUES ({','.join('?' for _ in keys)})"
                                try:
                                    cur=c.execute(sql,[clean_rec[k] for k in keys]); new_id=cur.lastrowid
                                except sqlite3.IntegrityError:
                                    clean_rec.pop('id',None); keys=list(clean_rec)
                                    try:
                                        cur=c.execute(f"INSERT INTO {table} ({','.join(keys)}) VALUES ({','.join('?' for _ in keys)})",[clean_rec[k] for k in keys]); new_id=cur.lastrowid
                                    except sqlite3.IntegrityError: continue
                                if old_id is not None: maps[table][old_id]=new_id
                        # Restore giveaway parent/child records with their own ID maps.
                        for table,match_sql,match_fields in [
                            ('giveaway_campaigns','SELECT id FROM giveaway_campaigns WHERE name=? AND start_at=? AND close_at=?',('name','start_at','close_at'))]:
                            valid_cols=columns(c,table)
                            for rec in data.get(table,[]) if isinstance(data.get(table,[]),list) else []:
                                if not isinstance(rec,dict): continue
                                old_id=rec.get('id'); row=c.execute(match_sql,tuple(rec.get(k) for k in match_fields)).fetchone()
                                if row: new_id=row['id']
                                else:
                                    clean_rec={k:v for k,v in rec.items() if k in valid_cols}; keys=list(clean_rec)
                                    try: new_id=c.execute(f"INSERT INTO {table} ({','.join(keys)}) VALUES ({','.join('?' for _ in keys)})",[clean_rec[k] for k in keys]).lastrowid
                                    except sqlite3.IntegrityError:
                                        clean_rec.pop('id',None); keys=list(clean_rec)
                                        try: new_id=c.execute(f"INSERT INTO {table} ({','.join(keys)}) VALUES ({','.join('?' for _ in keys)})",[clean_rec[k] for k in keys]).lastrowid
                                        except sqlite3.IntegrityError: continue
                                if old_id is not None:
                                    maps[table][old_id]=new_id
                                    c.execute('UPDATE leads SET giveaway_campaign_id=? WHERE giveaway_campaign_id=?',(new_id,old_id))
                        for rec in data.get('giveaway_entries',[]) if isinstance(data.get('giveaway_entries',[]),list) else []:
                            if not isinstance(rec,dict): continue
                            old_id=rec.get('id'); cid=maps['customers'].get(rec.get('customer_id'),rec.get('customer_id')); lid=maps['leads'].get(rec.get('lead_id'),rec.get('lead_id')); gid=maps['giveaway_campaigns'].get(rec.get('campaign_id'),rec.get('campaign_id'))
                            row=c.execute('SELECT id FROM giveaway_entries WHERE campaign_id=? AND phone_normalized=?',(gid,rec.get('phone_normalized'))).fetchone()
                            if row: new_id=row['id']
                            else:
                                clean_rec={k:v for k,v in rec.items() if k in columns(c,'giveaway_entries')}; clean_rec.update({'customer_id':cid,'lead_id':lid,'campaign_id':gid}); keys=list(clean_rec)
                                try: new_id=c.execute(f"INSERT INTO giveaway_entries ({','.join(keys)}) VALUES ({','.join('?' for _ in keys)})",[clean_rec[k] for k in keys]).lastrowid
                                except sqlite3.IntegrityError: continue
                            if old_id is not None:
                                maps['giveaway_entries'][old_id]=new_id
                                c.execute('UPDATE leads SET giveaway_entry_id=? WHERE id=?',(new_id,lid))
                        for rec in data.get('giveaway_draws',[]) if isinstance(data.get('giveaway_draws',[]),list) else []:
                            if not isinstance(rec,dict): continue
                            old_id=rec.get('id'); gid=maps['giveaway_campaigns'].get(rec.get('campaign_id'),rec.get('campaign_id')); eid=maps['giveaway_entries'].get(rec.get('entry_id'),rec.get('entry_id')); cid=maps['customers'].get(rec.get('customer_id'),rec.get('customer_id')); lid=maps['leads'].get(rec.get('lead_id'),rec.get('lead_id'))
                            row=c.execute('SELECT id FROM giveaway_draws WHERE campaign_id=?',(gid,)).fetchone()
                            if row: new_id=row['id']
                            else:
                                clean_rec={k:v for k,v in rec.items() if k in columns(c,'giveaway_draws')}; clean_rec.update({'campaign_id':gid,'entry_id':eid,'customer_id':cid,'lead_id':lid}); keys=list(clean_rec)
                                try: new_id=c.execute(f"INSERT INTO giveaway_draws ({','.join(keys)}) VALUES ({','.join('?' for _ in keys)})",[clean_rec[k] for k in keys]).lastrowid
                                except sqlite3.IntegrityError: continue
                            if old_id is not None: maps['giveaway_draws'][old_id]=new_id
                        # Restore remaining records. Remap all linked giveaway and CRM IDs.
                        for table,records in data.items():
                            if table not in allowed or table in ('customers','leads','corporate_leads','giveaway_campaigns','giveaway_entries','giveaway_draws') or not isinstance(records,list): continue
                            valid_cols=columns(c,table)
                            for rec in records:
                                if not isinstance(rec,dict): continue
                                clean_rec={k:v for k,v in rec.items() if k in valid_cols}
                                for field,parent in [('customer_id','customers'),('lead_id','leads'),('corporate_lead_id','corporate_leads')]:
                                    if field in clean_rec and clean_rec[field] is not None:
                                        clean_rec[field]=maps[parent].get(clean_rec[field],clean_rec[field])
                                if 'campaign_id' in clean_rec and clean_rec['campaign_id'] is not None:
                                    clean_rec['campaign_id']=maps['giveaway_campaigns'].get(clean_rec['campaign_id'],clean_rec['campaign_id'])
                                if 'entry_id' in clean_rec and clean_rec['entry_id'] is not None:
                                    clean_rec['entry_id']=maps['giveaway_entries'].get(clean_rec['entry_id'],clean_rec['entry_id'])
                                if table=='giveaway_draw_history' and clean_rec.get('customer_id') is not None:
                                    clean_rec['customer_id']=maps['customers'].get(clean_rec['customer_id'],clean_rec['customer_id']); clean_rec['lead_id']=maps['leads'].get(clean_rec.get('lead_id'),clean_rec.get('lead_id'))
                                if table=='activity_log' and clean_rec.get('entity_type')=='customer':
                                    clean_rec['entity_id']=maps['customers'].get(clean_rec.get('entity_id'),clean_rec.get('entity_id'))
                                if not clean_rec: continue
                                if table.startswith('fu_'): clean_rec.pop('id',None)  # v15.2: new IDs; dedupe_key / unique keys prevent duplicates
                                if table=='fu_festivals' and c.execute('SELECT 1 FROM fu_festivals WHERE name=? AND month=? AND day=? AND year IS ?',(clean_rec.get('name'),clean_rec.get('month'),clean_rec.get('day'),clean_rec.get('year'))).fetchone(): continue
                                if table=='giveaway_draw_history' and c.execute('SELECT 1 FROM giveaway_draw_history WHERE campaign_id=? AND entry_id=? AND action=? AND drawn_at=?',(clean_rec.get('campaign_id'),clean_rec.get('entry_id'),clean_rec.get('action'),clean_rec.get('drawn_at'))).fetchone(): continue
                                if table=='giveaway_audit' and c.execute('SELECT 1 FROM giveaway_audit WHERE campaign_id=? AND action=? AND created_at=? AND details_json=?',(clean_rec.get('campaign_id'),clean_rec.get('action'),clean_rec.get('created_at'),clean_rec.get('details_json'))).fetchone(): continue
                                keys=list(clean_rec); sql=f"INSERT INTO {table} ({','.join(keys)}) VALUES ({','.join('?' for _ in keys)})"
                                try: c.execute(sql,[clean_rec[k] for k in keys])
                                except sqlite3.IntegrityError: pass
                        for k,v in restore_settings.items():
                            c.execute('INSERT OR REPLACE INTO settings(key,value) VALUES(?,?)',(k,v))
                        messaging.load_tz(c)   # TZ-01: a restored fu_timezone takes effect immediately
                        c.execute('RELEASE SAVEPOINT restore_backup')
                    except Exception:
                        c.execute('ROLLBACK TO SAVEPOINT restore_backup'); c.execute('RELEASE SAVEPOINT restore_backup')
                        try: messaging.load_tz(c)
                        except Exception: log.exception('Could not reload timezone after rollback')
                        log.exception('Backup restore failed and was rolled back')
                        return send(self,500,{'error':'Restore failed and was rolled back. No data was changed.'})
                    c.commit()
                    return send(self,200,{'ok':True,'message':'Backup records restored where compatible. Existing records were preserved.'})
                if p=='/api/admin/customers/manual':
                    name=clean(d.get('name'),120); phone=clean(d.get('phone'),30)
                    if not name or not phone: return send(self,400,{'error':'Customer name and phone are required.'})
                    if not messaging.norm(phone): return send(self,400,{'error':'Enter a valid mobile number (Indian mobiles start with 6-9; landlines are not supported for WhatsApp).'})
                    if c.execute('SELECT 1 FROM customers WHERE phone=?',(phone,)).fetchone(): return send(self,409,{'error':'A customer with this phone number already exists.'})
                    cur=c.execute('INSERT INTO customers(name,phone,email,source,notes,birthday,anniversary,marketing_consent,consent_at,created_at,last_interaction) VALUES(?,?,?,?,?,?,?,?,?,?,?)',(name,phone,clean(d.get('email'),160),clean(d.get('source') or 'Manual entry',80),clean(d.get('notes'),3000),clean(d.get('birthday'),20),clean(d.get('anniversary'),20),0,'',now(),now()))
                    c.execute('INSERT INTO activity_log(entity_type,entity_id,action,details,created_at) VALUES(?,?,?,?,?)',('customer',cur.lastrowid,'Created manually','Owner added customer',now()))
                    return send(self,201,{'ok':True,'id':cur.lastrowid})
                if p=='/api/admin/leads/manual':
                    name=clean(d.get('name'),120); phone=clean(d.get('phone'),30)
                    if not name or not phone: return send(self,400,{'error':'Name and phone are required.'})
                    cid=get_customer(c,{'name':name,'phone':phone,'email':d.get('email'),'source':d.get('source') or 'Manual entry'},public=False)[0]
                    cur=c.execute('INSERT INTO leads(customer_id,offer,note,status,source,campaign,follow_up,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?)',(cid,clean(d.get('offer') or 'Manual enquiry',180),clean(d.get('note'),2000),'New',clean(d.get('source') or 'Manual entry',80),clean(d.get('campaign'),120),clean(d.get('follow_up'),20),now(),now()))
                    c.execute('INSERT INTO activity_log(entity_type,entity_id,action,details,created_at) VALUES(?,?,?,?,?)',('customer',cid,'Lead added',clean(d.get('offer') or 'Manual enquiry',180),now()))
                    return send(self,201,{'ok':True,'id':cur.lastrowid})
                if p=='/api/admin/orders/manual':
                    cid=int(d.get('customer_id') or 0)
                    customer=c.execute('SELECT id FROM customers WHERE id=? AND is_demo=0',(cid,)).fetchone()
                    if not customer: return send(self,400,{'error':'Choose a valid customer first.'})
                    offer=clean(d.get('offer'),180); amount=float(d.get('amount') or 0); qty=order_quantity(d.get('quantity',1)); delivery=clean(d.get('delivery_date'),20)
                    if delivery:
                        date_error=delivery_window_error(c,delivery)
                        if date_error: return send(self,400,{'error':date_error})
                    if not offer or amount<0: return send(self,400,{'error':'Product/offer and a valid amount are required.'})
                    code='MC-'+messaging.now_dt().strftime('%y%m%d')+'-'+uuid.uuid4().hex[:6].upper()
                    cur=c.execute('INSERT INTO orders(order_code,customer_id,offer,amount,quantity,delivery_date,delivery_address,payment_status,status,source,campaign,kind,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)',(code,cid,offer,amount,qty,delivery,clean(d.get('delivery_address'),500),'Pending','New',clean(d.get('source') or 'Manual entry',80),clean(d.get('campaign'),120),'Standard',now(),now()))
                    c.execute('INSERT INTO activity_log(entity_type,entity_id,action,details,created_at) VALUES(?,?,?,?,?)',('customer',cid,'Order created',f'{code} · {offer} · ₹{amount:g}',now()))
                    return send(self,201,{'ok':True,'id':cur.lastrowid,'order_code':code})
                if p=='/api/admin/corporate/manual':
                    company=clean(d.get('company'),180); contact=clean(d.get('contact'),120); phone=clean(d.get('phone'),30)
                    if not company or not contact or not phone: return send(self,400,{'error':'Company, contact and phone are required.'})
                    cur=c.execute('INSERT INTO corporate_leads(company,contact,phone,email,quantity,budget,delivery_date,location,customisation,note,status,source,campaign,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)',(company,contact,phone,clean(d.get('email'),160),max(1,int(d.get('quantity') or 1)),clean(d.get('budget'),100),clean(d.get('delivery_date'),20),clean(d.get('location'),200),clean(d.get('customisation'),500),clean(d.get('note'),2000),'New','Manual entry','',now()))
                    return send(self,201,{'ok':True,'id':cur.lastrowid})
                if p=='/api/admin/bulk-delete':
                    typ=clean(d.get('type'),30); ids=d.get('ids') or []
                    allowed={'customers':'customers','leads':'leads','orders':'orders','corporate':'corporate_leads'}
                    if typ not in allowed or not isinstance(ids,list) or not ids or len(ids)>500: return send(self,400,{'error':'Choose records to delete.'})
                    try: ids=list(dict.fromkeys(int(x) for x in ids))
                    except (TypeError,ValueError): return send(self,400,{'error':'Record IDs must be valid integers.'})
                    if not ids or any(x<1 for x in ids): return send(self,400,{'error':'Choose valid records to delete.'})
                    marks=','.join('?' for _ in ids)
                    if typ=='customers':
                        # Keep linked history safe: only delete customers without leads/orders.
                        linked=c.execute(f'SELECT COUNT(*) FROM customers WHERE id IN ({marks}) AND (EXISTS(SELECT 1 FROM leads WHERE leads.customer_id=customers.id) OR EXISTS(SELECT 1 FROM orders WHERE orders.customer_id=customers.id))',ids).fetchone()[0]
                        if linked: return send(self,409,{'error':'Some selected customers have linked leads or orders. Delete or archive those records first.'})
                    c.execute(f'DELETE FROM {allowed[typ]} WHERE id IN ({marks}) AND is_demo=0' if typ in ('customers','leads','orders') else f'DELETE FROM {allowed[typ]} WHERE id IN ({marks})',ids)
                    return send(self,200,{'ok':True,'deleted':c.execute('SELECT changes()').fetchone()[0]})
                if p=='/api/review':
                    # SEC-05: identical 202 reply for unknown phone, wrong order code and success; verification needs the order code.
                    uniform=lambda: send(self,202,{'ok':True,'message':'Thank you. If your details match an order, your review has been received for moderation.'})
                    phone=clean(d.get('phone'),30); code=clean(d.get('order_code'),40).upper()
                    try: rating=int(d.get('rating') or 5)
                    except (TypeError,ValueError): rating=0
                    text=clean(d.get('review'),2000)
                    if rating<1 or rating>5 or not text or not code or not valid_phone(phone): return send(self,400,{'error':'Provide your phone number, order code, a rating and a review.'})
                    if self.limited('pub:review-phone:'+(messaging.norm(phone) or phone),5,3600): return send(self,429,{'error':'Too many attempts. Please try again later.'})
                    cust=customer_by_phone(c,phone)
                    order=c.execute('SELECT id FROM orders WHERE UPPER(order_code)=? AND customer_id=?',(code,cust['id'])).fetchone() if cust else None
                    if cust and order:
                        crm.link_session(c,d.get('anonymous_session'),cust['id'])
                        c.execute('INSERT INTO reviews(customer_id,rating,review,status,created_at) VALUES(?,?,?,?,?)',(cust['id'],rating,text,'Received',now()))
                    c.commit(); return uniform()
                if p in ['/api/enquiry','/api/order','/api/gift']:
                    isgift=p=='/api/gift'
                    if p in ['/api/order','/api/gift']:
                        try:
                            requested_date=date.fromisoformat(clean(d.get('delivery_date'),20))
                            settings={r['key']:r['value'] for r in c.execute('SELECT key,value FROM settings WHERE key IN (?,?)',('delivery_start','delivery_end'))}
                            start_date=date.fromisoformat(settings.get('delivery_start',''))
                            end_date=date.fromisoformat(settings.get('delivery_end',''))
                        except (TypeError,ValueError):
                            return send(self,400,{'error':'Choose a valid delivery date within the configured delivery window.'})
                        if requested_date < start_date or requested_date > end_date:
                            return send(self,400,{'error':f'Delivery is available only from {start_date.isoformat()} to {end_date.isoformat()}.'})
                        try: qty=order_quantity(d.get('quantity',1))
                        except ValueError as e: return send(self,400,{'error':str(e)})
                        if isgift and (not clean(d.get('recipient_name'),120) or not valid_phone(clean(d.get('recipient_phone'),30))):
                            return send(self,400,{'error':'Gift orders require a recipient name and valid recipient phone number.'})
                    cid,src,camp=get_customer(c,d)
                    crm.link_session(c,d.get('anonymous_session'),cid)
                    if p=='/api/enquiry':
                        cur=c.execute('INSERT INTO leads(customer_id,offer,note,source,campaign,created_at,updated_at) VALUES(?,?,?,?,?,?,?)',(cid,clean(d.get('offer') or 'Christmas enquiry',180),clean(d.get('note'),2000),src,camp,now(),now())); reward_code,reward_txt,exp=messaging.issue_coupon(c,cid); exp=date.fromisoformat(exp).strftime('%d %b').lstrip('0'); messaging.notify(c,cid,'lead',clean(d.get('offer') or 'Christmas enquiry',180),0,reward_code,reward_txt+', valid till '+exp); return send(self,201,{'ok':True,'lead_id':cur.lastrowid,'reward_code':reward_code,'reward':reward_txt,'expires':exp})
                    product=clean(d.get('offer'),180); qty=order_quantity(d.get('quantity',1)); amount=float(d.get('amount') or 0)
                    prod=c.execute('SELECT price FROM products WHERE name=? AND active=1',(product,)).fetchone()
                    if not prod: return send(self,400,{'error':'Select an available product.'})
                    amount=float(prod['price'])*qty; coupon=clean(d.get('coupon'),40).upper(); disc=0
                    if coupon:
                        ok=messaging.check_coupon(c,coupon,cid)
                        if not ok[0]: return send(self,400,{'error':ok[1]})
                        disc=round(amount*float(ok[1])/100); amount=amount-disc
                    cur=c.execute('INSERT INTO orders(order_code,customer_id,offer,amount,quantity,delivery_date,delivery_address,recipient_name,recipient_phone,gift_message,special_instructions,status,source,campaign,kind,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',(f'MC-{uuid.uuid4().hex[:7].upper()}',cid,product,amount,qty,clean(d.get('delivery_date'),20),clean(d.get('delivery_address'),500),clean(d.get('recipient_name'),120),clean(d.get('recipient_phone'),30),clean(d.get('gift_message'),1000),clean(d.get('special_instructions'),1000),'New',src,camp,'Gift' if isgift else 'Standard',now(),now()))
                    if coupon: c.execute('UPDATE rewards SET redeemed=1,redeemed_at=? WHERE code=?',(now(),coupon)); c.execute('UPDATE orders SET coupon_code=?,discount=? WHERE id=?',(coupon,disc,cur.lastrowid))
                    c.execute("UPDATE leads SET status='Converted',updated_at=? WHERE customer_id=? AND status IN ('New','Contacted','Interested','Follow-up required')",(now(),cid)); messaging.notify(c,cid,'order',product,amount,c.execute('SELECT order_code FROM orders WHERE id=?',(cur.lastrowid,)).fetchone()[0]); return send(self,201,{'ok':True,'discount':disc,'amount':amount,'order_id':cur.lastrowid,'order_code':c.execute('SELECT order_code FROM orders WHERE id=?',(cur.lastrowid,)).fetchone()[0]})
                if p=='/api/corporate':
                    phone=clean(d.get('phone'),30)
                    if not clean(d.get('company'),180) or not clean(d.get('contact'),120) or not valid_phone(phone) or int(d.get('quantity') or 0)<10: return send(self,400,{'error':'Company, contact, valid phone and at least 10 hampers are required.'})
                    src,camp=source_info(d,True); existing_customer=customer_by_phone(c,phone); crm.link_session(c,d.get('anonymous_session'),existing_customer['id'] if existing_customer else None); cur=c.execute('INSERT INTO corporate_leads(company,contact,phone,email,quantity,budget,delivery_date,location,customisation,note,source,campaign,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)',(clean(d.get('company'),180),clean(d.get('contact'),120),phone,clean(d.get('email'),180),int(d['quantity']),clean(d.get('budget'),100),clean(d.get('delivery_date'),20),clean(d.get('location'),500),clean(d.get('customisation'),1000),clean(d.get('note'),2000),src,camp,now())); return send(self,201,{'ok':True,'lead_id':cur.lastrowid})
                if p=='/api/referral':
                    # SEC-05: same 202 whether or not the phone belongs to a customer or the friend was already referred.
                    uniform=lambda: send(self,202,{'ok':True,'message':'Thank you. If your number matches a customer, your referral has been recorded.'})
                    ref=customer_by_phone(c,clean(d.get('phone'),30)); referred_phone=clean(d.get('referred_phone'),30)
                    if not clean(d.get('referred_name'),120) or not valid_phone(referred_phone): return send(self,400,{'error':'Enter the referred person’s name and a valid phone number.'})
                    if ref:
                        crm.link_session(c,d.get('anonymous_session'),ref['id'])
                        dup=messaging.norm(referred_phone)==messaging.norm(clean(d.get('phone'),30)) or any(messaging.norm(r['referred_phone'])==messaging.norm(referred_phone) for r in c.execute('SELECT referred_phone FROM referrals'))
                        if not dup:
                            code='REF-'+uuid.uuid4().hex[:6].upper(); c.execute('INSERT INTO referrals(referrer_id,referred_name,referred_phone,code,created_at) VALUES(?,?,?,?,?)',(ref['id'],clean(d.get('referred_name'),120),referred_phone,code,now()))
                    c.commit(); return uniform()
                if p=='/api/admin/leads/convert':
                    lid=int(d.get('lead_id')); lead=c.execute('SELECT l.*,c.name,c.phone,c.source,c.campaign FROM leads l JOIN customers c ON c.id=l.customer_id WHERE l.id=?',(lid,)).fetchone()
                    if not lead: return send(self,404,{'error':'Lead not found.'})
                    amount=float(d.get('amount') or 0); qty=order_quantity(d.get('quantity',1))
                    if amount<=0: return send(self,400,{'error':'Enter the agreed order amount.'})
                    cur=c.execute('INSERT INTO orders(order_code,customer_id,offer,amount,quantity,status,payment_status,source,campaign,kind,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',(f'MC-{uuid.uuid4().hex[:7].upper()}',lead['customer_id'],clean(d.get('offer') or lead['offer'],180),amount,qty,'New','Pending',lead['source'],lead['campaign'],'Corporate' if d.get('corporate') else 'Standard',now(),now())); c.execute("UPDATE leads SET status='Converted',updated_at=? WHERE id=?",(now(),lid)); return send(self,201,{'ok':True,'order_id':cur.lastrowid})
                if p=='/api/admin/corporate/convert':
                    raw_lead_id=d.get('lead_id')
                    # Accept only positive JSON integers or digit-only ID strings.
                    if isinstance(raw_lead_id,bool) or not (isinstance(raw_lead_id,int) or (isinstance(raw_lead_id,str) and re.fullmatch(r'[0-9]+',raw_lead_id))):
                        return send(self,400,{'error':'Choose a valid positive whole-number corporate enquiry ID.'})
                    lead_id=int(raw_lead_id)
                    if lead_id<=0: return send(self,400,{'error':'Choose a valid positive whole-number corporate enquiry ID.'})
                    lead=c.execute('SELECT * FROM corporate_leads WHERE id=?',(lead_id,)).fetchone()
                    if not lead: return send(self,404,{'error':'Corporate lead not found.'})
                    # Validate every conversion input before any customer/order writes.
                    if lead['quantity'] is None: return send(self,400,{'error':'Corporate enquiry quantity must be between 1 and 50.'})
                    try: qty=order_quantity(lead['quantity'])
                    except ValueError as e: return send(self,400,{'error':str(e)})
                    requested_delivery_date=d.get('delivery_date') or lead['delivery_date']
                    date_error=delivery_window_error(c,requested_delivery_date)
                    if date_error: return send(self,400,{'error':date_error})
                    try: delivery_date=date.fromisoformat(clean(requested_delivery_date,20)).isoformat()
                    except (TypeError,ValueError): return send(self,400,{'error':'Choose a valid delivery date within the configured delivery window.'})
                    if isinstance(d.get('amount'),bool): return send(self,400,{'error':'Enter a valid agreed total order amount.'})
                    try: amount=float(d.get('amount'))
                    except (TypeError,ValueError): return send(self,400,{'error':'Enter a valid agreed total order amount.'})
                    if not __import__('math').isfinite(amount) or amount<=0: return send(self,400,{'error':'Enter a valid agreed total order amount greater than zero.'})
                    # Atomic conversion: a failure at any write rolls back customer,
                    # order and corporate enquiry status together.
                    c.execute('SAVEPOINT corporate_conversion')
                    try:
                        customer=c.execute('SELECT id,source,campaign FROM customers WHERE phone=?',(lead['phone'],)).fetchone()
                        if customer: cid=customer['id']; src=customer['source']; camp=customer['campaign']
                        else:
                            curc=c.execute('INSERT INTO customers(name,phone,email,source,campaign,created_at,last_interaction) VALUES(?,?,?,?,?,?,?)',(lead['contact'],lead['phone'],lead['email'],lead['source'],lead['campaign'],now(),now())); cid=curc.lastrowid; src=lead['source']; camp=lead['campaign']
                        cur=c.execute('INSERT INTO orders(order_code,customer_id,offer,amount,quantity,delivery_date,delivery_address,special_instructions,status,payment_status,source,campaign,kind,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',(f'MC-{uuid.uuid4().hex[:7].upper()}',cid,clean(d.get('offer') or ('Corporate hampers — '+lead['company']),180),amount,qty,delivery_date,lead['location'],(lead['customisation'] or '')+' '+(lead['note'] or ''),'New','Pending',src,camp,'Corporate',now(),now()))
                        c.execute("UPDATE corporate_leads SET status='Converted',converted_order_id=? WHERE id=?",(cur.lastrowid,lead['id']))
                        c.execute('RELEASE SAVEPOINT corporate_conversion')
                    except Exception:
                        c.execute('ROLLBACK TO SAVEPOINT corporate_conversion')
                        c.execute('RELEASE SAVEPOINT corporate_conversion')
                        raise
                    return send(self,201,{'ok':True,'order_id':cur.lastrowid,'delivery_date':delivery_date})
                if p=='/api/admin/spend':
                    amt=float(d.get('amount') or 0)
                    if amt<0: return send(self,400,{'error':'Spend cannot be negative.'})
                    c.execute('INSERT INTO spend(channel,campaign,amount,spend_date,created_at) VALUES(?,?,?,?,?)',(clean(d.get('channel'),80),clean(d.get('campaign'),160),amt,clean(d.get('spend_date') or messaging.today().isoformat(),20),now())); return send(self,201,{'ok':True})
                if p=='/api/admin/upload':
                    name=clean(d.get('name'),120); mime=clean(d.get('mime'),80); raw=clean(d.get('data'),8_000_000)
                    if mime not in ['image/jpeg','image/png','image/webp','image/gif']: return send(self,400,{'error':'Upload a JPG, PNG, WEBP or GIF image.'})
                    try: blob=base64.b64decode(raw,validate=True)
                    except: return send(self,400,{'error':'Invalid image data.'})
                    if not blob or len(blob)>5*1024*1024: return send(self,400,{'error':'Image must be under 5 MB.'})
                    signatures={'image/jpeg':blob.startswith(b'\xff\xd8\xff'),'image/png':blob.startswith(b'\x89PNG\r\n\x1a\n'),'image/gif':blob.startswith((b'GIF87a',b'GIF89a')),'image/webp':len(blob)>12 and blob[:4]==b'RIFF' and blob[8:12]==b'WEBP'}
                    if not signatures.get(mime): return send(self,400,{'error':'The file content does not match its image type.'})
                    ext={'image/jpeg':'.jpg','image/png':'.png','image/webp':'.webp','image/gif':'.gif'}[mime]; folder=STATIC/'uploads'; folder.mkdir(exist_ok=True); filename=uuid.uuid4().hex+ext; (folder/filename).write_bytes(blob)
                    return send(self,201,{'ok':True,'url':'/uploads/'+filename})
                if p=='/api/admin/campaigns':
                    name=clean(d.get('name'),120); channel=clean(d.get('channel'),30); message=clean(d.get('message'),3000); audience=clean(d.get('audience') or 'consented',30)
                    if not name or not message or channel not in ['WhatsApp','Email','SMS'] or audience not in ['consented','all']: return send(self,400,{'error':'Enter a campaign name, message and valid channel/audience.'})
                    cur=c.execute('INSERT INTO campaigns(name,channel,message,audience,created_at) VALUES(?,?,?,?,?)',(name,channel,message,audience,now()))
                    return send(self,201,{'ok':True,'id':cur.lastrowid})
                if p=='/api/admin/campaigns/send':
                    res=messaging.queue_campaign(c,int(d.get('id') or 0),bool(d.get('test')))
                    return send(self,400 if 'error' in res else 200,res)
                if p=='/api/admin/shop-profiles':
                    action=clean(d.get('action'),20); name=clean(d.get('name'),100)
                    payload=d.get('payload') or {}
                    if action not in ['save','import','apply']:
                        return send(self,400,{'error':'Choose save, import or apply.'})
                    if action in ['save','import']:
                        if not name: return send(self,400,{'error':'Give this shop profile a name.'})
                        settings=payload.get('settings'); products=payload.get('products')
                        if not isinstance(settings,dict) or not isinstance(products,list) or not products:
                            return send(self,400,{'error':'A profile must include settings and at least one product.'})
                        # Only configuration fields are included; customer/order data is never part of a profile.
                        safe_settings={clean(k,80):clean(v,1000) for k,v in settings.items() if isinstance(k,str)}
                        safe_products=[]
                        for item in products[:100]:
                            if not isinstance(item,dict) or not clean(item.get('name'),180): continue
                            try: price=max(0,float(item.get('price') or 0))
                            except (ValueError,TypeError): price=0
                            safe_products.append({'name':clean(item.get('name'),180),'description':clean(item.get('description'),1000),'price':price,'active':bool(item.get('active',True)),'tag':clean(item.get('tag'),80),'image':clean(item.get('image'),500)})
                        if not safe_products: return send(self,400,{'error':'Add at least one named product before saving.'})
                        encoded=json.dumps({'settings':safe_settings,'products':safe_products},ensure_ascii=False)
                        c.execute('INSERT INTO shop_profiles(name,payload_json,updated_at) VALUES(?,?,?) ON CONFLICT(name) DO UPDATE SET payload_json=excluded.payload_json,updated_at=excluded.updated_at',(name,encoded,now()))
                        if action=='save': return send(self,200,{'ok':True,'name':name})
                        payload={'settings':safe_settings,'products':safe_products}
                    if action=='apply':
                        try: profile=c.execute('SELECT name,payload_json FROM shop_profiles WHERE id=?',(int(d.get('id') or 0),)).fetchone()
                        except (ValueError,TypeError): profile=None
                        if not profile: return send(self,404,{'error':'Select a saved profile first.'})
                        name=profile['name']; payload=json.loads(profile['payload_json'])
                    settings=payload.get('settings') or {}; products=payload.get('products') or []
                    if not isinstance(settings,dict) or not isinstance(products,list) or not products: return send(self,400,{'error':'Profile data is incomplete.'})
                    for k,v in settings.items(): c.execute('INSERT INTO settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value',(clean(k,80),clean(v,1000)))
                    existing=c.execute('SELECT id FROM products ORDER BY id').fetchall(); c.execute('UPDATE products SET active=0')
                    for idx,item in enumerate(products[:100]):
                        if not isinstance(item,dict) or not clean(item.get('name'),180): continue
                        try: price=max(0,float(item.get('price') or 0))
                        except (ValueError,TypeError): price=0
                        values=(clean(item.get('name'),180),clean(item.get('description'),1000),price,int(bool(item.get('active',True))),clean(item.get('tag'),80),clean(item.get('image'),500),now())
                        if idx<len(existing): c.execute('UPDATE products SET name=?,description=?,price=?,active=?,tag=?,image=?,updated_at=? WHERE id=?',values+(existing[idx]['id'],))
                        else: c.execute('INSERT INTO products(name,description,price,active,tag,image,updated_at) VALUES(?,?,?,?,?,?,?)',values)
                    return send(self,200,{'ok':True,'name':name,'applied':True})
                if p=='/api/admin/settings':
                    for k,v in (d.get('settings') or {}).items():
                        key=clean(k,80); value=clean(v,1000)
                        if key=='logo_url' and value and not re.match(r'^(https?://|/uploads/)',value,re.I): return send(self,400,{'error':'Logo must be an HTTPS/HTTP URL or an uploaded /uploads/ image.'})
                        if key in ('primary_colour','secondary_colour') and value and not re.fullmatch(r'#[0-9a-fA-F]{6}',value): return send(self,400,{'error':'Brand colours must use six-digit hexadecimal values.'})
                        if key=='whatsapp_number' and value and not valid_phone(value): return send(self,400,{'error':'Enter a valid WhatsApp number or leave it blank.'})
                        c.execute('INSERT INTO settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value',(key,value))
                    for item in d.get('products') or []:
                        if item.get('id'):
                            image=clean(item.get('image'),500)
                            if image and not re.match(r'^(https?://|/uploads/)',image,re.I): return send(self,400,{'error':'Product image must be an HTTP(S) URL or an uploaded /uploads/ image.'})
                            c.execute('UPDATE products SET name=?,description=?,price=?,active=?,tag=?,image=?,updated_at=? WHERE id=?',(clean(item.get('name'),180),clean(item.get('description'),1000),float(item.get('price') or 0),int(bool(item.get('active',True))),clean(item.get('tag'),80),image,now(),int(item['id'])))
                        elif item.get('name'):
                            image=clean(item.get('image'),500)
                            if image and not re.match(r'^(https?://|/uploads/)',image,re.I): return send(self,400,{'error':'Product image must be an HTTP(S) URL or an uploaded /uploads/ image.'})
                            c.execute('INSERT INTO products(name,description,price,active,tag,image,updated_at) VALUES(?,?,?,?,?,?,?)',(clean(item['name'],180),clean(item.get('description'),1000),float(item.get('price') or 0),int(bool(item.get('active',True))),clean(item.get('tag'),80),image,now()))
                    return send(self,200,{'ok':True})
                if p=='/api/admin/rewards/redeem':
                    code=clean(d.get('code'),80).upper(); r=c.execute('SELECT * FROM rewards WHERE code=?',(code,)).fetchone()
                    if not r: return send(self,404,{'error':'Reward code not found.'})
                    if r['redeemed']: return send(self,409,{'error':'This reward has already been redeemed.'})
                    if r['expires_at'] and r['expires_at']<messaging.today().isoformat(): return send(self,410,{'error':'This reward has expired.'})
                    c.execute('UPDATE rewards SET redeemed=1,redeemed_at=? WHERE id=? AND redeemed=0',(now(),r['id'])); return send(self,200,{'ok':True})
                if p=='/api/admin/notes':
                    cid=int(d.get('customer_id')); body=clean(d.get('body'),2000)
                    if not body: return send(self,400,{'error':'Note cannot be empty.'})
                    c.execute('INSERT INTO notes(customer_id,body,created_at) VALUES(?,?,?)',(cid,body,now())); return send(self,201,{'ok':True})
        except (ValueError,TypeError,sqlite3.IntegrityError) as e: return send(self,400,{'error':str(e)})
        except Exception as e:
            log.exception('Unhandled error in POST %s',p); return send(self,500,{'error':'The request could not be completed.'})
        return send(self,404,{'error':'Not found.'})
    def do_PATCH(self):
        p=urlparse(self.path).path
        actor=self.require()
        if not actor: return
        try: d=self.body()
        except Exception as e: return send(self,400,{'error':str(e)})
        vm=re.fullmatch(r'/api/(?:admin/customers|customer)/(\d+)/vip',p)   # REG-01: admin route + legacy /api/customer/<id>/vip
        if vm:
            try:
                if not isinstance(d,dict) or not isinstance(d.get('vip'),bool): return send(self,400,{'error':'Send {"vip": true} or {"vip": false}.'})
                cid=int(vm.group(1))
                with connect() as c:
                    row=c.execute('SELECT id,vip FROM customers WHERE id=? AND COALESCE(is_demo,0)=0',(cid,)).fetchone()
                    if not row: return send(self,404,{'error':'Customer not found.'})
                    c.execute('UPDATE customers SET vip=? WHERE id=?',(1 if d['vip'] else 0,cid))
                    if bool(row['vip'])!=d['vip']: c.execute('INSERT INTO activity_log(entity_type,entity_id,action,details,created_at) VALUES(?,?,?,?,?)',('customer',cid,'VIP status changed','VIP '+('on' if d['vip'] else 'off')+' by '+str(actor['username']),now()))
                return send(self,200,{'ok':True,'id':cid,'vip':d['vip']})
            except Exception:
                log.exception('Unhandled error in VIP PATCH %s',p); return send(self,500,{'error':'The request could not be completed.'})
        try:
            with connect() as c:
                crm_result=crm.patch(c,p,d)
                if crm_result is not None:
                    c.commit()
                    return send(self,200,crm_result)
                if re.fullmatch(r'/api/admin/(leads|orders|customers|corporate)/\d+',p):
                    typ,ident=p.split('/')[-2:]; ident=int(ident)
                    if typ=='leads':
                        status=clean(d.get('status'),50); allowed=['New','Contacted','Follow-up required','Interested','Converted','Not interested','Lost']
                        if status not in allowed: return send(self,400,{'error':'Invalid lead status.'})
                        c.execute('UPDATE leads SET status=?,follow_up=?,note=COALESCE(?,note),updated_at=? WHERE id=?',(status,clean(d.get('follow_up'),20),d.get('note'),now(),ident))
                    elif typ=='orders':
                        status=clean(d.get('status'),50); allowed=['New','Contacted','Confirmed','Paid','Preparing','Ready for delivery','Delivered','Cancelled']
                        if status not in allowed: return send(self,400,{'error':'Invalid order status.'})
                        pay=clean(d.get('payment_status') or '',30)
                        if pay and pay not in ['Pending','Paid','Partially paid','Refunded']: return send(self,400,{'error':'Invalid payment status.'})
                        c.execute('UPDATE orders SET status=?,payment_status=COALESCE(NULLIF(?,\'\'),payment_status),delivery_partner=?,tracking_code=?,tracking_url=?,delivery_notes=?,updated_at=? WHERE id=?',(status,pay,clean(d.get('delivery_partner'),120),clean(d.get('tracking_code'),120),clean(d.get('tracking_url'),500),clean(d.get('delivery_notes'),1000),now(),ident))
                    elif typ=='customers':
                        # FU-05: only fields that were actually supplied are written. Omitted fields (vip, notes, consent, timestamps) are untouched.
                        cur_row=c.execute('SELECT * FROM customers WHERE id=? AND is_demo=0',(ident,)).fetchone()
                        if not cur_row: return send(self,404,{'error':'Customer not found.'})
                        sets=[];args=[]
                        def put(col,val): sets.append(col+'=?'); args.append(val)
                        if 'name' in d:
                            name=clean(d.get('name'),120)
                            if not name: return send(self,400,{'error':'Customer name is required.'})
                            put('name',name)
                        if 'phone' in d:
                            phone=clean(d.get('phone'),30)
                            if not phone: return send(self,400,{'error':'Phone number is required.'})
                            if phone!=cur_row['phone']:
                                if not messaging.norm(phone): return send(self,400,{'error':'Enter a valid mobile number (Indian mobiles start with 6-9; landlines are not supported for WhatsApp).'})
                                other=customer_by_phone(c,phone)
                                if other and other['id']!=ident: return send(self,409,{'error':'This phone number already belongs to another customer.'})
                                put('phone',phone)
                        for key,limit in (('email',180),('source',80),('birthday',20),('anniversary',20),('occasion',80),('occasion_date',20),('notes',3000)):
                            if key in d: put(key,clean(d.get(key),limit))
                        if 'vip' in d:
                            if not isinstance(d['vip'],bool): return send(self,400,{'error':'VIP must be true or false.'})
                            put('vip',1 if d['vip'] else 0)
                        if 'marketing_consent' in d:
                            if not isinstance(d['marketing_consent'],bool): return send(self,400,{'error':'Marketing consent must be true or false.'})
                            new_mc=1 if d['marketing_consent'] else 0; old_mc=int(cur_row['marketing_consent'] or 0)
                            if new_mc!=old_mc:
                                reason=clean(d.get('reason') or d.get('consent_reason'),300)
                                if len(reason)<5: return send(self,400,{'error':'A reason (at least 5 characters) is required to change marketing consent.'})
                                if new_mc==1 and cur_row['opted_out']: return send(self,409,{'error':'This customer opted out. Use the consent tool to confirm they re-subscribed before opting them in.'})
                                stamp=now(); put('marketing_consent',new_mc)
                                if new_mc==1: put('consent_at',stamp)
                                followups.audit_consent(c,ident,'marketing_consent',old_mc,new_mc,'Owner customer edit',reason,actor['id'],stamp)
                        if sets:
                            put('last_interaction',now()); args.append(ident)
                            c.execute('UPDATE customers SET '+','.join(sets)+' WHERE id=?',args)
                    else: c.execute('UPDATE corporate_leads SET status=? WHERE id=?',(clean(d.get('status'),50),ident))
                    if typ=='customers':
                        c.execute('INSERT INTO activity_log(entity_type,entity_id,action,details,created_at) VALUES(?,?,?,?,?)',('customer',ident,'Customer updated','Owner updated customer details, VIP or marketing preferences',now()))
                    elif typ=='leads':
                        row=c.execute('SELECT customer_id FROM leads WHERE id=?',(ident,)).fetchone()
                        if row and row['customer_id']: c.execute('INSERT INTO activity_log(entity_type,entity_id,action,details,created_at) VALUES(?,?,?,?,?)',('customer',row['customer_id'],'Lead updated',f'Status: {status}',now()))
                    elif typ=='orders':
                        row=c.execute('SELECT customer_id,order_code FROM orders WHERE id=?',(ident,)).fetchone()
                        if row and row['customer_id']: c.execute('INSERT INTO activity_log(entity_type,entity_id,action,details,created_at) VALUES(?,?,?,?,?)',('customer',row['customer_id'],'Order updated',f'{row["order_code"] or ident} · Status: {status}',now()))
                    return send(self,200,{'ok':True})
        except Exception as e: return send(self,400,{'error':str(e)})
        return send(self,404,{'error':'Not found.'})
    def do_DELETE(self):
        if not self.require(): return
        p=urlparse(self.path).path
        if p=='/api/admin/logout':
            token=''
            for x in self.headers.get('Cookie','').split(';'):
                if x.strip().startswith('mc_session='): token=x.strip().split('=',1)[1]
            with connect() as c: c.execute('DELETE FROM sessions WHERE token_hash=?',(hashlib.sha256(token.encode()).hexdigest(),))
            return send(self,200,{'ok':True},{'Set-Cookie':'mc_session=; HttpOnly; SameSite=Strict; Path=/; Max-Age=0'})
        return send(self,404,{'error':'Not found.'})

def reset_demo():
    init_db()
    with connect() as c:
        for t in ['reviews','referrals','rewards','leads','orders','corporate_leads']:
            c.execute(f'DELETE FROM {t} WHERE is_demo=1')
        c.execute("DELETE FROM customers WHERE is_demo=1 AND id NOT IN (SELECT customer_id FROM orders WHERE customer_id IS NOT NULL) AND id NOT IN (SELECT customer_id FROM leads WHERE customer_id IS NOT NULL)")
    print('Imported demonstration records removed. Real records were retained.')

def setup_cli():
    init_db()
    with connect() as c:
        if c.execute('SELECT COUNT(*) FROM admins').fetchone()[0]: print('Admin already exists.'); return
        username=input('Admin username: ').strip(); password=getpass.getpass('Password (12+ characters): ')
        if len(password)<12: raise SystemExit('Password must be at least 12 characters.')
        c.execute('INSERT INTO admins(username,password_hash,created_at) VALUES(?,?,?)',(username,pw_hash(password),now()))
    print('Administrator created. Start the server with: python server.py')
if __name__=='__main__':
    if '--create-admin' in sys.argv: setup_cli()
    elif '--reset-demo' in sys.argv: reset_demo()
    else:
        init_db(); messaging.init(connect); messaging.start(connect); followups.start(connect); print(f'Merry Crate Co. running at http://localhost:{PORT}'); ThreadingHTTPServer((HOST,PORT),Handler).serve_forever()

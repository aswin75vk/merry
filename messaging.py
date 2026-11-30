"""Automatic WhatsApp / SMS sending for Merry Crate. Standard library only.
No keys set  -> SIMULATED mode: messages are queued and logged, nothing leaves the machine.
Keys set     -> LIVE mode. See MESSAGING.md."""
import json, logging, os, re, threading, time, urllib.request, urllib.error
from datetime import datetime, date, timedelta, timezone
try:
    from zoneinfo import ZoneInfo
except Exception:  # pragma: no cover
    ZoneInfo = None
OWNER_PHONE_DEFAULT=''
E=os.environ.get
log=logging.getLogger('merry_crate')

# ---------------------------------------------------------------- TZ-01: one business timezone
# Every stored timestamp and every "today" in server.py, messaging.py, crm.py and followups.py comes from here.
# Stored values are naive ISO strings in BUSINESS-LOCAL time (default Asia/Kolkata). Never UTC, never system-local.
DEFAULT_TZ='Asia/Kolkata'
_TZ={'name':DEFAULT_TZ}
def tz_for(name):
    """tzinfo for a zone name, or None when the name is not a known zone."""
    name=str(name or '').strip()
    if not name: return None
    if ZoneInfo:
        try: return ZoneInfo(name)
        except Exception: pass
    if name==DEFAULT_TZ: return timezone(timedelta(hours=5,minutes=30),'IST')
    return None
def valid_tz(name): return tz_for(name) is not None
def set_tz(name):
    """Make `name` the process-wide business timezone. Returns False (and changes nothing) if unknown."""
    if not valid_tz(name): return False
    _TZ['name']=str(name).strip(); return True
def tz_name(): return _TZ['name']
def get_tz(): return tz_for(_TZ['name']) or tz_for(DEFAULT_TZ)
def sql_modifier():
    """SQLite datetime() modifier that shifts UTC to business-local time, e.g. '+330 minutes'."""
    off=now_dt().utcoffset() or timedelta(0); mins=int(off.total_seconds()//60)
    return ('+' if mins>=0 else '-')+str(abs(mins))+' minutes'
def load_tz(c):
    r=c.execute("SELECT value FROM settings WHERE key='fu_timezone'").fetchone()
    set_tz(r[0] if r and r[0] else DEFAULT_TZ) or set_tz(DEFAULT_TZ)
    sync_sql_tz(c)
def sync_sql_tz(c):
    """Publish the business offset so SQL triggers (which cannot call Python) stamp business-local time."""
    c.execute("INSERT OR REPLACE INTO settings(key,value) VALUES('tz_sql_modifier',?)",(sql_modifier(),))
def now_dt(): return datetime.now(get_tz())
def now(): return now_dt().replace(tzinfo=None).isoformat(timespec='seconds')
def today(): return now_dt().date()
def cutoff(**delta): return (now_dt().replace(tzinfo=None)-timedelta(**delta)).isoformat(timespec='seconds')

# ---------------------------------------------------------------- FU-01: phone validation
_IN_MOBILE=re.compile(r'[6-9][0-9]{9}')
def _junk(n):
    if len(set(n))==1: return True
    return len(n)>=10 and n in '01234567890123456789'
def phone_check(p):
    """Returns {'ok','norm','reason'}. norm is digits with country code (e.g. 919876543210), or '' when invalid.
    Indian mobiles (6-9 start): 10 digits, optional 0 trunk prefix, 91 / +91 / 0091. Landlines and junk are rejected."""
    raw=str(p if p is not None else '').strip()
    def bad(why): return {'ok':False,'norm':'','reason':why}
    if not raw: return bad('No phone number')
    if re.search(r'[^0-9+\-\s().]',raw) or '+' in raw[1:]: return bad('Contains invalid characters')
    d=re.sub(r'\D','',raw); intl=raw.startswith('+')
    if d.startswith('00'): d=d[2:]; intl=True
    elif not intl and d.startswith('0'): d=d[1:]
    if not d: return bad('No digits')
    if not intl and len(d)==10:
        if not _IN_MOBILE.fullmatch(d): return bad('Landline or invalid Indian mobile number' if d[0] in '2345' else 'Not a valid Indian mobile number')
        if _junk(d): return bad('Looks like a placeholder number')
        return {'ok':True,'norm':'91'+d,'reason':''}
    if d.startswith('91') and (intl or len(d)==12):
        nat=d[2:]
        if len(nat)!=10: return bad('Indian numbers need 10 digits after +91')
        if not _IN_MOBILE.fullmatch(nat): return bad('Landline or invalid Indian mobile number' if nat[0] in '2345' else 'Not a valid Indian mobile number')
        if _junk(nat): return bad('Looks like a placeholder number')
        return {'ok':True,'norm':d,'reason':''}
    if not (8<=len(d)<=15) or d[0]=='0': return bad('Not a valid phone number length')
    if not intl and len(d)<11: return bad('Not a valid phone number')
    if d[0]=='1' and (len(d)!=11 or d[1] in '01' or d[4] in '01'): return bad('Not a valid North American number')
    if _junk(d): return bad('Looks like a placeholder number')
    return {'ok':True,'norm':d,'reason':''}
def norm(p): return phone_check(p)['norm']
def mode(ch):
    if ch=='WhatsApp': return 'live' if E('WA_TOKEN') and E('WA_PHONE_ID') else 'simulated'
    if ch=='SMS': return 'live' if E('FAST2SMS_KEY') and E('DLT_SENDER_ID') and E('DLT_TEMPLATE_ID') else 'simulated'
    return 'unsupported'
def setting(c,k,d=''):
    r=c.execute('SELECT value FROM settings WHERE key=?',(k,)).fetchone(); return r[0] if r and r[0]!='' else d
def init(connect):
    with connect() as c:
        load_tz(c)
        c.execute('''CREATE TABLE IF NOT EXISTS message_queue(id INTEGER PRIMARY KEY AUTOINCREMENT,phone TEXT NOT NULL,name TEXT DEFAULT '',channel TEXT NOT NULL,body TEXT NOT NULL,kind TEXT DEFAULT 'campaign',campaign_id INTEGER,status TEXT DEFAULT 'Queued',attempts INTEGER DEFAULT 0,error TEXT DEFAULT '',provider_id TEXT DEFAULT '',created_at TEXT NOT NULL,sent_at TEXT DEFAULT '')''')
        if 'opted_out' not in {r[1] for r in c.execute('PRAGMA table_info(customers)')}: c.execute('ALTER TABLE customers ADD COLUMN opted_out INTEGER DEFAULT 0')
        for k,v in {'owner_phone':OWNER_PHONE_DEFAULT,'test_phone':OWNER_PHONE_DEFAULT,'auto_confirm':'1','owner_alerts':'1'}.items(): c.execute('INSERT OR IGNORE INTO settings(key,value) VALUES(?,?)',(k,v))
        for t,col,typ in [('rewards','discount_percent','REAL DEFAULT 0'),('orders','coupon_code',"TEXT DEFAULT ''"),('orders','discount','REAL DEFAULT 0')]:
            if col not in {r[1] for r in c.execute(f'PRAGMA table_info({t})')}: c.execute(f'ALTER TABLE {t} ADD COLUMN {col} {typ}')
        for k,v in {'coupon_percent':'10','coupon_valid_days':'7'}.items(): c.execute('INSERT OR IGNORE INTO settings(key,value) VALUES(?,?)',(k,v))
        # Keep the customer-facing WhatsApp destination blank until the owner configures a real number.
def enqueue(c,phone,name,channel,body,kind='campaign',campaign_id=None):
    ph=norm(phone)
    if not ph or channel not in ('WhatsApp','SMS'): return 0
    if campaign_id and c.execute('SELECT 1 FROM message_queue WHERE campaign_id=? AND phone=? AND kind=?',(campaign_id,ph,kind)).fetchone(): return 0
    if kind in ('confirmation','owner_alert') and c.execute('SELECT 1 FROM message_queue WHERE phone=? AND body=? AND created_at>=?',(ph,body,cutoff(hours=24))).fetchone(): return 0
    return c.execute('INSERT INTO message_queue(phone,name,channel,body,kind,campaign_id,created_at) VALUES(?,?,?,?,?,?,?)',(ph,name,channel,body,kind,campaign_id,now())).lastrowid
def issue_coupon(c,cid):
    """One live discount coupon per customer. Returns (code, label, expiry)."""
    today=globals()['today']().isoformat()
    r=c.execute("SELECT code,reward_value,expires_at FROM rewards WHERE customer_id=? AND discount_percent>0 AND redeemed=0 AND expires_at>=? ORDER BY id DESC LIMIT 1",(cid,today)).fetchone()
    if r: return r['code'],r['reward_value'],r['expires_at']
    try: pct=max(1,min(100,int(float(setting(c,'coupon_percent','10')))))
    except (TypeError,ValueError): pct=10
    try: days=max(1,min(365,int(float(setting(c,'coupon_valid_days','7')))))
    except (TypeError,ValueError): days=7
    exp=globals()['today']()+timedelta(days=days); dl=setting(c,'order_deadline','')
    if dl and dl>=today and dl<exp.isoformat(): exp=date.fromisoformat(dl)
    code='MERRY-'+__import__('uuid').uuid4().hex[:8].upper()
    while c.execute('SELECT 1 FROM rewards WHERE code=?',(code,)).fetchone():
        code='MERRY-'+__import__('uuid').uuid4().hex[:8].upper()
    label=f'{pct}% off your order'
    c.execute("INSERT INTO rewards(customer_id,code,reward_type,reward_value,expires_at,discount_percent,created_at) VALUES(?,?,?,?,?,?,?)",(cid,code,'Discount',label,exp.isoformat(),pct,now()))
    return code,label,exp.isoformat()
def check_coupon(c,code,cid):
    r=c.execute("SELECT * FROM rewards WHERE code=? AND discount_percent>0",(code,)).fetchone()
    if not r: return False,'That coupon code was not found. Check it and try again.'
    if r['customer_id']!=cid: return False,'This coupon belongs to a different phone number. Use the number you signed up with.'
    if r['redeemed']: return False,'This coupon has already been used.'
    if r['expires_at'] and r['expires_at']<globals()['today']().isoformat(): return False,'This coupon has expired.'
    return True,r['discount_percent']
def notify(c,cid,what,offer,amount,code,extra=''):
    """Called when a lead or order is saved. Never raises."""
    try:
        r=c.execute('SELECT name,phone,service_consent_at FROM customers WHERE id=?',(cid,)).fetchone()
        if not r: return
        first=(r['name'] or 'there').split()[0]
        if setting(c,'auto_confirm','1')=='1' and r['service_consent_at']:
            body=(f"Hi {first}, we received your order for {offer}. Your order code is {code}. We will confirm payment and delivery here shortly. - Merry Crate Co." if what=='order'
                  else f"Hi {first}, here is your Merry Crate coupon: {code} ({extra}). Enter it when you order and the discount is applied. - Merry Crate Co.")
            enqueue(c,r['phone'],r['name'],'WhatsApp',body,'confirmation')
        if setting(c,'owner_alerts','1')=='1':
            amt=f" Rs {int(amount)}" if amount else ''
            enqueue(c,setting(c,'owner_phone',OWNER_PHONE_DEFAULT),'Owner','WhatsApp',f"New {what}: {code} | {r['name']} | {r['phone']} | {offer}{amt}",'owner_alert')
    except Exception as e: print('notify error',e)
def queue_campaign(c,cid,test=False):
    cp=c.execute('SELECT * FROM campaigns WHERE id=?',(cid,)).fetchone()
    if not cp: return {'error':'Campaign not found.'}
    ch=cp['channel']
    if ch not in ('WhatsApp','SMS'): return {'error':'Auto-send supports WhatsApp and SMS. Email campaigns stay manual.'}
    if test: people=[{'name':'Test','phone':setting(c,'test_phone',OWNER_PHONE_DEFAULT)}]
    else:
        if cp['audience']!='consented': return {'error':'Auto-send only goes to customers who opted in to marketing. Set the audience to opted-in customers.'}
        people=[dict(r) for r in c.execute('SELECT name,phone FROM customers WHERE is_demo=0 AND marketing_consent=1 AND COALESCE(opted_out,0)=0')]
    n=0
    for p in people:
        first=(p['name'] or 'there').split()[0]
        body=cp['message'].replace('{name}',first)+('' if test else ' Reply STOP to opt out.')
        if enqueue(c,p['phone'],p['name'],ch,('[TEST] ' if test else '')+body,'test' if test else 'campaign',cid): n+=1
    if not test: c.execute("UPDATE campaigns SET status='Sending' WHERE id=?",(cid,))
    return {'ok':True,'queued':n,'mode':mode(ch)}
def _post(url,payload,headers):
    req=urllib.request.Request(url,json.dumps(payload).encode(),{'Content-Type':'application/json',**headers})
    with urllib.request.urlopen(req,timeout=20) as r: return json.loads(r.read() or b'{}')
def send_whatsapp(phone,body):
    url=f"https://graph.facebook.com/v20.0/{E('WA_PHONE_ID')}/messages"; tpl=E('WA_TEMPLATE')
    if tpl:
        flat=re.sub(r'\s+',' ',body).strip()
        pl={'messaging_product':'whatsapp','to':phone,'type':'template','template':{'name':tpl,'language':{'code':E('WA_LANG','en')},'components':[{'type':'body','parameters':[{'type':'text','text':flat}]}]}}
    else: pl={'messaging_product':'whatsapp','to':phone,'type':'text','text':{'body':body}}
    r=_post(url,pl,{'Authorization':'Bearer '+E('WA_TOKEN')}); return (r.get('messages') or [{}])[0].get('id','')
def send_sms(phone,body):
    r=_post('https://www.fast2sms.com/dev/bulkV2',{'route':'dlt','sender_id':E('DLT_SENDER_ID'),'message':E('DLT_TEMPLATE_ID'),'variables_values':re.sub(r'\s+',' ',body)[:140],'numbers':phone[-10:]},{'authorization':E('FAST2SMS_KEY')})
    if not r.get('return',False): raise RuntimeError(str(r.get('message'))[:200])
    return str(r.get('request_id',''))
def deliver(connect,row):
    ch=row['channel']
    with connect() as c:
        if row['kind']=='campaign' and c.execute('SELECT COALESCE(opted_out,0) FROM customers WHERE phone LIKE ?',('%'+row['phone'][-10:],)).fetchone() in [(1,)]:
            c.execute("UPDATE message_queue SET status='Skipped',error='opted out' WHERE id=?",(row['id'],)); return
    try:
        if mode(ch)=='simulated': st,pid='Simulated','sim-'+str(row['id']); print(f"[SIMULATED {ch}] to {row['phone']}: {row['body'][:90]}")
        else: pid=(send_whatsapp if ch=='WhatsApp' else send_sms)(row['phone'],row['body']); st='Sent'
        with connect() as c: c.execute('UPDATE message_queue SET status=?,provider_id=?,sent_at=?,attempts=attempts+1,error=\'\' WHERE id=?',(st,pid,now(),row['id']))
    except Exception as ex:
        msg=(ex.read().decode()[:200] if isinstance(ex,urllib.error.HTTPError) else str(ex))[:250]
        with connect() as c: c.execute("UPDATE message_queue SET attempts=attempts+1,error=?,status=CASE WHEN attempts+1>=3 THEN 'Failed' ELSE 'Queued' END WHERE id=?",(msg,row['id']))
        time.sleep(5)
def start(connect):
    def loop():
        while True:
            try:
                with connect() as c: row=c.execute("SELECT * FROM message_queue WHERE status='Queued' ORDER BY id LIMIT 1").fetchone()
                if row: deliver(connect,row); time.sleep(1.2)
                else: time.sleep(2)
            except Exception as ex: print('sender error',ex); time.sleep(4)
    threading.Thread(target=loop,daemon=True,name='sender').start()
def status(c):
    counts={r[0]:r[1] for r in c.execute('SELECT status,COUNT(*) FROM message_queue GROUP BY status')}
    recent=[dict(r) for r in c.execute('SELECT id,name,phone,channel,kind,status,error,substr(body,1,80) body,created_at FROM message_queue ORDER BY id DESC LIMIT 25')]
    cp={'issued':c.execute('SELECT COUNT(*) FROM rewards WHERE discount_percent>0').fetchone()[0],'used':c.execute('SELECT COUNT(*) FROM rewards WHERE discount_percent>0 AND redeemed=1').fetchone()[0]}
    return {'coupons':cp,'mode':{'WhatsApp':mode('WhatsApp'),'SMS':mode('SMS')},'counts':counts,'recent':recent,'test_phone':setting(c,'test_phone'),'owner_phone':setting(c,'owner_phone')}
def webhook_optout(connect,payload):
    n=0
    for en in payload.get('entry',[]):
        for ch in en.get('changes',[]):
            for m in ch.get('value',{}).get('messages',[]) or []:
                if (m.get('text',{}).get('body','').strip().lower() in ('stop','unsubscribe','cancel','opt out')):
                    with connect() as c: c.execute("UPDATE customers SET opted_out=1,marketing_consent=0 WHERE phone LIKE ?",('%'+str(m.get('from',''))[-10:],)); n+=1
    return n

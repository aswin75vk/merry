"""Additive CRM services for Merry Crate v15. Uses the existing customer/order IDs."""
import sqlite3, json, re, hashlib
from datetime import datetime, date, timedelta
import messaging   # TZ-01: every timestamp / 'today' comes from the business timezone helpers

STATUSES_SPEND = ('Confirmed','Paid','Preparing','Ready for delivery','Delivered')
FOLLOW_TYPES = ('WhatsApp','Phone call','Corporate enquiry','Payment-status check','Repeat purchase','Birthday','Anniversary','General follow-up')
FOLLOW_PRIORITIES = ('Low','Normal','High','Urgent')
FOLLOW_STATUSES = ('Pending','Completed','Cancelled')
ACTIVITY_TYPES = ('website_visit','product_viewed','product_enquiry_started','christmas_pass_claimed','coupon_viewed','checkout_started','order_placed','corporate_enquiry_received')

def ts(): return messaging.now()
def clean(v,n=2000): return str(v or '').strip()[:n]
def valid_due(value):
    try:
        datetime.fromisoformat(value) if 'T' in value else date.fromisoformat(value)
        return True
    except (TypeError,ValueError):return False
def init_crm(c):
    c.executescript('''
    CREATE TABLE IF NOT EXISTS crm_followups(
      id INTEGER PRIMARY KEY AUTOINCREMENT, customer_id INTEGER, lead_id INTEGER, corporate_lead_id INTEGER,
      title TEXT NOT NULL, description TEXT DEFAULT '', due_at TEXT NOT NULL, followup_type TEXT NOT NULL DEFAULT 'General follow-up',
      priority TEXT NOT NULL DEFAULT 'Normal', status TEXT NOT NULL DEFAULT 'Pending', assigned_to TEXT DEFAULT '',
      created_by INTEGER, created_at TEXT NOT NULL, updated_at TEXT DEFAULT '', completed_at TEXT DEFAULT '',
      request_key TEXT UNIQUE, FOREIGN KEY(customer_id) REFERENCES customers(id), FOREIGN KEY(lead_id) REFERENCES leads(id),
      FOREIGN KEY(corporate_lead_id) REFERENCES corporate_leads(id));
    CREATE TABLE IF NOT EXISTS crm_interactions(
      id INTEGER PRIMARY KEY AUTOINCREMENT, customer_id INTEGER NOT NULL, interaction_type TEXT NOT NULL,
      title TEXT NOT NULL, details TEXT DEFAULT '', outcome TEXT DEFAULT '', owner_id INTEGER, created_at TEXT NOT NULL,
      request_key TEXT UNIQUE, FOREIGN KEY(customer_id) REFERENCES customers(id));
    CREATE TABLE IF NOT EXISTS crm_activity(
      id INTEGER PRIMARY KEY AUTOINCREMENT, event_key TEXT UNIQUE NOT NULL, event_type TEXT NOT NULL,
      customer_id INTEGER, anonymous_session TEXT DEFAULT '', product_id INTEGER, details_json TEXT DEFAULT '{}',
      created_at TEXT NOT NULL, FOREIGN KEY(customer_id) REFERENCES customers(id));
    CREATE TABLE IF NOT EXISTS crm_segment_settings(key TEXT PRIMARY KEY,value TEXT NOT NULL);
    CREATE INDEX IF NOT EXISTS idx_crm_followups_due ON crm_followups(status,due_at);
    CREATE INDEX IF NOT EXISTS idx_orders_crm_customer_status ON orders(customer_id,status,is_demo);
    CREATE INDEX IF NOT EXISTS idx_leads_crm_customer_status ON leads(customer_id,status,is_demo);
    CREATE INDEX IF NOT EXISTS idx_corporate_crm_phone ON corporate_leads(phone,is_demo);
    CREATE INDEX IF NOT EXISTS idx_crm_followups_customer ON crm_followups(customer_id,created_at);
    CREATE INDEX IF NOT EXISTS idx_crm_interactions_customer ON crm_interactions(customer_id,created_at);
    CREATE INDEX IF NOT EXISTS idx_crm_activity_customer_date ON crm_activity(customer_id,created_at);
    CREATE INDEX IF NOT EXISTS idx_crm_activity_type_date ON crm_activity(event_type,created_at);
    CREATE INDEX IF NOT EXISTS idx_crm_activity_session ON crm_activity(anonymous_session,created_at);
    ''')
    c.executescript('''
    CREATE TABLE IF NOT EXISTS crm_timeline_events(
      id INTEGER PRIMARY KEY AUTOINCREMENT, customer_id INTEGER NOT NULL, event_key TEXT NOT NULL UNIQUE,
      event_type TEXT NOT NULL, title TEXT NOT NULL, details TEXT DEFAULT '', origin TEXT NOT NULL DEFAULT 'System',
      source_table TEXT DEFAULT '', source_id INTEGER, created_at TEXT NOT NULL,
      FOREIGN KEY(customer_id) REFERENCES customers(id) ON DELETE CASCADE);
    CREATE INDEX IF NOT EXISTS idx_crm_timeline_customer_date ON crm_timeline_events(customer_id,created_at DESC,id DESC);
    CREATE INDEX IF NOT EXISTS idx_crm_timeline_type_date ON crm_timeline_events(event_type,created_at DESC);
    ''')
    triggers = [
      "CREATE TRIGGER IF NOT EXISTS crm_tl_customer_insert AFTER INSERT ON customers WHEN COALESCE(NEW.is_demo,0)=0 BEGIN INSERT OR IGNORE INTO crm_timeline_events(customer_id,event_key,event_type,title,details,source_table,source_id,created_at) VALUES(NEW.id,'customer:'||NEW.id||':created','customer_created','Customer created','', 'customers',NEW.id,NEW.created_at); END;",
      "CREATE TRIGGER IF NOT EXISTS crm_tl_customer_corporate_link AFTER INSERT ON customers WHEN COALESCE(NEW.is_demo,0)=0 BEGIN INSERT OR IGNORE INTO crm_timeline_events(customer_id,event_key,event_type,title,details,source_table,source_id,created_at) SELECT NEW.id,'corporate:'||co.id||':created','corporate_enquiry_created','Corporate enquiry created',COALESCE(co.company,'')||' · '||COALESCE(co.quantity,'')||' units','corporate_leads',co.id,co.created_at FROM corporate_leads co WHERE co.phone=NEW.phone AND COALESCE(co.is_demo,0)=0; END;",
      "CREATE TRIGGER IF NOT EXISTS crm_tl_lead_insert AFTER INSERT ON leads WHEN NEW.customer_id IS NOT NULL AND COALESCE(NEW.is_demo,0)=0 BEGIN INSERT OR IGNORE INTO crm_timeline_events(customer_id,event_key,event_type,title,details,source_table,source_id,created_at) SELECT NEW.customer_id,'lead:'||NEW.id||':created','lead_created','Lead created',COALESCE(NEW.offer,''),'leads',NEW.id,NEW.created_at WHERE EXISTS(SELECT 1 FROM customers WHERE id=NEW.customer_id AND COALESCE(is_demo,0)=0); END;",
      "CREATE TRIGGER IF NOT EXISTS crm_tl_lead_update AFTER UPDATE OF status ON leads WHEN OLD.status IS NOT NEW.status AND NEW.customer_id IS NOT NULL AND COALESCE(NEW.is_demo,0)=0 BEGIN INSERT OR IGNORE INTO crm_timeline_events(customer_id,event_key,event_type,title,details,source_table,source_id,created_at) SELECT NEW.customer_id,'lead:'||NEW.id||':status:'||COALESCE(NEW.updated_at,datetime('now',COALESCE((SELECT value FROM settings WHERE key='tz_sql_modifier'),'+330 minutes')))||':'||NEW.status,'lead_status_changed','Lead status changed',COALESCE(OLD.status,'')||' → '||COALESCE(NEW.status,''),'leads',NEW.id,COALESCE(NULLIF(NEW.updated_at,''),datetime('now',COALESCE((SELECT value FROM settings WHERE key='tz_sql_modifier'),'+330 minutes'))) WHERE EXISTS(SELECT 1 FROM customers WHERE id=NEW.customer_id AND COALESCE(is_demo,0)=0); END;",
      "CREATE TRIGGER IF NOT EXISTS crm_tl_order_insert AFTER INSERT ON orders WHEN NEW.customer_id IS NOT NULL AND COALESCE(NEW.is_demo,0)=0 BEGIN INSERT OR IGNORE INTO crm_timeline_events(customer_id,event_key,event_type,title,details,source_table,source_id,created_at) SELECT NEW.customer_id,'order:'||NEW.id||':created','order_placed','Order placed',COALESCE(NEW.order_code,CAST(NEW.id AS TEXT))||' · '||COALESCE(NEW.offer,''),'orders',NEW.id,NEW.created_at WHERE EXISTS(SELECT 1 FROM customers WHERE id=NEW.customer_id AND COALESCE(is_demo,0)=0); END;",
      "CREATE TRIGGER IF NOT EXISTS crm_tl_order_update AFTER UPDATE OF status ON orders WHEN OLD.status IS NOT NEW.status AND NEW.customer_id IS NOT NULL AND COALESCE(NEW.is_demo,0)=0 BEGIN INSERT OR IGNORE INTO crm_timeline_events(customer_id,event_key,event_type,title,details,source_table,source_id,created_at) SELECT NEW.customer_id,'order:'||NEW.id||':status:'||COALESCE(NEW.updated_at,datetime('now',COALESCE((SELECT value FROM settings WHERE key='tz_sql_modifier'),'+330 minutes')))||':'||NEW.status,CASE WHEN NEW.status='Cancelled' THEN 'order_cancelled' ELSE 'order_status_changed' END,CASE WHEN NEW.status='Cancelled' THEN 'Order cancelled' ELSE 'Order status changed' END,COALESCE(OLD.status,'')||' → '||COALESCE(NEW.status,''),'orders',NEW.id,COALESCE(NULLIF(NEW.updated_at,''),datetime('now',COALESCE((SELECT value FROM settings WHERE key='tz_sql_modifier'),'+330 minutes'))) WHERE EXISTS(SELECT 1 FROM customers WHERE id=NEW.customer_id AND COALESCE(is_demo,0)=0); END;",
      "CREATE TRIGGER IF NOT EXISTS crm_tl_reward_insert AFTER INSERT ON rewards WHEN NEW.customer_id IS NOT NULL AND COALESCE(NEW.is_demo,0)=0 BEGIN INSERT OR IGNORE INTO crm_timeline_events(customer_id,event_key,event_type,title,details,source_table,source_id,created_at) SELECT NEW.customer_id,'reward:'||NEW.id||':issued','coupon_issued','Coupon issued',COALESCE(NEW.code,''),'rewards',NEW.id,NEW.created_at WHERE EXISTS(SELECT 1 FROM customers WHERE id=NEW.customer_id AND COALESCE(is_demo,0)=0); END;",
      "CREATE TRIGGER IF NOT EXISTS crm_tl_reward_update AFTER UPDATE OF redeemed ON rewards WHEN OLD.redeemed=0 AND NEW.redeemed=1 AND NEW.customer_id IS NOT NULL AND COALESCE(NEW.is_demo,0)=0 BEGIN INSERT OR IGNORE INTO crm_timeline_events(customer_id,event_key,event_type,title,details,source_table,source_id,created_at) SELECT NEW.customer_id,'reward:'||NEW.id||':redeemed','coupon_redeemed','Coupon redeemed',COALESCE(NEW.code,''),'rewards',NEW.id,COALESCE(NULLIF(NEW.redeemed_at,''),datetime('now',COALESCE((SELECT value FROM settings WHERE key='tz_sql_modifier'),'+330 minutes'))) WHERE EXISTS(SELECT 1 FROM customers WHERE id=NEW.customer_id AND COALESCE(is_demo,0)=0); END;",
      "CREATE TRIGGER IF NOT EXISTS crm_tl_corporate_insert AFTER INSERT ON corporate_leads WHEN COALESCE(NEW.is_demo,0)=0 BEGIN INSERT OR IGNORE INTO crm_timeline_events(customer_id,event_key,event_type,title,details,source_table,source_id,created_at) SELECT c.id,'corporate:'||NEW.id||':created','corporate_enquiry_created','Corporate enquiry created',COALESCE(NEW.company,'')||' · '||COALESCE(NEW.quantity,'')||' units','corporate_leads',NEW.id,NEW.created_at FROM customers c WHERE c.phone=NEW.phone AND COALESCE(c.is_demo,0)=0; END;",
      "CREATE TRIGGER IF NOT EXISTS crm_tl_corporate_update AFTER UPDATE OF status,converted_order_id ON corporate_leads WHEN (OLD.status IS NOT NEW.status OR OLD.converted_order_id IS NOT NEW.converted_order_id) AND COALESCE(NEW.is_demo,0)=0 BEGIN INSERT OR IGNORE INTO crm_timeline_events(customer_id,event_key,event_type,title,details,source_table,source_id,created_at) SELECT c.id,'corporate:'||NEW.id||CASE WHEN NEW.status='Converted' OR NEW.converted_order_id IS NOT NULL THEN ':converted' ELSE ':status:'||COALESCE(NEW.status,'') END,'corporate_enquiry_converted','Corporate enquiry converted',COALESCE(NEW.company,'')||' · Order #'||COALESCE(NEW.converted_order_id,''),'corporate_leads',NEW.id,datetime('now',COALESCE((SELECT value FROM settings WHERE key='tz_sql_modifier'),'+330 minutes')) FROM customers c WHERE c.phone=NEW.phone AND COALESCE(c.is_demo,0)=0 AND (NEW.status='Converted' OR NEW.converted_order_id IS NOT NULL); END;",
      "CREATE TRIGGER IF NOT EXISTS crm_tl_referral_insert AFTER INSERT ON referrals WHEN NEW.referrer_id IS NOT NULL BEGIN INSERT OR IGNORE INTO crm_timeline_events(customer_id,event_key,event_type,title,details,source_table,source_id,created_at) SELECT NEW.referrer_id,'referral:'||NEW.id||':created','referral_created','Referral created',COALESCE(NEW.referred_name,'')||' · '||COALESCE(NEW.code,''),'referrals',NEW.id,NEW.created_at WHERE EXISTS(SELECT 1 FROM customers WHERE id=NEW.referrer_id AND COALESCE(is_demo,0)=0); END;",
      "CREATE TRIGGER IF NOT EXISTS crm_tl_referral_update AFTER UPDATE OF status,reward_eligible ON referrals WHEN OLD.status IS NOT NEW.status OR OLD.reward_eligible IS NOT NEW.reward_eligible BEGIN INSERT OR IGNORE INTO crm_timeline_events(customer_id,event_key,event_type,title,details,source_table,source_id,created_at) SELECT NEW.referrer_id,'referral:'||NEW.id||':status:'||COALESCE(NEW.status,'')||':'||COALESCE(NEW.reward_eligible,0),'referral_completed','Referral completed or rewarded',COALESCE(NEW.status,'')||CASE WHEN NEW.reward_eligible=1 THEN ' · Reward eligible' ELSE '' END,'referrals',NEW.id,datetime('now',COALESCE((SELECT value FROM settings WHERE key='tz_sql_modifier'),'+330 minutes')) WHERE EXISTS(SELECT 1 FROM customers WHERE id=NEW.referrer_id AND COALESCE(is_demo,0)=0); END;",
      "CREATE TRIGGER IF NOT EXISTS crm_tl_review_insert AFTER INSERT ON reviews WHEN NEW.customer_id IS NOT NULL BEGIN INSERT OR IGNORE INTO crm_timeline_events(customer_id,event_key,event_type,title,details,source_table,source_id,created_at) SELECT NEW.customer_id,'review:'||NEW.id||':created','review_submitted','Review submitted','Rating: '||COALESCE(NEW.rating,''),'reviews',NEW.id,NEW.created_at WHERE EXISTS(SELECT 1 FROM customers WHERE id=NEW.customer_id AND COALESCE(is_demo,0)=0); END;",
      "CREATE TRIGGER IF NOT EXISTS crm_tl_note_insert AFTER INSERT ON notes WHEN NEW.customer_id IS NOT NULL BEGIN INSERT OR IGNORE INTO crm_timeline_events(customer_id,event_key,event_type,title,details,origin,source_table,source_id,created_at) SELECT NEW.customer_id,'note:'||NEW.id||':created','private_note_added','Private note added','Owner note','Owner','notes',NEW.id,NEW.created_at WHERE EXISTS(SELECT 1 FROM customers WHERE id=NEW.customer_id AND COALESCE(is_demo,0)=0); END;",
      "CREATE TRIGGER IF NOT EXISTS crm_tl_followup_insert AFTER INSERT ON crm_followups WHEN NEW.customer_id IS NOT NULL BEGIN INSERT OR IGNORE INTO crm_timeline_events(customer_id,event_key,event_type,title,details,origin,source_table,source_id,created_at) SELECT NEW.customer_id,'followup:'||NEW.id||':created','followup_created','Follow-up created',NEW.title,'Owner','crm_followups',NEW.id,NEW.created_at WHERE EXISTS(SELECT 1 FROM customers WHERE id=NEW.customer_id AND COALESCE(is_demo,0)=0); END;",
      "CREATE TRIGGER IF NOT EXISTS crm_tl_followup_update AFTER UPDATE OF status ON crm_followups WHEN OLD.status IS NOT NEW.status AND NEW.customer_id IS NOT NULL BEGIN INSERT OR IGNORE INTO crm_timeline_events(customer_id,event_key,event_type,title,details,origin,source_table,source_id,created_at) SELECT NEW.customer_id,'followup:'||NEW.id||':status:'||NEW.status||':'||COALESCE(NEW.updated_at,datetime('now',COALESCE((SELECT value FROM settings WHERE key='tz_sql_modifier'),'+330 minutes'))),'followup_'||lower(NEW.status),'Follow-up '||lower(NEW.status),NEW.title,'Owner','crm_followups',NEW.id,COALESCE(NULLIF(NEW.updated_at,''),datetime('now',COALESCE((SELECT value FROM settings WHERE key='tz_sql_modifier'),'+330 minutes'))) WHERE EXISTS(SELECT 1 FROM customers WHERE id=NEW.customer_id AND COALESCE(is_demo,0)=0); END;",
      "CREATE TRIGGER IF NOT EXISTS crm_tl_interaction_insert AFTER INSERT ON crm_interactions BEGIN INSERT OR IGNORE INTO crm_timeline_events(customer_id,event_key,event_type,title,details,origin,source_table,source_id,created_at) SELECT NEW.customer_id,'interaction:'||NEW.id||':created',CASE WHEN NEW.interaction_type='Owner note' THEN 'private_note_added' ELSE 'interaction_recorded' END,NEW.title,COALESCE(NEW.details,'')||CASE WHEN COALESCE(NEW.outcome,'')<>'' THEN ' · '||NEW.outcome ELSE '' END,'Owner','crm_interactions',NEW.id,NEW.created_at WHERE EXISTS(SELECT 1 FROM customers WHERE id=NEW.customer_id AND COALESCE(is_demo,0)=0); END;",
      "CREATE TRIGGER IF NOT EXISTS crm_tl_activity_insert AFTER INSERT ON crm_activity WHEN NEW.customer_id IS NOT NULL BEGIN INSERT OR IGNORE INTO crm_timeline_events(customer_id,event_key,event_type,title,details,source_table,source_id,created_at) SELECT NEW.customer_id,'activity:'||NEW.id||':created','customer_activity',replace(NEW.event_type,'_',' '),'','crm_activity',NEW.id,NEW.created_at WHERE EXISTS(SELECT 1 FROM customers WHERE id=NEW.customer_id AND COALESCE(is_demo,0)=0); END;",
      "CREATE TRIGGER IF NOT EXISTS crm_tl_activity_link AFTER UPDATE OF customer_id ON crm_activity WHEN OLD.customer_id IS NULL AND NEW.customer_id IS NOT NULL BEGIN INSERT OR IGNORE INTO crm_timeline_events(customer_id,event_key,event_type,title,details,source_table,source_id,created_at) SELECT NEW.customer_id,'activity:'||NEW.id||':linked','customer_activity',replace(NEW.event_type,'_',' '),'Identified activity session','crm_activity',NEW.id,NEW.created_at WHERE EXISTS(SELECT 1 FROM customers WHERE id=NEW.customer_id AND COALESCE(is_demo,0)=0); END;"
    ]
    for trigger in triggers:
        c.execute('DROP TRIGGER IF EXISTS '+re.search(r'TRIGGER IF NOT EXISTS (\w+)',trigger).group(1))   # TZ-01: re-create so existing DBs pick up business-time stamps
        c.execute(trigger)
    # Backfill only reliable source creation timestamps, never inferred status changes.
    backfills = [
      "INSERT OR IGNORE INTO crm_timeline_events(customer_id,event_key,event_type,title,source_table,source_id,created_at) SELECT id,'customer:'||id||':created','customer_created','Customer created','customers',id,created_at FROM customers WHERE COALESCE(is_demo,0)=0",
      "INSERT OR IGNORE INTO crm_timeline_events(customer_id,event_key,event_type,title,details,source_table,source_id,created_at) SELECT customer_id,'lead:'||id||':created','lead_created','Lead created',COALESCE(offer,''),'leads',id,created_at FROM leads WHERE customer_id IS NOT NULL AND COALESCE(is_demo,0)=0 AND EXISTS(SELECT 1 FROM customers WHERE customers.id=leads.customer_id AND COALESCE(customers.is_demo,0)=0)",
      "INSERT OR IGNORE INTO crm_timeline_events(customer_id,event_key,event_type,title,details,source_table,source_id,created_at) SELECT customer_id,'order:'||id||':created','order_placed','Order placed',COALESCE(order_code,CAST(id AS TEXT))||' · '||COALESCE(offer,''),'orders',id,created_at FROM orders WHERE customer_id IS NOT NULL AND COALESCE(is_demo,0)=0 AND EXISTS(SELECT 1 FROM customers WHERE customers.id=orders.customer_id AND COALESCE(customers.is_demo,0)=0)",
      "INSERT OR IGNORE INTO crm_timeline_events(customer_id,event_key,event_type,title,details,source_table,source_id,created_at) SELECT customer_id,'reward:'||id||':issued','coupon_issued','Coupon issued',COALESCE(code,''),'rewards',id,created_at FROM rewards WHERE customer_id IS NOT NULL AND COALESCE(is_demo,0)=0 AND EXISTS(SELECT 1 FROM customers WHERE customers.id=rewards.customer_id AND COALESCE(customers.is_demo,0)=0)",
      "INSERT OR IGNORE INTO crm_timeline_events(customer_id,event_key,event_type,title,details,source_table,source_id,created_at) SELECT customer_id,'reward:'||id||':redeemed','coupon_redeemed','Coupon redeemed',COALESCE(code,''),'rewards',id,redeemed_at FROM rewards WHERE customer_id IS NOT NULL AND redeemed=1 AND COALESCE(redeemed_at,'')<>'' AND COALESCE(is_demo,0)=0 AND EXISTS(SELECT 1 FROM customers WHERE customers.id=rewards.customer_id AND COALESCE(customers.is_demo,0)=0)",
      "INSERT OR IGNORE INTO crm_timeline_events(customer_id,event_key,event_type,title,details,source_table,source_id,created_at) SELECT referrer_id,'referral:'||id||':created','referral_created','Referral created',COALESCE(referred_name,'')||' · '||COALESCE(code,''),'referrals',id,created_at FROM referrals WHERE referrer_id IS NOT NULL AND COALESCE(is_demo,0)=0 AND EXISTS(SELECT 1 FROM customers WHERE customers.id=referrals.referrer_id AND COALESCE(customers.is_demo,0)=0)",
      "INSERT OR IGNORE INTO crm_timeline_events(customer_id,event_key,event_type,title,details,source_table,source_id,created_at) SELECT customer_id,'review:'||id||':created','review_submitted','Review submitted','Rating: '||COALESCE(rating,''),'reviews',id,created_at FROM reviews WHERE customer_id IS NOT NULL AND COALESCE(is_demo,0)=0 AND EXISTS(SELECT 1 FROM customers WHERE customers.id=reviews.customer_id AND COALESCE(customers.is_demo,0)=0)",
      "INSERT OR IGNORE INTO crm_timeline_events(customer_id,event_key,event_type,title,details,origin,source_table,source_id,created_at) SELECT customer_id,'note:'||id||':created','private_note_added','Private note added','Owner note','Owner','notes',id,created_at FROM notes WHERE customer_id IS NOT NULL AND EXISTS(SELECT 1 FROM customers WHERE customers.id=notes.customer_id AND COALESCE(customers.is_demo,0)=0)",
      "INSERT OR IGNORE INTO crm_timeline_events(customer_id,event_key,event_type,title,details,source_table,source_id,created_at) SELECT c.id,'corporate:'||co.id||':created','corporate_enquiry_created','Corporate enquiry created',COALESCE(co.company,'')||' · '||COALESCE(co.quantity,'')||' units','corporate_leads',co.id,co.created_at FROM corporate_leads co JOIN customers c ON c.phone=co.phone WHERE COALESCE(co.is_demo,0)=0 AND COALESCE(c.is_demo,0)=0",
      "INSERT OR IGNORE INTO crm_timeline_events(customer_id,event_key,event_type,title,details,source_table,source_id,created_at) SELECT c.id,'corporate:'||co.id||':converted','corporate_enquiry_converted','Corporate enquiry converted',COALESCE(co.company,'')||' · Order #'||co.converted_order_id,'corporate_leads',co.id,o.created_at FROM corporate_leads co JOIN customers c ON c.phone=co.phone JOIN orders o ON o.id=co.converted_order_id WHERE co.converted_order_id IS NOT NULL AND COALESCE(co.is_demo,0)=0 AND COALESCE(c.is_demo,0)=0",
      "INSERT OR IGNORE INTO crm_timeline_events(customer_id,event_key,event_type,title,details,origin,source_table,source_id,created_at) SELECT customer_id,'interaction:'||id||':created','interaction_recorded',title,COALESCE(details,'')||CASE WHEN COALESCE(outcome,'')<>'' THEN ' · '||outcome ELSE '' END,'Owner','crm_interactions',id,created_at FROM crm_interactions WHERE EXISTS(SELECT 1 FROM customers WHERE customers.id=crm_interactions.customer_id AND COALESCE(customers.is_demo,0)=0)",
      "INSERT OR IGNORE INTO crm_timeline_events(customer_id,event_key,event_type,title,details,origin,source_table,source_id,created_at) SELECT customer_id,'followup:'||id||':created','followup_created','Follow-up created',title,'Owner','crm_followups',id,created_at FROM crm_followups WHERE customer_id IS NOT NULL AND EXISTS(SELECT 1 FROM customers WHERE customers.id=crm_followups.customer_id AND COALESCE(customers.is_demo,0)=0)",
      "INSERT OR IGNORE INTO crm_timeline_events(customer_id,event_key,event_type,title,details,source_table,source_id,created_at) SELECT customer_id,'activity:'||id||':created','customer_activity',replace(event_type,'_',' '),'','crm_activity',id,created_at FROM crm_activity WHERE customer_id IS NOT NULL AND EXISTS(SELECT 1 FROM customers WHERE customers.id=crm_activity.customer_id AND COALESCE(customers.is_demo,0)=0)"
    ]
    for sql in backfills: c.execute(sql)
    defaults={'inactive_days':'90','vip_spend':'10000','high_value_spend':'5000','medium_value_spend':'2000','spend_statuses':','.join(STATUSES_SPEND)}
    for k,v in defaults.items(): c.execute('INSERT OR IGNORE INTO crm_segment_settings VALUES(?,?)',(k,v))

def settings(c): return {r['key']:r['value'] for r in c.execute('SELECT * FROM crm_segment_settings')}
def spend_sql(c):
    s=settings(c); allowed=[x for x in s.get('spend_statuses','').split(',') if x in STATUSES_SPEND]
    if not allowed: allowed=list(STATUSES_SPEND)
    return ','.join("'"+x+"'" for x in allowed)
def metrics(c,cid):
    allowed=spend_sql(c)
    r=c.execute(f'''SELECT COUNT(*) n,COALESCE(SUM(amount),0) total,MIN(date(created_at)) first_date,
      MAX(date(created_at)) last_date,COALESCE(SUM(COALESCE(discount_amount,0)),0) discounts
      FROM (SELECT amount,created_at,0 discount_amount FROM orders WHERE customer_id=? AND is_demo=0 AND status IN ({allowed}))''',(cid,)).fetchone()
    # Discount field is not present in v14.3; keep the output explicit rather than estimating.
    n=int(r['n']); total=float(r['total'] or 0)
    dates=[x['d'] for x in c.execute(f"SELECT date(created_at) d FROM orders WHERE customer_id=? AND is_demo=0 AND status IN ({allowed}) ORDER BY date(created_at)",(cid,)) if x['d']]
    gaps=[]
    for a,b in zip(dates,dates[1:]):
        try:gaps.append((date.fromisoformat(b)-date.fromisoformat(a)).days)
        except:pass
    last=r['last_date']; days=None
    if last:
        try: days=(messaging.today()-date.fromisoformat(last)).days
        except: pass
    s=settings(c); vip=float(s.get('vip_spend','10000')); high=float(s.get('high_value_spend','5000')); med=float(s.get('medium_value_spend','2000'))
    category='No purchase' if not n else ('VIP' if total>=vip else 'High value' if total>=high else 'Medium value' if total>=med else 'Low')
    return {'total_spending':round(total,2),'completed_orders':n,'average_order_value':round(total/n,2) if n else 0,'first_purchase_date':r['first_date'],'most_recent_purchase_date':last,'days_since_last_purchase':days,'average_days_between_purchases':round(sum(gaps)/len(gaps),1) if gaps else None,'total_discounts_received':None,'discounts_note':'Not tracked reliably in v14.3; not estimated.','customer_lifetime_value':round(total,2),'value_category':category}

def link_session(c,session,cid):
    session=clean(session,80)
    if cid and re.fullmatch(r'[a-f0-9-]{20,80}',session) and c.execute('SELECT 1 FROM customers WHERE id=? AND is_demo=0',(int(cid),)).fetchone():
        c.execute('UPDATE crm_activity SET customer_id=? WHERE anonymous_session=? AND customer_id IS NULL',(int(cid),session))

def customer_detail(c,cid):
    cust=c.execute('SELECT * FROM customers WHERE id=? AND is_demo=0',(cid,)).fetchone()
    if not cust:return None
    d=dict(cust); d['clv']=metrics(c,cid)
    d['leads']=[dict(x) for x in c.execute('SELECT * FROM leads WHERE customer_id=? AND COALESCE(is_demo,0)=0 ORDER BY created_at DESC',(cid,))]
    d['orders']=[dict(x) for x in c.execute('SELECT * FROM orders WHERE customer_id=? AND COALESCE(is_demo,0)=0 ORDER BY created_at DESC',(cid,))]
    d['rewards']=[dict(x) for x in c.execute('SELECT id,code,reward_type,reward_value,expires_at,redeemed,redeemed_at,created_at FROM rewards WHERE customer_id=? AND COALESCE(is_demo,0)=0 ORDER BY created_at DESC',(cid,))]
    d['referrals']=[dict(x) for x in c.execute('SELECT * FROM referrals WHERE referrer_id=? AND COALESCE(is_demo,0)=0 ORDER BY created_at DESC',(cid,))]
    d['reviews']=[dict(x) for x in c.execute('SELECT * FROM reviews WHERE customer_id=? AND COALESCE(is_demo,0)=0 ORDER BY created_at DESC',(cid,))]
    d['followups']=[dict(x) for x in c.execute('SELECT * FROM crm_followups WHERE customer_id=? ORDER BY due_at',(cid,))]
    d['notes']=[dict(x) for x in c.execute('SELECT * FROM notes WHERE customer_id=? ORDER BY created_at DESC',(cid,))]
    d['interactions']=[dict(x) for x in c.execute('SELECT * FROM crm_interactions WHERE customer_id=? ORDER BY created_at DESC',(cid,))]
    d['corporate_enquiries']=[dict(x) for x in c.execute('SELECT * FROM corporate_leads WHERE phone=? AND COALESCE(is_demo,0)=0 ORDER BY created_at DESC',(d.get('phone'),))]
    d['timeline_events']=[dict(x) for x in c.execute('SELECT * FROM crm_timeline_events WHERE customer_id=? ORDER BY created_at DESC,id DESC LIMIT 500',(cid,))]
    return d

def timeline(c,cid):
    rows=c.execute('SELECT event_type,title,created_at,origin,details,source_table,source_id,id FROM crm_timeline_events WHERE customer_id=? ORDER BY created_at DESC,id DESC LIMIT 500',(cid,)).fetchall()
    events=[dict(r) for r in rows]
    # Include legacy owner activity that predates persistent timeline events.
    for r in c.execute("SELECT * FROM activity_log WHERE entity_type='customer' AND entity_id=? AND action!='Created manually' ORDER BY created_at DESC",(cid,)):
        if not any(e.get('source_table')=='activity_log' and e.get('source_id')==r['id'] for e in events):
            events.append({'event_type':'legacy_activity','title':r['action'],'created_at':r['created_at'],'origin':'System','details':r['details'],'source_table':'activity_log','source_id':r['id']})
    events.sort(key=lambda x:(x.get('created_at') or '',int(x.get('id') or 0)),reverse=True)
    return events[:500]

def segment_rows(c,segment,filters):
    allowed=spend_sql(c); inactive=int(float(settings(c).get('inactive_days','90') or 90))
    base=f'''SELECT c.*,SUM(CASE WHEN o.status IN ({allowed}) THEN 1 ELSE 0 END) purchase_count,COALESCE(SUM(CASE WHEN o.status IN ({allowed}) THEN o.amount ELSE 0 END),0) total_spending,
      MAX(CASE WHEN o.status IN ({allowed}) THEN date(o.created_at) END) last_purchase
      FROM customers c LEFT JOIN orders o ON o.customer_id=c.id AND o.is_demo=0
      WHERE c.is_demo=0 GROUP BY c.id'''
    rows=[dict(x) for x in c.execute(base)]
    today=messaging.today()
    def parse(v):
        try:return date.fromisoformat(v[:10])
        except:return None
    out=[]
    for r in rows:
        n=int(r['purchase_count']); total=float(r['total_spending']); last=parse(r['last_purchase']); created=parse(r['created_at'] or '')
        age=(today-last).days if last else None
        bday=parse(r['birthday'] or ''); ann=parse(r['anniversary'] or '')
        
        def within_30(dt):
            if not dt:return False
            try:nxt=dt.replace(year=today.year)
            except ValueError:nxt=dt.replace(year=today.year,day=28)
            if nxt<today:
                try:nxt=nxt.replace(year=today.year+1)
                except ValueError:nxt=nxt.replace(year=today.year+1,day=28)
            return (nxt-today).days<=30
        birthday=within_30(bday); anniversary=within_30(ann)
        pending=c.execute("SELECT 1 FROM leads WHERE customer_id=? AND COALESCE(is_demo,0)=0 AND status NOT IN ('Converted','Lost','Not interested') LIMIT 1",(r['id'],)).fetchone()
        corporate_pending=c.execute("SELECT 1 FROM corporate_leads WHERE phone=? AND is_demo=0 AND status!='Converted' LIMIT 1",(r['phone'],)).fetchone()
        corp=c.execute("SELECT 1 FROM corporate_leads WHERE phone=? AND is_demo=0 LIMIT 1",(r['phone'],)).fetchone() or c.execute("SELECT 1 FROM orders WHERE customer_id=? AND kind='Corporate' AND is_demo=0 LIMIT 1",(r['id'],)).fetchone()
        cond={'all':True,'new':created and 0<=(today-created).days<=30,'repeat':n>=2,'vip':bool(r['vip']) or total>=float(settings(c).get('vip_spend','10000')),'high_spending':total>=float(settings(c).get('high_value_spend','5000')),'inactive':n>0 and age is not None and age>=inactive,'never_purchased':n==0,'recent_purchasers':age is not None and age<=30,'birthday':birthday,'anniversary':anniversary,'corporate':bool(corp),'pending_enquiries':bool(pending or corporate_pending)}
        if not cond.get(segment,False):continue
        ok=True
        for k,v in filters.items():
            if v in ('',None):continue
            if k=='purchase_min' and n<int(v):ok=False
            elif k=='purchase_max' and n>int(v):ok=False
            elif k=='spend_min' and total<float(v):ok=False
            elif k=='spend_max' and total>float(v):ok=False
            elif k=='source' and (r['source'] or '')!=v:ok=False
            elif k=='value_category' and metrics(c,r['id'])['value_category'].lower()!=v.lower():ok=False
            elif k=='last_purchase_before' and (not last or last.isoformat()>v[:10]):ok=False
            elif k=='last_purchase_after' and (not last or last.isoformat()<v[:10]):ok=False
            elif k=='search' and v.lower() not in ((r.get('name') or '')+' '+(r.get('phone') or '')).lower():ok=False
            elif k=='activity':
                recent=c.execute("SELECT 1 FROM crm_activity WHERE customer_id=? AND created_at>=? LIMIT 1",(r['id'],messaging.cutoff(days=30))).fetchone()
                if (v=='active' and not recent) or (v=='inactive' and recent):ok=False
            elif k=='registered_after' and (not created or created.isoformat()<v):ok=False
            elif k=='registered_before' and (not created or created.isoformat()>v):ok=False
        if ok: out.append(r)
    return out

def get(c,path,query):
    if path=='/api/admin/crm':
        allc=[dict(x) for x in c.execute('SELECT * FROM customers WHERE is_demo=0')]
        counts={k:len(segment_rows(c,k,{})) for k in ['all','new','repeat','vip','high_spending','inactive','never_purchased','recent_purchasers','birthday','anniversary','corporate','pending_enquiries']}
        allowed=spend_sql(c); total=float(c.execute(f"SELECT COALESCE(SUM(amount),0) FROM orders WHERE is_demo=0 AND status IN ({allowed})").fetchone()[0] or 0)
        repeat=float(c.execute(f"SELECT COALESCE(SUM(amount),0) FROM orders WHERE is_demo=0 AND status IN ({allowed}) AND customer_id IN (SELECT customer_id FROM orders WHERE is_demo=0 AND status IN ({allowed}) GROUP BY customer_id HAVING COUNT(*)>=2)").fetchone()[0] or 0)
        customers=len(allc); purchasers=c.execute(f"SELECT COUNT(DISTINCT customer_id) FROM orders WHERE is_demo=0 AND status IN ({allowed})").fetchone()[0]; repeaters=c.execute(f"SELECT COUNT(*) FROM (SELECT customer_id FROM orders WHERE is_demo=0 AND status IN ({allowed}) GROUP BY customer_id HAVING COUNT(*)>=2)").fetchone()[0]
        avg=total/purchasers if purchasers else 0
        top=[]
        for x in c.execute('SELECT id FROM customers WHERE is_demo=0'):
            m=metrics(c,x['id']); top.append({'id':x['id'],'name':c.execute('SELECT name FROM customers WHERE id=?',(x['id'],)).fetchone()[0],**m})
        top.sort(key=lambda x:x['total_spending'],reverse=True)
        due=[dict(x) for x in c.execute("SELECT f.*,c.name customer_name,c.phone FROM crm_followups f LEFT JOIN customers c ON c.id=f.customer_id WHERE f.status='Pending' AND date(f.due_at)<=mc_today() ORDER BY f.due_at LIMIT 20")]
        upcoming=[dict(x) for x in c.execute("SELECT f.*,c.name customer_name,c.phone FROM crm_followups f LEFT JOIN customers c ON c.id=f.customer_id WHERE f.status='Pending' AND date(f.due_at)>mc_today() ORDER BY f.due_at LIMIT 20")]
        recent=[dict(x) for x in c.execute('SELECT a.*,c.name customer_name FROM crm_activity a LEFT JOIN customers c ON c.id=a.customer_id ORDER BY a.id DESC LIMIT 20')]
        top_products=[dict(x) for x in c.execute("SELECT p.id,p.name,COUNT(a.id) views FROM crm_activity a JOIN products p ON p.id=a.product_id WHERE a.event_type='product_viewed' GROUP BY p.id ORDER BY views DESC LIMIT 10")]
        coupons_no_purchase=[dict(x) for x in c.execute("SELECT r.customer_id,c.name,c.phone,r.code,r.created_at FROM rewards r JOIN customers c ON c.id=r.customer_id WHERE c.is_demo=0 AND r.is_demo=0 AND NOT EXISTS (SELECT 1 FROM orders o WHERE o.customer_id=c.id AND o.is_demo=0 AND o.status IN ("+spend_sql(c)+")) ORDER BY r.created_at DESC LIMIT 50")]
        anonymous_checkout_abandonments=int(c.execute("SELECT COUNT(DISTINCT anonymous_session) FROM crm_activity a WHERE a.event_type='checkout_started' AND a.customer_id IS NULL AND NOT EXISTS (SELECT 1 FROM crm_activity b WHERE b.anonymous_session=a.anonymous_session AND b.event_type='order_placed' AND b.created_at>=a.created_at)").fetchone()[0])
        return {'counts':counts,'top_products':top_products,'coupon_claimed_no_purchase':coupons_no_purchase,'anonymous_checkout_sessions_without_order':anonymous_checkout_abandonments,'analytics':{'total_customer_spending':total,'repeat_customer_revenue':repeat,'average_customer_value':round(avg,2),'repeat_purchase_rate':round(repeaters/purchasers*100,1) if purchasers else 0,'new_vs_repeat':{'new':max(0,purchasers-repeaters),'repeat':repeaters}},'top_customers':top[:10],'due_today':due,'overdue': [x for x in due if (x.get('due_at') or '')[:10]<messaging.today().isoformat()],'upcoming':upcoming,'recent_activity':recent,'customer_count':customers,'settings':settings(c)}
    if path=='/api/admin/crm/segments':
        seg=clean(query.get('segment',['all'])[0],50); valid=['all','new','repeat','vip','high_spending','inactive','never_purchased','recent_purchasers','birthday','anniversary','corporate','pending_enquiries']
        if seg not in valid: raise ValueError('Unknown customer segment.')
        filters={k:query.get(k,[''])[0] for k in ['purchase_min','purchase_max','spend_min','spend_max','last_purchase_before','last_purchase_after','registered_after','registered_before','source','value_category','activity','search']}
        rows=segment_rows(c,seg,filters); total_count=len(rows)
        try: page=max(1,int(query.get('page',['1'])[0] or 1)); per_page=max(1,min(200,int(query.get('per_page',['50'])[0] or 50)))
        except ValueError: raise ValueError('Invalid pagination values.')
        export=query.get('export',[''])[0]=='1'
        if not export: rows=rows[(page-1)*per_page:page*per_page]
        customers=[{'id':r['id'],'name':r['name'],'phone':r['phone'],'email':r['email'],'source':r['source'],'created_at':r['created_at'],'purchase_count':r['purchase_count'],'total_spending':r['total_spending'],'last_purchase':r['last_purchase'],'marketing_consent':r['marketing_consent'],'vip':r['vip'],'clv':metrics(c,r['id'])} for r in rows]
        return {'segment':seg,'count':total_count,'total_count':total_count,'page':page,'per_page':per_page,'pages':max(1,(total_count+per_page-1)//per_page),'customers':customers}
    if path.startswith('/api/admin/crm/customer/'):
        cid=int(path.rsplit('/',1)[1]); d=customer_detail(c,cid)
        if not d: raise LookupError('Customer not found.')
        return {'customer':d,'timeline':timeline(c,cid)}
    if path=='/api/admin/crm/followups':
        rows=[dict(x) for x in c.execute('SELECT f.*,c.name customer_name,c.phone FROM crm_followups f LEFT JOIN customers c ON c.id=f.customer_id ORDER BY CASE f.status WHEN \'Pending\' THEN 0 ELSE 1 END, f.due_at')]
        return {'followups':rows}
    if path=='/api/admin/crm/activity':
        q=query.get('days',['30'])[0]; days=max(1,min(365,int(q or 30)))
        return {'activity':[dict(x) for x in c.execute("SELECT a.*,c.name customer_name FROM crm_activity a LEFT JOIN customers c ON c.id=a.customer_id WHERE a.created_at>=? ORDER BY a.id DESC LIMIT 500",(messaging.cutoff(days=int(days)),))]}
    if path=='/api/admin/crm/recommendations':
        picks=[]
        for r in c.execute('SELECT id,name,phone,birthday,anniversary FROM customers WHERE is_demo=0'):
            m=metrics(c,r['id']); reasons=[]
            if m['days_since_last_purchase'] is not None and m['days_since_last_purchase']>=int(settings(c).get('inactive_days','90')): reasons.append(f"No purchase in {m['days_since_last_purchase']} days")
            for f,label in [('birthday','Birthday'),('anniversary','Anniversary')]:
                try:
                    dt=date.fromisoformat(r[f]); nxt=dt.replace(year=messaging.today().year)
                    if nxt<messaging.today():nxt=nxt.replace(year=messaging.today().year+1)
                    if (nxt-messaging.today()).days<=14:reasons.append(label+' coming up')
                except:pass
            pending=c.execute("SELECT COUNT(*) FROM leads WHERE customer_id=? AND status NOT IN ('Converted','Lost','Not interested')",(r['id'],)).fetchone()[0]
            if pending:reasons.append('Has an unconverted enquiry')
            if reasons:picks.append({'id':r['id'],'name':r['name'],'phone':r['phone'],'reasons':reasons,'clv':m})
        return {'recommendations':picks[:100]}
    return None

def post(c,path,d,owner_id=None):
    if path=='/api/activity':
        event=clean(d.get('event_type'),50)
        if event not in ACTIVITY_TYPES: raise ValueError('Unsupported activity event.')
        # Anonymous session identifiers are random browser-generated tokens; no PII is accepted.
        sess=clean(d.get('anonymous_session'),80)
        if not re.fullmatch(r'[a-f0-9-]{20,80}',sess): raise ValueError('Invalid anonymous session.')
        if c.execute("SELECT COUNT(*) FROM crm_activity WHERE anonymous_session=? AND created_at>=?",(sess,messaging.cutoff(minutes=1))).fetchone()[0]>=30:raise ValueError('Activity limit reached for this session.')
        details={'product_id':int(d['product_id'])} if str(d.get('product_id','')).isdigit() else {}
        if details and not c.execute('SELECT 1 FROM products WHERE id=?',(details['product_id'],)).fetchone():raise ValueError('Unknown product.')
        linked=c.execute('SELECT customer_id FROM crm_activity WHERE anonymous_session=? AND customer_id IS NOT NULL ORDER BY id DESC LIMIT 1',(sess,)).fetchone()
        linked_customer=linked['customer_id'] if linked else None
        key=clean(d.get('event_key'),100)
        if key and not re.fullmatch(r'[A-Za-z0-9:_-]{1,100}',key):raise ValueError('Invalid activity event key.')
        if not key:key=f'{sess}:{event}:{messaging.now_dt().strftime("%Y%m%d%H%M")}:{details.get("product_id","")}'
        c.execute('INSERT OR IGNORE INTO crm_activity(event_key,event_type,customer_id,anonymous_session,product_id,details_json,created_at) VALUES(?,?,?,?,?,?,?)',(key,event,linked_customer,sess,details.get('product_id'),json.dumps(details),ts()))
        return {'ok':True,'recorded':c.execute('SELECT changes()').fetchone()[0]==1}
    if path=='/api/admin/crm/followups':
        cid=d.get('customer_id'); lid=d.get('lead_id'); corp=d.get('corporate_lead_id')
        if cid is not None and not c.execute('SELECT 1 FROM customers WHERE id=? AND is_demo=0',(int(cid),)).fetchone():raise ValueError('Customer not found.')
        if lid is not None and not c.execute('SELECT 1 FROM leads WHERE id=? AND is_demo=0',(int(lid),)).fetchone():raise ValueError('Lead not found.')
        if corp is not None and not c.execute('SELECT 1 FROM corporate_leads WHERE id=? AND is_demo=0',(int(corp),)).fetchone():raise ValueError('Corporate enquiry not found.')
        if not cid and not lid and not corp:raise ValueError('Link this reminder to a customer, lead or corporate enquiry.')
        if lid and not cid:
            linked=c.execute('SELECT customer_id FROM leads WHERE id=?',(int(lid),)).fetchone(); cid=linked['customer_id'] if linked else None
        if corp and not cid:
            linked=c.execute('SELECT phone FROM corporate_leads WHERE id=?',(int(corp),)).fetchone(); found=c.execute('SELECT id FROM customers WHERE phone=? AND is_demo=0',(linked['phone'],)).fetchone() if linked else None; cid=found['id'] if found else None
        title=clean(d.get('title'),160); due=clean(d.get('due_at'),30); typ=clean(d.get('followup_type') or 'General follow-up',50); priority=clean(d.get('priority') or 'Normal',20)
        if not title or not re.match(r'^\d{4}-\d{2}-\d{2}(T\d{2}:\d{2})?$',due) or not valid_due(due):raise ValueError('Enter a title and valid follow-up date/time.')
        if typ not in FOLLOW_TYPES or priority not in FOLLOW_PRIORITIES:raise ValueError('Invalid follow-up type or priority.')
        key=clean(d.get('request_key'),100) or hashlib.sha256('|'.join(map(str,[cid or '',lid or '',corp or '',title,due,typ])).encode()).hexdigest()
        cur=c.execute('INSERT INTO crm_followups(customer_id,lead_id,corporate_lead_id,title,description,due_at,followup_type,priority,created_by,created_at,request_key) VALUES(?,?,?,?,?,?,?,?,?,?,?)',(int(cid) if cid else None,int(lid) if lid else None,int(corp) if corp else None,title,clean(d.get('description'),2000),due,typ,priority,owner_id,ts(),key))
        return {'ok':True,'id':cur.lastrowid}
    if path=='/api/admin/crm/interactions':
        cid=int(d.get('customer_id') or 0); typ=clean(d.get('interaction_type'),40); title=clean(d.get('title'),160)
        if not c.execute('SELECT 1 FROM customers WHERE id=? AND is_demo=0',(cid,)).fetchone():raise LookupError('Customer not found.')
        if typ not in ['Phone call','WhatsApp draft opened','WhatsApp message manually sent','Customer replied','In-person interaction','Follow-up required','Follow-up completed','Owner note']:raise ValueError('Invalid interaction type.')
        if typ=='Owner note':
            body=clean(d.get('details') or title,3000)
            if not body: raise ValueError('Enter a note before saving.')
            cur=c.execute('INSERT INTO notes(customer_id,body,created_at) VALUES(?,?,?)',(cid,body,ts()))
            return {'ok':True,'id':cur.lastrowid,'record_type':'private_note'}
        if not title: title=typ
        key=clean(d.get('request_key'),100) or hashlib.sha256('|'.join(map(str,[cid,typ,title,clean(d.get('details'),2000),messaging.now_dt().strftime('%Y%m%d%H%M')])).encode()).hexdigest()
        cur=c.execute('INSERT INTO crm_interactions(customer_id,interaction_type,title,details,outcome,owner_id,created_at,request_key) VALUES(?,?,?,?,?,?,?,?)',(cid,typ,title,clean(d.get('details'),2000),clean(d.get('outcome'),500),owner_id,ts(),key))
        return {'ok':True,'id':cur.lastrowid}
    if path=='/api/admin/crm/reactivation':
        name=clean(d.get('name') or 'CRM reactivation campaign',120); message=clean(d.get('message'),3000)
        if not message:raise ValueError('Campaign message is required.')
        cur=c.execute("INSERT INTO campaigns(name,channel,message,audience,created_at,status) VALUES(?,?,?,?,?,'Draft')",(name,'WhatsApp',message,'consented',ts()))
        return {'ok':True,'campaign_id':cur.lastrowid,'status':'Draft'}
    if path=='/api/admin/crm/settings':
        allowed={'inactive_days':(1,3650),'vip_spend':(0,1e9),'high_value_spend':(0,1e9),'medium_value_spend':(0,1e9)}
        for k,(lo,hi) in allowed.items():
            if k in d:
                v=float(d[k]);
                if not lo<=v<=hi:raise ValueError('CRM setting out of range: '+k)
                c.execute('INSERT INTO crm_segment_settings VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value',(k,str(v)))
        return {'ok':True,'settings':settings(c)}
    return None

def patch(c,path,d):
    m=re.fullmatch(r'/api/admin/crm/followups/(\d+)',path)
    if m:
        fid=int(m.group(1)); row=c.execute('SELECT * FROM crm_followups WHERE id=?',(fid,)).fetchone()
        if not row:raise LookupError('Follow-up not found.')
        status=clean(d.get('status',row['status']),20); due=clean(d.get('due_at',row['due_at']),30)
        if status not in FOLLOW_STATUSES:raise ValueError('Invalid follow-up status.')
        if not re.match(r'^\d{4}-\d{2}-\d{2}(T\d{2}:\d{2})?$',due) or not valid_due(due):raise ValueError('Invalid due date/time.')
        c.execute('UPDATE crm_followups SET status=?,due_at=?,updated_at=?,completed_at=? WHERE id=?',(status,due,ts(),ts() if status=='Completed' else '',fid))
        return {'ok':True}
    return None

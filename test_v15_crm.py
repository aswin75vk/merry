"""Isolated v15 CRM integration tests. Run: python test_v15_crm.py"""
import hashlib, json, shutil, sqlite3, tempfile, threading, unittest, urllib.error, urllib.request, time
from pathlib import Path
import server, crm, messaging

ROOT=Path(__file__).resolve().parent
TEMP=Path(tempfile.mkdtemp(prefix='merry-crate-v15-tests-'))
DB=TEMP/'merry_crate_test.db'
shutil.copy2(ROOT/'merry_crate.db',DB)
server.DB=DB
server.init_db()

class CRMV15Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.http=server.ThreadingHTTPServer(('127.0.0.1',0),server.Handler)
        cls.thread=threading.Thread(target=cls.http.serve_forever,daemon=True);cls.thread.start()
        cls.base=f'http://127.0.0.1:{cls.http.server_port}';cls.token='v15-test-session'
        with server.connect() as c:
            c.execute('INSERT OR IGNORE INTO admins(username,password_hash,created_at) VALUES(?,?,?)',('v15-test',server.pw_hash('StrongTestPassword123'),server.now()))
            aid=c.execute('SELECT id FROM admins WHERE username=?',('v15-test',)).fetchone()['id']
            c.execute('INSERT OR REPLACE INTO sessions VALUES(?,?,?,?)',(hashlib.sha256(cls.token.encode()).hexdigest(),aid,'2099-01-01T00:00:00',server.now()))
            cls.customer_id=c.execute('INSERT INTO customers(name,phone,source,created_at,marketing_consent) VALUES(?,?,?,?,1)',('CRM Test Customer','+919999000111','Referral',server.now())).lastrowid
            for offer,amount,status,created in [('Completed A',1000,'Delivered','2026-10-01T10:00:00'),('Completed B',500,'Confirmed','2026-10-10T10:00:00'),('Cancelled',9000,'Cancelled','2026-10-11T10:00:00')]:
                c.execute('INSERT INTO orders(customer_id,offer,amount,status,payment_status,created_at,is_demo) VALUES(?,?,?,?,?,?,0)',(cls.customer_id,offer,amount,status,'Paid',created))
            c.execute("INSERT INTO leads(customer_id,offer,status,created_at,is_demo) VALUES(?,?,?, ?,0)",(cls.customer_id,'Christmas hamper','New',server.now()))
            cls.no_purchase_id=c.execute('INSERT INTO customers(name,phone,source,created_at) VALUES(?,?,?,?)',('Never Purchased','+919999000112','Instagram',server.now())).lastrowid
            c.execute('INSERT INTO rewards(customer_id,code,reward_type,reward_value,created_at,is_demo) VALUES(?,?,?,?,?,0)',(cls.no_purchase_id,'CRM-CLAIM-1','Coupon','10% off',server.now()))
            cls.original_counts={t:c.execute(f'SELECT COUNT(*) FROM {t}').fetchone()[0] for t in ['customers','orders','leads','rewards','referrals','reviews']}

    @classmethod
    def tearDownClass(cls):
        cls.http.shutdown();cls.http.server_close();shutil.rmtree(TEMP,ignore_errors=True)

    def request(self,path,method='GET',body=None,auth=True):
        data=json.dumps(body).encode() if body is not None else None;headers={}
        if data is not None:headers['Content-Type']='application/json'
        if auth:headers['Cookie']='mc_session='+self.token
        try:
            r=urllib.request.urlopen(urllib.request.Request(self.base+path,data=data,headers=headers,method=method),timeout=5)
            return r.status,json.loads(r.read()) if 'json' in r.headers.get('Content-Type','') else r.read()
        except urllib.error.HTTPError as e:return e.code,json.loads(e.read())

    def test_01_migration_preserves_legacy_record_counts(self):
        with server.connect() as c:
            now_counts={t:c.execute(f'SELECT COUNT(*) FROM {t}').fetchone()[0] for t in self.original_counts}
        self.assertEqual(now_counts,self.original_counts)

    def test_02_clv_excludes_cancelled_orders(self):
        with server.connect() as c:m=crm.metrics(c,self.customer_id)
        self.assertEqual(m['completed_orders'],2);self.assertEqual(m['total_spending'],1500);self.assertEqual(m['average_order_value'],750)

    def test_03_segments_use_real_records(self):
        with server.connect() as c:
            self.assertIn(self.customer_id,[x['id'] for x in crm.segment_rows(c,'repeat',{})])
            self.assertIn(self.no_purchase_id,[x['id'] for x in crm.segment_rows(c,'never_purchased',{})])
            self.assertIn(self.customer_id,[x['id'] for x in crm.segment_rows(c,'pending_enquiries',{})])

    def test_04_activity_deduplication(self):
        body={'event_type':'website_visit','anonymous_session':'12345678-1234-1234-1234-123456789abc','event_key':'same-event-key'}
        with server.connect() as c:
            self.assertTrue(crm.post(c,'/api/activity',body)['recorded'])
            self.assertFalse(crm.post(c,'/api/activity',body)['recorded'])

    def test_05_followup_create_and_idempotency(self):
        body={'customer_id':self.customer_id,'title':'Call customer','due_at':'2026-12-01T10:00','followup_type':'Phone call','priority':'High'}
        with server.connect() as c:
            first=crm.post(c,'/api/admin/crm/followups',body,1)
            with self.assertRaises(sqlite3.IntegrityError):crm.post(c,'/api/admin/crm/followups',body,1)
            self.followup_id=first['id']

    def test_06_followup_reschedule_and_complete(self):
        with server.connect() as c:
            rows=c.execute('SELECT id FROM crm_followups WHERE customer_id=?',(self.customer_id,)).fetchall();fid=rows[-1]['id']
            self.assertTrue(crm.patch(c,f'/api/admin/crm/followups/{fid}',{'due_at':'2026-12-03T11:30'})['ok'])
            self.assertTrue(crm.patch(c,f'/api/admin/crm/followups/{fid}',{'status':'Completed'})['ok'])
            self.assertEqual(c.execute('SELECT status FROM crm_followups WHERE id=?',(fid,)).fetchone()['status'],'Completed')

    def test_07_timeline_and_customer_profile(self):
        with server.connect() as c:
            d=crm.get(c,f'/api/admin/crm/customer/{self.customer_id}',{})
            self.assertGreaterEqual(len(d['timeline']),3);self.assertEqual(d['customer']['clv']['total_spending'],1500)

    def test_08_session_association_requires_server_side_link(self):
        session='aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa'
        with server.connect() as c:
            crm.post(c,'/api/activity',{'event_type':'website_visit','anonymous_session':session,'event_key':'session-before-identification'})
            crm.link_session(c,session,self.customer_id)
            row=c.execute('SELECT customer_id FROM crm_activity WHERE event_key=?',('session-before-identification',)).fetchone()
            self.assertEqual(row['customer_id'],self.customer_id)

    def test_09_owner_routes_require_authentication(self):
        self.assertEqual(self.request('/api/admin/crm',auth=False)[0],401)
        self.assertEqual(self.request('/api/admin/crm')[0],200)
        self.assertEqual(self.request('/api/admin/crm/settings','POST',{'inactive_days':90},auth=False)[0],401)

    def test_10_public_tracking_route_and_owner_followups(self):
        self.assertEqual(self.request('/api/activity','POST',{'event_type':'website_visit','anonymous_session':'bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb','event_key':'public-route'},auth=False)[0],200)
        self.assertEqual(self.request('/api/admin/crm/followups')[0],200)
        status,created=self.request('/api/admin/crm/followups','POST',{'customer_id':self.customer_id,'title':'HTTP reminder','due_at':'2026-12-05T10:00','followup_type':'WhatsApp'})
        self.assertEqual(status,201);time.sleep(0.05)
        self.assertEqual(self.request('/api/admin/crm/followups/'+str(created['id']),'PATCH',{'status':'Completed'})[0],200)
        self.assertEqual(self.request('/api/admin/crm/interactions','POST',{'customer_id':self.customer_id,'interaction_type':'Phone call','details':'Spoke to customer'})[0],201)

    def test_11_reactivation_saves_draft_campaign(self):
        status,result=self.request('/api/admin/crm/reactivation','POST',{'name':'Test reactivation','message':'Hello {name}'})
        self.assertEqual(status,201);self.assertEqual(result['status'],'Draft')

    def test_12_crm_settings_are_configurable(self):
        status,_=self.request('/api/admin/crm/settings','POST',{'inactive_days':120,'vip_spend':12000})
        self.assertEqual(status,200)

    def test_13_backup_includes_new_crm_tables(self):
        status,data=self.request('/api/admin/export-all')
        self.assertEqual(status,200)
        for table in ['crm_followups','crm_interactions','crm_activity','crm_segment_settings','crm_timeline_events']:
            self.assertIn(table,data['data'])

    def test_14_invalid_activity_and_followup_rejected(self):
        status,_=self.request('/api/activity','POST',{'event_type':'password_captured','anonymous_session':'cccccccc-cccc-cccc-cccc-cccccccccccc'},auth=False)
        self.assertEqual(status,400)
        status,_=self.request('/api/admin/crm/followups','POST',{'title':'Missing link','due_at':'2026-12-01'})
        self.assertEqual(status,400)

    def test_15_storefront_and_existing_owner_endpoints_smoke(self):
        for path in ['/','/admin','/api/health','/api/store']:
            self.assertEqual(self.request(path,auth=False)[0],200,path)
        for path in ['/api/admin/dashboard','/api/admin/customers','/api/admin/leads','/api/admin/orders','/api/admin/corporate','/api/admin/rewards','/api/admin/settings','/api/admin/report','/api/admin/actions']:
            self.assertEqual(self.request(path)[0],200,path)


    def test_16_json_restore_accepts_crm_data_additively(self):
        _,backup=self.request('/api/admin/export-all')
        status,result=self.request('/api/admin/restore','POST',backup)
        self.assertEqual(status,200);self.assertTrue(result['ok'])

    def test_17_manual_customer_and_edit_workflow(self):
        status,created=self.request('/api/admin/customers/manual','POST',{'name':'Manual CRM','phone':'+919999000221','source':'Walk-in','notes':'Test note'})
        self.assertEqual(status,201);time.sleep(0.05)
        status,_=self.request('/api/admin/customers/'+str(created['id']),'PATCH',{'name':'Manual CRM Updated','phone':'+919999000221','marketing_consent':False,'vip':True,'notes':'Updated note'})
        self.assertEqual(status,200)

    def test_18_manual_lead_order_and_corporate_conversion_workflows(self):
        status,lead=self.request('/api/admin/leads/manual','POST',{'name':'Manual Lead','phone':'+919999000231','offer':'Festive hamper','source':'Walk-in'})
        self.assertEqual(status,201);time.sleep(0.05)
        status,order=self.request('/api/admin/orders/manual','POST',{'customer_id':self.customer_id,'offer':'Manual order','quantity':1,'amount':1200,'delivery_date':'2026-12-22'})
        self.assertEqual(status,201);time.sleep(0.05)
        status,corp=self.request('/api/admin/corporate/manual','POST',{'company':'Test Corporate','contact':'Buyer','phone':'+919999000241','quantity':10,'delivery_date':'2026-12-22'})
        self.assertEqual(status,201);time.sleep(0.05)
        time.sleep(0.05)  # Handler commits the request transaction immediately after writing its response.
        status,converted=self.request('/api/admin/corporate/convert','POST',{'lead_id':corp['id'],'amount':25000,'delivery_date':'2026-12-22'})
        self.assertEqual(status,201);self.assertEqual(converted['delivery_date'],'2026-12-22')


    def test_20_combined_customer_filters_and_last_purchase_after(self):
        with server.connect() as c:
            rows=crm.segment_rows(c,'all',{'purchase_min':'2','spend_min':'1000','last_purchase_after':'2026-10-05','last_purchase_before':'2026-10-11','value_category':'Low','search':'CRM Test'})
            self.assertEqual([x['id'] for x in rows],[self.customer_id])
            self.assertEqual(crm.segment_rows(c,'all',{'last_purchase_after':'2026-10-11'}),[])
            self.assertEqual(crm.segment_rows(c,'all',{'last_purchase_before':'2026-10-09'}),[])
            self.assertEqual(crm.segment_rows(c,'all',{'search':'9999000111'} )[0]['id'],self.customer_id)

    def test_21_segment_pagination_and_export_all(self):
        with server.connect() as c:
            c.execute('INSERT INTO customers(name,phone,source,created_at,is_demo) VALUES(?,?,?,?,0)',('Paging A','+919999000301','Test',server.now()))
            c.execute('INSERT INTO customers(name,phone,source,created_at,is_demo) VALUES(?,?,?,?,0)',('Paging B','+919999000302','Test',server.now()))
            page1=crm.get(c,'/api/admin/crm/segments',{'segment':['all'],'page':['1'],'per_page':['1']})
            page2=crm.get(c,'/api/admin/crm/segments',{'segment':['all'],'page':['2'],'per_page':['1']})
            full=crm.get(c,'/api/admin/crm/segments',{'segment':['all'],'page':['1'],'per_page':['1'],'export':['1']})
            self.assertEqual(page1['count'],page2['count'])
            self.assertEqual(len(page1['customers']),1);self.assertEqual(len(page2['customers']),1)
            self.assertEqual(len(full['customers']),full['count'])

    def test_22_persistent_timeline_event_types_and_deduplication(self):
        with server.connect() as c:
            lead_id=c.execute('INSERT INTO leads(customer_id,offer,status,created_at,updated_at,is_demo) VALUES(?,?,?,?,?,0)',(self.customer_id,'Timeline lead','New',server.now(),server.now())).lastrowid
            c.execute("UPDATE leads SET status='Contacted',updated_at='2026-11-30T10:00:00' WHERE id=?",(lead_id,))
            c.execute("UPDATE leads SET status='Contacted',updated_at='2026-11-30T10:00:00' WHERE id=?",(lead_id,))
            order_id=c.execute('INSERT INTO orders(customer_id,offer,amount,status,created_at,updated_at,is_demo) VALUES(?,?,?,?,?,?,0)',(self.customer_id,'Timeline order',500,'New',server.now(),server.now())).lastrowid
            c.execute("UPDATE orders SET status='Cancelled',updated_at='2026-11-30T10:01:00' WHERE id=?",(order_id,))
            reward_id=c.execute('INSERT INTO rewards(customer_id,code,created_at,is_demo) VALUES(?,?,?,0)',(self.customer_id,'TL-REWARD',server.now())).lastrowid
            c.execute("UPDATE rewards SET redeemed=1,redeemed_at='2026-11-30T10:02:00' WHERE id=?",(reward_id,))
            corp_id=c.execute('INSERT INTO corporate_leads(company,contact,phone,quantity,status,created_at,is_demo) VALUES(?,?,?,?,?,?,0)',('Timeline Corp','Buyer','+919999000111',10,'New',server.now())).lastrowid
            c.execute("UPDATE corporate_leads SET status='Converted',converted_order_id=? WHERE id=?",(order_id,corp_id))
            referral_id=c.execute('INSERT INTO referrals(referrer_id,referred_name,referred_phone,code,created_at,is_demo) VALUES(?,?,?,?,?,0)',(self.customer_id,'Friend','+919999000399','TL-REF',server.now())).lastrowid
            c.execute("UPDATE referrals SET status='Completed',reward_eligible=1 WHERE id=?",(referral_id,))
            c.execute('INSERT INTO reviews(customer_id,rating,review,status,created_at,is_demo) VALUES(?,?,?,?,?,0)',(self.customer_id,5,'Great','Received',server.now()))
            c.execute('INSERT INTO notes(customer_id,body,created_at) VALUES(?,?,?)',(self.customer_id,'Private timeline note',server.now()))
            c.execute('INSERT INTO crm_followups(customer_id,title,due_at,created_at) VALUES(?,?,?,?)',(self.customer_id,'Timeline reminder','2026-12-02',server.now()))
            c.execute('INSERT INTO crm_interactions(customer_id,interaction_type,title,details,created_at) VALUES(?,?,?,?,?)',(self.customer_id,'Phone call','Called customer','Discussed order',server.now()))
            events=crm.timeline(c,self.customer_id); types={x['event_type'] for x in events}
            for event in ['customer_created','lead_created','lead_status_changed','order_placed','order_cancelled','coupon_issued','coupon_redeemed','corporate_enquiry_created','corporate_enquiry_converted','referral_created','referral_completed','review_submitted','private_note_added','followup_created','interaction_recorded']:
                self.assertIn(event,types,event)
            lead_events=[x for x in events if x.get('source_table')=='leads' and x.get('source_id')==lead_id and x['event_type']=='lead_status_changed']
            self.assertEqual(len(lead_events),1)
            self.assertEqual(events,sorted(events,key=lambda x:(x.get('created_at') or '',int(x.get('id') or 0)),reverse=True))

    def test_23_customer_profile_relations_are_scoped_to_customer_id(self):
        with server.connect() as c:
            detail=crm.customer_detail(c,self.customer_id)
            other=crm.customer_detail(c,self.no_purchase_id)
            self.assertTrue(detail['orders']);self.assertEqual(other['orders'],[])
            self.assertTrue(detail['leads']);self.assertEqual(other['leads'],[])
            self.assertIn('corporate_enquiries',detail);self.assertIn('interactions',detail);self.assertIn('timeline_events',detail)

    def test_24_timeline_record_suppression_does_not_abort_business_write(self):
        with server.connect() as c:
            c.execute("CREATE TEMP TRIGGER suppress_timeline_event BEFORE INSERT ON crm_timeline_events BEGIN SELECT RAISE(IGNORE); END")
            before=c.execute('SELECT COUNT(*) FROM orders').fetchone()[0]
            c.execute('INSERT INTO orders(customer_id,offer,amount,status,created_at,updated_at,is_demo) VALUES(?,?,?,?,?,?,0)',(self.customer_id,'Timeline recorder unavailable',100,'New',server.now(),server.now()))
            after=c.execute('SELECT COUNT(*) FROM orders').fetchone()[0]
            self.assertEqual(after,before+1)

    def test_25_owner_api_status_and_coupon_redemption_write_timeline(self):
        status,lead=self.request('/api/admin/leads/manual','POST',{'name':'Timeline API Customer','phone':'+919999000111','offer':'Timeline API lead','source':'Website'})
        self.assertEqual(status,201)
        with server.connect() as c:
            lead_id=lead['id']; reward_id=c.execute('INSERT INTO rewards(customer_id,code,reward_type,reward_value,created_at,is_demo) VALUES(?,?,?,?,?,0)',(self.customer_id,'TL-HTTP-REDEEM','Coupon','10% off',server.now())).lastrowid
        status,_=self.request('/api/admin/leads/'+str(lead_id),'PATCH',{'status':'Contacted','follow_up':''})
        self.assertEqual(status,200)
        status,order=self.request('/api/admin/orders/manual','POST',{'customer_id':self.customer_id,'offer':'Timeline API order','quantity':1,'amount':700})
        self.assertEqual(status,201)
        status,_=self.request('/api/admin/orders/'+str(order['id']),'PATCH',{'status':'Cancelled','payment_status':'Pending'})
        self.assertEqual(status,200)
        status,_=self.request('/api/admin/rewards/redeem','POST',{'code':'TL-HTTP-REDEEM'})
        self.assertEqual(status,200)
        with server.connect() as c:
            ev=crm.timeline(c,self.customer_id); types={x['event_type'] for x in ev}
            self.assertIn('lead_status_changed',types);self.assertIn('order_cancelled',types);self.assertIn('coupon_issued',types);self.assertIn('coupon_redeemed',types)

    def test_26_remaining_filter_fields_and_activity(self):
        with server.connect() as c:
            self.assertEqual([x['id'] for x in crm.segment_rows(c,'all',{'source':'Referral'})],[self.customer_id])
            self.assertIn(self.customer_id,[x['id'] for x in crm.segment_rows(c,'all',{'registered_after':'2020-01-01','registered_before':'2099-01-01','purchase_max':'2','spend_max':'2000'})])
            c.execute("INSERT INTO crm_activity(event_key,event_type,customer_id,anonymous_session,details_json,created_at) VALUES(?,?,?,?,?,datetime('now'))",('filter-activity-event','website_visit',self.customer_id,'aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa','{}'))
            self.assertIn(self.customer_id,[x['id'] for x in crm.segment_rows(c,'all',{'activity':'active'})])
            self.assertNotIn(self.customer_id,[x['id'] for x in crm.segment_rows(c,'all',{'activity':'inactive'})])

    def test_19_empty_database_initializes_crm_without_seeded_customers(self):
        old_db=server.DB;empty_db=TEMP/'empty.db';server.DB=empty_db
        try:
            server.init_db()
            with server.connect() as c:
                self.assertEqual(c.execute('SELECT COUNT(*) FROM customers').fetchone()[0],0)
                self.assertEqual(crm.get(c,'/api/admin/crm',{})['customer_count'],0)
                for table in ['crm_followups','crm_interactions','crm_activity','crm_segment_settings','crm_timeline_events']:
                    self.assertIsNotNone(c.execute("SELECT name FROM sqlite_master WHERE type='table' AND name=?",(table,)).fetchone())
        finally:server.DB=old_db


    def test_27_giveaway_public_page_and_owner_management_auth(self):
        status,body=self.request('/giveaway',auth=False)
        self.assertEqual(status,200);self.assertIn(b'WIN A FREE CHRISTMAS CAKE!',body)
        self.assertEqual(self.request('/api/giveaway/current',auth=False)[0],200)
        self.assertEqual(self.request('/api/admin/giveaways',auth=False)[0],401)
        self.assertEqual(self.request('/api/admin/giveaways')[0],200)

    def test_28_giveaway_valid_registration_links_existing_customer_without_overwrite(self):
        with server.connect() as c:
            before=c.execute('SELECT name,source,phone FROM customers WHERE id=?',(self.no_purchase_id,)).fetchone()
        status,result=self.request('/api/giveaway/register','POST',{'name':'New Giveaway Name','phone':'9999000112','service_consent':True,'marketing_consent':False,'source':'instagram_reel'},auth=False)
        self.assertEqual(status,201,result)
        with server.connect() as c:
            entry=c.execute('SELECT * FROM giveaway_entries WHERE id=?',(result['entry_id'],)).fetchone()
            customer=c.execute('SELECT * FROM customers WHERE id=?',(self.no_purchase_id,)).fetchone()
            lead=c.execute('SELECT * FROM leads WHERE id=?',(entry['lead_id'],)).fetchone()
            self.assertEqual(entry['customer_id'],self.no_purchase_id)
            self.assertEqual(entry['source'],'Instagram Reel')
            self.assertEqual(entry['source_raw'],'instagram_reel')
            self.assertEqual(entry['service_consent'],1);self.assertTrue(entry['service_consent_at']);self.assertTrue(entry['registered_at'])
            self.assertEqual(customer['name'],before['name']);self.assertEqual(customer['source'],before['source']);self.assertEqual(customer['phone'],before['phone'])
            self.assertEqual(lead['customer_id'],self.no_purchase_id);self.assertEqual(lead['giveaway_campaign_id'],entry['campaign_id']);self.assertEqual(lead['giveaway_entry_id'],entry['id'])
            self.assertIn('Christmas Giveaway',lead['source'])
            self.assertIn(lead['id'],[x['id'] for x in crm.customer_detail(c,self.no_purchase_id)['leads']])

    def test_29_giveaway_invalid_phone_and_missing_consent_are_rejected(self):
        self.assertEqual(self.request('/api/giveaway/register','POST',{'name':'Invalid Phone','phone':'abc','service_consent':True},auth=False)[0],400)
        self.assertEqual(self.request('/api/giveaway/register','POST',{'name':'No Consent','phone':'9999000777','service_consent':False},auth=False)[0],400)

    def test_30_giveaway_duplicate_normalized_phone_is_prevented(self):
        body={'name':'Duplicate Entry','phone':'+919999000555','service_consent':True,'marketing_consent':True,'source':'facebook_ad'}
        self.assertEqual(self.request('/api/giveaway/register','POST',body,auth=False)[0],201)
        body['phone']='9999000555'
        self.assertEqual(self.request('/api/giveaway/register','POST',body,auth=False)[0],409)
        with server.connect() as c:
            entry=c.execute("SELECT * FROM giveaway_entries WHERE phone_normalized='919999000555'").fetchone()
            customer=c.execute('SELECT marketing_consent,consent_at FROM customers WHERE id=?',(entry['customer_id'],)).fetchone()
            self.assertEqual(entry['marketing_consent'],1);self.assertTrue(entry['marketing_consent_at'])
            self.assertEqual(customer['marketing_consent'],1);self.assertTrue(customer['consent_at'])

    def test_31_giveaway_campaign_configuration_and_entries_are_owner_visible(self):
        status,campaigns=self.request('/api/admin/giveaways')
        self.assertEqual(status,200);self.assertTrue(campaigns['campaigns'])
        gid=campaigns['campaigns'][0]['id']
        status,entries=self.request(f'/api/admin/giveaways/{gid}/entries')
        self.assertEqual(status,200);self.assertGreaterEqual(len(entries['entries']),2)
        status,leads=self.request('/api/admin/leads')
        self.assertEqual(status,200)
        self.assertTrue(any(x.get('giveaway_campaign_id')==gid for x in leads['leads']))

    def test_32_giveaway_draw_waits_for_close_and_selects_one_eligible_entry(self):
        with server.connect() as c:
            campaign=c.execute('SELECT id FROM giveaway_campaigns ORDER BY id DESC LIMIT 1').fetchone();gid=campaign['id']
            entries=c.execute('SELECT id FROM giveaway_entries WHERE campaign_id=? ORDER BY id',(gid,)).fetchall()
            self.assertGreaterEqual(len(entries),2)
            c.execute("UPDATE giveaway_campaigns SET start_at='2020-01-01T00:00',close_at='2099-01-01T00:00',announce_at='2099-01-02T00:00' WHERE id=?",(gid,))
            c.execute("UPDATE giveaway_entries SET eligibility_status='Ineligible',eligibility_reason='Test exclusion' WHERE id=?",(entries[0]['id'],))
        status,_=self.request('/api/admin/giveaways/draw','POST',{'campaign_id':gid})
        self.assertEqual(status,409)
        with server.connect() as c:c.execute("UPDATE giveaway_campaigns SET close_at='2020-01-02T00:00' WHERE id=?",(gid,))
        status,result=self.request('/api/admin/giveaways/draw','POST',{'campaign_id':gid})
        self.assertEqual(status,200,result);self.assertEqual(result['winner']['eligible_count'],len(entries)-1)
        with server.connect() as c:
            draw=c.execute('SELECT * FROM giveaway_draws WHERE campaign_id=?',(gid,)).fetchone()
            chosen=c.execute('SELECT eligibility_status FROM giveaway_entries WHERE id=?',(draw['entry_id'],)).fetchone()
            self.assertEqual(chosen['eligibility_status'],'Eligible');self.assertEqual(draw['eligible_count'],len(entries)-1)
            self.assertEqual(c.execute("SELECT COUNT(*) FROM giveaway_audit WHERE campaign_id=? AND action='winner_drawn'",(gid,)).fetchone()[0],1)
        self.giveaway_draw_campaign_id=gid

    def test_33_giveaway_draw_is_single_use_and_persists_across_initialization(self):
        gid=getattr(self,'giveaway_draw_campaign_id',None)
        if gid is None:
            with server.connect() as c:gid=c.execute('SELECT campaign_id FROM giveaway_draws ORDER BY id DESC LIMIT 1').fetchone()['campaign_id']
        self.assertEqual(self.request('/api/admin/giveaways/draw','POST',{'campaign_id':gid})[0],409)
        server.init_db()
        with server.connect() as c:
            self.assertEqual(c.execute('SELECT COUNT(*) FROM giveaway_draws WHERE campaign_id=?',(gid,)).fetchone()[0],1)
            row=c.execute('SELECT * FROM giveaway_draws WHERE campaign_id=?',(gid,)).fetchone()
            self.assertTrue(row['drawn_at']);self.assertGreaterEqual(row['eligible_count'],1)

    def test_34_giveaway_backup_and_restore_include_all_campaign_records(self):
        status,backup=self.request('/api/admin/export-all')
        self.assertEqual(status,200)
        for table in ['giveaway_campaigns','giveaway_entries','giveaway_draws','giveaway_draw_history','giveaway_audit']:
            self.assertIn(table,backup['data'])
        self.assertTrue(backup['data']['giveaway_campaigns'])
        self.assertEqual(self.request('/api/admin/restore','POST',backup)[0],200)

    def test_35_winner_correction_requires_explicit_owner_confirmation_and_audit(self):
        with server.connect() as c:
            draw=c.execute('SELECT * FROM giveaway_draws ORDER BY id DESC LIMIT 1').fetchone();gid=draw['campaign_id'];old=draw['entry_id']
            replacement=c.execute("SELECT id FROM giveaway_entries WHERE campaign_id=? AND eligibility_status='Eligible' AND withdrawn_at='' AND id!=? ORDER BY id LIMIT 1",(gid,old)).fetchone()
            if replacement is None:
                cid=c.execute('INSERT INTO customers(name,phone,source,created_at,is_demo) VALUES(?,?,?,?,0)',('Correction Candidate','+919999009991','Test',server.now())).lastrowid
                lid=c.execute('INSERT INTO leads(customer_id,offer,status,source,campaign,created_at,updated_at,is_demo) VALUES(?,?,?,?,?,?,?,0)',(cid,'Giveaway test','New','Christmas Giveaway · Test','Correction test',server.now(),server.now())).lastrowid
                eid=c.execute("INSERT INTO giveaway_entries(campaign_id,customer_id,lead_id,full_name,phone_normalized,source,source_raw,registered_at,service_consent,service_consent_at) VALUES(?,?,?,?,?,?,?,?,1,?)",(gid,cid,lid,'Correction Candidate','919999009991','Test','test',server.now(),server.now())).lastrowid
                replacement={'id':eid}
            self.assertIsNotNone(replacement)
        self.assertEqual(self.request('/api/admin/giveaways/correct-winner','POST',{'campaign_id':gid,'entry_id':replacement['id'],'confirmation':'no','reason':'test'},auth=True)[0],400)
        status,result=self.request('/api/admin/giveaways/correct-winner','POST',{'campaign_id':gid,'entry_id':replacement['id'],'confirmation':'CONFIRM WINNER CORRECTION','reason':'Documented test correction'})
        self.assertEqual(status,200,result);self.assertTrue(result['history_preserved'])
        with server.connect() as c:
            current=c.execute('SELECT * FROM giveaway_draws WHERE campaign_id=?',(gid,)).fetchone()
            history=c.execute('SELECT * FROM giveaway_draw_history WHERE campaign_id=? ORDER BY id',(gid,)).fetchall()
            audit=c.execute("SELECT COUNT(*) FROM giveaway_audit WHERE campaign_id=? AND action='winner_corrected'",(gid,)).fetchone()[0]
            self.assertEqual(current['entry_id'],replacement['id']);self.assertEqual(len(history),2);self.assertEqual(audit,1)

    def test_36_giveaway_backup_restores_relationships_into_fresh_database(self):
        status,backup=self.request('/api/admin/export-all')
        self.assertEqual(status,200)
        original_db=server.DB; fresh=TEMP/'fresh_restore.db'
        try:
            server.DB=fresh
            server.init_db()
            with server.connect() as c:
                c.execute('INSERT INTO admins(username,password_hash,created_at) VALUES(?,?,?)',('restore-test',server.pw_hash('RestoreTestPassword123'),server.now()))
                aid=c.execute('SELECT id FROM admins WHERE username=?',('restore-test',)).fetchone()['id']
                c.execute('INSERT INTO sessions VALUES(?,?,?,?)',(hashlib.sha256(self.token.encode()).hexdigest(),aid,'2099-01-01T00:00:00',server.now()))
            status,result=self.request('/api/admin/restore','POST',backup)
            self.assertEqual(status,200,result)
            with server.connect() as c:
                self.assertEqual(c.execute('SELECT COUNT(*) FROM giveaway_entries').fetchone()[0],len(backup['data']['giveaway_entries']))
                self.assertEqual(c.execute('SELECT COUNT(*) FROM giveaway_draws').fetchone()[0],len(backup['data']['giveaway_draws']))
                self.assertEqual(c.execute('SELECT COUNT(*) FROM giveaway_draw_history').fetchone()[0],len(backup['data']['giveaway_draw_history']))
                self.assertEqual(c.execute('SELECT COUNT(*) FROM giveaway_audit').fetchone()[0],len(backup['data']['giveaway_audit']))
                self.assertEqual(c.execute('SELECT COUNT(*) FROM giveaway_entries e LEFT JOIN customers c ON c.id=e.customer_id LEFT JOIN leads l ON l.id=e.lead_id LEFT JOIN giveaway_campaigns g ON g.id=e.campaign_id WHERE c.id IS NULL OR l.id IS NULL OR g.id IS NULL').fetchone()[0],0)
                self.assertEqual(c.execute('PRAGMA foreign_key_check').fetchall(),[])
        finally:
            server.DB=original_db

    def test_37_owner_can_create_campaign_and_update_entry_eligibility(self):
        start='2020-01-01T00:00'; close='2099-01-01T00:00'; announce='2099-01-02T00:00'
        status,campaign=self.request('/api/admin/giveaways/campaign','POST',{'name':'Second Christmas Campaign','prize_description':'Christmas hamper','start_at':start,'close_at':close,'announce_at':announce,'terms':'One entry per number.'})
        self.assertEqual(status,200,campaign);gid=campaign['campaign_id']
        status,entry=self.request('/api/giveaway/register','POST',{'name':'Eligibility Test','phone':'9999000888','service_consent':True,'source':'instagram_ad'},auth=False)
        self.assertEqual(status,201,entry)
        with server.connect() as c:eid=entry['entry_id']
        status,_=self.request('/api/admin/giveaways/eligibility','POST',{'entry_id':eid,'status':'Ineligible','reason':'Duplicate identity review'})
        self.assertEqual(status,200)
        with server.connect() as c:
            row=c.execute('SELECT * FROM giveaway_entries WHERE id=?',(eid,)).fetchone()
            self.assertEqual(row['campaign_id'],gid);self.assertEqual(row['eligibility_status'],'Ineligible');self.assertEqual(row['eligibility_reason'],'Duplicate identity review')
            self.assertTrue(c.execute("SELECT 1 FROM giveaway_audit WHERE campaign_id=? AND action='eligibility_changed'",(gid,)).fetchone())

    def test_38_existing_christmas_pass_coupon_and_public_order_flow(self):
        messaging.init(server.connect)
        status,claim=self.request('/api/enquiry','POST',{'name':'Pass Regression Customer','phone':'9999000999','offer':'Christmas Pass claim','note':'Claimed on landing page','service_consent':True,'marketing_consent':False},auth=False)
        self.assertEqual(status,201,claim);self.assertTrue(claim['reward_code'])
        status,validation=self.request('/api/coupon/validate','POST',{'phone':'9999000999','code':claim['reward_code']},auth=False)
        self.assertEqual(status,200,validation);self.assertTrue(validation['valid'])
        status,order=self.request('/api/order','POST',{'name':'Pass Regression Customer','phone':'9999000999','offer':'Plum Cake + Cookie Box','quantity':1,'delivery_date':'2026-12-22','delivery_address':'Test address','coupon':claim['reward_code'],'service_consent':True,'marketing_consent':False},auth=False)
        self.assertEqual(status,201,order);self.assertGreater(order['amount'],0);self.assertGreaterEqual(order['discount'],0);time.sleep(0.05)
        with server.connect() as c:
            self.assertEqual(c.execute('SELECT redeemed FROM rewards WHERE code=?',(claim['reward_code'],)).fetchone()['redeemed'],1)
            self.assertIsNotNone(c.execute('SELECT id FROM orders WHERE id=?',(order['order_id'],)).fetchone())

if __name__=='__main__':unittest.main(verbosity=2)

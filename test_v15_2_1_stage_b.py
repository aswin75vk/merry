"""Stage B static tests: client-side CSV formula injection, luxe.js XSS escaping, numeric escaping, JS syntax.
FU/BR/REG/TZ behaviour is covered by test_v15_2_1_stage_b_functional.py."""
import re, subprocess, unittest, os, tempfile, json
D=os.path.dirname(os.path.abspath(__file__))
def rd(p): return open(os.path.join(D,p),encoding='utf-8').read()
def node(js):
    r=subprocess.run(['node','-e',js],capture_output=True,text=True,timeout=30); return r
class StageB(unittest.TestCase):
    def helpers(self):
        s=rd('static/owner.html'); m=re.search(r'function csvSafe.*?\nfunction csvCell[^\n]*',s,re.S); self.assertTrue(m); return m.group(0)
    def test_01_csv_cell_neutralises_formulas(self):
        cases={'=SUM(A1)':'"\'=SUM(A1)"','@cmd':'"\'@cmd"','+1+1':'"\'+1+1"','-2+3':'"\'-2+3"','\tx':'"\'\tx"',
               '+91 98765 43210':'"+91 98765 43210"','-5':'"-5"','12.5':'"12.5"','Asha':'"Asha"','say "hi"':'"say ""hi"""','':'""'}
        js=self.helpers()+"\nconst cases="+json.dumps(cases)+";let bad=0;for(const k in cases){if(csvCell(k)!==cases[k]){console.log('FAIL',JSON.stringify(k),csvCell(k));bad++}}if(csvCell(null)!=='\"\"'){console.log('FAIL null');bad++}process.exit(bad)"
        r=node(js); self.assertEqual(r.returncode,0,r.stdout+r.stderr)
    def test_02_no_unsafe_csv_builders_remain(self):
        s=rd('static/owner.html')
        self.assertNotIn("cols.map(k=>JSON.stringify",s)
        self.assertEqual(s.count("csvCell(k==="),2)
    def test_03_luxe_log_table_escapes_all_fields(self):
        s=rd('static/luxe.js')
        for f in ['E(r.kind)','E(r.status)','E(String(r.phone)','E(String(r.error)','E(d.test_phone)','E(d.mode.SMS)']: self.assertIn(f,s)
        self.assertNotIn("'</td><td>'+r.kind+'",s)
    def test_04_numeric_fields_escaped_in_owner_tables(self):
        s=rd('static/owner.html')
        for bad in ['<td>${x.quantity}</td>','₹${x.amount}','<td>${x.count}</td>','${v.days} days']: self.assertNotIn(bad,s)
    def test_05_js_syntax(self):
        s=rd('static/owner.html')
        for i,m in enumerate(re.findall(r'<script[^>]*>(.*?)</script>',s,re.S)):
            if not m.strip(): continue
            with tempfile.NamedTemporaryFile('w',suffix='.js',delete=False,encoding='utf-8') as f: f.write(m)
            r=subprocess.run(['node','--check',f.name],capture_output=True,text=True); self.assertEqual(r.returncode,0,r.stderr)
        r=subprocess.run(['node','--check',os.path.join(D,'static/luxe.js')],capture_output=True,text=True); self.assertEqual(r.returncode,0,r.stderr)
if __name__=='__main__': unittest.main(verbosity=2)

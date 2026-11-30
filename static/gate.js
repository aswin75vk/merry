/* Public storefront only: 1) name+phone gate saved as a pre-lead, 2) "how to order on WhatsApp" popup, 3) hide owner links. */
(()=>{const $=(s,r=document)=>r.querySelector(s),ls=k=>{try{return localStorage.getItem(k)}catch(e){return null}},ss=(k,v)=>{try{localStorage.setItem(k,v)}catch(e){}};
document.querySelectorAll('[onclick*="openOwner"]').forEach(e=>{if(!e.closest('#ownerPortal'))e.remove()});
const q=new URLSearchParams(location.search),src=q.get('src')||q.get('utm_source')||sessionStorage.getItem('mc_src')||'Direct',camp=q.get('campaign')||q.get('utm_campaign')||sessionStorage.getItem('mc_campaign')||'';
let cfg={settings:{}};fetch('/api/store').then(r=>r.json()).then(d=>cfg=d).catch(()=>{});
/* ---- 1. Gate ---- */
if(!ls('mc_gate')&&!q.has('nogate')){const g=document.createElement('div');g.id='gate';g.setAttribute('role','dialog');g.setAttribute('aria-modal','true');
g.innerHTML='<form class="gate-card" novalidate><div class="gate-gift">🎁</div><h2>Unlock today\u2019s festive menu</h2><p>Tell us who\u2019s ordering. It takes 10 seconds, and we\u2019ll save your details so ordering is one tap.</p>'+
'<label>Your name<input name="name" autocomplete="name" required placeholder="e.g. Ananya"></label><label>WhatsApp number<input name="phone" inputmode="tel" autocomplete="tel" required placeholder="10-digit mobile number"></label>'+
'<label class="chk"><input type="checkbox" name="svc"> I agree to be contacted on WhatsApp about my enquiry or order.</label><label class="chk"><input type="checkbox" name="mkt"> Send me festive offers and reminders (optional).</label>'+
'<div class="gate-err" role="alert"></div><button class="submit" type="submit">Show me the menu \u2192</button><small>We only use your number to reply about your order. You can ask us to delete it anytime.</small></form>';
document.body.append(g);document.body.style.overflow='hidden';const f=$('form',g),err=$('.gate-err',g);
f.onsubmit=async e=>{e.preventDefault();err.textContent='';const n=f.name.value.trim();let p=f.phone.value.replace(/[^\d+]/g,'');if(/^\d{10}$/.test(p))p='+91'+p;
if(!n){err.textContent='Please enter your name.';return}if(p.replace(/\D/g,'').length<10){err.textContent='Please enter a valid WhatsApp number.';return}if(!f.svc.checked){err.textContent='Please tick the first box so we can reply to you.';return}
const b=$('.submit',g);b.disabled=true;b.textContent='Unlocking\u2026';
try{const r=await fetch('/api/enquiry',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({name:n,phone:p,offer:'Pre-lead: opened the landing page',note:'Captured at entry gate',source:src,src:src,campaign:camp,service_consent:true,marketing_consent:f.mkt.checked})});
const j=await r.json().catch(()=>({}));if(!r.ok){err.textContent=j.error||'Something went wrong. Please try again.';b.disabled=false;b.textContent='Show me the menu \u2192';return}
ss('mc_gate','1');ss('mc_name',n);g.classList.add('out');document.body.style.overflow='';setTimeout(()=>g.remove(),500)}catch(x){err.textContent='No connection. Please try again.';b.disabled=false;b.textContent='Show me the menu \u2192'}}}
/* ---- 2. WhatsApp "how to order" popup ---- */
const msg=item=>'Hi '+(cfg.settings.brand_name||'Merry Crate')+', I\u2019d like to order:\n\nItem: '+(item||'(write the item here)')+'\nQuantity: \nDelivery date: \nDelivery address: \nName: '+(ls('mc_name')||'')+'\n\n(Order code: '+src+')';
window.openWA=item=>{const num=String(cfg.settings.whatsapp_number||'').replace(/\D/g,'');if(!num){alert('WhatsApp is not set up yet.');return}
const text=msg(item),url='https://wa.me/'+num+'?text='+encodeURIComponent(text),o=document.createElement('div');o.className='wa-pop';o.setAttribute('role','dialog');o.setAttribute('aria-modal','true');
o.innerHTML='<div class="wa-card"><button class="wa-x" aria-label="Close">\u2715</button><h3>Order on WhatsApp in 3 steps</h3><ol><li><b>Tap \u201COpen WhatsApp\u201D</b> below. Your message is already typed for you.</li><li><b>Tell us your order right there:</b> fill in the item, quantity, delivery date and address after each colon.</li><li><b>Press send.</b> We confirm your order and price in the same chat.</li></ol><pre></pre><a class="submit wa-go" target="_blank" rel="noopener" href="'+url+'">Open WhatsApp \u2192</a><button class="flip wa-copy" type="button">Copy the message instead</button></div>';
document.body.append(o);$('pre',o).textContent=text;const x=()=>o.remove();$('.wa-x',o).onclick=x;o.onclick=e=>{if(e.target===o)x()};$('.wa-go',o).addEventListener('click',()=>setTimeout(x,300));
$('.wa-copy',o).onclick=e=>{navigator.clipboard&&navigator.clipboard.writeText(text);e.target.textContent='Copied. Paste it in WhatsApp.'};addEventListener('keydown',function k(e){if(e.key==='Escape'){x();removeEventListener('keydown',k)}})};
addEventListener('click',e=>{const a=e.target.closest&&e.target.closest('a[href^="https://wa.me/"]');if(a&&!a.closest('#ownerPortal')&&!a.closest('.wa-pop')){e.preventDefault();openWA()}},true);
/* WhatsApp buttons on flip cards and the sticky bar */
const add=()=>{document.querySelectorAll('.face.back:not([data-wa])').forEach(b=>{b.dataset.wa=1;const n=(b.querySelector('h3')||{}).textContent;const w=document.createElement('button');w.type='button';w.className='pill wa-btn';w.textContent='Order on WhatsApp';w.onclick=()=>openWA(n);b.querySelector('.flip:last-child')?b.insertBefore(w,b.querySelector('.flip:last-child')):b.append(w)});
const s=$('.sticky-cta:not([data-wa])');if(s){s.dataset.wa=1;const w=document.createElement('button');w.type='button';w.style.background='#128c4a';w.textContent='WhatsApp us';w.onclick=()=>openWA();s.append(w)}};
const c=$('.cards');if(c)new MutationObserver(add).observe(c,{childList:true,subtree:true});setTimeout(add,800);setTimeout(add,2500)})();

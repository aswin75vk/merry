/* If no WhatsApp number is set yet, Order now opens the order form instead of a dead link. */
addEventListener('load',function(){var a=document.getElementById('floatingWhatsApp');if(!a)return;
a.addEventListener('click',function(e){var h=a.getAttribute('href');if(!h||h==='#'){e.preventDefault();var b=document.querySelector('.offer .pill');if(b)b.click()}})});
/* Owner: automatic sending panel */
async function autoSend(test){var el=document.getElementById('sendCamp');if(!el||!el.value){alert('Save a WhatsApp or SMS campaign first.');return}
if(!test&&!confirm('Send this campaign now to every customer who opted in to marketing?'))return;
try{var r=await api('/api/admin/campaigns/send',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({id:Number(el.value),test:test})});alert(r.queued?('Queued '+r.queued+' message(s). Mode: '+r.mode):'Nothing to send. No opted-in customers yet?')}catch(e){alert(e.message||'Could not queue.')}loadMsgLog()}
async function loadMsgLog(){var box=document.getElementById('msgLog');if(!box)return;try{var d=await api('/api/admin/messaging');var m=document.getElementById('msgMode');
function E(x){return String(x==null?'':x).replace(/[&<>"']/g,function(c){return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]})}var live=d.mode.WhatsApp==='live';if(m)m.innerHTML=(live?'<b>WhatsApp: live</b>':'<b>WhatsApp: simulated</b> (no provider keys yet, nothing is really sent)')+' · SMS: '+E(d.mode.SMS)+' · Alerts and tests go to '+E(d.test_phone);
var c=d.counts||{};var cp=d.coupons||{};box.innerHTML='<p>Coupons issued: <b>'+Number(cp.issued||0)+'</b> · used: <b>'+Number(cp.used||0)+'</b></p><p>'+['Queued','Sent','Simulated','Failed','Skipped'].map(function(k){return k+': <b>'+Number(c[k]||0)+'</b>'}).join(' · ')+'</p>'+
'<table class="data-table"><tr><th>Time</th><th>To</th><th>Type</th><th>Status</th><th>Message</th></tr>'+d.recent.map(function(r){var t=document.createElement('div');t.textContent=r.body;return '<tr><td>'+E(String(r.created_at).slice(11,19))+'</td><td>'+E(String(r.phone).slice(-10))+'</td><td>'+E(r.kind)+'</td><td>'+E(r.status)+(r.error?' ('+E(String(r.error).slice(0,60))+')':'')+'</td><td>'+t.innerHTML+'</td></tr>'}).join('')+'</table>'}catch(e){}}
setInterval(loadMsgLog,4000);
/* Coupon funnel: reel/ad visitors get a short name + phone form and a real discount code */
(function(){if(document.body.classList.contains('owner-only'))return;
var _o=window.openModal;window.openModal=function(mode,offer,amount){_o.apply(this,arguments);
 if(mode==='coupon'){document.getElementById('modalTitle').textContent='Get your coupon';document.getElementById('modalDesc').textContent='Just your name and WhatsApp number. We send the code instantly.'}
 if((mode==='order'||mode==='gift')&&typeof lastReward==='string'&&lastReward){var i=document.querySelector('[name=coupon]');if(i)i.value=lastReward}
 var b=document.getElementById('useCpBtn');if(b)b.style.display='none'};
window.useCoupon=function(){closeModal();var o=document.querySelector('.offer');if(o)o.scrollIntoView({behavior:'smooth',block:'center'})};
new MutationObserver(function(){var r=document.getElementById('result'),b=document.getElementById('useCpBtn');if(r&&b)b.style.display=(r.style.display==='block'&&/^MERRY-/.test((document.getElementById('rewardCode')||{}).textContent||''))?'block':'none'}).observe(document.body,{subtree:true,attributes:true,attributeFilter:['style']});
fetch('/api/store').then(function(r){return r.json()}).then(function(j){var s=j.settings||{};document.querySelectorAll('[data-cp]').forEach(function(e){e.textContent=s.coupon_percent||10});document.querySelectorAll('[data-cd]').forEach(function(e){e.textContent=s.coupon_valid_days||7})}).catch(function(){});
var q=new URLSearchParams(location.search);if((q.get('src')||q.get('utm_source'))){try{if(sessionStorage.getItem('mc_cpopen'))return;sessionStorage.setItem('mc_cpopen',1)}catch(e){}setTimeout(function(){window.openModal('coupon')},2500)}
})();

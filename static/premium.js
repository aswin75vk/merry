(()=>{const rm=matchMedia('(prefers-reduced-motion:reduce)').matches,$=s=>document.querySelector(s);
const bar=document.createElement('div');bar.id='prog';document.body.prepend(bar);
addEventListener('scroll',()=>{bar.style.width=scrollY/(document.documentElement.scrollHeight-innerHeight)*100+'%'},{passive:true});
const items=['🍰 Plum cakes','🎁 Festive hampers','🥳 Party boxes','💌 Gift messages included','🏢 Corporate gifting from 10 boxes','⏰ Order early for Christmas delivery'];
const mq=document.createElement('div');mq.className='marquee';mq.setAttribute('aria-hidden','true');
const row=items.map(t=>'<span>'+t+'</span>').join('');mq.innerHTML='<div>'+row+row+row+row+'</div>';
const tb=$('.topbar');tb&&tb.after(mq);
let n=0;const wrap=node=>{[...node.childNodes].forEach(c=>{if(c.nodeType===3){const f=document.createDocumentFragment();c.textContent.split(/(\s+)/).forEach(t=>{if(!t.trim())return f.append(t);const s=document.createElement('span');s.className='w';s.style.setProperty('--i',n++);s.textContent=t;f.append(s)});c.replaceWith(f)}else wrap(c)})};
const h1=$('.hero h1');h1&&wrap(h1);
const deadline=new Date('2026-12-19T23:59:59+05:30'); /* edit to the real order deadline */
const hp=$('.hero-actions');
if(hp&&deadline>new Date()){const c=document.createElement('div');c.className='count';c.setAttribute('role','timer');c.setAttribute('aria-label','Time left to order');hp.after(c);
const tick=()=>{let s=Math.max(0,(deadline-new Date())/1000|0);const v=[['days',s/86400|0],['hrs',s/3600%24|0],['min',s/60%60|0],['sec',s%60]];c.innerHTML=v.map(x=>'<div><b>'+String(x[1]).padStart(2,'0')+'</b><small>'+x[0]+'</small></div>').join('')};tick();setInterval(tick,1000)}
const hero=$('.hero');
if(hero&&!rm){const cv=document.createElement('canvas');cv.id='snow';hero.prepend(cv);const x=cv.getContext('2d');let W,H,fl=[],on=true;
const rs=()=>{W=cv.width=hero.offsetWidth;H=cv.height=hero.offsetHeight};rs();addEventListener('resize',rs);
for(let i=0;i<55;i++)fl.push({x:Math.random()*W,y:Math.random()*H,r:1+Math.random()*2.6,v:.3+Math.random()*.9,d:Math.random()*6});
new IntersectionObserver(e=>on=e[0].isIntersecting).observe(hero);
(function f(t){requestAnimationFrame(f);if(!on||document.hidden)return;x.clearRect(0,0,W,H);x.fillStyle='#ffffffcc';fl.forEach(p=>{p.y+=p.v;p.x+=Math.sin(t/1200+p.d)*.5;if(p.y>H){p.y=-5;p.x=Math.random()*W}x.beginPath();x.arc(p.x,p.y,p.r,0,7);x.fill()})})()}
const build=a=>{if(a.dataset.p)return;a.dataset.p=1;const art=a.querySelector('.offer-art'),body=a.querySelector('.offer-body');if(!art||!body)return;
const name=(body.querySelector('h3')||{}).textContent||'',desc=(body.querySelector('p')||{}).textContent||'',btn=body.querySelector('button');
const inner=document.createElement('div'),fr=document.createElement('div'),bk=document.createElement('div');inner.className='inner';fr.className='face front';bk.className='face back';
fr.append(art,body);const fb=document.createElement('button');fb.className='flip';fb.type='button';fb.textContent="What's inside ↻";body.append(fb);
bk.innerHTML='<h3></h3><p style="margin:0;font-size:14px"></p><ul><li>Add a personal gift message</li><li>Choose your delivery date</li><li>Order confirmed on WhatsApp</li></ul>';
bk.querySelector('h3').textContent=name;bk.querySelector('p').textContent=desc;
const go=document.createElement('button');go.className='pill';go.type='button';go.textContent='Order this one';go.onclick=()=>btn&&btn.click();
const back=document.createElement('button');back.className='flip';back.type='button';back.textContent='↺ Back';bk.append(go,back);
const tg=()=>a.classList.toggle('flipped');fb.onclick=tg;back.onclick=tg;inner.append(fr,bk);a.replaceChildren(inner);a.classList.add('pre');io.observe(a)};
const io=new IntersectionObserver(es=>es.forEach(e=>{if(e.isIntersecting){e.target.classList.add('in');io.unobserve(e.target)}}),{threshold:.15});
const enhance=()=>document.querySelectorAll('.offer').forEach(build);
const cards=$('.cards');if(cards){enhance();new MutationObserver(enhance).observe(cards,{childList:true})}
document.querySelectorAll('.step,.banner,.section-head').forEach(e=>{e.classList.add('pre');io.observe(e)});
if(!rm&&matchMedia('(pointer:fine)').matches){addEventListener('pointermove',e=>{const t=e.target.closest&&e.target.closest('.offer,.gift-stack');if(!t)return;const r=t.getBoundingClientRect(),px=(e.clientX-r.left)/r.width,py=(e.clientY-r.top)/r.height;
t.style.setProperty('--ry',((px-.5)*14)+'deg');t.style.setProperty('--rx',((.5-py)*14)+'deg');t.style.setProperty('--mx',px*100+'%');t.style.setProperty('--my',py*100+'%');t.style.setProperty('--g',.7)});
addEventListener('pointerout',e=>{const t=e.target.closest&&e.target.closest('.offer,.gift-stack');if(t&&!t.contains(e.relatedTarget)){['--rx','--ry','--g'].forEach(k=>t.style.removeProperty(k))}})}
addEventListener('click',e=>{const b=e.target.closest&&e.target.closest('.pill,.btn-light,.btn-outline,.submit');if(!b||rm)return;
const r=b.getBoundingClientRect(),s=document.createElement('span');s.className='rip';const d=Math.max(r.width,r.height);s.style.cssText='width:'+d+'px;height:'+d+'px;left:'+(e.clientX-r.left-d/2)+'px;top:'+(e.clientY-r.top-d/2)+'px';b.append(s);setTimeout(()=>s.remove(),600);
if(b.classList.contains('submit'))for(let i=0;i<14;i++){const p=document.createElement('span');p.className='bit';p.textContent=['🎉','⭐','❄️','🎁'][i%4];p.style.left=e.clientX+'px';p.style.top=e.clientY+'px';document.body.append(p);
const a=Math.random()*6.28,k=60+Math.random()*90;p.animate([{transform:'translate(0,0) scale(1)',opacity:1},{transform:'translate('+Math.cos(a)*k+'px,'+(Math.sin(a)*k+60)+'px) scale(.4)',opacity:0}],{duration:900,easing:'ease-out'}).onfinish=()=>p.remove()}});
})();
(()=>{const h=document.querySelector('.hero');if(!h)return;const b=document.createElement('div');b.className='sticky-cta';b.innerHTML='<button type="button">Get your festive box</button>';b.firstChild.onclick=()=>openModal('enquiry');document.body.append(b);
new IntersectionObserver(e=>b.classList.toggle('show',!e[0].isIntersecting)).observe(h)})();
(()=>{const rm=matchMedia('(prefers-reduced-motion:reduce)').matches;const m={new:'new',enquiry:'new',contacted:'wait',pending:'wait',unpaid:'wait',qualified:'wait',confirmed:'won',paid:'won',delivered:'won',redeemed:'won',lost:'late',cancelled:'late',failed:'late'};
const tag=()=>document.querySelectorAll('.admin .status').forEach(e=>{const k=m[e.textContent.trim().toLowerCase()];if(k)e.dataset.s=k});
const cnt=el=>{const t=el.textContent,n=parseFloat(t.replace(/[^\d.]/g,''));if(rm||isNaN(n)||el.dataset.c===t||n===0)return;el.dataset.c=t;const pre=t.match(/^[^\d]*/)[0],ts=performance.now();(function f(now){const p=Math.min(1,(now-ts)/900),v=Math.round(n*(1-Math.pow(1-p,3)));el.textContent=pre+v.toLocaleString('en-IN');if(p<1)requestAnimationFrame(f);else el.textContent=t})(ts)};
const a=document.querySelector('.admin');if(!a)return;new MutationObserver(()=>{tag();a.querySelectorAll('.stat strong').forEach(cnt)}).observe(a,{childList:true,subtree:true,characterData:true})})();

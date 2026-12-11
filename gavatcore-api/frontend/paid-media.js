import { session } from './api.js';
const $ = id => document.getElementById(id);
let epoch = 0, live = false, busy = false, pendingId = null;
const urls = new Set();
const status = msg => { $('paid-status').textContent = msg; };
function button(text, action) {
  const b = document.createElement('button'); b.type='button'; b.className='secondary'; b.textContent=text;
  b.onclick=async()=>{ b.disabled=true; try { await action(); } catch(e){status(e.message);} finally{b.disabled=false;} };
  return b;
}
async function request(path, method='GET', body, raw=false, blob=false) {
  const response=await fetch('/api/paid-media'+path,{method,cache:'no-store',signal:AbortSignal.timeout(120000),
    headers:{Authorization:'Bearer '+session.token,'X-Paid-Media-Key':$('paid-key').value,'Content-Type':raw?'application/octet-stream':'application/json'},
    ...(body===undefined?{}:{body:raw?body:JSON.stringify(body)})});
  if(!response.ok) {
    const detail=await response.json().catch(()=>({}));
    throw new Error(typeof detail.detail==='string'?detail.detail:'İşlem başarısız ('+response.status+').');
  }
  return blob?response.blob():response.json();
}
function clearPreviews(){for(const u of urls)URL.revokeObjectURL(u); urls.clear(); $('paid-previews').replaceChildren();$('paid-library').replaceChildren();}
function reset(){epoch++;live=false;pendingId=null;$('paid-key').value='';$('paid-form').reset();$('paid-files').value='';clearPreviews();$('paid-history').replaceChildren();$('paid-metrics').textContent='';$('paid-live').textContent='Canlı durum: doğrulanmadı';status('');}
window.addEventListener('session-expired',reset);$('logout').addEventListener('click',reset);
function appendMedia(item){
  const lines=$('paid-items').value.trim().split(/\n/).filter(Boolean);
  const line=item.kind+' '+item.id;
  if(lines.includes(line)) return;
  if(lines.length>=10)throw new Error('En fazla 10 medya öğesi.');
  $('paid-items').value=[...lines,line].join('\n');
}
function previewCard(item, blob){
  const div=document.createElement('div');div.className='paid-tile';
  const url=URL.createObjectURL(blob);urls.add(url);
  const el=document.createElement(item.kind==='photo'?'img':'video');el.src=url;
  if(item.kind==='video'){el.controls=true;el.preload='metadata';}else{el.alt='Yüklenen fotoğraf önizlemesi';}
  div.append(el,button('Gönderiye ekle',()=>appendMedia(item)));return div;
}
async function upload(files){
  if(busy)return;
  const current=epoch;busy=true;
  try{
    for(const file of files){
      if(current!==epoch)return;
      status('Yükleniyor: '+file.name);
      const item=await request('/library','POST',file,true);
      if(current!==epoch)return;
      $('paid-previews').append(previewCard(item,file));appendMedia(item);
    }
    status('Medya hazır. Taslak oluşturabilirsiniz.');
  }catch(e){if(current===epoch)status(e.message);}finally{busy=false;$('paid-files').value='';}
}
$('paid-files').onchange=e=>upload([...e.target.files]);
$('paid-drop').ondragover=e=>e.preventDefault();
$('paid-drop').ondrop=e=>{e.preventDefault();upload([...e.dataTransfer.files]);};
async function library(){
  const current=epoch;const items=await request('/library');if(current!==epoch)return;
  const container=$('paid-library');container.replaceChildren();
  for(const item of items){
    const div=document.createElement('div');div.className='paid-tile';
    div.append(document.createTextNode(item.kind+' · '+Math.ceil(item.size/1024)+' KiB'),
      button('Ekle',()=>appendMedia(item)),
      button('Önizle',async()=>{const blob=await request('/library/'+encodeURIComponent(item.id),'GET',undefined,false,true);if(current===epoch)div.replaceChildren(previewCard(item,blob),button('Sil',async()=>{await request('/library/'+encodeURIComponent(item.id),'DELETE');await library();}));}),
      button('Sil',async()=>{await request('/library/'+encodeURIComponent(item.id),'DELETE');await library();}));
    container.append(div);
  }
}
$('paid-library-refresh').onclick=()=>library().catch(e=>status(e.message));
async function history(){
  const current=epoch;const [posts, mode]=await Promise.all([request('/posts'),request('/status')]);if(current!==epoch)return;
  live=mode.live_enabled;$('paid-live').textContent=live?'Canlı motor açık · Her taslak ayrı onay ister':'Canlı motor kapalı · Taslaklar otomatik gönderilmez';
  $('paid-history').replaceChildren();
  const counts={};for(const p of posts)counts[p.status]=(counts[p.status]||0)+1;
  $('paid-metrics').textContent='Son '+posts.length+' kayıt: '+(counts.published||0)+' yayınlandı · '+(counts.draft||0)+' taslak · '+(counts.scheduled||0)+' zamanlandı · '+((counts.unknown||0)+(counts.sending||0))+' inceleme. Satış geliri Telegram kanal bakiyesinden izlenir.';
  for(const post of posts){
    const li=document.createElement('li');li.textContent=new Date(post.due*1000).toLocaleString('tr-TR')+' · '+post.stars+' ⭐ · '+post.status+' · '+post.caption+(post.message_id?' · Mesaj '+post.message_id:'');
    if(['draft','scheduled'].includes(post.status))li.append(' ',button('İptal',async()=>{await request('/posts/'+post.id,'DELETE');await history();}));
    if(post.status==='draft'){
      const approve=button('Yayın onayı ver',async()=>{
        const requested=window.prompt('Yayın zamanı (ISO 8601, saat dilimi dahil)',new Date(post.due*1000).toISOString());
        if(requested===null)return;
        const due=new Date(requested).toISOString();
        if(!window.confirm('@harikakanalim · '+post.stars+' Stars · '+new Date(due).toLocaleString('tr-TR')+' — yayın onaylansın mı?'))return;
        await request('/posts/'+post.id+'/approve','POST',{due,confirm:true});await history();
      });
      approve.disabled=!live;li.append(' ',approve);
    }
    $('paid-history').append(li);
  }
}
$('paid-check').onclick=async()=>{try{const current=epoch;const r=await request('/channel');if(current===epoch){status(r.channel+' · Yetki doğrulandı');await history();}}catch(e){status(e.message);}};
$('paid-refresh').onclick=()=>history().catch(e=>status(e.message));
$('paid-form').onsubmit=async event=>{
  event.preventDefault();const current=epoch,submit=$('paid-submit');submit.disabled=true;
  try{
    const media=$('paid-items').value.trim().split(/\n/).map(line=>{const [type,media,...extra]=line.trim().split(/\s+/);if(extra.length||!media)throw new Error('Medya referanslarını kontrol edin.');return {type,media};});
    pendingId ||= crypto.randomUUID();
    const result=await request('/posts','POST',{stars:Number($('paid-stars').value),media,caption:$('paid-caption').value,due:new Date($('paid-due').value).toISOString(),confirm:true,request_id:pendingId});
    pendingId=null;if(current===epoch){status('Kayıt durumu: '+result.status+'. Taslaklar ayrı yayın onayı gerektirir.');await history();}
  }catch(e){if(current===epoch)status(e.message);}finally{submit.disabled=false;}
};

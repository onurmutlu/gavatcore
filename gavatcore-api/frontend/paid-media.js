import { session } from './api.js';
const $ = id => document.getElementById(id);
let epoch = 0;
const status = msg => { $('paid-status').textContent = msg; };
async function request(path, method='GET', body) {
  const response = await fetch('/api/paid-media' + path, {
    method, cache:'no-store', signal:AbortSignal.timeout(30000),
    headers:{Authorization:'Bearer '+session.token, 'X-Paid-Media-Key':$('paid-key').value, 'Content-Type':'application/json'},
    ...(body === undefined ? {} : {body: JSON.stringify(body)})
  });
  if (!response.ok) throw new Error('İşlem başarısız ('+response.status+'). Yetki, alanlar ve bağlantıyı kontrol edin.');
  return response.json();
}
function reset() {
  epoch++; $('paid-key').value=''; $('paid-form').reset(); $('paid-history').replaceChildren(); status('');
}
window.addEventListener('session-expired', reset);
$('logout').addEventListener('click', reset);
async function history() {
  const current=epoch;
  const posts=await request('/posts');
  if(current!==epoch) return;
  $('paid-history').replaceChildren();
  for(const post of posts) {
    const li=document.createElement('li');
    li.textContent= new Date(post.due*1000).toLocaleString('tr-TR')+' · '+post.stars+' ⭐ · '+post.status+' · '+post.caption+(post.message_id ? ' · Mesaj '+post.message_id : '');
    if(post.status==='scheduled') {
      const cancel=document.createElement('button'); cancel.type='button'; cancel.className='secondary'; cancel.textContent='İptal';
      cancel.onclick=async()=>{try{await request('/posts/'+post.id,'DELETE'); await history();}catch(e){status(e.message);}};
      li.append(' ',cancel);
    }
    $('paid-history').append(li);
  }
}
$('paid-check').onclick=async()=>{try{const current=epoch; const result=await request('/channel'); if(current===epoch) status(result.channel+' · Yetki doğrulandı · '+(result.live_enabled?'Yayın açık':'Yayın kapalı'));}catch(e){status(e.message);}};
$('paid-refresh').onclick=async()=>{try{await history();}catch(e){status(e.message);}};
$('paid-form').onsubmit=async event=>{
  event.preventDefault(); const current=epoch; const submit=$('paid-submit'); submit.disabled=true;
  try{
    const media=$('paid-items').value.trim().split(/\n/).map(line=>{const [type,media,...extra]=line.trim().split(/\s+/);if(extra.length||!media)throw new Error('Her satır: photo veya video, ardından file_id');return {type,media};});
    if(!window.confirm('@harikakanalim için bu ücretli gönderiyi zamanlamak istiyor musunuz? Canlı yayın açıksa belirtilen saatte gönderilir.')) return;
    await request('/posts','POST',{stars:Number($('paid-stars').value),media,caption:$('paid-caption').value,due:new Date($('paid-due').value).toISOString(),confirm:true});
    if(current===epoch){status('Zamanlandı. Yayın durumu geçmişten takip edilebilir.');$('paid-form').reset();await history();}
  }catch(e){if(current===epoch)status(e.message);}finally{submit.disabled=false;}
};

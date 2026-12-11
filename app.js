'use strict';
const $=id=>document.getElementById(id);
const num=new Intl.NumberFormat('tr-TR');
let media=[], posts=[], seq=0;
const feedback=msg=>{$('feedback').textContent=msg;};
function localDate(date){const d=new Date(date.getTime()-date.getTimezoneOffset()*60000);return d.toISOString().slice(0,16);}
function price(){const p=Number($('price').value);return Number.isInteger(p)&&p>=1&&p<=25000?p:0;}
function update(){
  $('preview-caption').textContent=$('caption').value;
  $('preview-count').textContent=media.length?media.length+' medya öğesi':'Medya seçilmedi';
  $('media-count').textContent=media.length+' / 10';
  $('unlock').textContent='🔓 '+num.format(price())+' ⭐ ile kilidi aç';
  $('buyer-label').textContent=num.format(Number($('buyers').value))+' alıcı';
  $('estimate').textContent=num.format(price()*Number($('buyers').value))+' ⭐';
  $('gross').textContent=$('estimate').textContent;
}
function button(label,action){const b=document.createElement('button');b.type='button';b.textContent=label;b.addEventListener('click',action);return b;}
function renderMedia(){
  $('media').replaceChildren();
  for(const item of media){
    const tile=document.createElement('div');tile.className='thumb';
    let preview;
    if(item.url){preview=document.createElement(item.kind==='video'?'video':'img');preview.src=item.url;if(item.kind==='video')preview.controls=true;else preview.alt='Yerel medya önizlemesi';}
    else{preview=document.createElement('div');preview.className='sample';preview.textContent='✦';}
    tile.append(preview,button('Kaldır',()=>{if(item.url)URL.revokeObjectURL(item.url);media=media.filter(x=>x!==item);renderMedia();}));$('media').append(tile);
  }update();
}
function addFiles(files){
  for(const f of files){
    if(media.length>=10){feedback('En fazla 10 öğe.');break;}
    const kind=f.type==='video/mp4'?'video':['image/jpeg','image/png'].includes(f.type)?'photo':null;
    if(!kind||f.size>(kind==='video'?20:10)*1024*1024){feedback('Dosya türü veya boyutu uygun değil.');continue;}
    if(media.reduce((n,m)=>n+(m.size||0),0)+f.size>40*1024*1024){feedback('Albüm en fazla 40 MiB.');break;}
    media.push({kind,url:URL.createObjectURL(f),size:f.size});
  }renderMedia();
}
function renderHistory(){
  $('published').textContent=posts.filter(p=>p.state==='Yayınlandı (demo)').length;
  $('drafts').textContent=posts.filter(p=>p.state==='Taslak').length;
  $('scheduled').textContent=posts.filter(p=>p.state==='Zamanlandı').length;
  $('history').replaceChildren();
  if(!posts.length){const p=document.createElement('p');p.className='muted';p.textContent='Henüz demo gönderisi yok. İlk taslağını oluştur.';$('history').append(p);}
  for(const post of [...posts].reverse()){
    const row=document.createElement('div');row.className='row';
    const detail=document.createElement('div'),title=document.createElement('strong'),meta=document.createElement('small');
    title.textContent=post.caption||'Başlıksız içerik';meta.textContent=num.format(post.price)+' ⭐ · '+post.count+' medya · '+new Date(post.due).toLocaleString('tr-TR')+' · '+post.state;
    detail.append(title,meta);
    const actions=document.createElement('div');actions.className='row-actions';
    if(post.state==='Taslak')actions.append(button('Demo onayı',()=>{post.state='Zamanlandı';renderHistory();}));
    if(['Taslak','Zamanlandı'].includes(post.state))actions.append(button('İptal',()=>{post.state='İptal';renderHistory();}));
    row.append(detail,actions);$('history').append(row);
  }
}
$('files').addEventListener('change',e=>{addFiles(e.target.files);e.target.value='';});
$('drop').addEventListener('dragover',e=>{e.preventDefault();$('drop').classList.add('active');});
$('drop').addEventListener('dragleave',()=>$('drop').classList.remove('active'));
$('drop').addEventListener('drop',e=>{e.preventDefault();$('drop').classList.remove('active');addFiles(e.dataTransfer.files);});
$('sample').addEventListener('click',()=>{if(media.length>=10){feedback('En fazla 10 öğe.');return;}media.push({kind:'photo',size:0});renderMedia();});
for(const id of ['price','caption','buyers'])$(id).addEventListener('input',update);
$('quick').addEventListener('click',e=>{if(e.target.dataset.price){$('price').value=e.target.dataset.price;update();}});
$('composer').addEventListener('submit',e=>{e.preventDefault();const due=new Date($('due').value);
  if(!media.length||!price()||!Number.isFinite(due.getTime())||due.getTime()<Date.now()-60000){feedback('Geçerli medya, fiyat ve gelecek yayın tarihi seç.');return;}
  posts.push({id:++seq,caption:$('caption').value,price:price(),due:due.toISOString(),state:'Taslak',count:media.length});renderHistory();feedback('Taslak kaydedildi. Gerçek yayın yok.');
});
$('simulate').addEventListener('click',()=>{for(const p of posts)if(p.state==='Zamanlandı')p.state='Yayınlandı (demo)';renderHistory();feedback('Demo zamanı ilerletildi; Telegram bağlantısı yapılmadı.');});
$('reset').addEventListener('click',()=>{for(const m of media)if(m.url)URL.revokeObjectURL(m.url);media=[];posts=[];seq=0;$('composer').reset();$('due').value=localDate(new Date(Date.now()+3600000));$('buyers').value=100;renderMedia();renderHistory();feedback('Demo sıfırlandı.');});
$('due').value=localDate(new Date(Date.now()+3600000));renderMedia();renderHistory();

/* „Започни с план": качване → обработка на сървъра → 3D оглед.
   Обработката е на сървъра (server.py) и оцелява презареждане: номерът
   ѝ е в адреса (?id=…), а последните се помнят в този браузър. */
import {$, $$, api, euro, number, text} from './site.js';

const MAX_BYTES = 15 * 1024 * 1024;
const TYPES = ['image/png', 'image/jpeg', 'image/webp'];
const ORDER = ['чака', 'разчитане', 'план', 'строеж', 'готово'];
const STYLE_WORD = {modern: 'Модерен', nordic: 'Скандинавски', classic: 'Класически'};
const RECENT_KEY = 'archistudio-plans';

let file = null;
let timer = null;

/* ---------- избор на файл ---------- */
function showError(message){
  const box = $('#form-error');
  box.innerHTML = `<b>${text(message)}</b>`;
  box.hidden = false;
}

function choose(chosen){
  $('#form-error').hidden = true;
  if(!chosen) return;
  if(chosen.type === 'application/pdf' || /\.pdf$/i.test(chosen.name)){
    return showError('PDF не се приема направо — запишете страницата с плана като PNG или JPEG.');
  }
  if(!TYPES.includes(chosen.type)) return showError('Файлът трябва да е изображение: PNG, JPEG или WebP.');
  if(chosen.size > MAX_BYTES) return showError('Файлът е над 15 MB — намалете снимката.');
  file = chosen;
  const url = URL.createObjectURL(chosen);
  $('#preview-img').src = url;
  $('#preview-name').textContent = `${chosen.name} · ${(chosen.size / 1024 / 1024).toFixed(1).replace('.', ',')} MB`;
  $('#preview').hidden = false;
  $('#drop').hidden = true;
  $('#start').disabled = false;
  if(!$('#name').value) $('#name').value = chosen.name.replace(/\.[^.]+$/, '').slice(0, 80);
}

$('#file').addEventListener('change', event => choose(event.target.files[0]));
$('#change').addEventListener('click', () => {
  file = null;
  $('#file').value = '';
  $('#preview').hidden = true;
  $('#drop').hidden = false;
  $('#start').disabled = true;
  $('#file').click();
});
const drop = $('#drop');
['dragenter', 'dragover'].forEach(type => drop.addEventListener(type, event => {
  event.preventDefault(); drop.classList.add('over');
}));
['dragleave', 'drop'].forEach(type => drop.addEventListener(type, event => {
  event.preventDefault(); drop.classList.remove('over');
}));
drop.addEventListener('drop', event => choose(event.dataTransfer.files[0]));

/* ---------- изпращане ---------- */
$('#form').addEventListener('submit', async event => {
  event.preventDefault();
  if(!file) return;
  const area = $('#area').value.trim().replace(',', '.');
  if(area && !(Number(area) >= 5 && Number(area) <= 2000)){
    return showError('Площта трябва да е число между 5 и 2000 м².');
  }
  const params = new URLSearchParams({name: $('#name').value.trim()});
  if(area) params.set('area', area);
  if($('#hint').value.trim()) params.set('hint', $('#hint').value.trim());

  $('#start').disabled = true;
  try{
    const job = await api('/api/plans?' + params, {method: 'POST', body: file,
                                                     headers: {'Content-Type': file.type}});
    remember(job);
    history.replaceState(null, '', '?id=' + job.id);
    follow(job.id);
  }catch(error){
    showError(error.message);
    $('#start').disabled = false;
  }
});

/* ---------- проследяване ---------- */
function paint(job){
  $('#idle').hidden = true;
  $('#progress').hidden = false;
  const reached = ORDER.indexOf(job.stage === 'грешка' ? lastStage(job) : job.stage);
  $$('#timeline li').forEach((li, index) => {
    li.className = '';
    if(job.stage === 'грешка' && index === reached) li.className = 'fail';
    else if(index < reached || job.stage === 'готово') li.className = 'done';
    else if(index === reached) li.className = 'now';
  });

  const failure = $('#failure');
  failure.hidden = job.stage !== 'грешка';
  if(job.stage === 'грешка'){
    failure.innerHTML = `<p><b>Обработката не стана.</b></p><p>${text(job.error)}</p>` +
      (job.advice ? `<p>${text(job.advice)}</p>` : '') +
      `<p style="margin-top:10px"><a class="link-arrow" href="/upload">Опитай с друг файл</a></p>`;
  }

  const result = $('#result');
  result.hidden = job.stage !== 'готово';
  if(job.stage === 'готово' && job.result){
    const r = job.result;
    const warnings = (r.warnings || []).map(w => `<li>${text(w)}</li>`).join('');
    const styles = (r.styles || []).map(s =>
      `<a class="btn btn-outline btn-sm" href="${text(r.viewer)}?style=${encodeURIComponent(s.id)}">${text(STYLE_WORD[s.id] || s.id)} · ${euro(s.total_eur)}</a>`).join('');
    result.innerHTML =
      `<table class="result-rooms"><caption class="sr-only">Разпознатите помещения</caption>` +
      r.rooms.map(room => `<tr><td>${text(room.name)}</td><td class="num">${number(room.area_m2, 2)} м²</td></tr>`).join('') +
      `<tr><td><b>Общо</b></td><td class="num"><b>${number(r.area_m2, 2)} м²</b></td></tr></table>` +
      `<p class="hint">${r.walls} стени, ${r.openings} отвора · мащаб ${text(scaleText(r.scale))}</p>` +
      (warnings ? `<details style="margin-top:10px"><summary class="hint">Бележки от разчитането</summary><ul class="hint">${warnings}</ul></details>` : '') +
      `<div class="result-actions"><a class="btn btn-primary" href="${text(r.viewer)}">Отвори в 3D
         <svg aria-hidden="true"><use href="/assets/icons.svg#arrow"/></svg></a>${styles}</div>`;
    result.querySelector('.btn-primary')?.focus();
  }
}

function lastStage(job){ return ORDER.includes(job.failed_at) ? job.failed_at : 'разчитане'; }
function scaleText(scale){
  if(!scale) return '';
  const how = scale.method === 'from_area' ? 'по площта' : `по ${scale.used} размера от чертежа`;
  return `${number(scale.mm_per_px, 2)} мм на пиксел, ${how}`;
}

async function follow(id){
  clearTimeout(timer);
  let job;
  try{
    job = await api('/api/plans/' + id);
  }catch(error){
    $('#idle').hidden = false;
    $('#idle').innerHTML = `<div class="alert alert-error"><b>${text(error.message)}</b></div>`;
    return;
  }
  paint(job);
  remember(job);
  if(!job.done) timer = setTimeout(() => follow(id), 2000);
}

/* ---------- последните обработки в този браузър ---------- */
function recent(){
  try{ return JSON.parse(localStorage.getItem(RECENT_KEY) || '[]'); }catch{ return []; }
}
function remember(job){
  const list = recent().filter(item => item.id !== job.id);
  list.unshift({id: job.id, name: job.name, stage: job.stage, created: job.created});
  try{ localStorage.setItem(RECENT_KEY, JSON.stringify(list.slice(0, 6))); }catch{ /* частен прозорец */ }
  showRecent();
}
function showRecent(){
  const list = recent();
  $('#recent-box').hidden = !list.length;
  $('#recent').innerHTML = list.map(item =>
    `<li><a href="/upload?id=${encodeURIComponent(item.id)}"><span>${text(item.name)}</span>
       <small>${text(item.stage)} · ${new Date(item.created * 1000).toLocaleString('bg-BG', {dateStyle: 'short', timeStyle: 'short'})}</small></a></li>`).join('');
}

showRecent();
const asked = new URLSearchParams(location.search).get('id');
if(asked && /^[0-9a-f]{12}$/.test(asked)) follow(asked);

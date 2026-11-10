/* Таблото „Започни с план" — едно приложение, без препращане към други
   страници. Изгледите се сменят по адреса след # :
     #tablo              числата, какво се генерира, последните планове
     #nov                нов план — три екрана: чертеж → данни → преглед
     #plan/<номер>       генерирането на един план (със „Спри") и резултатът
     #proverka/<номер>   проверката на разчетения план върху чертежа (review.js)
     #planove            всички мои планове (/api/my/plans)
     #katalog[/стил]     каталогът (/api/catalogue) с търсене и филтри
     #stilove            трите стила
     #3d/<номер>[/стил]  3D огледът на плана — вътре в таблото
     #nastroiki[/раздел] настройките: профил, план и използване,
                         предпочитания, акаунт                          */
import {$, $$, api, euro, locale, number, t, text} from './site.js';
import {lang, setLang} from './i18n.js';
import {desktopNotice, isPhone} from './desktop.js';
import {openReview, reviewDirty} from './review.js';
import {dashboardGuide, seen as guideSeen} from './onboarding.js';
import {prefs} from './consent-store.js';
import {photo} from './photo.js';

const MAX_BYTES = 15 * 1024 * 1024;
const TYPES = ['image/png', 'image/jpeg', 'image/webp'];
const ORDER = ['чака', 'разчитане', 'план', 'преглед', 'строеж', 'готово'];
const STYLE_WORD = {modern: t('Модерен'), nordic: t('Скандинавски'), classic: t('Класически')};
const CRUMB = {tablo: t('Табло'), nov: t('Нов план'), plan: t('План'), planove: t('Моите планове'),
               katalog: t('Каталог'), stilove: t('Стилове'), '3d': t('3D оглед'), nastroiki: t('Настройки'),
               proverka: t('Проверка на плана')};
const json = {'Content-Type': 'application/json'};
const DATE = {day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit'};

let plans = [];
let site = null;
let shownPlan = null;          // номерът на плана в изгледа #plan
let planTimer = null, listTimer = null;

/* =================== изгледите =================== */
let shownHash = location.hash;
function route(){
  const [view = 'tablo', a = ''] = decodeURIComponent(location.hash.slice(1).split('?')[0]).split('/');
  const name = CRUMB[view] ? view : 'tablo';
  // незаписани поправки в проверката на плана — питаме, преди да ги изгубим
  if(location.hash !== shownHash && reviewDirty() && !confirm(t('Имате незаписани поправки на плана. Да ги изоставя ли?'))){
    history.replaceState(null, '', shownHash);
    return;
  }
  shownHash = location.hash;
  $$('.dash-view').forEach(v => { v.hidden = v.dataset.view !== name; });
  const navFor = {plan: 'planove', '3d': 'planove', proverka: 'planove'}[name] || name;
  $$('[data-nav]').forEach(link => link.classList.toggle('on', link.dataset.nav === navFor));
  $('#crumb').textContent = CRUMB[name];
  document.body.classList.toggle('dash-in-3d', name === '3d');
  if(name !== '3d') $('#v3d').src = 'about:blank';           // огледът е тежък — пуска се веднага
  if(name !== 'plan'){ shownPlan = null; clearTimeout(planTimer); }
  if(name === '3d') open3d(a + (location.hash.includes('?') ? '?' + location.hash.split('?')[1] : ''));
  if(name === 'plan') openPlan(a);
  if(name === 'proverka') openReview(a);
  if(name === 'nov') step(currentStep);
  if(name === 'katalog') showCatalogue(a);
  if(name === 'stilove') showStyles();
  if(name === 'nastroiki') showSettings(a);
  setMenu(false);
  setAccount(false);
  scrollTo(0, 0);
}
addEventListener('hashchange', route);

/* =================== профилът — долу в лентата =================== */
let me = null;                 // профилът от /api/auth/me — с плана и използването
let paid = false;
const STYLE_WORD_BG = STYLE_WORD;
const chosenStyle = () => $('input[name="style"]:checked')?.value || 'modern';
const post = (path, body) => api(path, {method: 'POST', headers: json, body: JSON.stringify(body)});
const LONG_DATE = {day: 'numeric', month: 'long', year: 'numeric'};
let prefsApplied = false;

function showUser(user){
  me = {...me, ...user};
  const first = (me.name || '').trim().split(/\s+/)[0] || me.email.split('@')[0];
  $$('[data-user-name]').forEach(el => { el.textContent = me.name; });
  $$('[data-user-email]').forEach(el => { el.textContent = me.email; });
  $('[data-user-first]').textContent = first;
  $$('[data-user-initial]').forEach(el => { el.textContent = (first[0] || '?').toUpperCase(); });
  $$('[data-avatar]').forEach(box => {
    let img = box.querySelector('img');
    if(me.avatar){
      if(!img){ img = document.createElement('img'); img.alt = ''; box.append(img); }
      if(img.getAttribute('src') !== me.avatar) img.src = me.avatar;
    }else img?.remove();
  });
  $('#avatar-remove').hidden = !me.avatar;
  paid = me.plan && me.plan !== 'free';
  $$('[data-user-plan-name]').forEach(el => { el.textContent = me.plan_name || ''; });
  if(me.limit){
    $('[data-user-usage]').textContent = t('{използвани} от {лимит} генерирания този месец', {използвани: me.used, лимит: me.limit});
    $('[data-user-bar]').style.setProperty('--p', Math.min(100, me.used / me.limit * 100) + '%');
  }
  $$('[data-portal]').forEach(button => { button.hidden = !paid; });
  $('#style-choice').hidden = paid;           // платените — и трите стила
  $('#style-all').hidden = !paid;
  // настройките → профил
  if(document.activeElement !== $('#set-name')){ $('#set-name').value = me.name; $('#name-save').disabled = true; }
  const ways = {google: 'Google', discord: 'Discord', password: t('имейл и парола')};
  $('#set-providers').textContent = (me.providers || []).map(k => ways[k] || k).join(' · ') || '—';
  $('#set-since').textContent = me.created_at ? new Date(me.created_at * 1000).toLocaleDateString(locale, LONG_DATE) : '—';
  // предпочитанията
  const prefs = me.prefs || {};
  const radio = $(`input[name="pref-style"][value="${prefs.style || 'modern'}"]`);
  if(radio) radio.checked = true;
  $('#pref-units').value = prefs.units || '';
  $('#pref-style-why').textContent = paid ? t('при вашия план се генерират и трите — с този се отваря 3D огледът')
                                          : t('безплатният план генерира един стил — този е избран в „Нов план“');
  syncSecurity();
  if(!prefsApplied){ prefsApplied = true; applyPrefs(); }
}
/* Предпочитанията → празния „Нов план“ (не пипа започнат). */
function applyPrefs(){
  if(file || currentStep !== 1 || !me) return;
  const radio = $(`input[name="style"][value="${me.prefs?.style || 'modern'}"]`);
  if(radio) radio.checked = true;
  $('#units').value = me.prefs?.units || '';
}
const refreshMe = () => api('/api/auth/me').then(({user}) => {
  if(!user) return location.assign('/login?next=/upload');
  showUser(user);
  return user;
});
refreshMe().catch(() => {});

const accBtn = $('.dash-account-btn'), accMenu = $('#account-menu');
function setAccount(open){
  if(open === !accMenu.hidden) return;
  accMenu.hidden = !open;
  accBtn.setAttribute('aria-expanded', String(open));
  if(open) refreshMe().catch(() => {});       // използването — прясно
}
accBtn.addEventListener('click', () => setAccount(accMenu.hidden));
accMenu.addEventListener('click', event => { if(event.target.closest('a')) setAccount(false); });
document.addEventListener('click', event => { if(!event.target.closest('.dash-account')) setAccount(false); });
$$('[data-logout]').forEach(button => button.addEventListener('click', async () => {
  await fetch('/api/auth/logout', {method: 'POST', headers: json, body: '{}'});
  location.assign('/');
}));

/* лентата се свива до иконки — изборът се помни в този браузър */
const dash = $('.dash'), collapseBtn = $('.dash-collapse');
const COLLAPSED_KEY = 'archistudio-dash-collapsed';
function setCollapsed(on){
  dash.classList.toggle('collapsed', on);
  collapseBtn.setAttribute('aria-pressed', String(on));
  const word = on ? t('Покажи менюто') : t('Скрий менюто');
  collapseBtn.title = word;
  collapseBtn.querySelector('.sr-only').textContent = word;
  try{ prefs.set(COLLAPSED_KEY, on ? '1' : '0'); }catch{ /* без памет — пак работи */ }
}
{
  let start = false;
  try{ start = prefs.get(COLLAPSED_KEY) === '1'; }catch{ /* няма */ }
  dash.style.transition = 'none';                         // при зареждане — без плъзгане
  setCollapsed(start);
  requestAnimationFrame(() => requestAnimationFrame(() => { dash.style.transition = ''; }));
}
collapseBtn.addEventListener('click', () => { setCollapsed(!dash.classList.contains('collapsed')); setAccount(false); });

/* подсказките на свитата лента — от title (вече преведен), без двойната на браузъра */
$$('.dash-nav [title]').forEach(el => { el.dataset.tip = el.title; el.removeAttribute('title'); });

const side = $('#dash-side'), scrim = $('.dash-scrim'), menuBtn = $('.dash-menu');
function setMenu(open){
  side.classList.toggle('open', open);
  scrim.hidden = !open;
  menuBtn.setAttribute('aria-expanded', String(open));
}
menuBtn.addEventListener('click', () => setMenu(!side.classList.contains('open')));
scrim.addEventListener('click', () => setMenu(false));
addEventListener('keydown', event => {
  if(event.key !== 'Escape') return;
  if(!accMenu.hidden){ setAccount(false); accBtn.focus(); }
  setMenu(false);
});

/* =================== общото за план =================== */
function badge(job){
  if(job.stage === 'готово') return ['ok', t('Готово')];
  if(job.stage === 'грешка') return ['bad', t('Грешка')];
  if(job.stage === 'спряно') return ['off', t('Спряно')];
  if(job.stage === 'преглед') return ['review', t('Чака проверка')];
  return ['work', job.stage === 'чака' ? t('Чака') : t('Генерира се')];
}
const lastStage = job => ORDER.includes(job.failed_at) ? job.failed_at : 'разчитане';
const reachedOf = job => ORDER.indexOf(job.stage === 'грешка' || job.stage === 'спряно' ? lastStage(job) : job.stage);
const percent = job => job.stage === 'готово' ? 100 : Math.max(6, reachedOf(job) / (ORDER.length - 1) * 100);
function since(seconds){
  const s = Math.max(0, Math.round(seconds));
  return s < 60 ? t('{с} с', {с: s}) : t('{мин} мин {с} с', {мин: Math.floor(s / 60), с: String(s % 60).padStart(2, '0')});
}
const act = (id, what) => api(`/api/my/plans/${id}/${what}`, {method: 'POST', headers: json, body: '{}'});

/* =================== числата и списъците =================== */
function kpis(){
  const ready = plans.filter(p => p.stage === 'готово');
  const area = ready.reduce((sum, p) => sum + (p.result?.area_m2 || 0), 0);
  $('[data-kpi="plans"]').textContent = String(plans.length);
  $('[data-kpi="ready"]').textContent = String(ready.length);
  $('[data-kpi="area"]').textContent = number(area, 0) + ' ' + t('м²');
  const working = plans.filter(p => !p.done && p.stage !== 'преглед').length;
  $('[data-kpi-sub="ready"]').textContent = working ? t('{брой} се генерира', {брой: working}) : t('с 3D оглед');
  $('[data-count-plans]').textContent = String(plans.length);
}
const siteReady = api('/api/site').then(data => {
  site = data;
  $('[data-kpi="products"]').textContent = String(data.stats.products);
  $('[data-kpi-sub="shops"]').textContent = t('от {брой} магазина', {брой: data.stats.shops.length});
}).catch(() => {});

function row(p, full){
  const [kind, word] = badge(p);
  const r = p.result;
  const when = new Date(p.created * 1000).toLocaleString(locale, DATE);
  return `<tr data-id="${text(p.id)}">
    <td><a class="dash-plan" href="#plan/${text(p.id)}">${p.image ? `<img src="${text(photo(p.image))}" alt="" loading="lazy">` : '<span class="ph"></span>'}
      <span><b>${text(p.name)}</b><small>${when}</small></span></a></td>
    ${full ? `<td data-label="${text(t('Качен'))}">${when}</td>` : ''}
    <td data-label="${text(t('Площ'))}">${r ? number(r.area_m2, 1) + ' ' + t('м²') : '—'}</td>
    ${full ? `<td data-label="${text(t('Помещения'))}">${r ? r.rooms.length : '—'}</td>` : ''}
    <td><span class="dash-badge ${kind}">${word}</span></td>
    <td><div class="dash-actions">
      ${p.stage === 'готово' && r ? `<a class="dash-btn dash-btn-sm" href="#3d/${text(p.id)}">${t('3D оглед')}</a>` : ''}
      ${p.stage === 'преглед'
        ? `<a class="dash-btn dash-btn-sm dash-btn-gold" href="#proverka/${text(p.id)}">${t('Провери плана')}</a>`
        : `<a class="dash-btn dash-btn-sm" href="#plan/${text(p.id)}">${p.done ? t('Детайли') : t('Следи')}</a>`}
      ${!p.done && p.stage !== 'преглед' ? `<button class="dash-btn dash-btn-sm dash-btn-danger" type="button" data-cancel="${text(p.id)}">${t('Спри')}</button>` : ''}
      ${full && (p.done || p.stage === 'преглед') ? `<button class="dash-btn dash-btn-sm dash-btn-danger" type="button" data-delete="${text(p.id)}">${t('Изтрий')}</button>` : ''}
    </div></td></tr>`;
}
function activeCard(p){
  if(p.stage === 'преглед') return `<a class="dash-active-row dash-active-review" href="#proverka/${text(p.id)}">
    <span><b>${text(p.name)}</b><small>${text(t('Чака вашата проверка на плана'))}</small></span>
    <span class="dash-badge review">${text(t('Провери'))}</span></a>`;
  return `<a class="dash-active-row" href="#plan/${text(p.id)}">
    <span><b>${text(p.name)}</b><small>${text(p.note || p.stage_text)} · ${since(Date.now() / 1000 - p.created)}</small></span>
    <span class="dash-bar dash-bar-sm"><i style="--p:${percent(p)}%"></i></span></a>`;
}
async function loadPlans(){
  try{ ({plans} = await api('/api/my/plans')); }catch(error){
    if(error.status === 401) return location.assign('/login?next=/upload');
  }
  kpis();
  $('#plans-count').textContent = plans.length ? (plans.length === 1 ? t('1 план') : t('{брой} плана', {брой: plans.length})) : '';
  $$('[data-plans-empty]').forEach(el => { el.hidden = plans.length > 0; });
  $('#plans').hidden = $('#recent').hidden = !plans.length;
  $('#plans tbody').innerHTML = plans.map(p => row(p, true)).join('');
  $('#recent tbody').innerHTML = plans.slice(0, 4).map(p => row(p, false)).join('');
  const active = plans.filter(p => !p.done);
  $('#active').innerHTML = active.map(activeCard).join('');
  $('#active-empty').hidden = active.length > 0;
  $('#active-count').textContent = active.length ? String(active.length) : '';
  clearTimeout(listTimer);
  if(active.some(p => p.stage !== 'преглед')) listTimer = setTimeout(loadPlans, 3000);
  if(!$('[data-view="stilove"]').hidden) showStyles();
}

document.addEventListener('click', async event => {
  const cancel = event.target.closest('[data-cancel]');
  if(cancel){
    event.preventDefault();
    if(!confirm(t('Да спра ли генерирането? Може да го пуснете наново по-късно.'))) return;
    cancel.disabled = true;
    try{ await act(cancel.dataset.cancel, 'cancel'); }catch(error){ alert(error.message); }
    loadPlans();
    if(shownPlan === cancel.dataset.cancel) openPlan(shownPlan);
    return;
  }
  const again = event.target.closest('[data-retry]');
  if(again){
    again.disabled = true;
    try{
      await act(again.dataset.retry, 'retry');
      if(location.hash !== '#plan/' + again.dataset.retry) location.hash = '#plan/' + again.dataset.retry;
      else openPlan(again.dataset.retry);
      loadPlans();
    }catch(error){ alert(error.message); again.disabled = false; }
    return;
  }
  const del = event.target.closest('[data-delete]');
  if(del && confirm(t('Да изтрия ли този план заедно с 3D модела му? Това не може да се върне.'))){
    try{
      await act(del.dataset.delete, 'delete');
      if(shownPlan === del.dataset.delete) location.hash = '#planove';
      loadPlans();
    }catch(error){ alert(error.message); }
  }
});

/* =================== нов план: три екрана =================== */
let file = null, imageSize = null, currentStep = 1;
const wizard = $('#wizard');

function step(n){
  currentStep = n;
  $$('.wiz-screen').forEach(s => { s.hidden = Number(s.dataset.step) !== n; });
  $$('[data-step-dot]').forEach(li => {
    const k = Number(li.dataset.stepDot);
    li.className = k < n ? 'done' : k === n ? 'now' : '';
  });
  $('#wiz-back').style.visibility = n === 1 ? 'hidden' : '';
  $('#wiz-pos').textContent = t('Стъпка {n} от 4', {n});
  $('#wiz-next').hidden = n === 4;
  $('#start').hidden = n !== 4;
  $('#wiz-next').disabled = n === 1 && !file;
  if(n === 2) syncNext();
  if(n === 4) review();
}
function fail(box, message){ const el = $(box); el.textContent = message; el.hidden = false; }
function setCheck(name, ok, note){
  const li = $(`[data-check="${name}"]`);
  li.className = ok === true ? 'ok' : ok === false ? 'bad' : ok === 'info' ? 'info' : '';
  if(note) li.querySelector('small').textContent = note;
}
/* Видими ли са стените: контрастът между хартията и мастилото (същият праг
   като на сървъра, core/wall_trace.py) и колко от картинката е тъмно —
   празна или почти черна снимка не става. Мери се на умалено копие. */
function checkWalls(img){
  const k = Math.min(1, 600 / Math.max(img.naturalWidth, img.naturalHeight));
  const canvas = document.createElement('canvas');
  canvas.width = Math.max(1, Math.round(img.naturalWidth * k));
  canvas.height = Math.max(1, Math.round(img.naturalHeight * k));
  const ctx = canvas.getContext('2d', {willReadFrequently: true});
  ctx.fillStyle = '#fff'; ctx.fillRect(0, 0, canvas.width, canvas.height);   // прозрачното — като бяла хартия
  ctx.drawImage(img, 0, 0, canvas.width, canvas.height);
  const data = ctx.getImageData(0, 0, canvas.width, canvas.height).data;
  const grey = new Uint8Array(data.length / 4);
  for(let i = 0; i < grey.length; i++) grey[i] = (data[i * 4] * 299 + data[i * 4 + 1] * 587 + data[i * 4 + 2] * 114) / 1000;
  const sorted = Uint8Array.from(grey).sort();
  const paper = sorted[Math.floor(sorted.length * 0.9)], ink = sorted[Math.floor(sorted.length * 0.01)];
  const contrast = paper - ink, mid = (paper + ink) / 2;
  let darkCount = 0;
  for(const g of grey) if(g < mid) darkCount++;
  const dark = darkCount / grey.length;
  if(contrast < 80) setCheck('walls', false, t('нисък контраст — снимайте по-светло, без сянка, отгоре'));
  else if(dark > 0.45) setCheck('walls', false, t('картинката е твърде тъмна — стените не се отличават'));
  else if(dark < 0.005) setCheck('walls', false, t('почти празна — не се виждат линии'));
  else setCheck('walls', true, t('ясен контраст между линиите и фона'));
}

function resetFile(){
  file = null; imageSize = null;
  $('#file').value = ''; $('#preview').hidden = true; $('#drop').hidden = false;
  ['type', 'size', 'walls'].forEach(c => setCheck(c, null));
  step(1);
}
function choose(chosen){
  $('#file-error').hidden = true;
  if(!chosen) return;
  if(chosen.type === 'application/pdf' || /\.pdf$/i.test(chosen.name)){
    setCheck('type', false); return fail('#file-error', t('PDF не се приема направо — запишете страницата с плана като PNG или JPEG.'));
  }
  if(!TYPES.includes(chosen.type)){ setCheck('type', false); return fail('#file-error', t('Файлът трябва да е изображение: PNG, JPEG или WebP.')); }
  if(chosen.size > MAX_BYTES) return fail('#file-error', t('Файлът е над 15 MB — намалете снимката.'));
  file = chosen;
  setCheck('type', true);
  const url = URL.createObjectURL(chosen);
  const img = $('#preview-img');
  img.onload = () => {
    imageSize = [img.naturalWidth, img.naturalHeight];
    const long = Math.max(...imageSize);
    const weight = chosen.size < 1024 * 1024 ? `${Math.max(1, Math.round(chosen.size / 1024))} KB` : `${(chosen.size / 1024 / 1024).toFixed(1).replace('.', ',')} MB`;
    $('#preview-meta').textContent = `${imageSize[0]} × ${imageSize[1]} px · ${weight}`;
    setCheck('size', long >= 800, long >= 800 ? t('{ш} × {в} px — достатъчно', {ш: imageSize[0], в: imageSize[1]})
                                              : t('{ш} × {в} px — дребно, стените може да се разчетат по-зле', {ш: imageSize[0], в: imageSize[1]}));
    checkWalls(img);
  };
  img.src = url;
  $('#review-img').src = url;
  $('#preview-name').textContent = chosen.name;
  $('#preview').hidden = false;
  $('#drop').hidden = true;
  if(!$('#name').value) $('#name').value = chosen.name.replace(/\.[^.]+$/, '').replace(/[-_]+/g, ' ').slice(0, 80);
  step(1);
}
$('#file').addEventListener('change', event => choose(event.target.files[0]));
$('#change').addEventListener('click', () => { resetFile(); $('#file').click(); });
const drop = $('#drop');
['dragenter', 'dragover'].forEach(type => drop.addEventListener(type, event => { event.preventDefault(); drop.classList.add('over'); }));
['dragleave', 'drop'].forEach(type => drop.addEventListener(type, event => { event.preventDefault(); drop.classList.remove('over'); }));
drop.addEventListener('drop', event => choose(event.dataTransfer.files[0]));

// мащабът: от размерите на чертежа или от площта; площта и таванът са задължителни
const scaleMode = () => $('input[name="scale"]:checked').value;
function syncScale(){
  $('#units-field').hidden = scaleMode() === 'area';
}
$$('input[name="scale"]').forEach(r => r.addEventListener('change', syncScale));
syncScale();

const num = sel => { const v = $(sel).value.trim().replace(',', '.'); return v ? Number(v) : null; };
/* Какво още липсва на втората стъпка. Докато има нещо, „Напред" е сиво и не
   работи; под полетата пише какво да се попълни. */
function missingData(){
  const missing = [];                          // [поле, какво да се попълни]
  if(!$('#name').value.trim()) missing.push(['#name', t('име на обекта')]);
  const area = num('#area'), ceiling = num('#ceiling');
  if(area == null || Number.isNaN(area)) missing.push(['#area', t('обща площ')]);
  else if(!(area >= 5 && area <= 2000)) missing.push(['#area', t('площ между 5 и 2000 м²')]);
  if(ceiling == null || Number.isNaN(ceiling)) missing.push(['#ceiling', t('височина на тавана')]);
  else if(!(ceiling >= 2 && ceiling <= 6)) missing.push(['#ceiling', t('таван между 2 и 6 м')]);
  return missing;
}
const fillIn = missing => t('Попълнете: {полета}.', {полета: missing.map(m => m[1]).join(', ')});
function syncNext(){
  if(currentStep !== 2) return;
  const missing = missingData();
  $('#wiz-next').disabled = missing.length > 0;
  $('#data-missing').hidden = !missing.length;
  $('#data-missing').textContent = missing.length ? fillIn(missing) : '';
  ['#name', '#area', '#ceiling'].forEach(sel => {
    const empty = !$(sel).value.trim();
    $(sel).classList.toggle('wiz-bad', !empty && missing.some(m => m[0] === sel));
  });
}
['#name', '#area', '#ceiling'].forEach(sel => $(sel).addEventListener('input', syncNext));
/* бюджетът: сумата в евро или null — без ограничение */
function budget(){
  const v = wizard.querySelector('[name="budget"]:checked')?.value || '';
  if(!v) return null;
  return v === 'own' ? num('#budget-own') : Number(v);
}
function syncBudget(){
  const own = wizard.querySelector('[name="budget"]:checked')?.value === 'own';
  $('#budget-own-field').hidden = !own;
  $('#budget-error').hidden = true;
}
function validBudget(){
  const own = wizard.querySelector('[name="budget"]:checked')?.value === 'own';
  const v = budget();
  if(own && !(v >= 100 && v <= 1000000)){
    fail('#budget-error', t('Въведете сума между 100 и 1 000 000 €.'));
    $('#budget-own').focus();
    return false;
  }
  return true;
}
wizard.querySelectorAll('[name="budget"]').forEach(r => r.addEventListener('change', () => {
  syncBudget();
  if(r.value === 'own' && r.checked) $('#budget-own').focus();
}));
function validData(){
  $('#data-error').hidden = true;
  const missing = missingData();
  if(missing.length) return fail('#data-error', fillIn(missing)), false;
  return true;
}
function review(){
  const area = num('#area'), ceiling = num('#ceiling');
  const rows = [
    [t('Обект'), $('#name').value.trim()],
    [t('Файл'), `${file?.name || ''}${imageSize ? ` · ${imageSize[0]} × ${imageSize[1]} px` : ''}`],
    [t('Мащаб'), scaleMode() === 'area' ? t('от площта — {площ} м²', {площ: number(area || 0, 1)})
                                        : $('#units').value ? t('от размерите на чертежа (в {единици})', {единици: $('#units').selectedOptions[0].text})
                                                            : t('от размерите на чертежа')],
    [t('Обща площ'), scaleMode() === 'dims' ? t('{площ} м² — за проверка на мащаба', {площ: number(area, 1)}) : null],
    [t('Таван'), t('{височина} м', {височина: number(ceiling, 2)})],
    [t('Стил'), paid ? t('и трите — Модерен, Скандинавски, Класически') : STYLE_WORD_BG[chosenStyle()]],
    [t('Бюджет'), budget() ? `${number(budget(), 0)} €` : t('без ограничение')],
    [t('Бележка'), $('#hint').value.trim() || null],
  ].filter(([, v]) => v);
  $('#review-list').innerHTML = rows.map(([k, v]) => `<div><dt>${text(k)}</dt><dd>${text(v)}</dd></div>`).join('');
}
$('#wiz-next').addEventListener('click', () => {
  if(currentStep === 1 && !file) return fail('#file-error', t('Изберете чертеж.'));
  if(currentStep === 2 && !validData()) return;
  if(currentStep === 3 && !validBudget()) return;
  step(currentStep + 1);
});
$('#wiz-back').addEventListener('click', () => step(Math.max(1, currentStep - 1)));
wizard.addEventListener('keydown', event => {      // Enter в поле — напред, не изпращане
  if(event.key === 'Enter' && event.target.tagName === 'INPUT' && currentStep < 4){ event.preventDefault(); $('#wiz-next').click(); }
});

wizard.addEventListener('submit', async event => {
  event.preventDefault();
  $('#form-error').hidden = true;
  if(!file){ step(1); return; }
  if(!validData()){ step(2); return; }
  if(!validBudget()){ step(3); return; }
  if(!$('#consent').checked) return fail('#form-error', t('Потвърдете, че имате право да ползвате чертежа.'));
  const params = new URLSearchParams({name: $('#name').value.trim()});
  const area = num('#area'), ceiling = num('#ceiling');
  if(area != null) params.set('area', String(area));
  if(ceiling != null) params.set('ceiling', String(Math.round(ceiling * 1000)));
  const hint = [$('#units').value && scaleMode() === 'dims' ? `размерите на чертежа са в ${$('#units').value}` : '',
                $('#hint').value.trim()].filter(Boolean).join('; ');
  if(hint) params.set('hint', hint);
  if(!paid) params.set('style', chosenStyle());
  if(budget()) params.set('budget', String(Math.round(budget())));
  $('#start').disabled = true;
  try{
    const job = await api('/api/plans?' + params, {method: 'POST', body: file, headers: {'Content-Type': file.type}});
    wizard.reset(); resetFile(); applyPrefs(); syncScale(); syncBudget();
    location.hash = '#plan/' + job.id;
    loadPlans();
  }catch(error){
    if(error.status === 401) return location.assign('/login?next=/upload');
    if(error.status === 402){                       // месечният лимит на плана — към плановете
      const box = $('#form-error');
      box.innerHTML = `${text(error.message.replace(/\s*(Вижте плановете|See the plans):.*$/, ''))} <a href="/pricing">${text(t('Вижте плановете'))}</a>`;
      box.hidden = false;
    }else fail('#form-error', error.message);
  }finally{
    $('#start').disabled = false;
  }
});

/* =================== един план =================== */
async function openPlan(id){
  clearTimeout(planTimer);
  if(!/^[0-9a-f]{12}$/.test(id)){ location.hash = '#planove'; return; }
  shownPlan = id;
  let job;
  try{ job = await api('/api/plans/' + id); }catch(error){
    $('#job-name').textContent = t('Няма такъв план');
    $('#failure').hidden = false; $('#failure').textContent = error.message;
    return;
  }
  await firstPlans;                // „мой ли е“ — от списъка с плановете
  if(shownPlan !== id) return;
  paintPlan(job);
  if(!job.done && job.stage !== 'преглед') planTimer = setTimeout(() => openPlan(id), 2000);
  else if(plans.some(p => p.id === id && !p.done)) loadPlans();
}

function paintPlan(job){
  $('#job-name').textContent = job.name;
  const [kind, word] = badge(job);
  const b = $('#job-badge'); b.className = 'dash-badge ' + kind; b.textContent = word;

  const actions = [];
  const mine = plans.some(p => p.id === job.id);           // чужд план по номер — само за гледане
  if(!mine){ $('#job-actions').innerHTML = job.result ? `<a class="dash-btn dash-btn-gold" href="#3d/${text(job.id)}">${t('Отвори в 3D')}</a>` : ''; }
  else if(job.stage === 'преглед') actions.push(`<a class="dash-btn dash-btn-gold" href="#proverka/${text(job.id)}">${t('Провери плана')}</a>`,
                                            `<button class="dash-btn dash-btn-danger" type="button" data-delete="${text(job.id)}">${t('Изтрий')}</button>`);
  else if(!job.done) actions.push(`<button class="dash-btn dash-btn-danger" type="button" data-cancel="${text(job.id)}">■ ${t('Спри генерирането')}</button>`);
  if(job.stage === 'грешка' || job.stage === 'спряно') actions.push(`<button class="dash-btn" type="button" data-retry="${text(job.id)}">↻ ${t('Пусни наново')}</button>`);
  if(job.result && job.stage === 'готово') actions.push(`<a class="dash-btn dash-btn-gold" href="#3d/${text(job.id)}">${t('Отвори в 3D')}</a>`);
  if(job.stage === 'готово' && job.result && 'reviewed' in job.result)
    actions.push(`<a class="dash-btn" href="#proverka/${text(job.id)}">${t('Виж разчетения план')}</a>`);
  if(job.done) actions.push(`<button class="dash-btn dash-btn-danger" type="button" data-delete="${text(job.id)}">${t('Изтрий')}</button>`);
  if(mine) $('#job-actions').innerHTML = actions.join('');

  $('#job-time').textContent = job.done ? new Date(job.created * 1000).toLocaleString(locale, DATE)
                                        : t('от {време}', {време: since(Date.now() / 1000 - job.created)});
  $('#job-note').hidden = !job.note;
  $('#job-note').textContent = job.note || '';

  const stopped = job.stage === 'грешка' || job.stage === 'спряно';
  const reached = reachedOf(job);
  $$('#timeline li').forEach((li, index) => {
    li.className = '';
    if(stopped && index === reached) li.className = job.stage === 'спряно' ? 'off' : 'fail';
    else if(index < reached || job.stage === 'готово') li.className = 'done';
    else if(index === reached) li.className = 'now';
  });
  const bar = $('#job-bar');
  bar.parentElement.classList.toggle('bad', job.stage === 'грешка');
  bar.parentElement.classList.toggle('off', job.stage === 'спряно');
  bar.style.setProperty('--p', percent(job) + '%');

  const failure = $('#failure');
  failure.hidden = !stopped;
  failure.classList.toggle('dash-alert-calm', job.stage === 'спряно');
  if(job.stage === 'грешка') failure.innerHTML = `<p><b>${text(t('Генерирането не стана.'))}</b></p><p>${text(job.error)}</p>` + (job.advice ? `<p>${text(job.advice)}</p>` : '');
  if(job.stage === 'спряно') failure.innerHTML = `<p><b>${text(t('Спряхте генерирането.'))}</b></p><p>${text(t('Чертежът е запазен — „Пусни наново“ го генерира отначало.'))}</p>`;

  $('#review-call').hidden = !(mine && job.stage === 'преглед');
  $('#reports').hidden = !(mine && job.stage === 'готово');
  if(mine && job.stage === 'готово') loadReports(job.id);
  $('#review-go').href = '#proverka/' + job.id;
  $('#job-img').src = job.image || '';
  const facts = [
    [t('Качен'), new Date(job.created * 1000).toLocaleString(locale, DATE)],
    [t('Площ (въведена)'), job.input?.area_m2 ? `${number(job.input.area_m2, 1)} ${t('м²')}` : null],
    [t('Таван'), job.input?.ceiling_mm ? t('{височина} м', {височина: number(job.input.ceiling_mm / 1000, 2)}) : null],
    [t('Бюджет'), job.input?.budget_eur ? `${number(job.input.budget_eur, 0)} €` : null],
    [t('Бележка'), job.input?.hint || null],
  ].filter(([, v]) => v);
  $('#job-facts').innerHTML = facts.map(([k, v]) => `<div><dt>${text(k)}</dt><dd>${text(v)}</dd></div>`).join('');

  const result = $('#result');
  result.hidden = job.stage !== 'готово' || !job.result;
  if(!result.hidden){
    const r = job.result;
    const warnings = (r.warnings || []).map(w => `<li>${text(w)}</li>`).join('');
    result.innerHTML = `<div class="dash-result">
      <div class="dash-result-sum">
        <div><span>Площ</span><b>${number(r.area_m2, 1)} м²</b></div>
        <div><span>Помещения</span><b>${r.rooms.length}</b></div>
        <div><span>Стени · отвори</span><b>${r.walls} · ${r.openings}</b></div>
      </div>
      <div class="dash-styles">${(r.styles || []).map(s => `
        <a class="dash-style" href="#3d/${text(job.id)}/${encodeURIComponent(s.id)}">
          <span>${text(STYLE_WORD[s.id] || s.id)}${s.items ? ` <small class="dash-muted">· ${text(t('{брой} предмета', {брой: s.items}))}</small>` : ''}</span><b>${euro(s.total_eur)}</b></a>`).join('')}
      </div>
      <table class="dash-rooms"><caption class="sr-only">${text(t('Помещенията'))}</caption>${r.rooms.map(room =>
        `<tr><td>${text(t(room.name))}</td><td>${number(room.area_m2, 2)} ${t('м²')}</td></tr>`).join('')}</table>
      ${warnings ? `<details><summary>${text(t('Бележки от разчитането ({брой})', {брой: r.warnings.length}))}</summary><ul>${warnings}</ul></details>` : ''}
    </div>`;
  }
}

/* =================== докладите за клиента (core/report.py) =================== */
async function loadReports(id){
  $('#reports-new').href = '#3d/' + id;
  let list = [];
  try{ ({reports: list} = await api(`/api/my/plans/${id}/reports`)); }catch{ /* без списък — само бутонът */ }
  if(shownPlan !== id) return;
  $('#reports-list').innerHTML = list.map(r => {
    const url = `${location.origin}/r/${r.token}`;
    const when = new Date(r.created * 1000).toLocaleString(locale, DATE);
    return `<li><a href="${text(url)}" target="_blank" rel="noopener"><b>${text(r.title || t('Доклад'))}</b>
        <small>${text(when)} · ${text(STYLE_WORD[r.style] || r.style)} · ${euro(r.total_eur)}</small></a>
      <span class="dash-actions">
        <button class="dash-btn dash-btn-sm" type="button" data-copy-report="${text(url)}">${t('Копирай линка')}</button>
        <button class="dash-btn dash-btn-sm dash-btn-danger" type="button" data-delete-report="${text(r.token)}" data-plan="${text(id)}">${t('Изтрий')}</button>
      </span></li>`;
  }).join('') || `<li class="dash-muted">${text(t('Още няма доклади.'))}</li>`;
}
document.addEventListener('click', async event => {
  const copy = event.target.closest('[data-copy-report]');
  if(copy){
    try{ await navigator.clipboard.writeText(copy.dataset.copyReport); copy.textContent = t('Линкът е копиран'); }
    catch{ prompt(t('Копирайте линка:'), copy.dataset.copyReport); }
    return;
  }
  const del = event.target.closest('[data-delete-report]');
  if(del && confirm(t('Да изтрия ли доклада? Линкът към него спира да работи.'))){
    try{
      await api(`/api/my/plans/${del.dataset.plan}/reports/${del.dataset.deleteReport}/delete`, {method: 'POST', headers: json, body: '{}'});
      loadReports(del.dataset.plan);
    }catch(error){ alert(error.message); }
  }
});

/* =================== 3D огледът — вътре в таблото =================== */
function open3d(raw){
  // от каталога идва и ?add=<продукт>&room=<стая> — предава се на огледа
  const [id, rawQuery = ''] = String(raw).split('?');
  const extra = new URLSearchParams(location.hash.split('?')[1] || rawQuery);
  if(!/^[0-9a-f]{12}$/.test(id)){ location.hash = '#planove'; return; }
  if(isPhone()){                    // огледът е тежък и е за компютър — на телефон остава планът
    desktopNotice({url: `${location.origin}/upload#3d/${id}`});
    history.replaceState(null, '', '#plan/' + id);
    route();
    return;
  }
  const plan = plans.find(p => p.id === id);
  // без стил в адреса — предпочитаният от настройките, ако планът го има
  const liked = me?.prefs?.style;
  const style = decodeURIComponent(location.hash.slice(1).split('?')[0]).split('/')[2] ||
                ((plan?.result?.styles || []).some(s => s.id === liked) ? liked : '');
  const query = new URLSearchParams(style ? {style} : {});
  // ?ai=1 — огледът отваря AI Render веднага (от „Опитай AI Render“ на началната)
  ['add', 'room', 'ai'].forEach(k => { if(extra.get(k)) query.set(k, extra.get(k)); });
  const want = `/plans/${id}/viewer.html` + (query.toString() ? '?' + query : '');
  // веднъж — презареждане не добавя втори път и не отваря AI Render наново
  if(extra.get('add') || extra.get('ai')) history.replaceState(null, '', location.hash.split('?')[0]);
  // огледът вече е отворен с добавения продукт — второто извикване (след плановете) не го презарежда
  if(!extra.get('add') && $('#v3d').src.includes(`/plans/${id}/viewer.html`) && $('#v3d').src.includes('add=')){
    $('#v3d-name').textContent = plan ? plan.name : '';
    return;
  }
  const frame = $('#v3d');
  if(!frame.src.endsWith(want)) frame.src = want;
  $('#v3d-name').textContent = plan ? plan.name : '';
}
$('#v3d-full').addEventListener('click', () => $('.dash-3d-frame').requestFullscreen?.());

/* =================== каталогът =================== */
let catalogue = null, shown = 0;
const PAGE = 24;
async function showCatalogue(style){
  if(!catalogue){
    try{ catalogue = await api('/api/catalogue'); }catch{ $('#cat-count').textContent = t('Каталогът не се зареди.'); return; }
    const kinds = [...new Set(catalogue.products.map(p => p.category))]
      .map(k => [k, catalogue.categories[k] || k]).sort((a, b) => a[1].localeCompare(b[1], 'bg'));
    $('#cat-kind').insertAdjacentHTML('beforeend', kinds.map(([k, n]) => `<option value="${text(k)}">${text(n)}</option>`).join(''));
    const shops = [...new Set(catalogue.products.map(p => p.shop))].sort();
    $('#cat-shop').insertAdjacentHTML('beforeend', shops.map(s => `<option>${text(s)}</option>`).join(''));
    $('#cat-style').insertAdjacentHTML('beforeend', Object.entries(STYLE_WORD).map(([k, n]) => `<option value="${k}">${n}</option>`).join(''));
  }
  if(STYLE_WORD[style]) $('#cat-style').value = style;
  filterCatalogue();
}
function matches(){
  // „лампа" намира и „лампион": дума от 5+ букви се търси и без последната
  const words = $('#cat-q').value.trim().toLowerCase().split(/\s+/).filter(Boolean);
  const has = (hay, w) => hay.includes(w) || (w.length >= 5 && hay.includes(w.slice(0, -1)));
  const kind = $('#cat-kind').value, shop = $('#cat-shop').value, style = $('#cat-style').value;
  return catalogue.products.filter(p =>
    (!kind || p.category === kind) && (!shop || p.shop === shop) && (!style || (p.styles || []).includes(style)) &&
    words.every(w => has(`${p.name} ${p.shop} ${p.category_name}`.toLowerCase(), w)));
}
function card(p){
  const size = p.size_mm ? p.size_mm.map(v => Math.round(v / 10)).join(' × ') + ' ' + t('см') : '';
  return `<article class="dash-product">
    <div class="dash-product-img">${p.image ? `<img src="${text(photo(p.image))}" alt="" loading="lazy">` : ''}</div>
    <div class="dash-product-body">
      <small>${text(p.category_name || '')}</small>
      <b title="${text(p.name)}">${text(p.name)}</b>
      <span class="dash-muted">${text(p.shop)}${size ? ' · ' + size : ''}</span>
      <div class="dash-product-foot"><em>${p.price != null ? euro(p.price, p.price % 1 ? 2 : 0) : '—'}</em>
        ${p.url ? `<a href="${text(p.url)}" target="_blank" rel="noopener noreferrer">${t('В магазина ↗')}</a>` : ''}</div>
    </div></article>`;
}
function filterCatalogue(){
  if(!catalogue) return;
  const list = matches();
  shown = Math.min(PAGE, list.length);
  $('#cat-grid').innerHTML = list.slice(0, shown).map(card).join('');
  $('#cat-count').textContent = t('{брой} от {общо} продукта', {брой: list.length, общо: catalogue.products.length});
  $('#cat-empty').hidden = list.length > 0;
  $('#cat-more').hidden = shown >= list.length;
}
$('#cat-more').addEventListener('click', () => {
  const list = matches();
  $('#cat-grid').insertAdjacentHTML('beforeend', list.slice(shown, shown + PAGE).map(card).join(''));
  shown = Math.min(shown + PAGE, list.length);
  $('#cat-more').hidden = shown >= list.length;
});
let typing;
$('#cat-q').addEventListener('input', () => { clearTimeout(typing); typing = setTimeout(filterCatalogue, 150); });
['#cat-kind', '#cat-shop', '#cat-style'].forEach(sel => $(sel).addEventListener('change', filterCatalogue));

/* =================== стиловете =================== */
async function showStyles(){
  await siteReady;
  if(!catalogue){ try{ catalogue = await api('/api/catalogue'); }catch{ /* без броя */ } }
  const ready = plans.find(p => p.stage === 'готово');
  const styles = site?.styles?.length ? site.styles : Object.entries(STYLE_WORD).map(([id, name]) => ({id, name}));
  $('#styles-grid').innerHTML = styles.map(s => {
    const count = catalogue ? catalogue.products.filter(p => (p.styles || []).includes(s.id)).length : null;
    const mine = ready?.result?.styles?.find(x => x.id === s.id);
    const picture = site?.renders?.includes('style-' + s.id) ? `/assets/renders/style-${s.id}.webp` : '';
    return `<article class="dash-style-card">
      <div class="dash-style-img">${picture ? `<img src="${picture}" alt="" loading="lazy">` : ''}</div>
      <div class="dash-style-body">
        <h2>${text(s.name)}</h2>
        <p class="dash-muted">${count != null ? text(t('{брой} продукта в каталога за този стил', {брой: count})) : ''}</p>
        ${mine ? `<p class="dash-style-mine">${text(t('„{план}“ в този стил:', {план: ready.name}))} <b>${euro(mine.total_eur)}</b></p>` : ''}
        <div class="dash-style-actions">
          <a class="dash-btn dash-btn-sm" href="#katalog/${s.id}">${t('Продуктите')}</a>
          ${mine ? `<a class="dash-btn dash-btn-sm dash-btn-goldline" href="#3d/${ready.id}/${s.id}">${t('Моят план в 3D')}</a>` : ''}
        </div>
      </div></article>`;
  }).join('');
}

/* =================== настройките =================== */
const TABS = ['profil', 'plan', 'predpochitaniya', 'sigurnost', 'akaunt'];
function showSettings(tab){
  const now = TABS.includes(tab) ? tab : 'profil';
  $$('.set-tabs a').forEach(link => {
    const on = link.dataset.tab === now;
    link.classList.toggle('on', on);
    if(on) link.setAttribute('aria-current', 'page'); else link.removeAttribute('aria-current');
  });
  $$('.set-pane').forEach(pane => { pane.hidden = pane.dataset.pane !== now; });
  if(now === 'plan') loadUsage();
  if(now !== 'akaunt') closeDelete();
  if(now !== 'sigurnost'){ closePassword(); closeTwoFactor(); }
}
const timers = {};
function say(where, message, bad = false){
  const box = $(where);
  box.textContent = message;
  box.classList.toggle('bad', bad);
  clearTimeout(timers[where]);
  if(!bad) timers[where] = setTimeout(() => { box.textContent = ''; }, 3500);
}

// --- профил: името
$('#set-name').addEventListener('input', () => {
  const value = $('#set-name').value.trim();
  $('#name-save').disabled = !value || value === me?.name;
});
$('#name-form').addEventListener('submit', async event => {
  event.preventDefault();
  $('#name-save').disabled = true;
  try{
    const {user} = await post('/api/auth/profile', {name: $('#set-name').value});
    $('#set-name').blur();
    showUser(user);
    say('#profile-status', t('Името е запазено.'));
  }catch(error){ say('#profile-status', error.message, true); $('#name-save').disabled = false; }
});

// --- профил: снимката — смалява се още в браузъра (до 512 px), сървърът я изрязва на 256
async function shrink(picked){
  const bitmap = await createImageBitmap(picked);
  const side = Math.min(bitmap.width, bitmap.height), size = Math.min(512, side);
  const canvas = document.createElement('canvas');
  canvas.width = canvas.height = size;
  canvas.getContext('2d').drawImage(bitmap, (bitmap.width - side) / 2, (bitmap.height - side) / 2, side, side, 0, 0, size, size);
  bitmap.close?.();
  return canvas.toDataURL('image/webp', 0.9);
}
$('#avatar-file').addEventListener('change', async event => {
  const picked = event.target.files[0];
  event.target.value = '';
  if(!picked) return;
  if(!TYPES.includes(picked.type)) return say('#profile-status', t('Снимката трябва да е PNG, JPEG или WebP.'), true);
  if(picked.size > 4 * 1024 * 1024) return say('#profile-status', t('Снимката трябва да е до 4 MB.'), true);
  say('#profile-status', t('Качва се…'));
  try{
    let image;
    try{ image = await shrink(picked); }catch{ throw new Error(t('Файлът не се отвори като снимка.')); }
    const {user} = await post('/api/auth/avatar', {image});
    showUser(user);
    say('#profile-status', t('Снимката е сменена.'));
  }catch(error){ say('#profile-status', error.message, true); }
});
$('#avatar-remove').addEventListener('click', async () => {
  try{ const {user} = await post('/api/auth/avatar', {remove: true}); showUser(user); say('#profile-status', t('Снимката е махната.')); }
  catch(error){ say('#profile-status', error.message, true); }
});

// --- план и използване
let pricing = null;
async function loadUsage(){
  let u;
  try{ [u, pricing] = await Promise.all([api('/api/auth/usage'), pricing || api('/api/pricing')]); }
  catch(error){ $('#set-usage-note').textContent = error.message; return; }
  const plan = pricing.plans.find(p => p.id === u.plan) || {};
  const names = Object.fromEntries(pricing.plans.map(p => [p.id, p.name]));
  $('#set-plan-name').textContent = u.plan_name;
  $('#set-plan-blurb').textContent = plan.blurb || '';
  $('#set-plan-features').innerHTML = (plan.features || []).map(f => `<li>${text(f)}</li>`).join('');
  $('#set-plan-change').textContent = u.plan === 'free' ? t('Надгради плана') : t('Смени плана');
  $('#set-plan-change').href = u.plan === 'max' ? '/pricing' : `/checkout?plan=${u.plan === 'pro' ? 'max' : 'pro'}`;
  $('#set-usage-count').textContent = t('{използвани} от {лимит}', {използвани: u.used, лимит: u.limit});
  $('#set-usage-bar').style.setProperty('--p', Math.min(100, u.used / u.limit * 100) + '%');
  $('#set-usage-bar').parentElement.classList.toggle('full', u.used >= u.limit);
  const day = секунди => new Date(секунди * 1000).toLocaleDateString(locale, {day: 'numeric', month: 'long'});
  const notes = [u.used >= u.limit ? t('Лимитът за месеца е изчерпан') : t('Остават {брой}', {брой: u.limit - u.used}),
                 t('броячът се нулира на {дата}', {дата: day(u.resets)})];
  if(u.until) notes.push(t('планът „{план}“ е с промо код и важи до {дата}', {план: u.plan_name, дата: day(u.until)}));
  const sub = u.subscription;
  if(sub && sub.period_end && !u.until) notes.push(t('абонаментът се подновява на {дата}', {дата: new Date(sub.period_end).toLocaleDateString(locale, {day: 'numeric', month: 'long'})}));
  $('#set-usage-note').textContent = notes.join(' · ') + '.';
  $('#set-history-empty').hidden = u.history.length > 0;
  $('#set-history').hidden = !u.history.length;
  $('#set-history tbody').innerHTML = u.history.map(h => `<tr><td>${new Date(h.at * 1000).toLocaleString(locale, DATE)}</td>
    <td>${text(names[h.plan] || h.plan || '—')}</td></tr>`).join('');
  // фотореалистичните изгледи (AI рендер) — отделен месечен брой
  const ai = u.ai_renders || {limit: 0, used: 0, history: []};
  $('#set-ai-count').textContent = ai.limit ? t('{използвани} от {лимит}', {използвани: ai.used, лимит: ai.limit}) : t('не е включено');
  $('#set-ai-bar').style.setProperty('--p', ai.limit ? Math.min(100, ai.used / ai.limit * 100) + '%' : '0%');
  $('#set-ai-bar').parentElement.classList.toggle('full', ai.limit > 0 && ai.used >= ai.limit);
  $('#set-ai-note').textContent = ai.limit
    ? [ai.used >= ai.limit ? t('Лимитът за месеца е изчерпан') : t('Остават {брой}', {брой: ai.limit - ai.used}),
       t('броячът се нулира на {дата}', {дата: day(ai.resets)})].join(' · ') + '.'
    : t('Фотореалистичният AI изглед е в плановете Про (20 на месец) и Макс (60 на месец).');
  $('#set-ai-history-box').hidden = !ai.history.length;
  $('#set-ai-history tbody').innerHTML = ai.history.map(h => `<tr><td>${new Date(h.at * 1000).toLocaleString(locale, DATE)}</td>
    <td>${text(h.plan || '—')}</td></tr>`).join('');
  showUser({plan: u.plan, plan_name: u.plan_name, used: u.used, limit: u.limit});
}

// --- предпочитанията — запазват се веднага
async function savePrefs(change){
  try{
    const {user} = await post('/api/auth/profile', {prefs: change});
    showUser(user);
    applyPrefs();
    say('#pref-status', t('Запазено.'));
  }catch(error){ say('#pref-status', error.message, true); }
}
$$('input[name="pref-style"]').forEach(radio => radio.addEventListener('change', () => savePrefs({style: radio.value})));
$('#pref-units').addEventListener('change', () => savePrefs({units: $('#pref-units').value}));

// --- езикът: в менюто на профила (другият език) и в предпочитанията
$('#lang-switch span').textContent = lang === 'en' ? 'Български' : 'English';
$('#lang-switch').lang = lang === 'en' ? 'bg' : 'en';
$('#lang-switch').addEventListener('click', () => setLang(lang === 'en' ? 'bg' : 'en'));
$('#pref-lang').value = lang;
$('#pref-lang').addEventListener('change', event => setLang(event.target.value));

// --- сигурност: паролата и двуфакторната защита (core/email_codes.py)
const digitsOnly = input => { const d = input.value.replace(/\D/g, '').slice(0, 6); if(input.value !== d) input.value = d; return d; };
function syncSecurity(){
  if(!me) return;
  const hasPassword = (me.providers || []).includes('password');
  $('#pw-note').textContent = hasPassword ? t('Влизате с имейл и парола.')
    : t('Профилът е създаден с Google — задайте парола, за да влизате и с имейл и парола.');
  $('#pw-open').textContent = hasPassword ? t('Смени паролата') : t('Задай парола');
  $('#pw-current-field').hidden = !hasPassword;
  $('#tfa-badge').hidden = !me.two_factor;
  $('#tfa-note').textContent = me.two_factor ? t('При всеки вход — и с парола, и с Google — идва код на имейла ви.')
    : t('Освен паролата, при всеки вход се иска и код, пратен на имейла ви.');
  $('#tfa-toggle').textContent = me.two_factor ? t('Изключи') : t('Включи');
}
function closePassword(){
  $('#pw-form').hidden = true;
  $('#pw-open').hidden = false;
  $('#pw-current').value = $('#pw-new').value = '';
  $('#pw-error').hidden = true;
}
$('#pw-open').addEventListener('click', () => {
  $('#pw-form').hidden = false;
  $('#pw-open').hidden = true;
  ($('#pw-current-field').hidden ? $('#pw-new') : $('#pw-current')).focus();
});
$('#pw-cancel').addEventListener('click', closePassword);
$('#pw-form').addEventListener('submit', async event => {
  event.preventDefault();
  $('#pw-error').hidden = true;
  if($('#pw-new').value.length < 8) return fail('#pw-error', t('Паролата трябва да е поне 8 знака.'));
  const hadPassword = (me.providers || []).includes('password');
  $('#pw-save').disabled = true;
  try{
    const {user} = await post('/api/auth/password', {password: $('#pw-new').value, current: $('#pw-current').value || null});
    showUser(user);
    closePassword();
    say('#sec-status', hadPassword ? t('Паролата е сменена. Другите устройства излязоха от профила.')
                                   : t('Паролата е зададена — вече влизате и с имейл и парола.'));
  }catch(error){ fail('#pw-error', error.message); }
  finally{ $('#pw-save').disabled = false; }
});

let tfaTicket = '';
function closeTwoFactor(){
  $('#tfa-form').hidden = true;
  $('#tfa-toggle').hidden = false;
  $('#tfa-error').hidden = true;
  $('#tfa-code').value = '';
  tfaTicket = '';
}
$('#tfa-toggle').addEventListener('click', async () => {
  $('#tfa-toggle').disabled = true;
  try{
    const {verify} = await post('/api/auth/2fa', {enable: !me.two_factor});
    tfaTicket = verify.ticket;
    $('#tfa-lead').textContent = me.two_factor
      ? t('За да изключите защитата, въведете кода, който пратихме на {имейл}.', {имейл: me.email})
      : t('За да включите защитата, въведете кода, който пратихме на {имейл}.', {имейл: me.email});
    $('#tfa-form').hidden = false;
    $('#tfa-toggle').hidden = true;
    $('#tfa-code').focus();
  }catch(error){ say('#sec-status', error.message, true); }
  finally{ $('#tfa-toggle').disabled = false; }
});
$('#tfa-cancel').addEventListener('click', closeTwoFactor);
$('#tfa-code').addEventListener('input', () => { if(digitsOnly($('#tfa-code')).length === 6) $('#tfa-form').requestSubmit(); });
$('#tfa-resend').addEventListener('click', async () => {
  $('#tfa-error').hidden = true;
  try{ await post('/api/auth/resend', {ticket: tfaTicket}); say('#sec-status', t('Пратихме нов код.')); }
  catch(error){ fail('#tfa-error', error.message); }
});
$('#tfa-form').addEventListener('submit', async event => {
  event.preventDefault();
  $('#tfa-error').hidden = true;
  const code = digitsOnly($('#tfa-code'));
  if(code.length !== 6) return fail('#tfa-error', t('Въведете 6-цифрения код от писмото.'));
  $('#tfa-go').disabled = true;
  try{
    const {user} = await post('/api/auth/verify', {ticket: tfaTicket, code});
    showUser(user);
    closeTwoFactor();
    say('#sec-status', me.two_factor ? t('Двуфакторната защита е включена.') : t('Двуфакторната защита е изключена.'));
  }catch(error){ fail('#tfa-error', error.message); $('#tfa-code').select(); }
  finally{ $('#tfa-go').disabled = false; }
});

// --- акаунт
$('#logout-all').addEventListener('click', async () => {
  if(!confirm(t('Да изляза ли от всички устройства, включително това?'))) return;
  try{ await post('/api/auth/logout-all', {}); location.assign('/'); }catch(error){ alert(error.message); }
});
function closeDelete(){
  $('#delete-form').hidden = true;
  $('#delete-open').hidden = false;
  $('#delete-confirm').value = '';
  $('#delete-go').disabled = true;
  $('#delete-error').hidden = true;
}
$('#delete-open').addEventListener('click', () => {
  $('#delete-form').hidden = false;
  $('#delete-open').hidden = true;
  $('#delete-confirm').focus();
});
$('#delete-cancel').addEventListener('click', closeDelete);
$('#delete-confirm').addEventListener('input', () => {
  $('#delete-go').disabled = $('#delete-confirm').value.trim().toLowerCase() !== (me?.email || '').toLowerCase();
});
$('#delete-form').addEventListener('submit', async event => {
  event.preventDefault();
  $('#delete-go').disabled = true;
  try{ await post('/api/auth/delete', {confirm: $('#delete-confirm').value.trim()}); location.assign('/'); }
  catch(error){ fail('#delete-error', error.message); $('#delete-go').disabled = false; }
});

/* =================== абонаментът (Creem) =================== */
$$('[data-portal]').forEach(button => button.addEventListener('click', async () => {
  try{ const {url} = await api('/api/billing/portal', {method: 'POST', headers: json, body: '{}'}); location.assign(url); }
  catch(error){ alert(error.message); }
}));
// връщане от плащането: ?paid=pro&checkout_id=ch_… — плащането се проверява в
// самия Creem; ако още не е завършено, планът идва с известието до минута
const back = new URLSearchParams(location.search);
const paidNow = back.get('paid'), checkoutId = back.get('checkout_id');
if(paidNow){
  const note = $('#paid-note');
  note.hidden = false;
  note.textContent = t('Благодарим! Плащането е прието — планът се включва до минута.');
  history.replaceState(null, '', location.pathname + (location.hash || '#tablo'));
  if(checkoutId) api('/api/billing/confirm', {method: 'POST', headers: json, body: JSON.stringify({checkout_id: checkoutId})})
    .catch(() => { /* известието ще го включи */ });
  let опити = 0;
  const провери = async () => {
    try{
      const {user} = await api('/api/auth/me');
      if(user?.plan === paidNow){ note.textContent = t('Планът ви вече е „{план}“ — {брой} генерирания на месец и трите стила.', {план: user.plan_name, брой: user.limit});
        showUser(user); return; }
    }catch{ /* пак */ }
    if(++опити < 20) setTimeout(провери, 3000);
  };
  провери();
}

/* =================== начало =================== */
// стар адрес ?id=… → изгледът на плана
const asked = new URLSearchParams(location.search).get('id');
if(asked && /^[0-9a-f]{12}$/.test(asked)){
  const keep = location.hash.startsWith('#plan/') || location.hash.startsWith('#3d/');
  history.replaceState(null, '', location.pathname + (keep ? location.hash : '#plan/' + asked));
}
/* „Опитай AI Render“ от началната → /upload?ai=1 (през входа, ако трябва —
   заявката се пази в ?next=). AI Render работи в 3D огледа на готов план:
   отваря се последният готов план с него; без такъв — обяснение и нов план.
   Достъпът (план Про/Макс, брой за месеца) проверява самият AI Render. */
const wantAi = new URLSearchParams(location.search).get('ai') === '1';
if(wantAi) history.replaceState(null, '', location.pathname + (location.hash || '#tablo'));
function openAiRender(){
  const ready = plans.find(p => p.stage === 'готово' && p.result);
  if(ready){ location.hash = '#3d/' + ready.id + '?ai=1'; return; }
  if(location.hash !== '#tablo') location.hash = '#tablo';
  const note = $('#paid-note');
  note.hidden = false;
  note.innerHTML = `${text(t('AI Render работи върху готов 3D план. Качете чертеж — след няколко минути ще го разгледате в 3D и ще направите от него фотореалистично изображение.'))} <a href="#nov">${text(t('Нов план'))} →</a>`;
}
const firstPlans = loadPlans().then(() => {
  if(wantAi) return openAiRender();
  if(location.hash.startsWith('#3d/')) open3d(location.hash.split('/')[1]);
});
route();

/* =================== разходката из таблото (onboarding.js) =================== */
let guide = null;
function startGuide(){
  if(guide?.running) return;
  guide = dashboardGuide({me, plans, phone: isPhone(), save: change => post('/api/auth/profile', {prefs: change})
    .then(({user}) => { me = {...me, ...user}; })});
  setMenu(false);
  guide.start(0);
}
// към проверката на плана или 3D огледа разходката из таблото спира — там тя няма какво да покаже
addEventListener('hashchange', () => {
  if(guide?.running && /^#(proverka|3d)\//.test(location.hash)) guide.stop();
});
document.addEventListener('click', event => {
  if(!event.target.closest('[data-guide-start]')) return;
  event.preventDefault();
  if(location.hash.startsWith('#nastroiki')) location.hash = '#tablo';
  startGuide();
});
$('#guide-viewer-reset').addEventListener('click', async () => {
  try{ prefs.remove('dometria-guide-viewer'); }catch{ /* */ }
  await savePrefs({guide_viewer: ''});
  say('#pref-status', t('Разходката ще се покаже при следващото отваряне на 3D огледа.'));
});
// първото влизане: след профила и плановете; не върху 3D огледа и не върху проверка на план.
// Поканата за Discord (discord-invite.js) чака това решение — двата прозореца не идват заедно.
let decideGuide;
window.dometriaGuideDecision = new Promise(resolve => { decideGuide = resolve; });
Promise.all([refreshMe(), firstPlans]).then(() => {
  if(!me || guideSeen(me) || location.hash.startsWith('#3d/') || location.hash.startsWith('#proverka/')) return decideGuide(false);
  decideGuide(true);
  setTimeout(startGuide, 600);
}).catch(() => decideGuide(false));

/* Dometria Studio — вносът: продукт от онлайн магазин става ред в каталога с 3D модел
   в истинските размери. Данните — /api/* (core/studio_web.py → core/ingest/web.py).
   #/import — нов продукт по адрес · #/records — записите в работа · #/p/<id> — един запис:
   данни, модел, проверка, одобрение. Нищо не се измисля: каквото страницата не казва, остава празно. */
import { $, $$, esc, icon, pct, cm, cap, reduced, api, toast, busy, modal, setTop, getViewer, STYLE } from './ui.js';
import { loadCatalog } from './catalog.js';

/* ---------- думите ---------- */
const STATUS = {
  DISCOVERED: ['открит', 'dim'], EXTRACTED: ['прочетен', 'info'], GENERATING: ['строи се', 'work'],
  GENERATED: ['генериран', 'info'], VALIDATED: ['за одобрение', 'warn'], APPROVED: ['в каталога', 'ok'],
  FAILED: ['неуспех', 'bad'], REJECTED: ['отказан', 'dim'],
};
const METHOD = {
  procedural: 'по вида, без снимки', described_assembly: 'сглобка от части по снимките',
  described_parametric: 'корпус по описание', multi_view_parametric: 'премерен по снимките',
  multi_view: 'премерен по снимките', single_image: 'по една снимка', manual: 'ръчно', silhouette: 'по силуетите',
  tripo_multiview: 'Tripo от няколко изгледа',
  trellis_single: 'TRELLIS от една снимка',
  trellis_multi: 'TRELLIS от няколко изгледа',
};
const TRIPO = 'tripo_multiview';
const FAL = ['trellis_single', 'trellis_multi'];
const svc = (c) => (String(c?.generator || '').startsWith('trellis') ? 'TRELLIS' : 'Tripo');
// състоянието на кандидата с името на истинската услуга (TRELLIS или Tripo)
const candSt = (c) => { const x = CAND_STATUS[c.status] || [c.status, 'dim']; return [String(x[0]).replace('{s}', svc(c)), x[1]]; };
let trellisIn = null;
const CAND_STATUS = {
  uploading: ['качва снимките в {s}…', 'work'], creating: ['създава задачата в {s}…', 'work'],
  queued: ['на опашка в {s}…', 'work'], running: ['генерира…', 'work'], downloading: ['сваля модела…', 'work'],
  waiting_blender: ['чака Blender (опашка)…', 'work'], normalizing: ['Blender нормализира…', 'work'],
  ready: ['готов за сравнение', 'ok'], failed: ['неуспех', 'bad'], timeout: ['още не е готов в {s}', 'warn'],
  unknown: ['не е ясно дали е създадена', 'bad'],
};
const TKEYS = [['', '— не изпращай —'], ['front', 'отпред'], ['back', 'отзад'], ['left', 'лява страна'], ['right', 'дясна страна']];
const NO_SEND = { accessory: 'друг предмет', context: 'в стая', drawing: 'чертеж', detail: 'отблизо', three_quarter: 'под ъгъл',
  front_open: 'отворен', top: 'отгоре' };
let tripoAssign = {}, tripoSel = null, shownCand = null;
const VIEW = { front: 'отпред', front_open: 'отворен', three_quarter: '3/4', three_quarter_left: '3/4 отляво', top: 'отгоре', back: 'отзад', side: 'отстрани', detail: 'отблизо',
  accessory: 'друг предмет', context: 'в стая', drawing: 'чертеж', function: 'отворен' };
const PREVIEW = { front: 'Модел отпред', side: 'Модел отстрани', three_quarter: 'Модел 3/4', compare_front: 'Сравнение отпред', compare_34: 'Сравнение 3/4',
  compare_side: 'Сравнение отстрани', compare_back: 'Сравнение отзад' };
const MEASURED = ['front', 'side', 'back', 'three_quarter', 'top'];      // изрязаните изгледи — от тях се мери
const CHECK = { material_color: 'цвят и материал', proportions: 'пропорции', 'габарит, мм': 'габарит', 'силует отпред (IoU)': 'силует отпред',
  'съдия: същият продукт': 'същият продукт ли е (Gemini)', 'описанието пасва на размерите': 'описанието пасва на размерите' };
const SOURCE = { json_ld: 'данните на страницата', product_specifications: 'таблицата с характеристики', ordered_label: '„Размери (ШxДxВ)“',
  lettered_chain: 'текста (Ш×Д×В)', labelled_text: 'текста', product_name: 'името', chain_text: 'текста — редът е догадка',
  user: 'въведени ръчно', meta: 'метаданните', html: 'страницата', network: 'данните на страницата', browser: 'браузъра' };
const TYPE_SRC = { name: 'име', json_ld: 'магазина', breadcrumbs: 'раздела', gemini: 'Gemini', user: 'ръчно' };
const PARTS = { dimension: 'Размери', structure: 'Структура', geometry: 'Геометрия', material: 'Материали' };

let viewer = null;

/* ---------- състоянието ---------- */
let info = null, current = null, poll = null, genStart = 0, filter = 'open', dirty = false;

export const isDirty = () => dirty;
export const clearDirty = () => { dirty = false; };

export async function loadOverview() {
  info = await api('/api/overview');
  const open = info.history.filter((h) => !['APPROVED', 'REJECTED'].includes(h.status)).length;
  $('#n-records').textContent = open || '';
  renderList();
  return info;
}

/* ---------- записите ---------- */
const when = (iso) => new Date(iso).toLocaleString('bg-BG', { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' });
const CAND_SHORT = { uploading: 'качва', creating: 'праща', queued: 'на опашка', running: 'генерира', downloading: 'сваля',
  waiting_blender: 'чака Blender', normalizing: 'Blender', failed: 'неуспех', timeout: 'не е готов', unknown: 'неясно' };
const candActive = (h) => h.candidate && ['uploading', 'creating', 'queued', 'running', 'downloading', 'waiting_blender', 'normalizing'].includes(h.candidate.status);
const isFailed = (h) => h.status === 'FAILED' || (h.candidate?.status === 'failed' && h.status !== 'APPROVED');
function recRow(h) {
  const c = h.candidate;
  const st = candActive(h) ? [`TRELLIS: ${CAND_SHORT[c.status] || c.status}${c.status === 'running' && c.progress ? ` ${c.progress} %` : ''}`, 'work']
    : isFailed(h) ? ['неуспех', 'bad']
      : h.busy || h.status === 'GENERATING' ? ['строи се', 'work'] : (STATUS[h.status] || [h.status, 'dim']);
  const защо = isFailed(h) ? (h.error || c?.error || '') : '';
  return `<li class="rec"><a href="#/p/${esc(h.id)}">
      <span class="rec-img">${h.thumb ? `<img src="${esc(h.thumb)}" alt="" loading="lazy" referrerpolicy="no-referrer">` : icon('i-box')}</span>
      <span class="rec-text"><b>${esc(h.name || h.url)}</b><small>${esc(h.store || '')} · ${esc(when(h.date))}${h.replaces ? ' · нов модел за предмет от каталога' : ''}</small>
        ${защо ? `<em class="rec-why">${esc(защо.replace(/^пакетен внос: /, ''))}</em>` : ''}</span>
      <span class="tag ${st[1]}">${esc(st[0])}</span></a>
    <button class="btn icon" type="button" data-del="${esc(h.id)}" title="Изтрий записа" aria-label="Изтрий записа">${icon('i-trash')}</button></li>`;
}
function renderList() {
  const ul = $('#reclist');
  if (!ul || !info) return;
  const limit = +ul.dataset.limit || 0;
  let items = info.history.filter((h) => {
    if (limit) return true;
    if (filter === 'done') return h.status === 'APPROVED';
    if (filter === 'failed') return isFailed(h);
    if (filter === 'work') return candActive(h) || h.busy || h.status === 'GENERATING';
    if (filter === 'open') return !['APPROVED', 'REJECTED'].includes(h.status) && !isFailed(h);
    return true;
  });
  if (limit) items = items.slice(0, limit);
  ul.innerHTML = items.map(recRow).join('')
    || `<li class="empty"><b>${info.history.length ? 'Няма записи в този изглед' : 'Още няма внесени продукти'}</b><span>Постави адрес на продукт и той ще се появи тук.</span></li>`;
}
async function deleteRecord(id, name, after) {
  const ok = await modal({ title: 'Изтрий записа от вноса?', ok: 'Изтрий', cancel: 'Назад', danger: true,
    html: `<p><b>${esc(name || id)}</b> — записът, свалените снимки и пробните модели се изтриват от сървъра.</p>
      <p class="muted">Ако продуктът вече е одобрен, предметът му в каталога остава.</p>`,
    onOk: () => api(`/api/products/${id}/delete`, {}) });
  if (!ok) return;
  toast('Записът е изтрит');
  await loadOverview();
  after?.();
}
function bindList() {
  $('#reclist').addEventListener('click', (e) => {
    const b = e.target.closest('[data-del]');
    if (!b) return;
    const h = info.history.find((x) => x.id === b.dataset.del);
    deleteRecord(b.dataset.del, h?.name);
  });
}

export async function renderRecords() {
  current = null;
  setTop('В работа', '<a href="#/import">Внос</a>', null, `<a class="btn primary" href="#/import">${icon('i-plus')}<span>Нов продукт</span></a>`);
  const view = $('#view');
  view.className = 'view';
  view.innerHTML = `
    <div class="cmeta"><div class="toggle text" id="recfilter" role="group" aria-label="Кои записи">
        ${[['open', 'За работа'], ['work', 'Генерират се'], ['failed', 'Неуспешни'], ['done', 'Одобрени'], ['', 'Всички']].map(([v, t]) => `<button type="button" data-v="${v}" class="${filter === v ? 'on' : ''}"><span>${t}</span></button>`).join('')}</div></div>
    <section class="card batch" id="batch" hidden></section>
    <ul class="reclist" id="reclist"><li class="sk" style="height:72px"></li><li class="sk" style="height:72px"></li></ul>`;
  $('#recfilter').addEventListener('click', (e) => {
    const b = e.target.closest('button');
    if (!b) return;
    filter = b.dataset.v;
    $$('#recfilter button').forEach((x) => x.classList.toggle('on', x === b));
    renderList();
  });
  bindList();
  try { await loadOverview(); } catch (er) { toast(er.message, 'bad'); }
  drawBatch();
  clearInterval(batchTimer);
  batchTimer = setInterval(() => {                       // докато страницата е отворена — на 15 с
    if (!$('#batch')) { clearInterval(batchTimer); return; }
    if (document.hidden) return;
    drawBatch(); loadOverview().catch(() => {});
  }, 15000);
}

let batchTimer = null;
const ROOM_ORDER = ['хол', 'спалня', 'трапезария', 'кухня', 'баня', 'коридор', 'кабинет', 'детска', 'осветление'];
async function drawBatch() {
  const box = $('#batch');
  if (!box) return;
  let b;
  try { b = await api('/api/batch'); } catch { return; }
  if (!b.exists) { box.hidden = true; return; }
  const n = b.counts || {}, ok = n.approved || 0, bad = n.failed || 0;
  const working = (n.reading || 0) + (n.trellis || 0), чака = n.waiting || 0;
  const дял = Math.min(100, Math.round(100 * ok / (b.target || 1)));
  box.hidden = false;
  box.innerHTML = `
    <div class="batch-h"><div><span class="lbl">Пакетен внос · JYSK</span>
        <b>${ok} от ${b.target} в каталога</b></div>
      <span class="st-pill ${b.running ? 'work' : ok >= b.target ? 'ok' : 'dim'}"><i></i><span>${b.running ? 'върви' : 'спрян'}</span></span></div>
    <div class="batch-bar"><span style="width:${дял}%"></span></div>
    <dl class="batch-num">
      <div><dt>Одобрени</dt><dd>${ok}</dd></div>
      <div><dt>Генерират се</dt><dd>${working}</dd></div>
      <div><dt>Чакат</dt><dd>${чака}</dd></div>
      <div><dt>Неуспешни</dt><dd class="${bad ? 'bad' : ''}">${bad}</dd></div>
      <div><dt>fal.ai</dt><dd>${String(b.spent_usd.toFixed(2)).replace('.', ',')} $ <small>от ${String(b.max_usd).replace('.', ',')} $</small></dd></div>
    </dl>
    <div class="batch-split">
      <div><span class="lbl">Стил</span>${['modern', 'nordic', 'classic'].map((s) => `<span class="tag">${esc(STYLE[s])} · ${(b.styles || {})[s] || 0}</span>`).join('')}</div>
      <div><span class="lbl">Стаи</span>${ROOM_ORDER.filter((r) => (b.rooms || {})[r]).map((r) => `<span class="tag">${esc(r)} · ${b.rooms[r]}</span>`).join('') || '<span class="muted">още няма</span>'}</div>
    </div>
    ${bad ? `<details class="det"><summary>Неуспешните (${bad}) и защо</summary><ul class="batch-fail">${b.failed.slice().reverse().map((f) => `<li>${f.record ? `<a href="#/p/${esc(f.record)}">${esc(f.name)}</a>` : `<a href="${esc(f.url)}" target="_blank" rel="noopener noreferrer">${esc(f.name)}</a>`}<span>${esc(f.note || '')}</span></li>`).join('')}</ul></details>` : ''}`;
}

/* — нов продукт по адрес — */
const STEPS_READ = ['Проверявам дали магазинът позволява четене…', 'Чета страницата на продукта…', 'Търся размерите и цената…',
  'Свалям снимките…', 'Разпознавам вида на предмета…', 'Почти готово…'];
export async function renderImport() {
  current = null;
  setTop('Нов продукт', 'Внос', null);
  const view = $('#view');
  view.className = 'view';
  view.innerHTML = `
    <section class="card hero">
      <span class="lbl">Адрес на продукт от онлайн магазин</span>
      <form class="url-form" id="urlForm" novalidate>
        <label class="url-field"><input id="url" type="url" placeholder="https://магазин.bg/продукт/…" autocomplete="off" spellcheck="false" required aria-label="Адрес на продукта"></label>
        <button class="btn primary big" type="submit" id="go">${icon('i-spark')}<span>Анализирай</span></button>
      </form>
      <div class="reading" id="reading" hidden><div class="rbar"><span></span></div><p id="readingText"></p></div>
      <p class="hint">Работи с JYSK, Bauhaus, IKEA, Home Max и повечето магазини, които обявяват продукта си.
        ${info && !info.browser ? 'Сайтове, които се строят само с JavaScript, засега не се четат.' : ''}</p>
    </section>
    <ol class="how">
      <li><span class="n">01</span><b>Чете страницата</b><p>Име, цена, размери, снимки, материал и цвят — само каквото магазинът казва. Липсващото остава празно.</p></li>
      <li><span class="n">02</span><b>Строи 3D модел</b><p>TRELLIS по снимките, после в истинските размери. Сравнява го със снимката и казва колко е сигурен.</p></li>
      <li><span class="n">03</span><b>Ти одобряваш</b><p>Проверяваш, поправяш, избираш вида и стиловете — и предметът влиза в каталога и в обзавеждането.</p></li>
    </ol>
    <div class="sec-h"><h2>Последни записи</h2><a href="#/records">Всички записи</a></div>
    <ul class="reclist" id="reclist" data-limit="5"></ul>`;
  bindList();
  renderList();
  loadOverview().catch((er) => toast(er.message, 'bad'));
  const form = $('#urlForm'), input = $('#url');
  input.focus({ preventScroll: true });
  form.addEventListener('submit', async (e) => {
    e.preventDefault();
    const url = input.value.trim();
    if (!/^https?:\/\/\S+\.\S+/.test(url)) { toast('Постави пълния адрес на продукта — започва с https://', 'bad'); input.focus(); return; }
    const btn = $('#go');
    busy(btn, true); input.disabled = true;
    const box = $('#reading'), text = $('#readingText');
    box.hidden = false;
    let k = 0;
    text.textContent = STEPS_READ[0];
    const timer = setInterval(() => { k = Math.min(STEPS_READ.length - 1, k + 1); text.textContent = STEPS_READ[k]; }, 4200);
    try {
      const rec = await api('/api/analyze', { url });
      await loadOverview();
      toast(rec.status === 'FAILED' ? 'Страницата не се прочете цялата — попълни липсващото' : `Прочетено: ${rec.name || 'продуктът'}`,
        rec.status === 'FAILED' ? 'bad' : 'ok');
      location.hash = `#/p/${rec.id}`;
    } catch (er) {
      toast(er.message, 'bad');
      busy(btn, false); input.disabled = false; box.hidden = true; input.focus();
    } finally { clearInterval(timer); }
  });
}

/* — продуктът — */
export async function openProduct(id) {
  const view = $('#view');
  if (current?.id !== id) {
    view.innerHTML = `<div class="sk" style="height:120px;border-radius:18px;margin-bottom:16px"></div>
      <div class="pgrid"><div class="sk" style="height:520px;border-radius:18px"></div><div class="sk" style="height:520px;border-radius:18px"></div></div>`;
    setTop('…', '<a href="#/records">Внос</a>', null);
  }
  try {
    current = await api(`/api/products/${id}`);
    dirty = false;
    if (!info) await loadOverview();
    renderProduct(current, true);
  } catch (er) {
    toast(er.message, 'bad');
    setTop('Няма такъв запис', '<a href="#/records">Внос</a>', null);
    view.innerHTML = `<div class="empty"><b>Няма такъв запис</b><span>${esc(er.message)}</span><a class="btn small" href="#/records">Към записите</a></div>`;
  }
}

const isBusy = (r) => r.busy || r.status === 'GENERATING';

function stage(r) {
  // 0 прочетен · 1 3D модел · 2 проверка · 3 каталог
  const s = r.status;
  if (s === 'APPROVED') return [3, 'done'];
  if (isBusy(r)) return [1, 'work'];
  if (s === 'VALIDATED' || s === 'GENERATED') return [2, 'now'];
  if (s === 'FAILED') return [0, 'bad'];
  return [1, 'now'];
}

function renderProduct(r, fresh = false) {
  const [at, how] = stage(r);
  const steps = ['Прочетен', '3D модел', 'Проверка', 'В каталога'];
  setTop(r.name || 'Продукт без име', `<a href="#/records">Внос</a> · ${esc(r.store || 'магазин')}`, STATUS[r.status],
    `<button class="btn" type="button" id="recDelete" ${isBusy(r) ? 'disabled' : ''}>${icon('i-trash')}<span>Изтрий записа</span></button>`);
  $('#recDelete').addEventListener('click', () => deleteRecord(r.id, r.name, () => { current = null; dirty = false; location.hash = '#/records'; }));
  const view = $('#view');
  view.className = fresh ? 'view' : 'view still';
  const primary = r.images.find((i) => i.view === 'primary') || r.images[0];
  view.innerHTML = `
    <section class="card phead">
      <span class="phead-img">${primary ? `<img src="${esc(primary.processed_url || primary.url || primary.image_url)}" alt="" referrerpolicy="no-referrer">` : icon('i-box')}</span>
      <div class="phead-text"><b>${esc(r.name || 'Без име')}</b>
        <span>${icon('i-store')}${esc(r.store || '—')} · <a href="${esc(r.source_url)}" target="_blank" rel="noopener noreferrer">страницата на продукта ${icon('i-link', 'ext')}</a></span></div>
      <ol class="steps" aria-label="Докъде е">${steps.map((s, i) => `<li class="${i < at || (i === at && how === 'done') ? 'done' : i === at ? how : ''}"><i>${i < at || (i === at && how === 'done') ? icon('i-check') : i === at && how === 'bad' ? icon('i-x') : i + 1}</i><span>${s}</span></li>`).join('')}</ol>
    </section>
    ${r.status === 'FAILED' && r.error ? `<p class="banner bad">${icon('i-x')}<span>${esc(r.name ? '' : 'Продуктът не се прочете автоматично — попълни полетата ръчно. ')}${esc(r.error)}</span></p>` : ''}
    ${r.status === 'APPROVED' ? `<p class="banner ok">${icon('i-check')}<span>${r.replaces ? 'Новият модел смени стария.' : 'В каталога е — вече е наличен на сайта и в обзавеждането.'} <a href="#/item/${esc(r.catalogue_id)}">Отвори предмета в каталога</a></span></p>` : ''}
    ${r.replaces && r.status !== 'APPROVED' ? `<p class="banner info">${icon('i-spark')}<span>Този запис прави <b>нов 3D модел</b> за предмет от каталога (<a href="#/item/${esc(r.replaces)}">${esc(r.replaces)}</a>). Сегашният модел остава, докато не одобриш новия.</span></p>` : ''}
    ${r.status === 'REJECTED' ? `<p class="banner dim">${icon('i-x')}<span>Отказан${esc(lastNote(r) ? ' — ' + lastNote(r) : '')}. Може да генерираш модела пак.</span></p>` : ''}
    <div class="pgrid">
      ${dataCard(r)}
      ${modelCard(r)}
    </div>
    ${r.model?.path ? qualityCard(r) : ''}
    ${(r.candidates || []).length ? candidatesCard(r) : ''}
    ${r.status === 'VALIDATED' ? approveCard(r) : ''}`;
  bindData(r);
  bindModel(r);
  if ((r.candidates || []).length) bindCandidates(r);
  if (r.model?.path) bindQuality(r);
  if (r.status === 'VALIDATED') bindApprove(r);
  if (isBusy(r)) startPoll(); else stopPoll();
}
const warns = (list) => (list || []).filter((w) => w.trim() && !/:\s*$/.test(w));    // и без празни („съмнение: “)
const lastNote = (r) => (r.history || []).slice(-1)[0]?.note || '';

/* данни от магазина */
function dataCard(r) {
  const d = r.dimensions;
  const dimBadge = r.dimensions_verified ? ['ok', `потвърдени · от ${SOURCE[d.source] || d.source}`]
    : d.missing?.length ? ['bad', `липсват: ${d.missing.map((m) => ({ width: 'ширина', depth: 'дълбочина', height: 'височина' }[m] || m)).join(', ')}`]
      : ['warn', `непотвърдени · от ${SOURCE[d.source] || d.source || '?'} · ${pct(d.confidence)}`];
  const td = r.type_decision || {};
  const names = info?.category_names || {};
  const opts = (info?.categories || []).map((c) => `<option value="${esc(c)}" ${c === r.category ? 'selected' : ''}>${esc(names[c] || c)}</option>`).join('');
  const kinds = Object.fromEntries((r.model?.views || []).map((v) => [v.path, v.kind]));
  const locked = isBusy(r) || r.status === 'APPROVED';
  return `<section class="card datacard">
    <h2>${icon('i-store')}Данни от магазина<small id="dirtyNote" hidden>има незапазени промени</small></h2>
    <fieldset class="form" ${locked ? 'disabled' : ''}>
      <label class="field"><input id="f-name" value="${esc(r.name)}" placeholder=" "><span>Име на продукта</span></label>
      <div class="frow">
        <label class="field grow"><input id="f-price" inputmode="decimal" value="${esc(r.price ?? '')}" placeholder=" "><span>Цена</span></label>
        <label class="field sel"><select id="f-currency"><option ${r.currency !== 'BGN' ? 'selected' : ''}>EUR</option><option ${r.currency === 'BGN' ? 'selected' : ''}>BGN</option></select><span>Валута</span></label>
      </div>
      <p class="src">${r.price == null ? '<span class="tag bad">няма цена — без нея не влиза в каталога</span>' : `<span class="tag ok">от ${esc(SOURCE[r.price_source] || r.price_source || 'страницата')}</span>`}</p>
      <div class="dims">
        <label class="field"><input id="f-w" inputmode="decimal" value="${cm(d.width_mm)}" placeholder=" "><span>Ширина, см</span></label>
        <i>×</i>
        <label class="field"><input id="f-d" inputmode="decimal" value="${cm(d.depth_mm)}" placeholder=" "><span>Дълбочина, см</span></label>
        <i>×</i>
        <label class="field"><input id="f-h" inputmode="decimal" value="${cm(d.height_mm)}" placeholder=" "><span>Височина, см</span></label>
      </div>
      <p class="src"><span class="tag ${dimBadge[0]}">${icon(dimBadge[0] === 'ok' ? 'i-check' : 'i-ruler')}${esc(dimBadge[1])}</span>
        ${!r.dimensions_verified && !d.missing?.length ? '<button class="btn small" type="button" id="confirm">Размерите са верни</button>' : ''}</p>
      <div class="frow">
        <label class="field grow"><input id="f-material" value="${esc((r.materials || []).map((m) => m.material_name + (m.finish ? ` (${m.finish})` : '')).join(', '))}" placeholder=" "><span>Материал</span></label>
        <label class="field grow color"><input id="f-color" value="${esc(r.color?.name || '')}" placeholder=" "><span>Цвят</span><i class="sw" style="background:${esc(r.color?.hex || 'transparent')}"></i></label>
      </div>
      <div class="frow type-row">
        <label class="field sel grow"><select id="f-category"><option value="">— не е разпознат —</option>${opts}</select><span>Вид</span></label>
        <button class="btn small" type="button" id="retype" title="Gemini гледа името и снимките">${icon('i-spark')}<span>Попитай Gemini</span></button>
      </div>
      <p class="src">${r.category ? `<span class="tag ${r.category_confidence >= 0.8 ? 'ok' : 'warn'}">${r.category_source === 'user' ? 'избран ръчно' : `от ${esc((r.category_source || '').split('+').map((s) => TYPE_SRC[s] || s).join(' + '))} · ${pct(r.category_confidence)}`}</span>` : '<span class="tag warn">видът не е разпознат</span>'}
        <span class="muted">Видът е предложение — моделът не зависи от него; окончателно го избираш при одобрението.</span>
        ${td.gemini?.reasoning ? `<span class="muted">Gemini: ${esc(td.gemini.reasoning)}</span>` : ''}</p>
    </fieldset>
    <div class="gallery-h"><b>${icon('i-image')}Снимки</b><small>${r.images.length} от страницата${r.images.some((i) => i.view_hint) ? ` · ${r.images.filter((i) => MEASURED.includes(i.view_hint)).length} изрязани изгледа, обявени от магазина` : r.model?.views?.length ? ` · ${r.model.views.filter((v) => v.kind === 'front').length} отпред се мерят` : ''}</small>
      <button class="btn small" type="button" id="reread" title="Чете страницата наново: всички снимки в най-големия размер, изгледите и спецификациите" ${isBusy(r) || r.status === 'APPROVED' ? 'disabled' : ''}><span>Прочети наново</span></button></div>
    <div class="gallery">${r.images.map((i, k) => `<div class="gwrap"><button type="button" class="gimg" data-img="${esc(i.url || i.image_url)}" style="--i:${k}">
        <img src="${esc(i.url || i.image_url)}" alt="" loading="lazy" referrerpolicy="no-referrer">
        <span>${esc(i.view_hint ? VIEW[i.view_hint] || i.view_hint : kinds[i.path] ? VIEW[kinds[i.path]] || kinds[i.path] : i.view === 'primary' ? 'основна' : i.type === 'product' ? 'равен фон' : i.type === 'lifestyle' ? 'в стая' : '')}${i.width ? ` · ${Math.max(i.width, i.height)} px` : ''}${i.source === 'cut' ? ' · изрязана' : ''}</span></button>
        ${i.url && i.source !== 'cut' && !isBusy(r) && r.status !== 'APPROVED' ? `<button type="button" class="gcut" data-cut="${esc(i.url)}" title="Очертай предмета — фонът около него се маха" aria-label="Изрежи предмета">${icon('i-crop')}</button>` : ''}</div>`).join('') || '<p class="muted">Страницата не даде снимки.</p>'}</div>
    <p class="muted gallery-tip">Няма снимка на равен фон? Натисни ${icon('i-crop')} на снимка, очертай предмета и той става годен за TRELLIS.</p>
    ${Object.keys(r.features_text || {}).length ? `<details class="det" open><summary>От спецификациите на магазина</summary>
      <dl class="report">${Object.entries(r.features_text).map(([k, v]) => `<dt>${esc(cap(k))}</dt><dd>${esc(Array.isArray(v) ? v.join(', ') : v)}</dd>`).join('')}</dl>
      <p class="muted">По тях се строи: седалката се дълбае на обявената височина, материалите на частите са тези.</p></details>` : ''}
    ${warns(r.warnings).length ? `<ul class="warns">${warns(r.warnings).map((w) => `<li>${esc(w)}</li>`).join('')}</ul>` : ''}
    <div class="card-foot"><button class="btn primary" type="button" id="save" disabled><span>Запази промените</span></button></div>
  </section>`;
}

function fields(r) {
  const f = {};
  const text = (id, key, old) => { const v = $(id).value.trim(); if (v && v !== (old ?? '')) f[key] = v; };
  text('#f-name', 'name', r.name);
  if ($('#f-category').value && $('#f-category').value !== (r.category || '')) f.category = $('#f-category').value;
  const price = parseFloat($('#f-price').value.replace(',', '.'));
  if (!isNaN(price) && price !== r.price) f.price = price;
  if ($('#f-currency').value !== (r.currency === 'BGN' ? 'BGN' : 'EUR') || (f.price != null && !r.currency)) f.currency = $('#f-currency').value;
  text('#f-material', 'material', (r.materials || []).map((m) => m.material_name + (m.finish ? ` (${m.finish})` : '')).join(', '));
  text('#f-color', 'color', r.color?.name);
  const d = r.dimensions;
  [['#f-w', 'width_mm', d.width_mm], ['#f-d', 'depth_mm', d.depth_mm], ['#f-h', 'height_mm', d.height_mm]].forEach(([id, k, old]) => {
    const v = parseFloat($(id).value.replace(',', '.'));
    if (!isNaN(v) && v > 0 && Math.abs(v * 10 - (old || 0)) > 0.5) f[k] = Math.round(v * 10);
  });
  return f;
}
async function saveEdits(r) {
  const f = fields(r);
  if (!Object.keys(f).length) return r;
  const n = await api(`/api/products/${r.id}/edit`, { fields: f });
  dirty = false;
  return n;
}
function bindData(r) {
  const card = $('.datacard');
  const mark = () => {
    dirty = Object.keys(fields(r)).length > 0;
    $('#save').disabled = !dirty;
    $('#dirtyNote').hidden = !dirty;
  };
  card.addEventListener('input', mark);
  card.addEventListener('change', mark);
  $('#save').addEventListener('click', async (e) => {
    busy(e.currentTarget, true);
    try { current = await saveEdits(r); toast('Запазено'); renderProduct(current); loadOverview(); }
    catch (er) { toast(er.message, 'bad'); busy(e.currentTarget, false); }
  });
  $('#confirm')?.addEventListener('click', async (e) => {
    busy(e.currentTarget, true);
    try { await saveEdits(r); current = await api(`/api/products/${r.id}/confirm`, {}); toast('Размерите са потвърдени'); renderProduct(current); }
    catch (er) { toast(er.message, 'bad'); busy(e.currentTarget, false); }
  });
  $('#reread').addEventListener('click', async (e) => {
    busy(e.currentTarget, true);
    try { current = await api(`/api/products/${r.id}/refresh`, {}); toast(`Прочетено наново: ${current.images.length} снимки`); renderProduct(current); }
    catch (er) { toast(er.message, 'bad'); busy(e.currentTarget, false); }
  });
  $('#retype').addEventListener('click', async (e) => {
    busy(e.currentTarget, true);
    try { current = await api(`/api/products/${r.id}/retype`, {}); toast(`Gemini: ${info.category_names?.[current.category] || current.category || 'не разпозна вида'}`); renderProduct(current); }
    catch (er) { toast(er.message, 'bad'); busy(e.currentTarget, false); }
  });
  $$('.gimg').forEach((b) => b.addEventListener('click', () => showImage(b.dataset.img, b.querySelector('span').textContent || 'Снимка от магазина')));
  $$('.gcut').forEach((b) => b.addEventListener('click', () => openCutter(r, b.dataset.cut)));
}

/* 3D модел */
function modelCard(r) {
  const m = r.model, has = !!m?.path, d = r.dimensions;
  const v = r.validation || {};
  const canGen = d.width_mm && d.depth_mm && d.height_mm;
  const prev = Object.entries(v.preview_urls || {});
  return `<section class="card mcard">
    <h2>${icon('i-cube')}3D модел${has ? `<small>${esc(METHOD[m.method] || m.method || '')}</small>` : ''}</h2>
    <div class="stage ${has ? '' : 'none'}" id="stage">
      ${has || isBusy(r) ? '' : `<div class="stage-empty">${icon('i-cube')}<b>Още няма модел</b><span>${canGen ? 'Генерирай го — строи се в истинските размери.' : 'Първо въведи трите размера.'}</span></div>`}
      ${has ? `<span class="dims-tag">${icon('i-ruler')}${m.final_mm.map(cm).join(' × ')} см</span>
        <span class="drag-tag">${matchMedia('(pointer: coarse)').matches ? 'върти с пръст · щипни за мащаб' : 'върти с мишката · колелцето приближава'}</span>` : ''}
      <div class="photo-over" id="photoOver" hidden><img alt=""><button class="btn small" type="button" id="photoBack">${icon('i-cube')}<span>Обратно към 3D</span></button><span class="cap"></span></div>
      ${isBusy(r) ? `<div class="gen-over"><div class="orbit"><i></i><i></i><i></i></div><b id="genText">${genText(r)}</b><small>отнема от половин до няколко минути</small><span id="genTime">0:00</span></div>` : ''}
    </div>
    ${prev.length ? `<div class="previews">${prev.map(([k, u]) => `<button type="button" class="pv" data-img="${esc(u)}" data-cap="${esc(PREVIEW[k] || k)}"><img src="${esc(u)}" alt="" loading="lazy"><span>${esc(PREVIEW[k] || k)}</span></button>`).join('')}</div>` : ''}
    <div class="gen-row">
      <label class="field sel grow"><select id="method" ${isBusy(r) || r.status === 'APPROVED' ? 'disabled' : ''}><option value="trellis_single" ${info?.fal?.configured ? '' : 'disabled'}>TRELLIS от една снимка — кандидат, платено${info?.fal?.configured ? '' : ' (липсва FAL_KEY)'}</option>
        <option value="trellis_multi" ${info?.fal?.configured ? '' : 'disabled'}>TRELLIS от няколко изгледа — кандидат, платено${info?.fal?.configured ? '' : ' (липсва FAL_KEY)'}</option>
        </select><span>Как се строи</span></label>
      <button class="btn ${has ? '' : 'primary'}" type="button" id="generate" ${!canGen || isBusy(r) || r.status === 'APPROVED' ? 'disabled' : ''}>${icon(has ? 'i-refresh' : 'i-cube')}<span>${has ? 'Генерирай пак' : 'Генерирай 3D модел'}</span></button>
    </div>
    <div class="tripo-box" id="tripoBox" hidden></div>
  </section>`;
}
/* изрязването: очертаваш предмета, сървърът маха фона, избираш изгледа */
function openCutter(r, url) {
  const rel = decodeURIComponent(url.split('/file/')[1] || '');
  const m = document.createElement('div');
  m.className = 'modal';
  m.innerHTML = `<div class="box cutter" role="dialog" aria-modal="true" aria-label="Изрежи предмета">
      <h3>Изрежи предмета</h3>
      <p class="muted">Очертай с мишката или с пръст правоъгълник около предмета — само около него, без съседните неща. Ако не очертаеш, се търси най-забележимото на снимката.</p>
      <div class="cut-stage"><div class="cut-pane"><div class="cut-img"><img src="${esc(url)}" alt="" draggable="false"><i class="cut-sel" hidden></i></div><span class="lbl">Снимката</span></div>
        <div class="cut-pane"><div class="cut-out"><span class="muted">Резултатът ще е тук</span></div><span class="lbl">Без фона</span></div></div>
      <div class="cut-row">
        <label class="field sel"><select id="cutView">${Object.entries({ three_quarter: 'под ъгъл', front: 'отпред', side: 'отстрани', back: 'отзад' }).map(([k, t]) => `<option value="${k}">${t}</option>`).join('')}</select><span>От коя страна е снимано</span></label>
      </div>
      <p class="m-err" role="alert" hidden></p>
      <div class="row-btns"><button class="btn" type="button" data-a="no">Затвори</button>
        <button class="btn" type="button" data-a="cut">${icon('i-crop')}<span>Изрежи</span></button>
        <button class="btn primary" type="button" data-a="save" disabled>${icon('i-check')}<span>Запази за TRELLIS</span></button></div></div>`;
  document.body.append(m);
  const wrap = $('.cut-img', m), sel = $('.cut-sel', m), err = $('.m-err', m);
  let box = null, start = null, draft = null;
  const pt = (e) => { const b = wrap.getBoundingClientRect(); return [Math.min(1, Math.max(0, (e.clientX - b.left) / b.width)), Math.min(1, Math.max(0, (e.clientY - b.top) / b.height))]; };
  const show = () => {
    if (!box) { sel.hidden = true; return; }
    sel.hidden = false;
    Object.assign(sel.style, { left: `${box[0] * 100}%`, top: `${box[1] * 100}%`, width: `${(box[2] - box[0]) * 100}%`, height: `${(box[3] - box[1]) * 100}%` });
  };
  wrap.addEventListener('pointerdown', (e) => { e.preventDefault(); wrap.setPointerCapture(e.pointerId); start = pt(e); box = null; show(); });
  wrap.addEventListener('pointermove', (e) => {
    if (!start) return;
    const p = pt(e);
    box = [Math.min(start[0], p[0]), Math.min(start[1], p[1]), Math.max(start[0], p[0]), Math.max(start[1], p[1])];
    show();
  });
  wrap.addEventListener('pointerup', () => { start = null; if (box && (box[2] - box[0]) * (box[3] - box[1]) < 0.01) { box = null; show(); } });
  const close = () => { removeEventListener('keydown', onKey, true); m.remove(); };
  function onKey(e) { if (e.key === 'Escape') { e.stopPropagation(); close(); } }
  addEventListener('keydown', onKey, true);
  m.addEventListener('click', async (e) => {
    if (e.target === m) return close();
    const a = e.target.closest('[data-a]')?.dataset.a;
    if (a === 'no') return close();
    if (a === 'cut') {
      const btn = e.target.closest('button');
      busy(btn, true); err.hidden = true;
      try {
        const res = await api(`/api/products/${r.id}/cutout`, { image: rel, box });
        draft = res.file;
        $('.cut-out', m).innerHTML = `<img src="${esc(res.preview)}?v=${Date.now()}" alt="Изрязаният предмет">`;
        $('[data-a="save"]', m).disabled = false;
      } catch (er) { err.textContent = cap(er.message); err.hidden = false; }
      busy(btn, false);
    }
    if (a === 'save' && draft) {
      const btn = e.target.closest('button');
      busy(btn, true);
      try {
        current = await api(`/api/products/${r.id}/cutout-save`, { file: draft, view: $('#cutView', m).value });
        close();
        toast('Изрязаната снимка е готова — TRELLIS ще я ползва');
        renderProduct(current);
      } catch (er) { err.textContent = cap(er.message); err.hidden = false; busy(btn, false); }
    }
  });
}
function showImage(src, caption) {
  const o = $('#photoOver');
  if (!o) return;
  $('img', o).src = src;
  $('.cap', o).textContent = caption;
  o.hidden = false;
  $('#stage').scrollIntoView({ behavior: reduced() ? 'auto' : 'smooth', block: 'nearest' });
}
function bindModel(r) {
  const stageEl = $('#stage');
  if (r.model?.url) {
    viewer = getViewer();
    viewer.mount(stageEl);
    stageEl.classList.add('loading');
    viewer.load(r.model.url + `?v=${encodeURIComponent(r.updated_at)}`)
      .catch((er) => toast(`Моделът не се зареди: ${er.message}`, 'bad'))
      .finally(() => stageEl.classList.remove('loading'));
  }
  $('#photoBack')?.addEventListener('click', () => { $('#photoOver').hidden = true; });
  $$('.pv').forEach((b) => b.addEventListener('click', () => showImage(b.dataset.img, b.dataset.cap)));
  $('#method').addEventListener('change', () => syncTripo(r));
  if (!$('#method').disabled) syncTripo(r);
  $('#generate').addEventListener('click', async (e) => {
    const btn = e.currentTarget;
    if ($('#method').value === TRIPO) return tripoGenerate(r, btn);
    if (FAL.includes($('#method').value)) return trellisGenerate(r, btn);
    busy(btn, true);
    try {
      if (dirty) await saveEdits(r);
      const method = $('#method').value;
      current = await api(`/api/products/${r.id}/generate`, method ? { method } : {});
      genStart = Date.now();
      toast('Пуснах Blender — ще те известя, когато моделът е готов');
      renderProduct(current); loadOverview();
    } catch (er) { toast(er.message, 'bad'); busy(btn, false); }
  });
}

/* проверката */
function qualityCard(r) {
  const m = r.model, v = r.validation || {}, d = r.dimensions;
  const conf = m.model_confidence ?? 0, low = conf < r.low_confidence_limit, review = v.review_required;
  const verdict = review ? ['warn', 'Нужен преглед', 'Някоя проверка не минава — виж кое и реши дали моделът е верен.']
    : low ? ['warn', 'Ниска увереност', 'Моделът е груб — провери го внимателно преди одобрение.']
      : ['ok', 'Изглежда добре', 'Проверките минават. Огледай модела и го одобри.'];
  const C = 2 * Math.PI * 40;
  const fmt = (x) => (Array.isArray(x) ? x.map(fmt).join(' × ') : typeof x === 'number' ? String(+x.toFixed(2)) : x === true ? 'да' : x === false ? 'не' : esc(x));
  const confs = Object.entries(v.confidences || {}).filter(([k]) => k !== 'overall');
  const описание = m.provider === 'photo_reconstruction' && (m.builder === 'case_spec' || m.builder === 'assembly');
  const параметри = m.provider === 'photo_reconstruction' && m.builder === 'wardrobe_photo';
  return `<section class="card qcard">
    <h2>${icon('i-check')}Проверка на модела</h2>
    <div class="qtop">
      <div class="qring ${verdict[0]}"><svg viewBox="0 0 100 100"><circle class="bg" cx="50" cy="50" r="40"/><circle class="fg" cx="50" cy="50" r="40" stroke-dasharray="${C}" stroke-dashoffset="${C}" data-off="${C * (1 - conf)}"/></svg><b>${Math.round(conf * 100)}<small>%</small></b></div>
      <div class="qverdict"><span class="tag ${verdict[0]}">${verdict[1]}</span><p>${verdict[2]}</p>
        ${confs.length ? `<div class="qbars">${confs.map(([k, x]) => `<div><span>${esc(PARTS[k] || k)}</span><i style="--w:${Math.round((x || 0) * 100)}%"></i><b>${pct(x)}</b></div>`).join('')}</div>` : ''}</div>
    </div>
    ${(v.checks || []).length ? `<ul class="checks">${v.checks.map((c) => `<li class="${c.ok ? 'ok' : 'bad'}"><i>${icon(c.ok ? 'i-check' : 'i-x')}</i>
        <div><b>${esc(cap(CHECK[c.what] || c.what))}</b><span>снимка: ${fmt(c.reference)} · модел: ${fmt(c.generated)}</span></div></li>`).join('')}</ul>` : ''}
    ${(v.geometry_warnings || []).length ? `<ul class="warns">${v.geometry_warnings.map((w) => `<li>${esc(w)}</li>`).join('')}</ul>` : ''}
    <details class="det"><summary>Подробности</summary>
      <dl class="report">
        <dt>Истински размери</dt><dd>${cm(d.width_mm)} × ${cm(d.depth_mm)} × ${cm(d.height_mm)} см</dd>
        <dt>Генериран габарит</dt><dd>${m.generated_mm?.length ? m.generated_mm.map(cm).join(' × ') + ' см' : '—'}</dd>
        <dt>Мащабиране</dt><dd>${(m.scale_correction || []).map((k) => k.toFixed(3)).join(' × ') || '—'}</dd>
        <dt>Готов модел</dt><dd>${m.final_mm.map(cm).join(' × ')} см · ${m.faces} стени${m.parts ? ` · ${m.parts} части` : ''}</dd>
        <dt>Точност на габарита</dt><dd>${pct(v.dimension_accuracy)}</dd>
        <dt>Силует</dt><dd>${v.silhouette_score == null ? 'няма снимка на равен фон' : `${pct(v.silhouette_score)} (${esc(VIEW[v.best_view] || v.best_view)})`}</dd>
        <dt>Начин</dt><dd>${m.kind === 'procedural_representation' ? 'представяне по вида (Blender) — не е копие на продукта' : esc(METHOD[m.method] || m.method)}</dd>
        ${(m.notes || []).length ? `<dt>Бележки</dt><dd>${m.notes.map(esc).join('<br>')}</dd>` : ''}
      </dl>
    </details>
    ${описание || параметри ? `<details class="det fix"><summary>Поправи прочетеното от снимките</summary>
      <p class="muted">Ако анализът е сбъркал — кажи вярното и моделът се строи наново със същите размери.</p>
      ${описание ? `<textarea id="specEdit" spellcheck="false" aria-label="Описанието на мебелта"></textarea>` : `<div class="fixgrid" id="fixFields"></div>`}
      <div class="card-foot"><button class="btn" type="button" id="fixGo" ${isBusy(r) || r.status === 'APPROVED' ? 'disabled' : ''}>${icon('i-refresh')}<span>Генерирай с поправките</span></button></div>
    </details>` : ''}
  </section>`;
}
const FIX = [
  ['doors', 'Брой врати', 'number'], ['door_type', 'Вид врати', [['sliding', 'плъзгащи'], ['hinged', 'на панти']]],
  ['mirror', 'Огледало', [['да', 'да'], ['не', 'не']]], ['mirror_door', 'Врата с огледало (от 1)', 'number'],
  ['mirror_panes', 'Стъкла в огледалото', 'number'], ['handles', 'Дръжки', 'number'],
  ['side_mm', 'Странична плоскост, мм', 'number'], ['top_mm', 'Горна рамка, мм', 'number'], ['plinth_mm', 'Цокъл, мм', 'number'],
];
function bindQuality(r) {
  requestAnimationFrame(() => requestAnimationFrame(() => {
    const fg = $('.qring .fg'); if (fg) fg.setAttribute('stroke-dashoffset', fg.dataset.off);
    $$('.qbars i').forEach((i) => i.classList.add('on'));
  }));
  const m = r.model, params = m.params || {};
  const spec = $('#specEdit');
  if (spec) { const { width, depth, height, ...rest } = params; spec.value = JSON.stringify(rest, null, 1); }
  const box = $('#fixFields');
  if (box) {
    const now = { ...params, handles: params.handle_count, mirror: params.mirror ? 'да' : 'не',
      mirror_door: params.mirror_door == null ? '' : params.mirror_door + 1, ...r.overrides };
    if (r.overrides?.mirror_door != null) now.mirror_door = r.overrides.mirror_door + 1;
    if (r.overrides?.mirror != null) now.mirror = r.overrides.mirror ? 'да' : 'не';
    box.innerHTML = FIX.map(([k, label, type]) => Array.isArray(type)
      ? `<label class="field sel"><select data-fix="${k}">${type.map(([o, t]) => `<option value="${o}" ${String(now[k]) === o ? 'selected' : ''}>${t}</option>`).join('')}</select><span>${label}</span></label>`
      : `<label class="field"><input data-fix="${k}" inputmode="decimal" value="${esc(now[k] ?? '')}" placeholder=" "><span>${label}</span></label>`).join('');
  }
  $('#fixGo')?.addEventListener('click', async (e) => {
    let body;
    if (spec) {
      let parsed;
      try { parsed = JSON.parse(spec.value); } catch (er) { toast(`Описанието не е валиден JSON: ${er.message}`, 'bad'); return; }
      body = { overrides: { method: m.builder === 'assembly' ? 'assembly' : 'case', spec: parsed } };
    } else {
      const base = { doors: params.doors, door_type: params.door_type, mirror: params.mirror ? 'да' : 'не',
        mirror_door: params.mirror_door == null ? '' : params.mirror_door + 1, mirror_panes: params.mirror_panes,
        handles: params.handle_count, side_mm: params.side_mm, top_mm: params.top_mm, plinth_mm: params.plinth_mm };
      const overrides = { ...(r.overrides || {}) };
      $$('[data-fix]').forEach((el) => {
        const k = el.dataset.fix, val = el.value.trim();
        if (val === '' || String(val) === String(base[k] ?? '')) return;
        overrides[k] = k === 'door_type' ? val : k === 'mirror' ? val === 'да' : k === 'mirror_door' ? parseInt(val, 10) - 1 : parseFloat(val);
      });
      body = { overrides };
    }
    busy(e.currentTarget, true);
    try { current = await api(`/api/products/${r.id}/generate`, body); genStart = Date.now(); toast('Строя наново с поправките'); renderProduct(current); }
    catch (er) { toast(er.message, 'bad'); busy(e.currentTarget, false); }
  });
}

/* Tripo: кои снимки отиват и като какъв изглед */
function genText(r) {
  const c = (r.candidates || []).find((x) => x.active);
  if (c) return `${svc(c)}: ${candSt(c)[0]}${c.status === 'running' && c.progress ? ` ${c.progress} %` : ''}`
    + (c.status === 'waiting_blender' && r.queued ? ` (${r.queued}-ри)` : '');
  return r.queued ? `Чака на опашка (${r.queued}-ри)` : 'Blender строи модела…';
}
async function syncTripo(r) {
  const box = $('#tripoBox'), btn = $('#generate');
  if (FAL.includes($('#method').value)) return syncTrellis(r);
  const on = $('#method').value === TRIPO;
  box.hidden = !on;
  $('span', btn).textContent = on ? 'Генерирай с Tripo' : (r.model?.path ? 'Генерирай пак' : 'Генерирай 3D модел');
  if (!on) { btn.disabled = isBusy(r) || r.status === 'APPROVED' || !(r.dimensions.width_mm && r.dimensions.depth_mm && r.dimensions.height_mm); return; }
  btn.disabled = true;
  box.innerHTML = '<p class="muted">Разпознавам изгледите на снимките…</p>';
  try {
    const res = await api(`/api/products/${r.id}/tripo-check`, { assignments: tripoAssign });
    tripoSel = res.selection;
    box.innerHTML = tripoBox(res);
    btn.disabled = !res.selection.ok || !res.tripo.configured || isBusy(r);
    $$('[data-tview]', box).forEach((s) => s.addEventListener('change', () => { tripoAssign[s.dataset.tview] = s.value; syncTripo(r); }));
  } catch (er) { box.innerHTML = `<p class="banner bad">${icon('i-x')}<span>${esc(cap(er.message))}</span></p>`; }
}
function tripoBox(res) {
  const s = res.selection, used = Object.fromEntries(s.used.map((u) => [u.path, u])),
    skip = Object.fromEntries(s.skipped.map((x) => [x.path, x.why]));
  return `<p class="tripo-warn">${icon('i-spark')}<span><b>Снимките се изпращат към Tripo</b> (външна услуга) и се харчат кредити от сметката в Tripo.
      Моделът става <b>кандидат за сравнение</b> — не влиза в каталога без твоето одобрение. ${res.tripo.configured ? `Модел: ${esc(res.tripo.model)}.` : '<b>Липсва API ключ.</b>'}</span></p>
    <ul class="tviews">${res.views.map((v) => {
      const u = used[v.path], blocked = NO_SEND[v.kind];
      const val = tripoAssign[v.path] ?? (u ? u.key : '');
      return `<li class="${u ? 'on' : ''}"><img src="${esc(v.url)}" alt="" loading="lazy">
        <div><b>${esc(VIEW[v.kind] || v.kind || '?')}</b><small>${esc(u ? `${u.view} · ${u.recognized_by}` : skip[v.path] || '')}</small></div>
        <label class="field sel"><select data-tview="${esc(v.path)}" ${blocked ? 'disabled' : ''} aria-label="Изглед за Tripo">
          ${TKEYS.map(([k, t]) => `<option value="${k}" ${val === k ? 'selected' : ''}>${t}</option>`).join('')}</select><span>${blocked ? `не се изпраща: ${esc(blocked)}` : 'Изглед за Tripo'}</span></label></li>`;
    }).join('') || '<li class="muted">Няма снимки от галерията.</li>'}</ul>
    ${s.ok ? `<p class="banner ok">${icon('i-check')}<span>Ще се изпратят: ${s.used.map((u) => `${esc(u.view)} (${esc(u.path.split('/').pop())})`).join(', ')}.</span></p>`
      : `<p class="banner warn">${icon('i-x')}<span>${esc(s.why)} ${esc(s.suggestion)}</span></p>`}
    <p class="muted">Посоката отстрани (лява/дясна) не се отгатва — посочи я само ако си сигурен. Документацията на Tripo не уточнява коя страна е „left“.</p>
    ${(res.notes || []).length ? `<p class="muted">${res.notes.map(esc).join(' ')}</p>` : ''}`;
}
// TRELLIS през fal.ai: показва кои снимки ще отидат, преди да се плати
async function syncTrellis(r) {
  const box = $('#tripoBox'), btn = $('#generate'), method = $('#method').value;
  box.hidden = false;
  $('span', btn).textContent = 'Генерирай с TRELLIS';
  btn.disabled = true;
  trellisIn = null;
  box.innerHTML = '<p class="muted">Избирам снимките…</p>';
  try {
    const res = await api(`/api/products/${r.id}/trellis-check`, { method });
    if ($('#method').value !== method) return;
    trellisIn = res.inputs;
    const цена = String(res.fal.price_usd).replace('.', ',');
    box.innerHTML = `<p class="tripo-warn">${icon('i-spark')}<span><b>Снимките се изпращат към fal.ai</b> (външна услуга, модел TRELLIS) и се плаща
      от сметката във fal.ai — около ${esc(цена)} $ на модел. Моделът става <b>кандидат за сравнение</b> — не влиза в каталога без твоето одобрение.
      ${res.fal.configured ? '' : '<b>Липсва FAL_KEY на сървъра.</b>'}</span></p>
      <ul class="tviews">${res.inputs.map((i) => `<li class="on"><img src="${esc(i.url)}" alt="" loading="lazy">
        <div><b>${esc(cap(i.view))}</b><small>${esc(i.path.split('/').pop())} · изгледът е обявен от ${esc(i.recognized_by)}</small></div></li>`).join('')
        || '<li class="muted">Няма снимка на целия продукт на равен фон.</li>'}</ul>
      ${method === 'trellis_multi' && res.inputs.length < 2 ? `<p class="banner warn">${icon('i-x')}<span>За „от няколко изгледа“ трябват поне два различни изгледа — избери „TRELLIS от една снимка“.</span></p>` : ''}
      <p class="muted">Посоката на лицето на готовия модел не е обявена от TRELLIS — ако излезе обърнат, избери друга посока при кандидата и „Нормализирай пак“ (без нова заявка).</p>`;
    btn.disabled = !res.fal.configured || isBusy(r) || !res.inputs.length || (method === 'trellis_multi' && res.inputs.length < 2);
  } catch (er) { box.innerHTML = `<p class="banner bad">${icon('i-x')}<span>${esc(cap(er.message))}</span></p>`; }
}
async function trellisGenerate(r, btn) {
  const method = $('#method').value;
  if (!trellisIn?.length) return toast('Няма снимка за изпращане', 'bad');
  const ok = await modal({ title: 'Изпрати към fal.ai (TRELLIS)?', ok: 'Изпрати и генерирай', cancel: 'Назад',
    html: `<p>${trellisIn.map((i) => `${esc(cap(i.view))} — ${esc(i.path.split('/').pop())}`).join('<br>')}</p>
      <p class="muted">Снимките отиват към fal.ai за обработка и се плаща от сметката във fal.ai (около 0,02 $ на модел). Заявката не се повтаря сама.
      Готовият модел се нормализира в Blender до истинските размери, проверява се и чака твоя преглед като кандидат.</p>` });
  if (!ok) return;
  busy(btn, true);
  try {
    if (dirty) await saveEdits(r);
    current = await api(`/api/products/${r.id}/generate`, { method });
    genStart = Date.now();
    toast('Изпратено към fal.ai — ще те известя, когато кандидатът е готов');
    renderProduct(current); loadOverview();
  } catch (er) { toast(er.message, 'bad'); busy(btn, false); }
}
async function tripoGenerate(r, btn) {
  if (!tripoSel?.ok) return toast(tripoSel?.why || 'Провери снимките първо', 'bad');
  const ok = await modal({ title: 'Изпрати към Tripo?', ok: 'Изпрати и генерирай', cancel: 'Назад',
    html: `<p>${tripoSel.used.map((u) => `${esc(u.view)} — ${esc(u.path.split('/').pop())}`).join('<br>')}</p>
      <p class="muted">Снимките отиват към Tripo за обработка и се харчат кредити от сметката в Tripo. Заявката не се повтаря сама.
      Готовият модел се нормализира в Blender, проверява се и чака твоя преглед като кандидат.</p>` });
  if (!ok) return;
  busy(btn, true);
  try {
    if (dirty) await saveEdits(r);
    current = await api(`/api/products/${r.id}/generate`, { method: TRIPO, assignments: tripoAssign });
    genStart = Date.now();
    toast('Изпратено към Tripo — ще те известя, когато кандидатът е готов');
    renderProduct(current); loadOverview();
  } catch (er) { toast(er.message, 'bad'); busy(btn, false); }
}

/* кандидатите — до снимките на магазина и до основния модел */
const mm = (a) => (a?.length ? a.map(cm).join(' × ') + ' см' : '—');
function numbers(model, v) {
  return `<dl class="cand-num">
    <dt>Габарит</dt><dd>${mm(model.final_mm)}</dd>
    <dt>Точност на габарита</dt><dd>${pct(v?.dimension_accuracy)}</dd>
    <dt>Силует</dt><dd>${v?.silhouette_score == null ? 'няма снимка за сравнение' : `${pct(v.silhouette_score)} (${esc(VIEW[v.best_view] || v.best_view)})`}</dd>
    <dt>Цвят</dt><dd>${pct(v?.colour_match)}</dd>
    <dt>Увереност (проверките на Dometria)</dt><dd>${pct(model.model_confidence)}</dd></dl>`;
}
function candidatesCard(r) {
  const primary = r.images.find((i) => i.view === 'primary') || r.images[0];
  const cands = [...r.candidates].reverse();
  const main = r.model?.path ? `<div class="cand main"><h3>Основен модел<small>${esc(METHOD[r.model.method] || r.model.method || '')}</small></h3>
      <div class="cand-prev">${Object.entries(r.validation?.preview_urls || {}).slice(0, 3).map(([k, u]) => `<button type="button" class="pv" data-img="${esc(u)}" data-cap="Основен: ${esc(PREVIEW[k] || k)}"><img src="${esc(u)}" alt="" loading="lazy"><span>${esc(PREVIEW[k] || k)}</span></button>`).join('')}</div>
      ${numbers(r.model, r.validation)}</div>` : '';
  const shop = `<div class="cand shop"><h3>Снимки от магазина</h3><div class="cand-prev">
      ${[primary, ...r.images.filter((i) => i !== primary && i.type === 'product')].filter(Boolean).slice(0, 4).map((i) => `<button type="button" class="pv" data-img="${esc(i.url || i.image_url)}" data-cap="Снимка от магазина"><img src="${esc(i.url || i.image_url)}" alt="" loading="lazy" referrerpolicy="no-referrer"><span>${esc(i.view === 'primary' ? 'основна' : 'равен фон')}</span></button>`).join('')}</div></div>`;
  return `<section class="card ccard">
    <h2>${icon('i-cube')}Кандидати за сравнение<small>не влизат в каталога без твоето одобрение</small></h2>
    <div class="cands">${shop}${main}${cands.map((c) => candCol(r, c)).join('')}</div>
    <p class="muted">Процентите са от независимата проверка на Dometria — габарит, силует и цвят срещу снимките на магазина. TRELLIS и Tripo не дават оценка и тук няма такава.</p>
  </section>`;
}
function candCol(r, c) {
  const st = candSt(c), v = c.validation, m = c.model;
  const when = new Date(c.created_at).toLocaleString('bg-BG', { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' });
  const canResume = c.task_id && ['failed', 'timeout'].includes(c.status) && c.error_kind !== 'task_failed' && c.error_kind !== 'content' && c.error_kind !== 'local';
  return `<div class="cand" data-cand="${esc(c.id)}"><h3>${svc(c)}<small>${esc(c.model_version)}</small></h3>
    <p><span class="tag ${st[1]}">${esc(st[0])}${c.status === 'running' && c.progress ? ` ${c.progress} %` : ''}</span>
      ${v ? `<span class="tag ${v.review_required ? 'warn' : 'ok'}">${v.review_required ? 'Нужен е преглед' : 'проверките минават'}</span>` : ''}</p>
    ${c.error ? `<p class="banner bad">${icon('i-x')}<span>${esc(c.error)}</span></p>` : ''}
    ${v ? `<div class="cand-prev">${Object.entries(v.preview_urls || {}).slice(0, 3).map(([k, u]) => `<button type="button" class="pv" data-img="${esc(u)}" data-cap="${svc(c)}: ${esc(PREVIEW[k] || k)}"><img src="${esc(u)}" alt="" loading="lazy"><span>${esc(PREVIEW[k] || k)}</span></button>`).join('')}</div>` : ''}
    ${m ? numbers(m, v) + `<dl class="cand-num"><dt>Размери от ${svc(c)}</dt><dd>${mm(m.generated_mm)} (преди мащаба)</dd></dl>` : ''}
    ${(v?.checks || []).length ? `<ul class="checks one">${v.checks.map((ch) => `<li class="${ch.ok ? 'ok' : 'bad'}"><i>${icon(ch.ok ? 'i-check' : 'i-x')}</i><div><b>${esc(cap(ch.what))}</b><span>${esc(String(Array.isArray(ch.generated) ? ch.generated.join(' × ') : ch.generated))}</span></div></li>`).join('')}</ul>` : ''}
    <details class="det"><summary>Запис</summary><dl class="report">
      <dt>Генератор</dt><dd>${esc(c.label)} · ${esc(c.model_version)}</dd>
      <dt>Задача в ${svc(c)}</dt><dd>${esc(c.task_id || '—')}</dd>
      <dt>Пусната</dt><dd>${esc(when)}${c.tripo_completed_at ? ` · готова в ${svc(c)} ${esc(new Date(c.tripo_completed_at).toLocaleTimeString('bg-BG'))}` : ''}</dd>
      <dt>Кредити</dt><dd>${c.credits_consumed == null ? 'не е върнато' : esc(c.credits_consumed)}</dd>
      <dt>Снимки</dt><dd>${c.images.map((i) => `${esc(i.view)} — ${esc(i.path.split('/').pop())} (${esc(i.recognized_by)})${i.sent_as ? ` · ${esc(i.sent_as)}` : ''}`).join('<br>')}</dd>
      <dt>Посока на лицето</dt><dd>завъртян на ${c.turn}°</dd>
      ${(m?.notes || []).length ? `<dt>Бележки</dt><dd>${m.notes.map(esc).join('<br>')}</dd>` : ''}
    </dl></details>
    <div class="cand-btns">
      ${m?.url ? `<button class="btn small" type="button" data-show="${esc(c.id)}">${icon('i-cube')}<span>Покажи в 3D</span></button>` : ''}
      ${c.status === 'ready' || (c.status === 'failed' && c.error_kind === 'local') ? `<label class="field sel turn"><select data-turn="${esc(c.id)}">${[0, 90, 180, 270].map((t) => `<option value="${t}" ${t === c.turn ? 'selected' : ''}>${t}°</option>`).join('')}</select><span>Лицето</span></label>
        <button class="btn small" type="button" data-reno="${esc(c.id)}" ${isBusy(r) ? 'disabled' : ''}>${icon('i-refresh')}<span>Нормализирай пак</span></button>` : ''}
      ${canResume ? `<button class="btn small" type="button" data-resume="${esc(c.id)}" ${isBusy(r) ? 'disabled' : ''}>${icon('i-refresh')}<span>Провери задачата пак</span></button>` : ''}
      ${c.status === 'ready' && r.status !== 'APPROVED' ? `<button class="btn small primary" type="button" data-use="${esc(c.id)}" ${isBusy(r) ? 'disabled' : ''}>${icon('i-check')}<span>Избери за основен модел</span></button>` : ''}
    </div></div>`;
}
function bindCandidates(r) {
  const card = $('.ccard');
  $$('.pv', card).forEach((b) => b.addEventListener('click', () => showImage(b.dataset.img, b.dataset.cap)));
  card.addEventListener('click', async (e) => {
    const b = e.target.closest('button[data-show],button[data-reno],button[data-resume],button[data-use]');
    if (!b) return;
    const c = r.candidates.find((x) => x.id === (b.dataset.show || b.dataset.reno || b.dataset.resume || b.dataset.use));
    if (b.dataset.show) {
      viewer = getViewer();
      viewer.mount($('#stage'));
      $('#photoOver').hidden = true;
      try { await viewer.load(c.model.url + `?v=${encodeURIComponent(c.updated_at)}`); shownCand = c.id; toast('В 3D е ' + svc(c) + ' кандидатът — основният модел не е сменен'); }
      catch (er) { toast(`Моделът не се зареди: ${er.message}`, 'bad'); }
      return;
    }
    let path, body = { candidate: c.id }, msg;
    if (b.dataset.reno) { path = 'candidate-turn'; body.turn = +$(`[data-turn="${c.id}"]`, card).value; msg = 'Нормализирам пак — без нова заявка към ' + svc(c); }
    if (b.dataset.resume) { path = 'candidate-resume'; msg = 'Проверявам същата задача — без нова генерация'; }
    if (b.dataset.use) {
      const ok = await modal({ title: 'Да стане ли основен модел?', ok: 'Избери', cancel: 'Назад',
        html: '<p>Кандидатът от ' + svc(c) + ' става основният модел на продукта. В каталога влиза чак след одобрението отдолу.</p>' });
      if (!ok) return;
      path = 'candidate-use'; msg = 'Кандидатът е основният модел — прегледай го и го одобри';
    }
    busy(b, true);
    try { current = await api(`/api/products/${r.id}/${path}`, body); genStart = Date.now(); toast(msg); renderProduct(current); loadOverview(); }
    catch (er) { toast(er.message, 'bad'); busy(b, false); }
  });
}

/* одобрението */
function approveCard(r) {
  const names = info?.category_names || {};
  const opts = (info?.categories || []).map((c) => `<option value="${esc(c)}" ${c === r.category ? 'selected' : ''}>${esc(names[c] || c)}</option>`).join('');
  const v = r.validation || {};
  const needOk = (r.model?.model_confidence ?? 0) < r.low_confidence_limit || v.review_required;
  const blockers = [!r.dimensions_verified && 'размерите не са потвърдени', r.price == null && 'няма цена'].filter(Boolean);
  return `<section class="card acard">
    <h2>${icon('i-spark')}${r.replaces ? 'Одобрение — новият модел сменя стария' : 'Одобрение — в каталога'}</h2>
    <div class="agrid">
      <div>
        <label class="field sel"><select id="a-category"><option value="">— избери вида —</option>${opts}<option value="__new">+ нов вид…</option></select><span>Вид в каталога</span></label>
        <div class="newcat" id="a-new" hidden>
          <label class="field"><input id="a-name" placeholder=" "><span>Име на новия вид (Бюфет с надстройка)</span></label>
          <label class="field"><input id="a-slug" placeholder=" " spellcheck="false" autocapitalize="off"><span>Кратко латинско име (buffet_hutch)</span></label>
          <p class="muted">Новият вид няма място по подразбиране в стаите — предметът е в каталога, но не се слага сам.</p>
        </div>
      </div>
      <div>
        <span class="lbl">Стилове</span>
        <div class="styles" id="styles">${(info?.styles || ['modern', 'nordic', 'classic']).map((s) => `<button type="button" class="stl on" data-s="${esc(s)}" aria-pressed="true">${icon('i-check')}${esc(STYLE[s] || s)}</button>`).join('')}</div>
      </div>
    </div>
    ${needOk ? `<label class="lowok"><input type="checkbox" id="lowOk"><span>Прегледах модела — одобрявам го въпреки ${v.review_required ? 'неминалата проверка' : 'ниската увереност'}</span></label>` : ''}
    ${blockers.length ? `<p class="banner warn">${icon('i-x')}<span>Преди одобрение: ${esc(blockers.join(', '))}.</span></p>` : ''}
    <div class="card-foot spread">
      <button class="btn danger" type="button" id="reject">${icon('i-x')}<span>Откажи</span></button>
      <button class="btn primary big" type="button" id="approve" ${blockers.length ? 'disabled' : ''}>${icon('i-check')}<span>${r.replaces ? 'Одобри и смени модела' : 'Одобри и добави в каталога'}</span></button>
    </div>
  </section>`;
}
function bindApprove(r) {
  const sel = $('#a-category');
  const syncNew = () => { $('#a-new').hidden = sel.value !== '__new'; };
  sel.addEventListener('change', syncNew);
  $('#a-name').addEventListener('input', (e) => {                // кратко име от името, ако човекът не е писал свое
    const slug = $('#a-slug');
    if (slug.dataset.touched) return;
    const map = { а: 'a', б: 'b', в: 'v', г: 'g', д: 'd', е: 'e', ж: 'zh', з: 'z', и: 'i', й: 'y', к: 'k', л: 'l', м: 'm', н: 'n', о: 'o', п: 'p', р: 'r', с: 's', т: 't', у: 'u', ф: 'f', х: 'h', ц: 'ts', ч: 'ch', ш: 'sh', щ: 'sht', ъ: 'a', ь: 'y', ю: 'yu', я: 'ya' };
    slug.value = [...e.target.value.toLowerCase()].map((c) => map[c] ?? c).join('').replace(/[^a-z0-9]+/g, '_').replace(/^_+|_+$/g, '').slice(0, 40);
  });
  $('#a-slug').addEventListener('input', (e) => { e.target.dataset.touched = '1'; });
  $('#styles').addEventListener('click', (e) => {
    const b = e.target.closest('.stl');
    if (!b) return;
    b.classList.toggle('on');
    b.setAttribute('aria-pressed', b.classList.contains('on'));
  });
  $('#approve').addEventListener('click', async (e) => {
    const нов = sel.value === '__new';
    const category = нов ? $('#a-slug').value.trim().toLowerCase() : sel.value;
    const styles = $$('.stl.on').map((b) => b.dataset.s);
    if (!category) { toast(нов ? 'Дай име на новия вид' : 'Избери вида — той казва къде отива предметът в стаята', 'bad'); sel.focus(); return; }
    if (!styles.length) { toast('Избери поне един стил', 'bad'); return; }
    if ($('#lowOk') && !$('#lowOk').checked) { toast('Отметни, че си прегледал модела', 'bad'); $('#lowOk').focus(); return; }
    const btn = e.currentTarget;
    busy(btn, true);
    try {
      if (dirty) await saveEdits(r);
      current = await api(`/api/products/${r.id}/approve`, { styles, category, category_name: нов ? $('#a-name').value.trim() : '',
        accept_low_confidence: !!$('#lowOk')?.checked });
      toast(r.replaces ? 'Моделът е сменен' : 'Предметът е в каталога');
      loadCatalog(true).catch(() => {});
      await loadOverview();
      renderProduct(current);
      scrollTo({ top: 0, behavior: reduced() ? 'auto' : 'smooth' });        // лентата „В каталога е…“ е горе
    } catch (er) { toast(er.message, 'bad'); busy(btn, false); }
  });
  $('#reject').addEventListener('click', async () => {
    const r2 = await modal({ title: 'Откажи продукта?', ok: 'Откажи го', cancel: 'Назад', danger: true,
      html: `<p>Няма да влезе в каталога. Може да генерираш модела пак по-късно.</p>
        <label class="field"><textarea id="why" placeholder=" " rows="3" maxlength="300"></textarea><span>Защо (по желание)</span></label>`,
      onOk: (m) => api(`/api/products/${r.id}/reject`, { why: $('#why', m).value.trim() }) });
    if (!r2) return;
    current = r2;
    toast('Отказан');
    await loadOverview();
    renderProduct(current);
    scrollTo({ top: 0, behavior: reduced() ? 'auto' : 'smooth' });
  });
}
/* ---------- генерирането: проверка на всеки 1,5 с ---------- */
function startPoll() {
  if (poll) return;
  genStart ||= Date.now();
  poll = setInterval(async () => {
    const t = $('#genTime');
    if (t) { const s = Math.floor((Date.now() - genStart) / 1000); t.textContent = `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`; }
    if (!current || document.hidden) return;
    try {
      const n = await api(`/api/products/${current.id}`);
      if (!location.hash.endsWith(current.id)) return;
      if (isBusy(n)) {
        const g = $('#genText');
        if (g) g.textContent = genText(n);
        return;
      }
      const преди = current;
      stopPoll();
      current = n;
      const ново = (n.candidates || []).find((c) => !c.active && c.updated_at > ((преди.candidates || []).find((x) => x.id === c.id)?.updated_at || ''));
      if (ново) toast(ново.status === 'ready' ? `${svc(ново)} кандидатът е готов — сравни го със снимките` : (ново.error || `${svc(ново)} кандидатът не стана`),
        ново.status === 'ready' ? 'ok' : 'bad');
      else toast(n.model?.path ? `Моделът е готов — увереност ${pct(n.model.model_confidence)}` : (n.error || 'Генерирането не стана'), n.model?.path ? 'ok' : 'bad');
      renderProduct(current);
      loadOverview();
    } catch { /* следващия път */ }
  }, 1500);
}
export function stopPoll() { clearInterval(poll); poll = null; genStart = 0; }

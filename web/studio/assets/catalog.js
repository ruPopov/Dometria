/* Dometria Studio — каталогът: всички предмети, търсене и филтри, и страницата
   на един предмет с 3D преглед и редакция. Данните — /api/catalogue (core/studio_catalogue.py). */
import { $, $$, esc, icon, cm, cap, money, api, toast, busy, modal, setTop, getViewer, STYLE } from './ui.js';

let data = null;                       // {items, categories, category_names, styles, shops}
let shown = [];                        // предметите след филтрите — за „предишен / следващ“
let editing = null, dirty = false;
const OLD_PRICE_DAYS = 45;
const KEY = 'dm-studio-catalog';
const state = Object.assign({ q: '', category: '', shop: '', style: '', show: '', sort: 'new', view: 'grid' }, saved());

function saved() { try { return JSON.parse(sessionStorage.getItem(KEY) || '{}'); } catch { return {}; } }
function remember() { try { sessionStorage.setItem(KEY, JSON.stringify(state)); } catch { /* без памет */ } }

export const isDirty = () => dirty;
export const clearDirty = () => { dirty = false; };
export const catalogData = () => data;

/* какво в един предмет иска човешко око */
export function issues(i) {
  const out = [];
  if (i.match === 'dead') out.push(['bad', 'връзката е мъртва']);
  if (!i.built) out.push(['bad', 'няма 3D модел']);
  if (i.price == null) out.push(['bad', 'няма цена']);
  if (i.size_from === 'оценка') out.push(['warn', 'размерите са оценка']);
  if (!i.image) out.push(['warn', 'няма снимка']);
  if (i.match === 'similar') out.push(['info', 'подобен продукт']);
  return out;
}
const needsEye = (i) => issues(i).some(([k]) => k !== 'info');

export async function loadCatalog(force = false) {
  if (!data || force) data = await api('/api/catalogue');
  counts();
  return data;
}
function counts() {
  if (!data) return;
  $('#n-catalog').textContent = data.items.length;
  $('#n-hidden').textContent = data.items.filter((i) => i.hidden).length || '';
  $('#n-attention').textContent = data.items.filter(needsEye).length || '';
}

/* ---------- списъкът ---------- */
function filtered() {
  const q = state.q.trim().toLowerCase();
  const items = data.items.filter((i) => {
    if (state.category && i.category !== state.category) return false;
    if (state.shop && i.shop !== state.shop) return false;
    if (state.style && !(i.styles.length === 0 || i.styles.includes(state.style))) return false;
    if (state.show === 'hidden' && !i.hidden) return false;
    if (state.show === 'visible' && i.hidden) return false;
    if (state.show === 'attention' && !needsEye(i)) return false;
    if (state.show === 'oldprice' && !(i.price_age_days == null || i.price_age_days > OLD_PRICE_DAYS)) return false;
    return !q || `${i.name} ${i.id} ${i.shop} ${i.category_name}`.toLowerCase().includes(q);
  });
  const by = {
    new: (a, b) => b.order - a.order,
    name: (a, b) => a.name.localeCompare(b.name, 'bg'),
    cheap: (a, b) => (a.price ?? 1e12) - (b.price ?? 1e12),
    dear: (a, b) => (b.price ?? -1) - (a.price ?? -1),
    kind: (a, b) => a.category_name.localeCompare(b.category_name, 'bg') || a.name.localeCompare(b.name, 'bg'),
  }[state.sort];
  return items.sort(by);
}

const sizeText = (i) => `${i.size_mm.map(cm).join(' × ')} см`;
const flags = (i) => `${i.hidden ? '<span class="tag dim">скрит</span>' : ''}${issues(i).filter(([k]) => k !== 'info').slice(0, 2).map(([k, t]) => `<span class="tag ${k}">${esc(t)}</span>`).join('')}`;

function card(i) {
  return `<a class="pcard ${i.hidden ? 'is-hidden' : ''}" href="#/item/${esc(i.id)}">
    <span class="pcard-img">${i.image ? `<img src="${esc(i.image)}" alt="" loading="lazy" referrerpolicy="no-referrer">` : icon('i-box')}
      <span class="pcard-flags">${flags(i)}</span></span>
    <span class="pcard-kind">${esc(i.category_name)}</span>
    <b>${esc(i.name)}</b>
    <span class="pcard-meta"><strong>${money(i.price, i.currency)}</strong><span>${esc(i.shop)}</span></span>
    <span class="pcard-size">${esc(sizeText(i))}</span></a>`;
}
function row(i) {
  return `<a class="prow ${i.hidden ? 'is-hidden' : ''}" href="#/item/${esc(i.id)}">
    <span class="prow-img">${i.image ? `<img src="${esc(i.image)}" alt="" loading="lazy" referrerpolicy="no-referrer">` : icon('i-box')}</span>
    <span class="prow-name"><b>${esc(i.name)}</b><small>${esc(i.id)}</small></span>
    <span class="prow-kind">${esc(i.category_name)}</span>
    <span class="prow-shop">${esc(i.shop)}</span>
    <span class="prow-size">${esc(sizeText(i))}</span>
    <span class="prow-styles">${i.styles.map((s) => esc(STYLE[s] || s)).join(', ') || 'всички'}</span>
    <span class="prow-price">${money(i.price, i.currency)}</span>
    <span class="prow-flags">${flags(i)}</span></a>`;
}

function drawList() {
  shown = filtered();
  const host = $('#clist');
  if (!host) return;
  $('#ccount').textContent = shown.length === data.items.length ? `${shown.length} предмета` : `${shown.length} от ${data.items.length}`;
  host.className = state.view === 'grid' ? 'pgridc' : 'ptable';
  host.innerHTML = shown.length
    ? (state.view === 'grid' ? shown.map(card).join('')
      : `<div class="prow head"><span></span><span>Предмет</span><span>Вид</span><span>Магазин</span><span>Размери</span><span>Стилове</span><span>Цена</span><span></span></div>${shown.map(row).join('')}`)
    : `<div class="empty"><b>Нищо не отговаря</b><span>Промени търсенето или филтрите.</span><button class="btn small" type="button" id="cclear">Изчисти филтрите</button></div>`;
  $('#cclear')?.addEventListener('click', () => { Object.assign(state, { q: '', category: '', shop: '', style: '', show: '' }); remember(); renderCatalog(); });
}

const opt = (value, label, now) => `<option value="${esc(value)}" ${value === now ? 'selected' : ''}>${esc(label)}</option>`;

export async function renderCatalog(show) {
  editing = null; dirty = false;
  if (show !== undefined) state.show = show;
  const view = $('#view');
  view.className = 'view';
  setTop('Каталог', 'Dometria Studio', null,
    `<a class="btn primary" href="#/import">${icon('i-plus')}<span>Нов продукт</span></a>`);
  if (!data) view.innerHTML = `<div class="sk" style="height:64px"></div><div class="pgridc">${'<div class="sk" style="height:300px"></div>'.repeat(8)}</div>`;
  try { await loadCatalog(); } catch (er) { toast(er.message, 'bad'); view.innerHTML = `<div class="empty"><b>Каталогът не се зареди</b><span>${esc(er.message)}</span></div>`; return; }
  const used = new Set(data.items.map((i) => i.category));
  const kinds = data.categories.filter((c) => used.has(c)).sort((a, b) => data.category_names[a].localeCompare(data.category_names[b], 'bg'));
  view.innerHTML = `
    <div class="cbar">
      <label class="search"><svg aria-hidden="true"><use href="#i-search"/></svg>
        <input id="cq" type="search" placeholder="Търси по име, магазин или вид…" autocomplete="off" value="${esc(state.q)}" aria-label="Търси в каталога"></label>
      <label class="pick"><span>Вид</span><select id="ccat">${opt('', 'Всички видове', state.category)}${kinds.map((c) => opt(c, data.category_names[c], state.category)).join('')}</select></label>
      <label class="pick"><span>Магазин</span><select id="cshop">${opt('', 'Всички магазини', state.shop)}${data.shops.map((s) => opt(s, s, state.shop)).join('')}</select></label>
      <label class="pick"><span>Стил</span><select id="cstyle">${opt('', 'Всички стилове', state.style)}${data.styles.map((s) => opt(s, STYLE[s] || s, state.style)).join('')}</select></label>
      <label class="pick"><span>Показвай</span><select id="cshow">${[['', 'Всички'], ['visible', 'Видимите'], ['hidden', 'Скритите'], ['attention', 'За преглед'], ['oldprice', `Цена отпреди ${OLD_PRICE_DAYS}+ дни`]].map(([v, t]) => opt(v, t, state.show)).join('')}</select></label>
    </div>
    <div class="cmeta">
      <span class="count" id="ccount"></span>
      <label class="pick inline"><span>Подреди</span><select id="csort">${[['new', 'Най-новите'], ['name', 'По име'], ['kind', 'По вид'], ['cheap', 'Цена ↑'], ['dear', 'Цена ↓']].map(([v, t]) => opt(v, t, state.sort)).join('')}</select></label>
      <div class="toggle" role="group" aria-label="Изглед">
        <button type="button" data-view="grid" class="${state.view === 'grid' ? 'on' : ''}" aria-label="Плочки">${icon('i-grid')}</button>
        <button type="button" data-view="list" class="${state.view === 'list' ? 'on' : ''}" aria-label="Таблица">${icon('i-list')}</button>
      </div>
    </div>
    <div id="clist"></div>`;
  const bind = (id, key) => $(id).addEventListener('change', (e) => { state[key] = e.target.value; remember(); drawList(); });
  bind('#ccat', 'category'); bind('#cshop', 'shop'); bind('#cstyle', 'style'); bind('#cshow', 'show'); bind('#csort', 'sort');
  $('#cq').addEventListener('input', (e) => { state.q = e.target.value; remember(); drawList(); });
  $$('.toggle button').forEach((b) => b.addEventListener('click', () => {
    state.view = b.dataset.view; remember();
    $$('.toggle button').forEach((x) => x.classList.toggle('on', x === b));
    drawList();
  }));
  drawList();
}

/* ---------- един предмет ---------- */
const FIT = { stretch: 'Разтегли до размерите на продукта', uniform: 'Мащабирай равномерно по ширината', as_built: 'Остави модела както е построен' };
const MATCH = { exact: 'Точно този продукт', similar: 'Подобен продукт', dead: 'Връзката вече не работи' };
const FROM = { 'страница': 'от страницата на магазина', 'описание': 'от описанието в магазина', 'име': 'от името в магазина', 'оценка': 'оценка по вида — не са от магазина', 'ръчно': 'въведени ръчно' };
const METHOD = { procedural: 'по вида, без снимки', described_assembly: 'сглобка от части по снимките', described_parametric: 'корпус по описание',
  multi_view_parametric: 'премерен по снимките', multi_view: 'премерен по снимките', single_image: 'по една снимка', manual: 'ръчно',
  silhouette: 'по силуетите', tripo_multiview: 'Tripo от няколко изгледа', trellis_single: 'TRELLIS от една снимка', trellis_multi: 'TRELLIS от няколко изгледа' };

export async function openItem(id) {
  const view = $('#view');
  view.className = 'view';
  if (editing?.id !== id) view.innerHTML = '<div class="igrid"><div class="sk" style="height:560px"></div><div class="sk" style="height:560px"></div></div>';
  try {
    await loadCatalog();
    editing = await api(`/api/catalogue/${id}`);
    const k = data.items.findIndex((i) => i.id === id);
    if (k >= 0) data.items[k] = editing;
    dirty = false;
    renderItem(editing);
  } catch (er) {
    setTop('Няма такъв предмет', '<a href="#/catalog">Каталог</a>', null);
    view.innerHTML = `<div class="empty"><b>Няма такъв предмет</b><span>${esc(er.message)}</span><a class="btn small" href="#/catalog">Към каталога</a></div>`;
  }
}

function renderItem(i) {
  if (!shown.some((x) => x.id === i.id)) shown = filtered();
  const at = shown.findIndex((x) => x.id === i.id), prev = shown[at - 1], next = shown[at + 1];
  const mi = i.model_info || {};
  setTop(i.name, `<a href="#/catalog">Каталог</a> · ${esc(i.category_name)}`, i.hidden ? ['скрит', 'dim'] : i.confirmed && i.built ? ['в каталога', 'ok'] : ['не се показва', 'warn'],
    `<span class="pager">${prev ? `<a class="btn icon" href="#/item/${esc(prev.id)}" title="Предишен" aria-label="Предишен">${icon('i-left')}</a>` : `<span class="btn icon off">${icon('i-left')}</span>`}
      <small>${at >= 0 ? `${at + 1} / ${shown.length}` : ''}</small>
      ${next ? `<a class="btn icon" href="#/item/${esc(next.id)}" title="Следващ" aria-label="Следващ">${icon('i-right')}</a>` : `<span class="btn icon off">${icon('i-right')}</span>`}</span>`);
  const kinds = [...data.categories].sort((a, b) => data.category_names[a].localeCompare(data.category_names[b], 'bg'));
  const probs = issues(i);
  $('#view').innerHTML = `
    ${i.hidden ? `<p class="banner dim">${icon('i-eye-off')}<span>Предметът е <b>скрит</b>: не се показва в каталога на сайта и не влиза в обзавеждането. Данните и моделът му са запазени.</span></p>` : ''}
    ${probs.filter(([k]) => k === 'bad').length ? `<p class="banner warn">${icon('i-flag')}<span>${esc(cap(probs.filter(([k]) => k === 'bad').map(([, t]) => t).join(', ')))} — докато е така, предметът не влиза в обзавеждането.</span></p>` : ''}
    <div class="igrid">
      <section class="card istage">
        <div class="stage ${i.built ? '' : 'none'}" id="stage">
          ${i.built ? `<span class="dims-tag" id="dimsTag">${icon('i-ruler')}${esc(sizeText(i))}</span><span class="drag-tag">${matchMedia('(pointer: coarse)').matches ? 'върти с пръст · щипни за мащаб' : 'върти с мишката · колелцето приближава'}</span>`
            : `<div class="stage-empty">${icon('i-cube')}<b>Няма 3D модел</b><span>Пусни „Нов 3D модел“ — строи се от снимките на магазина.</span></div>`}
          <div class="photo-over" id="photoOver" hidden>${i.image ? `<img src="${esc(i.image)}" alt="" referrerpolicy="no-referrer">` : ''}</div>
        </div>
        <div class="stage-bar">
          <div class="toggle text" role="group" aria-label="Какво се показва">
            <button type="button" data-show="3d" class="on">${icon('i-cube')}<span>3D модел</span></button>
            <button type="button" data-show="photo" ${i.image ? '' : 'disabled'}>${icon('i-image')}<span>Снимка от магазина</span></button>
          </div>
          <button class="btn" type="button" id="remodel">${icon('i-spark')}<span>Нов 3D модел</span></button>
        </div>
        <dl class="facts">
          <dt>Модел</dt><dd>${i.built ? esc(METHOD[mi.method] || mi.method || mi.builder || 'построен в Blender') : '—'}</dd>
          <dt>Увереност</dt><dd>${mi.model_confidence == null ? '—' : `${Math.round(mi.model_confidence * 100)} %`}</dd>
          <dt>Построен</dt><dd>${esc(mi.built_on || '—')}${mi.faces ? ` · ${mi.faces.toLocaleString('bg-BG')} стени` : ''}</dd>
          <dt>Габарит на файла</dt><dd>${esc(i.natural_mm.map(cm).join(' × '))} см${i.approximate ? ' · <span class="tag warn">разтеглен над 15 %</span>' : ''}</dd>
          <dt>Номер в каталога</dt><dd><code>${esc(i.id)}</code></dd>
          ${i.note ? `<dt>Бележка</dt><dd>${esc(i.note)}</dd>` : ''}
        </dl>
      </section>

      <form class="card iform" id="iform" novalidate>
        <h2>Продукт</h2>
        <label class="field"><input id="e-name" value="${esc(i.name)}" maxlength="200"><span>Име</span></label>
        <div class="frow">
          <label class="field grow"><input id="e-price" inputmode="decimal" value="${esc(i.price ?? '')}"><span>Цена</span></label>
          <label class="field sel"><select id="e-currency">${opt('EUR', 'EUR', i.currency)}${opt('BGN', 'BGN', i.currency)}</select><span>Валута</span></label>
          <label class="field grow"><input id="e-shop" value="${esc(i.shop)}" list="shops" maxlength="60"><span>Магазин</span></label>
          <datalist id="shops">${data.shops.map((s) => `<option value="${esc(s)}">`).join('')}</datalist>
        </div>
        <p class="src">${i.checked_on ? `<span class="tag ${i.price_age_days > OLD_PRICE_DAYS ? 'warn' : 'ok'}">цената е проверена на ${esc(i.checked_on.split('-').reverse().join('.'))}${i.price_age_days ? ` · преди ${i.price_age_days} дни` : ' · днес'}</span>` : '<span class="tag warn">цената не е проверявана</span>'}
          <label class="check"><input type="checkbox" id="e-checked"><span>Проверих цената днес</span></label></p>
        <label class="field with-link"><input id="e-url" type="url" value="${esc(i.url)}" spellcheck="false"><span>Адрес на продукта</span>
          <a href="${esc(i.url)}" target="_blank" rel="noopener noreferrer" title="Отвори страницата" aria-label="Отвори страницата на продукта">${icon('i-link')}</a></label>
        <label class="field"><input id="e-image" type="url" value="${esc(i.image || '')}" spellcheck="false"><span>Адрес на снимката</span></label>
        <label class="field sel"><select id="e-match">${Object.entries(MATCH).map(([v, t]) => opt(v, t, i.match)).join('')}</select><span>Връзка с продукта</span></label>

        <h2>Размери</h2>
        <div class="dims">
          <label class="field"><input id="e-w" inputmode="decimal" value="${cm(i.size_mm[0])}"><span>Ширина, см</span></label><i>×</i>
          <label class="field"><input id="e-d" inputmode="decimal" value="${cm(i.size_mm[1])}"><span>Дълбочина, см</span></label><i>×</i>
          <label class="field"><input id="e-h" inputmode="decimal" value="${cm(i.size_mm[2])}"><span>Височина, см</span></label>
        </div>
        <p class="src"><span class="tag ${i.size_from === 'оценка' ? 'warn' : 'ok'}">${icon('i-ruler')}${esc(FROM[i.size_from] || 'размерите на модела')}</span>
          <span class="muted">Сменените размери се отбелязват като въведени ръчно и моделът се преоразмерява.</span></p>
        <label class="field sel"><select id="e-fit">${Object.entries(FIT).map(([v, t]) => opt(v, t, i.fit)).join('')}</select><span>Как моделът става на размерите</span></label>

        <h2>Място в каталога</h2>
        <label class="field sel"><select id="e-category">${kinds.map((c) => opt(c, data.category_names[c], i.category)).join('')}</select><span>Вид</span></label>
        <div><span class="lbl">Стилове <em>— без избран стил влиза във всички</em></span>
          <div class="styles" id="e-styles">${data.styles.map((s) => `<button type="button" class="stl ${i.styles.includes(s) ? 'on' : ''}" data-s="${esc(s)}" aria-pressed="${i.styles.includes(s)}">${icon('i-check')}${esc(STYLE[s] || s)}</button>`).join('')}</div></div>
        <label class="check"><input type="checkbox" id="e-kids" ${i.rooms.includes('kids') ? 'checked' : ''}><span>Само за детска стая</span></label>
        <label class="field"><textarea id="e-note" rows="2" maxlength="500">${esc(i.note)}</textarea><span>Бележка (вътрешна)</span></label>

        <div class="savebar">
          <span class="muted" id="dirtyNote" hidden>Има незапазени промени</span>
          <button class="btn" type="button" id="revert" disabled>Отмени</button>
          <button class="btn primary" type="submit" id="save" disabled>${icon('i-check')}<span>Запази</span></button>
        </div>
      </form>
    </div>
    <section class="card danger-zone">
      <div><b>${i.hidden ? 'Покажи в каталога' : 'Скрий от каталога'}</b><span>${i.hidden ? 'Предметът пак ще се показва на сайта и ще влиза в обзавеждането.' : 'Спира да се показва на сайта и да влиза в обзавеждането. Нищо не се трие — връща се с един бутон.'}</span></div>
      <button class="btn" type="button" id="hide">${icon(i.hidden ? 'i-eye' : 'i-eye-off')}<span>${i.hidden ? 'Покажи' : 'Скрий'}</span></button>
      <div><b>Изтрий от каталога</b><span>Редът излиза от каталога. Той и 3D моделът му се прибират в резервната папка на сървъра.</span></div>
      <button class="btn danger" type="button" id="delete">${icon('i-trash')}<span>Изтрий</span></button>
    </section>`;
  bindItem(i);
}

function changes(i) {
  const f = {};
  const text = (id, key, old) => { const v = $(id).value.trim(); if (v !== (old ?? '')) f[key] = v; };
  text('#e-name', 'name', i.name);
  text('#e-shop', 'shop', i.shop);
  text('#e-url', 'url', i.url);
  text('#e-image', 'image', i.image || '');
  text('#e-note', 'note', i.note);
  const price = parseFloat($('#e-price').value.replace(',', '.'));
  if (!isNaN(price) && price !== i.price) f.price = price;
  if ($('#e-currency').value !== i.currency) f.currency = $('#e-currency').value;
  if ($('#e-match').value !== i.match) f.match = $('#e-match').value;
  if ($('#e-fit').value !== i.fit) f.fit = $('#e-fit').value;
  if ($('#e-category').value !== i.category) f.category = $('#e-category').value;
  if ($('#e-checked').checked) f.price_checked_today = true;
  const size = ['#e-w', '#e-d', '#e-h'].map((id) => Math.round(parseFloat($(id).value.replace(',', '.')) * 10));
  if (size.every((v) => v > 0) && size.some((v, k) => v !== i.size_mm[k])) f.size_mm = size;
  const styles = $$('#e-styles .stl.on').map((b) => b.dataset.s);
  if (styles.join() !== i.styles.join()) f.styles = styles;
  const rooms = $('#e-kids').checked ? ['kids'] : [];
  if (rooms.join() !== i.rooms.join()) f.rooms = rooms;
  return f;
}

/* мащабът за прегледа, докато човекът пише размери — същото смятане като в каталога */
function previewScale(i) {
  const size = ['#e-w', '#e-d', '#e-h'].map((id) => parseFloat($(id).value.replace(',', '.')) * 10);
  if (!size.every((v) => v > 0)) return null;
  const fit = $('#e-fit').value, n = i.natural_mm;
  const s = fit === 'as_built' ? [1, 1, 1] : fit === 'uniform' ? Array(3).fill(size[0] / n[0]) : size.map((v, k) => v / n[k]);
  return { scale: [s[0], s[2], s[1]], size };                  // сцената е с Y нагоре: ширина, височина, дълбочина
}

function bindItem(i) {
  const stage = $('#stage');
  if (i.built) {
    const viewer = getViewer();
    viewer.mount(stage);
    stage.classList.add('loading');
    viewer.load(i.model_url, { scale: [i.scale[0], i.scale[2], i.scale[1]], yaw: i.yaw_deg })
      .catch((er) => toast(`Моделът не се зареди: ${er.message}`, 'bad'))
      .finally(() => stage.classList.remove('loading'));
  }
  $$('.stage-bar .toggle button').forEach((b) => b.addEventListener('click', () => {
    $$('.stage-bar .toggle button').forEach((x) => x.classList.toggle('on', x === b));
    $('#photoOver').hidden = b.dataset.show !== 'photo';
  }));
  if (!i.built && i.image) { $('#photoOver').hidden = false; $$('.stage-bar .toggle button').forEach((x) => x.classList.toggle('on', x.dataset.show === 'photo')); }

  const form = $('#iform');
  const mark = () => {
    dirty = Object.keys(changes(i)).length > 0;
    $('#save').disabled = $('#revert').disabled = !dirty;
    $('#dirtyNote').hidden = !dirty;
  };
  const live = () => {                                          // моделът следва размерите веднага
    mark();
    const p = i.built && previewScale(i);
    if (!p) return;
    getViewer().rescale(p.scale);
    $('#dimsTag').innerHTML = `${icon('i-ruler')}${esc(p.size.map(cm).join(' × '))} см`;
  };
  form.addEventListener('input', mark);
  form.addEventListener('change', mark);
  ['#e-w', '#e-d', '#e-h'].forEach((id) => $(id).addEventListener('input', live));
  $('#e-fit').addEventListener('change', live);
  $('#e-styles').addEventListener('click', (e) => {
    const b = e.target.closest('.stl');
    if (!b) return;
    b.classList.toggle('on');
    b.setAttribute('aria-pressed', b.classList.contains('on'));
    mark();
  });
  $('#revert').addEventListener('click', () => { dirty = false; renderItem(i); });
  form.addEventListener('submit', async (e) => {
    e.preventDefault();
    const f = changes(i);
    if (!Object.keys(f).length) return;
    const btn = $('#save');
    busy(btn, true);
    try {
      editing = await api(`/api/catalogue/${i.id}/edit`, { fields: f });
      replace(editing);
      dirty = false;
      toast('Запазено в каталога');
      renderItem(editing);
    } catch (er) { toast(er.message, 'bad'); busy(btn, false); }
  });

  $('#hide').addEventListener('click', async (e) => {
    busy(e.currentTarget, true);
    try {
      editing = await api(`/api/catalogue/${i.id}/hide`, { hidden: !i.hidden });
      replace(editing);
      toast(editing.hidden ? 'Скрит от каталога' : 'Пак се показва в каталога');
      renderItem(editing);
    } catch (er) { toast(er.message, 'bad'); busy(e.currentTarget, false); }
  });
  $('#delete').addEventListener('click', async () => {
    const done = await modal({ title: 'Изтрий от каталога?', ok: 'Изтрий', cancel: 'Назад', danger: true,
      html: `<p><b>${esc(i.name)}</b> излиза от каталога на сайта и от обзавеждането.</p>
        <p class="muted">Редът и 3D моделът не се унищожават — прибират се в папката .backup/catalogue-trash на сървъра. Ако само не искаш да се показва, по-добре го скрий.</p>`,
      onOk: () => api(`/api/catalogue/${i.id}/delete`, {}) });
    if (!done) return;
    data.items = data.items.filter((x) => x.id !== i.id);
    counts();
    editing = null; dirty = false;
    toast('Изтрит от каталога');
    location.hash = '#/catalog';
  });
  $('#remodel').addEventListener('click', async (e) => {
    const btn = e.currentTarget;
    const ok = await modal({ title: 'Нов 3D модел за този предмет?', ok: 'Прочети страницата', cancel: 'Назад',
      html: `<p>Страницата на продукта се чете наново и се отваря във вноса. Там избираш снимките и пускаш TRELLIS (платено, около 0,02 $).</p>
        <p class="muted">Сегашният модел остава, докато не одобриш новия. При одобрение новият го сменя, а старият се прибира в резервната папка. Името, цената и номерът на предмета не се променят.</p>` });
    if (!ok) return;
    busy(btn, true);
    try {
      const res = await api(`/api/catalogue/${i.id}/remodel`, {});
      toast(res.existing ? 'Вече има започнат нов модел — отварям го' : 'Страницата е прочетена — избери снимките и генерирай');
      location.hash = `#/p/${res.record}`;
    } catch (er) { toast(er.message, 'bad'); busy(btn, false); }
  });
}

function replace(item) {
  const k = data.items.findIndex((x) => x.id === item.id);
  if (k >= 0) data.items[k] = item;
  counts();
}

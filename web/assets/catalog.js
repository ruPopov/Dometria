/* Каталогът (08.11.2026): разглеждане, търсене, филтри, продукт, сравнение,
   любими и „Добави в апартамента“. Данните са от /api/catalogue
   (core/catalogue_view.py) — само истинските; всичко се филтрира тук, в
   браузъра (около 200 продукта), и се показва на порции.

   Нищо не се измисля: без отзиви, наличност и намаления — ги няма в данните.
   Оценените размери и разчетените от името цвят и материал казват откъде са.
   Любимите: вписаният — в профила (/api/my/favourites); без профил — в
   браузъра, само с разрешени функционални бисквитки. Историята на търсенето
   — също само с разрешение. */
import {$, $$, api, euro, number, t, text, lang} from './site.js';
import {prefs, allowed} from './consent-store.js';
import {photo} from './photo.js';

const PAGE = 24;
const FAV_KEY = 'dometria-favourites';
const HISTORY_KEY = 'dometria-search-history';
const COMPARE_MAX = 4;
const COLOUR_HEX = {white: '#f4f2ec', black: '#1d1d1b', grey: '#9a9c97', beige: '#d8c7a8', brown: '#7a5638', wood: '#b88b5a',
                    green: '#52664a', gold: '#c4a052', silver: '#c7c9cc'};
const ROOM_NAMES = {living: 'Дневна', bedroom: 'Спалня', kitchen: 'Кухня', bathroom: 'Баня', hallway: 'Антре', kids: 'Детска стая'};
const STYLE_NAMES = {modern: 'Модерен', nordic: 'Скандинавски', classic: 'Класически'};
const FIELD_NAMES = {name: 'име', price: 'цена', currency: 'валута', url: 'линк', shop: 'магазин', image: 'снимка',
                     dimensions: 'размери', category: 'вид'};

let data = null, products = [], byId = new Map(), me = null;
const state = {q: '', group: '', sub: '', collection: '', favOnly: false, sort: 'recommended',
               priceMin: '', priceMax: '', maxW: '', maxD: '', maxH: '', verified: false,
               shops: new Set(), brands: new Set(), colours: new Set(), materials: new Set(), styles: new Set(), rooms: new Set()};
let favs = new Set(), compare = new Set(), shown = 0, list = [], scores = new Map();

/* ---------------------------------------------------------------- помощни */
const norm = s => String(s || '').toLowerCase().replace(/ё/g, 'е').replace(/[×х]/g, 'x').replace(/\s+/g, ' ').trim();
const cm = mm => number(mm / 10, mm % 10 ? 1 : 0);
const dims = p => Array.isArray(p.size_mm) && p.size_mm.length === 3 ? p.size_mm.map(cm).join(' × ') + ' ' + t('см') : '';
const price = p => p.price != null ? euro(p.price, p.price % 1 ? 2 : 0) : '—';
const img = (p, w) => p.image ? photo(p.image) + (w ? `&w=${w}` : '') : '';
const day = iso => iso ? new Date(iso + 'T12:00:00').toLocaleDateString(lang === 'bg' ? 'bg-BG' : 'en-GB', {day: 'numeric', month: 'long', year: 'numeric'}) : '';
function toast(message){
  const el = $('#cg-toast');
  el.textContent = message;
  el.hidden = false;
  clearTimeout(toast.timer);
  toast.timer = setTimeout(() => { el.hidden = true; }, 2600);
}
const icon = {
  heart: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 20s-7-4.4-7-10a4 4 0 0 1 7-2.6A4 4 0 0 1 19 10c0 5.6-7 10-7 10z"/></svg>',
  eye: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M2 12s3.6-7 10-7 10 7 10 7-3.6 7-10 7S2 12 2 12z"/><circle cx="12" cy="12" r="3"/></svg>',
  compare: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M9 4v16M15 4v16M4 8h5M15 16h5"/></svg>',
};

/* ---------------------------------------------------------------- търсенето */
function indexOf(p){
  const words = [p.name, p.brand, p.shop, p.category_name, p.subgroup, data.groupName[p.group],
    ...(p.colours || []).flatMap(c => [c.name, c.word]), ...(p.materials || []).flatMap(m => [m.name, m.word]),
    ...(p.styles || []).map(s => t(STYLE_NAMES[s] || s)), ...(p.rooms || []).map(r => t(ROOM_NAMES[r] || r))];
  if(p.size_mm) words.push(p.size_mm.map(v => Math.round(v / 10)).join('x'));
  return norm(words.filter(Boolean).join(' '));
}
function score(p, tokens){
  if(!tokens.length) return 1;
  const name = norm(p.name);
  let s = 0;
  for(const tok of tokens){
    if(!p._index.includes(tok)) return 0;           // всяка дума трябва да я има
    s += name.startsWith(tok) ? 6 : new RegExp(`(^|\\s)${tok.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}`).test(name) ? 4 : name.includes(tok) ? 2 : 1;
  }
  return s;
}

/* ---------------------------------------------------------------- филтрите */
function passes(p, skip = ''){
  if(state.q && !(scores.get(p.id) > 0)) return false;
  if(state.collection && !data.collectionById[state.collection]?.items.includes(p.id)) return false;
  if(state.favOnly && !favs.has(p.id)) return false;
  if(skip !== 'group' && state.group && p.group !== state.group) return false;
  if(skip !== 'group' && state.sub && p.subgroup !== state.sub) return false;
  if(skip !== 'price'){
    if(state.priceMin !== '' && p.price < Number(state.priceMin)) return false;
    if(state.priceMax !== '' && p.price > Number(state.priceMax)) return false;
  }
  if(skip !== 'dims' && p.size_mm){
    const [w, d, h] = p.size_mm.map(v => v / 10);
    if(state.maxW !== '' && w > Number(state.maxW)) return false;
    if(state.maxD !== '' && d > Number(state.maxD)) return false;
    if(state.maxH !== '' && h > Number(state.maxH)) return false;
  }
  if(skip !== 'verified' && state.verified && !p.dimensions?.verified) return false;
  if(skip !== 'shops' && state.shops.size && !state.shops.has(p.shop)) return false;
  if(skip !== 'brands' && state.brands.size && !state.brands.has(p.brand)) return false;
  if(skip !== 'colours' && state.colours.size && !(p.colours || []).some(c => state.colours.has(c.id))) return false;
  if(skip !== 'materials' && state.materials.size && !(p.materials || []).some(m => state.materials.has(m.id))) return false;
  if(skip !== 'styles' && state.styles.size && !(p.styles || []).some(s => state.styles.has(s))) return false;
  if(skip !== 'rooms' && state.rooms.size && !(p.rooms || []).some(r => state.rooms.has(r))) return false;
  return true;
}
function counts(key, valuesOf){
  const out = new Map();
  products.forEach(p => { if(passes(p, key)) valuesOf(p).forEach(v => out.set(v, (out.get(v) || 0) + 1)); });
  return out;
}
function activeCount(){
  return (state.group ? 1 : 0) + (state.priceMin !== '' || state.priceMax !== '' ? 1 : 0)
    + (state.maxW !== '' || state.maxD !== '' || state.maxH !== '' ? 1 : 0) + (state.verified ? 1 : 0)
    + state.shops.size + state.brands.size + state.colours.size + state.materials.size + state.styles.size + state.rooms.size;
}

function optionList(key, options, cnt){
  // само опциите, които имат данни; празните (при другите филтри) — бледи, но видими
  return options.filter(([value]) => products.some(p => valuesFor(key, p).includes(value))).map(([value, label, extra]) => {
    const n = cnt.get(value) || 0;
    const on = state[key].has(value);
    return `<label class="cg-opt${n || on ? '' : ' is-empty'}"><input type="checkbox" data-f="${key}" value="${text(value)}"${on ? ' checked' : ''}>
      ${extra || ''}<span>${text(label)}</span><small>${n}</small></label>`;
  }).join('');
}
function valuesFor(key, p){
  return key === 'shops' ? [p.shop] : key === 'brands' ? [p.brand].filter(Boolean)
    : key === 'colours' ? (p.colours || []).map(c => c.id) : key === 'materials' ? (p.materials || []).map(m => m.id)
    : key === 'styles' ? p.styles || [] : key === 'rooms' ? p.rooms || [] : [];
}
function uniqueBy(arr, key){ return [...new Map(arr.map(x => [x[key], x])).values()]; }

function renderFilters(){
  const body = $('#cg-filters-body');
  const open = new Set($$('details.cg-fgroup[open]', body).map(d => d.dataset.key));
  const firstTime = !body.children.length;
  const isOpen = k => firstTime ? ['group', 'price', 'colours'].includes(k) : open.has(k);
  const groupCnt = counts('group', p => [p.group + '|' + p.subgroup, p.group]);
  const groups = data.groups.map(g => {
    const subs = g.subgroups.length > 1 ? `<div class="cg-sub">${g.subgroups.map(s => `
      <label class="cg-opt${groupCnt.get(g.id + '|' + s.name) ? '' : ' is-empty'}"><input type="radio" name="cg-sub" data-f="sub" data-group="${g.id}" value="${text(s.name)}"${state.group === g.id && state.sub === s.name ? ' checked' : ''}>
        <span>${text(s.name)}</span><small>${groupCnt.get(g.id + '|' + s.name) || 0}</small></label>`).join('')}</div>` : '';
    return `<label class="cg-opt${groupCnt.get(g.id) ? '' : ' is-empty'}"><input type="radio" name="cg-group" data-f="group" value="${g.id}"${state.group === g.id && !state.sub ? ' checked' : ''}>
      <span>${text(g.name)}</span><small>${groupCnt.get(g.id) || 0}</small></label>${state.group === g.id ? subs : ''}`;
  }).join('');
  const prices = products.map(p => p.price).filter(v => v != null);
  const lo = Math.floor(Math.min(...prices)), hi = Math.ceil(Math.max(...prices));
  const section = (key, title, inner, badge) => `<details class="cg-fgroup" data-key="${key}"${isOpen(key) ? ' open' : ''}>
      <summary>${text(title)}${badge ? `<b>${badge}</b>` : ''}</summary><div class="cg-fbody">${inner}</div></details>`;
  const colours = uniqueBy(products.flatMap(p => p.colours || []), 'id');
  const colourCnt = counts('colours', p => valuesFor('colours', p));
  const materials = uniqueBy(products.flatMap(p => p.materials || []), 'id');
  body.innerHTML = [
    section('group', t('Стая и вид'), `<label class="cg-opt"><input type="radio" name="cg-group" data-f="group" value=""${state.group ? '' : ' checked'}><span>${t('Всички')}</span><small>${products.filter(p => passes(p, 'group')).length}</small></label>${groups}`, state.group ? '1' : ''),
    section('price', t('Цена'), `<div class="cg-range"><input type="number" inputmode="numeric" min="0" data-f="priceMin" placeholder="${lo} €" value="${text(state.priceMin)}" aria-label="${text(t('Цена от'))}">
      <span>—</span><input type="number" inputmode="numeric" min="0" data-f="priceMax" placeholder="${hi} €" value="${text(state.priceMax)}" aria-label="${text(t('Цена до'))}"></div>
      <p class="cg-hint">${text(t('от {от} до {до} в каталога', {от: euro(lo, 0), до: euro(hi, 0)}))}</p>`, state.priceMin !== '' || state.priceMax !== '' ? '1' : ''),
    section('colours', t('Цвят'), `<div class="cg-swatches">${colours.map(c => {
        const n = colourCnt.get(c.id) || 0;
        return `<button type="button" class="cg-swatch${n || state.colours.has(c.id) ? '' : ' is-empty'}" data-f="colours" value="${c.id}" aria-pressed="${state.colours.has(c.id)}">
          <i style="background:${COLOUR_HEX[c.id] || '#ccc'}"></i>${text(c.name)}</button>`; }).join('')}</div>
      <p class="cg-hint">${text(t('Разчетено от името на продукта в магазина.'))}</p>`, state.colours.size || ''),
    section('materials', t('Материал'), optionList('materials', materials.map(m => [m.id, m.name]), counts('materials', p => valuesFor('materials', p))) +
      `<p class="cg-hint">${text(t('Разчетено от името на продукта в магазина.'))}</p>`, state.materials.size || ''),
    section('dims', t('Размери, най-много'), `<div class="cg-dims">
        <label>${t('Ширина, см')}<input type="number" inputmode="numeric" min="0" data-f="maxW" value="${text(state.maxW)}"></label>
        <label>${t('Дълбочина, см')}<input type="number" inputmode="numeric" min="0" data-f="maxD" value="${text(state.maxD)}"></label>
        <label>${t('Височина, см')}<input type="number" inputmode="numeric" min="0" data-f="maxH" value="${text(state.maxH)}"></label>
      </div>
      <label class="cg-opt" style="margin-top:8px"><input type="checkbox" data-f="verified"${state.verified ? ' checked' : ''}><span>${t('Само с размери от магазина')}</span></label>`,
      (state.maxW !== '' || state.maxD !== '' || state.maxH !== '' ? 1 : 0) + (state.verified ? 1 : 0) || ''),
    section('styles', t('Стил'), optionList('styles', Object.entries(STYLE_NAMES).map(([k, v]) => [k, t(v)]), counts('styles', p => valuesFor('styles', p))), state.styles.size || ''),
    section('rooms', t('За стая'), optionList('rooms', Object.entries(ROOM_NAMES).map(([k, v]) => [k, t(v)]), counts('rooms', p => valuesFor('rooms', p))), state.rooms.size || ''),
    section('shops', t('Магазин'), optionList('shops', [...new Set(products.map(p => p.shop))].sort().map(s => [s, s]), counts('shops', p => valuesFor('shops', p))), state.shops.size || ''),
    section('brands', t('Марка'), optionList('brands', [...new Set(products.map(p => p.brand).filter(Boolean))].sort().map(b => [b, b]), counts('brands', p => valuesFor('brands', p))) +
      `<p class="cg-hint">${text(t('Само където марката е в името. Собствените марки на JYSK са под „Магазин“.'))}</p>`, state.brands.size || ''),
  ].join('');
}

/* ---------------------------------------------------------------- подреждането */
const SORTS = {
  recommended: (a, b) => (b.in_demo - a.in_demo) || ((a.data?.status === 'complete' ? 0 : 1) - (b.data?.status === 'complete' ? 0 : 1)) || a.added_order - b.added_order,
  relevance: (a, b) => (scores.get(b.id) || 0) - (scores.get(a.id) || 0) || SORTS.recommended(a, b),
  'price-asc': (a, b) => a.price - b.price,
  'price-desc': (a, b) => b.price - a.price,
  name: (a, b) => a.name.localeCompare(b.name, lang === 'bg' ? 'bg' : 'en'),
  new: (a, b) => b.added_order - a.added_order,
  size: (a, b) => (a.size_mm?.[0] || 0) - (b.size_mm?.[0] || 0),
};

/* ---------------------------------------------------------------- картата */
function card(p){
  const fav = favs.has(p.id), cmp = compare.has(p.id);
  const badges = [p.dimensions && !p.dimensions.verified ? `<span class="cg-badge is-est" title="${text(t(p.dimensions.label))}">${t('Размери: оценка')}</span>` : '',
                  p.data?.price_outdated ? `<span class="cg-badge is-est">${t('Цената може да е остаряла')}</span>` : ''].join('');
  return `<article class="cg-card" data-id="${text(p.id)}">
    <button type="button" class="cg-media" data-open aria-label="${text(t('Виж {име}', {име: p.name}))}">
      ${p.image ? `<img src="${text(img(p, 480))}" srcset="${text(img(p, 480))} 480w, ${text(img(p, 900))} 900w"
           sizes="(max-width: 640px) 48vw, (max-width: 1100px) 33vw, 22vw" alt="" loading="lazy" decoding="async">`
        : `<span class="cg-noimg">${t('Без снимка')}</span>`}
    </button>
    <div class="cg-badges">${badges}</div>
    <div class="cg-actions">
      <button type="button" class="cg-act${fav ? ' is-on' : ''}" data-act="fav" aria-pressed="${fav}" aria-label="${text(fav ? t('Махни от любими') : t('Добави в любими'))}" title="${text(t('Любими'))}">${icon.heart}</button>
      <button type="button" class="cg-act${cmp ? ' is-on' : ''}" data-act="compare" aria-pressed="${cmp}" aria-label="${text(t('Сравни'))}" title="${text(t('Сравни'))}">${icon.compare}</button>
      <button type="button" class="cg-act" data-act="quick" data-open aria-label="${text(t('Бърз преглед'))}" title="${text(t('Бърз преглед'))}">${icon.eye}</button>
    </div>
    <div class="cg-body">
      <span class="cg-kind">${text(p.subgroup || p.category_name)}</span>
      <h3 class="cg-name"><button type="button" data-open>${text(p.name)}</button></h3>
      <span class="cg-meta">${text(dims(p))}</span>
      <div class="cg-row"><span class="cg-price">${price(p)}</span><span class="cg-shop">${text(p.brand ? p.brand + ' · ' + p.shop : p.shop)}</span></div>
      ${p.model ? `<button type="button" class="cg-add" data-act="add">${t('Добави в апартамента')}</button>` : ''}
    </div>
  </article>`;
}
function featureTile(c){
  return `<button type="button" class="cg-feature" data-collection="${text(c.id)}">
    <img src="${text(c.image)}-960.webp" alt="" loading="lazy" decoding="async">
    <div><em>${text(c.eyebrow)}</em><b>${text(c.title)}</b><small>${text(c.text)}</small><span>${text(t('Виж колекцията · {брой} предмета', {брой: c.items.length}))}</span></div>
  </button>`;
}

/* ---------------------------------------------------------------- показването */
function apply({keepScroll = false} = {}){
  const tokens = norm(state.q).split(' ').filter(Boolean);
  scores = new Map(products.map(p => [p.id, score(p, tokens)]));
  list = products.filter(p => passes(p)).sort(SORTS[state.sort === 'relevance' && !tokens.length ? 'recommended' : state.sort]);
  shown = 0;
  const grid = $('#cg-grid');
  grid.innerHTML = '';
  grid.setAttribute('aria-busy', 'false');
  more();
  const title = state.favOnly ? t('Любими') : state.collection ? data.collectionById[state.collection]?.title
    : state.sub || (state.group ? data.groupName[state.group] : state.q ? t('Резултати за „{q}“', {q: state.q}) : t('Всички продукти'));
  $('#cg-browse-h').textContent = title;
  $('.cg-count').textContent = t('{брой} от {общо} продукта', {брой: list.length, общо: products.length});
  $$('[data-cg="result-count"]').forEach(el => { el.textContent = `(${list.length})`; });
  const n = activeCount();
  const badge = $('[data-cg="filter-count"]');
  badge.hidden = !n;
  badge.textContent = n;
  renderChips();
  renderFilters();
  renderRooms();
  empty();
  writeUrl();
  if(!keepScroll){                                 // към продуктите — ако не са пред очите
    const top = $('#produkti').getBoundingClientRect().top;
    if(top < 0 || top > innerHeight * .7) $('#produkti').scrollIntoView({behavior: 'smooth', block: 'start'});
  }
}
function more(){
  const grid = $('#cg-grid');
  const from = shown;
  shown = Math.min(list.length, shown + PAGE);
  const plain = !state.q && !activeCount() && !state.collection && !state.favOnly && state.sort === 'recommended';
  let html = '';
  for(let i = from; i < shown; i++){
    html += card(list[i]);
    // една колекция като редакционна вложка след всеки 12 — само в спокойния изглед
    if(plain && (i + 1) % 12 === 8 && data.collections.length){
      html += featureTile(data.collections[Math.floor(i / 12) % data.collections.length]);
    }
  }
  grid.insertAdjacentHTML('beforeend', html);
  $('#cg-sentinel').hidden = shown >= list.length;
}
function empty(){
  const box = $('#cg-empty');
  box.hidden = list.length > 0;
  if(list.length) return;
  const popular = data.groups.slice(0, 5);
  box.innerHTML = `<h3>${text(state.favOnly ? t('Още нямате любими') : t('Нищо не отговаря на избора'))}</h3>
    <p>${text(state.favOnly ? t('Натиснете сърцето на продукт, за да го запазите тук.') : state.q ? t('Опитайте с по-обща дума — „маса“ вместо „маса за кафе черна“ — или махнете някой филтър.') : t('Махнете някой филтър или започнете отначало.'))}</p>
    <ul>${popular.map(g => `<li><button type="button" class="cg-chip is-clear" data-room="${g.id}">${text(g.name)}</button></li>`).join('')}</ul>
    <button type="button" class="cg-btn" data-clear-all>${t('Покажи всички продукти')}</button>`;
}
function renderChips(){
  const chips = [];
  const add = (label, clear) => chips.push({label, clear});
  if(state.q) add(`„${state.q}“`, () => { state.q = ''; $('#cg-q').value = ''; });
  if(state.collection) add(data.collectionById[state.collection]?.title, () => { state.collection = ''; });
  if(state.favOnly) add(t('Любими'), () => { state.favOnly = false; });
  if(state.group) add(state.sub || data.groupName[state.group], () => { state.group = ''; state.sub = ''; });
  if(state.priceMin !== '' || state.priceMax !== '') add(`${state.priceMin || 0}–${state.priceMax || '∞'} €`, () => { state.priceMin = state.priceMax = ''; });
  if(state.maxW !== '' || state.maxD !== '' || state.maxH !== '')
    add(t('до {ш}×{д}×{в} см', {ш: state.maxW || '—', д: state.maxD || '—', в: state.maxH || '—'}), () => { state.maxW = state.maxD = state.maxH = ''; });
  if(state.verified) add(t('Размери от магазина'), () => { state.verified = false; });
  const names = {colours: Object.fromEntries(products.flatMap(p => p.colours || []).map(c => [c.id, c.name])),
                 materials: Object.fromEntries(products.flatMap(p => p.materials || []).map(m => [m.id, m.name])),
                 styles: Object.fromEntries(Object.entries(STYLE_NAMES).map(([k, v]) => [k, t(v)])),
                 rooms: Object.fromEntries(Object.entries(ROOM_NAMES).map(([k, v]) => [k, t(v)]))};
  for(const key of ['colours', 'materials', 'styles', 'rooms', 'shops', 'brands']){
    state[key].forEach(v => add(names[key]?.[v] || v, () => state[key].delete(v)));
  }
  const box = $('#cg-chips');
  box.innerHTML = chips.map((c, i) => `<button type="button" class="cg-chip" data-chip="${i}" aria-label="${text(t('Махни филтъра {ф}', {ф: c.label}))}">${text(c.label)}</button>`).join('')
    + (chips.length > 1 ? `<button type="button" class="cg-chip is-clear" data-clear-all>${t('Изчисти всички')}</button>` : '');
  box._chips = chips;
}
function renderRooms(){
  const ul = $('#cg-rooms');
  const all = `<li><button type="button" data-room="" aria-pressed="${!state.group && !state.collection && !state.favOnly}">${t('Всичко')} <small>${products.length}</small></button></li>`;
  ul.innerHTML = all + data.groups.map(g => `<li><button type="button" data-room="${g.id}" aria-pressed="${state.group === g.id}">${text(g.name)} <small>${g.count}</small></button></li>`).join('');
}
function renderCollections(){
  // първата е голяма (2×2); последната се разширява, ако редът иначе остава с празно място
  const wideLast = (data.collections.length + 3) % 2 === 1;
  $('#cg-collections').innerHTML = data.collections.map((c, i) => `
    <button type="button" class="cg-colcard${wideLast && i === data.collections.length - 1 && i ? ' is-wide' : ''}" data-collection="${text(c.id)}" aria-pressed="${state.collection === c.id}">
      <img src="${text(c.image)}-960.webp" srcset="${text(c.image)}-960.webp 960w, ${text(c.image)}-1600.webp 1600w" sizes="(max-width: 640px) 82vw, 50vw" alt="" loading="lazy" decoding="async">
      <em>${text(c.eyebrow)}</em><b>${text(c.title)}</b><p>${text(c.text)}</p>
      <small>${text(t('{брой} предмета · {сума}', {брой: c.items.length, сума: euro(c.total, 0)}))}</small>
    </button>`).join('');
}

/* ---------------------------------------------------------------- адресът */
const SETS = ['shops', 'brands', 'colours', 'materials', 'styles', 'rooms'];
const PLAIN = ['q', 'group', 'sub', 'collection', 'sort', 'priceMin', 'priceMax', 'maxW', 'maxD', 'maxH'];
function writeUrl(){
  const u = new URLSearchParams();
  PLAIN.forEach(k => { if(state[k] !== '' && !(k === 'sort' && state[k] === 'recommended')) u.set(k, state[k]); });
  SETS.forEach(k => { if(state[k].size) u.set(k, [...state[k]].join(',')); });
  if(state.verified) u.set('verified', '1');
  if(state.favOnly) u.set('fav', '1');
  const hash = location.hash.startsWith('#p=') ? location.hash : '';
  history.replaceState(null, '', location.pathname + (u.toString() ? '?' + u : '') + hash);
}
function readUrl(){
  const u = new URLSearchParams(location.search);
  PLAIN.forEach(k => { if(u.has(k)) state[k] = u.get(k); });
  SETS.forEach(k => { if(u.get(k)) state[k] = new Set(u.get(k).split(',')); });
  state.verified = u.get('verified') === '1';
  state.favOnly = u.get('fav') === '1';
  if(!SORTS[state.sort]) state.sort = 'recommended';
  $('#cg-q').value = state.q;
  $('#cg-sort').value = state.sort;
}

/* ---------------------------------------------------------------- предложенията */
let suggestIndex = -1, typing = null;
function history_(){ try{ return JSON.parse(prefs.get(HISTORY_KEY) || '[]'); }catch{ return []; } }
function remember(q){
  if(!q || q.length < 2) return;
  prefs.set(HISTORY_KEY, JSON.stringify([q, ...history_().filter(x => x !== q)].slice(0, 6)));
}
function suggest(){
  const box = $('#cg-suggest'), input = $('#cg-q');
  const q = norm(input.value);
  let html = '';
  if(!q){
    const h = history_();
    if(h.length) html += `<h3>${t('Търсили сте')}</h3><div class="cg-sg-hist">${h.map(x => `<button type="button" data-q="${text(x)}">${text(x)}</button>`).join('')}</div>`;
    html += `<h3>${t('Стаи')}</h3>` + data.groups.slice(0, 6).map(g => `<button type="button" class="cg-sg" role="option" data-room="${g.id}"><span>${text(g.name)}</span><small>${g.count}</small></button>`).join('');
  }else{
    const tokens = q.split(' ');
    const found = products.map(p => [p, score(p, tokens)]).filter(([, s]) => s > 0).sort((a, b) => b[1] - a[1]).slice(0, 6);
    const subs = data.groups.flatMap(g => g.subgroups.map(s => ({g, s}))).filter(({s}) => norm(s.name).includes(q)).slice(0, 3);
    if(subs.length) html += `<h3>${t('Видове')}</h3>` + subs.map(({g, s}) => `<button type="button" class="cg-sg" role="option" data-room="${g.id}" data-sub="${text(s.name)}"><span>${text(s.name)} · ${text(g.name)}</span><small>${s.count}</small></button>`).join('');
    if(found.length) html += `<h3>${t('Продукти')}</h3>` + found.map(([p]) => `<button type="button" class="cg-sg" role="option" data-product="${text(p.id)}">
        ${p.image ? `<img src="${text(img(p, 480))}" alt="" loading="lazy">` : ''}<span>${text(p.name)}</span><small>${price(p)}</small></button>`).join('');
    if(!found.length && !subs.length) html += `<h3>${t('Няма съвпадения за „{q}“', {q: input.value.trim()})}</h3>`;
    else html += `<button type="button" class="cg-sg" role="option" data-all><span><b>${text(t('Всички резултати за „{q}“', {q: input.value.trim()}))}</b></span><small>${products.filter(p => score(p, tokens) > 0).length}</small></button>`;
  }
  box.innerHTML = html;
  box.hidden = !html;
  input.setAttribute('aria-expanded', String(!box.hidden));
  suggestIndex = -1;
}
function closeSuggest(){
  $('#cg-suggest').hidden = true;
  $('#cg-q').setAttribute('aria-expanded', 'false');
}
function runSearch(q){
  state.q = q.trim();
  if(state.q && state.sort === 'recommended') state.sort = 'relevance';
  if(!state.q && state.sort === 'relevance') state.sort = 'recommended';
  $('#cg-sort').value = state.sort;
  remember(state.q);
  closeSuggest();
  apply();
}

/* ---------------------------------------------------------------- любимите */
async function loadFavs(){
  if(me){
    try{ favs = new Set((await api('/api/my/favourites')).items); }catch{ favs = new Set(); }
  }else{
    try{ favs = new Set(JSON.parse(prefs.get(FAV_KEY) || '[]')); }catch{ favs = new Set(); }
  }
  $('[data-cg="fav-count"]').textContent = favs.size;
}
async function toggleFav(id, button){
  const on = !favs.has(id);
  on ? favs.add(id) : favs.delete(id);
  $$(`[data-id="${CSS.escape(id)}"] [data-act="fav"]`).forEach(b => {
    b.setAttribute('aria-pressed', String(on));
    b.classList.toggle('is-on', on);
    if(b.dataset.sheetFav) b.textContent = on ? t('В любими') : t('Добави в любими');
  });
  button?.classList.add('pop');
  setTimeout(() => button?.classList.remove('pop'), 400);
  $('[data-cg="fav-count"]').textContent = favs.size;
  if(me){
    try{
      const reply = await fetch('/api/my/favourites', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({items: [id], on})});
      if(!reply.ok) throw new Error(reply.status);
    }catch{
      toast(t('Любимите не се запазиха — опитайте пак.'));
    }
  }else if(!prefs.set(FAV_KEY, JSON.stringify([...favs]))){
    toast(t('Запазено само за това посещение — влезте в профила или разрешете функционалните бисквитки.'));
  }else{
    toast(on ? t('Добавено в любими') : t('Махнато от любими'));
  }
  if(state.favOnly) apply({keepScroll: true});
}

/* ---------------------------------------------------------------- сравнението */
function renderCompareBar(){
  const bar = $('#cg-compare-bar');
  bar.hidden = !compare.size;
  $('[data-cg="compare-count"]').textContent = compare.size;
  $('#cg-compare-thumbs').innerHTML = [...compare].map(id => byId.get(id)).filter(Boolean).map(p => `<li>
    ${p.image ? `<img src="${text(img(p, 480))}" alt="">` : ''}<button type="button" data-uncompare="${text(p.id)}" aria-label="${text(t('Махни {име} от сравнението', {име: p.name}))}">×</button></li>`).join('');
  document.body.style.paddingBottom = compare.size ? '76px' : '';
}
function toggleCompare(id){
  if(compare.has(id)) compare.delete(id);
  else if(compare.size >= COMPARE_MAX){ toast(t('Сравняват се до {брой} продукта наведнъж.', {брой: COMPARE_MAX})); return; }
  else compare.add(id);
  $$(`.cg-card[data-id="${CSS.escape(id)}"] [data-act="compare"]`).forEach(b => {
    b.setAttribute('aria-pressed', String(compare.has(id)));
    b.classList.toggle('is-on', compare.has(id));
  });
  renderCompareBar();
}
function openCompare(){
  const items = [...compare].map(id => byId.get(id)).filter(Boolean);
  const dlg = $('#cg-compare');
  const prices = items.map(p => p.price);
  const minPrice = Math.min(...prices);
  const row = (label, values, {best, raw} = {}) => {
    const same = new Set(values.map(v => raw ? v : String(v))).size === 1;
    return `<tr><th scope="row">${text(label)}</th>${values.map((v, i) => `<td class="${best?.(i) ? 'is-best' : !same ? 'is-diff' : ''}">${raw ? v : text(v)}</td>`).join('')}</tr>`;
  };
  const dimRow = (k, label) => row(label, items.map(p => p.size_mm ? `${cm(p.size_mm[k])} ${t('см')}` : '—'));
  dlg.innerHTML = `<div class="cg-mhead"><h2 id="cg-compare-title">${t('Сравнение')}</h2><button type="button" class="cg-x" data-close aria-label="${text(t('Затвори'))}">×</button></div>
    <div class="cg-mbody"><table class="cg-ctable">
      <thead><tr><th></th>${items.map(p => `<th scope="col"><div class="cg-cprod">${p.image ? `<img src="${text(img(p, 480))}" alt="">` : ''}<b>${text(p.name)}</b>
        <button type="button" data-uncompare="${text(p.id)}">${t('Махни')}</button></div></th>`).join('')}</tr></thead>
      <tbody>
        ${row(t('Цена'), items.map(p => price(p)), {best: i => prices[i] === minPrice && items.length > 1})}
        ${row(t('Вид'), items.map(p => p.subgroup || p.category_name))}
        ${dimRow(0, t('Ширина'))}${dimRow(1, t('Дълбочина'))}${dimRow(2, t('Височина'))}
        ${row(t('Размерите'), items.map(p => p.dimensions?.verified ? t('от магазина') : t('оценка')))}
        ${row(t('Материал'), items.map(p => (p.materials || []).map(m => m.name).join(', ') || t('не е посочен')))}
        ${row(t('Цвят'), items.map(p => (p.colours || []).map(c => c.name).join(', ') || t('не е посочен')))}
        ${row(t('Марка'), items.map(p => p.brand || '—'))}
        ${row(t('Магазин'), items.map(p => p.shop))}
        ${row(t('3D модел'), items.map(p => p.model ? t('има — за апартамента') : t('няма')))}
        ${row(t('Цената е от'), items.map(p => day(p.data?.price_checked)))}
        ${row('', items.map(p => `<a class="cg-btn cg-btn-quiet" href="${text(p.url)}" target="_blank" rel="noopener noreferrer">${t('Виж в магазина')} ↗</a>`), {raw: true})}
      </tbody></table>
      <p class="cg-mnote">${text(t('Зеленото е най-ниската цена; синкавото — където продуктите се различават. Цвят и материал са разчетени от имената.'))}</p>
    </div>`;
  if(!dlg.open) dlg.showModal();
}

/* ---------------------------------------------------------------- продуктът */
let sheet3d = null;
function statusList(p){
  const d = p.data || {};
  const rows = [
    ['ok', t('Име, цена и линк — от магазина')],
    p.dimensions?.verified ? ['ok', t('Размерите — {откъде}', {откъде: t(p.dimensions.label)})] : ['est', t('Размерите са оценка по вида — магазинът не ги дава')],
    d.price_outdated ? ['est', t('Цената е проверена преди {дни} дни — може да е остаряла', {дни: d.price_age_days ?? '?'})]
                     : ['ok', t('Цената е проверена на {дата}', {дата: day(d.price_checked)})],
    (p.colours || []).length || (p.materials || []).length ? ['est', t('Цвят и материал — разчетени от името')] : ['no', t('Цвят и материал — не са посочени')],
    p.model ? ['ok', t('3D модел — направен от Dometria по размерите')] : ['no', t('Няма 3D модел')],
    ...(d.missing || []).filter(m => m !== 'model').map(m => ['no', t('Липсва: {поле}', {поле: t(FIELD_NAMES[m] || m)})]),
  ];
  return `<ul class="cg-status">${rows.map(([c, s]) => `<li class="${c}"><i></i>${text(s)}</li>`).join('')}</ul>`;
}
function openProduct(id, {push = true} = {}){
  const p = byId.get(id);
  if(!p) return;
  const dlg = $('#cg-sheet');
  const fav = favs.has(p.id);
  dlg.dataset.id = p.id;
  dlg.innerHTML = `<button type="button" class="cg-x" data-close aria-label="${text(t('Затвори'))}">×</button>
  <div class="cg-sheet-in">
    <div class="cg-gal">
      <div class="cg-gal-tabs" role="tablist" aria-label="${text(t('Изгледи'))}">
        <button type="button" role="tab" data-view="photo" aria-selected="true">${t('Снимка')}</button>
        ${p.model ? `<button type="button" role="tab" data-view="3d" aria-selected="false">${t('3D модел')}</button>
        <button type="button" role="tab" data-view="split" aria-selected="false">${t('Снимка и модел')}</button>` : ''}
      </div>
      <div class="cg-stage" id="cg-stage">${p.image ? `<img src="${text(img(p, 900))}" alt="${text(p.name)}">` : `<span class="cg-3d-load">${t('Без снимка')}</span>`}</div>
      <p class="cg-gal-foot">${text(p.image ? t('Снимката е от {магазин}. Една на продукт — магазините не позволяват да се взимат повече.', {магазин: p.shop}) : t('Магазинът няма снимка.'))}</p>
    </div>
    <div class="cg-info">
      <div>
        <span class="cg-kind">${text(data.groupName[p.group] || '')} · ${text(p.subgroup || p.category_name)}</span>
        <h2 id="cg-sheet-title">${text(p.name)}</h2>
        <p class="cg-by">${text(p.brand ? t('{марка} · продава {магазин}', {марка: p.brand, магазин: p.shop}) : t('Продава {магазин}', {магазин: p.shop}))}</p>
      </div>
      <div class="cg-pricebox"><b>${price(p)}</b>
        <small>${text(t('цената от сайта на магазина на {дата}', {дата: day(p.data?.price_checked)}))}</small>
        ${p.data?.price_outdated ? `<span class="cg-warn">${t('Може да е остаряла — проверете в магазина')}</span>` : ''}</div>
      <div class="cg-cta">
        <a class="cg-btn" href="${text(p.url)}" target="_blank" rel="noopener noreferrer"><i aria-hidden="true"></i>${t('Виж в магазина')} ↗</a>
        ${p.model ? `<button type="button" class="cg-btn cg-btn-quiet" data-act="add">${t('Добави в апартамента')}</button>` : `<button type="button" class="cg-btn cg-btn-quiet" disabled title="${text(t('Няма 3D модел'))}">${t('Няма 3D модел')}</button>`}
      </div>
      <div class="cg-cta-sub">
        <button type="button" class="cg-btn cg-btn-quiet" data-act="fav" data-sheet-fav="${text(p.id)}" aria-pressed="${fav}">${fav ? t('В любими') : t('Добави в любими')}</button>
        <button type="button" class="cg-btn cg-btn-quiet" data-act="compare" aria-pressed="${compare.has(p.id)}">${t('Сравни')}</button>
      </div>
      <div>
        <h3>${t('Размери')}</h3>
        <dl class="cg-specs">
          ${p.size_mm ? `<div><dt>${t('Ширина')}</dt><dd>${cm(p.size_mm[0])} ${t('см')}</dd></div>
          <div><dt>${t('Дълбочина')}</dt><dd>${cm(p.size_mm[1])} ${t('см')}</dd></div>
          <div><dt>${t('Височина')}</dt><dd>${cm(p.size_mm[2])} ${t('см')}<small>${text(t(p.dimensions?.label || ''))}</small></dd></div>` : `<div><dt>${t('Размери')}</dt><dd>${t('не са посочени')}</dd></div>`}
        </dl>
      </div>
      <div>
        <h3>${t('Подробности')}</h3>
        <dl class="cg-specs">
          <div><dt>${t('Материал')}</dt><dd>${(p.materials || []).length ? `<span class="cg-tags">${p.materials.map(m => `<span class="cg-tag">${text(m.name)}</span>`).join('')}</span><small>${text(t('по думата „{д}“ в името', {д: p.materials.map(m => m.word).join('“, „')}))}</small>` : text(t('не е посочен в името'))}</dd></div>
          <div><dt>${t('Цвят')}</dt><dd>${(p.colours || []).length ? `<span class="cg-tags">${p.colours.map(c => `<span class="cg-tag">${text(c.name)}</span>`).join('')}</span>` : text(t('не е посочен в името'))}</dd></div>
          <div><dt>${t('Стил')}</dt><dd>${text((p.styles || []).map(s => t(STYLE_NAMES[s] || s)).join(', ') || '—')}</dd></div>
          <div><dt>${t('За стая')}</dt><dd>${text((p.rooms || []).map(r => t(ROOM_NAMES[r] || r)).join(', ') || '—')}</dd></div>
          <div><dt>${t('Тегло, монтаж')}</dt><dd>${t('не са в данните — вижте страницата на магазина')}</dd></div>
        </dl>
      </div>
      <div><h3>${t('Откъде са данните')}</h3>${statusList(p)}</div>
    </div>
  </div>`;
  if(!dlg.open) dlg.showModal();
  dlg.scrollTop = 0;
  if(push && location.hash !== '#p=' + p.id) history.pushState(null, '', location.pathname + location.search + '#p=' + encodeURIComponent(p.id));
  dlg.querySelector('.cg-gal-tabs').addEventListener('click', event => {
    const tab = event.target.closest('[data-view]');
    if(tab) showView(p, tab.dataset.view);
  });
}
async function showView(p, view){
  $$('#cg-sheet [data-view]').forEach(b => b.setAttribute('aria-selected', String(b.dataset.view === view)));
  sheet3d?.dispose();
  sheet3d = null;
  const stage = $('#cg-stage');
  const photoHtml = p.image ? `<img src="${text(img(p, 900))}" alt="${text(p.name)}">` : '';
  if(view === 'photo'){ stage.innerHTML = photoHtml; return; }
  const holder = `<div class="cg-3d"><span class="cg-3d-load">${t('Зарежда 3D модела…')}</span></div>`;
  stage.innerHTML = view === 'split'
    ? `<div class="cg-split"><div><small>${t('Снимка от магазина')}</small>${photoHtml}</div><div><small>${t('3D модел на Dometria')}</small>${holder}</div></div>`
    : holder;
  try{
    const {mount} = await import('./catalog-3d.js');
    sheet3d = await mount(stage.querySelector('.cg-3d'), p, {t, cm, lean: view === 'split'});
  }catch(error){
    stage.querySelector('.cg-3d').innerHTML = `<span class="cg-3d-load">${t('3D моделът не се зареди — опитайте пак.')}</span>`;
    console.error(error);
  }
}
function closeSheet(){
  const dlg = $('#cg-sheet');
  sheet3d?.dispose();
  sheet3d = null;
  if(dlg.open) dlg.close();
  if(location.hash.startsWith('#p=')) history.replaceState(null, '', location.pathname + location.search);
}

/* ---------------------------------------------------------------- добави в апартамента */
async function openAdd(id){
  const p = byId.get(id);
  if(!p) return;
  const dlg = $('#cg-add');
  if(!p.model){
    toast(t('Този продукт още няма 3D модел и не може да се постави.'));
    return;
  }
  let plans = [];
  if(me){
    try{ plans = ((await api('/api/my/plans')).plans || []).filter(x => x.stage === 'готово' && x.result); }catch{ plans = []; }
  }
  const target = plans.length ? plans[0].id : 'demo';
  dlg.innerHTML = `<div class="cg-mhead"><h2 id="cg-add-title">${t('Добави в апартамента')}</h2><button type="button" class="cg-x" data-close aria-label="${text(t('Затвори'))}">×</button></div>
    <form class="cg-mbody cg-addform" method="dialog">
      <p class="cg-addinfo"><b>${text(p.name)}</b> — ${text(dims(p))}. ${text(t('Поставя се в истинските си размери, а сумата за обзавеждането се смята наново.'))}</p>
      <fieldset><legend>${t('Кой апартамент')}</legend>
        ${plans.map((x, i) => `<label class="cg-choice"><input type="radio" name="target" value="${text(x.id)}"${i ? '' : ' checked'}><span>${text(x.name || t('Моят план'))}</span><small>${text(x.result?.area_m2 ? number(x.result.area_m2, 1) + ' м²' : '')}</small></label>`).join('')}
        <label class="cg-choice"><input type="radio" name="target" value="demo"${plans.length ? '' : ' checked'}><span>${t('Примерният апартамент')}</span><small>81,48 м²</small></label>
        ${me ? '' : `<p class="cg-hint">${t('Влезте в профила си, за да го поставите във вашия апартамент.')}</p>`}
      </fieldset>
      <fieldset><legend>${t('Коя стая')}</legend><select name="room" aria-label="${text(t('Коя стая'))}"><option>${t('Зарежда…')}</option></select></fieldset>
      <button type="submit" class="cg-btn" value="go"><i aria-hidden="true"></i>${t('Покажи в 3D')}</button>
      <p class="cg-hint">${text(t('3D огледът е за компютър. Моделът е на Dometria, в размерите от магазина.'))}</p>
    </form>`;
  const form = dlg.querySelector('form');
  const loadRooms = async planId => {
    const select = form.room;
    select.innerHTML = `<option>${t('Зарежда…')}</option>`;
    try{
      // своят план — през API: /plans/… е на таблото (друг поддомейн) и не се чете оттук
      const model = await api(planId === 'demo' ? '/demo/model.json' : `/api/my/plans/${planId}/rooms`);
      const rooms = (model.rooms || []).filter(r => r.id && r.name);
      const wanted = (p.rooms || []).map(r => ({living: /дневна|хол|living/i, bedroom: /спалня|bed/i, kitchen: /кухня|kitchen/i,
        bathroom: /баня|санузел|тоалетна|bath/i, hallway: /антре|коридор|hall/i, kids: /детск|kids/i})[r]).filter(Boolean);
      const best = rooms.find(r => wanted.some(rx => rx.test(r.name)));
      select.innerHTML = rooms.map(r => `<option value="${text(r.id)}"${best && r.id === best.id ? ' selected' : ''}>${text(t(r.name))}${r.area_m2 ? ` · ${number(r.area_m2, 1)} м²` : ''}</option>`).join('');
    }catch{
      select.innerHTML = `<option value="">${t('Стаите не се заредиха')}</option>`;
    }
  };
  form.addEventListener('change', event => { if(event.target.name === 'target') loadRooms(event.target.value); });
  form.addEventListener('submit', event => {
    event.preventDefault();
    const planId = form.target.value, room = form.room.value;
    const query = `add=${encodeURIComponent(p.id)}${room ? '&room=' + encodeURIComponent(room) : ''}`;
    location.assign(planId === 'demo' ? `/demo/viewer.html?${query}` : `/upload#3d/${planId}?${query}`);
  });
  if(!dlg.open) dlg.showModal();
  loadRooms(target);
}

/* ---------------------------------------------------------------- събитията */
function wire(){
  const input = $('#cg-q'), clear = $('.cg-q-clear');
  input.addEventListener('input', () => {
    clear.hidden = !input.value;
    clearTimeout(typing);
    typing = setTimeout(suggest, 120);
  });
  input.addEventListener('focus', suggest);
  input.addEventListener('keydown', event => {
    const opts = $$('#cg-suggest [role="option"]');
    if(event.key === 'ArrowDown' || event.key === 'ArrowUp'){
      event.preventDefault();
      if(!opts.length) return;
      suggestIndex = (suggestIndex + (event.key === 'ArrowDown' ? 1 : -1) + opts.length) % opts.length;
      opts.forEach((o, i) => o.setAttribute('aria-selected', String(i === suggestIndex)));
      opts[suggestIndex].scrollIntoView({block: 'nearest'});
    }else if(event.key === 'Enter'){
      event.preventDefault();
      if(suggestIndex >= 0 && opts[suggestIndex]) opts[suggestIndex].click();
      else runSearch(input.value);
    }else if(event.key === 'Escape'){
      closeSuggest();
    }
  });
  clear.addEventListener('click', () => { input.value = ''; clear.hidden = true; runSearch(''); input.focus(); });
  document.addEventListener('click', event => {
    if(!event.target.closest('.cg-search')) closeSuggest();
  });
  $('#cg-suggest').addEventListener('click', event => {
    const b = event.target.closest('button');
    if(!b) return;
    if(b.dataset.q != null){ input.value = b.dataset.q; clear.hidden = false; runSearch(b.dataset.q); }
    else if(b.dataset.product){ remember(input.value.trim()); closeSuggest(); openProduct(b.dataset.product); }
    else if(b.dataset.room != null){ state.group = b.dataset.room; state.sub = b.dataset.sub || ''; input.value = ''; state.q = ''; closeSuggest(); apply(); }
    else if(b.hasAttribute('data-all')) runSearch(input.value);
  });

  $('#cg-sort').addEventListener('change', event => { state.sort = event.target.value; apply({keepScroll: true}); });
  $('.cg-fav-toggle').addEventListener('click', () => { state.favOnly = !state.favOnly; $('.cg-fav-toggle').setAttribute('aria-pressed', String(state.favOnly)); apply(); });

  // филтрите — промяна веднага; числата — след кратка пауза
  const filters = $('#cg-filters');
  let numberTimer = null;
  filters.addEventListener('change', event => {
    const el = event.target, f = el.dataset.f;
    if(!f) return;
    if(f === 'group'){ state.group = el.value; state.sub = ''; }
    else if(f === 'sub'){ state.group = el.dataset.group; state.sub = el.value; }
    else if(f === 'verified') state.verified = el.checked;
    else if(state[f] instanceof Set){ el.checked ? state[f].add(el.value) : state[f].delete(el.value); }
    else return;
    apply({keepScroll: true});
  });
  filters.addEventListener('input', event => {
    const el = event.target, f = el.dataset.f;
    if(!['priceMin', 'priceMax', 'maxW', 'maxD', 'maxH'].includes(f)) return;
    state[f] = el.value === '' ? '' : String(Math.max(0, Number(el.value)));
    clearTimeout(numberTimer);
    numberTimer = setTimeout(() => {
      const focused = document.activeElement?.dataset?.f;
      apply({keepScroll: true});
      if(focused) $(`#cg-filters [data-f="${focused}"]`)?.focus();
    }, 450);
  });
  filters.addEventListener('click', event => {
    const sw = event.target.closest('.cg-swatch');
    if(sw){ state.colours.has(sw.value) ? state.colours.delete(sw.value) : state.colours.add(sw.value); apply({keepScroll: true}); }
  });
  const openFilters = open => {
    filters.classList.toggle('open', open);
    $('.cg-filter-open').setAttribute('aria-expanded', String(open));
    let scrim = $('.cg-scrim');
    if(open && !scrim){
      scrim = Object.assign(document.createElement('div'), {className: 'cg-scrim'});
      scrim.addEventListener('click', () => openFilters(false));
      document.body.append(scrim);
    }else if(!open) scrim?.remove();
    if(open) filters.querySelector('.cg-filters-close').focus();
  };
  $('.cg-filter-open').addEventListener('click', () => openFilters(true));
  filters.addEventListener('click', event => {
    if(event.target.closest('.cg-filters-close, [data-close-filters]')) openFilters(false);
  });
  document.addEventListener('keydown', event => { if(event.key === 'Escape' && filters.classList.contains('open')) openFilters(false); });

  document.addEventListener('click', event => {
    const t_ = event.target;
    if(t_.closest('[data-clear-all]')){
      Object.assign(state, {q: '', group: '', sub: '', collection: '', favOnly: false, priceMin: '', priceMax: '', maxW: '', maxD: '', maxH: '', verified: false});
      SETS.forEach(k => state[k].clear());
      if(state.sort === 'relevance') state.sort = 'recommended';
      $('#cg-q').value = '';
      $('#cg-sort').value = state.sort;
      $('.cg-fav-toggle').setAttribute('aria-pressed', 'false');
      return apply();
    }
    const chip = t_.closest('[data-chip]');
    if(chip){ $('#cg-chips')._chips[Number(chip.dataset.chip)]?.clear(); return apply({keepScroll: true}); }
    const room = t_.closest('[data-room]');
    if(room && !room.closest('#cg-suggest')){
      state.group = room.dataset.room; state.sub = ''; state.collection = ''; state.favOnly = false;
      $('.cg-fav-toggle').setAttribute('aria-pressed', 'false');
      return apply();
    }
    const col = t_.closest('[data-collection]');
    if(col){
      state.collection = state.collection === col.dataset.collection ? '' : col.dataset.collection;
      state.group = state.sub = '';
      renderCollections();
      return apply();
    }
    const uncmp = t_.closest('[data-uncompare]');
    if(uncmp){
      toggleCompare(uncmp.dataset.uncompare);
      if($('#cg-compare').open) compare.size ? openCompare() : $('#cg-compare').close();
      return;
    }
    if(t_.closest('[data-compare-open]')) return openCompare();
    if(t_.closest('[data-compare-clear]')){ [...compare].forEach(id => toggleCompare(id)); return; }
    const host = t_.closest('[data-id]');          // картата или отвореният продукт
    const id = host?.dataset?.id || '';
    const act = t_.closest('[data-act]');
    if(act && id){
      if(act.dataset.act === 'fav') return toggleFav(id, act);
      if(act.dataset.act === 'compare'){ toggleCompare(id); act.setAttribute('aria-pressed', String(compare.has(id))); return; }
      if(act.dataset.act === 'add') return openAdd(id);
    }
    if(t_.closest('[data-open]') && id) return openProduct(id);
    if(t_.closest('[data-close]')){
      const dlg = t_.closest('dialog');
      if(dlg?.id === 'cg-sheet') closeSheet(); else dlg?.close();
    }
  });
  // клик извън съдържанието на прозореца го затваря; Esc — също (без история)
  $$('dialog').forEach(dlg => {
    dlg.addEventListener('click', event => { if(event.target === dlg){ dlg.id === 'cg-sheet' ? closeSheet() : dlg.close(); } });
    dlg.addEventListener('cancel', event => { if(dlg.id === 'cg-sheet'){ event.preventDefault(); closeSheet(); } });
  });
  addEventListener('popstate', () => {
    const id = location.hash.startsWith('#p=') ? decodeURIComponent(location.hash.slice(3)) : '';
    if(id) openProduct(id, {push: false}); else if($('#cg-sheet').open){ sheet3d?.dispose(); $('#cg-sheet').close(); }
  });

  new IntersectionObserver(entries => { if(entries.some(e => e.isIntersecting) && shown < list.length) more(); },
                           {rootMargin: '800px 0px'}).observe($('#cg-sentinel'));
}

/* ---------------------------------------------------------------- начало */
function skeleton(){
  $('#cg-grid').innerHTML = Array.from({length: 8}, () => '<div><div class="cg-skel"></div><div class="cg-skel-l"></div></div>').join('');
}
async function start(){
  skeleton();
  wire();
  try{
    [data, me] = await Promise.all([api('/api/catalogue'), api('/api/auth/me').then(r => r.user || null).catch(() => null)]);
  }catch{
    $('#cg-grid').innerHTML = `<p class="cg-empty">${t('Каталогът не се зареди. Опитайте след малко.')}</p>`;
    return;
  }
  products = data.products;
  products.forEach(p => { byId.set(p.id, p); });
  data.groupName = Object.fromEntries(data.groups.map(g => [g.id, g.name]));
  data.collectionById = Object.fromEntries(data.collections.map(c => [c.id, c]));
  products.forEach(p => { p._index = indexOf(p); });
  $$('[data-cg="products"]').forEach(el => { el.textContent = products.length; });
  $$('[data-cg="shops"]').forEach(el => { el.textContent = new Set(products.map(p => p.shop)).size; });
  await loadFavs();
  readUrl();
  $('.cg-fav-toggle').setAttribute('aria-pressed', String(state.favOnly));
  renderCollections();
  apply({keepScroll: true});
  if(location.hash.startsWith('#p=')) openProduct(decodeURIComponent(location.hash.slice(3)), {push: false});
}
start();

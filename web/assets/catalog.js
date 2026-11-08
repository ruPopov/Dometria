/* Каталогът: всички потвърдени продукти от /api/catalogue.
   52-та вида са събрани в стаи (Хол, Баня…) — избира се стая, после вид.
   Търсенето, стилът, магазинът и подредбата се пазят в адреса — връзката
   към „само мивките от Home Max" може да се прати. Докато зарежда — сиви
   карти; без резултат или при грешка — какво може да се направи. */
import {photo} from './photo.js';
import {$, api, euro, reducedMotion, t, text} from './site.js';

/* Стаите — в реда, в който се обзавежда жилище; видовете вътре — от
   главното към дребното. Вид, който го няма тук, отива в „Друго". */
/* търсенето не изпраща формата (Enter) — филтрира на място; CSP не пуска onsubmit в HTML */
document.getElementById('filters')?.addEventListener('submit', event => event.preventDefault());

const GROUPS = [
  {id: 'living', name: t('Хол'), kinds: ['sofa', 'armchair', 'ottoman', 'coffee_table', 'side_table', 'tv_stand', 'tv', 'cabinet', 'desk']},
  {id: 'bedroom', name: t('Спалня'), kinds: ['bed', 'nightstand', 'wardrobe']},
  {id: 'kitchen', name: t('Кухня и трапезария'), kinds: ['dining_table', 'chair', 'bar_stool', 'kitchen_run', 'kitchen_upper',
    'kitchen_sink', 'faucet', 'stove', 'fridge', 'hood']},
  {id: 'bath', name: t('Баня'), kinds: ['bathtub', 'shower', 'shower_screen', 'shower_set', 'sink', 'basin_faucet', 'vanity',
    'bath_cabinet', 'toilet', 'towel_rail', 'washer']},
  {id: 'hall', name: t('Антре'), kinds: ['shoe_rack', 'coat_rack', 'mirror']},
  {id: 'light', name: t('Осветление'), kinds: ['ceiling_lamp', 'floor_lamp', 'sconce', 'downlight']},
  {id: 'decor', name: t('Текстил и декорация'), kinds: ['rug', 'curtain', 'blind', 'cushion', 'throw', 'vase', 'wall_art',
    'plant', 'plant_small', 'bowl', 'tray', 'books']},
  {id: 'other', name: t('Друго'), kinds: []},
];
const GROUP_OF = {}, KIND_ORDER = {};
GROUPS.forEach((g, gi) => g.kinds.forEach((k, ki) => { GROUP_OF[k] = g.id; KIND_ORDER[k] = gi * 100 + ki; }));

const SIZE_FROM = {
  'страница': t('по таблицата на магазина'),
  'описание': t('по описанието на магазина'),
  'име': t('по името на продукта'),
  'оценка': t('оценка'),
};
const cm = mm => Math.round(mm / 10);
/* „bauhaus.bg" и „Bauhaus" са един магазин */
const shopName = s => { s = s.replace(/\.bg$/i, ''); return s === s.toLowerCase() ? s[0].toUpperCase() + s.slice(1) : s; };

let products = [], categories = {};
const state = {q: '', group: '', kind: '', style: '', shop: '', sort: ''};
const grid = $('#grid');

/* level — нивото на заглавието; kind — дали да пише вида (в групите по вид го има отгоре) */
function card(p, level = 2, kind = true){
  const [w, d, h] = p.size_mm;
  const guess = p.size_from === 'оценка';
  const picture = p.image
    ? `<div class="pcard-img"><img src="${text(photo(p.image))}" alt="" loading="lazy" decoding="async"></div>`
    : `<div class="pcard-img is-missing" data-label="${text(t('Няма снимка'))}"></div>`;
  return `<li><a class="pcard" href="${text(p.url)}" target="_blank" rel="noopener noreferrer">
    ${picture}
    <div class="pcard-body">
      ${kind ? `<small>${text(p.category_name)}</small>` : ''}
      <h${level} class="pcard-name">${text(p.name)}</h${level}>
      <p class="pcard-dims"${guess ? ` title="${text(t('Размерите са оценка'))}"` : ''}>${guess ? '≈ ' : ''}${cm(w)} × ${cm(d)} × ${cm(h)} ${t('см')}<span class="sr-only">, ${text(SIZE_FROM[p.size_from] || t('по магазина'))}</span></p>
      <div class="pcard-foot">
        <b class="price">${euro(p.price, p.price % 1 ? 2 : 0)}</b>
        <span class="pcard-shop">${text(p.shopName)}<svg aria-hidden="true"><use href="/assets/icons.svg#external"/></svg></span>
      </div>
    </div><span class="sr-only">(${text(t('отваря се в нов раздел'))})</span></a></li>`;
}

function emptyState(title, body, action){
  return `<div class="empty-state"><b>${text(title)}</b><p>${text(body)}</p>${action}</div>`;
}

/* Групи по вид — заглавие с брой и черта, под него картите; items са вече подредени по вид */
function byKind(items, level){
  return [...new Set(items.map(p => p.category))].map(kind => {
    const list = items.filter(p => p.category === kind);
    return `<div class="cat-kind"><h${level} class="cat-kind-title">${text(categories[kind])} <span>${list.length}</span></h${level}>
      <ul class="catalog-grid">${list.map(p => card(p, level + 1, false)).join('')}</ul></div>`;
  }).join('');
}

/* Всичко без стаята и вида — по него се броят стаите и видовете в чиповете */
function matchesBase(p){
  const terms = state.q.toLowerCase().split(/\s+/).filter(Boolean);
  return terms.every(term => p.haystack.includes(term)) &&
    (!state.style || p.styles.includes(state.style)) && (!state.shop || p.shopName === state.shop);
}

function chip(cls, attr, value, label, n, pressed){
  return `<button class="${cls}" type="button" ${attr}="${text(value)}" aria-pressed="${pressed}"${n || pressed ? '' : ' disabled'}>`
    + `${text(label)}<span>${n}</span></button>`;
}

/* На телефона редовете се превъртат настрани — избраното да се вижда */
function revealPressed(row){
  const on = row.querySelector('[aria-pressed="true"]');
  if(!on || row.hidden) return;
  const r = row.getBoundingClientRect(), b = on.getBoundingClientRect();
  if(b.left < r.left || b.right > r.right) row.scrollLeft += b.left - r.left - (r.width - b.width) / 2;
}

function renderChips(base){
  const count = id => base.filter(p => p.group === id).length;
  $('#groups').innerHTML = chip('cat-tab', 'data-group', '', t('Всички'), base.length, !state.group)
    + GROUPS.filter(g => products.some(p => p.group === g.id))
      .map(g => chip('cat-tab', 'data-group', g.id, g.name, count(g.id), state.group === g.id)).join('');

  const group = GROUPS.find(g => g.id === state.group);
  $('#kinds').hidden = !group;
  if(!group) return;
  const inGroup = base.filter(p => p.group === group.id);
  const kinds = [...new Set(products.filter(p => p.group === group.id).map(p => p.category))]
    .sort((a, b) => (KIND_ORDER[a] ?? 1e4) - (KIND_ORDER[b] ?? 1e4) || categories[a].localeCompare(categories[b]));
  $('#kinds').innerHTML = chip('cat-chip', 'data-kind', '', t('Всички'), inGroup.length, !state.kind)
    + kinds.map(k => chip('cat-chip', 'data-kind', k, categories[k], inGroup.filter(p => p.category === k).length,
      state.kind === k)).join('');
}

function apply(){
  const base = products.filter(matchesBase);
  const shown = base.filter(p => (!state.group || p.group === state.group) && (!state.kind || p.category === state.kind));
  if(state.sort === 'price') shown.sort((a, b) => a.price - b.price);
  if(state.sort === '-price') shown.sort((a, b) => b.price - a.price);
  renderChips(base);
  revealPressed($('#groups'));
  revealPressed($('#kinds'));

  if(!shown.length){
    grid.innerHTML = emptyState(t('Няма продукт по тези филтри'), t('Опитайте с друга дума или махнете някой от филтрите.'),
      `<button class="btn btn-secondary" type="button" data-clear>${text(t('Изчисти филтрите'))}</button>`);
  }else if(!state.group && !state.sort){
    /* всички стаи: раздел за всяка, в него — групи по вид */
    grid.innerHTML = GROUPS.map(g => {
      const items = shown.filter(p => p.group === g.id);
      return items.length ? `<section class="cat-section" aria-labelledby="g-${g.id}">
        <h2 class="cat-room" id="g-${g.id}">${text(g.name)} <span>${text(t('{общо} продукта', {общо: items.length}))}</span></h2>
        ${byKind(items, 3)}</section>` : '';
    }).join('');
  }else if(!state.kind && !state.sort){
    grid.innerHTML = byKind(shown, 2);                       // една стая — групи по вид
  }else{
    grid.innerHTML = `<ul class="catalog-grid">${shown.map(p => card(p, 2, !state.kind)).join('')}</ul>`;
  }
  $('#count').textContent = shown.length === products.length
    ? t('{общо} продукта', {общо: products.length})
    : t('{брой} от {общо} продукта', {брой: shown.length, общо: products.length});
  $('#clear').hidden = !Object.entries(state).some(([key, value]) => value && key !== 'sort');

  const params = new URLSearchParams();
  Object.entries(state).forEach(([key, value]) => { if(value) params.set(key, value); });
  history.replaceState(null, '', params.toString() ? '?' + params : location.pathname);
}

/* След смяна на стаята — към началото на списъка, ако е превъртян под него */
function toResults(){
  const bar = $('.cat-bar');
  const top = $('.cat-status').getBoundingClientRect().top + scrollY - bar.offsetHeight - parseFloat(getComputedStyle(bar).top);
  if(scrollY > top) scrollTo({top, behavior: reducedMotion() ? 'auto' : 'smooth'});
}

function clear(){
  Object.keys(state).forEach(key => { if(key !== 'sort') state[key] = ''; });
  ['q', 'style', 'shop'].forEach(id => { $('#' + id).value = ''; });
  apply();
  $('#q').focus();
}

async function main(){
  let data;
  try{
    data = await api('/api/catalogue');
  }catch(error){
    $('#count').textContent = '';
    grid.innerHTML = emptyState(t('Каталогът не се зареди'), error.message,
      `<button class="btn btn-secondary" type="button" data-retry>${text(t('Опитай пак'))}</button>`);
    grid.querySelector('.empty-state').classList.add('is-error');
    grid.removeAttribute('aria-busy');
    return;
  }
  categories = data.categories;
  products = data.products.map(p => {
    const group = GROUP_OF[p.category] || 'other';
    const shop = shopName(p.shop);
    return {...p, group, shopName: shop,
            haystack: [p.name, p.category_name, GROUPS.find(g => g.id === group).name, shop].join(' ').toLowerCase()};
  }).sort((a, b) => (KIND_ORDER[a.category] ?? 1e4) - (KIND_ORDER[b.category] ?? 1e4) ||
                    a.category_name.localeCompare(b.category_name) || a.price - b.price);

  const shops = [...new Set(products.map(p => p.shopName))].sort((a, b) => a.localeCompare(b));
  $('#shop').insertAdjacentHTML('beforeend', shops.map(s => `<option>${text(s)}</option>`).join(''));

  const params = new URLSearchParams(location.search);
  Object.keys(state).forEach(key => { state[key] = (params.get(key) || '').trim(); });
  if(params.get('category') && !state.kind) state.kind = params.get('category');      // старите връзки ?category=sofa
  if(state.kind) state.group = products.find(p => p.category === state.kind)?.group || '';
  if(!GROUPS.some(g => g.id === state.group)) state.group = state.kind = '';
  ['q', 'style', 'shop', 'sort'].forEach(id => {
    const field = $('#' + id);
    field.value = state[id];
    if(field.value !== state[id]) state[id] = field.value = '';                       // непознат стил/магазин в адреса
    field.addEventListener(id === 'q' ? 'input' : 'change', () => { state[id] = field.value.trim(); apply(); });
  });
  grid.removeAttribute('aria-busy');
  apply();
}

$('#groups').addEventListener('click', event => {
  const button = event.target.closest('[data-group]');
  if(!button || button.dataset.group === state.group) return;
  state.group = button.dataset.group;
  state.kind = '';
  apply();
  toResults();
});
$('#kinds').addEventListener('click', event => {
  const button = event.target.closest('[data-kind]');
  if(!button || button.dataset.kind === state.kind) return;
  state.kind = button.dataset.kind;
  apply();
  toResults();
});
$('#clear').addEventListener('click', clear);
grid.addEventListener('click', event => {
  if(event.target.closest('[data-clear]')) clear();
  if(event.target.closest('[data-retry]')) location.reload();
});
grid.addEventListener('error', event => {          // снимка, която не се зареди — надпис вместо счупена картинка
  if(event.target.tagName !== 'IMG') return;
  const box = event.target.parentElement;
  box.classList.add('is-missing');
  box.dataset.label = t('Няма снимка');
  event.target.remove();
}, true);
main();

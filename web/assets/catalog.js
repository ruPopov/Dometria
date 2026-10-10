/* Каталогът: всички потвърдени продукти от /api/catalogue, с филтри.
   Филтрите се пазят в адреса — връзката към „само диваните от JYSK"
   може да се прати. Докато зарежда — сиви карти; без резултат или при
   грешка — какво може да се направи. */
import {$, api, euro, t, text} from './site.js';

const SIZE_FROM = {
  'страница': t('по таблицата на магазина'),
  'описание': t('по описанието на магазина'),
  'име': t('по името на продукта'),
  'оценка': t('оценка'),
};
const STYLE_WORD = {modern: t('Модерен'), nordic: t('Скандинавски'), classic: t('Класически')};
const cm = mm => Math.round(mm / 10);

let products = [];
const fields = ['q', 'category', 'shop', 'style'];
const grid = $('#grid');

function card(p){
  const [w, d, h] = p.size_mm;
  const styles = p.styles.map(s => STYLE_WORD[s] || s).join(', ');
  const picture = p.image
    ? `<div class="img"><img src="${text(p.image)}" alt="${text(p.name)}" loading="lazy" referrerpolicy="no-referrer"></div>`
    : `<div class="img is-missing" data-label="${text(t('Няма снимка'))}"></div>`;
  return `<li><article class="card-product">
    ${picture}
    <div class="body">
      <small>${text(p.category_name)}${styles ? ' · ' + text(styles) : ''}</small>
      <h3>${text(p.name)}</h3>
      <p class="dims">${cm(w)} × ${cm(d)} × ${cm(h)} ${t('см')} · ${text(SIZE_FROM[p.size_from] || t('по магазина'))}</p>
      <div class="row">
        <span class="price">${euro(p.price, p.price % 1 ? 2 : 0)}</span>
        <a class="text-link" href="${text(p.url)}" target="_blank" rel="noopener noreferrer"
           aria-label="${text(t('{име} в {магазин} (нов раздел)', {име: p.name, магазин: p.shop}))}">${text(p.shop)}
          <svg aria-hidden="true"><use href="/assets/icons.svg#external"/></svg></a>
      </div>
    </div></article></li>`;
}

function emptyState(title, body, action){
  return `<li class="empty-state"><b>${text(title)}</b><p>${text(body)}</p>${action}</li>`;
}

function apply(){
  const q = $('#q').value.trim().toLowerCase();
  const category = $('#category').value, shop = $('#shop').value, style = $('#style').value;
  const shown = products.filter(p =>
    (!q || p.name.toLowerCase().includes(q) || p.category_name.toLowerCase().includes(q) || p.shop.toLowerCase().includes(q)) &&
    (!category || p.category === category) && (!shop || p.shop === shop) &&
    (!style || p.styles.includes(style)));
  const filtered = Boolean(q || category || shop || style);
  grid.innerHTML = shown.length ? shown.map(card).join('')
    : emptyState(t('Няма продукт по тези филтри'), t('Опитайте с друга дума или махнете някой от филтрите.'),
                 `<button class="btn btn-secondary" type="button" data-clear>${text(t('Изчисти филтрите'))}</button>`);
  $('#count').textContent = filtered
    ? t('{брой} от {общо} продукта', {брой: shown.length, общо: products.length})
    : t('{общо} продукта', {общо: products.length});
  $('#clear').hidden = !filtered;

  const params = new URLSearchParams();
  fields.forEach(id => { const v = $('#' + id).value.trim(); if(v) params.set(id, v); });
  history.replaceState(null, '', params.toString() ? '?' + params : location.pathname);
}

function clear(){
  fields.forEach(id => { $('#' + id).value = ''; });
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
  products = data.products.sort((a, b) =>
    a.category_name.localeCompare(b.category_name, 'bg') || a.price - b.price);

  const categories = [...new Set(products.map(p => p.category))]
    .sort((a, b) => data.categories[a].localeCompare(data.categories[b], 'bg'));
  $('#category').insertAdjacentHTML('beforeend',
    categories.map(c => `<option value="${text(c)}">${text(data.categories[c])}</option>`).join(''));
  const shops = [...new Set(products.map(p => p.shop))].sort();
  $('#shop').insertAdjacentHTML('beforeend', shops.map(s => `<option>${text(s)}</option>`).join(''));

  const params = new URLSearchParams(location.search);
  fields.forEach(id => { if(params.has(id)) $('#' + id).value = params.get(id); });
  fields.forEach(id => $('#' + id).addEventListener(id === 'q' ? 'input' : 'change', apply));
  grid.removeAttribute('aria-busy');
  apply();
}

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

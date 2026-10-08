/* Каталогът: всички потвърдени продукти от /api/catalogue, с филтри.
   Филтрите се пазят в адреса — връзката към „само диваните от JYSK"
   може да се прати. */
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

function card(p){
  const [w, d, h] = p.size_mm;
  const styles = p.styles.map(s => STYLE_WORD[s] || s).join(', ');
  return `<li><article class="card-product">
    <div class="img">${p.image ? `<img src="${text(p.image)}" alt="${text(p.name)}" loading="lazy" referrerpolicy="no-referrer">` : ''}</div>
    <div class="body">
      <small>${text(p.category_name)}${styles ? ' · ' + text(styles) : ''}</small>
      <h3>${text(p.name)}</h3>
      <p class="dims">${cm(w)} × ${cm(d)} × ${cm(h)} ${t('см')} · ${text(SIZE_FROM[p.size_from] || t('по магазина'))}</p>
      <div class="row">
        <span class="price">${euro(p.price, p.price % 1 ? 2 : 0)}</span>
        <a class="link-arrow" href="${text(p.url)}" target="_blank" rel="noopener noreferrer"
           aria-label="${text(t('{име} в {магазин} (нов раздел)', {име: p.name, магазин: p.shop}))}">${text(p.shop)}
          <svg aria-hidden="true"><use href="/assets/icons.svg#external"/></svg></a>
      </div>
    </div></article></li>`;
}

function apply(){
  const q = $('#q').value.trim().toLowerCase();
  const category = $('#category').value, shop = $('#shop').value, style = $('#style').value;
  const shown = products.filter(p =>
    (!q || p.name.toLowerCase().includes(q) || p.category_name.toLowerCase().includes(q)) &&
    (!category || p.category === category) && (!shop || p.shop === shop) &&
    (!style || p.styles.includes(style)));
  $('#grid').innerHTML = shown.length ? shown.map(card).join('')
    : `<li class="empty">${text(t('Няма продукт по тези филтри.'))}</li>`;
  $('#count').textContent = t('{брой} от {общо} продукта', {брой: shown.length, общо: products.length});

  const params = new URLSearchParams();
  fields.forEach(id => { const v = $('#' + id).value.trim(); if(v) params.set(id, v); });
  history.replaceState(null, '', params.toString() ? '?' + params : location.pathname);
}

async function main(){
  let data;
  try{
    data = await api('/api/catalogue');
  }catch(error){
    $('#count').textContent = '';
    $('#grid').innerHTML = `<li class="empty">${text(t('Каталогът не се зареди: {грешка}', {грешка: error.message}))}</li>`;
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
  apply();
}
main();

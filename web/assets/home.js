/* Началната страница: стиловете, витрината и броят продукти идват от
   /api/site — каталога и материалите; цените — от /api/pricing
   (pricing.js). Сумите на примерния апартамент не се показват: той е
   пример, не оферта. */
import {$, $$, api, euro, t, text} from './site.js';
import {tour} from './tour.js';
import {pricing} from './pricing.js';

/* ---------- началото: историята при скрол (tour.js) ---------- */
{
  const section = $('.tour');
  if(section) tour(section);
  pricing(document.getElementById('ceni'));
}

let site = null;

function render(name){ return site.renders.includes(name) ? `/assets/renders/${name}.webp` : null; }

/* какъв е всеки стил — с две думи, под снимката */
const STYLE_NOTE = {modern: t('изчистено, контрастно'), nordic: t('светло дърво, бяло'), classic: t('топли тонове, тапицерия')};

/* ---------- попълването ---------- */
function fillCounts(){
  const stats = site.stats;
  $$('[data-bind="products"]').forEach(el => { el.textContent = String(stats.products); });
  $$('[data-bind="shops"]').forEach(el => {
    // един магазин може да е записан с две имена („Bauhaus" и „bauhaus.bg") — показва се веднъж
    const seen = new Map();
    for(const name of stats.shops){
      const key = name.toLowerCase().replace(/\.(bg|com|eu)$/, '');
      if(!seen.has(key) || seen.get(key).includes('.')) seen.set(key, name);
    }
    const shops = [...seen.values()];
    el.textContent = shops.length > 1 ? `${shops.slice(0, -1).join(', ')} ${t('и')} ${shops.at(-1)}` : shops.join('');
  });
}

/* стиловете — снимка на дневната и подпис; водят към примерния апартамент в този стил */
function fillStyles(){
  $('#style-cards').innerHTML = site.styles.map(style => {
    const picture = render('style-' + style.id);
    const alt = t('Дневната на примерния апартамент в {стил} стил', {стил: style.name.toLowerCase()});
    return `<a class="style" href="/demo/viewer.html?style=${encodeURIComponent(style.id)}">
      ${picture ? `<img src="${picture}" alt="${text(alt)}" loading="lazy" width="1200" height="900">` : ''}
      <span><b>${text(style.name)}</b><small>${text(STYLE_NOTE[style.id] || '')}</small></span></a>`;
  }).join('');
}

/* витрината — няколко истински продукта; всеки води към магазина */
function fillShowcase(){
  $('#showcase').innerHTML = site.showcase.map(product =>
    `<a class="product" href="${text(product.url)}" target="_blank" rel="noopener noreferrer"
        title="${text(t('{име} — отваря се в {магазин}', {име: product.name, магазин: product.shop}))}">
       <img src="${text(product.image)}" alt="" width="96" height="96" loading="lazy" decoding="async" referrerpolicy="no-referrer">
       <span><small>${text(product.category_name)}</small><b>${text(product.name)}</b>
         <span class="meta"><span class="price">${euro(product.price, product.price % 1 ? 2 : 0)}</span><span class="shop">${text(product.shop)}</span></span></span>
     </a>`).join('');
}

async function main(){
  try{
    site = await api('/api/site');
  }catch{
    return;                       // без данни секциите остават с текста си, без снимки
  }
  fillCounts();
  fillShowcase();
  if(site.styles?.length) fillStyles();
}
main();

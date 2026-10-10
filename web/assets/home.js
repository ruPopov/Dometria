/* Началната страница: числата, стиловете, витрината и цените идват от
   /api/site — каталога и материалите. Сумите на демо апартамента не се
   показват: той е пример, не оферта. */
import {$, $$, api, countUp, euro, reveal, t, text} from './site.js';
import {tour} from './tour.js';
import {pricing} from './pricing.js';
/* ---------- палитрите за преглед (?palette=…) ----------
   Превключвателят се показва само на онзи, който вече е пробвал палитра —
   за останалите страницата е златистата. */
{
  let chosen = null;
  try{ chosen = localStorage.getItem('archistudio-palette'); }catch{ /* частен прозорец */ }
  if(chosen){
    const options = [['gold', t('Злато — сегашната'), '#e8c9a4', '#1b1511'], ['lime', 'Neon Lime + Violet Ink', '#c8ff3d', '#2d1b69'],
                     ['indigo', 'Electric Indigo + Soft Lilac', '#5b3df5', '#e8deff'], ['mint', 'Sky Mint + Graphite', '#b8f7e4', '#25272c']];
    const current = document.documentElement.dataset.palette || 'gold';
    const bar = document.createElement('nav');
    bar.className = 'palette-pick';
    bar.setAttribute('aria-label', t('Палитра'));
    bar.innerHTML = `<span>${text(t('Палитра'))}</span>` + options.map(([id, name, a, b]) => {
      const url = new URL(location.href);
      url.searchParams.set('palette', id);
      return `<a href="${text(url.pathname + url.search + url.hash)}" title="${text(name)}" aria-label="${text(name)}"
                 aria-current="${id === current}"><i style="background:${a}"></i><i style="background:${b}"></i></a>`;
    }).join('');
    document.body.appendChild(bar);
  }
}

/* ---------- началото: историята при скрол (tour.js) ---------- */
{
  const section = $('.tour');
  if(section) tour(section);
  pricing(document.getElementById('ceni'));
}

let site = null;

function render(name){ return site.renders.includes(name) ? `/assets/renders/${name}.webp` : null; }

/* ---------- стилът: име, миниатюри, връзки към огледа ---------- */
function selectStyle(style){
  const info = site.styles.find(s => s.id === style);
  if(!info) return;
  const viewer = `/demo/viewer.html?style=${encodeURIComponent(style)}`;
  const all = $('#all-styles');
  if(all) all.href = viewer;
}

/* ---------- попълването ---------- */
function fillStats(){
  const stats = site.stats;
  const values = {products: stats.products, shops: stats.shops.length, categories: stats.categories,
                  styles: stats.styles, tests: stats.tests};
  $$('[data-count]').forEach(el => countUp(el, values[el.dataset.count]));
  $$('[data-bind="styles-count"]').forEach(el => { el.textContent = String(stats.styles); });
  $$('[data-bind="products"]').forEach(el => { el.textContent = String(stats.products); });
  $$('[data-bind="shops"]').forEach(el => { el.textContent = stats.shops.join(` ${t('и')} `); });
  $$('[data-bind="tests-sentence"]').forEach(el => {
    if(stats.tests) el.textContent = t('Кодът е покрит с {брой} автоматични теста, нито един от които не иска интернет.', {брой: stats.tests});
  });
}

function fillStyles(){
  const cards = $('#style-cards');
  cards.innerHTML = '';
  site.styles.forEach(style => {
    const picture = render('style-' + style.id);
    const card = document.createElement('button');
    card.type = 'button';
    card.className = 'style-card';
    card.dataset.style = style.id;
    card.innerHTML =
      `<span class="img">${picture ? `<img src="${picture}" alt="${text(t('Дневната на демо апартамента в {стил} стил', {стил: style.name.toLowerCase()}))}" loading="lazy" width="1200" height="900">` : ''}</span>` +
      `<span class="body"><b>${text(style.name)}</b><span class="open">${text(t('Отвори в 3D'))}</span></span>`;
    card.addEventListener('click', () => {
      selectStyle(style.id);
      location.href = `/demo/viewer.html?style=${encodeURIComponent(style.id)}`;
    });
    cards.appendChild(card);
  });
}

function fillShowcase(){
  $('#showcase').innerHTML = site.showcase.map(product =>
    `<a class="product-tile" href="${text(product.url)}" target="_blank" rel="noopener noreferrer"
        title="${text(t('{име} — отваря се в {магазин}', {име: product.name, магазин: product.shop}))}">
       <span class="img"><img src="${text(product.image)}" alt="${text(product.name)}" loading="lazy" referrerpolicy="no-referrer"></span>
       <span class="body"><small>${text(product.category_name)}</small><b>${text(product.name)}</b>
         <span class="meta"><span class="price">${euro(product.price, product.price % 1 ? 2 : 0)}</span><span class="shop">${text(product.shop)}</span></span></span>
     </a>`).join('');
}

async function main(){
  try{
    site = await api('/api/site');
  }catch(error){
    return;
  }
  fillStats();
  fillShowcase();
  if(site.styles?.length){
    fillStyles();
    selectStyle(site.styles.some(s => s.id === 'modern') ? 'modern' : site.styles[0].id);
  }
  reveal();

  // броят тестове се брои на сървъра при старта; ако още не е готов — пак след малко
  if(site.stats.tests == null){
    setTimeout(async () => {
      try{
        const again = await api('/api/site');
        if(again.stats.tests != null){ site.stats.tests = again.stats.tests; fillStats(); }
      }catch{ /* числото остава „—" */ }
    }, 4000);
  }
}
main();

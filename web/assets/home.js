/* Началната страница: числата, стиловете, витрината и цените идват от
   /api/site — каталога и материалите. Сумите на демо апартамента не се
   показват: той е пример, не оферта. */
import {$, $$, api, countUp, euro, reveal, text} from './site.js';

let site = null;

function render(name){ return site.renders.includes(name) ? `/assets/renders/${name}.webp` : null; }

/* ---------- живият модел в първата секция ----------
   Чертежът до него е от същия plan.json. Докато огледът се зарежда, на
   мястото му стои кадър от самия оглед (renders/hero-<стил>.webp); щом
   огледът каже „готов", кадърът избледнява и остава живият модел, който
   може да се върти. На малък екран и при пестене на данни остава кадърът. */
let heroStyle = 'modern';
function heroLive(){
  const frame = $('#hero-live');
  if(!frame) return;
  const saveData = navigator.connection?.saveData;
  if(saveData || matchMedia('(max-width: 760px)').matches) return;
  addEventListener('message', event => {
    if(event.source !== frame.contentWindow) return;
    if(event.data?.type === 'archistudio:ready'){
      frame.contentWindow.postMessage({type: 'archistudio:style', style: heroStyle}, location.origin);
      frame.closest('.hero-3d').classList.add('live');
    }
  });
  const start = () => { frame.src = frame.dataset.src + '&style=' + encodeURIComponent(heroStyle); frame.hidden = false; };
  if('requestIdleCallback' in window) requestIdleCallback(start, {timeout: 2500});
  else setTimeout(start, 1200);
}

/* ---------- стилът: име, миниатюри, връзки към огледа ---------- */
function selectStyle(style){
  const info = site.styles.find(s => s.id === style);
  if(!info) return;
  heroStyle = style;
  const poster = render('hero-' + style);
  if(poster) $('#hero-poster').src = poster;
  const frame = $('#hero-live');
  if(frame?.src) frame.contentWindow?.postMessage({type: 'archistudio:style', style}, location.origin);
  $('#panel-style-name').textContent = `${info.name} стил`;
  const viewer = `/demo/viewer.html?style=${encodeURIComponent(style)}`;
  $('#panel-style').href = viewer;
  // „Виж демо" — направо във визуализацията, с камерите на фотограф
  $('#demo-link').href = viewer + '&present=1';
  $('#all-styles').href = viewer;
  $$('#thumbs .thumb, #style-cards .style-card').forEach(button =>
    button.setAttribute('aria-pressed', String(button.dataset.style === style)));
}

/* ---------- попълването ---------- */
function fillStats(){
  const stats = site.stats;
  const values = {products: stats.products, shops: stats.shops.length, categories: stats.categories,
                  styles: stats.styles, tests: stats.tests};
  $$('[data-count]').forEach(el => countUp(el, values[el.dataset.count]));
  $$('[data-bind="styles-count"]').forEach(el => { el.textContent = String(stats.styles); });
  $$('[data-bind="products"]').forEach(el => { el.textContent = String(stats.products); });
  $$('[data-bind="shops"]').forEach(el => { el.textContent = stats.shops.join(' и '); });
  $$('[data-bind="tests-sentence"]').forEach(el => {
    if(stats.tests) el.textContent = `Кодът е покрит с ${stats.tests} автоматични теста, нито един от които не иска интернет.`;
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
      `<span class="img">${picture ? `<img src="${picture}" alt="Дневната на демо апартамента в ${text(style.name.toLowerCase())} стил" loading="lazy" width="1200" height="900">` : ''}</span>` +
      `<span class="body"><b>${text(style.name)}</b><span class="open">Отвори в 3D</span></span>`;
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
        title="${text(product.name)} — отваря се в ${text(product.shop)}">
       <span class="img"><img src="${text(product.image)}" alt="${text(product.name)}" loading="lazy" referrerpolicy="no-referrer"></span>
       <span class="body"><small>${text(product.category_name)}</small><b>${text(product.name)}</b>
         <span class="meta"><span class="price">${euro(product.price, product.price % 1 ? 2 : 0)}</span><span class="shop">${text(product.shop)}</span></span></span>
     </a>`).join('');
}

const range = (min, max) => (min === max ? euro(min, min % 1 ? 2 : 0)
  : `${euro(min, min % 1 ? 2 : 0)} – ${euro(max, max % 1 ? 2 : 0)}`);

function fillPrices(){
  const prices = site.prices;
  $('#price-furniture').innerHTML = prices.furniture.map(row =>
    `<tr><td><a href="/catalog?category=${encodeURIComponent(row.category)}">${text(row.name)}</a></td>` +
    `<td class="num">${row.count}</td><td class="num">${range(row.min, row.max)}</td></tr>`).join('');

  const link = (row, label) => row.url
    ? `<a href="${text(row.url)}" target="_blank" rel="noopener noreferrer">${text(label)}</a>` : text(label);
  const rows = [
    ...prices.floors.map(f => [`Под: ${f.name}`, f.shop, `${euro(f.price_per_m2, 2)} / м²`, f.url]),
    ...prices.walls.map(w => [`Стена: ${w.name}`, w.shop, `${euro(w.price_per_m2, 2)} / м²`, w.url]),
    ...prices.ceiling.map(c => [`Таван: ${c.name}`, c.shop || (c.range ? `пазарът е ${c.range[0]}–${c.range[1]} €/м²` : ''),
                                `${euro(c.price, 2)} / ${c.unit}`, c.url]),
  ];
  $('#price-surfaces').innerHTML = rows.map(([name, shop, price, url]) =>
    `<tr><td>${link({url}, name)}</td><td>${text(shop || '')}</td><td class="num">${text(price)}</td></tr>`).join('');
}

async function main(){
  $$('#thumbs .thumb').forEach(thumb => thumb.addEventListener('click', () => selectStyle(thumb.dataset.style)));
  try{
    site = await api('/api/site');
  }catch(error){
    $('#price-furniture').innerHTML = `<tr><td colspan="3">Данните не се заредиха: ${text(error.message)}</td></tr>`;
    $('#price-surfaces').innerHTML = '';
    return;
  }
  fillStats();
  fillShowcase();
  fillPrices();
  if(site.styles?.length){
    fillStyles();
    selectStyle(site.styles.some(s => s.id === 'modern') ? 'modern' : site.styles[0].id);
  }
  reveal();
  heroLive();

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

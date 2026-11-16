/* Списъкът „Каталог“ в огледа: какво има в апартамента, по стаи, и декорът отделно — изнесено от app.js. */

/* ctx — константите и функциите на огледа (app.js), подадени веднъж;
   live — променливите му, четени и писани на живо (get/set). */
export function setupCatalogueList(ctx, live){
  const {el, money, openShop, tr} = ctx;
  /* ---------- каталог ----------
     Списък на всичко, което стилът е сложил, групирано по помещения. Всеки
     ред казва от кой магазин е и колко струва; бутонът за подробности
     показва размерите и откъде е 3D моделът. Щракването намира предмета в
     тримерния изглед. */
  el('tabs').addEventListener('click', event => {
    const button = event.target.closest('button[data-tab]');
    if(!button) return;
    const wanted = button.dataset.tab;
    if(wanted === 'catalogue'){ openShop(); return; }   // каталогът е в прозорец в средата
    document.querySelectorAll('#tabs button')
            .forEach(b => b.setAttribute('aria-pressed', String(b.dataset.tab === wanted)));
    el('tab-materials').hidden = wanted !== 'materials';
    el('tab-catalogue').hidden = wanted !== 'catalogue';
    el('tab-light').hidden = wanted !== 'light';
  });

  function buildCatalogue(style){
    const list = el('catList');
    list.textContent = '';

    const total = style.total || {};
    const shops = new Set(style.items.filter(e => e.product).map(e => e.product.shop));
    el('catSummary').innerHTML =
      '<b>' + (total.total_eur ? money(total.total_eur) + ' €' : tr('без сметка')) + '</b>' +
      (total.total_eur ? '<span class="inbgn">' + money(total.total_bgn) + ' ' + tr('лв.') + '</span>' : '') +
      tr('{брой} предмета · {с_цена} с цена от {магазини} магазина',
        {брой: total.total_items, с_цена: total.total_items - total.unpriced_items, магазини: shops.size});

    const byRoom = new Map();
    style.items.forEach(entry => {
      const room = entry.room || tr('Друго');
      if(!byRoom.has(room)) byRoom.set(room, []);
      byRoom.get(room).push(entry);
    });

    byRoom.forEach((entries, room) => {
      const heading = document.createElement('h4');
      heading.textContent = tr(room);
      list.appendChild(heading);

      entries.forEach(entry => {
        const product = entry.product;
        const row = document.createElement('button');
        row.className = 'row';
        row.dataset.node = entry.node;
        row.innerHTML =
          '<span class="n">' + entry.name + '</span>' +
          '<span class="shop' + (product ? ' has' : '') + '">' +
            (product ? (product.match === 'similar' ? '~' : '') + product.shop +
                       ' · ' + product.price_label : '—') + '</span>' +
          '<span class="info" title="' + tr('подробности') + '">i</span>';

        const details = document.createElement('div');
        details.className = 'details';
        details.hidden = true;
        const [w, d, h] = entry.size_mm.map(v => (v / 10).toFixed(0));
        details.innerHTML =
          `${w} × ${d} × ${h} ${tr('см')}<br>${tr('3D модел: {автор}', {автор: tr(entry.credit)})}` +
          (entry.approximate ? ' · ' + tr('видът е приблизителен') : '') + '<br>' +
          (product
            ? `<span class="price">${product.price_label}</span> · ${product.shop}` +
              (product.match === 'similar' ? ' · ' + tr('подобен продукт, размерите са на модела') : '') +
              (product.checked_on ? ' · ' + tr('цена към {дата}', {дата: product.checked_on}) : '') +
              `<br><a href="${product.url}" target="_blank" rel="noopener noreferrer">${tr('Отвори в магазина')}</a>`
            : tr('няма избран продукт')) +
          ((entry.search || []).length
            ? '<br>' + (product ? tr('Сравни в:') + ' ' : tr('Търси в:') + ' ') +
              entry.search.map(l => `<a href="${l.url}" target="_blank" rel="noopener noreferrer">${l.shop}</a>`)
                          .join(' · ')
            : '');

        row.addEventListener('click', event => {
          if(event.target.classList.contains('info')){
            details.hidden = !details.hidden;
            return;
          }
          const piece = live.furnitureGroup.children.find(p => p.name === entry.node);
          if(piece) live.select(piece);
        });

        list.appendChild(row);
        list.appendChild(details);
      });
    });
  }

  /* Декорът — в края на списъка, отделно и без цени: не е продукт. */
  function buildDecorList(style){
    const list = el('catList');
    const decor = style.decor || [];
    if(!decor.length) return;
    const heading = document.createElement('h4');
    heading.textContent = tr('Декор Dometria · без цена');
    list.appendChild(heading);
    decor.forEach(entry => {
      const row = document.createElement('button');
      row.className = 'row decor-row';
      row.dataset.node = entry.node;
      row.dataset.level = entry.level;
      const n = document.createElement('span');
      n.className = 'n';
      n.textContent = tr(entry.name);
      const s = document.createElement('span');
      s.className = 'shop';
      s.textContent = tr(entry.room || '') + ' · ' + ['', tr('мин.'), tr('станд.'), tr('премиум'), tr('лукс')][entry.level];
      row.append(n, s);
      row.addEventListener('click', () => {
        const piece = live.furnitureGroup.children.find(p => p.name === entry.node);
        if(piece && piece.visible) live.select(piece);
      });
      list.appendChild(row);
    });
  }

  function markCatalogueRow(node){
    document.querySelectorAll('.row').forEach(row =>
      row.classList.toggle('active', row.dataset.node === node));
  }

  return {buildDecorList, buildCatalogue, markCatalogueRow};
}

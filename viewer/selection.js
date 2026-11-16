/* Изборът на предмет в огледа: щракване, рамката около него и картата му — изнесено от app.js. */
import * as THREE from 'three';
import {setDetail} from './furniture.js';

/* ctx — константите и функциите на огледа (app.js), подадени веднъж;
   live — променливите му, четени и писани на живо (get/set). */
export function setupSelection(ctx, live){
  const {SIZE_SOURCE, camera, canvas, el, markCatalogueRow, selection, tr, updateSwap} = ctx;
  /* ---------- избор ---------- */
  const picker = new THREE.Raycaster();
  const pointer = new THREE.Vector2();

  function pieceAt(clientX, clientY){
    const rect = canvas.getBoundingClientRect();
    pointer.x = ((clientX - rect.left) / rect.width) * 2 - 1;
    pointer.y = -((clientY - rect.top) / rect.height) * 2 + 1;
    picker.setFromCamera(pointer, camera);
    const hit = picker.intersectObjects(live.furnitureGroup.children, true)[0];
    return hit ? (hit.object.userData.pieceRoot || hit.object) : null;
  }

  function select(piece){
    if(live.picked && live.picked !== piece && !live.captureDetail) setDetail(live.picked, 'auto');
    live.picked = piece;
    setDetail(piece, 0);
    selection.setFromObject(piece);
    selection.visible = !live.presenting;
    showProduct(piece.userData.entry);
    markCatalogueRow(piece.name);
    updateSwap(piece.userData.entry);
    live.syncRotation();
  }

  function deselect(){
    if(live.picked && !live.captureDetail) setDetail(live.picked, 'auto');
    live.picked = null;
    selection.visible = false;
    document.body.classList.remove('picked');
    markCatalogueRow(null);
  }

  function showProduct(entry){
    if(!entry) return;
    const [w, d, h] = entry.size_mm;
    const cm = value => (value / 10).toFixed(0);
    el('productRoom').textContent = tr(entry.room || entry.category);
    const product = entry.product;
    /* името от страницата на магазина е по-точно от това на реда — то е на
       самия продукт, а редът носи общото име на вида */
    el('productName').textContent = (product && product.name) || tr(entry.name);
    el('productDims').textContent = `${cm(w)} × ${cm(d)} × ${cm(h)} ${tr('см')} · ` +
      (entry.decor ? tr('декор') : SIZE_SOURCE[entry.size_source] ||
       (entry.size_from === 'продукт' ? tr('по магазина') : tr('по 3D модела')));

    /* снимката, която самият магазин обявява за тази страница; зарежда се от
       чуждия сайт и ако той не позволява, мястото просто остава празно */
    const shotEl = el('productShot');
    shotEl.style.backgroundImage = product && product.image
      ? 'url("' + live.photo(product.image) + '")' : '';
    shotEl.className = product && product.image ? 'shot has' : 'shot';

    /* колко силна е връзката между модела и продукта — казва се, не се крие */
    const matchEl = el('productMatch');
    const badge = {exact: tr('точен продукт'), similar: tr('подобен продукт'),
                   dead: tr('връзката не работи')}[product && product.match];
    matchEl.textContent = badge || '';
    matchEl.className = 'badge' + (product && product.match === 'exact' ? ' exact' : '');
    matchEl.hidden = !badge;

    const priceEl = el('productPrice'), shopEl = el('productShop'), linkEl = el('productLink');
    const googleEl = el('productGoogle');
    if(product){
      const known = product.price !== null && product.price !== undefined;
      priceEl.textContent = product.price_label;
      priceEl.className = known ? 'price' : 'price unknown';
      shopEl.textContent = product.shop +
        (known && product.checked_on ? ' · ' + tr('цена към {дата}', {дата: product.checked_on}) : '');
      linkEl.href = product.url;
      linkEl.textContent = tr('Отвори в {магазин}', {магазин: product.shop});
      linkEl.className = 'buy';
      googleEl.href = product.google_url || '';
    }else if(entry.decor){
      // декорът не е продукт: казва се ясно, не се показва цена, която няма
      priceEl.textContent = tr('Декор Dometria');
      priceEl.className = 'price unknown';
      shopEl.textContent = tr('не е продукт от магазин — само за визуализацията');
    }else{
      priceEl.textContent = tr('няма избран продукт');
      priceEl.className = 'price unknown';
      shopEl.textContent = tr('размерите са на 3D модела');
    }
    linkEl.hidden = !product;
    el('productRemove').hidden = !!entry.decor;          // декорът не е в каталога
    googleEl.hidden = !(product && product.google_url);
    showFound(entry);
    showShops(entry);
    if(entry.decor){
      el('productCredit').textContent = tr('3D модел: {автор}', {автор: tr(entry.credit)}) + '. ' + tr('Не влиза в сметката на обзавеждането.');
      document.body.classList.add('picked');
      return;
    }
    el('productCredit').innerHTML =
      tr('3D модел: {автор}', {автор: tr(entry.credit)}) + '. ' +
      (entry.size_source === 'оценка'
        ? tr('Магазинът не обявява размери — тези са оценка по вида.')
        : entry.size_source === 'име'
          ? tr('Размерите са от името на продукта; липсващото число е оценка.')
          : entry.size_from === 'продукт'
            ? tr('Размерите са обявените от магазина — провери ги преди покупка.')
            : tr('Размерите са на 3D модела: магазинът не обявява свои.')) +
      (entry.approximate
        ? '<br>' + tr('<b>Видът е приблизителен:</b> моделът е нагоден към габарита на продукта.')
        : '');
    document.body.classList.add('picked');
  }

  /* Намерените в магазините варианти, със снимките, които самите магазини
     обявяват за тези страници. 3D моделът е само подобен на истинската мебел —
     затова човек трябва да види няколко и сам да прецени кое прилича.

     Снимките се зареждат от чуждите сайтове. Ако някой магазин не позволява,
     картинката просто не се показва — редът остава четим. */
  function showFound(entry){
    const host = el('productFound');
    const options = entry.options || [];
    if(!options.length){ host.innerHTML = ''; return; }

    host.innerHTML =
      '<div class="caption">' +
        (options.length === 1 ? tr('Намерено в магазина') : tr('Намерени в магазините ({брой})', {брой: options.length})) +
      '</div>' +
      '<div class="strip">' + options.map(option => {
        const picture = option.image
          ? '<span class="thumb" style="background-image:url(&quot;' + live.photo(option.image) + '&quot;)"></span>'
          : '<span class="thumb"></span>';
        return '<a href="' + option.url + '" target="_blank" rel="noopener noreferrer" ' +
               'referrerpolicy="no-referrer" title="' + option.name.replace(/"/g, '&quot;') + '">' +
               picture +
               '<span class="nm">' + option.name + '</span>' +
               '<span class="pr">' + option.price_label + '</span>' +
               '<span class="sh">' + option.shop + '</span></a>';
      }).join('') + '</div>';
  }

  /* Предложените магазини се подбират по вида на предмета: мебелите се търсят
     в мебелни магазини, уредите в магазин за техника, санитарията в строителен.
     Така "няма избран продукт" все пак води нанякъде. */
  function showShops(entry){
    const host = el('productShops');
    const links = entry.search || [];
    if(!links.length){ host.innerHTML = ''; return; }
    host.innerHTML =
      '<div class="caption">' + (entry.product ? tr('Сравни в') : tr('Търси „{какво}“ в', {какво: links[0].query})) + '</div>' +
      '<div class="links">' +
      links.map(l => '<a href="' + l.url + '" target="_blank" rel="noopener noreferrer">' +
                     l.shop + '</a>').join('') +
      '</div>';
  }

  el('productClose').addEventListener('click', deselect);

  /* Прихващането на показалеца хвърля, ако идентификаторът вече не е активен
     (синтетично събитие, изгубен фокус). Не е повод да спре влаченето. */
  function capture(pointerId){
    try{ canvas.setPointerCapture(pointerId); }catch{ /* без значение */ }
  }
  function release(pointerId){
    try{ canvas.releasePointerCapture(pointerId); }catch{ /* без значение */ }
  }

  return {select, deselect, capture, pieceAt, picker, pointer, release};
}

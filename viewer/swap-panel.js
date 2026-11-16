/* Смяната на избрания предмет с друг от същия вид (логиката е в swap.js) и добавянето — изнесено от app.js. */
import * as THREE from 'three';
import {alternatives, restsOn, around, placeFor, carry} from './swap.js';
import {makePiece} from './furniture.js';

/* ctx — константите и функциите на огледа (app.js), подадени веднъж;
   live — променливите му, четени и писани на живо (get/set). */
export function setupSwapPanel(ctx, live){
  const {changeTime, editsKey, el, entryCache, esc, furnishingChanged, furniturePieces, loadShopProducts, note, parts, piecesOf, removePiece, renderShop, switchStyle, tr, undoStack} = ctx;
  /* ---------- смяна на избрания предмет с друг от същия вид ----------
     Другите продукти от вида в каталога, подред по цена; „‹ ›“ ги слагат на
     мястото на избрания (swap.js смята къде застава новият). Който не се
     побира — влиза в стена или в друга мебел — се прескача. Нещата върху
     стария (възглавници, ваза) отиват върху новия. „Върни“ слага стария. */
  let swapBusy = false;
  const wallRay = new THREE.Raycaster();
  function wallDistance(x, y, z, dx, dz){
    if(!parts.walls) return Infinity;
    wallRay.set(new THREE.Vector3(x, y, z), new THREE.Vector3(dx, 0, dz).normalize());
    return wallRay.intersectObject(parts.walls, true)[0]?.distance ?? Infinity;
  }
  /* Рамката на разположението: средата в план, посоката, размерът, дъното —
     с това, с което гледащият го е преместил или завъртял. */
  function frameOf(piece){
    const entry = piece.userData.entry, home = piece.userData.home;
    const [w, d, h] = (entry.size_mm || [500, 500, 500]).map(v => v / 1000);
    return {x: entry.position[0] + piece.position.x - home.position.x,
            z: entry.position[2] + piece.position.z - home.position.z,
            yaw: THREE.MathUtils.degToRad(entry.yaw_deg || 0) + piece.rotation.y - home.rotationY,
            w, d, h, bottom: entry.position[1] || 0};
  }
  const boxOfPiece = piece => {
    const box = new THREE.Box3().setFromObject(piece);
    return {min: box.min.toArray(), max: box.max.toArray()};
  };
  async function updateSwap(entry){
    const row = el('productSwap');
    row.hidden = true;
    if(!entry || entry.decor || !await loadShopProducts()) return;
    if(live.picked?.userData.entry !== entry) return;            // междувременно е избран друг
    const {list, index} = alternatives(live.shopProducts, entry);
    if(list.length < 2) return;
    el('swapInfo').textContent = index >= 0
      ? tr('{номер} от {брой}', {номер: index + 1, брой: list.length})
      : tr('{брой} в каталога', {брой: list.length});
    row.hidden = false;
  }
  async function swapPiece(dir){
    if(swapBusy || !live.picked || live.picked.userData.entry?.decor || !live.shopProducts) return;
    const piece = live.picked, entry = piece.userData.entry;
    const old = frameOf(piece);
    const riders = [], obstacles = [];
    live.furnitureGroup.children.forEach(other => {
      if(other === piece) return;
      const box = boxOfPiece(other);
      if(restsOn(old, box)) riders.push({piece: other, box});
      else if(!other.userData.entry?.decor) obstacles.push(box);
    });
    const {list, index} = alternatives(live.shopProducts, entry);
    swapBusy = true;
    el('productSwap').classList.add('busy');
    try{
      for(const k of around(list.length, index, dir)){
        const product = list[k];
        const [w, d, h] = (product.size_mm || []).map(v => v / 1000);
        if(!w || !d || !h) continue;
        const spot = placeFor({old, size: {w, d, h}, distance: wallDistance, obstacles, ceiling: live.meta.ceiling_m || 2.6});
        if(spot.reason) continue;
        if(!entryCache.has(product.id)){
          const reply = await fetch('/api/catalogue/entry/' + encodeURIComponent(product.id));
          if(!reply.ok) continue;
          entryCache.set(product.id, await reply.json());
        }
        const fresh = entryCache.get(product.id);
        const next = await makePiece({...fresh, node: `Добавен__${Date.now().toString(36)}${live.addCounter++}__${fresh.item_id}`,
                                      room: entry.room, position: [spot.x, spot.bottom, spot.z],
                                      yaw_deg: THREE.MathUtils.radToDeg(old.yaw)}, live.currentStyle);
        next.userData.added = true;
        const moved = riders.map(({piece: rider}) => [rider, rider.position.clone()]);
        const placed = {x: spot.x, z: spot.z, yaw: old.yaw, w, d, h, bottom: spot.bottom};
        riders.forEach(({piece: rider, box}) => {
          const cx = (box.min[0] + box.max[0]) / 2, cz = (box.min[2] + box.max[2]) / 2;
          const at = carry(old, placed, {x: cx, y: box.min[1], z: cz});
          rider.position.x += at.x - cx;
          rider.position.y += at.y - box.min[1];
          rider.position.z += at.z - cz;
        });
        live.deselect();
        live.furnitureGroup.remove(piece);
        live.furnitureGroup.add(next);
        undoStack.push({swap: true, removed: piece, added: next, riders: moved});
        furnishingChanged();
        live.select(next);
        note(`${esc(tr('Сменено: {име}', {име: product.name}))} <button type="button" data-undo>${tr('Върни')}</button>`);
        return;
      }
      note(esc(tr('Няма друг вариант, който да се побере тук.')));
    }catch{
      note(esc(tr('Вариантът не се зареди — опитайте пак.')));
    }finally{
      swapBusy = false;
      el('productSwap').classList.remove('busy');
    }
  }
  el('swapPrev').addEventListener('click', () => swapPiece(-1));
  el('swapNext').addEventListener('click', () => swapPiece(1));

  /* Нов предмет в стаята: в средата ѝ, малко встрани, ако там вече има
     добавени; окаченото — на височината си. Мести се после с „Мести“. */
  async function addPiece(entry, room, near){
    const n = furniturePieces().filter(p => p.userData.added && p.userData.entry.room === room.name).length;
    const [w, , h] = entry.size_mm || [500, 500, 500];
    const y = entry.mount === 'ceiling' ? live.meta.ceiling_m - h / 1000 : (typeof entry.mount === 'number' ? entry.mount : entry.position?.[1] || 0);
    const base = near ? [near.x + 0.35 + w / 2000, near.z] : [room.label[0] + (n % 3) * 0.45 - 0.45, room.label[2] + Math.floor(n / 3) * 0.45];
    const placed = {...entry, node: `Добавен__${Date.now().toString(36)}${live.addCounter++}__${entry.item_id}`, room: room.name,
                    position: [base[0], y, base[1]]};
    const piece = await makePiece(placed, live.currentStyle);
    piece.userData.added = true;
    live.furnitureGroup.add(piece);
    live.lastAdded = piece.name;
    furnishingChanged();
    return piece;
  }

  el('shopList').addEventListener('click', async event => {
    const add = event.target.closest('[data-add]');
    if(add){
      const id = add.dataset.add;
      const room = (live.meta.rooms || []).find(r => r.id === el('shopRoom').value) || live.meta.rooms[0];
      add.disabled = true;
      try{
        if(!entryCache.has(id)){
          const reply = await fetch('/api/catalogue/entry/' + encodeURIComponent(id));
          if(!reply.ok) throw new Error(reply.status);
          entryCache.set(id, await reply.json());
        }
        await addPiece(entryCache.get(id), room);
        add.classList.add('done');
        add.textContent = '✓ ' + tr('Добавено');
        note(esc(tr('Добавено в „{стая}“ — затворете и го преместете с „Мести“.', {стая: tr(room.name)})));
        setTimeout(() => { add.classList.remove('done'); add.textContent = '+ ' + tr('Добави'); }, 1400);
      }catch{
        note(esc(tr('Предметът не се зареди — опитайте пак.')));
      }finally{
        add.disabled = false;
      }
      return;
    }
    const row = event.target.closest('.a-row');
    if(!row) return;
    const pieces = piecesOf(row.dataset.item);
    if(!pieces.length) return;
    if(event.target.closest('[data-more]')){
      const last = pieces[pieces.length - 1];
      const room = (live.meta.rooms || []).find(r => r.name === last.userData.entry.room) || live.meta.rooms[0];
      const box = new THREE.Box3().setFromObject(last);
      await addPiece({...last.userData.entry, mount: last.userData.entry.position[1]}, room,
                     {x: box.max.x, z: (box.min.z + box.max.z) / 2});
      return;
    }
    // клик по реда — маха един (първо добавените от гледащия)
    row.classList.add('gone');
    setTimeout(() => removePiece(pieces.filter(p => p.userData.added).pop() || pieces[pieces.length - 1]), 150);
  });
  el('shopList').addEventListener('keydown', event => {
    const row = event.target.closest('.a-row');
    if(row && (event.key === 'Enter' || event.key === 'Delete' || event.key === ' ')){ event.preventDefault(); row.click(); }
  });

  /* Махане и от картата на избрания предмет в 3D. */
  el('productRemove').addEventListener('click', () => {
    if(live.picked && !live.picked.userData.entry?.decor) removePiece(live.picked);
  });

  el('cartReset').addEventListener('click', async () => {
    if(!confirm(tr('Да върна ли обзавеждането, както го е генерирал планът? Добавеното и махнатото се губят.'))) return;
    live.prefs.remove(editsKey(live.currentStyle));
    undoStack.length = 0;
    const name = live.currentStyle;
    live.currentStyle = null;
    await switchStyle(name);
    renderShop();
    note(esc(tr('Обзавеждането е върнато.')));
  });

  /* „Виж нощем“ в „Светлина“ — същото като „Нощ“ долу */
  function syncNightButton(){
    const button = el('lightNight');
    button.querySelector('span').textContent = live.night ? tr('Виж денем') : tr('Виж нощем');
  }
  el('lightNight').addEventListener('click', () => changeTime(!live.night));
  syncNightButton();

  /* Десният панел се прибира надясно; изборът се помни в този браузър. */
  const SIDE_KEY = 'archistudio-side-closed';
  function setSide(closed){
    document.body.classList.toggle('side-closed', closed);
    const handle = el('sideHandle');
    const word = closed ? tr('Покажи панела') : tr('Скрий панела');
    handle.setAttribute('aria-expanded', String(!closed));
    handle.title = word;
    handle.querySelector('.sr').textContent = word;
    live.prefs.set(SIDE_KEY, closed ? '1' : '0');
  }
  el('sideHandle').addEventListener('click', () => setSide(!document.body.classList.contains('side-closed')));
  if(live.prefs.get(SIDE_KEY) === '1') setSide(true);

  return {syncNightButton, swapPiece, updateSwap, setSide, addPiece};
}

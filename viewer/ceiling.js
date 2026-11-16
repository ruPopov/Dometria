/* Таванът: окачен, с LED лента или гол — изборът, частите и цената — изнесено от app.js. */

/* ctx — константите и функциите на огледа (app.js), подадени веднъж;
   live — променливите му, четени и писани на живо (get/set). */
export function setupCeiling(ctx, live){
  const {el, lightTheLamps, renderer, tr} = ctx;
  /* ---------- таван ---------- */
  function updateCeilingParts(){
    const cove = live.ceilingId === 'cove';
    const walking = typeof live.mode !== 'undefined' && live.mode === 'walk';
    if(live.parts.ceiling) live.parts.ceiling.visible = walking;
    // Отгоре луните в тавана се виждат откъм гърба — черни квадратчета над
    // стаите. Както в разрез, таванните тела се показват само при разходка;
    // светлината им остава.
    live.furnitureGroup.children.forEach(piece => {
      if(['downlight', 'track', 'track_spot'].includes(piece.userData.entry?.category)) piece.visible = walking;
    });
    // нишата е част от тавана: отгоре, без тавана, тя висеше като рамка над стаите
    if(live.parts.cove) live.parts.cove.visible = cove && walking;
    if(live.parts.strip) live.parts.strip.visible = cove && walking;
    const ceiling = (live.meta?.ceilings || []).find(c => c.id === live.ceilingId);
    const floating = ceiling?.kind === 'floating', wood = live.ceilingId === 'floating_wood';
    if(live.parts.island) live.parts.island.visible = floating && walking;
    if(live.parts.islandStrip) live.parts.islandStrip.visible = floating && walking;
    if(live.parts.islandSlats) live.parts.islandSlats.visible = wood && walking;
    if(live.parts.islandFelt) live.parts.islandFelt.visible = wood && walking;
    if(live.parts.ledLines) live.parts.ledLines.visible = live.ceilingId === 'lines' && walking;
    if(live.parts.islandHalo) live.parts.islandHalo.visible = floating && live.night && walking;
    // луните под острова са в самия остров — по-ниско с колкото е спуснат
    live.furnitureGroup.children.forEach(piece => {
      if(!['downlight', 'track', 'track_spot'].includes(piece.userData.entry?.category)) return;
      piece.userData.baseY ??= piece.position.y;
      const inside = floating && Object.values(ceiling.islands || {}).some(ring => insideRing(ring, piece.position.x, piece.position.z));
      piece.position.y = piece.userData.baseY - (inside ? ceiling.drop_m : 0);
    });
    // ореолът е по тавана — има смисъл само когато таванът се вижда
    if(live.parts.halo) live.parts.halo.visible = cove && live.night && walking;
    renderer.shadowMap.needsUpdate = true;
  }

  /* Точка в многоъгълник (x, z в glTF) — лъч надясно, броят пресичания. */
  function insideRing(ring, x, z){
    let inside = false;
    for(let i = 0, j = ring.length - 1; i < ring.length; j = i++){
      const [xi, zi] = ring[i], [xj, zj] = ring[j];
      if((zi > z) !== (zj > z) && x < (xj - xi) * (z - zi) / (zj - zi) + xi) inside = !inside;
    }
    return inside;
  }

  function setCeiling(id){
    live.ceilingId = id;
    el('ceilingSelect').value = id;
    el('ceilingCards').querySelectorAll('.opt').forEach(b => b.setAttribute('aria-pressed', String(b.dataset.id === id)));
    const ceiling = (live.meta.ceilings || []).find(c => c.id === id);
    const info = el('ceilingInfo');
    info.innerHTML = '';
    if(ceiling){
      const note = document.createElement('div');
      note.className = 'ci-note';
      note.textContent = tr(ceiling.note || '');
      info.appendChild(note);
      const list = document.createElement('div');
      list.className = 'ci-list';
      if((ceiling.lines || []).length){
        const head = document.createElement('p');
        head.textContent = tr('Какво включва');
        list.appendChild(head);
        info.appendChild(list);
      }
      (ceiling.lines || []).forEach(line => {
        const row = document.createElement('div');
        row.className = 'line';
        const name = document.createElement('span');
        if(line.url){
          const a = document.createElement('a');
          a.href = line.url; a.target = '_blank'; a.rel = 'noopener noreferrer';
          a.textContent = tr(line.name);
          name.appendChild(a);
        }else name.textContent = tr(line.name);
        const sum = document.createElement('span');
        sum.textContent = `${live.money(line.qty)} ${tr(line.unit)} · ${live.money(line.total)} €`;
        row.append(name, sum);
        list.appendChild(row);
      });
      if(ceiling.total_eur){
        const total = document.createElement('div');
        total.className = 'ci-total';
        total.innerHTML = `<span>${tr('Общо')}</span><b>${live.money(ceiling.total_eur)} €</b>`;
        list.appendChild(total);
      }
    }
    updateCeilingParts();
    if(live.currentStyle){
      lightTheLamps();
      live.showLux();
    }
  }

  return {updateCeilingParts, setCeiling};
}

/* Докладът за клиента от огледа (core/report.py): кадрите на стаите и изпращането — изнесено от app.js. */

/* ctx — константите и функциите на огледа (app.js), подадени веднъж;
   live — променливите му, четени и писани на живо (get/set). */
export function setupReport(ctx, live){
  const {CAPTURE, PARAMS, applyLook, camera, draw, el, findCamera, furniturePieces, goToCamera, look, nextFrames, orbit, renderer, setMode, settleProbes, tr, viewFor} = ctx;
  /* ---------- доклад за клиента (core/report.py) ----------
     Само за качен план (/plans/<номер>/) и само за собственика му — сървърът го
     проверява. Праща кои предмети има сега (стил, бюджет, вариант, добавени,
     махнати) и до 4 кадъра; цените сървърът взима от каталога, не от тук. */
  const reportPlan = location.pathname.match(/^\/plans\/([0-9a-f]{12})\//)?.[1];
  if(reportPlan && !CAPTURE && !PARAMS.has('embed')) el('repOpen').hidden = false;
  let repReturn = null;
  function openReport(){
    repReturn = document.activeElement;
    el('repForm').hidden = false; el('repDone').hidden = true; el('repMsg').textContent = '';
    el('rep').hidden = false;
    el('repName').focus();
  }
  function closeReport(){
    el('rep').hidden = true;
    repReturn?.focus?.();
  }
  el('repOpen').addEventListener('click', openReport);
  el('rep').addEventListener('click', event => { if(event.target.closest('[data-rep-close]')) closeReport(); });
  el('rep').addEventListener('keydown', event => {
    if(event.key === 'Escape'){ event.stopPropagation(); closeReport(); }
    if(event.key === 'Tab'){                         // фокусът остава в прозореца
      const items = [...el('rep').querySelectorAll('button, input, a[href]')].filter(x => x.offsetParent);
      if(!items.length) return;
      const first = items[0], last = items[items.length - 1];
      if(event.shiftKey && document.activeElement === first){ event.preventDefault(); last.focus(); }
      else if(!event.shiftKey && document.activeElement === last){ event.preventDefault(); first.focus(); }
    }
  });

  async function reportShots(wanted){
    const saved = {mode: live.mode, pos: camera.position.clone(), target: orbit.target.clone(), yaw: look.yaw, pitch: look.pitch,
                   fov: camera.fov, cam: live.currentCamera};
    const shots = [];
    const grab = () => {
      draw();
      const src = renderer.domElement;
      const scale = Math.min(1, 1600 / src.width);
      const c = document.createElement('canvas');
      c.width = Math.round(src.width * scale);
      c.height = Math.round(src.height * scale);
      c.getContext('2d').drawImage(src, 0, 0, c.width, c.height);
      return c.toDataURL('image/jpeg', 0.84);
    };
    // като при кадрите за сайта (captureShots): сенките наново, сондите на светлината, после няколко кадъра
    const settle = async () => {
      renderer.shadowMap.needsUpdate = true;
      await nextFrames(2);
      settleProbes();
      await nextFrames(24);
    };
    try{
      const [overPos, overTarget] = viewFor(live.presets.hero);
      camera.fov = saved.fov; camera.updateProjectionMatrix();
      // изгледът сега е същият като „целият апартамент отгоре“ — един кадър, не два еднакви
      const same = saved.mode === 'orbit' && saved.pos.distanceTo(overPos) < 0.05 && saved.target.distanceTo(overTarget) < 0.05;
      if(wanted.current){ await settle(); shots.push(grab()); }
      if(wanted.overview && !(same && wanted.current)){
        if(live.mode !== 'orbit') setMode('orbit');
        const [position, target] = viewFor(live.presets.hero);
        camera.position.copy(position); orbit.target.copy(target); orbit.update(); live.t = 1;
        live.world.setInterior(false, false);
        await settle(); shots.push(grab());
      }
      // дневната; после друго помещение — първо стая, която още не е снимана
      const used = [];
      for(const [key, kinds] of [['living', ['hero', 'living']], ['room', ['bedroom', 'kitchen', 'bath', 'balcony', 'living']]]){
        if(!wanted[key]) continue;
        const free = kinds.map(findCamera).filter(c => c && !used.includes(c));
        const cam = free.find(c => !used.some(u => u.room && u.room === c.room)) || free[0];
        if(!cam) continue;
        used.push(cam);
        goToCamera(cam);
        live.world.setInterior(true, false);
        await settle(); shots.push(grab());
      }
    }finally{
      if(saved.mode === 'walk'){
        setMode('walk');
        camera.position.copy(saved.pos); look.yaw = saved.yaw; look.pitch = saved.pitch; applyLook();
      }else{
        setMode('orbit');
        camera.fov = saved.fov; camera.updateProjectionMatrix();
        camera.position.copy(saved.pos); orbit.target.copy(saved.target); orbit.update(); live.t = 1;
      }
      live.world.setInterior(live.mode === 'walk', false);
      live.currentCamera = saved.cam;
      draw();
    }
    return shots;
  }

  el('repGo').addEventListener('click', async () => {
    const button = el('repGo');
    button.disabled = true;
    el('repMsg').textContent = tr('Снима изгледите…');
    try{
      const wanted = {};
      el('rep').querySelectorAll('[data-shot]').forEach(box => { wanted[box.dataset.shot] = box.checked; });
      const items = furniturePieces().map(p => ({id: p.userData.entry.item_id || '', room: p.userData.entry.room || ''}))
                                     .filter(i => i.id);
      const shots = await reportShots(wanted);
      el('repMsg').textContent = tr('Създава доклада…');
      const reply = await fetch(`/api/my/plans/${reportPlan}/reports`, {method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({style: live.currentStyle, title: el('repName').value, items, shots})});
      const data = await reply.json().catch(() => ({}));
      if(reply.status === 401) throw new Error(tr('Влезте в профила си, за да създадете доклад.'));
      if(reply.status === 404) throw new Error(tr('Доклад може да създаде само собственикът на плана.'));
      if(!reply.ok) throw new Error(data.error || tr('Докладът не стана — опитайте пак.'));
      const link = location.origin + data.url;
      el('repLink').value = link;
      el('repView').href = link;
      el('repForm').hidden = true; el('repDone').hidden = false; el('repMsg').textContent = '';
      el('repCopy').focus();
    }catch(error){
      el('repMsg').textContent = error.message;
    }finally{
      button.disabled = false;
    }
  });

}

/* Скенерът за дома — /scan (core/scan.py, /api/scan/…).
   На телефона: камерата с кръстче; при „Отбележи“ към сървъра отиват само трите ъгъла
   на телефона (DeviceOrientation) — геометрията се смята там. Картината не се изпраща,
   освен по един кадър на мебел. На компютъра същата страница показва плана на живо.
   Браузърът не дава дълбочина: разстоянието е височината на телефона / tg(наклона). */
import {$, $$, api, t} from './site.js';

const params = new URLSearchParams(location.search);
const AUTO = !params.has('manual');
const CORNERS = AUTO && params.has('corners');           // ъглите на ръка, после сканирането в тях
const VIDEO = AUTO && !CORNERS && !params.has('turn');   // „като видео“: много кадри заедно (scan-video.js) — основният начин
// телефон, сканирал QR кода от компютъра: работи за онзи профил с ключа, без вход (core/scan.py pair)
const KEY = /^[0-9a-f]{32}$/.test(params.get('k') || '') ? params.get('k') : null;
if(KEY){
  const plain = window.fetch.bind(window);
  window.fetch = (url, options = {}) => String(url).startsWith('/api/scan/')
    ? plain(url, {...options, headers: {...(options.headers || {}), 'X-Scan-Key': KEY}}) : plain(url, options);
}
const PHONE = !!KEY || params.has('phone') || (!params.has('watch') && matchMedia('(pointer: coarse)').matches && 'DeviceOrientationEvent' in window);
const ROOMS = ['Дневна', 'Спалня', 'Кухня', 'Баня', 'Коридор', 'Детска стая', 'Кабинет', 'Трапезария'];
const CATS = {sofa: 'Диван', armchair: 'Кресло', bed: 'Легло', wardrobe: 'Гардероб', cabinet: 'Шкаф', tv_stand: 'ТВ шкаф',
  coffee_table: 'Масичка', dining_table: 'Маса', desk: 'Бюро', chair: 'Стол', nightstand: 'Нощно шкафче',
  fridge: 'Хладилник', stove: 'Печка', washer: 'Пералня', dishwasher: 'Съдомиялна', shoe_rack: 'Шкаф за обувки'};
const post = (path, body) => api(path, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)});
const m = mm => (mm / 1000).toLocaleString(document.documentElement.lang === 'bg' ? 'bg-BG' : 'en-GB', {minimumFractionDigits: 2, maximumFractionDigits: 2});

let scan = null;            // състоянието от сървъра
let mode = 'corners';       // corners | opening | furniture
let category = null, skippedHeight = false, samples = [], lastEvent = 0;
let auto = null;            // автоматичното сканиране (scan-auto.js), докато върви

/* --- от ъглите до посоката на камерата: същото като core/scan.py ray() --- */
function ray(a, b, g){
  const r = Math.PI / 180, ca = Math.cos(a * r), sa = Math.sin(a * r), cb = Math.cos(b * r), sb = Math.sin(b * r),
    cg = Math.cos(g * r), sg = Math.sin(g * r);
  return [-(cg * sa * sb + ca * sg), -(sa * sg - ca * cg * sb), -(cb * cg)];
}
/* най-представителното от последните показания (до 0,35 s) и колко мърда ръката */
function steadySample(){
  const now = performance.now(), recent = samples.filter(s => now - s.at < 350);
  if(!recent.length) return null;
  const mean = [0, 0, 0];
  for(const s of recent) for(let i = 0; i < 3; i++) mean[i] += s.d[i] / recent.length;
  let best = recent[0], bestDot = -2, spread = 0;
  for(const s of recent){
    const dot = (s.d[0] * mean[0] + s.d[1] * mean[1] + s.d[2] * mean[2]) / Math.hypot(...mean);
    spread = Math.max(spread, Math.acos(Math.min(1, dot)) * 180 / Math.PI);
    if(dot > bestDot){ bestDot = dot; best = s; }
  }
  return {...best, spread};
}

function toast(text, ok = false){
  const box = $(auto ? '#auto-toast' : '#toast');
  box.textContent = text;
  box.className = 'scan-toast' + (ok ? ' ok' : '');
  box.hidden = false;
  clearTimeout(toast.timer);
  toast.timer = setTimeout(() => { box.hidden = true; }, ok ? 1600 : 4500);
}

/* --- планът: и малкият на телефона, и големият на компютъра --- */
function drawPlan(canvas, s, aim){
  const c = canvas.getContext('2d'), W = canvas.width, H = canvas.height;
  c.clearRect(0, 0, W, H);
  if(!s) return;
  const poly = s.polygon, pts = poly || s.corners;
  const all = [...pts];
  if(!poly) all.push([0, 0]);
  if(aim) all.push(aim);
  if(!all.length) return;
  const xs = all.map(p => p[0]), ys = all.map(p => p[1]);
  const minX = Math.min(...xs), maxX = Math.max(...xs), minY = Math.min(...ys), maxY = Math.max(...ys);
  const pad = W * 0.12, k = Math.min((W - 2 * pad) / Math.max(maxX - minX, 1000), (H - 2 * pad) / Math.max(maxY - minY, 1000));
  const X = x => pad + (x - minX) * k + ((W - 2 * pad) - (maxX - minX) * k) / 2;
  const Y = y => H - pad - (y - minY) * k - ((H - 2 * pad) - (maxY - minY) * k) / 2;
  const light = getComputedStyle(canvas).backgroundColor.includes('248'), ink = light ? '#24301e' : '#fff';
  const big = W > 400;
  c.lineJoin = 'round';
  if(pts.length){
    c.beginPath();
    pts.forEach((p, i) => (i ? c.lineTo(X(p[0]), Y(p[1])) : c.moveTo(X(p[0]), Y(p[1]))));
    if(poly){ c.closePath(); c.fillStyle = light ? '#e3e6d9' : 'rgba(255,255,255,.14)'; c.fill(); }
    c.strokeStyle = ink; c.lineWidth = big ? 4 : 3; c.stroke();
    c.fillStyle = ink;
    for(const p of pts){ c.beginPath(); c.arc(X(p[0]), Y(p[1]), big ? 5 : 4, 0, 7); c.fill(); }
  }
  if(poly){
    c.font = `${big ? 15 : 0}px ui-monospace, monospace`; c.textAlign = 'center'; c.textBaseline = 'middle';
    poly.forEach((a, i) => {
      const b = poly[(i + 1) % poly.length], len = Math.hypot(b[0] - a[0], b[1] - a[1]);
      for(const o of s.openings.filter(o => o.wall === i)){          // отворите — по стената
        const f0 = (o.offset - o.width / 2) / len, f1 = (o.offset + o.width / 2) / len;
        c.beginPath(); c.moveTo(X(a[0] + (b[0] - a[0]) * f0), Y(a[1] + (b[1] - a[1]) * f0));
        c.lineTo(X(a[0] + (b[0] - a[0]) * f1), Y(a[1] + (b[1] - a[1]) * f1));
        c.strokeStyle = o.kind === 'door' ? '#a46c12' : '#3b67fe'; c.lineWidth = big ? 8 : 6; c.stroke();
      }
      if(big){                                                      // дължината — навън от стената
        const mx = (a[0] + b[0]) / 2, my = (a[1] + b[1]) / 2, nx = (b[1] - a[1]) / len, ny = -(b[0] - a[0]) / len;
        c.fillStyle = ink; c.fillText(m(s.walls[i].length_mm), X(mx) + nx * 26, Y(my) - ny * 26);
      }
    });
    for(const f of s.furniture){                                    // мебелите — кутии с лице към стаята
      const r = f.rotation_deg * Math.PI / 180, u = [Math.cos(r), Math.sin(r)], n = [-Math.sin(r), Math.cos(r)];
      const corner = (sx, sy) => [f.centre[0] + u[0] * f.w / 2 * sx + n[0] * f.d / 2 * sy, f.centre[1] + u[1] * f.w / 2 * sx + n[1] * f.d / 2 * sy];
      c.beginPath();
      [[-1, -1], [1, -1], [1, 1], [-1, 1]].forEach(([sx, sy], i) => { const p = corner(sx, sy); i ? c.lineTo(X(p[0]), Y(p[1])) : c.moveTo(X(p[0]), Y(p[1])); });
      c.closePath(); c.fillStyle = light ? 'rgba(59,103,254,.22)' : 'rgba(59,103,254,.55)'; c.fill();
      c.strokeStyle = '#3b67fe'; c.lineWidth = 2; c.stroke();
      if(big){ c.fillStyle = ink; c.font = '13px sans-serif'; c.fillText(t(CATS[f.category] || f.category), X(f.centre[0]), Y(f.centre[1])); }
    }
  } else {
    c.beginPath(); c.arc(X(0), Y(0), big ? 7 : 5, 0, 7); c.fillStyle = '#3b67fe'; c.fill();     // човекът
    if(aim){ c.beginPath(); c.moveTo(X(0), Y(0)); c.lineTo(X(aim[0]), Y(aim[1])); c.strokeStyle = '#3b67fe'; c.lineWidth = 2; c.setLineDash([6, 5]); c.stroke(); c.setLineDash([]); }
  }
}

/* ============================ ТЕЛЕФОНЪТ ============================ */
function stepText(){
  const s = scan;
  if(!s.polygon){
    if(s.corners.length === 1 && !s.ceiling_mm && !skippedHeight)
      return [t('Същият ъгъл — горе'), AUTO ? t('Вдигнете кръстчето право нагоре по същия ъгъл — до тавана или до корниза. Към същата височина ще сочите и при останалите ъгли.')
        : t('Вдигнете кръстчето към същия ъгъл горе, при тавана.')];
    return [t('Ъгъл {номер}', {номер: s.corners.length + 1}),
      s.corners.length ? (AUTO && s.ceiling_mm ? t('Следващият ъгъл по ред — горе, на същата височина като първия. Накрая посочете пак първия ъгъл или натиснете „Затвори стаята“.')
        : t('Следващият ъгъл по ред. Ако е скрит зад мебел — насочете към същия ъгъл при тавана.'))
        : AUTO ? t('Първият ъгъл се мери долу: насочете кръстчето там, където двете стени срещат пода. Изберете ъгъл, който се вижда добре.')
        : t('Застанете в средата на стаята. Насочете кръстчето към ъгъл, където стената среща пода.')];
  }
  if(mode === 'opening') return [t('Врата или прозорец'), s.pending === 'opening'
    ? t('Сега срещуположният ъгъл на отвора — горе, от другата страна.') : t('Долният ъгъл на отвора. За врата — където касата стъпва на пода.')];
  if(mode === 'furniture'){
    if(s.pending === 'furniture-B') return [t('Мебел — втори ъгъл'), t('Другият преден ъгъл на мебелта, пак на пода.')];
    if(s.pending === 'furniture-top') return [t('Мебел — височина'), t('Горният преден ръб на мебелта. Тук се прави и снимка.')];
    return [t('Мебел'), category ? t('Преден ъгъл на мебелта, където стъпва на пода.') : t('Изберете вида на мебелта долу.')];
  }
  const size = t('{площ} m², стени: {стени} м.', {площ: s.area_m2, стени: s.walls.map(w => m(w.length_mm)).join(' · ')});
  if(AUTO && !s.auto?.ok) return [t('Вярна ли е стаята?'), size + ' ' + t('Ако размерите не приличат на истинските — „Назад“ и посочете ъглите пак. Ако са добре — „Сканирай в 3D“, без да мърдате от мястото си.')];
  return [t('Стаята е затворена'), AUTO ? t('Добавете вратите и прозорците, после „Сканирай в 3D“ — мебелите се заснемат сами. Не мърдайте от мястото си.')
    : t('Добавете вратите, прозорците и мебелите, после „Провери“.')];
}
function expectedStep(){
  const s = scan;
  if(!s.polygon) return s.corners.length === 1 && !s.ceiling_mm && !skippedHeight ? 'height' : 'corner';
  return mode === 'opening' ? 'opening' : mode === 'furniture' ? 'furniture' : null;
}
function render(){
  const s = scan, [title, hint] = stepText();
  $('#step-title').textContent = title;
  $('#step-hint').textContent = hint;
  $('#modes').hidden = !s.polygon;
  $$('#modes button').forEach(b => b.classList.toggle('on', b.dataset.mode === mode));
  $('#cats').hidden = !(s.polygon && mode === 'furniture' && !s.pending);
  $$('#cats button').forEach(b => b.classList.toggle('on', b.dataset.cat === category));
  $('#undo').disabled = !s.marks;
  const next = $('#next');
  next.className = 'scan-side';
  if(!s.polygon){
    if(expectedStep() === 'height'){ next.textContent = t('Пропусни'); next.disabled = false; next.dataset.act = 'skip-height'; }
    else { next.textContent = t('Затвори стаята'); next.disabled = s.corners.length < 3; next.dataset.act = 'close'; if(s.corners.length >= 3) next.classList.add('go'); }
  } else if(mode === 'furniture' && s.furniture.length && !s.pending && s.furniture.at(-1).depth_from !== 'измерена'
            && s.furniture.at(-1).depth_from !== t('измерена')){
    next.textContent = t('Заден ъгъл'); next.disabled = false; next.dataset.act = 'back';
  } else if(AUTO && !s.auto?.ok && !s.pending){        // стаята е очертана — следва сканирането на мебелите
    next.textContent = t('Сканирай в 3D'); next.disabled = false; next.dataset.act = 'auto'; next.classList.add('go');
  } else { next.textContent = t('Провери'); next.disabled = false; next.dataset.act = 'check'; next.classList.add('go'); }
  $('#mark').disabled = expectedStep() === null || (mode === 'furniture' && s.polygon && !s.pending && !category);
  drawPlan($('#map'), s);
}
function photo(){
  const v = $('#cam');
  if(!v.videoWidth) return null;
  const k = Math.min(1, 960 / Math.max(v.videoWidth, v.videoHeight)), c = document.createElement('canvas');
  c.width = Math.round(v.videoWidth * k); c.height = Math.round(v.videoHeight * k);
  c.getContext('2d').drawImage(v, 0, 0, c.width, c.height);
  return c.toDataURL('image/jpeg', 0.72);
}
async function send(step, extra = {}){
  const s = steadySample();
  if(!s && step !== 'close') return toast(t('Няма данни от сензора за наклон.'));
  const btn = $('#mark');
  btn.disabled = true;
  samples = [];                                   // следващото отбелязване — само с нови показания
  try{
    scan = await post(`/api/scan/${scan.id}/mark`, {step, ...(s ? {alpha: s.a, beta: s.b, gamma: s.g} : {}), ...extra});
    navigator.vibrate?.(30);
    if(scan.notes?.length) toast(scan.notes.at(-1));
  }catch(er){ toast(er.message); navigator.vibrate?.([60, 60, 60]); }
  render();
}
function live(){
  const s = steadySample(), read = $('#read-dist'), note = $('#read-note');
  $('.scan-cross').classList.toggle('steady', !!s && s.spread < 0.7);
  if(!s || !scan){ read.textContent = '—'; note.textContent = performance.now() - lastEvent > 1500 ? t('няма сигнал от сензора') : ''; }
  else {
    const d = s.d, horiz = Math.hypot(d[0], d[1]), h = scan.height_mm * scan.scale;
    if(d[2] < -0.07){ read.textContent = `${m(h / -d[2] * horiz)} ${t('м')}`; note.textContent = t('до точката на пода'); }
    else if(d[2] > 0.07 && scan.ceiling_mm){ read.textContent = `${m((scan.ceiling_mm - h) / d[2] * horiz)} ${t('м')}`; note.textContent = t('до точката при тавана'); }
    else { read.textContent = '—'; note.textContent = t('насочете към пода или към тавана'); }
    if(!scan.polygon && d[2] < -0.07){
      const dist = h / -d[2], arm = 300 * scan.scale;
      drawPlan($('#map'), scan, [arm * d[0] / horiz + dist * d[0], arm * d[1] / horiz + dist * d[1]]);
    }
  }
  requestAnimationFrame(live);
}
function showCheck(){
  const s = scan;
  $('#live').hidden = true; $('#auto').hidden = true; $('#check').hidden = false;
  drawPlan($('#plan'), s);
  const furn = $('#furn');                              // автоматично намерените мебели: видът е догадка по размерите
  furn.hidden = !(s.auto && s.furniture.length);
  if(!furn.hidden) furn.innerHTML = `<b>${t('Намерени мебели — поправете вида, ако е сгрешен')}</b>` + s.furniture.map((f, i) =>
    `<label><select class="input" data-i="${i}">${Object.entries(CATS).map(([k, v]) => `<option value="${k}"${k === f.category ? ' selected' : ''}>${t(v)}</option>`).join('')}<option value="">${t('Не е мебел — махни')}</option></select><small>${m(f.w)} × ${m(f.d)} × ${m(f.h)} ${t('м')}</small></label>`).join('');
  $('#acc').textContent = `${t('Точност')}: ${s.accuracy} · ${t('площ')} ${s.area_m2?.toLocaleString() ?? '—'} m² · ${t('таван')} ${s.ceiling_mm ? m(s.ceiling_mm) + ' ' + t('м') : t('не е измерен')}`;
  $('#walls').innerHTML = s.walls.map((w, i) => `<span>${t('Стена {номер}', {номер: i + 1})}: <b>${m(w.length_mm)}</b> ${t('м')}</span>`).join('');
  $('#cal-wall').innerHTML = s.walls.map((w, i) => `<option value="${i}">${t('Стена {номер}', {номер: i + 1})} — ${m(w.length_mm)} ${t('м')}</option>`).join('');
  $('#ceil').value = s.ceiling_mm ? Math.round(s.ceiling_mm / 10) : '';
  $('#check-error').hidden = true;
}
let resumeAuto = () => {};
async function startPhone(){
  for(const id of ['lead', 'facts']){ $(`#${id}-auto`).hidden = !AUTO; $(`#${id}-manual`).hidden = AUTO; }
  $('#to-manual').hidden = !AUTO; $('#to-auto').hidden = VIDEO; $('#to-corners').hidden = !AUTO || CORNERS; $('#to-turn').hidden = !VIDEO;
  if(KEY){
    $('#paired').hidden = false;
    $('#to-manual').href = `/scan?k=${KEY}&manual`; $('#to-auto').href = `/scan?k=${KEY}`; $('#to-corners').href = `/scan?k=${KEY}&corners`; $('#to-turn').href = `/scan?k=${KEY}&turn`;
    $$('.scan-logo').forEach(a => a.removeAttribute('href'));
  }
  $('#s-room').innerHTML = ROOMS.map(r => `<option value="${r}">${t(r)}</option>`).join('');
  $('#cats').innerHTML = Object.entries(CATS).map(([k, v]) => `<button type="button" data-cat="${k}">${t(v)}</button>`).join('');
  $('#start-form').addEventListener('submit', async e => {
    e.preventDefault();
    const err = $('#start-error'), go = $('#start-go');
    err.hidden = true; go.disabled = true;
    try{
      // първо разрешенията — докато натискането още „важи“ (iOS ги дава само при жест)
      let motion = 'granted';
      if(typeof DeviceOrientationEvent?.requestPermission === 'function'){
        try{ motion = await DeviceOrientationEvent.requestPermission(); }catch{ motion = 'unknown'; }
      }
      let stream;
      try{ stream = await navigator.mediaDevices.getUserMedia({video: {facingMode: {ideal: 'environment'}, width: {ideal: 1280}, height: {ideal: 960}}, audio: false}); }
      catch{ throw new Error(t('Няма достъп до камерата. Разрешете я за този сайт и опитайте пак.')); }
      $('#cam').srcObject = stream;
      addEventListener('deviceorientation', ev => {
        if(ev.alpha == null || ev.beta == null || ev.gamma == null) return;
        lastEvent = performance.now();
        samples.push({a: ev.alpha, b: ev.beta, g: ev.gamma, d: ray(ev.alpha, ev.beta, ev.gamma), at: lastEvent});
        if(samples.length > 60) samples = samples.slice(-60);
      });
      if(motion !== 'granted'){
        // отговорът на запитването не е окончателен (различните браузъри го дават различно):
        // отказ е, само ако и сензорът наистина мълчи
        await new Promise(r => setTimeout(r, 1200));
        if(!samples.length){
          stream.getTracks().forEach(tr => tr.stop());
          throw new Error(t('Без достъп до движението на телефона не може да се мери. Разрешете го и опитайте пак.'));
        }
      }
      scan = await post('/api/scan/start', {name: $('#s-name').value, room: $('#s-room').value,
        height_cm: parseFloat($('#s-height').value.replace(',', '.')), auto: AUTO, video: VIDEO});
      if(AUTO){
        // 1) ъглите с кръстчето (долу), 2) сканирането — моделът ляга в отбелязаната стая
        const {run} = await import(VIDEO ? './scan-video.js' : './scan-auto.js');
        resumeAuto = () => {
          $('#check').hidden = true; $('#live').hidden = true; $('#auto').hidden = false;
          auto = run({scan, stream, samples: () => samples, post, toast,
            done: state => { scan = state; auto.stop(); auto = null; showCheck(); }});
        };
      }
      $('#start').hidden = true;
      if(AUTO && !CORNERS) resumeAuto();                 // стаята се очертава сама, от тавана
      else { $('#live').hidden = false; render(); live(); }
      navigator.wakeLock?.request('screen').catch(() => {});
    }catch(er){ err.textContent = er.message; err.hidden = false; }
    go.disabled = false;
  });
  $('#mark').addEventListener('click', () => {
    const step = expectedStep();
    if(!step) return;
    const extra = {};
    if(step === 'furniture'){
      if(!scan.pending) extra.category = category;
      if(scan.pending === 'furniture-top') extra.photo_jpeg = photo();
    }
    send(step, extra);
  });
  $('#undo').addEventListener('click', () => send('undo'));
  $('#next').addEventListener('click', e => {
    const act = e.currentTarget.dataset.act;
    if(act === 'skip-height'){ skippedHeight = true; render(); }
    else if(act === 'close') send('close');
    else if(act === 'back') send('furniture-back');
    else if(act === 'auto') resumeAuto();
    else showCheck();
  });
  $('#modes').addEventListener('click', e => {
    const b = e.target.closest('button');
    if(!b) return;
    if(b.dataset.mode === 'check') return showCheck();
    mode = b.dataset.mode; render();
  });
  $('#cats').addEventListener('click', e => { const b = e.target.closest('button'); if(b){ category = b.dataset.cat; render(); } });
  $('#back-to-scan').addEventListener('click', () => {
    if(scan.auto) return resumeAuto();
    $('#check').hidden = true; $('#live').hidden = false; render();
  });
  $('#furn').addEventListener('change', async e => {
    const select = e.target.closest('select');
    if(!select) return;
    try{ scan = await post(`/api/scan/${scan.id}/mark`, {step: 'category', index: +select.dataset.i, category: select.value}); showCheck(); }
    catch(er){ fail(er); }
  });
  const fail = er => { const p = $('#check-error'); p.textContent = er.message; p.hidden = false; };
  $('#cal-form').addEventListener('submit', async e => {
    e.preventDefault();
    try{
      scan = await post(`/api/scan/${scan.id}/mark`, {step: 'calibrate', wall: +$('#cal-wall').value,
        length_mm: parseFloat($('#cal-length').value.replace(',', '.')) * 10});
      showCheck();
    }catch(er){ fail(er); }
  });
  $('#ceil').addEventListener('change', async e => {
    try{ scan = await post(`/api/scan/${scan.id}/mark`, {step: 'ceiling', ceiling_mm: parseFloat(e.target.value.replace(',', '.')) * 10}); showCheck(); }
    catch(er){ fail(er); }
  });
  $('#finish').addEventListener('click', async e => {
    e.currentTarget.disabled = true;
    try{
      const done = await post(`/api/scan/${scan.id}/finish`, {});
      $('#cam').srcObject?.getTracks().forEach(tr => tr.stop());
      if(KEY){                                           // планът е в профила на компютъра — отваря се там
        $('#check').hidden = true; $('#handed').hidden = false;
        $('#again').href = `/scan?k=${KEY}${AUTO ? (CORNERS ? '&corners' : VIDEO ? '' : '&turn') : '&manual'}`;
      } else location.href = `/upload#plan/${done.plan}`;
    }catch(er){ fail(er); e.currentTarget.disabled = false; }
  });
}

/* ============================ КОМПЮТЪРЪТ ============================ */
async function startWatch(){
  $('#start').hidden = true; $('#watch').hidden = false;
  $('#watch-url').textContent = `${location.host}/scan`;
  post('/api/scan/pair', {}).then(pair => {             // QR кодът: телефонът работи за този профил, без вход
    $('#pair-qr').src = 'data:image/svg+xml;utf8,' + encodeURIComponent(pair.qr);
    $('#pair-qr').dataset.url = pair.url;
    $('#pair').hidden = false;
  }).catch(() => {});
  let current = null, cloud = null, cloudOf = null, epoch = 0;
  const show = s => {
    // сканирането току-що завърши на телефона → планът се отваря тук
    if(s.plan && current && current.id === s.id && !current.plan){ location.href = `/upload#plan/${s.plan}`; return; }
    current = s;
    $('#pair').classList.toggle('small', !s.plan);
    drawPlan($('#watch-plan'), s);
    $('#watch-plan').hidden = !!s.auto && !s.polygon;
    $('#watch-cloud').hidden = !s.auto;
    if(cloud && s.auto && s.auto.epoch !== epoch){ epoch = s.auto.epoch; cloud.reset(); }   // моделът е построен наново
    if(cloud && s.auto?.room) cloud.setRoom(s.auto.room);
    cloud?.setEye(s.height_mm);
    cloud?.setPosition(s.auto?.pos || s.auto?.walk?.pos || null);
    if(s.auto && cloudOf !== s.id){                      // автоматичното сканиране: 3D моделът на живо
      const id = cloudOf = s.id;
      epoch = s.auto.epoch;
      import(s.auto.video ? './scan-video.js' : './scan-auto.js').then(m => {
        const View = m.MeshView || m.CloudView, followCloud = m.followMesh || m.followCloud;
        if(cloud && !(cloud instanceof View)){ cloud.dispose(); cloud = null; }
        if(cloud) cloud.reset(); else cloud = new View($('#watch-cloud'), {orbit: true});
        if(current?.auto?.room) cloud.setRoom(current.auto.room);
        cloud.setEye(current?.height_mm);
        followCloud(cloud, id, () => cloudOf === id);
      });
    }
    $('#watch-lead').textContent = s.plan ? t('Сканирането е завършено — планът се строи в 3D.')
      : s.auto?.video ? t('Сканира се „{име}“ — {стая}. Моделът се обновява на всеки десетина секунди; въртете го с мишката.', {име: s.name, стая: t(s.room)})
      : s.auto ? t('Сканира се „{име}“ — {стая}. Моделът расте с всеки кадър; въртете го с мишката.', {име: s.name, стая: t(s.room)})
      : t('Сканира се „{име}“ — {стая}. Планът се обновява с всяко отбелязване.', {име: s.name, стая: t(s.room)});
    const info = [s.auto ? `${t('кадри')}: ${s.auto.video ? s.auto.frames.length : s.auto.ok}` : null, `${t('ъгли')}: ${s.corners.length}`, s.area_m2 ? `${t('площ')}: ${s.area_m2} m²` : null,
      s.ceiling_mm ? `${t('таван')}: ${m(s.ceiling_mm)} ${t('м')}` : null, `${t('отвори')}: ${s.openings.length}`,
      `${t('мебели')}: ${s.furniture.length}`, `${t('Точност')}: ${s.accuracy}`].filter(Boolean);
    $('#watch-info').innerHTML = info.map(x => `<span>${x}</span>`).join('')
      + (s.plan ? `<span><a href="/upload#plan/${s.plan}">${t('Отвори плана')}</a></span>` : '');
  };
  for(;;){
    try{
      if(!current || current.plan){
        const latest = (await api('/api/scan/latest')).scan;
        if(latest && (!current || latest.id !== current.id || latest.version !== current.version)) show(latest);
        else await new Promise(r => setTimeout(r, 3000));
      } else {
        const next = await api(`/api/scan/${current.id}?wait=${current.version}`);     // чака следващото отбелязване
        if(next.version !== current.version) show(next);
        else {                                                                        // тихо е — да не е започнато ново
          const latest = (await api('/api/scan/latest')).scan;
          if(latest && latest.id !== current.id) show(latest);
        }
      }
    }catch{ await new Promise(r => setTimeout(r, 4000)); }
  }
}

(PHONE ? startPhone : startWatch)();

/* Фотореалистичен изглед („AI Render“) — текущият кадър става снимка.

   Ходът: заснемане от точната камера (без да я мърда) в съотношение, което
   моделът дава → маркиране на зоната (или целият изглед) → сървърът
   (core/ai_render.py) пита Gemini с кадъра, маската и снимките на
   продуктите → сравнение 3D ↔ снимка.

   Маркирането е векторно (щрихи, многоъгълници, обръщане) в пикселите на
   кадъра и се растеризира в неговата резолюция — маската е пиксел по пиксел
   със същия размер. Кои предмети се виждат, се знае от проход с цвят по
   предмет (не от предположение по екрана). */

const ASPECTS = {'1:1': 1, '4:3': 4 / 3, '3:4': 3 / 4, '3:2': 3 / 2, '2:3': 2 / 3, '5:4': 5 / 4, '4:5': 4 / 5,
                 '16:9': 16 / 9, '9:16': 9 / 16, '21:9': 21 / 9};
const LONG_EDGE = 2048;            // кадърът — 2K по дългата страна (моделът връща 2K)
const ID_SCALE = 2;                // проходът „кой предмет е тук“ — на половин резолюция (и силуетите на предметите)
const SNAP_SHARE = 0.08;           // маркирана част от предмет, над която той влиза в маската цял
const TOOLS = ['brush', 'lasso', 'polygon', 'rect'];
const KEYS = {b: 'brush', l: 'lasso', p: 'polygon', r: 'rect'};

const ICON = {
  spark: '<path d="M12 3v3M12 18v3M3 12h3M18 12h3M5.6 5.6l2.1 2.1M16.3 16.3l2.1 2.1M5.6 18.4l2.1-2.1M16.3 7.7l2.1-2.1"/><circle cx="12" cy="12" r="3.2"/>',
  brush: '<path d="M18.5 3.5a2.1 2.1 0 0 1 3 3L11 17l-4 1 1-4z"/><path d="M7 18c-1.5 0-3 1-3 3h3a3 3 0 0 0 3-3"/>',
  lasso: '<ellipse cx="12" cy="9" rx="8" ry="5"/><path d="M8 13.5c-1 1.5-.5 3 1 3.5s1 2-.5 3.5"/>',
  polygon: '<path d="M5 18 4 7l8-4 8 6-3 10z"/><circle cx="5" cy="18" r="1.4"/><circle cx="4" cy="7" r="1.4"/><circle cx="12" cy="3" r="1.4"/><circle cx="20" cy="9" r="1.4"/><circle cx="17" cy="19" r="1.4"/>',
  rect: '<rect x="4" y="5" width="16" height="14" rx="1.5" stroke-dasharray="3 2.4"/>',
  add: '<path d="M12 5v14M5 12h14"/>',
  sub: '<path d="M5 12h14"/>',
  undo: '<path d="M9 14 4 9l5-5"/><path d="M4 9h10a6 6 0 0 1 0 12h-3"/>',
  redo: '<path d="m15 14 5-5-5-5"/><path d="M20 9H10a6 6 0 0 0 0 12h3"/>',
  clear: '<path d="M4 7h16M10 11v6M14 11v6M6 7l1 13h10l1-13M9 7V4h6v3"/>',
  invert: '<circle cx="12" cy="12" r="8"/><path d="M12 4a8 8 0 0 1 0 16z" fill="currentColor" stroke="none"/>',
  zoomIn: '<circle cx="11" cy="11" r="6.5"/><path d="M20 20l-4.4-4.4M11 8v6M8 11h6"/>',
  zoomOut: '<circle cx="11" cy="11" r="6.5"/><path d="M20 20l-4.4-4.4M8 11h6"/>',
  fit: '<path d="M4 9V4h5M20 9V4h-5M4 15v5h5M20 15v5h-5"/>',
  close: '<path d="M6 6l12 12M18 6 6 18"/>',
  snap: '<path d="M6 19V9l6-5 6 5v10z" stroke-dasharray="2.6 2"/><path d="M9 19v-5h6v5"/>',
};
const svg = name => `<svg viewBox="0 0 24 24" aria-hidden="true">${ICON[name]}</svg>`;

const CSS = `
.air{position:fixed;inset:0;z-index:60;display:flex;flex-direction:column;background:#120e2b;color:#f3eeff;font:14px/1.45 var(--font);
  animation:air-in .18s ease both}
@keyframes air-in{from{opacity:0}}
.air[hidden]{display:none}
.air-top{display:flex;align-items:center;gap:14px;padding:12px 16px;border-bottom:1px solid rgba(255,255,255,.08)}
.air-title{display:flex;flex-direction:column;gap:1px;margin-right:auto;min-width:0}
.air-title b{font-size:15px;font-weight:600;letter-spacing:-.01em}
.air-title span{font-size:12px;color:rgba(243,238,255,.6);white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.air-btn.air-mobile{display:none}
.air.gate-only{background:rgba(15,11,38,.42);backdrop-filter:blur(6px);-webkit-backdrop-filter:blur(6px)}
.air.gate-only .air-top,.air.gate-only .air-side,.air.gate-only canvas{display:none}
.air.gate-only .air-stage{background:transparent}
.air-gate .air-card{max-width:460px}
.air-chip{padding:4px 10px;border-radius:999px;background:rgba(167,150,255,.14);color:#cfc6ff;font-size:12px;font-variant-numeric:tabular-nums;white-space:nowrap}
.air-btn{display:inline-flex;align-items:center;gap:7px;height:36px;padding:0 14px;border:1px solid rgba(255,255,255,.14);border-radius:10px;
  background:rgba(255,255,255,.06);color:#f3eeff;font:500 13px var(--font);cursor:pointer;white-space:nowrap}
.air-btn:hover{background:rgba(255,255,255,.12)}
.air-btn:disabled{opacity:.4;cursor:default}
.air-btn.primary{background:var(--accent);border-color:transparent;color:#fff}
.air-btn.primary:hover{filter:brightness(1.08)}
.air-btn svg,.air-tool svg{width:18px;height:18px;fill:none;stroke:currentColor;stroke-width:1.6;stroke-linecap:round;stroke-linejoin:round}
.air-btn:focus-visible,.air-tool:focus-visible{outline:2px solid #a796ff;outline-offset:2px}
.air-main{position:relative;flex:1;min-height:0;display:flex}
.air-stage{position:relative;flex:1;min-width:0;overflow:hidden;touch-action:none;
  background:#0d0a20 radial-gradient(circle at 50% 40%,#1b1545,#0d0a20 70%)}
.air-stage canvas{position:absolute;inset:0;width:100%;height:100%;display:block}
.air-stage[data-tool="brush"]{cursor:none}
.air-stage[data-tool="lasso"],.air-stage[data-tool="polygon"],.air-stage[data-tool="rect"]{cursor:crosshair}
.air-stage.panning{cursor:grabbing !important}
.air-bar{position:absolute;left:50%;bottom:16px;transform:translateX(-50%);display:flex;align-items:center;gap:6px;padding:6px;
  border-radius:16px;background:rgba(255,255,255,.92);color:var(--ink);box-shadow:0 18px 50px rgba(0,0,0,.35);
  backdrop-filter:blur(16px);-webkit-backdrop-filter:blur(16px);max-width:calc(100% - 24px);overflow-x:auto}
.air-group{display:flex;align-items:center;gap:2px}
.air-group + .air-group{padding-left:6px;border-left:1px solid var(--line)}
.air-tool{display:flex;flex-direction:column;align-items:center;justify-content:center;gap:3px;min-width:52px;height:50px;padding:0 6px;border:0;
  border-radius:11px;background:transparent;color:var(--ink);font:500 10.5px var(--font);cursor:pointer}
.air-tool:hover{background:var(--chip)}
.air-tool[aria-pressed="true"]{background:var(--accent);color:#fff}
.air-tool:disabled{opacity:.35;cursor:default;background:transparent}
.air-range{display:flex;flex-direction:column;gap:2px;padding:0 8px;font:500 10.5px var(--font);color:var(--muted);min-width:96px}
.air-range input{width:100%;accent-color:var(--accent)}
.air-side{width:300px;flex:none;display:flex;flex-direction:column;gap:14px;padding:16px;border-left:1px solid rgba(255,255,255,.08);overflow:auto}
.air-side h3{margin:0;font-size:11px;letter-spacing:.12em;text-transform:uppercase;color:rgba(243,238,255,.55)}
.air-side p{margin:0;color:rgba(243,238,255,.75);font-size:13px}
.air-side kbd{padding:0 5px;border:1px solid rgba(255,255,255,.2);border-radius:4px;font:600 11px/1.5 ui-monospace,monospace}
.air-objects{display:grid;gap:6px;margin:0;padding:0;list-style:none}
.air-objects li{display:flex;justify-content:space-between;gap:8px;padding:7px 9px;border-radius:9px;background:rgba(255,255,255,.05);font-size:12.5px}
.air-objects li small{color:rgba(243,238,255,.55);white-space:nowrap}
.air-objects li.ref::before{content:"";flex:none;width:6px;height:6px;margin:6px 0 0;border-radius:50%;background:#a796ff}
.air-objects li span{flex:1;min-width:0}
.air-go{display:grid;gap:8px;margin-top:auto}
.air-note{font-size:12px !important;color:rgba(243,238,255,.55) !important}
.air-progress{position:absolute;inset:0;display:grid;place-items:center;background:rgba(13,10,32,.55);backdrop-filter:blur(3px)}
.air-progress[hidden]{display:none}
.air-card{display:grid;gap:12px;min-width:min(340px,90vw);padding:20px 22px;border-radius:16px;background:rgba(18,14,43,.94);
  border:1px solid rgba(167,150,255,.22);box-shadow:0 30px 80px rgba(0,0,0,.45)}
.air-steps{display:grid;gap:8px;margin:0;padding:0;list-style:none}
.air-steps li{display:flex;align-items:center;gap:10px;color:rgba(243,238,255,.45);font-size:13.5px}
.air-steps li::before{content:"";width:8px;height:8px;border-radius:50%;background:rgba(243,238,255,.18);flex:none}
.air-steps li.on{color:#fff}
.air-steps li.on::before{background:#a796ff;box-shadow:0 0 0 4px rgba(167,150,255,.18);animation:air-pulse 1.2s ease-in-out infinite}
.air-steps li.done{color:rgba(243,238,255,.7)}
.air-steps li.done::before{background:#7fd6a0}
@keyframes air-pulse{50%{box-shadow:0 0 0 7px rgba(167,150,255,.06)}}
.air-elapsed{font-size:12px;color:rgba(243,238,255,.5);font-variant-numeric:tabular-nums}
.air-error{color:#ffb4a8;font-size:13.5px}
.air-compare{position:absolute;inset:0;display:grid;place-items:center;padding:18px}
.air-compare[hidden]{display:none}
.air-frame{position:relative;max-width:100%;max-height:100%;user-select:none;touch-action:none;border-radius:6px;overflow:hidden;
  box-shadow:0 20px 60px rgba(0,0,0,.45)}
.air-frame img{display:block;max-width:100%;max-height:calc(100vh - 150px);pointer-events:none}
.air-frame .after{position:absolute;inset:0;width:100%;height:100%;clip-path:inset(0 0 0 var(--cut,50%))}
.air-handle{position:absolute;top:0;bottom:0;left:var(--cut,50%);width:2px;margin-left:-1px;background:#fff;cursor:ew-resize;
  box-shadow:0 0 0 1px rgba(0,0,0,.15)}
.air-handle::after{content:"";position:absolute;top:50%;left:50%;width:38px;height:38px;margin:-19px 0 0 -19px;border-radius:50%;
  background:#fff center/20px no-repeat url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24' fill='none' stroke='%231c1446' stroke-width='2' stroke-linecap='round' stroke-linejoin='round'%3E%3Cpath d='m9 7-5 5 5 5M15 7l5 5-5 5'/%3E%3C/svg%3E");
  box-shadow:0 6px 18px rgba(0,0,0,.3)}
.air-label{position:absolute;top:12px;padding:3px 9px;border-radius:999px;background:rgba(18,14,43,.72);color:#fff;font:600 11px var(--font);
  letter-spacing:.06em;text-transform:uppercase;pointer-events:none}
.air-label.l{left:12px}
.air-label.r{right:12px}
.air-gate{position:absolute;inset:0;display:grid;place-items:center;padding:20px}
.air-gate[hidden]{display:none}
.air-gate .air-card p{margin:0;color:rgba(243,238,255,.8)}
.air-gate .air-card .air-go{display:flex;gap:8px;flex-wrap:wrap}
@media (max-width:820px){
  .air-side{position:absolute;right:0;top:0;bottom:0;width:min(300px,86vw);background:#120e2b;transform:translateX(100%);transition:transform .2s}
  .air.side-open .air-side{transform:none}
  .air-top .air-chip{display:none}
  .air-btn.air-mobile{display:inline-flex}
  .air-top{flex-wrap:wrap;gap:8px}
  .air-title{flex-basis:100%}
}
@media (prefers-reduced-motion:reduce){.air,.air-steps li.on::before{animation:none}}
`;

export function setupAiRender(ctx){
  const {THREE, renderer, scene, camera, tr} = ctx;
  const planId = (location.pathname.match(/^\/plans\/([0-9a-f]{12})\//) || [])[1] || null;

  document.head.insertAdjacentHTML('beforeend', `<style>${CSS}</style>`);
  const root = document.createElement('div');
  root.className = 'air';
  root.hidden = true;
  root.setAttribute('role', 'dialog');
  root.setAttribute('aria-modal', 'true');
  root.setAttribute('aria-label', tr('Фотореалистичен изглед'));
  root.innerHTML = `
    <div class="air-top">
      <div class="air-title"><b>${tr('Фотореалистичен изглед')}</b><span data-sub>${tr('Маркирайте какво да стане реално — или целия изглед.')}</span></div>
      <span class="air-chip" data-usage hidden></span>
      <button class="air-btn primary air-mobile" data-act="generate" data-mobile-go>${svg('spark')}${tr('Направи реалистично')}</button>
      <button class="air-btn air-mobile" data-act="side">${tr('Предмети')}</button>
      <button class="air-btn" data-act="back">${svg('close')}${tr('Към 3D')}</button>
    </div>
    <div class="air-main">
      <div class="air-stage" data-stage>
        <canvas data-view></canvas>
        <div class="air-bar" data-bar role="toolbar" aria-label="${tr('Маркиране')}">
          <div class="air-group" role="group" aria-label="${tr('Инструмент')}">
            ${TOOLS.map(t => `<button class="air-tool" data-tool="${t}" aria-pressed="false" title="${tr({brush: 'Четка (B)', lasso: 'Ласо (L)', polygon: 'Многоъгълник (P)', rect: 'Правоъгълник (R)'}[t])}">${svg(t)}<span>${tr({brush: 'Четка', lasso: 'Ласо', polygon: 'Многоъгълник', rect: 'Правоъгълник'}[t])}</span></button>`).join('')}
          </div>
          <div class="air-group" role="group" aria-label="${tr('Действие')}">
            <button class="air-tool" data-mode="add" aria-pressed="true" title="${tr('Добави към маркираното (Shift)')}">${svg('add')}<span>${tr('Добави')}</span></button>
            <button class="air-tool" data-mode="sub" aria-pressed="false" title="${tr('Извади от маркираното (Alt)')}">${svg('sub')}<span>${tr('Извади')}</span></button>
            <button class="air-tool" data-act="snap" aria-pressed="true" title="${tr('Засегнатият предмет влиза в маркираното цял (O)')}">${svg('snap')}<span>${tr('Цели предмети')}</span></button>
          </div>
          <div class="air-group">
            <label class="air-range" data-size-wrap>${tr('Четка')} <input type="range" min="4" max="400" value="60" data-size aria-label="${tr('Размер на четката')}"></label>
            <label class="air-range">${tr('Мек ръб')} <input type="range" min="0" max="48" value="8" data-feather aria-label="${tr('Мек ръб')}"></label>
          </div>
          <div class="air-group">
            <button class="air-tool" data-act="undo" title="${tr('Отмени (Ctrl+Z)')}">${svg('undo')}<span>${tr('Отмени')}</span></button>
            <button class="air-tool" data-act="redo" title="${tr('Повтори (Ctrl+Y)')}">${svg('redo')}<span>${tr('Повтори')}</span></button>
            <button class="air-tool" data-act="invert" title="${tr('Обърни маркираното (I)')}">${svg('invert')}<span>${tr('Обърни')}</span></button>
            <button class="air-tool" data-act="clear" title="${tr('Изчисти (Delete)')}">${svg('clear')}<span>${tr('Изчисти')}</span></button>
          </div>
          <div class="air-group">
            <button class="air-tool" data-act="zoomOut" title="${tr('Отдалечи (−)')}">${svg('zoomOut')}</button>
            <button class="air-tool" data-act="fit" title="${tr('Целият кадър (0)')}">${svg('fit')}</button>
            <button class="air-tool" data-act="zoomIn" title="${tr('Приближи (+)')}">${svg('zoomIn')}</button>
          </div>
        </div>
        <div class="air-progress" data-progress hidden>
          <div class="air-card" role="status" aria-live="polite">
            <ul class="air-steps" data-steps></ul>
            <span class="air-elapsed" data-elapsed></span>
            <p class="air-error" data-error hidden></p>
            <div class="air-go" data-error-actions hidden>
              <button class="air-btn primary" data-act="retry">${tr('Опитай пак')}</button>
              <button class="air-btn" data-act="edit">${tr('Към маркирането')}</button>
            </div>
          </div>
        </div>
        <div class="air-compare" data-compare hidden>
          <div class="air-frame" data-frame>
            <img data-before alt="${tr('3D изгледът')}">
            <img class="after" data-after alt="${tr('Фотореалистичният изглед')}">
            <span class="air-label l">3D</span><span class="air-label r">${tr('Реалистичен')}</span>
            <div class="air-handle" data-handle role="slider" tabindex="0" aria-label="${tr('Сравнение 3D ↔ реалистичен')}" aria-valuemin="0" aria-valuemax="100" aria-valuenow="50"></div>
          </div>
        </div>
        <div class="air-gate" data-gate hidden><div class="air-card"><b data-gate-title></b><p data-gate-text></p><div class="air-go" data-gate-actions></div></div></div>
      </div>
      <aside class="air-side" data-side>
        <div><h3>${tr('Какво ще се направи')}</h3></div>
        <p data-hint></p>
        <div><h3>${tr('Предмети в кадъра')}</h3></div>
        <ul class="air-objects" data-objects></ul>
        <p class="air-note">${tr('Предметите с точка са истински продукти — моделът получава и снимката им от магазина, за да ги покаже точно такива.')}</p>
        <div class="air-go" data-go>
          <button class="air-btn primary" data-act="generate">${svg('spark')}<span data-generate-label>${tr('Направи реалистично')}</span></button>
          <p class="air-note">${tr('Камерата, стените, мебелите и размерите остават същите — променя се само реализмът.')}</p>
        </div>
        <div class="air-go" data-result-actions hidden>
          <button class="air-btn primary" data-act="regenerate">${tr('Направи отново')}</button>
          <button class="air-btn" data-act="download">${tr('Изтегли')}</button>
          <button class="air-btn" data-act="fullscreen">${tr('Цял екран')}</button>
          <button class="air-btn" data-act="edit">${tr('Промени маркираното')}</button>
          <button class="air-btn" data-act="back">${tr('Към 3D')}</button>
        </div>
      </aside>
    </div>`;
  document.body.appendChild(root);
  const $ = s => root.querySelector(s);
  const stage = $('[data-stage]'), view = $('[data-view]'), vg = view.getContext('2d');

  // ---------------------------------------------------------------- състояние
  let shot = null;          // {canvas, w, h, aspect, ids, idW, idH, pieces, camera}
  let ops = [], undone = [], live = null;
  let tool = 'brush', mode = 'add', brush = 60, feather = 8;
  let base = null;          // растерът на приетите операции (в пикселите на кадъра)
  let snap = true, snapped = null;   // „цели предмети“: маркираното + силуетите на засегнатите предмети
  let vt = {s: 1, x: 0, y: 0};
  let status = null, job = null, poll = null, started = 0, lastRequest = null, phase = 'select';
  const pointers = new Map();
  let panning = null, pinch = null, hover = null, spaceDown = false;

  // ---------------------------------------------------------------- заснемането
  function chooseAspect(w, h){
    const r = w / h;
    return Object.keys(ASPECTS).reduce((a, b) => Math.abs(ASPECTS[b] - r) / ASPECTS[b] < Math.abs(ASPECTS[a] - r) / ASPECTS[a] ? b : a);
  }

  function capture(){
    const vw = renderer.domElement.clientWidth || renderer.domElement.width;
    const vh = renderer.domElement.clientHeight || renderer.domElement.height;
    const aspect = chooseAspect(vw, vh), a = ASPECTS[aspect], av = vw / vh;
    // кадърът: съотношението на модела, изрязано от средата на изгледа — камерата не се пипа
    const cw = av > a ? a / av : 1, ch = av > a ? 1 : av / a;
    const W = a >= 1 ? LONG_EDGE : Math.round(LONG_EDGE * a), H = a >= 1 ? Math.round(LONG_EDGE / a) : LONG_EDGE;
    const FW = Math.round(W / cw), FH = Math.round(H / ch);
    const savedRatio = renderer.getPixelRatio();
    const hidden = ctx.helpers().filter(o => o && o.visible);
    hidden.forEach(o => { o.visible = false; });
    ctx.fullDetail(true);
    const canvas = Object.assign(document.createElement('canvas'), {width: W, height: H});
    let ids;
    try{
      renderer.setPixelRatio(1);
      renderer.setSize(FW, FH, false);
      camera.aspect = FW / FH;
      camera.updateProjectionMatrix();
      ctx.draw();
      canvas.getContext('2d').drawImage(renderer.domElement, (FW - W) / 2, (FH - H) / 2, W, H, 0, 0, W, H);
      ids = idPass(FW, FH, W, H);
    }finally{
      hidden.forEach(o => { o.visible = true; });
      ctx.fullDetail(false);
      renderer.setPixelRatio(savedRatio);
      ctx.resize();
      ctx.draw();
    }
    return {canvas, w: W, h: H, aspect, ...ids,
            camera: {position: camera.position.toArray().map(v => +v.toFixed(4)),
                     quaternion: camera.quaternion.toArray().map(v => +v.toFixed(6)),
                     fov: +camera.fov.toFixed(3), aspect: +(W / H).toFixed(4), mode: ctx.mode()}};
  }

  /* Кой предмет е във всеки пиксел: всеки предмет в свой цвят, всичко друго
     черно (и пак закрива), на четвърт резолюция. */
  function idPass(FW, FH, W, H){
    const w = Math.round(FW / ID_SCALE), h = Math.round(FH / ID_SCALE);
    const target = new THREE.WebGLRenderTarget(w, h, {depthBuffer: true});
    const pieces = ctx.furniture().children.filter(p => p.visible);
    const saved = [], made = [];
    const blacks = new Map();
    const black = m => {
      const key = m?.clippingPlanes?.length ? m.clippingPlanes : null;
      if(!blacks.has(key)){
        const b = new THREE.MeshBasicMaterial({color: 0x000000, toneMapped: false, clippingPlanes: key, side: THREE.DoubleSide});
        blacks.set(key, b);
        made.push(b);
      }
      return blacks.get(key);
    };
    const owner = new Map();
    pieces.forEach((p, i) => p.traverse(o => { if(o.isMesh) owner.set(o, i + 1); }));
    scene.traverse(o => {
      if(o.isMesh){
        saved.push([o, o.material, o.visible]);
        const i = owner.get(o);
        if(i){
          const m = new THREE.MeshBasicMaterial({toneMapped: false, side: THREE.DoubleSide,
            clippingPlanes: (Array.isArray(o.material) ? o.material[0] : o.material)?.clippingPlanes || null});
          m.color.setRGB((i & 255) / 255, ((i >> 8) & 255) / 255, 0.5);
          made.push(m);
          o.material = m;
        }else{
          const transparent = (Array.isArray(o.material) ? o.material[0] : o.material)?.transparent;
          if(transparent) o.visible = false;      // стъклото и сиянията не закриват
          else o.material = black(Array.isArray(o.material) ? o.material[0] : o.material);
        }
      }else if(o.isLine || o.isPoints || o.isSprite){
        saved.push([o, o.material, o.visible]);
        o.visible = false;
      }
    });
    const bg = scene.background, fog = scene.fog, clear = renderer.getClearColor(new THREE.Color()), alpha = renderer.getClearAlpha();
    scene.background = null; scene.fog = null;
    const pixels = new Uint8Array(w * h * 4);
    try{
      renderer.setRenderTarget(target);
      renderer.setClearColor(0x000000, 1);
      renderer.clear();
      renderer.render(scene, camera);
      renderer.readRenderTargetPixels(target, 0, 0, w, h, pixels);
    }finally{
      renderer.setRenderTarget(null);
      renderer.setClearColor(clear, alpha);
      scene.background = bg; scene.fog = fog;
      saved.forEach(([o, m, v]) => { o.material = m; o.visible = v; });
      made.forEach(m => m.dispose());
      target.dispose();
    }
    // изрязването на кадъра и обръщането по вертикала (WebGL чете отдолу нагоре)
    const iw = Math.round(W / ID_SCALE), ih = Math.round(H / ID_SCALE);
    const ox = Math.round((w - iw) / 2), oy = Math.round((h - ih) / 2);
    const out = new Uint16Array(iw * ih);
    for(let y = 0; y < ih; y++){
      const sy = h - 1 - (y + oy);
      for(let x = 0; x < iw; x++){
        const k = (sy * w + x + ox) * 4;
        if(pixels[k + 2] < 64 || pixels[k + 2] > 192) continue;    // не е цвят на предмет
        out[y * iw + x] = pixels[k] + (pixels[k + 1] << 8);
      }
    }
    return {ids: out, idW: iw, idH: ih, pieces};
  }

  /* Кои предмети се виждат — и колко от тях е в маркираното. */
  function seen(maskSmall){
    const {ids, idW, idH, pieces} = shot;
    const total = idW * idH;
    const stats = new Map();
    for(let i = 0; i < ids.length; i++){
      const id = ids[i];
      if(!id) continue;
      let s = stats.get(id);
      if(!s){ s = {n: 0, m: 0, x0: idW, y0: idH, x1: 0, y1: 0}; stats.set(id, s); }
      s.n++;
      if(maskSmall && maskSmall[i]) s.m++;
      const x = i % idW, y = (i / idW) | 0;
      if(x < s.x0) s.x0 = x; if(x > s.x1) s.x1 = x; if(y < s.y0) s.y0 = y; if(y > s.y1) s.y1 = y;
    }
    return [...stats].map(([id, s]) => {
      const piece = pieces[id - 1];
      return piece && {node: piece.name, entry: piece.userData.entry, pixels: +(s.n / total).toFixed(5),
                       in_mask: +(s.m / total).toFixed(5),
                       bbox: [s.x0 / idW, s.y0 / idH, (s.x1 + 1) / idW, (s.y1 + 1) / idH].map(v => +v.toFixed(4))};
    }).filter(Boolean).sort((a, b) => b.pixels - a.pixels);
  }

  // ---------------------------------------------------------------- маркирането
  function newCanvas(w, h){ return Object.assign(document.createElement('canvas'), {width: w, height: h}); }

  function drawOp(g, op){
    if(op.type === 'clear'){ g.globalCompositeOperation = 'source-over'; g.clearRect(0, 0, g.canvas.width, g.canvas.height); return; }
    if(op.type === 'invert'){ g.globalCompositeOperation = 'xor'; g.fillStyle = '#fff'; g.fillRect(0, 0, g.canvas.width, g.canvas.height); return; }
    g.globalCompositeOperation = op.mode === 'sub' ? 'destination-out' : 'source-over';
    g.fillStyle = g.strokeStyle = '#fff';
    if(op.type === 'brush'){
      g.lineCap = g.lineJoin = 'round';
      g.lineWidth = op.size;
      if(op.pts.length === 1){
        g.beginPath(); g.arc(op.pts[0][0], op.pts[0][1], op.size / 2, 0, Math.PI * 2); g.fill();
      }else{
        g.beginPath();
        op.pts.forEach(([x, y], i) => (i ? g.lineTo(x, y) : g.moveTo(x, y)));
        g.stroke();
      }
    }else if(op.pts.length >= 3){
      g.beginPath();
      op.pts.forEach(([x, y], i) => (i ? g.lineTo(x, y) : g.moveTo(x, y)));
      g.closePath();
      g.fill();
    }
  }

  function rebuild(){
    base = base || newCanvas(shot.w, shot.h);
    const g = base.getContext('2d');
    g.globalCompositeOperation = 'source-over';
    g.clearRect(0, 0, shot.w, shot.h);
    ops.forEach(op => drawOp(g, op));
    g.globalCompositeOperation = 'source-over';
    snapped = snap ? withObjects() : null;
  }

  /* Четката, минала през половин стол, оставяше половин нов и половин стар стол
     (моделът прерисува предмета, слепването реже по маската). Затова предмет,
     маркиран поне от SNAP_SHARE, влиза в маската с целия си силует. */
  function withObjects(){
    if(maskEmpty()) return null;
    const {ids, idW, idH} = shot;
    const small = rawSmall(base);
    const n = new Map(), m = new Map();
    for(let i = 0; i < ids.length; i++){
      const id = ids[i];
      if(!id) continue;
      n.set(id, (n.get(id) || 0) + 1);
      if(small[i]) m.set(id, (m.get(id) || 0) + 1);
    }
    const chosen = new Set([...m].filter(([id, k]) => k / n.get(id) >= SNAP_SHARE && n.get(id) >= 20).map(([id]) => id));
    if(!chosen.size) return null;
    const sil = newCanvas(idW, idH), sg = sil.getContext('2d');
    const img = sg.createImageData(idW, idH);
    for(let i = 0; i < ids.length; i++) if(chosen.has(ids[i])){ img.data[i * 4] = img.data[i * 4 + 1] = img.data[i * 4 + 2] = img.data[i * 4 + 3] = 255; }
    sg.putImageData(img, 0, 0);
    const out = newCanvas(shot.w, shot.h), g = out.getContext('2d');
    g.drawImage(base, 0, 0);
    g.imageSmoothingEnabled = true;
    // силуетът — леко разширен, за да хване и изгладените ръбове на предмета
    const k = ID_SCALE * 1.5;
    for(const [dx, dy] of [[0, 0], [k, 0], [-k, 0], [0, k], [0, -k]]) g.drawImage(sil, dx, dy, shot.w, shot.h);
    return out;
  }

  function rawSmall(canvas){
    const c = newCanvas(shot.idW, shot.idH), g = c.getContext('2d');
    g.drawImage(canvas, 0, 0, shot.idW, shot.idH);
    const d = g.getImageData(0, 0, shot.idW, shot.idH).data;
    const out = new Uint8Array(shot.idW * shot.idH);
    for(let i = 0; i < out.length; i++) out[i] = d[i * 4 + 3] > 127 ? 1 : 0;
    return out;
  }

  function currentMask(){
    if(!base) rebuild();
    if(!live) return snapped || base;
    const c = newCanvas(shot.w, shot.h), g = c.getContext('2d');
    g.drawImage(base, 0, 0);
    drawOp(g, live);
    return c;
  }

  function maskEmpty(canvas = base){
    if(!canvas) return true;
    // по-малко копие стига: празно е, ако никъде няма непрозрачен пиксел
    const s = newCanvas(256, Math.max(1, Math.round(256 * shot.h / shot.w)));
    const g = s.getContext('2d');
    g.drawImage(canvas, 0, 0, s.width, s.height);
    const d = g.getImageData(0, 0, s.width, s.height).data;
    for(let i = 3; i < d.length; i += 4) if(d[i] > 8) return false;
    return true;
  }

  function commit(op){
    if(op.type !== 'clear' && op.type !== 'invert' && (op.type === 'brush' ? !op.pts.length : op.pts.length < 3)) return;
    ops.push(op);
    undone = [];
    rebuild();
    afterChange();
  }

  function afterChange(){
    paint();
    const empty = maskEmpty();
    $('[data-generate-label]').textContent = empty ? tr('Целият изглед — реалистично') : tr('Направи реалистично');
    $('[data-hint]').textContent = empty
      ? tr('Нищо не е маркирано — ще стане реалистичен целият изглед. Маркирайте зона, ако искате само нея.')
      : tr('Само маркираното ще стане реалистично; извън него кадърът остава 3D, с мек преход.');
    root.querySelector('[data-act="undo"]').disabled = !ops.length;
    root.querySelector('[data-act="redo"]').disabled = !undone.length;
    listObjects();
  }

  // ---------------------------------------------------------------- рисуването на екрана
  const tint = newCanvas(1, 1), edge = newCanvas(1, 1);

  function fit(){
    const r = stage.getBoundingClientRect();
    const pad = 24, bottom = 96;
    const s = Math.min((r.width - pad * 2) / shot.w, (r.height - pad - bottom) / shot.h);
    vt = {s, x: (r.width - shot.w * s) / 2, y: Math.max(pad, (r.height - bottom - shot.h * s) / 2)};
    paint();
  }

  function zoomAt(cx, cy, k){
    const s = Math.min(8, Math.max(0.05, vt.s * k));
    vt = {s, x: cx - (cx - vt.x) * s / vt.s, y: cy - (cy - vt.y) * s / vt.s};
    paint();
  }

  function paint(){
    if(!shot || phase !== 'select') return;
    const r = stage.getBoundingClientRect(), dpr = Math.min(2, devicePixelRatio || 1);
    if(view.width !== Math.round(r.width * dpr) || view.height !== Math.round(r.height * dpr)){
      view.width = Math.round(r.width * dpr); view.height = Math.round(r.height * dpr);
    }
    vg.setTransform(dpr, 0, 0, dpr, 0, 0);
    vg.clearRect(0, 0, r.width, r.height);
    const dw = shot.w * vt.s, dh = shot.h * vt.s;
    vg.imageSmoothingQuality = 'high';
    vg.drawImage(shot.canvas, vt.x, vt.y, dw, dh);
    // маркираното: лилав воал (с мекия ръб, както ще се слепи) и ясен контур
    const mask = currentMask();
    const tw = Math.max(1, Math.round(dw * dpr)), th = Math.max(1, Math.round(dh * dpr));
    if(tint.width !== tw || tint.height !== th){ tint.width = edge.width = tw; tint.height = edge.height = th; }
    const t = tint.getContext('2d');
    t.globalCompositeOperation = 'source-over';
    t.clearRect(0, 0, tw, th);
    t.filter = feather ? `blur(${feather * vt.s * dpr * 0.5}px)` : 'none';
    t.drawImage(mask, 0, 0, tw, th);
    t.filter = 'none';
    t.globalCompositeOperation = 'source-in';
    t.fillStyle = 'rgba(110, 85, 255, 0.34)';
    t.fillRect(0, 0, tw, th);
    const e = edge.getContext('2d');
    e.globalCompositeOperation = 'source-over';
    e.clearRect(0, 0, tw, th);
    e.drawImage(mask, 0, 0, tw, th);
    e.globalCompositeOperation = 'destination-out';
    const k = 1.5 * dpr;
    for(const [dx, dy] of [[k, 0], [-k, 0], [0, k], [0, -k]]) e.drawImage(mask, dx, dy, tw, th);
    e.globalCompositeOperation = 'source-in';
    e.fillStyle = '#c9bdff';
    e.fillRect(0, 0, tw, th);
    vg.setTransform(1, 0, 0, 1, 0, 0);
    vg.drawImage(tint, Math.round(vt.x * dpr), Math.round(vt.y * dpr));
    vg.drawImage(edge, Math.round(vt.x * dpr), Math.round(vt.y * dpr));
    vg.setTransform(dpr, 0, 0, dpr, 0, 0);
    // начертаваното в момента: многоъгълникът и ласото като линия, четката като кръг
    vg.lineWidth = 1.5;
    vg.strokeStyle = '#ffffff';
    vg.setLineDash([5, 4]);
    if(live && (live.type === 'poly') && live.pts.length){
      vg.beginPath();
      live.pts.forEach(([x, y], i) => { const [sx, sy] = toScreen(x, y); i ? vg.lineTo(sx, sy) : vg.moveTo(sx, sy); });
      if(hover && tool === 'polygon') { const [hx, hy] = toScreen(...hover); vg.lineTo(hx, hy); }
      vg.stroke();
      if(tool === 'polygon') live.pts.forEach(([x, y], i) => {
        const [sx, sy] = toScreen(x, y);
        vg.setLineDash([]);
        vg.fillStyle = i === 0 ? '#a796ff' : '#fff';
        vg.beginPath(); vg.arc(sx, sy, i === 0 ? 5 : 3.5, 0, Math.PI * 2); vg.fill();
      });
    }
    vg.setLineDash([]);
    if(hover && tool === 'brush' && !panning){
      const [sx, sy] = toScreen(...hover);
      vg.beginPath(); vg.arc(sx, sy, brush * vt.s / 2, 0, Math.PI * 2);
      vg.strokeStyle = 'rgba(255,255,255,.95)'; vg.stroke();
      vg.beginPath(); vg.arc(sx, sy, brush * vt.s / 2 + 1.5, 0, Math.PI * 2);
      vg.strokeStyle = 'rgba(20,14,50,.6)'; vg.stroke();
    }
  }

  const toScreen = (x, y) => [vt.x + x * vt.s, vt.y + y * vt.s];
  function toImage(ev){
    const r = stage.getBoundingClientRect();
    return [(ev.clientX - r.left - vt.x) / vt.s, (ev.clientY - r.top - vt.y) / vt.s];
  }
  const clampPt = ([x, y]) => [Math.max(-2, Math.min(shot.w + 2, x)), Math.max(-2, Math.min(shot.h + 2, y))];
  const opMode = ev => (ev.altKey ? 'sub' : ev.shiftKey ? 'add' : mode);

  // ---------------------------------------------------------------- показалецът
  stage.addEventListener('pointerdown', ev => {
    if(phase !== 'select' || ev.target !== view) return;
    stage.setPointerCapture(ev.pointerId);
    pointers.set(ev.pointerId, [ev.clientX, ev.clientY]);
    if(pointers.size === 2){                     // два пръста — мащаб и местене, начертаното се отказва
      live = null;
      const [a, b] = [...pointers.values()];
      pinch = {d: Math.hypot(a[0] - b[0], a[1] - b[1]), c: [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2], vt: {...vt}};
      paint();
      return;
    }
    if(ev.button === 1 || ev.button === 2 || spaceDown){
      panning = {x: ev.clientX, y: ev.clientY, vt: {...vt}};
      stage.classList.add('panning');
      return;
    }
    if(ev.button !== 0) return;
    const p = clampPt(toImage(ev));
    if(tool === 'brush') live = {type: 'brush', mode: opMode(ev), size: brush, pts: [p]};
    else if(tool === 'lasso') live = {type: 'poly', mode: opMode(ev), pts: [p]};
    else if(tool === 'rect') live = {type: 'poly', mode: opMode(ev), rect: p, pts: [p, p, p, p]};
    else if(tool === 'polygon'){
      if(!live) live = {type: 'poly', mode: opMode(ev), pts: [p]};
      else{
        const [fx, fy] = toScreen(...live.pts[0]), [sx, sy] = toScreen(...p);
        if(live.pts.length >= 3 && Math.hypot(fx - sx, fy - sy) < 10){ const op = live; live = null; commit(op); return; }
        live.pts.push(p);
      }
    }
    paint();
  });
  stage.addEventListener('pointermove', ev => {
    if(phase !== 'select') return;
    if(pointers.has(ev.pointerId)) pointers.set(ev.pointerId, [ev.clientX, ev.clientY]);
    if(pinch && pointers.size === 2){
      const [a, b] = [...pointers.values()];
      const d = Math.hypot(a[0] - b[0], a[1] - b[1]), c = [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2];
      const r = stage.getBoundingClientRect();
      const s = Math.min(8, Math.max(0.05, pinch.vt.s * d / pinch.d));
      const cx = pinch.c[0] - r.left, cy = pinch.c[1] - r.top;
      vt = {s, x: cx - (cx - pinch.vt.x) * s / pinch.vt.s + (c[0] - pinch.c[0]), y: cy - (cy - pinch.vt.y) * s / pinch.vt.s + (c[1] - pinch.c[1])};
      paint();
      return;
    }
    if(panning){
      vt = {...panning.vt, x: panning.vt.x + ev.clientX - panning.x, y: panning.vt.y + ev.clientY - panning.y};
      paint();
      return;
    }
    const p = clampPt(toImage(ev));
    hover = p;
    if(live && pointers.has(ev.pointerId)){
      if(live.type === 'brush'){
        const last = live.pts[live.pts.length - 1];
        if(Math.hypot(p[0] - last[0], p[1] - last[1]) > Math.max(1, live.size * 0.08)) live.pts.push(p);
      }else if(live.rect){
        const [x0, y0] = live.rect;
        live.pts = [[x0, y0], [p[0], y0], p, [x0, p[1]]];
      }else if(tool === 'lasso'){
        const last = live.pts[live.pts.length - 1];
        if(Math.hypot(p[0] - last[0], p[1] - last[1]) > 2 / vt.s) live.pts.push(p);
      }
    }
    paint();
  });
  const up = ev => {
    pointers.delete(ev.pointerId);
    if(pinch){ if(pointers.size < 2) pinch = null; return; }
    if(panning){ panning = null; stage.classList.remove('panning'); return; }
    if(live && tool !== 'polygon'){ const op = live; live = null; delete op.rect; commit(op); }
  };
  stage.addEventListener('pointerup', up);
  stage.addEventListener('pointercancel', up);
  stage.addEventListener('pointerleave', () => { hover = null; paint(); });
  stage.addEventListener('dblclick', () => {
    if(tool === 'polygon' && live && live.pts.length >= 3){ const op = live; live = null; commit(op); }
  });
  stage.addEventListener('contextmenu', ev => ev.preventDefault());
  stage.addEventListener('wheel', ev => {
    if(phase !== 'select') return;
    ev.preventDefault();
    const r = stage.getBoundingClientRect();
    if(ev.ctrlKey || !ev.shiftKey) zoomAt(ev.clientX - r.left, ev.clientY - r.top, Math.exp(-ev.deltaY * 0.0015));
    else{ vt.x -= ev.deltaY; paint(); }
  }, {passive: false});

  function setTool(name){
    tool = name;
    live = null;
    stage.dataset.tool = name;
    root.querySelectorAll('[data-tool]').forEach(b => b.setAttribute('aria-pressed', String(b.dataset.tool === name)));
    $('[data-size-wrap]').style.opacity = name === 'brush' ? '1' : '.45';
    paint();
  }
  function setMode(name){
    mode = name;
    root.querySelectorAll('[data-mode]').forEach(b => b.setAttribute('aria-pressed', String(b.dataset.mode === name)));
  }
  root.querySelectorAll('[data-tool]').forEach(b => b.addEventListener('click', () => setTool(b.dataset.tool)));
  root.querySelectorAll('[data-mode]').forEach(b => b.addEventListener('click', () => setMode(b.dataset.mode)));
  $('[data-size]').addEventListener('input', e => { brush = +e.target.value; paint(); });
  $('[data-feather]').addEventListener('input', e => { feather = +e.target.value; paint(); });

  function toggleSnap(){
    snap = !snap;
    root.querySelector('[data-act="snap"]').setAttribute('aria-pressed', String(snap));
    rebuild();
    afterChange();
  }

  function undo(){ if(!ops.length) return; undone.push(ops.pop()); rebuild(); afterChange(); }
  function redo(){ if(!undone.length) return; ops.push(undone.pop()); rebuild(); afterChange(); }

  // в прихващането (capture) — преди клавишите на огледа (WASD, Q/E, Esc на визуализацията)
  addEventListener('keydown', ev => {
    if(root.hidden) return;
    ev.stopImmediatePropagation();
    if(ev.key === ' '){ spaceDown = true; if(phase === 'select') ev.preventDefault(); }
    if(phase !== 'select'){
      if(ev.key === 'Escape') close();
      return;
    }
    if(ev.target.closest?.('input')) return;
    const k = ev.key.toLowerCase();
    if((ev.ctrlKey || ev.metaKey) && k === 'z'){ ev.preventDefault(); ev.shiftKey ? redo() : undo(); return; }
    if((ev.ctrlKey || ev.metaKey) && k === 'y'){ ev.preventDefault(); redo(); return; }
    if(ev.ctrlKey || ev.metaKey) return;
    if(KEYS[k]){ setTool(KEYS[k]); return; }
    if(k === 'i'){ commit({type: 'invert'}); return; }
    if(k === 'o'){ toggleSnap(); return; }
    if(k === 'x'){ setMode(mode === 'add' ? 'sub' : 'add'); return; }
    if(ev.key === 'Delete' || (ev.key === 'Backspace' && !(live && tool === 'polygon'))){ commit({type: 'clear'}); return; }
    if(ev.key === 'Backspace' && live?.pts.length > 1){ live.pts.pop(); paint(); return; }
    if(ev.key === 'Enter' && live && tool === 'polygon' && live.pts.length >= 3){ const op = live; live = null; commit(op); return; }
    if(ev.key === 'Escape'){ if(live){ live = null; paint(); } else close(); return; }
    if(ev.key === '[' || ev.key === ']'){ brush = Math.max(4, Math.min(400, brush * (ev.key === ']' ? 1.2 : 1 / 1.2))); $('[data-size]').value = brush; paint(); return; }
    const r = stage.getBoundingClientRect();
    if(ev.key === '+' || ev.key === '='){ zoomAt(r.width / 2, r.height / 2, 1.25); return; }
    if(ev.key === '-'){ zoomAt(r.width / 2, r.height / 2, 0.8); return; }
    if(ev.key === '0'){ fit(); }
  }, true);
  addEventListener('keyup', ev => {
    if(root.hidden) return;
    ev.stopImmediatePropagation();
    if(ev.key === ' ') spaceDown = false;
  }, true);
  addEventListener('resize', () => { if(!root.hidden && shot && phase === 'select') fit(); });

  // ---------------------------------------------------------------- предметите
  function listObjects(){
    if(!shot) return;
    const small = maskSmall();
    const list = seen(small).filter(o => o.pixels >= 0.002);
    const masked = small && small.some(Boolean);
    $('[data-objects]').innerHTML = list.slice(0, 14).map(o => {
      const p = o.entry?.product || {};
      const share = masked ? o.in_mask : o.pixels;
      if(masked && share < 0.001) return '';
      const ref = p.image && share >= 0.004;
      return `<li class="${ref ? 'ref' : ''}"><span>${esc(tr(p.name || o.entry?.name || o.entry?.category || ''))}</span>`
           + `<small>${p.shop ? esc(p.shop) : ''}</small></li>`;
    }).join('') || `<li><span>${tr('Само стени, под и прозорци')}</span></li>`;
  }
  const esc = s => String(s).replace(/[&<>"]/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;'}[c]));

  /* Маската на резолюцията на прохода с предметите (за „колко от предмета е маркирано“). */
  function maskSmall(){
    if(!base || maskEmpty()) return null;
    return rawSmall(currentMask());
  }

  /* Маската за сървъра: бяло — маркираното, черно — останалото; размерът на кадъра. */
  function maskPng(){
    const c = newCanvas(shot.w, shot.h), g = c.getContext('2d');
    g.fillStyle = '#000';
    g.fillRect(0, 0, shot.w, shot.h);
    const white = newCanvas(shot.w, shot.h), wg = white.getContext('2d');
    wg.drawImage(currentMask(), 0, 0);
    // твърд ръб: прозрачността на растера става 0 или 255 — мекият ръб го прави сървърът (feather)
    const img = wg.getImageData(0, 0, shot.w, shot.h), d = img.data;
    for(let i = 0; i < d.length; i += 4){ const on = d[i + 3] > 127 ? 255 : 0; d[i] = d[i + 1] = d[i + 2] = on; d[i + 3] = 255; }
    g.putImageData(img, 0, 0);
    return c.toDataURL('image/png');
  }

  function sceneContext(list){
    const rooms = {};
    list.forEach(o => { const r = o.entry?.room; if(r) rooms[r] = (rooms[r] || 0) + o.pixels; });
    const room = Object.keys(rooms).sort((a, b) => rooms[b] - rooms[a])[0];
    const finishes = ctx.finishes();
    return {room, style: finishes.style, style_id: ctx.style(), floor: finishes.floor, walls: finishes.walls,
            time: ctx.night() ? 'night' : 'day', view: ctx.mode() === 'orbit' ? (ctx.cut() ? 'cutaway' : 'exterior') : 'interior',
            ceiling_height_m: ctx.meta()?.ceiling_m, camera: shot.camera,
            seen: list.map(({node, pixels, in_mask, bbox}) => ({node, pixels, in_mask, bbox}))};
  }

  // ---------------------------------------------------------------- заявката
  const STEPS = [['prepare', 'Подготвя сцената…'], ['analyse', 'Анализира маркираното…'],
                 ['references', 'Събира снимките на продуктите…'], ['rendering', 'Рендерира…'], ['finalizing', 'Довършва…']];

  function showSteps(current){
    const at = STEPS.findIndex(([k]) => k === current);
    $('[data-steps]').innerHTML = STEPS.map(([k, label], i) =>
      `<li class="${i < at ? 'done' : i === at ? 'on' : ''}">${tr(label)}</li>`).join('');
  }

  async function generate(again = false){
    if(phase === 'working') return;
    const empty = maskEmpty();
    phase = 'working';
    $('[data-progress]').hidden = false;
    $('[data-error]').hidden = true;
    $('[data-error-actions]').hidden = true;
    $('[data-bar]').hidden = true;
    started = performance.now();
    tickElapsed();
    try{
      if(!again || !lastRequest){
        showSteps('prepare');
        await frame();
        const capturePng = shot.canvas.toDataURL('image/png');
        showSteps('analyse');
        await frame();
        const list = seen(empty ? null : maskSmall());
        lastRequest = {plan: planId, capture: capturePng, mask: empty ? null : maskPng(),
                       feather: empty ? 0 : feather, context: sceneContext(list)};
      }
      showSteps('references');
      const reply = await fetch('/api/render/realistic', {method: 'POST', credentials: 'same-origin',
        headers: {'Content-Type': 'application/json'}, body: JSON.stringify(lastRequest)});
      const data = await reply.json().catch(() => ({}));
      if(!reply.ok) throw new Error(data.error || data.message || tr('Заявката не мина ({код}).', {код: reply.status}));
      job = data.job;
      await waitFor(job);
    }catch(error){
      failed(error.message || String(error));
    }
  }

  const frame = () => new Promise(r => requestAnimationFrame(() => setTimeout(r, 0)));

  function tickElapsed(){
    if(phase !== 'working') return;
    $('[data-elapsed]').textContent = tr('{с} с', {с: Math.round((performance.now() - started) / 1000)});
    setTimeout(tickElapsed, 500);
  }

  async function waitFor(id){
    for(;;){
      await new Promise(r => { poll = setTimeout(r, 1500); });
      if(root.hidden || job !== id) return;
      const reply = await fetch(`/api/render/realistic/${id}`, {credentials: 'same-origin'});
      const data = await reply.json().catch(() => ({}));
      if(!reply.ok) throw new Error(data.error || tr('Изгледът не е намерен.'));
      if(data.status === 'error') throw new Error(data.error || tr('Не стана.'));
      if(data.status === 'done'){ await showResult(data.result); refreshUsage(); return; }
      showSteps(data.stage === 'retrying' ? 'rendering' : data.stage === 'queued' ? 'references' : data.stage);
    }
  }

  function failed(message){
    phase = 'error';
    $('[data-error]').textContent = message;
    $('[data-error]').hidden = false;
    $('[data-error-actions]').hidden = false;
    $('[data-elapsed]').textContent = '';
    $('[data-steps]').innerHTML = '';
  }

  // ---------------------------------------------------------------- сравнението
  async function showResult(url){
    const after = $('[data-after]'), before = $('[data-before]');
    before.src = shot.canvas.toDataURL('image/jpeg', 0.92);
    after.src = url;
    await Promise.all([before.decode(), after.decode()]).catch(() => {});
    phase = 'result';
    $('[data-progress]').hidden = true;
    $('[data-compare]').hidden = false;
    vg.clearRect(0, 0, view.width, view.height);
    $('[data-go]').hidden = true;
    $('[data-result-actions]').hidden = false;
    root.querySelector('[data-act="download"]').dataset.url = url;
    $('[data-mobile-go]').hidden = true;
    if(matchMedia('(max-width: 820px)').matches) root.classList.add('side-open');   // на телефона — действията
    $('[data-sub]').textContent = tr('Плъзнете линията: 3D ←→ реалистичен.');
    setCut(50);
  }

  function setCut(percent){
    const p = Math.max(0, Math.min(100, percent));
    $('[data-frame]').style.setProperty('--cut', p + '%');
    $('[data-handle]').setAttribute('aria-valuenow', String(Math.round(p)));
  }
  (() => {
    const frameEl = $('[data-frame]');
    let dragging = false;
    const move = ev => {
      const r = frameEl.getBoundingClientRect();
      setCut((ev.clientX - r.left) / r.width * 100);
    };
    frameEl.addEventListener('pointerdown', ev => { dragging = true; frameEl.setPointerCapture(ev.pointerId); move(ev); });
    frameEl.addEventListener('pointermove', ev => { if(dragging) move(ev); });
    frameEl.addEventListener('pointerup', () => { dragging = false; });
    $('[data-handle]').addEventListener('keydown', ev => {
      const now = +$('[data-handle]').getAttribute('aria-valuenow');
      if(ev.key === 'ArrowLeft') setCut(now - 5);
      if(ev.key === 'ArrowRight') setCut(now + 5);
    });
  })();

  function backToSelection(){
    phase = 'select';
    clearTimeout(poll);
    job = null;
    $('[data-compare]').hidden = true;
    $('[data-progress]').hidden = true;
    $('[data-bar]').hidden = false;
    $('[data-go]').hidden = false;
    $('[data-result-actions]').hidden = true;
    $('[data-mobile-go]').hidden = false;
    root.classList.remove('side-open');
    $('[data-sub]').textContent = tr('Маркирайте какво да стане реално — или целия изглед.');
    lastRequest = null;
    fit();
    afterChange();
  }

  // ---------------------------------------------------------------- бутоните
  root.addEventListener('click', ev => {
    if(root.classList.contains('gate-only') && !ev.target.closest('.air-card')){ close(); return; }
    const act = ev.target.closest('[data-act]')?.dataset.act;
    if(!act) return;
    if(act === 'back') close();
    if(act === 'undo') undo();
    if(act === 'redo') redo();
    if(act === 'clear') commit({type: 'clear'});
    if(act === 'invert') commit({type: 'invert'});
    if(act === 'snap') toggleSnap();
    const r = stage.getBoundingClientRect();
    if(act === 'zoomIn') zoomAt(r.width / 2, r.height / 2, 1.25);
    if(act === 'zoomOut') zoomAt(r.width / 2, r.height / 2, 0.8);
    if(act === 'fit') fit();
    if(act === 'generate') generate();
    if(act === 'regenerate'){ $('[data-compare]').hidden = true; generate(true); }
    if(act === 'retry') generate(true);
    if(act === 'edit') backToSelection();
    if(act === 'side') root.classList.toggle('side-open');
    if(act === 'download'){
      const a = document.createElement('a');
      a.href = ev.target.closest('[data-act]').dataset.url;
      a.download = `dometria-realistic-${new Date().toISOString().slice(0, 10)}.jpg`;
      document.body.appendChild(a); a.click(); a.remove();
    }
    if(act === 'fullscreen'){
      const frameEl = $('[data-frame]');
      if(document.fullscreenElement) document.exitFullscreen(); else frameEl.requestFullscreen?.();
    }
  });

  // ---------------------------------------------------------------- отваряне, достъп
  async function refreshUsage(){
    if(!planId) return null;
    try{
      const reply = await fetch(`/api/render/realistic/status?plan=${planId}`, {credentials: 'same-origin'});
      status = await reply.json();
    }catch{ status = {allowed: false, reason: 'offline'}; }
    const chip = $('[data-usage]');
    chip.hidden = !(status && status.limit > 0);
    if(!chip.hidden) chip.textContent = tr('{използвани} от {лимит} този месец', {използвани: status.used, лимит: status.limit});
    markButtons();
    return status;
  }

  /* Бутоните в огледа: без достъп (безплатен план, изчерпан брой, демо, чужд план) —
     сиви, с катинарче и с причината в подсказката; натиснати, само обясняват. */
  const LOCKED = {
    plan: 'Фотореалистичен изглед — в плановете Про и Макс',
    limit: 'Фотореалистичен изглед — използвахте всички за този месец',
    login: 'Фотореалистичен изглед — влезте в профила си',
    owner: 'Фотореалистичен изглед — за вашите собствени планове',
    unavailable: 'Фотореалистичен изглед — временно недостъпен',
  };
  function markButtons(){
    const locked = status && !status.allowed && status.reason !== 'offline';
    (ctx.buttons || []).forEach(b => {
      if(!b) return;
      b.dataset.title ??= b.title;
      b.classList.toggle('locked', !!locked);
      b.setAttribute('aria-disabled', String(!!locked));
      b.title = locked ? tr(LOCKED[status.reason] || LOCKED.plan) : b.dataset.title;
    });
  }

  function gate(reason){
    const texts = {
      login: ['Влезте в профила си', 'Фотореалистичният изглед е за вашите собствени планове.'],
      owner: ['Само за вашите планове', 'Отворете свой план от таблото — там фотореалистичният изглед е част от плановете Про и Макс.'],
      plan: ['Премиум функция', 'Фотореалистичният изглед е в плановете Про (20 на месец) и Макс (60 на месец). Камерата, мебелите и размерите остават точно като в проекта.'],
      limit: ['Месечният брой е използван', 'Използвахте всички фотореалистични изгледа за този месец. Броят се подновява в началото на месеца.'],
      unavailable: ['Временно недостъпно', 'Услугата за фотореалистичен изглед не е настроена. Опитайте по-късно.'],
      offline: ['Няма връзка', 'Сървърът не отговаря. Опитайте пак след малко.'],
    }[reason] || ['Недостъпно', ''];
    $('[data-gate-title]').textContent = tr(texts[0]);
    $('[data-gate-text]').textContent = tr(texts[1]);
    const actions = reason === 'plan' || reason === 'limit'
      ? `<a class="air-btn primary" href="/#ceni" target="_top">${tr('Виж плановете')}</a>`
      : reason === 'login' ? `<a class="air-btn primary" href="/login" target="_top">${tr('Вход')}</a>` : '';
    $('[data-gate-actions]').innerHTML = actions + `<button class="air-btn" data-act="back">${tr('Към 3D')}</button>`;
    $('[data-gate]').hidden = false;
    $('[data-mobile-go]').hidden = true;
    $('[data-bar]').hidden = true;
    $('[data-side]').hidden = true;
  }

  async function open(){
    if(!root.hidden) return;
    if(status && !status.allowed && status.reason !== 'offline'){
      // без достъп — без заснемане: само обяснението, малка карта върху размития 3D изглед
      root.hidden = false;
      root.classList.add('gate-only');
      document.body.classList.add('air-open');
      $('[data-compare]').hidden = true;
      $('[data-progress]').hidden = true;
      $('[data-usage]').hidden = true;
      vg.clearRect(0, 0, view.width, view.height);
      gate(status.reason);
      refreshUsage().then(s => { if(s?.allowed){ close(); open(); } });     // докато е бил отворен, е взел план
      return;
    }
    ops = []; undone = []; live = null; base = null; lastRequest = null; phase = 'select';
    // кадърът — веднага, от точната камера, преди каквото и да е друго
    shot = capture();
    root.hidden = false;
    document.body.classList.add('air-open');
    $('[data-gate]').hidden = true;
    $('[data-compare]').hidden = true;
    $('[data-progress]').hidden = true;
    $('[data-bar]').hidden = false;
    $('[data-side]').hidden = false;
    $('[data-go]').hidden = false;
    $('[data-result-actions]').hidden = true;
    $('[data-mobile-go]').hidden = false;
    rebuild();
    fit();
    setTool('brush');
    setMode('add');
    afterChange();
    const s = planId ? await refreshUsage() : {allowed: false, reason: 'owner'};
    if(!s?.allowed) gate(s?.reason || 'owner');
  }

  function close(){
    clearTimeout(poll);
    job = null;
    phase = 'select';
    root.hidden = true;
    root.classList.remove('side-open', 'gate-only');
    document.body.classList.remove('air-open');
    if(document.fullscreenElement) document.exitFullscreen();
    shot = null; base = null; ops = []; undone = [];
  }

  // състоянието още при зареждането — бутонът е сив отначало, ако няма достъп
  if(planId) refreshUsage(); else { status = {allowed: false, reason: 'owner'}; markButtons(); }

  return {open, close};
}

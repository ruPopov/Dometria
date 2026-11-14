/* Сканиране „като видео“ — /scan (core/scan_video.py).
   Човекът обикаля стаята свободно — върти се, ходи, снима мебелите от различни страни. Телефонът
   сам праща кадри (с наклона си — за отвеса), сървърът ги гледа ЗАЕДНО и връща един 3D модел:
   мрежа от триъгълници с цвят, която се обновява на всеки десетина секунди. Дупките в модела
   са незаснетото. Браузърът не дава дълбочина — геометрията идва от многото кадри, мащабът —
   от пода и въведената височина на телефона. */
import * as THREE from 'three';
import {OrbitControls} from 'three/addons/controls/OrbitControls.js';
import {$, api, t} from './site.js';

const LIN = new Float32Array(256);                       // sRGB → линейно, за цветовете на върховете
for(let i = 0; i < 256; i++){ const c = i / 255; LIN[i] = c <= 0.04045 ? c / 12.92 : Math.pow((c + 0.055) / 1.055, 2.4); }

export class MeshView{
  constructor(canvas, {orbit = false} = {}){
    this.canvas = canvas;
    this.renderer = new THREE.WebGLRenderer({canvas, antialias: true, powerPreference: 'low-power'});
    this.renderer.setPixelRatio(Math.min(devicePixelRatio || 1, 2));
    this.scene = new THREE.Scene();
    this.scene.background = new THREE.Color(0x14180f);
    this.scene.add(new THREE.HemisphereLight(0xffffff, 0x8a8a8a, 2.2));
    const sun = new THREE.DirectionalLight(0xffffff, 1.1);
    sun.position.set(2, 5, 3);
    this.scene.add(sun);
    this.camera = new THREE.PerspectiveCamera(58, 1, 0.05, 80);
    this.camera.position.set(3.6, 4.6, 3.6);
    this.camera.lookAt(0, 0.9, 0);
    this.material = new THREE.MeshLambertMaterial({vertexColors: true, side: THREE.DoubleSide});
    this.mesh = null; this.version = 0; this.triangles = 0;
    this.photos = new Map(); this.materials = new Map();
    const grid = new THREE.GridHelper(12, 24, 0x4a5540, 0x2a3222);
    grid.position.y = -0.02;
    this.scene.add(grid);
    this.me = new THREE.Group();                         // човекът: стълбче и клин накъде гледа камерата
    const post = new THREE.Mesh(new THREE.CylinderGeometry(0.035, 0.035, 1, 10), new THREE.MeshBasicMaterial({color: 0x3b67fe}));
    post.position.y = 0.5;
    const wedge = new THREE.Mesh(new THREE.ConeGeometry(0.16, 0.42, 14), new THREE.MeshBasicMaterial({color: 0x3b67fe}));
    wedge.rotation.z = -Math.PI / 2; wedge.position.set(0.3, 1.0, 0);
    this.me.add(post, wedge);
    this.scene.add(this.me);
    this.heading = null; this.follow = !orbit; this.at = new THREE.Vector3();
    // погледнат отгоре, моделът е като макет без капак: таванът не закрива стаята
    this.lid = new THREE.Plane(new THREE.Vector3(0, -1, 0), 1.95);
    if(orbit){
      this.controls = new OrbitControls(this.camera, canvas);
      this.controls.target.set(0, 0.9, 0);
      this.controls.enableDamping = true;
    }
    this.goal = new THREE.Vector3(); this.look = new THREE.Vector3(0, 0.8, 0); this.lookGoal = new THREE.Vector3();
    this.alive = true;
    const loop = () => { if(!this.alive) return; this.render(); requestAnimationFrame(loop); };
    requestAnimationFrame(loop);
  }
  /* Моделът от /api/scan/<id>/mesh: 'DSM2', версия, върхове, триъгълници, кадри | номера на кадрите u16 |
     xyz i16 (мм) | rgb u8 | номера на върховете u32 | за всеки триъгълник: от кой кадър е (u8, 255 — от никой) |
     u,v u16 за трите му върха. Триъгълниците се групират по кадър: всяка група се облича със СВОЯТА
     снимка, без смесване — така картината е остра и кадрите не се наслагват. Докато снимката се
     сваля (и за парчетата без кадър) се вижда усредненият цвят на върховете. */
  apply(buffer, id){
    const view = new DataView(buffer);
    if(buffer.byteLength < 20 || view.getUint32(0, true) !== 0x324d5344) return false;
    const version = view.getUint32(4, true), nv = view.getUint32(8, true), nt = view.getUint32(12, true), nk = view.getUint32(16, true);
    let at = 20;
    if(!nv || buffer.byteLength < at + nk * 2 + nv * 9 + nt * 25){ this.version = Math.max(this.version, version); return false; }
    const frames = new Uint16Array(buffer.slice(at, at + nk * 2)); at += nk * 2;
    const xyz = new Int16Array(buffer.slice(at, at + nv * 6)); at += nv * 6;
    const rgb = new Uint8Array(buffer, at, nv * 3); at += nv * 3;
    const index = new Uint32Array(buffer.slice(at, at + nt * 12)); at += nt * 12;
    const label = new Uint8Array(buffer, at, nt); at += nt;
    const uv = new Uint16Array(buffer.slice(at, at + nt * 12));
    const count = new Uint32Array(nk + 1);
    for(let f = 0; f < nt; f++) count[label[f] < nk ? label[f] : nk]++;
    const groups = [];
    for(let k = 0; k <= nk; k++) groups.push({pos: new Float32Array(count[k] * 9), col: new Float32Array(count[k] * 9), uv: new Float32Array(count[k] * 6), n: 0});
    for(let f = 0; f < nt; f++){
      const g = groups[label[f] < nk ? label[f] : nk];
      for(let c = 0; c < 3; c++){
        const i = index[3 * f + c], o = g.n * 9 + c * 3;
        // светът на сървъра е X изток, Y север, Z нагоре (мм) → three.js: x, y нагоре, −z север (м)
        g.pos[o] = xyz[3 * i] / 1000; g.pos[o + 1] = xyz[3 * i + 2] / 1000; g.pos[o + 2] = -xyz[3 * i + 1] / 1000;
        g.col[o] = LIN[rgb[3 * i]]; g.col[o + 1] = LIN[rgb[3 * i + 1]]; g.col[o + 2] = LIN[rgb[3 * i + 2]];
        g.uv[g.n * 6 + c * 2] = uv[6 * f + c * 2] / 65535; g.uv[g.n * 6 + c * 2 + 1] = uv[6 * f + c * 2 + 1] / 65535;
      }
      g.n++;
    }
    this.clear();
    this.mesh = new THREE.Group();
    groups.forEach((g, k) => {
      if(!g.n) return;
      const geometry = new THREE.BufferGeometry();
      geometry.setAttribute('position', new THREE.BufferAttribute(g.pos, 3));
      geometry.setAttribute('color', new THREE.BufferAttribute(g.col, 3));
      geometry.setAttribute('uv', new THREE.BufferAttribute(g.uv, 2));
      geometry.computeVertexNormals();
      const part = new THREE.Mesh(geometry, this.material);
      part.frustumCulled = false;
      this.mesh.add(part);
      if(k < nk && id) this.photo(id, frames[k]).then(texture => {
        if(texture && part.parent === this.mesh) part.material = this.photoMaterial(texture);
      });
    });
    this.scene.add(this.mesh);
    this.version = version; this.triangles = nt;
    return true;
  }
  /* снимката на един кадър като текстура (пази се — следващият модел най-често ползва същите кадри) */
  photo(id, frame){
    const key = `${id}/${frame}`;
    if(!this.photos.has(key)) this.photos.set(key, (async () => {
      try{
        const reply = await fetch(`/api/scan/${id}/image/${frame}`, {credentials: 'same-origin'});
        if(!reply.ok) return null;
        const texture = new THREE.Texture(await createImageBitmap(await reply.blob()));
        texture.flipY = false;                           // (0, 0) е горният ляв ъгъл на снимката — както го смята сървърът
        texture.colorSpace = THREE.SRGBColorSpace;
        texture.minFilter = THREE.LinearFilter; texture.generateMipmaps = false;
        texture.needsUpdate = true;
        return texture;
      }catch{ return null; }
    })());
    return this.photos.get(key);
  }
  photoMaterial(texture){
    if(!this.materials.has(texture)) this.materials.set(texture, new THREE.MeshBasicMaterial({map: texture, side: THREE.DoubleSide}));
    return this.materials.get(texture);
  }
  clear(){
    if(!this.mesh) return;
    this.scene.remove(this.mesh);
    this.mesh.children.forEach(part => part.geometry.dispose());
    this.mesh = null;
  }
  reset(){ this.clear(); this.version = 0; this.triangles = 0; }
  setEye(){}
  /* стаята след „Готово“ — тел по ръбовете ѝ */
  setRoom(room){
    const key = JSON.stringify(room);
    if(key === this.roomKey) return;
    this.roomKey = key;
    if(this.wire){ this.scene.remove(this.wire); this.wire.geometry.dispose(); }
    const v = [], c = room.corners.map(p => [p[0] / 1000, -p[1] / 1000]), top = room.ceiling ? room.ceiling / 1000 : 0;
    if(top) this.lid.constant = Math.min(1.95, top - 0.25);
    c.forEach((a, i) => {
      const b = c[(i + 1) % c.length];
      v.push(a[0], 0, a[1], b[0], 0, b[1]);
      if(top) v.push(a[0], top, a[1], b[0], top, b[1], a[0], 0, a[1], a[0], top, a[1]);
    });
    const g = new THREE.BufferGeometry();
    g.setAttribute('position', new THREE.Float32BufferAttribute(v, 3));
    this.wire = new THREE.LineSegments(g, new THREE.LineBasicMaterial({color: 0xffffff, transparent: true, opacity: 0.8}));
    this.scene.add(this.wire);
  }
  setPosition(p){ this.at.set(p ? p[0] / 1000 : 0, 0, p ? -p[1] / 1000 : 0); }   // къде е човекът (мм, от сървъра)
  setHeading(yaw){ this.heading = yaw; }                 // ° в плана, обратно на часовника от +X
  render(){
    const w = this.canvas.clientWidth, h = this.canvas.clientHeight;
    if(!w || !h) return;
    if(this.canvas.width !== Math.round(w * this.renderer.getPixelRatio()) || this.canvas.height !== Math.round(h * this.renderer.getPixelRatio())){
      this.renderer.setSize(w, h, false);
      this.camera.aspect = w / h; this.camera.updateProjectionMatrix();
    }
    this.me.position.lerp(this.at, 0.15);
    if(this.heading != null){
      const r = this.heading * Math.PI / 180, fx = Math.cos(r), fz = -Math.sin(r);
      this.me.rotation.y = r;
      if(this.follow){                                   // камерата на модела стои зад и над човека и гледа напред
        this.goal.set(this.me.position.x - fx * 2.4, 5.4, this.me.position.z - fz * 2.4);
        this.lookGoal.set(this.me.position.x + fx * 1.0, 0.6, this.me.position.z + fz * 1.0);
        this.camera.position.lerp(this.goal, 0.08);
        this.look.lerp(this.lookGoal, 0.08);
        this.camera.lookAt(this.look);
      }
    }
    this.controls?.update();
    this.renderer.clippingPlanes = this.camera.position.y > 2.1 ? [this.lid] : [];
    this.renderer.render(this.scene, this.camera);
  }
  dispose(){
    this.alive = false; this.controls?.dispose(); this.clear(); this.material.dispose();
    this.materials.forEach((material, texture) => { material.dispose(); texture.dispose(); });
    this.renderer.dispose();
  }
}

/* тегли новия модел, щом сървърът го построи (дълга заявка), докато `alive()` е вярно */
export async function followMesh(view, id, alive){
  while(alive()){
    try{
      const reply = await fetch(`/api/scan/${id}/mesh?since=${view.version}&wait=12`, {credentials: 'same-origin'});
      if(!reply.ok){ await new Promise(r => setTimeout(r, 3000)); continue; }
      const data = await reply.arrayBuffer();
      if(alive()) view.apply(data, id);
    }catch{ await new Promise(r => setTimeout(r, 3000)); }
  }
}

const angleBetween = (a, b) => Math.acos(Math.max(-1, Math.min(1, a[0] * b[0] + a[1] * b[1] + a[2] * b[2]))) * 180 / Math.PI;

/* ---- телефонът: снима сам, докато човекът обикаля ---- */
export function run({scan, stream, samples, post, toast, done}){
  let state = scan, running = true, sending = 0, lastShot = 0, lastDir = null, finishing = false, told = null, wanted = 0;
  const view = new MeshView($('#cloud'));
  const video = $('#cam2');
  video.srcObject = stream;
  const grab = document.createElement('canvas'), small = document.createElement('canvas');
  small.width = 120; small.height = 160;
  const sharp = [];                                      // остротата на последните мигове — за да се хване най-острият
  $('#ring').hidden = false; $('#auto-walk').hidden = true;
  /* Кръгът „какво е заснето“ около човека: вътре — към пода, в средата — на височината на очите, вън — към тавана.
     Зеленото е в модела, червеното е празно; нагоре е накъдето гледа телефонът. */
  function ring(cover, yaw){
    const canvas = $('#ring'), c = canvas.getContext('2d'), S = canvas.width, m = S / 2;
    c.clearRect(0, 0, S, S);
    [['low', 0.16, 0.26], ['mid', 0.28, 0.37], ['high', 0.39, 0.47]].forEach(([band, r0, r1]) => cover[band].forEach((ok, i) => {
      const a0 = -Math.PI / 2 - ((-180 + 22.5 * (i + 1)) - yaw) * Math.PI / 180, a1 = a0 + 22.5 * Math.PI / 180;
      c.beginPath(); c.arc(m, m, S * r1, a0 + 0.03, a1 - 0.03); c.arc(m, m, S * r0, a1 - 0.03, a0 + 0.03, true); c.closePath();
      c.fillStyle = ok ? '#7bd88f' : '#e0563f'; c.fill();
    }));
    c.beginPath(); c.moveTo(m, m); c.arc(m, m, S * 0.14, -Math.PI / 2 - 0.4, -Math.PI / 2 + 0.4); c.closePath();
    c.fillStyle = '#3b67fe'; c.fill();
  }
  /* най-близкото празно спрямо това, накъдето гледа телефонът: първо на височината на очите, после подът, после таванът */
  function emptiest(cover, yaw){
    let best = null;
    for(const [band, extra] of [['mid', 0], ['low', 15], ['high', 25]]) cover[band].forEach((ok, i) => {
      if(ok) return;
      const d = ((-180 + 22.5 * (i + 0.5) - yaw + 540) % 360) - 180, cost = Math.abs(d) + extra;
      if(!best || cost < best.cost) best = {band, d, cost};
    });
    return best;
  }
  // на екрана е това, което вижда камерата; моделът е в прозорче — с докосване двете се разменят
  const stage = $('#auto');
  stage.classList.add('scan-video');
  const swap = e => { if(e.target === video || e.target === $('#cloud')) stage.classList.toggle('swap'); };
  stage.addEventListener('click', swap);
  /* колко е остра картината сега: средният модул на лапласиана върху умалено сиво копие (размазаното от движение е ниско) */
  function sharpness(){
    const c = small.getContext('2d', {willReadFrequently: true});
    c.drawImage(video, 0, 0, small.width, small.height);
    const p = c.getImageData(0, 0, small.width, small.height).data, W = small.width, H = small.height;
    const g = new Float32Array(W * H);
    for(let i = 0; i < W * H; i++) g[i] = 0.299 * p[4 * i] + 0.587 * p[4 * i + 1] + 0.114 * p[4 * i + 2];
    let sum = 0;
    for(let y = 1; y < H - 1; y += 2) for(let x = 1; x < W - 1; x += 2){
      const i = y * W + x;
      sum += Math.abs(4 * g[i] - g[i - 1] - g[i + 1] - g[i - W] - g[i + W]);
    }
    return sum / ((W - 2) * (H - 2) / 4);
  }
  followMesh(view, scan.id, () => running);
  (async () => {                                         // състоянието от сървъра: колко кадъра, има ли модел
    while(running){
      try{ const next = await api(`/api/scan/${scan.id}?wait=${state.version}`); if(running) state = next; }
      catch{ await new Promise(r => setTimeout(r, 3000)); }
    }
  })();

  function sensor(){
    const list = samples(), now = performance.now(), last = list.at(-1);
    if(!last || now - last.at > 800) return null;
    const earlier = list.find(s => last.at - s.at <= 280) || last;
    const dt = (last.at - earlier.at) / 1000;
    const d = last.d, yaw = Math.atan2(d[1], d[0]) * 180 / Math.PI;
    return {...last, yaw, speed: dt > 0.05 ? angleBetween(d, earlier.d) / dt : 0};
  }
  async function shoot(s){
    const k = Math.min(1, 960 / Math.max(video.videoWidth, video.videoHeight));   // едро — тази снимка ще облече модела
    grab.width = Math.round(video.videoWidth * k); grab.height = Math.round(video.videoHeight * k);
    grab.getContext('2d').drawImage(video, 0, 0, grab.width, grab.height);
    lastShot = performance.now(); lastDir = s.d; wanted = 0; sending++;
    stage.classList.add('shot');                         // кратко примигване: „снимах“
    setTimeout(() => stage.classList.remove('shot'), 160);
    try{
      state = await post(`/api/scan/${scan.id}/frame`, {jpeg: grab.toDataURL('image/jpeg', 0.82), alpha: s.a, beta: s.b, gamma: s.g,
        screen: screen.orientation?.angle ?? 0});
      navigator.vibrate?.(10);
    }catch(er){ toast(er.message); }
    sending--;
  }
  function tick(){
    if(!running) return;
    requestAnimationFrame(tick);
    const s = sensor(), auto = state.auto, title = $('#auto-title'), hint = $('#auto-hint'), n = auto.frames.length;
    $('#auto-count').textContent = t('{брой} кадъра', {брой: n}) + (auto.queued ? ` · ${t('строи се')}` : '');
    const doneBtn = $('#auto-done');
    doneBtn.disabled = !auto.ready || finishing;
    doneBtn.classList.toggle('go', auto.ready && n >= 20);
    if(auto.error && auto.error !== told){ told = auto.error; toast(auto.error); }
    if(!s){ title.textContent = t('Няма сигнал от сензора'); hint.textContent = t('Разрешете достъпа до движението на телефона.'); return; }
    view.setHeading(s.yaw);
    if(auto.pos) view.setPosition(auto.pos);
    if(auto.room) view.setRoom(auto.room);
    if(finishing) return;
    const now = performance.now();
    if(s.speed > 55){ title.textContent = t('По-бавно'); hint.textContent = t('При бързо движение кадрите са размазани.'); }
    else if(n >= 110){ title.textContent = t('Кадрите са достатъчно'); hint.textContent = t('Натиснете „Готово“.'); }
    else if(n < 6){ title.textContent = t('Снимам…'); hint.textContent = t('Движете телефона бавно и го задържайте за миг — снима само когато картината е остра. Обиколете стени, под, таван и мебелите от различни страни.'); }
    else if(!auto.mesh){ title.textContent = t('Строя модела…'); hint.textContent = t('Продължавайте — първият модел идва след няколко секунди в прозорчето.'); }
    else {
      // системата казва къде е празно: кръгът горе вдясно и указанието тук
      const gap = auto.cover ? emptiest(auto.cover, s.yaw) : null;
      if(auto.cover) ring(auto.cover, s.yaw);
      if(!auto.floor){ title.textContent = t('Моделът расте'); hint.textContent = t('Насочете телефона и към пода — по него се мери мащабът.'); }
      else if(gap){
        title.textContent = Math.abs(gap.d) < 20 ? t('Празно е пред вас') : gap.d > 0 ? t('Завъртете се наляво') : t('Завъртете се надясно');
        hint.textContent = (gap.band === 'low' ? t('Насочете телефона надолу, към пода — там още е празно (червеното в кръга).')
          : gap.band === 'high' ? t('Насочете телефона нагоре, към тавана — там още е празно (червеното в кръга).')
          : t('Дръжте телефона изправен — там още е празно (червеното в кръга).')) + ' ' + t('Ако има мебел с празна страна, заобиколете я.');
      }
      else { title.textContent = t('Всичко наоколо е заснето'); hint.textContent = t('Вижте модела в прозорчето. Ако някоя мебел има празна страна, заобиколете я и я снимайте. После „Готово“.'); }
    }
    // Нов кадър: при ново гледане (≥ 14°) или след време (човекът може да се е преместил) — и само остър.
    // Щом дойде време за кадър, се чака най-острият миг: картината да е близо до най-острото от последните
    // секунда-две. Ако не дойде до 1,2 s — снима се каквото има.
    const turned = lastDir ? angleBetween(lastDir, s.d) : 180;
    if(video.videoWidth){
      sharp.push({at: now, v: sharpness()});
      while(sharp.length && now - sharp[0].at > 1800) sharp.shift();
    }
    const due = sending < 2 && n < 110 && video.videoWidth && now - lastShot > 900 && (turned >= 14 || now - lastShot > 3200);
    if(!due) wanted = 0;
    else {
      if(!wanted) wanted = now;
      const best = Math.max(...sharp.map(x => x.v)), current = sharp.at(-1).v;
      if(s.speed < 30 && (current >= 0.85 * best || now - wanted > 1200)) shoot(s);
    }
  }
  $('#auto-done').onclick = async () => {
    finishing = true;
    $('#auto-title').textContent = t('Строя окончателния модел…');
    $('#auto-hint').textContent = t('Всички кадри се гледат заедно още веднъж и към модела се добавят останалите — една-две минути.');
    try{
      state = await post(`/api/scan/${scan.id}/outline`, {});
      done(state);
    }catch(er){ toast(er.message); }
    finishing = false;
  };
  requestAnimationFrame(tick);
  return {stop(){ running = false; stage.removeEventListener('click', swap); stage.classList.remove('scan-video', 'swap', 'shot'); view.dispose(); },
    state: () => state};
}

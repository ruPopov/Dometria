/* Автоматичното сканиране — /scan (core/scan3d.py).
   Човекът стои на място и бавно се върти с телефона. Телефонът сам снима (кадър + трите
   ъгъла от DeviceOrientation), сървърът вади дълбочината и връща точки — тук 3D моделът
   на стаята расте на живо, с мебелите. Празното в модела е незаснетото.
   Браузърът не дава дълбочина и положение: метрите идват от пода и височината на телефона. */
import * as THREE from 'three';
import {OrbitControls} from 'three/addons/controls/OrbitControls.js';
import {$, api, t} from './site.js';

const КЛЕТКИ = 720 * 320;
const LIN = new Float32Array(256);                       // sRGB → линейно, за цветовете на точките
for(let i = 0; i < 256; i++){ const c = i / 255; LIN[i] = c <= 0.04045 ? c / 12.92 : Math.pow((c + 0.055) / 1.055, 2.4); }

/* ---- 3D моделът: точки с цвят; клетка от панорамата на сървъра → едно място в буфера ---- */
export class CloudView{
  /* Моделът е „панорама с дълбочина“ от мястото на човека: мрежа 720×320 клетки, във всяка — точка с цвят.
     Съседните клетки с близка дълбочина се свързват в триъгълници → плътни стени и мебели, не точки.
     Където дълбочината скача (ръб на мебел) повърхността се къса; самотните клетки остават като точки. */
  constructor(canvas, {orbit = false} = {}){
    this.canvas = canvas;
    this.renderer = new THREE.WebGLRenderer({canvas, antialias: true, powerPreference: 'low-power'});
    this.renderer.setPixelRatio(Math.min(devicePixelRatio || 1, 2));
    this.scene = new THREE.Scene();
    this.scene.background = new THREE.Color(0x14180f);
    this.camera = new THREE.PerspectiveCamera(58, 1, 0.05, 80);
    this.camera.position.set(3.6, 4.6, 3.6);
    this.camera.lookAt(0, 0.9, 0);
    this.filled = new Uint8Array(КЛЕТКИ);
    this.range = new Float32Array(КЛЕТКИ);               // разстоянието от окото — за да се знае къде да се къса
    this.eye = 1.4; this.count = 0; this.tick = 0; this.dirty = false; this.lastMesh = 0;
    this.vtick = 0; this.at = new THREE.Vector3();
    const g = this.geometry = new THREE.BufferGeometry();
    g.setAttribute('position', new THREE.BufferAttribute(new Float32Array(КЛЕТКИ * 3), 3).setUsage(THREE.DynamicDrawUsage));
    g.setAttribute('color', new THREE.BufferAttribute(new Float32Array(КЛЕТКИ * 3), 3).setUsage(THREE.DynamicDrawUsage));
    g.setIndex(new THREE.BufferAttribute(new Uint32Array(КЛЕТКИ * 6), 1).setUsage(THREE.DynamicDrawUsage));
    g.setDrawRange(0, 0);
    g.boundingSphere = new THREE.Sphere(new THREE.Vector3(0, 1, 0), 40);
    this.mesh = new THREE.Mesh(g, new THREE.MeshBasicMaterial({vertexColors: true, side: THREE.DoubleSide}));
    this.mesh.frustumCulled = false;
    this.scene.add(this.mesh);
    // самотните клетки — като точки (отделна геометрия, същите буфери)
    const pg = this.pointGeometry = new THREE.BufferGeometry();
    pg.setAttribute('position', g.attributes.position);
    pg.setAttribute('color', g.attributes.color);
    pg.setIndex(new THREE.BufferAttribute(new Uint32Array(КЛЕТКИ), 1).setUsage(THREE.DynamicDrawUsage));
    pg.setDrawRange(0, 0);
    pg.boundingSphere = g.boundingSphere;
    this.points = new THREE.Points(pg, new THREE.PointsMaterial({size: 0.03, vertexColors: true, sizeAttenuation: true}));
    this.points.frustumCulled = false;
    this.scene.add(this.points);
    const grid = new THREE.GridHelper(12, 24, 0x4a5540, 0x2a3222);
    grid.position.y = -0.01;
    this.scene.add(grid);
    // човекът: стълбче и клин накъде гледа камерата
    this.me = new THREE.Group();
    const post = new THREE.Mesh(new THREE.CylinderGeometry(0.035, 0.035, 1, 10), new THREE.MeshBasicMaterial({color: 0x3b67fe}));
    post.position.y = 0.5;
    const wedge = new THREE.Mesh(new THREE.ConeGeometry(0.16, 0.42, 14), new THREE.MeshBasicMaterial({color: 0x3b67fe}));
    wedge.rotation.z = -Math.PI / 2; wedge.position.set(0.3, 1.0, 0);
    this.me.add(post, wedge);
    this.scene.add(this.me);
    this.heading = null; this.follow = !orbit;
    // погледнат отгоре, моделът е като макет без капак: таванът не закрива стаята
    this.lid = new THREE.Plane(new THREE.Vector3(0, -1, 0), 2.05);
    if(orbit){
      this.controls = new OrbitControls(this.camera, canvas);
      this.controls.target.set(0, 0.9, 0);
      this.controls.enableDamping = true;
      this.controls.maxPolarAngle = Math.PI * 0.495;
    }
    this.goal = new THREE.Vector3(); this.look = new THREE.Vector3(0, 0.8, 0); this.lookGoal = new THREE.Vector3();
    this.alive = true;
    const loop = () => { if(!this.alive) return; this.render(); requestAnimationFrame(loop); };
    requestAnimationFrame(loop);
  }
  setEye(mm){ if(mm) this.eye = mm / 1000; }             // височината на телефона — центърът на панорамата
  /* двоичното парче от /api/scan/<id>/cloud: 'DSC1', tick, W, H, n | клетки u32 | xyz i16 (мм) | rgb u8 */
  apply(buffer){
    const view = new DataView(buffer);
    if(buffer.byteLength < 16 || view.getUint32(0, true) !== 0x31435344) return 0;
    const tick = view.getUint32(4, true), n = view.getUint32(12, true);
    if(buffer.byteLength < 16 + n * 13) return 0;
    const cells = new Uint32Array(buffer.slice(16, 16 + 4 * n)), xyz = new Int16Array(buffer.slice(16 + 4 * n, 16 + 10 * n)),
      rgb = new Uint8Array(buffer, 16 + 10 * n, 3 * n);
    const pos = this.geometry.attributes.position.array, col = this.geometry.attributes.color.array;
    for(let i = 0; i < n; i++){
      const s = cells[i];
      if(s >= КЛЕТКИ) continue;
      if(!this.filled[s]){ this.filled[s] = 1; this.count++; }
      // светът на сървъра е X изток, Y север, Z нагоре (мм) → three.js: x, y нагоре, −z север (м)
      const x = xyz[3 * i] / 1000, y = xyz[3 * i + 2] / 1000, z = -xyz[3 * i + 1] / 1000;
      pos[3 * s] = x; pos[3 * s + 1] = y; pos[3 * s + 2] = z;
      this.range[s] = Math.hypot(x, y - this.eye, z);
      col[3 * s] = LIN[rgb[3 * i]]; col[3 * s + 1] = LIN[rgb[3 * i + 1]]; col[3 * s + 2] = LIN[rgb[3 * i + 2]];
    }
    if(n){
      this.geometry.attributes.position.needsUpdate = true;
      this.geometry.attributes.color.needsUpdate = true;
      this.dirty = true;
    }
    this.tick = tick;
    this.applyVolume(buffer, 16 + n * 13);
    return n;
  }
  /* обемът от разходката (след панорамата в същото парче): 'DSV1', tick, n | номер u32 | xyz i16 (мм) | rgb u8 */
  applyVolume(buffer, at){
    if(buffer.byteLength < at + 12) return;
    const view = new DataView(buffer, at);
    if(view.getUint32(0, true) !== 0x31565344) return;
    const tick = view.getUint32(4, true), n = view.getUint32(8, true), МЯСТО = 700000;
    if(buffer.byteLength < at + 12 + n * 13) return;
    if(n && !this.volume){
      const g = new THREE.BufferGeometry();
      g.setAttribute('position', new THREE.BufferAttribute(new Float32Array(МЯСТО * 3), 3).setUsage(THREE.DynamicDrawUsage));
      g.setAttribute('color', new THREE.BufferAttribute(new Float32Array(МЯСТО * 3), 3).setUsage(THREE.DynamicDrawUsage));
      g.setDrawRange(0, 0);
      g.boundingSphere = this.geometry.boundingSphere;
      this.volume = new THREE.Points(g, new THREE.PointsMaterial({size: 0.055, vertexColors: true, sizeAttenuation: true}));
      this.volume.frustumCulled = false;
      this.volumeCount = 0;
      this.scene.add(this.volume);
    }
    if(n){
      const ids = new Uint32Array(buffer.slice(at + 12, at + 12 + 4 * n)), xyz = new Int16Array(buffer.slice(at + 12 + 4 * n, at + 12 + 10 * n)),
        rgb = new Uint8Array(buffer, at + 12 + 10 * n, 3 * n);
      const pos = this.volume.geometry.attributes.position.array, col = this.volume.geometry.attributes.color.array;
      for(let i = 0; i < n; i++){
        const s = ids[i];
        if(s >= МЯСТО) continue;
        pos[3 * s] = xyz[3 * i] / 1000; pos[3 * s + 1] = xyz[3 * i + 2] / 1000; pos[3 * s + 2] = -xyz[3 * i + 1] / 1000;
        col[3 * s] = LIN[rgb[3 * i]]; col[3 * s + 1] = LIN[rgb[3 * i + 1]]; col[3 * s + 2] = LIN[rgb[3 * i + 2]];
        if(s >= this.volumeCount) this.volumeCount = s + 1;
      }
      this.volume.geometry.attributes.position.needsUpdate = true;
      this.volume.geometry.attributes.color.needsUpdate = true;
      this.volume.geometry.setDrawRange(0, this.volumeCount);
    }
    this.vtick = tick;
  }
  /* къде е човекът при разходката (мм, от сървъра); null — на мястото, от което се завъртя */
  setPosition(p){ this.at.set(p ? p[0] / 1000 : 0, 0, p ? -p[1] / 1000 : 0); }
  /* триъгълниците между съседните клетки (и през шева на 360°) */
  remesh(){
    const W = 720, H = 320, filled = this.filled, range = this.range, index = this.geometry.index.array,
      lone = this.pointGeometry.index.array, used = this.used || (this.used = new Uint8Array(КЛЕТКИ));
    used.fill(0);
    let k = 0;
    const near = (a, b) => { const p = range[a], q = range[b]; return p < q ? q < p * 1.12 : p < q * 1.12; };
    for(let r = 0; r < H - 1; r++){
      for(let c = 0; c < W; c++){
        const a = r * W + c, b = r * W + (c + 1) % W, d = a + W, e = b + W;
        const fa = filled[a], fb = filled[b], fd = filled[d], fe = filled[e];
        if(fa && fb && fd && near(a, b) && near(a, d) && near(b, d)){ index[k++] = a; index[k++] = b; index[k++] = d; used[a] = used[b] = used[d] = 1; }
        if(fb && fe && fd && near(b, e) && near(e, d) && near(b, d)){ index[k++] = b; index[k++] = e; index[k++] = d; used[b] = used[e] = used[d] = 1; }
      }
    }
    let p = 0;
    for(let s = 0; s < КЛЕТКИ; s++) if(filled[s] && !used[s]) lone[p++] = s;
    this.geometry.index.needsUpdate = true; this.geometry.setDrawRange(0, k);
    this.pointGeometry.index.needsUpdate = true; this.pointGeometry.setDrawRange(0, p);
    this.triangles = k / 3;
  }
  reset(){
    this.filled.fill(0); this.count = 0; this.tick = 0; this.dirty = true; this.gen = (this.gen || 0) + 1;
    this.vtick = 0; this.volumeCount = 0; this.volume?.geometry.setDrawRange(0, 0);
  }
  /* отбелязаната стая — тел по ръбовете ѝ: в него ляга моделът */
  setRoom(room){
    const key = JSON.stringify(room);
    if(key === this.roomKey) return;
    this.roomKey = key;
    if(this.wire){ this.scene.remove(this.wire); this.wire.geometry.dispose(); }
    const v = [], c = room.corners.map(p => [p[0] / 1000, -p[1] / 1000]), top = room.ceiling ? room.ceiling / 1000 : 0;
    if(top) this.lid.constant = Math.min(2.05, top - 0.2);  // капакът на макета — под тавана
    c.forEach((a, i) => {
      const b = c[(i + 1) % c.length];
      v.push(a[0], 0, a[1], b[0], 0, b[1]);
      if(top) v.push(a[0], top, a[1], b[0], top, b[1], a[0], 0, a[1], a[0], top, a[1]);
    });
    const g = new THREE.BufferGeometry();
    g.setAttribute('position', new THREE.Float32BufferAttribute(v, 3));
    this.wire = new THREE.LineSegments(g, new THREE.LineBasicMaterial({color: 0xffffff, transparent: true, opacity: 0.75}));
    this.scene.add(this.wire);
  }
  setHeading(yaw){ this.heading = yaw; }                 // ° в плана, обратно на часовника от +X
  render(){
    const w = this.canvas.clientWidth, h = this.canvas.clientHeight;
    if(!w || !h) return;
    if(this.canvas.width !== Math.round(w * this.renderer.getPixelRatio()) || this.canvas.height !== Math.round(h * this.renderer.getPixelRatio())){
      this.renderer.setSize(w, h, false);
      this.camera.aspect = w / h; this.camera.updateProjectionMatrix();
    }
    const now = performance.now();
    if(this.dirty && now - this.lastMesh > 350){ this.remesh(); this.dirty = false; this.lastMesh = now; }
    if(this.heading != null){
      const r = this.heading * Math.PI / 180, fx = Math.cos(r), fz = -Math.sin(r);
      this.me.rotation.y = r;
      this.me.position.lerp(this.at, 0.2);
      if(this.follow){                                   // камерата на модела стои зад и над човека и гледа напред
        this.goal.set(this.at.x - fx * 2.6, 5.6, this.at.z - fz * 2.6);
        this.lookGoal.set(this.at.x + fx * 1.1, 0.6, this.at.z + fz * 1.1);
        this.camera.position.lerp(this.goal, 0.08);
        this.look.lerp(this.lookGoal, 0.08);
        this.camera.lookAt(this.look);
      }
    }
    this.controls?.update();
    this.renderer.clippingPlanes = this.camera.position.y > 2.2 ? [this.lid] : [];
    this.renderer.render(this.scene, this.camera);
  }
  dispose(){ this.alive = false; this.controls?.dispose(); this.geometry.dispose(); this.pointGeometry.dispose(); this.renderer.dispose(); }
}

/* тегли новото от модела, докато `alive()` е вярно (дълга заявка — както прегледа на живо) */
export async function followCloud(view, id, alive){
  while(alive()){
    try{
      const gen = view.gen;
      const reply = await fetch(`/api/scan/${id}/cloud?since=${view.tick}&vsince=${view.vtick}&wait=12`, {credentials: 'same-origin'});
      if(!reply.ok){ await new Promise(r => setTimeout(r, 3000)); continue; }
      const data = await reply.arrayBuffer();
      if(gen === view.gen) view.apply(data);             // междувременно моделът е построен наново — старото се хвърля
    }catch{ await new Promise(r => setTimeout(r, 3000)); }
  }
}

/* кръгът на покритието: вътре — подът и стените, вън — към тавана; нагоре е накъдето гледа телефонът */
export function drawRing(canvas, auto, heading){
  const c = canvas.getContext('2d'), S = canvas.width, m = S / 2;
  c.clearRect(0, 0, S, S);
  const band = (values, r0, r1) => values.forEach((v, i) => {
    const a0 = -Math.PI / 2 - ((-180 + 15 * (i + 1)) - heading) * Math.PI / 180, a1 = a0 + 15 * Math.PI / 180;
    c.beginPath(); c.arc(m, m, r1, a0 + 0.02, a1 - 0.02); c.arc(m, m, r0, a1 - 0.02, a0 + 0.02, true); c.closePath();
    c.fillStyle = v >= 0.45 ? '#7bd88f' : v > 0.05 ? '#e2b45a' : 'rgba(255,255,255,.2)';
    c.fill();
  });
  band(auto.coverage.low, S * 0.25, S * 0.37);
  band(auto.coverage.high, S * 0.39, S * 0.46);
  for(const f of auto.frames){                           // кадрите: чакащи и отхвърлени
    if(f.state === 'ok' || f.walk) continue;
    const a = -Math.PI / 2 - (f.yaw - heading) * Math.PI / 180, r = S * (f.pitch > 8 ? 0.425 : 0.31);
    c.beginPath(); c.arc(m + Math.cos(a) * r, m + Math.sin(a) * r, S * 0.022, 0, 7);
    c.fillStyle = f.state === 'queued' ? '#fff' : '#e0563f'; c.fill();
  }
  c.beginPath(); c.moveTo(m, m); c.arc(m, m, S * 0.22, -Math.PI / 2 - 0.45, -Math.PI / 2 + 0.45); c.closePath();
  c.fillStyle = 'rgba(59,103,254,.85)'; c.fill();
}

const angleBetween = (a, b) => Math.acos(Math.max(-1, Math.min(1, a[0] * b[0] + a[1] * b[1] + a[2] * b[2]))) * 180 / Math.PI;

/* ---- телефонът: сам снима, докато човекът се върти ---- */
export function run({scan, stream, samples, post, toast, done}){
  let state = scan, running = true, sending = 0, lastShot = 0, finishing = false, epoch = scan.auto.epoch, walking = false;
  const shots = [];                                      // {d, at, bad}
  const view = new CloudView($('#cloud'));
  view.setEye(scan.height_mm);
  const video = $('#cam2');
  video.srcObject = stream;
  const grab = document.createElement('canvas');
  followCloud(view, scan.id, () => running);
  (async () => {                                         // съдбата на кадрите и покритието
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
    const d = last.d, yaw = Math.atan2(d[1], d[0]) * 180 / Math.PI, pitch = Math.asin(Math.max(-1, Math.min(1, d[2]))) * 180 / Math.PI;
    return {...last, yaw, pitch, speed: dt > 0.05 ? angleBetween(d, earlier.d) / dt : 0};
  }
  async function shoot(s, walk = false){
    const k = Math.min(1, 640 / Math.max(video.videoWidth, video.videoHeight));   // по-едро — за да има какво да се разпознава
    grab.width = Math.round(video.videoWidth * k); grab.height = Math.round(video.videoHeight * k);
    grab.getContext('2d').drawImage(video, 0, 0, grab.width, grab.height);
    const shot = {d: s.d, at: performance.now(), bad: false};
    if(!walk) shots.push(shot);
    lastShot = shot.at; sending++;
    try{
      state = await post(`/api/scan/${scan.id}/frame`, {jpeg: grab.toDataURL('image/jpeg', 0.78), alpha: s.a, beta: s.b, gamma: s.g,
        screen: screen.orientation?.angle ?? 0, ...(walk ? {walk: true} : {})});
      shot.index = state.auto.frames.length - 1;
      navigator.vibrate?.(12);
    }catch(er){ shot.bad = true; toast(er.message); }
    sending--;
  }
  function tick(){
    if(!running) return;
    requestAnimationFrame(tick);
    const s = sensor(), auto = state.auto, title = $('#auto-title'), hint = $('#auto-hint');
    $('#auto-count').textContent = t('{брой} кадъра', {брой: auto.ok}) + (auto.queued ? ` · ${t('обработват се')} ${auto.queued}` : '');
    const doneBtn = $('#auto-done');
    doneBtn.disabled = auto.ok < 8 || finishing;
    doneBtn.classList.toggle('go', auto.ready);
    if(!s){ title.textContent = t('Няма сигнал от сензора'); hint.textContent = t('Разрешете достъпа до движението на телефона.'); return; }
    view.setHeading(s.yaw);
    if(auto.epoch !== epoch){ epoch = auto.epoch; view.reset(); }   // стаята се очерта — моделът идва наново, вече в нея
    if(auto.room) view.setRoom(auto.room);
    drawRing($('#ring'), auto, s.yaw);
    for(const shot of shots){                            // отхвърленият кадър освобождава мястото си след малко
      const f = shot.index != null ? auto.frames[shot.index] : null;
      if(f && f.state === 'rejected' && !shot.bad){ shot.bad = true; shot.until = performance.now() + 3500; shot.why = f.why; if(f.why) toast(f.why); }
    }
    if(finishing) return;
    const walkBtn = $('#auto-walk');
    walkBtn.hidden = !auto.room;
    walkBtn.textContent = walking ? t('Спри разходката') : t('Разходка');
    walkBtn.classList.toggle('on', walking);
    view.setPosition(walking ? auto.walk.pos : null);
    if(walking){
      // човекът обикаля: сървърът намира мястото на всеки кадър по вече заснетото
      title.textContent = t('Разходка');
      hint.textContent = s.speed > 45 ? t('По-бавно — при бързо движение кадрите са размазани.')
        : auto.walk.last === false ? t('Не разпознах къде сте. Насочете към нещо вече заснето, с повече детайли — мебел, картина, ъгъл.')
        : t('Обикаляйте бавно и снимайте мебелите от другите им страни. Разпознати кадри: {брой} от {общо}.', {брой: auto.walk.ok, общо: auto.walk.tried});
      if(s.speed < 26 && sending < 2 && auto.queued <= 3 && performance.now() - lastShot > 800 && video.videoWidth
         && auto.frames.length < 250) shoot(s, true);
      return;
    }
    const lowDone = auto.coverage.low.filter(v => v >= 0.45).length, highDone = auto.coverage.high.filter(v => v >= 0.45).length;
    const now = performance.now();
    const taken = shots.some(shot => (!shot.bad || now < shot.until) && angleBetween(shot.d, s.d) < 14);
    const steady = s.speed < 32, upright = s.pitch > -55 && s.pitch < 60;
    if(s.speed > 60){ title.textContent = t('По-бавно'); hint.textContent = t('Въртете се бавно — при бързо движение кадрите са размазани.'); }
    else if(!upright){ title.textContent = t('Изправете телефона'); hint.textContent = t('Дръжте го пред гърдите си, леко наклонен надолу.'); }
    else if(auto.queued > 5){ title.textContent = t('Изчакайте малко'); hint.textContent = t('Моделът догонва заснетото.'); }
    else if(!auto.room){
      // стаята се очертава от тавана: той не се закрива от мебели
      title.textContent = t('Първо таванът');
      hint.textContent = s.pitch < 15 ? t('Вдигнете телефона, докато се виждат таванът и горният край на стените, и се завъртете бавно на място.')
        : s.pitch > 52 ? t('Малко по-ниско — в кадъра трябва да остава и горният край на стените.')
        : t('Така — завъртете се бавно, докато външният кръг се запълни. Стаята ще се очертае сама.');
    }
    else if(lowDone < 22){
      title.textContent = t('Сега надолу');
      hint.textContent = t('Стаята е очертана.') + ' ' + (s.pitch > -8 ? t('Наклонете телефона надолу — към мебелите и пода — и се завъртете още веднъж.')
        : t('Сивото във вътрешния кръг още не е заснето.'));
    }
    else { title.textContent = t('Стаята е заснета'); hint.textContent = t('Огледайте модела. Ако някъде е празно — насочете натам. После „Готово“.'); }
    if(!taken && steady && upright && sending < 2 && auto.queued <= 5 && now - lastShot > 380 && video.videoWidth
       && auto.frames.length < 150) shoot(s);
  }
  $('#auto-walk').onclick = () => { walking = !walking; };
  $('#auto-done').onclick = async () => {
    finishing = true;
    $('#auto-title').textContent = t('Строя стаята…');
    $('#auto-hint').textContent = t('От модела се вадят стените, таванът и мебелите.');
    try{
      state = await post(`/api/scan/${scan.id}/outline`, {});
      done(state);
    }catch(er){ toast(er.message); }
    finishing = false;
  };
  requestAnimationFrame(tick);
  return {stop(){ running = false; view.dispose(); }, state: () => state};
}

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
  /* моделът от /api/scan/<id>/mesh: 'DSM1', версия, върхове, триъгълници | xyz i16 (мм) | rgb u8 | номера u32 */
  apply(buffer){
    const view = new DataView(buffer);
    if(buffer.byteLength < 16 || view.getUint32(0, true) !== 0x314d5344) return false;
    const version = view.getUint32(4, true), nv = view.getUint32(8, true), nt = view.getUint32(12, true);
    if(!nv || buffer.byteLength < 16 + nv * 9 + nt * 12){ this.version = Math.max(this.version, version); return false; }
    const xyz = new Int16Array(buffer.slice(16, 16 + nv * 6)), rgb = new Uint8Array(buffer, 16 + nv * 6, nv * 3),
      index = new Uint32Array(buffer.slice(16 + nv * 9, 16 + nv * 9 + nt * 12));
    const pos = new Float32Array(nv * 3), col = new Float32Array(nv * 3);
    for(let i = 0; i < nv; i++){
      // светът на сървъра е X изток, Y север, Z нагоре (мм) → three.js: x, y нагоре, −z север (м)
      pos[3 * i] = xyz[3 * i] / 1000; pos[3 * i + 1] = xyz[3 * i + 2] / 1000; pos[3 * i + 2] = -xyz[3 * i + 1] / 1000;
      col[3 * i] = LIN[rgb[3 * i]]; col[3 * i + 1] = LIN[rgb[3 * i + 1]]; col[3 * i + 2] = LIN[rgb[3 * i + 2]];
    }
    const g = new THREE.BufferGeometry();
    g.setAttribute('position', new THREE.BufferAttribute(pos, 3));
    g.setAttribute('color', new THREE.BufferAttribute(col, 3));
    g.setIndex(new THREE.BufferAttribute(index, 1));
    g.computeVertexNormals();
    if(this.mesh){ this.scene.remove(this.mesh); this.mesh.geometry.dispose(); }
    this.mesh = new THREE.Mesh(g, this.material);
    this.mesh.frustumCulled = false;
    this.scene.add(this.mesh);
    this.version = version; this.triangles = nt;
    return true;
  }
  reset(){ if(this.mesh){ this.scene.remove(this.mesh); this.mesh.geometry.dispose(); this.mesh = null; } this.version = 0; this.triangles = 0; }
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
  dispose(){ this.alive = false; this.controls?.dispose(); this.mesh?.geometry.dispose(); this.material.dispose(); this.renderer.dispose(); }
}

/* тегли новия модел, щом сървърът го построи (дълга заявка), докато `alive()` е вярно */
export async function followMesh(view, id, alive){
  while(alive()){
    try{
      const reply = await fetch(`/api/scan/${id}/mesh?since=${view.version}&wait=12`, {credentials: 'same-origin'});
      if(!reply.ok){ await new Promise(r => setTimeout(r, 3000)); continue; }
      const data = await reply.arrayBuffer();
      if(alive()) view.apply(data);
    }catch{ await new Promise(r => setTimeout(r, 3000)); }
  }
}

const angleBetween = (a, b) => Math.acos(Math.max(-1, Math.min(1, a[0] * b[0] + a[1] * b[1] + a[2] * b[2]))) * 180 / Math.PI;

/* ---- телефонът: снима сам, докато човекът обикаля ---- */
export function run({scan, stream, samples, post, toast, done}){
  let state = scan, running = true, sending = 0, lastShot = 0, lastDir = null, finishing = false, told = null;
  const view = new MeshView($('#cloud'));
  const video = $('#cam2');
  video.srcObject = stream;
  const grab = document.createElement('canvas');
  $('#ring').hidden = true; $('#auto-walk').hidden = true;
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
    const k = Math.min(1, 640 / Math.max(video.videoWidth, video.videoHeight));
    grab.width = Math.round(video.videoWidth * k); grab.height = Math.round(video.videoHeight * k);
    grab.getContext('2d').drawImage(video, 0, 0, grab.width, grab.height);
    lastShot = performance.now(); lastDir = s.d; sending++;
    try{
      state = await post(`/api/scan/${scan.id}/frame`, {jpeg: grab.toDataURL('image/jpeg', 0.8), alpha: s.a, beta: s.b, gamma: s.g,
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
    view.setPosition(auto.pos);
    if(auto.room) view.setRoom(auto.room);
    if(finishing) return;
    const now = performance.now();
    if(s.speed > 70){ title.textContent = t('По-бавно'); hint.textContent = t('При бързо движение кадрите са размазани.'); }
    else if(n >= 110){ title.textContent = t('Кадрите са достатъчно'); hint.textContent = t('Натиснете „Готово“.'); }
    else if(n < 6){ title.textContent = t('Снимам…'); hint.textContent = t('Обикаляйте бавно из стаята и насочвайте телефона навсякъде — стени, под, таван, мебели от различни страни.'); }
    else if(!auto.mesh){ title.textContent = t('Строя модела…'); hint.textContent = t('Продължавайте да обикаляте — първият модел идва след няколко секунди.'); }
    else {
      title.textContent = t('Моделът расте');
      hint.textContent = !auto.floor ? t('Насочете телефона и към пода — по него се мери мащабът.')
        : t('Дупките в модела още не са заснети — насочете натам. Може да ходите. Когато сте доволни — „Готово“.');
    }
    // нов кадър: при ново гледане (≥ 10°) или след време (човекът може да се е преместил)
    const turned = lastDir ? angleBetween(lastDir, s.d) : 180;
    if(s.speed < 40 && sending < 2 && n < 110 && video.videoWidth && now - lastShot > 700 && (turned >= 10 || now - lastShot > 2200)) shoot(s);
  }
  $('#auto-done').onclick = async () => {
    finishing = true;
    $('#auto-title').textContent = t('Строя окончателния модел…');
    $('#auto-hint').textContent = t('Всички кадри се гледат заедно още веднъж — около половин минута.');
    try{
      state = await post(`/api/scan/${scan.id}/outline`, {});
      done(state);
    }catch(er){ toast(er.message); }
    finishing = false;
  };
  requestAnimationFrame(tick);
  return {stop(){ running = false; view.dispose(); }, state: () => state};
}

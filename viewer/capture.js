/* Заснемането за сайта — режими само по адрес, никога при обикновено отваряне. Изнесено от app.js.
   ?capture=1 — кадрите на стаите; ?embed=1&tour=1 — обиколката за началната страница;
   ?capture=scrub — поредицата за началния екран; ?capture=qa — визуалната проверка преди/след. */
import {whenTexturesReady} from './materials.js';
import * as THREE from 'three';

/* ctx — константите и функциите на огледа (app.js), подадени веднъж;
   live — променливите му, четени и писани на живо (get/set). */
export function setupCapture(ctx, live){
  const {CAP, CAPTURE_Q, CUT_HEIGHT, EMBED, HERO_FOV, ORBIT_FOV, PARAMS, WALK_FOV, applyDusk, applyLook, applyTime, camera, canvas, deselect, draw, el, labelGroup, look, orbit, quality, refreshWindowShadows, renderer, scene, scheduleProbes, setCut, setTimeParams, settleProbes, showLux, switchStyle, tellParent, tr, updateCeilingParts, viewFor} = ctx;
  /* ---------- кадри за сайта (?capture=1) ----------
     Кадрите на сайта са от самия модел, не рисувани: всеки стил отгоре
     нощем и денем, и по един за картите „Материали", „Осветление" и
     „Ден / Нощ". Изпращат се на `server.py --dev`, който ги записва в
     web/assets/renders/. Пуска се наново след всяка промяна в модела. */
  // Кадрите се рисуват ръчно, не чрез requestAnimationFrame: в скрит
  // раздел той не идва и заснемането увисваше на първия кадър. Между тях
  // се отстъпва през MessageChannel, не с таймер: скрит раздел получава
  // таймерите си веднъж в минута и кадър чакаше по шест минути.
  const yieldTask = () => new Promise(done => {
    const channel = new MessageChannel();
    channel.port1.onmessage = () => done();
    channel.port2.postMessage(0);
  });
  const nextFrames = async n => {
    await whenTexturesReady();
    for(let i = 0; i < n; i++){
      draw();
      await yieldTask();
    }
  };

  async function captureShots(){
    const styles = Object.keys(live.meta.styles || {});
    live.captureDetail = true;
    const shots = [];
    // отпред и високо — като плана: спалнята горе вляво, дневната горе вдясно
    const above = live.presets.hero.dir;
    const living = live.findCamera('hero') || live.findCamera('living');
    styles.forEach(style => {
      // целият апартамент отгоре — за първата секция на сайта, нощем
      shots.push({name: 'hero-' + style, style, night: true, dusk: true, dir: above, zoom: 0.84, cut: CUT_HEIGHT,
                  w: 1600, h: 1100, transparent: true});
      // дневната отвътре — по нея стилът личи
      shots.push({name: 'style-' + style, style, night: false, camera: living, w: 1200, h: 900});
    });
    // „Как работи": стъпка по стъпка, от голите стени до осветения дом
    shots.push({name: 'step-walls', style: 'modern', cut: CUT_HEIGHT, night: false, dir: above, zoom: 0.9, w: 900, h: 620,
                furniture: false});
    shots.push({name: 'step-furnished', style: 'modern', cut: CUT_HEIGHT, night: false, dir: above, zoom: 0.9, w: 900, h: 620});
    shots.push({name: 'step-checks', style: 'modern', cut: CUT_HEIGHT, night: true, dir: above, zoom: 0.9, w: 900, h: 620,
                heatmap: true, furniture: false});
    shots.push({name: 'step-final', style: 'modern', cut: CUT_HEIGHT, night: true, dusk: true, dir: above, zoom: 0.9, w: 900, h: 620});
    shots.push({name: 'card-materials', style: 'modern', night: false, view: 'top', zoom: 0.62, w: 720, h: 440});
    shots.push({name: 'card-light', style: 'modern', night: true, camera: living, lookUp: 0.55, w: 720, h: 440});
    shots.push({name: 'card-daynight', style: 'nordic', night: true, camera: living, w: 720, h: 440});
    ['bedroom', 'kitchen', 'bath'].forEach(kind => {
      const cam = live.findCamera(kind);
      if(cam) shots.push({name: 'room-' + kind, style: 'modern', night: false, camera: cam, w: 900, h: 620});
    });
    // &only=hero-photo,… — само тези кадри (другите остават, както са)
    const only = PARAMS.get('only')?.split(',');
    if(only) shots.splice(0, shots.length, ...shots.filter(s => only.includes(s.name)));

    renderer.setPixelRatio(1);
    // &scale=2 — по-големи кадри (напр. за видео); &set=… — в свой набор, не върху кадрите на сайта
    const scale = Math.max(1, Math.min(3, parseFloat(PARAMS.get('scale')) || 1));
    const into = PARAMS.get('set') ? '&set=' + PARAMS.get('set') : '';
    const saved = [];
    for(const shot of shots){
      if(!shot.camera && !shot.dir && !shot.walk && !live.presets[shot.view]){
        saved.push(shot.name + ':без-камера');
        continue;
      }
      await switchStyle(shot.style);
      live.night = shot.night;
      applyTime();
      renderer.setSize(Math.round(shot.w * scale), Math.round(shot.h * scale), false);
      camera.aspect = shot.w / shot.h;
      camera.updateProjectionMatrix();
      if(shot.dusk) applyDusk();
      if(shot.time !== undefined) setTimeParams(shot.time);
      live.furnitureGroup.visible = shot.furniture !== false;
      setCut(shot.cut || 0);
      el('t-heatmap').checked = !!shot.heatmap;
      showLux();
      if(shot.camera){
        live.goToCamera(shot.camera);
        if(shot.lookUp){ look.pitch = shot.lookUp; applyLook(); }
      }else if(shot.walk){
        if(live.mode !== 'walk') setMode('walk');
        look.yaw = shot.walk.yaw;
        look.pitch = shot.walk.pitch;
        applyLook();
      }else{
        if(live.mode !== 'orbit') setMode('orbit');
        if(shot.room){
          // отблизо в най-голямата стая — там е обзавеждането, по което стилът личи
          const room = live.meta.rooms.reduce((a, b) => (b.area_m2 > a.area_m2 ? b : a));
          const target = new THREE.Vector3(room.label[0], 0.4, room.label[2]);
          camera.position.copy(target.clone().add(shot.dir.clone().normalize().multiplyScalar(shot.distance)));
          orbit.target.copy(target);
        }else{
          const [position, target] = viewFor(shot.dir ? {dir: shot.dir, margin: 1.0, fov: HERO_FOV}
                                                      : live.presets[shot.view]);
          camera.position.copy(target.clone().add(position.clone().sub(target).multiplyScalar(shot.zoom)));
          orbit.target.copy(target);
        }
        orbit.update();
        live.t = 1;
      }
      live.world.setInterior(live.mode === 'walk', !!shot.transparent);
      renderer.shadowMap.needsUpdate = true;
      await nextFrames(2);
      settleProbes();
      await nextFrames(28);
      draw();
      const blob = await (await fetch(renderer.domElement.toDataURL('image/webp', CAPTURE_Q || 0.86))).blob();
      const reply = await fetch('/api/dev/render?name=' + shot.name + into, {method: 'POST', body: blob});
      saved.push(shot.name + ':' + reply.status);
    }
    document.title = 'Кадрите: ' + saved.join(' ');
    document.body.dataset.capture = saved.join(' ');
  }

  /* ---------- обиколка за началото на сайта (?embed=1&tour=1) ----------
     Сайтът казва докъде е скролът (archistudio:tour {p, left}), а огледът
     движи камерата по историята — същата като поредицата кадри, но жива:
       0 – 30 %  скицата избледнява, стените израстват, мебелите поникват,
                 камерата се накланя от право отгоре и обикаля;
      30 – 78 %  вътре: дневна → кухня → спалня → баня, бавно навътре;
      78 – 100 % пак отгоре — денят минава в нощ, лампите светват.
     При смяна отгоре ↔ вътре кадърът за миг притъмнява — прескачането през
     стените не се вижда. Мишката (archistudio:tilt) накланя леко. Докато е
     отгоре в началото, точките на стаите се пращат на сайта (archistudio:pins).
     `left` — колко от ширината отляво е под текста: апартаментът отгоре се
     центрира в останалото (изместен обектив). &bg=241d17 — цветът на сайта
     под скицата. */
  const TOUR = (EMBED && PARAMS.get('tour') === '1') || PARAMS.get('capture') === 'tour';
  const TOUR_ROOMS = ['living', 'kitchen', 'bedroom', 'bath'];
  const TOUR_EDGES = [0.30, 0.42, 0.54, 0.66, 0.78];
  const tour = {on: false, p: 0, goal: 0, tilt: {x: 0, y: 0}, tiltGoal: {x: 0, y: 0}, left: 0, stage: '',
                sketch: null, fitBox: null, sketchBox: null, pins: false, pinsSent: false, counts: {},
                cutPlane: null, cutAt: null, tod: -1};
  const UPV = new THREE.Vector3(0, 1, 0);
  const clamp01 = x => Math.min(1, Math.max(0, x));
  const ease01 = x => { x = clamp01(x); return x * x * (3 - 2 * x); };

  function countTourRooms(){
    tour.counts = {};
    (live.meta?.styles?.[live.currentStyle]?.items || []).forEach(i => { tour.counts[i.room] = (tour.counts[i.room] || 0) + 1; });
  }

  async function startTour(){
    orbit.enabled = false;
    labelGroup.visible = false;
    live.captureDetail = true;                 // пълните модели — отблизо в стаите
    const bg = /^[0-9a-f]{6}$/i.test(PARAMS.get('bg') || '') ? '#' + PARAMS.get('bg') : null;
    tour.sketch = await loadSketch(PARAMS.get('sketch') || '/assets/demo-plan.svg', 0.4, bg).catch(() => null);
    tour.fitBox = live.modelBox.clone();
    tour.fitBox.max.y = Math.min(tour.fitBox.max.y, 2.0);
    tour.sketchBox = tour.sketch ? new THREE.Box3().setFromObject(tour.sketch) : null;
    if(tour.sketch) tour.sketch.visible = false;
    countTourRooms();
    renderer.shadowMap.autoUpdate = true;
    tour.on = true;
    tourApply(0);
    // за проверка от сайта (същият произход): show(p) — кадърът на дадено място
    // от историята веднага, без анимация (скрит панел не дава кадри)
    window.archistudioTour = {tour, camera, THREE, show: p => { tour.goal = tour.p = p; tourApply(p); draw(); }};
  }

  function tourStage(p){
    if(p < TOUR_EDGES[0]) return 'build';
    if(p >= TOUR_EDGES[4]) return 'night';
    return TOUR_ROOMS[Math.min(3, Math.floor((p - TOUR_EDGES[0]) / 0.12))];
  }

  function setTourStage(stage){
    if(stage === tour.stage) return;
    tour.stage = stage;
    const inside = TOUR_ROOMS.includes(stage);
    live.mode = inside ? 'walk' : 'orbit';
    live.world.setInterior(inside, !inside);
    if(!inside) live.world.studio.visible = false;   // без сянка по земята — фонът е на сайта
    updateCeilingParts();
    camera.userData.hfov = 0;
    camera.userData.shift = 0;
    if(inside){
      tourCut(0);
      live.furnitureGroup.visible = true;
      live.furnitureGroup.scale.y = 1;
      if(tour.sketch) tour.sketch.visible = false;
      scheduleProbes();
    }
    setTimeParams(live.tod);
    refreshWindowShadows();
    renderer.shadowMap.needsUpdate = true;
  }

  /* Разрезът по време на обиколката: същата равнина се мести (setCut на всеки
     кадър прекомпилира шейдърите); setCut наистина — само при включване и в края. */
  function tourCut(h){
    if(!h){
      if(live.cutPlane) setCut(0);
      tour.cutPlane = null;
      tour.cutAt = null;
      return;
    }
    if(!live.cutPlane || !tour.cutPlane){
      setCut(h);
      tour.cutPlane = CAP.clippingPlanes[0] || null;
      tour.cutAt = h;
      return;
    }
    tour.cutPlane.constant = h;
    live.cutPlane = h;
    if(h >= CUT_HEIGHT - 1e-3 && Math.abs(h - tour.cutAt) > 0.02){
      setCut(h);
      tour.cutPlane = CAP.clippingPlanes[0] || null;
      tour.cutAt = h;
    }
  }

  /* Като fitInFrame, но със свои граници по x и y (в нормализирани координати). */
  function tourFit(box, target, xMin, xMax, yMin, yMax){
    const corners = [];
    for(const x of [box.min.x, box.max.x])
      for(const y of [box.min.y, box.max.y])
        for(const z of [box.min.z, box.max.z]) corners.push(new THREE.Vector3(x, y, z));
    const away = camera.position.clone().sub(target);
    const fits = k => {
      camera.position.copy(target.clone().add(away.clone().multiplyScalar(k)));
      camera.lookAt(target);
      camera.updateMatrixWorld();
      return corners.every(c => {
        const q = c.clone().project(camera);
        return q.z < 1 && q.x >= xMin && q.x <= xMax && q.y >= yMin && q.y <= yMax;
      });
    };
    let near = 0.2, far = 8;
    for(let i = 0; i < 26; i++){
      const mid = (near + far) / 2;
      if(fits(mid)) far = mid; else near = mid;
    }
    fits(far);
  }

  function exteriorPose(p){
    const topDir = live.presets.top.dir.clone().normalize();
    const heroDir = live.presets.hero.dir.clone().normalize();
    let dir, rot, sketchK = 0, cut = CUT_HEIGHT, grow = 1, tt = 0;
    if(tour.stage === 'night'){
      const k = (p - TOUR_EDGES[4]) / (1 - TOUR_EDGES[4]);
      dir = heroDir.clone();
      rot = -30 + 40 * ease01(k);
      tt = 0.92 * ease01((k - 0.1) / 0.6);
    }else{
      sketchK = 1 - ease01((p - 0.04) / 0.08);
      dir = topDir.clone().lerp(heroDir, ease01((p - 0.06) / 0.18)).normalize();
      rot = -30 * ease01((p - 0.18) / 0.12);
      cut = 0.31 + (CUT_HEIGHT - 0.31) * ease01((p - 0.08) / 0.1);
      grow = ease01((p - 0.17) / 0.11);
    }
    // мишката: лек наклон около апартамента
    dir.applyAxisAngle(UPV, THREE.MathUtils.degToRad(rot + tour.tilt.x * 7));
    dir.y += tour.tilt.y * 0.12;
    dir.normalize();

    if(tour.sketch){
      tour.sketch.material.opacity = sketchK;
      tour.sketch.visible = sketchK > 0.002;
    }
    tourCut(cut);
    live.furnitureGroup.visible = grow > 0.002;
    live.furnitureGroup.scale.y = Math.max(0.002, grow);
    if(Math.abs(tt - tour.tod) > 0.002){ tour.tod = tt; setTimeParams(tt); }

    camera.fov = HERO_FOV;
    camera.userData.shiftX = tour.left;
    camera.updateProjectionMatrix();
    const [position, target] = viewFor({dir, margin: 0.74, fov: HERO_FOV});
    camera.position.copy(position);
    const box = tour.fitBox.clone();
    if(tour.sketch && sketchK > 0.002) box.union(tour.sketchBox);
    // отляво е текстът, отгоре — лентата на сайта
    tourFit(box, target, -1 + 2 * tour.left + 0.06, 0.94, -0.86, 0.8);
  }

  function interiorPose(p){
    const i = TOUR_ROOMS.indexOf(tour.stage);
    const k = (p - (TOUR_EDGES[0] + i * 0.12)) / 0.12;
    const cam = live.findCamera(tour.stage);
    if(!cam) return;
    const pos = new THREE.Vector3(...cam.position), target = new THREE.Vector3(...cam.target);
    const ahead = target.clone().sub(pos);
    ahead.y = 0;
    ahead.normalize();
    pos.addScaledVector(ahead, 0.22 * ease01(k));          // бавно навътре (в банята повече опира в стената)
    const look = target.clone().sub(pos)
      .applyAxisAngle(UPV, THREE.MathUtils.degToRad(4 - 8 * ease01(k) - tour.tilt.x * 4));
    camera.userData.shiftX = 0;
    camera.userData.hfov = cam.hfov || 0;
    camera.userData.shift = cam.shift || 0;
    if(!cam.hfov) camera.fov = WALK_FOV;
    camera.updateProjectionMatrix();
    camera.position.copy(pos);
    camera.lookAt(pos.clone().add(look).add(new THREE.Vector3(0, tour.tilt.y * 0.12, 0)));
    if(Math.abs(tour.tod) > 0.002){ tour.tod = 0; setTimeParams(0); }
  }

  function tourApply(p){
    setTourStage(tourStage(p));
    if(TOUR_ROOMS.includes(tour.stage)) interiorPose(p); else exteriorPose(p);
    // за миг тъмно при смяна отгоре ↔ вътре и между стаите
    const dip = Math.max(...TOUR_EDGES.map(b => 1 - Math.abs(p - b) / 0.016));
    renderer.domElement.style.opacity = String(1 - clamp01(dip));
    sendPins(p);
  }

  function sendPins(p){
    const show = tour.pins && p < 0.05 && tour.stage === 'build';
    if(!show){
      if(tour.pinsSent){ tellParent({type: 'archistudio:pins', pins: []}); tour.pinsSent = false; }
      return;
    }
    const w = renderer.domElement.clientWidth, h = renderer.domElement.clientHeight;
    const pins = (live.meta.rooms || []).map(r => {
      const q = new THREE.Vector3(r.label[0], 0.4, r.label[2]).project(camera);
      return {id: r.id, name: r.name, area: r.area_m2, items: tour.counts[r.name] || 0,
              x: Math.round((q.x + 1) / 2 * w), y: Math.round((1 - q.y) / 2 * h)};
    });
    tellParent({type: 'archistudio:pins', pins, fade: clamp01(1 - p / 0.05)});
    tour.pinsSent = true;
  }

  function tourStep(delta){
    const k = 1 - Math.exp(-delta * 5);
    tour.p += (tour.goal - tour.p) * k;
    tour.tilt.x += (tour.tiltGoal.x - tour.tilt.x) * k;
    tour.tilt.y += (tour.tiltGoal.y - tour.tilt.y) * k;
    tourApply(tour.p);
  }

  /* Обиколката, заснета веднъж: живият оглед на целия екран беше твърде
     тежък за браузъра на посетителя (паметта свършваше). Същата история —
     скица, стени, мебели, четирите стаи, нощ — като N кадъра 1600×900:
     отгоре с прозрачен фон (апартаментът стои върху цвета на сайта),
     отвътре — цели. Точките на стаите (къде са в първия кадър, в дялове от
     кадъра) остават в body.dataset.pins — сайтът ги показва като HTML.
     &frames=180; &bg=221b15 — цветът под скицата. */
  async function captureTour(){
    const N = Math.max(24, Math.min(400, parseInt(PARAMS.get('frames')) || 180));
    // 1600×900: отвътре кадърът покрива целия екран — по-малък се разтяга размазан
    const W = parseInt(PARAMS.get('w')) || 1600, H = Math.round(W * 9 / 16);
    renderer.setPixelRatio(1);
    renderer.setSize(W, H, false);
    camera.aspect = W / H;
    camera.updateProjectionMatrix();
    await startTour();
    tour.paused = true;                // кадрите се движат оттук, не от tick
    tour.left = 0;
    tourApply(0);
    document.body.dataset.pins = JSON.stringify((live.meta.rooms || []).map(r => {
      const q = new THREE.Vector3(r.label[0], 0.4, r.label[2]).project(camera);
      return {name: r.name, area: r.area_m2, items: tour.counts[r.name] || 0,
              x: +((q.x + 1) / 2).toFixed(4), y: +((1 - q.y) / 2).toFixed(4)};
    }));
    const pad = n => String(n).padStart(4, '0');
    const bad = [];
    let stage = '';
    for(let i = 0; i < N; i++){
      const p = i / (N - 1);
      document.body.dataset.tourStep = String(i);
      tour.goal = tour.p = p;
      tourApply(p);
      const fresh = tour.stage !== stage;
      stage = tour.stage;
      if(fresh) settleProbes();
      await nextFrames(fresh ? 24 : 3);
      draw();
      const blob = await (await fetch(renderer.domElement.toDataURL('image/webp', CAPTURE_Q || 0.78))).blob();
      // &set=tour-en — английската скица (страницата е отворена с ?lang=en)
      const reply = await fetch('/api/dev/render?set=' + (PARAMS.get('set') || 'tour') + '&name=f-' + pad(i + 1), {method: 'POST', body: blob});
      if(!reply.ok) bad.push(i + ':' + reply.status);
    }
    document.title = 'Обиколката: ' + N + ' кадъра' + (bad.length ? ', грешки ' + bad.join(' ') : '');
    document.body.dataset.capture = 'tour:' + N + (bad.length ? ':грешки' : ':готово');
  }

  /* ---------- поредица за началния екран (?capture=scrub) ----------
     Кадрите, които сайтът превърта при скрол (web/assets/hero-scrub.js):
     истинският модел, не рисуван. Една история в N кадъра:
       0 – 22 %  скицата — чертежът на същия план (web/assets/demo-plan.svg),
                 положен върху модела в мерките си, светли линии без лист —
                 избледнява;
      12 – 32 %  стените израстват от плоския план (разрезът се вдига);
       8 – 40 %  камерата се накланя от право отгоре към изгледа „като плана";
      22 – 45 %  мебелите поникват от пода (растат по височина);
      40 – 100 % камерата бавно обикаля и приближава;
      58 – 92 %  денят минава през залеза в нощ — лампите се палят.
     Фонът е прозрачен: апартаментът стои направо върху цвета на секцията.
     &frames=150 — колко кадъра; &style=modern — кой стил;
     &sketch=/assets/demo-plan.svg — чертежът (празно — без скица). */

  /* Чертежът като светли линии върху модела: SVG от tools/plan_svg.py — в
     мм, с data-y-max (SVG y = y_max − y); в сцената x = x/1000, z = −y/1000,
     така линиите на скицата лягат точно върху стените. Листът (белият фон)
     се маха, а тъмните линии стават светли — на тъмния фон на сайта. */
  const SKETCH_COLOURS = {'#1d1c1a': '#f4efe8', '#55514c': '#ddd5ca', '#6f6b66': '#cfc7bc', '#8d8984': '#aaa298',
                          '#7f9db3': '#a9cbe3', '#f1efec': 'rgba(255,255,255,0.06)', '#f7f3ec': 'rgba(255,255,255,0.08)',
                          '#ffffff': 'none'};
  async function loadSketch(url, height, backing = null){
    let text = await (await fetch(url)).text();
    text = text.replace(/(fill|stroke)="(#[0-9a-fA-F]{6})"/g,
                        (all, what, colour) => `${what}="${SKETCH_COLOURS[colour.toLowerCase()] || colour}"`);
    const root = new DOMParser().parseFromString(text, 'image/svg+xml').documentElement;
    const [vx, vy, vw, vh] = (root.getAttribute('viewBox') || '').split(/\s+/).map(Number);
    const yMax = parseFloat(root.getAttribute('data-y-max'));
    if(![vx, vy, vw, vh, yMax].every(Number.isFinite)) return null;
    const img = new Image();
    img.src = URL.createObjectURL(new Blob([text], {type: 'image/svg+xml'}));
    await img.decode();
    const canvas = document.createElement('canvas');
    canvas.width = 4096;
    canvas.height = Math.round(4096 * vh / vw);
    const g2 = canvas.getContext('2d');
    if(backing){
      // подложка в цвета на страницата, с меки ръбове: под линиите моделът не
      // се вижда, а рамка няма — краищата се сливат с фона
      g2.filter = `blur(${Math.round(canvas.width * 0.025)}px)`;
      g2.fillStyle = backing;
      g2.fillRect(canvas.width * 0.06, canvas.height * 0.07, canvas.width * 0.88, canvas.height * 0.86);
      g2.filter = 'none';
    }
    g2.drawImage(img, 0, 0, canvas.width, canvas.height);
    const texture = new THREE.CanvasTexture(canvas);
    texture.colorSpace = THREE.SRGBColorSpace;
    texture.anisotropy = renderer.capabilities.getMaxAnisotropy();
    const sheet = new THREE.Mesh(new THREE.PlaneGeometry(vw / 1000, vh / 1000),
      new THREE.MeshBasicMaterial({map: texture, transparent: true, toneMapped: false,
                                   depthTest: false, depthWrite: false}));
    sheet.rotation.x = -Math.PI / 2;       // горният ръб на листа — към −z (север на плана)
    sheet.position.set((vx + vw / 2) / 1000, height, -(yMax - (vy + vh / 2)) / 1000);
    sheet.renderOrder = 100;
    scene.add(sheet);
    return sheet;
  }

  /* Камерата по линията си — на такова разстояние, че ъглите на кутията да
     стигат точно до `limit` (в нормализирани координати на кадъра): не по-
     близо (отрязва се), не по-далеч (смалява се). Двоично търсене. */
  function fitInFrame(box, target, limit){
    if(!box) return;
    const corners = [];
    for(const x of [box.min.x, box.max.x])
      for(const y of [box.min.y, box.max.y])
        for(const z of [box.min.z, box.max.z]) corners.push(new THREE.Vector3(x, y, z));
    const away = camera.position.clone().sub(target);
    const reach = k => {
      camera.position.copy(target.clone().add(away.clone().multiplyScalar(k)));
      camera.updateMatrixWorld();
      return Math.max(...corners.map(c => { const p = c.clone().project(camera); return Math.max(Math.abs(p.x), Math.abs(p.y)); }));
    };
    let near = 0.2, far = 6;
    for(let step = 0; step < 30; step++){
      const mid = (near + far) / 2;
      if(reach(mid) > limit) near = mid; else far = mid;
    }
    reach(far);
    orbit.update();
  }

  async function captureScrub(){
    const N = Math.max(12, Math.min(400, parseInt(PARAMS.get('frames')) || 150));
    const W = 1280, H = 720;
    const style = PARAMS.get('style') || live.meta.default_style || Object.keys(live.meta.styles || {})[0];
    live.captureDetail = true;
    await switchStyle(style);
    renderer.setPixelRatio(1);
    renderer.setSize(W, H, false);
    camera.aspect = W / H;
    if(live.mode !== 'orbit') setMode('orbit');
    live.night = false;
    applyTime();
    renderer.shadowMap.autoUpdate = true;
    live.world.setInterior(false, true);
    const clamp01 = x => Math.min(1, Math.max(0, x));
    const ease = x => { x = clamp01(x); return x * x * (3 - 2 * x); };
    const topDir = live.presets.top.dir.clone().normalize();
    const heroDir = live.presets.hero.dir.clone().normalize();
    const up = new THREE.Vector3(0, 1, 0);
    const pad = n => String(n).padStart(4, '0');
    const sketchUrl = PARAMS.has('sketch') ? PARAMS.get('sketch') : '/assets/demo-plan.svg';
    const sketch = sketchUrl ? await loadSketch(sketchUrl, 0.4).catch(() => null) : null;
    const fitBox = live.modelBox.clone();
    fitBox.max.y = Math.min(fitBox.max.y, 2.0);
    const sketchBox = sketch ? new THREE.Box3().setFromObject(sketch) : null;
    const frameCanvas = Object.assign(document.createElement('canvas'), {width: W, height: H});
    const frame2d = frameCanvas.getContext('2d');
    let settled = false;
    const saved = [];
    for(let i = 0; i < N; i++){
      const k = i / (N - 1);
      document.body.dataset.scrubStep = String(i);
      // камерата: отгоре → „като плана", после обикаля и приближава
      // скицата избледнява, а моделът под нея се появява
      const sketchK = sketch ? 1 - ease((k - 0.06) / 0.16) : 0;
      const dir = topDir.clone().lerp(heroDir, ease((k - 0.08) / 0.32)).normalize();
      dir.applyAxisAngle(up, THREE.MathUtils.degToRad(-48) * ease((k - 0.4) / 0.6));
      const zoom = 1 - 0.2 * ease((k - 0.35) / 0.65);
      const [position, target] = viewFor({dir, margin: 0.74, fov: HERO_FOV});
      camera.position.copy(target.clone().add(position.clone().sub(target).multiplyScalar(zoom)));
      orbit.target.copy(target);
      orbit.update();
      live.t = 1;
      camera.updateProjectionMatrix();
      // целият апартамент — в кадъра и колкото може по-голям: при обикалянето
      // и приближаването ъгълът му излизаше отдолу и сайтът го показваше
      // отрязан с права линия. Височината — до срязаните стени и високите
      // мебели (2 м), не до тавана; докато се вижда скицата — и тя с размерите.
      const frame = fitBox.clone();
      if(sketch && sketchK > 0.002) frame.union(sketchBox);
      fitInFrame(frame, target, 0.95 - 0.06 * (1 - ease((k - 0.35) / 0.65)));
      // стените израстват от плоския план до разреза
      setCut(0.31 + (CUT_HEIGHT - 0.31) * ease((k - 0.12) / 0.2));
      // мебелите растат от пода
      const grow = ease((k - 0.22) / 0.23);
      live.furnitureGroup.visible = grow > 0.002;
      live.furnitureGroup.scale.y = Math.max(0.002, grow);
      // ден → залез → нощ (до здрача — стените не потъват в тъмно)
      setTimeParams(0.92 * ease((k - 0.58) / 0.34));
      live.world.setInterior(false, true);       // часът пак пали небето — фонът остава прозрачен
      live.world.studio.visible = false;         // без сянката по земята: при ниско слънце е дълъг тъмен правоъгълник
      renderer.shadowMap.needsUpdate = true;
      if(grow >= 1 && !settled){ settled = true; settleProbes(); }
      // Два пласта, смесени: моделът (с 1 − скицата) и скицата сама. Докато
      // скицата е отгоре, моделът под нея е избледнял — светлите линии се
      // четат на тъмния фон на сайта, без лист и без рамка.
      if(sketch) sketch.visible = false;
      await nextFrames(i === 0 ? 30 : 3);
      draw();
      frame2d.clearRect(0, 0, W, H);
      frame2d.globalAlpha = 1 - sketchK;
      frame2d.drawImage(renderer.domElement, 0, 0, W, H);
      if(sketch && sketchK > 0.002){
        const others = scene.children.filter(c => c !== sketch && c.visible);
        others.forEach(c => { c.visible = false; });
        sketch.visible = true;
        sketch.material.opacity = 1;
        draw();
        frame2d.globalAlpha = sketchK;
        frame2d.drawImage(renderer.domElement, 0, 0, W, H);
        sketch.visible = false;
        others.forEach(c => { c.visible = true; });
      }
      frame2d.globalAlpha = 1;
      const blob = await (await fetch(frameCanvas.toDataURL('image/webp', 0.82))).blob();
      const reply = await fetch('/api/dev/render?set=scrub&name=f-' + pad(i + 1), {method: 'POST', body: blob});
      if(!reply.ok) saved.push(i + ':' + reply.status);
    }
    live.furnitureGroup.scale.y = 1;
    if(sketch) scene.remove(sketch);
    document.title = 'Поредицата: ' + N + ' кадъра' + (saved.length ? ', грешки ' + saved.join(' ') : '');
    document.body.dataset.capture = 'scrub:' + N + (saved.length ? ':грешки' : ':готово');
  }

  /* ---------- визуална проверка (?capture=qa&set=before|after) ----------
     Шест кадъра на основния стил: целият апартамент отгоре, четирите стаи
     отвътре и нощта. Камерата на всеки кадър се записва (положение,
     ориентация, обектив, режим) и се връща в `data-qa`; подадена обратно с
     `&cams=`, тя се използва точно — така „след" е от същата точка като
     „преди", колкото и да се е променило обзавеждането. */
  async function captureQa(){
    const set = PARAMS.get('set') || 'before';
    live.captureDetail = true;
    let given = {};
    try{ given = JSON.parse(PARAMS.get('cams') || '{}'); }catch{ given = {}; }
    const style = live.meta.default_style || Object.keys(live.meta.styles || {})[0];
    const shots = [
      {name: 'hero', view: 'hero', night: false, cut: CUT_HEIGHT},
      {name: 'overview', view: 'hero', night: false},
      {name: 'living', room: 'living', night: false},
      {name: 'kitchen', room: 'kitchen', night: false},
      {name: 'bedroom', room: 'bedroom', night: false},
      {name: 'bath', room: 'bath', night: false},
      {name: 'night', view: 'hero', night: true, dusk: true, cut: CUT_HEIGHT},
      {name: 'living-night', room: 'living', night: true},
      // камерите на визуализацията (по-новите: хоризонт, изместен кадър)
      ...['hero', 'living', 'kitchen', 'bedroom', 'bath', 'balcony']
        .map(kind => ({name: 'pv-' + kind, room: kind, night: false})),
      {name: 'pv-hero-sunset', room: 'hero', night: false, time: 0.5},
      {name: 'pv-hero-night', room: 'hero', night: true},
      {name: 'pv-top', view: 'hero', night: false, cut: CUT_HEIGHT},
      // право отгоре, като чертеж — по него се вижда подредбата на стаите
      {name: 'plan-top', view: 'top', night: false, cut: CUT_HEIGHT},
      // отблизо — там личат възглавниците, одеялата и дребните предмети
      // (точките са за демо апартамента; в друг план — от cameras.json)
      {name: 'close-sofa', eye: [6.35, 1.15, -6.55], at: [8.45, 0.55, -6.0], fov: 48, night: false},
      {name: 'close-bed', eye: [3.35, 1.35, -4.75], at: [1.0, 0.55, -5.95], fov: 50, night: false},
      {name: 'close-kitchen', eye: [9.2, 1.55, -2.45], at: [9.4, 0.85, -0.35], fov: 52, night: false},
      {name: 'close-dining', eye: [8.25, 1.45, -3.75], at: [10.0, 0.7, -5.3], fov: 50, night: false},
      {name: 'close-hall', eye: [5.9, 1.55, -2.9], at: [3.6, 0.9, -1.9], fov: 56, night: false},
      {name: 'close-bath', eye: [2.6, 1.55, -1.3], at: [0.4, 0.9, -2.8], fov: 56, night: false},
      {name: 'close-balcony', eye: [11.7, 1.5, -3.2], at: [11.7, 0.5, -6.8], fov: 56, night: false},
      // банята от първо лице: от вратата, към умивалника, към душа, нощем
      {name: 'bath-door', eye: [2.85, 1.6, -2.85], at: [0.3, 1.05, -2.6], fov: 62, night: false},
      {name: 'bath-vanity', eye: [1.95, 1.55, -2.0], at: [1.99, 1.15, -4.2], fov: 62, night: false},
      {name: 'bath-shower', eye: [2.55, 1.6, -3.45], at: [0.7, 1.0, -0.9], fov: 62, night: false},
      {name: 'bath-night', eye: [2.85, 1.6, -2.85], at: [0.3, 1.05, -2.6], fov: 62, night: true},
    ];
    // &only=pv-hero,close-sofa — само тези кадри
    const only = PARAMS.get('only')?.split(',');
    if(only) shots.splice(0, shots.length, ...shots.filter(s => only.includes(s.name)));
    renderer.setPixelRatio(1);
    const W = 1200, H = 800, used = {}, saved = [];
    await switchStyle(style);
    for(const shot of shots){
      document.body.dataset.qaStep = shot.name;
      live.night = shot.night;
      applyTime();
      if(shot.time !== undefined) setTimeParams(shot.time);
      if(shot.dusk) applyDusk();
      renderer.setSize(W, H, false);
      camera.aspect = W / H;
      setCut(shot.cut || 0);
      const fixed = given[shot.name];
      if(fixed){
        if(live.mode !== fixed.mode) setMode(fixed.mode);
        if(fixed.cut !== undefined) setCut(fixed.cut || 0);
        camera.position.fromArray(fixed.position);
        camera.quaternion.fromArray(fixed.quaternion);
        camera.userData.hfov = 0;
        camera.userData.shift = fixed.shift || 0;
        camera.fov = fixed.fov;
        if(live.mode === 'orbit'){ orbit.enabled = false; live.t = 1; }
      }else if(shot.eye){
        if(live.mode !== 'walk') setMode('walk');
        live.goToCamera({position: shot.eye, target: shot.at});
        camera.userData.hfov = 0;
        camera.fov = shot.fov;
      }else if(shot.room){
        const cam = live.findCamera(shot.room);
        if(!cam){ saved.push(shot.name + ':без-камера'); continue; }
        live.goToCamera(cam);
      }else{
        if(live.mode !== 'orbit') setMode('orbit');
        const [position, target] = viewFor(live.presets[shot.view]);
        camera.position.copy(position);
        orbit.target.copy(target);
        orbit.update();
        live.t = 1;
      }
      camera.updateProjectionMatrix();
      live.world.setInterior(live.mode === 'walk');
      renderer.shadowMap.needsUpdate = true;
      await nextFrames(2);
      settleProbes();
      await nextFrames(4);
      if(fixed){ camera.position.fromArray(fixed.position); camera.quaternion.fromArray(fixed.quaternion); }
      draw();
      used[shot.name] = {mode: live.mode, cut: live.cutPlane || 0, fov: camera.fov, shift: camera.userData.shift || 0,
                         position: camera.position.toArray().map(v => +v.toFixed(4)),
                         quaternion: camera.quaternion.toArray().map(v => +v.toFixed(6))};
      const blob = await (await fetch(renderer.domElement.toDataURL('image/webp', 0.9))).blob();
      const reply = await fetch(`/api/dev/render?set=${encodeURIComponent(set)}&name=${shot.name}`,
                                {method: 'POST', body: blob});
      saved.push(shot.name + ':' + reply.status);
      if(fixed && live.mode === 'orbit') orbit.enabled = true;
    }
    document.body.dataset.qa = JSON.stringify(used);
    document.title = 'Проверка: ' + saved.join(' ');
    document.body.dataset.capture = saved.join(' ');
  }

  function setMode(next){
    if(next === live.mode || !live.modelSphere) return;
    live.mode = next;
    const walking = live.mode === 'walk';
    quality.reset();                 // отвътре тежат пикселите, отгоре — броят мрежи

    document.querySelectorAll('#modes button')
            .forEach(b => b.setAttribute('aria-pressed', String(b.dataset.mode === live.mode)));
    el('viewsItem').classList.toggle('hidden', walking);
    el('walkLens').classList.toggle('hidden', !walking);
    camera.userData.zoom = walking ? live.walkLens : 1;      // и в разходката, и в кадрите на стаите на визуализацията
    el('editing').classList.toggle('hidden', walking);
    document.body.classList.toggle('walk-ready', walking);
    labelGroup.visible = !walking && el('t-labels').checked;
    live.world?.setInterior(walking, EMBED && !walking);
    if(walking) live.probesDirty = true;
    updateCeilingParts();

    orbit.enabled = !walking;
    live.t = 1;
    live.walkFly = null;
    live.exposureBias = 1;
    camera.userData.hfov = 0;
    camera.userData.shift = 0;
    camera.fov = walking ? WALK_FOV : ORBIT_FOV;
    camera.updateProjectionMatrix();
    setTimeParams(live.tod);              // светлината на прозорците и завесите — само отвътре
    refreshWindowShadows();
    // отвътре разрезът няма смисъл — таванът се вижда, стените са цели
    if(walking && live.cutPlane){ setCut(0); el('t-cut').checked = false; }

    if(walking){
      deselect();
      camera.position.copy(live.spawn);
      look.yaw = look.pitch = 0;
      applyLook();
      el('hint').innerHTML = tr('<kbd>W</kbd><kbd>A</kbd><kbd>S</kbd><kbd>D</kbd> движение · влачи с мишката · <kbd>Shift</kbd> бързо');
    }else{
      if(document.pointerLockElement === canvas) document.exitPointerLock();
      const [position, target] = viewFor(live.presets.hero);
      camera.position.copy(position);
      orbit.target.copy(target);
      orbit.update();
      el('hint').textContent = tr('Плъзни — въртене · колело — мащаб · десен бутон — преместване');
    }
  }

  el('modes').addEventListener('click', event => {
    const button = event.target.closest('button[data-mode]');
    if(button) setMode(button.dataset.mode);
  });

  return {setMode, TOUR, startTour, captureQa, captureScrub, captureTour, captureShots, countTourRooms, tour, tourStep, nextFrames};
}

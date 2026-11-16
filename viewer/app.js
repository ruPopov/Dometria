/* 3D огледът — главният модул на viewer.html (разделен от страницата 16.11.2026).
   Сцената, камерите, разходката, менютата и количката; отделните части са в съседните модули. */
import * as THREE from 'three';
import {OrbitControls} from 'three/addons/controls/OrbitControls.js';
import {GLTFLoader} from 'three/addons/loaders/GLTFLoader.js';
import {CSS2DRenderer, CSS2DObject} from 'three/addons/renderers/CSS2DRenderer.js';
import {RoomEnvironment} from 'three/addons/environments/RoomEnvironment.js';
import {makeFloorTexture, makeFloorTextureMeters, FLOORS} from './textures.js';
import {loadStyle, disposeGroup, restoreHome, movedCount, setDetail, makePiece, useBuild} from './furniture.js';
/* бисквитките и снимките на продуктите — общите на сайта (/assets); без тях
   (копие на огледа извън сайта) огледът пак работи: нищо не се пази, снимките — от магазина */
let prefs = {get: () => null, set: () => false, remove(){}}, allowed = () => false, photo = url => url || '';
try{ ({prefs, allowed} = await import('/assets/consent-store.js')); ({photo} = await import('/assets/photo.js')); }catch{ /* без сайта */ }
import {alternatives, around, carry, placeFor, restsOn} from './swap.js';
import {loadLibrary, dressWalls, dressSlats, LED_GLOW, floorMaps, floorThumbUrl, whenTexturesReady} from './materials.js';
import {Occlusion} from './ao.js';
import {World} from './world.js';
import {Probes} from './probes.js';
import {setupAiRender} from './ai-render.js';
import {QualityManager, PerfPanel, gpuName} from './quality.js';
import {setupCapture} from './capture.js';
import {setupReport} from './report.js';
import {setupHelp} from './help.js';

/* Езикът — `/assets/i18n.js` на сайта (английски по подразбиране). Пуснат
   без сървъра на сайта (python -m http.server) огледът е на български. */
const {t: tr, lang} = await import('/assets/i18n.js').catch(() => ({
  t: (s, v) => v ? String(s).replace(/\{([^{}\s]+)\}/g, (m, k) => (k in v ? String(v[k]) : m)) : String(s), lang: 'bg'}));

/* Отворен направо на телефон: огледът е за компютър — съобщението, и моделът
   изобщо не се зарежда (вграден в сайта или при заснемане — както винаги). */
{
  const q = new URLSearchParams(location.search);
  const desk = !q.has('embed') && !q.has('capture') ? await import('/assets/desktop.js').catch(() => null) : null;
  if(desk?.isPhone()){
    desk.desktopNotice({page: true});
    await new Promise(() => {});
  }
}

const STYLE_NAMES = {modern: tr('Модерен'), classic: tr('Класически'), nordic: tr('Скандинавски')};
const EYE_HEIGHT = 1.6, BODY_RADIUS = 0.32, WALK_SPEED = 2.6, RUN_SPEED = 5.0;
// обективът при разходката — като камерите на телефона: 1× или 0.5× (широкоъгълен,
// половин фокусно разстояние — вижда се повече от стаята); помни се в браузъра
const WALK_LENSES = [0.5, 1], LENS_KEY = 'dometria-walk-lens';
let walkLens = 1;
{ const saved = Number(prefs.get(LENS_KEY)); if(WALK_LENSES.includes(saved)) walkLens = saved; }
// Отвън — нормален обектив; отвътре — широк, както се снима интериор:
// с 42° стаята се вижда на парчета, с 60° — от ъгъла до ъгъла.
const ORBIT_FOV = 42, WALK_FOV = 60;
// Изгледът „като плана" е архитектурна снимка: обектив около 40 мм (34°
// вертикално) — без изкривяването на широкия ъгъл по краищата.
const HERO_FOV = 34;
const CUT_HEIGHT = 1.2;       // разрезът по подразбиране, м
const FLY_SECONDS = 0.9;

const stage = document.getElementById('stage');
const loadingEl = document.getElementById('loading');
const errorEl = document.getElementById('error');
const el = id => document.getElementById(id);

/* ?embed=1 — вграден в сайта; ?capture=1 — заснема кадри за сайта (само
   със `server.py --dev`). И двата крият интерфейса. */
const PARAMS = new URLSearchParams(location.search);
const EMBED = PARAMS.get('embed') === '1';
// ?capture=1 — кадрите на сайта; ?capture=qa&set=before|after — визуалната
// проверка от едни и същи камери (docs/visual-qa/); ?capture=scrub —
// поредицата кадри за началния екран (web/assets/renders/scrub/)
const CAPTURE = ['1', 'qa', 'scrub', 'tour'].includes(PARAMS.get('capture'));
const QA_CAPTURE = PARAMS.get('capture') === 'qa';
const SCRUB_CAPTURE = PARAMS.get('capture') === 'scrub';
// ?capture=tour — обиколката за началото, заснета веднъж (web/assets/renders/tour/)
const TOUR_CAPTURE = PARAMS.get('capture') === 'tour';
// &q=0.93 — качеството на WebP при заснемане (иначе е според вида кадър)
const CAPTURE_Q = Math.min(1, parseFloat(PARAMS.get('q')) || 0);
if(EMBED || CAPTURE) document.documentElement.classList.add('embed');
// През сайта (server.py) огледът е под /demo/ или /plans/ — връзка назад
if(/^\/(demo|plans)\//.test(location.pathname) && window.top === window) el('siteLink').hidden = false;   // в таблото (iframe) — без връзка навън

/* ---------- сцена ---------- */
const scene = new THREE.Scene();
scene.background = EMBED ? null : new THREE.Color(0xf1f0ec);

const camera = new THREE.PerspectiveCamera(ORBIT_FOV, 1, 0.05, 500);
/* Обектив с изместване (shift): архитектурната снимка е в хоризонтал —
   отвесните ръбове на стените остават отвесни — а кадърът е свален надолу,
   към пода и мебелите. Изместването е в матрицата на проекцията, затова
   важи еднакво за рисуването, засенчването, избора с мишката и етикетите. */
camera.userData.shift = 0;
{
  const update = camera.updateProjectionMatrix.bind(camera);
  camera.updateProjectionMatrix = () => {
    // хоризонталният обектив на снимката се пази при всяка пропорция на екрана
    const hfov = camera.userData.hfov;
    if(hfov) camera.fov = Math.min(80, THREE.MathUtils.radToDeg(
      2 * Math.atan(Math.tan(THREE.MathUtils.degToRad(hfov) / 2) / camera.aspect)));
    // обективът 0.5× (разходката): половин фокусно разстояние — двойно по-широк тангенс на
    // зрителния ъгъл; camera.fov остава 1× обективът, мени се само проекцията
    const zoom = camera.userData.zoom || 1, base = camera.fov;
    if(zoom !== 1) camera.fov = Math.min(150, THREE.MathUtils.radToDeg(
      2 * Math.atan(Math.tan(THREE.MathUtils.degToRad(base) / 2) / zoom)));
    update();
    camera.fov = base;
    if(camera.userData.shift || camera.userData.shiftX){
      if(camera.userData.shift) camera.projectionMatrix.elements[9] = camera.userData.shift;
      // отляво на сайта стои текст — апартаментът се центрира в останалото
      // положителното изместване мести апартамента надясно (знакът в матрицата е обратен)
      if(camera.userData.shiftX) camera.projectionMatrix.elements[8] = -camera.userData.shiftX;
      camera.projectionMatrixInverse.copy(camera.projectionMatrix).invert();
    }
  };
}
const renderer = new THREE.WebGLRenderer({antialias:true, alpha: EMBED || CAPTURE,
                                          preserveDrawingBuffer: CAPTURE});
/* Качеството по устройство (viewer/quality.js): профилът решава светлините
   и сенките, а плътността на пикселите се движи по истинските кадри.
   Заснемането винаги е в най-високия профил и с плътност 1. */
const quality = new QualityManager({
  renderer, gpu: gpuName(renderer.getContext()), devicePixelRatio: window.devicePixelRatio || 1,
  forced: CAPTURE ? 'high' : PARAMS.get('quality'),
  viewport: () => [stage.clientWidth || innerWidth, stage.clientHeight || innerHeight],
  onRatio: () => resize(),
  onProfile: (profile, reason) => applyProfile(profile, reason),
  onExhausted: ms => {
    // и в най-пестеливия профил, и с най-ниската плътност е бавно —
    // остава по-простото довършване: без MSAA; без сиянието около лампите
    // само ако е под 20 кадъра в секунда (то е част от вечерната картина)
    if((occlusion.quality || 0) >= (ms > 50 ? 2 : 1)) return false;
    const level = occlusion.setQuality((occlusion.quality || 0) + 1);
    console.info(`Огледът: по-просто довършване (${level})`);
    return true;
  },
});
quality.paused = CAPTURE;
renderer.setPixelRatio(quality.ratio);
renderer.outputColorSpace = THREE.SRGBColorSpace;
/* Тоналната крива — Khronos PBR Neutral: пази цвета на продукта такъв,
   какъвто е в магазина (ACES и AgX го избледняват и изместват), а меко
   сгъва само светлините над бялото. Сравнени на един и същ кадър —
   docs/visual-qa/viewer/README.md. */
renderer.toneMapping = THREE.NeutralToneMapping;
renderer.toneMappingExposure = 1.0;
renderer.shadowMap.enabled = true;
renderer.shadowMap.type = THREE.PCFShadowMap;   // PCFSoft е махнат в r186
stage.appendChild(renderer.domElement);
const canvas = renderer.domElement;

// засенчване в ъглите и при допир (viewer/ao.js); ?ao=0 го изключва
const occlusion = new Occlusion(renderer);
occlusion.enabled = PARAMS.get('ao') !== '0';
// докато шейдърите се превеждат успоредно, кадърът чака (виж precompile)
let compiling = 0;
const draw = () => { if(!compiling || CAPTURE) occlusion.render(scene, camera); };

/* Околна среда за материалите.

   Материалите на моделите са PBR: имат грапавост и метал и
   отразяват околното. Без environment map металните и лъскавите части
   нямат какво да отразят и излизат почти черни, независимо колко лампи
   има в сцената. RoomEnvironment е вградена в three.js неутрална стая —
   не изисква външен файл и viewer-ът остава офлайн. */
const pmrem = new THREE.PMREMGenerator(renderer);
scene.environment = pmrem.fromScene(new RoomEnvironment(), 0.04).texture;
scene.environmentIntensity = 0.45;

const labelRenderer = new CSS2DRenderer({element: el('labels')});

const orbit = new OrbitControls(camera, canvas);
orbit.enableDamping = true;
orbit.dampingFactor = 0.08;
orbit.maxPolarAngle = Math.PI / 2 - 0.02;

/* Ден: околна светлина, ниско слънце и светлината на небето през всеки
   прозорец (`lightTheWindows`). Околната е слаба нарочно — иначе всяка
   стена е еднакво светла и стаята изглежда рисувана. */
const DAY = {hemi: 0.3, fill: 0.22, env: 0.35, sun: 2.6};
const hemi = new THREE.HemisphereLight(0xffffff, 0xb4afa7, DAY.hemi);
scene.add(hemi);

// Слънцето е ниско (около 32°) и идва от изток-югоизток: влиза през
// източните прозорци и балконската врата и оставя петна по пода.
const key = new THREE.DirectionalLight(0xfff1dc, DAY.sun);
key.position.set(7, 12, 6);
key.castShadow = true;
key.shadow.mapSize.set(quality.profile.sunShadow, quality.profile.sunShadow);
key.shadow.bias = -0.0008;
key.shadow.normalBias = 0.02;
const shadowBox = key.shadow.camera;
shadowBox.left = shadowBox.bottom = -12;
shadowBox.right = shadowBox.top = 12;
shadowBox.near = 0.5;
shadowBox.far = 40;
scene.add(key);

const fill = new THREE.DirectionalLight(0xe4edff, DAY.fill);
fill.position.set(-7, 5, -6);
scene.add(fill);

/* Светлината на небето през прозорците.

   Небето свети през всеки прозорец, не само през огрените от слънцето.
   Тук тази светлина е широк прожектор отвън на всеки отвор, с мек ръб и
   сянка: стените около отвора я спират и тя влиза само през него — стаята
   е светла до прозореца и притъмнява навътре, както на снимка. Силата е
   по площта на отвора. Сенките ѝ се смятат при промяна, не всеки кадър. */
const windowLights = new THREE.Group();
scene.add(windowLights);
const SKY_PER_M2 = 18;          // сила на прожектора за квадратен метър отвор

/* Всеки прозорец е прожектор със сянка — шест прожектора със сенки са най-
   скъпото в кадъра. Затова в сцената стоят толкова, колкото позволява
   профилът (`windows`), поставени на прозорците, които гледащият вижда, по
   близост. Броят е постоянен (шейдърите не се превеждат наново), сменя се
   само кой прозорец обслужват. Сянката е 1024² с радиус 3: същата мекота
   като 2048² с радиус 6 (радиусът е в пиксели на картата), но четири пъти
   по-малко четене — на вградена видеокарта това е разликата между 4 и 40
   кадъра в секунда (docs/perf/). */
let windowSlots = [];
const windowAnchor = new THREE.Vector3(), windowLast = new THREE.Vector3(1e9, 0, 0);
const windowRay = new THREE.Raycaster();
function lightTheWindows(){
  windowLights.children.forEach(l => l.shadow?.map?.dispose());
  windowLights.clear();
  const profile = quality.profile;
  windowSlots = (meta.windows || []).map(w => {
    const inward = new THREE.Vector3(...w.inward);
    const centre = new THREE.Vector3(...w.center);
    const reach = Math.max(w.width, w.height) / 2 + 0.6;
    return {
      centre,
      room: roomAt(centre.clone().addScaledVector(inward, 0.6)),
      angle: Math.min(1.15, Math.atan(reach / 2.2) + 0.25),
      intensity: SKY_PER_M2 * w.width * w.height,
      position: centre.clone().addScaledVector(inward, -2.2).add(new THREE.Vector3(0, 0.9, 0)),
      target: centre.clone().addScaledVector(inward, 2.5).setY(0.2),
    };
  });
  const count = Math.min(windowSlots.length, profile.windows);
  for(let i = 0; i < count; i++) windowLights.add(...windowLight());
  windowLast.set(1e9, 0, 0);
  assignWindows(true);
  windowLights.visible = windowLightOn();
}
function windowLight(){
  const profile = quality.profile;
  const light = new THREE.SpotLight(0xeef3ff, 0, 0, 1, 0.95, 2);
  light.castShadow = true;
  // небето е голям източник: сянката му е мека, не на стъпала
  light.shadow.mapSize.set(profile.windowShadow, profile.windowShadow);
  light.shadow.radius = profile.windowRadius;
  light.shadow.bias = -0.0006;
  light.shadow.normalBias = 0.02;
  light.shadow.camera.near = 0.5;
  light.shadow.camera.far = 14;
  light.shadow.autoUpdate = false;
  light.userData.slot = -1;
  return [light, light.target];
}
function aimWindow(light, index){
  const slot = windowSlots[index];
  light.userData.slot = index;
  light.position.copy(slot.position);
  light.target.position.copy(slot.target);
  light.target.updateMatrixWorld();
  light.angle = slot.angle;
  light.userData.full = slot.intensity;
  light.intensity = slot.intensity * skyLevel;
  light.shadow.needsUpdate = true;
}
/* Отразената светлина (viewer/probes.js) се пече веднъж за всички стаи — с
   всички прозорци, не само с тези в кадъра: иначе стаите, чиито прозорци
   не са в набора, остават по-тъмни (сравнено на кадър). Допълнителните
   светлини живеят само докато трае печенето. */
function allWindows(on){
  if(on){
    const used = new Set(windowLights.children.map(l => l.userData.slot));
    windowSlots.forEach((slot, index) => {
      if(used.has(index)) return;
      const [light, target] = windowLight();
      light.userData.extra = true;
      aimWindow(light, index);
      light.color.copy(windowLights.children.find(l => l.isSpotLight)?.color || light.color);
      windowLights.add(light, target);
    });
  }else{
    windowLights.children.filter(l => l.userData.extra).forEach(l => {
      l.shadow.map?.dispose();
      windowLights.remove(l, l.target);
    });
  }
}
/* Кои прозорци светят: първо тези на стаята на гледащия, после видимите от
   него (без стена между тях), после по близост. */
function assignWindows(force = false){
  const lights = windowLights.children.filter(l => l.isSpotLight);
  if(!lights.length) return;
  windowAnchor.copy(mode === 'walk' ? camera.position : orbit.target);
  if(!force && windowAnchor.distanceToSquared(windowLast) < 0.25) return;
  windowLast.copy(windowAnchor);
  let order = windowSlots.map((slot, index) => ({index, d: slot.centre.distanceToSquared(windowAnchor)}));
  if(lights.length < windowSlots.length){
    const here = mode === 'walk' ? roomUnderCamera() : null;
    order.forEach(o => {
      const slot = windowSlots[o.index];
      if(here && slot.room === here) return;
      o.d += 1e3;
      if(!parts.walls) return;
      const to = slot.centre.clone().sub(windowAnchor);
      const length = to.length();
      windowRay.set(windowAnchor, to.normalize());
      windowRay.far = Math.max(0, length - 0.6);        // до стената, не до стъклото в дебелината ѝ
      if(windowRay.intersectObject(parts.walls, false).length) o.d += 1e4;
    });
  }
  order.sort((a, b) => a.d - b.d);
  const wanted = order.slice(0, lights.length).map(o => o.index);
  // който вече обслужва нужен прозорец, остава на него — сянката не се смята наново
  const free = wanted.filter(index => !lights.some(l => l.userData.slot === index));
  let changed = false;
  lights.forEach(light => {
    if(wanted.includes(light.userData.slot)) return;
    aimWindow(light, free.shift());
    changed = true;
  });
  if(changed) renderer.shadowMap.needsUpdate = true;
}
// Отвътре светлината на небето прави стаята; отгоре, през срязаните
// стени, същите лъчи падат по пода като прожектори — там стига слънцето.
const windowLightOn = () => typeof mode !== 'undefined' && mode === 'walk' && tod < 0.9;
function refreshWindowShadows(){
  windowLights.children.forEach(l => { if(l.shadow) l.shadow.needsUpdate = true; });
}

/* Нощ: слънцето угасва и светят лампите — с истинския си поток.

   Всяко тяло получава източник на мястото си, със силата, която дава
   крушката му: lm/4π кандели за полилей и лампион, lm/π в оста за
   луната, която свети надолу. Така стая, която сметката намира тъмна,
   изглежда тъмна и тук. Една обща скала превежда луксовете в яркостта,
   на която огледът показва деня.

   Светлината не минава през стени само ако има сянка. Сенките от
   точкови източници струват скъпо, затова се смятат веднъж, при
   смяна — сцената нощем не мърда сама. Броят им е колкото позволява
   видеокартата; най-силните тела ги получават първи. */
const lampGroup = new THREE.Group();
scene.add(lampGroup);
const NIGHT_SCALE = 0.011;      // лукс → яркостта, с която огледът показва деня
const WARM = {2700: 0xffc98f, 3000: 0xffd6a5, 4000: 0xfff1de};
const warmth = k => WARM[k] || (k && k >= 3500 ? WARM[4000] : WARM[3000]);
let night = false, ceilingId = 'cove';
// Здрач (?time=dusk): лампите светят, но стените и мебелите не потъват в
// тъмно — както са кадрите за сайта; така живият модел на началната
// страница застава точно на мястото на кадъра си.
let dusk = false;
function applyDusk(){
  hemi.color.set(0xffe2c4);
  hemi.groundColor.set(0x5a4c40);
  hemi.intensity = 0.24;
  fill.color.set(0x8aa0c8);
  fill.intensity = 0.16;
  scene.environmentIntensity = 0.12;
}

function lampSpec(entry){
  const sources = meta.styles?.[currentStyle]?.lighting?.[ceilingId] || [];
  // лентата под горния шкаф е в доклада със свое име
  const name = entry.category === 'kitchen_upper' ? 'LED лента под ' + entry.name : entry.name;
  for(const room of sources){
    const hit = (room.sources || []).find(s => name && s.name === name);
    if(hit) return hit;
  }
  return null;
}

function placeLamp(light, piece){
  const box = new THREE.Box3().setFromObject(piece);
  const c = box.getCenter(new THREE.Vector3());
  const h = box.max.y - box.min.y;
  const kind = piece.userData.entry.category;
  if(kind === 'downlight'){
    light.position.set(c.x, box.min.y - 0.01, c.z);
    light.target.position.set(c.x, 0, c.z);
  }else if(kind === 'kitchen_upper'){
    // профилът е отдолу, до предния ръб; свети право надолу към плота
    const forward = new THREE.Vector3(0, 0, -1).applyQuaternion(piece.quaternion);
    const depth = (piece.userData.entry.size_mm?.[1] || 320) / 1000;
    light.position.copy(c).addScaledVector(forward, depth / 2 - 0.04);
    light.position.y = box.min.y - 0.005;
    light.target.position.set(light.position.x, 0, light.position.z);
    if(light.userData.strip){
      light.userData.strip.position.copy(light.position);
      light.userData.strip.position.y += 0.003;
      light.userData.strip.rotation.y = piece.rotation.y;
    }
  }else if(kind === 'track_spot'){
    // от лещата напред и надолу към стената, както е наведено тялото (40°)
    const forward = new THREE.Vector3(0, 0, -1).applyQuaternion(piece.quaternion);
    light.position.set(c.x, box.min.y + 0.02, c.z).addScaledVector(forward, 0.04);
    light.target.position.copy(light.position).addScaledVector(forward, 0.9);
    light.target.position.y -= 0.9 / Math.tan(Math.PI * 40 / 180);
  }else if(kind === 'ceiling_lamp'){
    // в абажура, не по кабела: висящата лампа е висока колкото кабела си
    light.position.set(c.x, box.min.y + Math.min(h * 0.3, 0.12), c.z);
  }else if(kind === 'floor_lamp' || kind === 'table_lamp'){
    light.position.set(c.x, box.max.y - h * 0.15, c.z);
  }else if(kind === 'mirror'){
    // LED огледалото осветява лицето пред него — 30 см напред
    const forward = new THREE.Vector3(0, 0, -1).applyQuaternion(piece.quaternion);
    light.position.copy(c).addScaledVector(forward, 0.3);
  }else{
    // аплик: пред стената, за да не свети отвътре
    const forward = new THREE.Vector3(0, 0, -1).applyQuaternion(piece.quaternion);
    light.position.copy(c).addScaledVector(forward, 0.12);
  }
}

function lightTheLamps(){
  lampGroup.children.forEach(l => l.shadow?.map?.dispose());
  lampGroup.clear();
  const lights = [];
  furnitureGroup.children.forEach(piece => {
    const entry = piece.userData.entry;
    // огледалото с LED е продукт със свой източник — светлина пред лицето
    const ledMirror = entry?.category === 'mirror' && /LED/i.test(entry.name || '');
    if(!entry || !(ledMirror || ['ceiling_lamp','floor_lamp','sconce','downlight','kitchen_upper','table_lamp','track_spot'].includes(entry.category))) return;
    const spec = lampSpec(entry);
    if(entry.category === 'kitchen_upper' && !spec) return;
    // настолната лампа от декора: 450 lm, топла — в сметката за осветеността не влиза
    const lumens = spec?.lumens || (entry.category === 'table_lamp' ? 450 : ledMirror ? 350 : 800);
    const colour = warmth(spec?.kelvin || (entry.category === 'table_lamp' ? 2700 : ledMirror ? 4000 : undefined));
    let light;
    if(entry.category === 'kitchen_upper'){
      // тясна ивица светлина: широк сноп надолу и видимата лента
      light = new THREE.SpotLight(colour, lumens / Math.PI * NIGHT_SCALE, 0, Math.PI / 2.3, 1.0, 2);
      lampGroup.add(light.target);
      const width = (entry.size_mm?.[0] || 600) / 1000;
      const strip = new THREE.Mesh(new THREE.BoxGeometry(width - 0.02, 0.004, 0.012),
                                   new THREE.MeshBasicMaterial({color: 0xffe2b8, toneMapped: false}));
      light.userData.strip = strip;
      lampGroup.add(strip);
    }else if(entry.category === 'downlight'){
      light = new THREE.SpotLight(colour, lumens / Math.PI * NIGHT_SCALE, 0, Math.PI / 2.6, 0.9, 2);
      lampGroup.add(light.target);
    }else if(entry.category === 'track_spot'){
      // тесен сноп към стената — по ламелите остават светли петна, както вечер
      light = new THREE.SpotLight(colour, lumens / Math.PI * NIGHT_SCALE * 1.4, 0, Math.PI / 8, 0.55, 2);
      lampGroup.add(light.target);
    }else{
      light = new THREE.PointLight(colour, lumens / (4 * Math.PI) * NIGHT_SCALE, 0, 2);
    }
    light.userData.piece = piece;
    light.userData.lumens = lumens;
    // в стая без прозорец лампата свети и денем — никой не се къпе на тъмно
    light.userData.dark = (meta.rooms || []).some(r => r.name === entry.room && r.daylight === false);
    light.userData.full = light.intensity;
    placeLamp(light, piece);
    lights.push(light);
  });

  // скритата лента: по един източник в средата на всяка стая с ниша,
  // под тавана — стига до пода само отразена, както в сметката
  const ceiling = (meta.ceilings || []).find(c => c.id === ceilingId);
  (ceiling?.rooms || []).forEach(roomId => {
    const room = meta.rooms.find(r => r.id === roomId);
    const report = (meta.styles?.[currentStyle]?.lighting?.[ceilingId] || [])
                   .find(r => r.room_id === roomId);
    // лентата в нишата или в острова — един източник; LED линиите — много
    // малки, сборът им
    const lumens = (report?.sources || []).filter(s => /LED лента/.test(s.name))
                                          .reduce((sum, s) => sum + s.lumens, 0);
    if(!room || !lumens) return;
    const glow = new THREE.PointLight(0xffc68a, lumens / (4 * Math.PI) * NIGHT_SCALE * 0.6, 0, 2);
    glow.position.set(room.label[0], meta.ceiling_m - 0.25, room.label[2]);
    glow.userData.lumens = lumens * 0.6;
    glow.userData.roomId = roomId;
    glow.userData.full = glow.intensity;
    lights.push(glow);
  });

  /* Всяка светлина в сцената се смята за всяка точка на екрана — с 30 лампи
     кадърът тежеше 30 пъти. Затова в сцената стои постоянен набор: по
     POOL светлини от всеки вид, поставени на най-близките запалени лампи
     (`assignLamps`), а останалите са скрити. Броят не се мени — шейдърите
     не се компилират наново при разходка, а далечните лампи (в другите
     стаи) и без това не се виждат през стените. */
  lights.forEach(light => {
    const mirror = light.userData.piece?.userData.entry?.category === 'mirror';
    light.userData.canShadow = !light.userData.strip && !mirror
                               && !isDecor(light.userData.piece || {userData: {}});
    light.shadow.mapSize.set(light.isSpotLight ? 512 : 256, light.isSpotLight ? 512 : 256);
    light.shadow.bias = -0.002;
    light.shadow.normalBias = 0.03;
    light.shadow.camera.near = 0.05;
    light.castShadow = false;
    light.visible = false;
    lampGroup.add(light);
  });
  /* Денем светят само лампите в стаите без прозорец. Наборът при разходка е
     колкото са те в най-осветената такава стая — всяка празна светлина в
     набора струва на пиксел колкото запалена, а в дневната банята и без
     това не се вижда. В общия изглед (виждат се всички стаи) — всичките. */
  const darkBy = {};
  lights.forEach(l => {
    if(!l.userData.dark) return;
    const kind = l.isSpotLight ? 'spot' : 'point', room = l.userData.piece?.userData.entry?.room || '';
    (darkBy[kind] ??= {})[room] = (darkBy[kind][room] || 0) + 1;
  });
  for(const kind of Object.keys(NIGHT_POOL)){
    const rooms = Object.values(darkBy[kind] || {});
    DAY_ALL[kind] = Math.min(NIGHT_POOL[kind], rooms.reduce((a, b) => a + b, 0));
    DAY_WALK[kind] = Math.min(NIGHT_POOL[kind], Math.max(0, ...rooms));
  }
  // празните места в набора: светлини без сила, за да е броят постоянен
  for(const [kind, count] of Object.entries(NIGHT_POOL)){
    const have = lights.filter(l => kind === 'spot' ? l.isSpotLight : l.isPointLight).length;
    for(let i = have; i < count; i++){
      const blank = kind === 'spot' ? new THREE.SpotLight(0xffffff, 0) : new THREE.PointLight(0xffffff, 0);
      blank.userData = {blank: true, full: 0, lumens: 0};
      blank.visible = false;
      blank.position.set(0, -50, 0);
      lampGroup.add(blank);
      if(blank.target) lampGroup.add(blank.target);
    }
  }
  lampShadowsOff = false;
  setTimeParams(tod);
  assignLamps(true);
  renderer.shadowMap.needsUpdate = true;
}

const NIGHT_POOL = {spot: 10, point: 4};    // колко лампи светят наведнъж, по вид
const DAY_ALL = {...NIGHT_POOL}, DAY_WALK = {...NIGHT_POOL};   // денем — виж lightTheLamps
const POOL = {...NIGHT_POOL};
// и колко от тях хвърлят сянка — по профила (viewer/quality.js)
const POOL_SHADOWS = {...quality.profile.lampShadows};
const lampRay = new THREE.Raycaster(), lampTo = new THREE.Vector3();
/* Наборът според часа и изгледа. Смяната е заедно със смяната на режима или
   на часа — тогава шейдърите и без това се сменят (прозорците светят само
   при разходка). */
let bakingLight = false;     // докато се пече отразената светлина — всички лампи
function lampPool(){
  const want = tod > 0.02 || !lampGroup.children.some(l => l.userData.dark) ? NIGHT_POOL
             : mode === 'walk' && !bakingLight ? DAY_WALK : DAY_ALL;
  if(want.spot === POOL.spot && want.point === POOL.point) return false;
  Object.assign(POOL, want);
  return true;
}
const lampAnchor = new THREE.Vector3(), lampLast = new THREE.Vector3(1e9, 0, 0);
let lampClock = 0;
/* Кои лампи светят в момента: запалените пред изгасените, после по-близките
   до гледащия (при разходка — камерата, отгоре — средата на погледа). */
function assignLamps(force = false){
  if(lampPool()) force = true;
  lampAnchor.copy(mode === 'walk' ? camera.position : orbit.target);
  if(!force && lampAnchor.distanceToSquared(lampLast) < 0.09) return;
  lampLast.copy(lampAnchor);
  let changed = false;
  for(const [kind, count] of Object.entries(POOL)){
    const all = lampGroup.children.filter(l => l.isLight && (kind === 'spot' ? l.isSpotLight : l.isPointLight));
    const lit = all.filter(l => !l.userData.blank && l.intensity > 1e-4);
    // запалените са повече от набора: първо тези в стаята на гледащия, после
    // видимите от него (лъч на височината на очите до мястото под лампата —
    // до самата лампа го спира окаченият таван), накрая останалите
    const away = new Map();
    if(lit.length > count && mode === 'walk'){
      const roomId = roomUnderCamera();
      const here = (meta.rooms || []).find(r => r.id === roomId)?.name;
      lit.forEach(l => {
        if(roomId && l.userData.roomId === roomId) return;
        if(here && l.userData.piece?.userData.entry?.room === here) return;
        let penalty = 1e3;
        if(parts.walls){
          lampTo.copy(l.position).setY(lampAnchor.y).sub(lampAnchor);
          const length = lampTo.length();
          lampRay.set(lampAnchor, lampTo.normalize());
          lampRay.far = Math.max(0, length - 0.2);
          if(lampRay.intersectObject(parts.walls, false).length) penalty = 1e4;
        }
        away.set(l, penalty);
      });
    }
    const rank = l => l.userData.blank ? 1e9
      : (l.intensity > 1e-4 ? 0 : 1e6) + (away.get(l) || 0) + l.position.distanceToSquared(lampAnchor);
    all.sort((a, b) => rank(a) - rank(b));
    let shadows = 0;
    all.forEach((light, index) => {
      const on = index < count;
      // сянка — за най-близките запалени, колкото позволява наборът
      const shadow = on && !light.userData.blank && light.userData.canShadow && light.intensity > 1e-4
                     && shadows < POOL_SHADOWS[kind];
      if(shadow) shadows++;
      if(light.visible !== on || light.userData.shadow !== shadow) changed = true;
      light.visible = on;
      light.userData.shadow = shadow;
    });
    // броят на сенките е постоянен: липсващите — на празните места
    all.filter(l => l.visible && !l.userData.shadow && shadows < POOL_SHADOWS[kind])
       .forEach(l => { if(shadows < POOL_SHADOWS[kind]){ l.userData.shadow = true; shadows++; } });
    all.forEach(l => { l.castShadow = !lampShadowsOff && !!l.userData.shadow; });
  }
  if(changed) renderer.shadowMap.needsUpdate = true;
}

/* Шейдърите на сцената — преди да се покаже, не при първото завъртане:
   иначе при разходка всеки нов поглед замръзваше за миг. Превеждат се за
   целта, в която сцената наистина се рисува (със SSAO — текстура без тон),
   иначе се правеха други варианти, а истинските — пак, синхронно, насред
   зареждането. Докато се превеждат, кадрите чакат: рисуване с неготов
   шейдър спира браузъра, докато го доведе. */
function precompile(){
  if(!renderer.compileAsync) return Promise.resolve();
  const previous = renderer.getRenderTarget();
  renderer.setRenderTarget(occlusion.enabled ? occlusion.sceneTarget : null);
  compiling++;
  const done = renderer.compileAsync(scene, camera).catch(() => null).finally(() => { compiling--; });
  renderer.setRenderTarget(previous);
  return done;
}
const nextFrame = () => new Promise(resolve => requestAnimationFrame(() => resolve()));

/* ---------- огледалата отразяват стаята ----------
   Без това огледалото отразява само неутралната околна среда — сив
   правоъгълник на стената. Тук всяко огледало получава свой кубичен
   кадър на стаята, заснет от мястото му. Прави се само при промяна (нов
   стил, ден/нощ, преместена мебел), не всеки кадър. */
const mirrorProbes = [];
let reflectRun = 0;
/* Снимат се, след като сцената е показана и шейдърите са готови — по едно
   огледало или стая на кадър, не всички наведнъж (всяко е 6 кадъра на
   сцената). Ново поискване прекъсва старото. При заснемане — веднага. */
async function reflectMirrors(){
  const run = ++reflectRun;
  if(CAPTURE){ reflectionJobs().forEach(job => job()); return; }
  await precompile();
  await nextFrame();
  if(run !== reflectRun) return;
  for(const job of reflectionJobs()){
    if(run !== reflectRun) return;
    job();
    await nextFrame();
  }
  precompile();          // огледалата и подът с новото отражение — само те, ако са нови
}

function snapCube(position, hide = null){
  const target = new THREE.WebGLCubeRenderTarget(256, {type: THREE.HalfFloatType});
  const probe = new THREE.CubeCamera(0.05, 30, target);
  probe.position.copy(position);
  const autoUpdate = renderer.shadowMap.autoUpdate;
  renderer.shadowMap.autoUpdate = false;
  if(hide) hide.visible = false;
  probe.update(renderer, scene);
  if(hide) hide.visible = true;
  renderer.shadowMap.autoUpdate = autoUpdate;
  mirrorProbes.push({target});
  return target;
}

function reflectionJobs(){
  const old = mirrorProbes.splice(0);
  const jobs = [];
  const glassOf = piece => {
    const found = [];
    piece.traverse(node => {
      if(!node.isMesh) return;
      (Array.isArray(node.material) ? node.material : [node.material])
        .forEach(m => { if(m?.userData?.archi === 'огледало') found.push(m); });
    });
    return found;
  };
  furnitureGroup.children.forEach(piece => {
    const glass = glassOf(piece);
    if(!glass.length || !piece.visible) return;
    jobs.push(() => {
      if(!piece.parent || !piece.visible) return;
      const box = new THREE.Box3().setFromObject(piece);
      const forward = new THREE.Vector3(0, 0, -1).applyQuaternion(piece.quaternion);
      const target = snapCube(box.getCenter(new THREE.Vector3()).addScaledVector(forward, 0.08), piece);
      glass.forEach(m => { m.envMap = target.texture; m.envMapIntensity = 1.0; m.needsUpdate = true; });
    });
  });
  jobs.push(...surfaceJobs());
  jobs.push(() => old.forEach(probe => probe.target.dispose()));
  return jobs;
}

/* Полираният гранитогрес лъщи, защото в него се вижда стаята: всяка стая
   получава кубичен кадър от средата си (на 1,25 м), който подът и плочките ѝ
   отразяват — силно при гланц, меко при сатен, едва при дърво. Без него
   гланцът отразява неутралната околна среда и изглежда като сив пластмас. */
const REFLECT = {gloss: 1.0, satin: 0.75};      // матът и дървото остават с общата околна светлина
function surfaceJobs(){
  const rooms = new Map();
  (parts.roomFloors || []).forEach(({node, room}) => { if(!rooms.has(room)) rooms.set(room, []); rooms.get(room).push(node.material); });
  (parts.bathTiles || []).forEach(({node, room}) => { if(!rooms.has(room)) rooms.set(room, []); rooms.get(room).push(node.material); });
  (parts.backsplash || []).forEach(({node, room}) => { if(!rooms.has(room)) rooms.set(room, []); rooms.get(room).push(node.material); });
  const jobs = [];
  rooms.forEach((all, roomId) => {
    // собствено отражение само за лъскавите: иначе губят общата околна
    // светлина и потъмняват (матовите плочки в банята)
    all.filter(m => !REFLECT[m.userData.finish] && m.envMap).forEach(m => { m.envMap = null; m.needsUpdate = true; });
    const materials = all.filter(m => REFLECT[m.userData.finish]);
    if(!materials.length) return;
    const room = (meta.rooms || []).find(r => r.id === roomId || r.room_id === roomId);
    if(!room?.label) return;
    jobs.push(() => {
      const target = snapCube(new THREE.Vector3(room.label[0], 1.25, room.label[2]));
      target.texture.needsPMREMUpdate = true;
      materials.forEach(m => {
        m.envMap = target.texture;
        m.envMapIntensity = REFLECT[m.userData.finish];
        m.needsUpdate = true;
      });
    });
  });
  return jobs;
}

/* лампите вървят след преместената мебел */
function followLamps(){
  lampGroup.children.forEach(light => {
    if(light.userData.piece) placeLamp(light, light.userData.piece);
  });
  assignLamps(true);
  refreshWindowShadows();
  renderer.shadowMap.needsUpdate = true;
  reflectMirrors();
}

const glowing = [];   // материалите, които нощем светят, с дневния им вид
/* Завесата е тънък плат пред прозореца: денем небето я осветява отзад и
   тя свети в цвета си, по-силно от стената до нея. */
const sheers = [];
function collectGlowing(){
  glowing.length = 0;
  sheers.length = 0;
  furnitureGroup.children.forEach(piece => {
    if(piece.userData.entry?.category !== 'curtain') return;
    piece.traverse(node => {
      if(!node.isMesh || node.userData.contactShadow || Array.isArray(node.material)) return;
      if(!/плат|кадифе/.test(node.material?.userData?.archi || '')) return;
      node.material = node.material.clone();
      sheers.push(node.material);
    });
  });
  const add = node => {
    if(!node.isMesh) return;
    const materials = Array.isArray(node.material) ? node.material : [node.material];
    materials.forEach((m, i) => {
      if(!m?.name?.startsWith('свети')) return;
      const own = m.clone();
      if(Array.isArray(node.material)) node.material[i] = own; else node.material = own;
      glowing.push({material: own, emissive: own.emissive.clone(), intensity: own.emissiveIntensity});
    });
  };
  furnitureGroup.children.forEach(piece => {
    // лампата не пази сянка от собствената си светлина — крушката е вътре в абажура
    if(['ceiling_lamp','floor_lamp','sconce','downlight','table_lamp','track','track_spot'].includes(piece.userData.entry?.category)){
      piece.traverse(node => { if(node.isMesh) node.castShadow = false; });
    }
    piece.traverse(add);
  });
  [parts.strip, parts.islandStrip, parts.ledLines].forEach(part => part?.traverse(add));
}

/* ---------- време на деня ----------
   Една величина от 0 (ден) през 0,5 (залез) до 1 (нощ). По нея се сменят
   слънцето (по-ниско и оранжево на залез, угасва нощем), светлината на
   небето през прозорците, небето и града отвън, лампите (палят се по
   здрач), експозицията и корекцията на кадъра. Смяната ден ↔ нощ минава
   през залеза за около две секунди, не на един кадър. */
let tod = 0;
let timeAnim = null;
// навън (балконът) фотографът затваря бленда: там е два пъти по-светло
let exposureBias = 1;
let lampShadowsOff = false;
let skyLevel = 1;
const TIME_SECONDS = 2.2;
const TOD = [
  // денят като архитектурна снимка: по-малко равна светлина, по-силно и топло
  // слънце (петна по пода), отразената светлина по стаи пълни сенките
  {at: 0, hemi: 0.2, hemiSky: 0xffffff, hemiGround: 0xb4a796, fill: 0.12, fillColor: 0xe4edff,
   env: 0.28, sun: 3.3, sunColor: 0xffe7c9, sunLift: 6.8, sky: 1, skyColor: 0xeef3ff, lamps: 0,
   exposure: 1.12,
   grade: {glow: 0.32, threshold: 1.0, contrast: 1.12, saturation: 1.06, balance: [1.02, 1.0, 0.97], vignette: 0.18}},
  {at: 0.5, hemi: 0.16, hemiSky: 0xffd2a8, hemiGround: 0x5a4c40, fill: 0.08, fillColor: 0x8aa0c8,
   env: 0.2, sun: 2.2, sunColor: 0xff9a50, sunLift: 1.4, sky: 0.5, skyColor: 0xffc890, lamps: 0.5,
   exposure: 1.15,
   grade: {glow: 0.55, threshold: 0.95, contrast: 1.08, saturation: 1.06, balance: [1.03, 1.0, 0.94], vignette: 0.22}},
  {at: 1, hemi: 0.05, hemiSky: 0x8fa3c8, hemiGround: 0x2a2622, fill: 0.05, fillColor: 0x6f86b8,
   env: 0.06, sun: 0, sunColor: 0xff9a50, sunLift: 1.4, sky: 0, skyColor: 0x8fa3c8, lamps: 1,
   exposure: 1.1,
   grade: {glow: 0.8, threshold: 0.9, contrast: 1.08, saturation: 1.0, balance: [1.02, 1.0, 0.96], vignette: 0.28}},
];
const sunHome = new THREE.Vector3(9.5, 0, 3.2);   // спрямо средата на плана; височината е по часа
const colourA = new THREE.Color(), colourB = new THREE.Color();
function timeAt(value){
  const i = value <= TOD[1].at ? 0 : 1;
  const a = TOD[i], b = TOD[i + 1];
  const k = THREE.MathUtils.clamp((value - a.at) / (b.at - a.at), 0, 1);
  const out = {};
  for(const key of Object.keys(a)){
    if(key === 'grade'){
      out.grade = {};
      for(const g of Object.keys(a.grade)){
        const x = a.grade[g], y = b.grade[g];
        out.grade[g] = Array.isArray(x) ? x.map((v, j) => v + (y[j] - v) * k) : x + (y - x) * k;
      }
    }else if(/Sky$|Ground$|Color$/.test(key)){
      out[key] = colourA.set(a[key]).lerp(colourB.set(b[key]), k).getHex();
    }else out[key] = a[key] + (b[key] - a[key]) * k;
  }
  return out;
}

function setTimeParams(value){
  tod = value;
  const p = timeAt(value);
  hemi.color.set(p.hemiSky);
  hemi.groundColor.set(p.hemiGround);
  hemi.intensity = p.hemi;
  fill.color.set(p.fillColor);
  fill.intensity = p.fill;
  scene.environmentIntensity = p.env;
  key.intensity = p.sun;
  key.color.set(p.sunColor);
  key.visible = p.sun > 0.02;
  key.position.set(key.target.position.x + sunHome.x, p.sunLift, key.target.position.z + sunHome.z);
  skyLevel = p.sky;
  windowLights.children.forEach(l => {
    if(!l.isSpotLight) return;
    l.userData.full ??= l.intensity;
    l.intensity = l.userData.full * p.sky;
    l.color.set(p.skyColor);
  });
  windowLights.visible = windowLightOn() && p.sky > 0.02;
  let dark = false;
  lampGroup.children.forEach(l => {
    if(!l.isLight) return;
    dark ||= !!l.userData.dark;
    const on = (l.userData.dark ? 1 : p.lamps) * (l.userData.off ? 0 : 1);
    l.intensity = (l.userData.full ?? l.intensity) * on;
    // видимата лента под шкафовете свети само когато свети и лампата ѝ
    if(l.userData.strip) l.userData.strip.visible = on > 0.01;
  });
  LED_GLOW.value = 0.15 + 0.85 * p.lamps;          // скритият LED над ламелите — вечер свети
  lampGroup.visible = p.lamps > 0.01 || dark;
  /* Сенките на небето през прозорците и тези на лампите заедно не се
     побират в текстурите на видеокартата — шейдърът не се свързва и
     апартаментът изчезва. На залез (светят и двете) лампите са без сенки. */
  const both = windowLights.visible && lampGroup.visible;
  if(both !== lampShadowsOff){
    lampShadowsOff = both;
    lampGroup.children.forEach(l => { if(l.isLight) l.castShadow = !both && !!l.userData.shadow; });
  }
  if(lampGroup.children.length) assignLamps(true);
  glowing.forEach(g => {
    g.material.emissive.copy(g.emissive).lerp(colourA.set(0xffe2b8), p.lamps);
    g.material.emissiveIntensity = g.intensity + (1.4 - g.intensity) * p.lamps;
  });
  const through = mode === 'walk' ? 0.22 * p.sky : 0;
  sheers.forEach(m => { m.emissive.copy(m.color).multiplyScalar(through); });
  renderer.toneMappingExposure = p.exposure * exposureBias;
  occlusion.setGrade(p.grade);
  if(world){
    world.setSun(key.position.clone().sub(key.target.position));
    world.setTime(value);
  }
  if(dusk && value > 0.99) applyDusk();
  document.body.classList.toggle('night', value > 0.5);
}

function applyTime(){
  timeAnim = null;
  syncNightButton();
  setTimeParams(night ? 1 : 0);
  document.querySelectorAll('#daynight button, .pv-time')
          .forEach(b => b.setAttribute('aria-pressed', String((b.dataset.time === 'night') === night)));
  // сенките се смятат само при промяна: слънцето е закрепено в средата на
  // плана и не следва камерата, мебелите стоят — всеки кадър беше излишен
  renderer.shadowMap.autoUpdate = false;
  renderer.shadowMap.needsUpdate = true;
  precompile();
  refreshWindowShadows();
  updateCeilingParts();
  showLux();
  if(furnitureGroup.children.length) reflectMirrors();
  scheduleProbes();
}

/* Плавно към деня или нощта — през залеза. */
function changeTime(toNight){
  if(toNight === night && !timeAnim) return;
  night = toNight;
  document.querySelectorAll('#daynight button, .pv-time')
          .forEach(b => b.setAttribute('aria-pressed', String((b.dataset.time === 'night') === night)));
  syncNightButton();
  if(CAPTURE || matchMedia('(prefers-reduced-motion: reduce)').matches){ applyTime(); return; }
  timeAnim = {from: tod, to: night ? 1 : 0, k: 0};
  renderer.shadowMap.autoUpdate = true;
  lampGroup.visible = true;
}

function stepTime(delta){
  if(!timeAnim) return;
  timeAnim.k = Math.min(1, timeAnim.k + delta / TIME_SECONDS);
  const e = easeInOut(timeAnim.k);
  setTimeParams(timeAnim.from + (timeAnim.to - timeAnim.from) * e);
  if(timeAnim.k >= 1) applyTime();
}

el('daynight').addEventListener('click', event => {
  const button = event.target.closest('button[data-time]');
  if(!button) return;
  changeTime(button.dataset.time === 'night');
});

/* ---------- отразената светлина (viewer/probes.js) ----------
   Пробите се снимат само отвътре — отгоре апартаментът е макет и там
   отразената светлина не се ползва. Снимат се наново след всяка промяна,
   която мени цвета или светлината на стаите. */
let probes = null, probesDirty = true, probeTimer = 0, probeRoomAt = 0;
function scheduleProbes(){
  probesDirty = true;
  clearTimeout(probeTimer);
  if(mode === 'walk' && !CAPTURE) probeTimer = setTimeout(() => { probeTimer = 0; bakeProbes(); }, 250);
}
function bakeProbes(){
  if(!probes || mode !== 'walk' || !furnitureGroup.children.length) return;
  const hidden = [selection, heatGroup].filter(o => o.visible);
  probes.bake(on => {
    hidden.forEach(o => { o.visible = !on; });
    // всички прозорци и всички запалени лампи — виж allWindows
    bakingLight = on;
    allWindows(on);
    if(lampGroup.children.length) assignLamps(true);
    if(on) renderer.shadowMap.needsUpdate = true;
  });
  probesDirty = false;
  probeRoomAt = 0;
}
const probeRay = new THREE.Raycaster(undefined, new THREE.Vector3(0, -1, 0), 0, 4);
// стаята под точката — по настилката ѝ (`Настилка__R2__суха`)
function roomAt(point){
  if(!parts.roomFloors) return null;
  probeRay.ray.origin.copy(point);
  const hit = probeRay.intersectObjects(parts.roomFloors.map(f => f.node), false)[0];
  return hit ? hit.object.name.split('__')[1] : null;
}
const roomUnderCamera = () => roomAt(camera.position);
// при заснемане — веднага, без изчакване и преливане
function settleProbes(){
  if(!probes) return;
  if(mode === 'walk'){ bakeProbes(); probes.use(roomUnderCamera(), true); }
  else probes.use(null, true);
}
function stepProbes(delta){
  if(!probes) return;
  if(mode === 'walk'){
    if(probesDirty && !probeTimer) bakeProbes();
    if(--probeRoomAt <= 0){
      probeRoomAt = 10;
      const room = roomUnderCamera();
      if(room) probes.use(room);
    }
  }else if(probes.current) probes.use(null);
  probes.step(delta);
}

/* ---------- таван ---------- */
function updateCeilingParts(){
  const cove = ceilingId === 'cove';
  const walking = typeof mode !== 'undefined' && mode === 'walk';
  if(parts.ceiling) parts.ceiling.visible = walking;
  // Отгоре луните в тавана се виждат откъм гърба — черни квадратчета над
  // стаите. Както в разрез, таванните тела се показват само при разходка;
  // светлината им остава.
  furnitureGroup.children.forEach(piece => {
    if(['downlight', 'track', 'track_spot'].includes(piece.userData.entry?.category)) piece.visible = walking;
  });
  // нишата е част от тавана: отгоре, без тавана, тя висеше като рамка над стаите
  if(parts.cove) parts.cove.visible = cove && walking;
  if(parts.strip) parts.strip.visible = cove && walking;
  const ceiling = (meta?.ceilings || []).find(c => c.id === ceilingId);
  const floating = ceiling?.kind === 'floating', wood = ceilingId === 'floating_wood';
  if(parts.island) parts.island.visible = floating && walking;
  if(parts.islandStrip) parts.islandStrip.visible = floating && walking;
  if(parts.islandSlats) parts.islandSlats.visible = wood && walking;
  if(parts.islandFelt) parts.islandFelt.visible = wood && walking;
  if(parts.ledLines) parts.ledLines.visible = ceilingId === 'lines' && walking;
  if(parts.islandHalo) parts.islandHalo.visible = floating && night && walking;
  // луните под острова са в самия остров — по-ниско с колкото е спуснат
  furnitureGroup.children.forEach(piece => {
    if(!['downlight', 'track', 'track_spot'].includes(piece.userData.entry?.category)) return;
    piece.userData.baseY ??= piece.position.y;
    const inside = floating && Object.values(ceiling.islands || {}).some(ring => insideRing(ring, piece.position.x, piece.position.z));
    piece.position.y = piece.userData.baseY - (inside ? ceiling.drop_m : 0);
  });
  // ореолът е по тавана — има смисъл само когато таванът се вижда
  if(parts.halo) parts.halo.visible = cove && night && walking;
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
  ceilingId = id;
  el('ceilingSelect').value = id;
  el('ceilingCards').querySelectorAll('.opt').forEach(b => b.setAttribute('aria-pressed', String(b.dataset.id === id)));
  const ceiling = (meta.ceilings || []).find(c => c.id === id);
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
      sum.textContent = `${money(line.qty)} ${tr(line.unit)} · ${money(line.total)} €`;
      row.append(name, sum);
      list.appendChild(row);
    });
    if(ceiling.total_eur){
      const total = document.createElement('div');
      total.className = 'ci-total';
      total.innerHTML = `<span>${tr('Общо')}</span><b>${money(ceiling.total_eur)} €</b>`;
      list.appendChild(total);
    }
  }
  updateCeilingParts();
  if(currentStyle){
    lightTheLamps();
    showLux();
  }
}

/* ---------- колко светло е ---------- */
const luxLabels = new Map();   // room_id → елементът в етикета
const heatGroup = new THREE.Group();
scene.add(heatGroup);
const heatLoader = new THREE.TextureLoader();

/* Присъдата с думи за хора: какво значи и какъв цвят е. */
const VERDICT = {
  'добре': [tr('Добре'), tr('в нормата')], 'тъмно': [tr('Тъмно'), tr('по-тъмно от нужното')],
  'ярко': [tr('Ярко'), tr('малко над нормата')], 'прекалено': [tr('Прекалено ярко'), tr('много над нормата')],
  'петна': [tr('Неравномерно'), tr('светлото е на петна')],
};
/* ---------- ватове, лумени, ефективност ----------
   Три различни величини: W — консумацията на тялото (от спецификацията),
   lm — светлината, която дава, lx — осветеността по масата (сметната от
   лумените, не от ватовете). Липсваща мощност не е нула — казва се. */
const numFmt = {};
function num(value, digits = 0){
  const key = digits;
  numFmt[key] ??= new Intl.NumberFormat(lang === 'bg' ? 'bg-BG' : 'en-GB', {maximumFractionDigits: digits});
  return numFmt[key].format(value);
}
function fixtureList(room){
  const box = document.createElement('div');
  if(!room.fixtures){                       // стар модел — без разбивката
    box.style.whiteSpace = 'pre-line';
    box.textContent = (room.sources || []).map(src => `${num(src.lumens)} lm — ${tr(src.name)}`).join('\n');
    return box;
  }
  box.className = 'fx-list';
  room.fixtures.forEach(f => {
    const metres = f.unit === 'm';
    const card = document.createElement('div');
    card.className = 'fx';
    card.innerHTML = `<div class="fx-head"><b></b><span class="fx-qty"></span></div>
      <table class="fx-nums"><thead><tr><th></th><th>W</th><th>lm</th></tr></thead>
        <tbody><tr><th></th><td></td><td></td></tr><tr class="fx-total"><th></th><td></td><td></td></tr></tbody></table>
      <p class="fx-meta"></p><p class="fx-src"></p>`;
    card.querySelector('b').textContent = tr(f.name);
    card.querySelector('.fx-qty').textContent = metres ? `${num(f.qty, 2)} ${tr('м')}` : `${f.qty} ${tr('бр.')}`;
    const [one, all] = card.querySelectorAll('tbody tr');
    one.children[0].textContent = metres ? tr('на метър') : tr('за едно');
    one.children[1].textContent = f.power_w != null ? num(f.power_w, 1) : '—';
    one.children[2].textContent = num(f.lumens);
    all.children[0].textContent = tr('общо');
    all.children[1].textContent = f.power_total_w != null ? num(f.power_total_w, 1) : '—';
    all.children[2].textContent = num(f.lumens_total);
    const meta = card.querySelector('.fx-meta');
    [f.kelvin ? `${f.kelvin} K` : null,
     f.efficacy_lm_w != null ? `${num(f.efficacy_lm_w)} lm/W` : null].filter(Boolean).forEach((t, i) => {
      if(i) meta.append(' · ');
      meta.append(t);
    });
    const flag = text => { const s = document.createElement('span'); s.className = 'fx-flag'; s.textContent = text; meta.append(meta.childNodes.length ? ' ' : '', s); };
    if(f.power_total_w == null) flag(tr('мощността не е обявена'));
    if(f.lumens_estimated) flag(tr('потокът е оценка'));
    card.querySelector('.fx-src').textContent = [
      tr('Мощност: {откъде}', {откъде: powerSource(f)}),
      tr('Поток: {откъде}', {откъде: lumenSource(f)}),
    ].join(' · ');
    box.appendChild(card);
  });
  return box;
}
function bulbText(b){
  return (b.count > 1 ? `${b.count} × ` : '') + tr('крушка {цокъл}', {цокъл: b.socket});
}
function powerSource(f){
  if(f.power_kind === 'missing') return tr('не е обявена');
  if(f.power_kind === 'strip') return `${num(f.power_w, 1)} W/${tr('м')} × ${num(f.qty, 2)} ${tr('м')}`;
  if(f.power_kind === 'bulb' && f.bulb)
    return `${bulbText(f.bulb)} ${num(f.bulb.watts, 1)} W` + (f.bulb.typical ? ' ' + tr('(типична стойност)') : '');
  return tr('обявена от магазина');
}
function lumenSource(f){
  if(f.lumens_kind === 'strip') return `${num(f.lumens)} lm/${tr('м')} × ${num(f.qty, 2)} ${tr('м')}`;
  if(f.lumens_kind === 'bulb' && f.bulb) return `${bulbText(f.bulb)} ${num(f.bulb.lumens)} lm — ${f.bulb.name}`;
  if(f.lumens_kind === 'estimate')
    return tr('оценка от мощността: {w} W × {k} lm/W', {w: num(f.power_w, 1), k: num(f.efficacy_lm_w)});
  if(f.lumens_kind === 'missing') return tr('неизвестен');
  return tr('обявен от магазина');
}

/* Целият апартамент: инсталирана мощност и поток, а консумацията — като
   оценка, с часовете и цената, които човекът въведе (помнят се само с
   разрешение за функционалните бисквитки). */
const ESTIMATE_KEY = 'dometria-light-estimate';
function estimateSettings(){
  const base = {hours: meta?.electricity?.hours_per_day ?? 4, tariff: meta?.electricity?.eur_per_kwh ?? 0.155};
  try{ return {...base, ...JSON.parse(prefs.get(ESTIMATE_KEY) || '{}')}; }catch{ return base; }
}
function parseNumber(text){
  const v = Number(String(text).trim().replace(',', '.'));
  return text !== '' && Number.isFinite(v) ? v : NaN;
}
function showLightSummary(report){
  const box = el('lightSum');
  const rooms = report.filter(r => r.power_w != null || r.lumens_total);
  // сборът е честен само ако всяка осветена стая има мощност — иначе би бил частичен
  const lit = report.filter(r => r.lumens_total);
  const known = lit.length > 0 && lit.every(r => r.power_w != null);
  const power = report.reduce((s, r) => s + (r.power_w || 0), 0);
  const lumens = report.reduce((s, r) => s + (r.lumens_total || 0), 0);
  const pieces = report.reduce((s, r) => s + (r.fixture_count ?? (r.sources || []).length), 0);
  const strip = report.reduce((s, r) => s + (r.strip_m || 0), 0);
  const unknown = report.reduce((s, r) => s + (r.power_unknown || 0), 0);
  el('lightSumField').hidden = !rooms.length;
  box.innerHTML = `<div class="ls-kpis">
      <div><b></b><small>${tr('инсталирана мощност')}</small></div>
      <div><b></b><small>${tr('светлинен поток')}</small></div>
      <div><b></b><small></small></div>
    </div>`;
  const [kw, klm, kfx] = box.querySelectorAll('.ls-kpis div');
  kw.querySelector('b').textContent = known ? `${num(power, 1)} W` : '—';
  klm.querySelector('b').textContent = `${num(lumens)} lm`;
  kfx.querySelector('b').textContent = String(pieces);
  kfx.querySelector('small').textContent = strip
    ? tr('тела + {м} м LED лента', {м: num(strip, 1)}) : tr('осветителни тела');
  if(!known){
    const note = document.createElement('p');
    note.className = 'ls-note';
    note.textContent = tr('Мощността и консумацията ще се покажат, след като планът се генерира наново.');
    box.appendChild(note);
    return;
  }
  const est = document.createElement('div');
  est.className = 'ls-est';
  est.innerHTML = `<p class="ls-label">${tr('Консумация')}<em>${tr('оценка')}</em></p>
    <div class="ls-inputs">
      <label>${tr('Часа на ден (средно)')}<input id="lsHours" type="text" inputmode="decimal" autocomplete="off" spellcheck="false"></label>
      <label>${tr('Цена на тока, €/kWh')}<input id="lsTariff" type="text" inputmode="decimal" autocomplete="off" spellcheck="false"></label>
    </div>
    <div class="ls-out" aria-live="polite"></div>
    <p class="ls-note"></p>`;
  box.appendChild(est);
  const hours = est.querySelector('#lsHours'), tariff = est.querySelector('#lsTariff'), out = est.querySelector('.ls-out');
  const saved = estimateSettings();
  // със запетая на български — така се пише; сметката приема и точка
  hours.value = num(saved.hours, 1);
  tariff.value = num(saved.tariff, 3);
  const update = () => {
    const h = parseNumber(hours.value), price = parseNumber(tariff.value);
    const okH = h >= 0 && h <= 24, okP = price >= 0 && price <= 5;
    hours.setAttribute('aria-invalid', String(!okH));
    tariff.setAttribute('aria-invalid', String(!okP));
    out.innerHTML = '';
    if(!okH || !okP) return;
    const day = power * h / 1000;                     // kWh на ден: W × часа ÷ 1000
    [[tr('на ден'), day, 2], [tr('на месец (30 дни)'), day * 30, 1], [tr('на година'), day * 365, 0]].forEach(([label, kwh, d]) => {
      const name = document.createElement('span'); name.textContent = label;
      const e = document.createElement('b'); e.textContent = `${num(kwh, d)} kWh`;
      const c = document.createElement('b'); c.textContent = `${money(kwh * price)} €`;
      out.append(name, e, c);
    });
    prefs.set(ESTIMATE_KEY, JSON.stringify({hours: h, tariff: price}));
  };
  hours.addEventListener('input', update);
  tariff.addEventListener('input', update);
  update();
  est.querySelector('.ls-note').textContent = [
    tr('Ако всички лампи светят средно толкова часа на ден. Цената по подразбиране е дневната регулирана цена за домакинства с мрежовите услуги и ДДС (КЕВР, от 1 юли 2026 г.) — сменете я с вашата.'),
    unknown ? tr('{брой} тела без обявена мощност не са в сбора.', {брой: unknown}) : '',
  ].filter(Boolean).join(' ');
}

function showLux(){
  const report = meta?.styles?.[currentStyle]?.lighting?.[ceilingId] || [];
  const list = el('luxList');
  list.innerHTML = '';
  showLightSummary(report);
  report.forEach(room => {
    const norm = room.norm || {};
    const shown = room.counter_lux ?? room.lux_avg;
    const [word, meaning] = VERDICT[room.verdict] || [tr(room.verdict), ''];
    // лентата: от 0 до малко над горната граница; зелената зона — нормата
    const top = Math.max((norm.max || shown) * 1.6, shown * 1.15, 1);
    const pct = v => Math.min(100, Math.max(0, v / top * 100));
    // заглавието е бутон, разбивката — отделно под него (таблица в бутон не може)
    const row = document.createElement('div');
    row.className = 'lux';
    const head = document.createElement('button');
    head.type = 'button';
    head.className = 'lux-head';
    head.setAttribute('aria-expanded', 'false');
    head.innerHTML =
      `<span class="lux-top"><b></b><span class="lux-chip c-${room.verdict}">${word}</span></span>` +
      `<span class="lux-bar">${norm.min != null ? `<i class="zone" style="left:${pct(norm.min)}%;width:${pct(norm.max) - pct(norm.min)}%"></i>` : ''}` +
      `<i class="mark c-${room.verdict}" style="left:${pct(shown)}%"></i></span>` +
      `<span class="lux-cap">${room.counter_lux != null
          ? tr('<b>{lx} lx</b> на плота — нужни {от}–{до}', {lx: shown, от: norm.min ?? '—', до: norm.max ?? '—'})
          : tr('<b>{lx} lx</b> — нужни {от}–{до}', {lx: shown, от: norm.min ?? '—', до: norm.max ?? '—'})}${meaning ? ' · ' + meaning : ''}</span>` +
      (room.power_w != null ? '<span class="lux-energy"></span>' : '');
    head.querySelector('b').textContent = tr(room.room);
    const energy = head.querySelector('.lux-energy');
    if(energy){
      // мощността и потокът — от спецификациите; луксовете горе — сметнати от лумените
      energy.innerHTML = `<b></b><span></span><span></span>`;
      const [w, lm, eff] = energy.children;
      w.textContent = `${num(room.power_w, 1)} W`;
      lm.textContent = `${num(room.lumens_total)} lm`;
      eff.textContent = room.efficacy_lm_w != null ? `${num(room.efficacy_lm_w)} lm/W` : '';
    }
    const more = document.createElement('div');
    more.className = 'lux-more';
    more.hidden = true;
    more.id = 'lux-more-' + (room.room_id || list.children.length);
    head.setAttribute('aria-controls', more.id);
    const facts = document.createElement('p');
    facts.className = 'lux-facts';
    facts.textContent = [
      tr('средно {lx} lx, най-малко {мин} lx', {lx: room.lux_avg, мин: room.lux_min}),
      tr('равномерност U₀ {u}', {u: money(room.uniformity)}),
      tr('всички лампи: {lm} lm', {lm: num(room.lumens_total)}),
    ].join('\n');
    more.append(facts, fixtureList(room));
    head.addEventListener('click', () => {
      more.hidden = !more.hidden;
      head.setAttribute('aria-expanded', String(!more.hidden));
    });
    row.append(head, more);
    list.appendChild(row);

    const label = luxLabels.get(room.room_id);
    if(label){
      label.textContent = night ? `${shown} lx` : '';
      label.className = 'lx v-' + room.verdict;
    }
  });

  const under = meta?.styles?.[currentStyle]?.under_cabinet;
  if(under?.lines?.length){
    const box = document.createElement('div');
    box.className = 'lux strip';
    box.innerHTML = `<span class="lux-top"><b>${tr('Лента под горните шкафове')}</b><span>${money(under.total_eur)} €</span></span>` +
      `<span class="lux-cap"></span>`;
    // имената идват от страниците на магазините — като текст, не като HTML
    box.querySelector('.lux-cap').textContent = `${money(under.strip_m)} ${tr('м')} · ` +
      under.lines.map(l => `${l.qty} × ${l.name}`).join(' · ');
    list.appendChild(box);
  }

  heatGroup.clear();
  if(!el('t-heatmap').checked) return;
  report.forEach(room => {
    if(!room.heatmap) return;
    const [x0, z0, x1, z1] = room.heatmap_bounds;
    const texture = heatLoader.load('./' + room.heatmap + свежо);
    texture.colorSpace = THREE.SRGBColorSpace;
    texture.magFilter = THREE.LinearFilter;
    const plane = new THREE.Mesh(
      new THREE.PlaneGeometry(x1 - x0, z1 - z0),
      new THREE.MeshBasicMaterial({map: texture, transparent: true, depthWrite: false,
                                   opacity: 0.85, toneMapped: false}));
    plane.rotation.x = -Math.PI / 2;
    plane.position.set((x0 + x1) / 2, 0.03, (z0 + z1) / 2);
    plane.renderOrder = 2;
    heatGroup.add(plane);
  });
}

function resize(){
  const {clientWidth:w, clientHeight:h} = stage;
  camera.aspect = w / h;
  camera.updateProjectionMatrix();
  renderer.setSize(w, h);
  labelRenderer.setSize(w, h);
}
addEventListener('resize', resize);
// по-голям прозорец — повече пиксели: границата на плътността се пресмята
addEventListener('resize', () => quality.setRatio(quality.ratio));

/* ---------- гледане от първо лице ----------
   Писано на ръка вместо с PointerLockControls: заключването на показалеца
   не е достъпно навсякъде (вградени браузъри, киоск режим). Движението
   работи винаги, заключването е само удобство. */
const look = {yaw: 0, pitch: 0, dragging: false};
const LOOK_SENSITIVITY = 0.0022, MAX_PITCH = Math.PI / 2 - 0.05;
const applyLook = () => camera.rotation.set(look.pitch, look.yaw, 0, 'YXZ');

function turn(dx, dy){
  look.yaw -= dx * LOOK_SENSITIVITY;
  look.pitch = Math.max(-MAX_PITCH, Math.min(MAX_PITCH, look.pitch - dy * LOOK_SENSITIVITY));
  applyLook();
}

/* ---------- прелитане между изгледите ---------- */
const clock = new THREE.Timer();
let fromPos, toPos, fromTarget, toTarget, t = 1;
function flyTo(position, target){
  fromPos = camera.position.clone();  toPos = position.clone();
  fromTarget = orbit.target.clone();  toTarget = target.clone();
  t = 0;
}
const easeInOut = x => x < 0.5 ? 4*x*x*x : 1 - Math.pow(-2*x + 2, 3) / 2;

/* ---------- състояние ---------- */
const parts = {walls:null, slab:null, glass:null};
const labelGroup = new THREE.Group();
scene.add(labelGroup);
const selection = new THREE.BoxHelper(undefined, 0x3d4a3f);
selection.visible = false;
scene.add(selection);

let meta = null, presets = {}, modelSphere = null, modelBox = null, floorSize = 8;
let world = null;              // небето и градът отвън (viewer/world.js)
let aiPanel = null;            // AI Render (viewer/ai-render.js) — за ?ai=1
let furnitureGroup = new THREE.Group();
scene.add(furnitureGroup);
// гърбът на кухнята — плочката между плота и горните шкафове; върви с мебелите
const splashGroup = new THREE.Group();
scene.add(splashGroup);
let colliders = [], spawn = new THREE.Vector3(), picked = null, currentStyle = null;

function viewFor({dir, margin, fov: lens}){
  // всеки изглед носи и обектива си; без изрично — обикновеният
  camera.fov = lens || ORBIT_FOV;
  camera.updateProjectionMatrix();
  const fov = THREE.MathUtils.degToRad(camera.fov);
  const byHeight = modelSphere.radius / Math.sin(fov / 2);
  const byWidth  = modelSphere.radius / Math.sin(Math.atan(Math.tan(fov / 2) * camera.aspect));
  const distance = Math.max(byHeight, byWidth) * margin;
  return [modelSphere.center.clone().add(dir.clone().normalize().multiplyScalar(distance)),
          modelSphere.center.clone()];
}

const money = value => lang === 'bg' ? value.toFixed(2).replace('.', ',') : value.toFixed(2);

/* откъде са размерите на продукта — `core.specs.ПРОИЗХОД` */
const SIZE_SOURCE = {
  'страница': tr('по таблицата на магазина'),
  'описание': tr('по описанието на магазина'),
  'име': tr('по името на продукта'),
  'оценка': tr('оценка — магазинът не обявява'),
};

/* ---------- зареждане ---------- */
/* Данните се искат с печат на времето. Без него браузърът показва
   вчерашния `model.json` и вчерашната обвивка, а страницата е новата —
   и излиза, че поправката „не е подействала", когато всъщност не е
   стигнала дотук. При проектиране файловете се менят непрекъснато. */
let свежо = '?v=' + Date.now();

/* Описанието се пита винаги (сървърът отговаря „същото е“, ако не е
   сменено), а с печата на строежа от него — обвивката и мебелите се
   пазят в браузъра. */
fetch('./model.json', {cache: 'no-cache'})
  .then(r => { if(!r.ok) throw new Error('model.json (' + r.status + ')'); return r.json(); })
  .then(async data => {
    if(data.build) свежо = '?v=' + data.build;
    useBuild(data.build, data.styles);
    return [data, await new GLTFLoader().loadAsync('./apartment-shell.glb' + свежо)];
  })
  .then(async ([data, gltf]) => {
  meta = data;
  scene.add(gltf.scene);

  el('title').textContent = meta.name ? tr(meta.name) : tr('3D модел на апартамент');
  el('factArea').textContent = money(meta.total_area_m2) + ' ' + tr('м²');
  el('factCeiling').textContent = money(meta.ceiling_m) + ' ' + tr('м');

  gltf.scene.traverse(node => {
    if(!node.isMesh) return;
    node.castShadow = node.receiveShadow = true;
    if(node.name === 'Стени') parts.walls = node;
    if(node.name === 'Облицовка') parts.cladding = node;
    if(node.name === 'Ламели') parts.slats = node;
    if(node.name === 'Под') parts.slab = node;
    if(node.name.startsWith('Настилка__')){
      node.material = node.material.clone();
      (parts.roomFloors ||= []).push({node, wet: node.name.endsWith('__мокра'),
                                      room: node.name.split('__')[1]});
    }
    if(node.name.startsWith('Плочки__')){
      node.material = node.material.clone();
      (parts.bathTiles ||= []).push({node, room: node.name.split('__')[1]});
    }
    if(node.name === 'Остъкляване') parts.glass = node;
    if(node.name === 'Дограма') parts.joinery = node;
    if(node.name === 'Первази') parts.skirting = node;
    if(node.name === 'Таван') parts.ceiling = node;
    // GLTFLoader прекарва имената през sanitizeNodeName: интервалът става
    // „_". С „Окачен таван" нишата не се намираше и стоеше винаги видима.
    if(node.name === 'Окачен_таван') parts.cove = node;
    if(node.name === 'LED_лента') parts.strip = node;
    // плаващият таван и LED линиите — по варианта (updateCeilingParts)
    if(node.name === 'Остров') parts.island = node;
    if(node.name === 'Остров_лента') parts.islandStrip = node;
    if(node.name === 'Остров_филц') parts.islandFelt = node;
    if(node.name === 'Остров_ламели'){
      parts.islandSlats = node;
      node.material = node.material.clone();
      node.material.color.set('#9a7550');
      node.material.roughness = 0.62;
      // дъбът — като на стената; без сиянието на LED профила (то е горе)
      dressSlats(node.material, {top: (meta?.ceiling_m || 2.7) + 6});
    }
    if(node.name === 'LED_линии') parts.ledLines = node;
    if(node.name === 'Ореол' || node.name === 'Остров_ореол'){
      if(node.name === 'Ореол') parts.halo = node; else parts.islandHalo = node;
      node.castShadow = node.receiveShadow = false;
      node.material = new THREE.MeshBasicMaterial({vertexColors: true, blending: THREE.AdditiveBlending,
                                                   transparent: true, depthWrite: false, toneMapped: false,
                                                   side: THREE.DoubleSide});
    }
  });

  meta.rooms.forEach((room, index) => {
    const box = document.createElement('div');
    box.className = 'room-label';
    box.innerHTML = '<b>' + (index + 1) + '</b>' + tr(room.name) +
                    ' <span>' + money(room.area_m2) + ' ' + tr('м²') + '</span>';
    const lx = document.createElement('span');
    box.appendChild(lx);
    luxLabels.set(room.id, lx);
    const label = new CSS2DObject(box);
    label.position.set(room.label[0], room.label[1], room.label[2]);
    labelGroup.add(label);
  });

  await loadLibrary();
  if(parts.walls) dressWalls(parts.walls.material);
  if(PARAMS.get('debug') === 'scene')
    window.dbg = {parts, scene, renderer, camera, THREE, windowLights, key, hemi, occlusion, draw, orbit, quality};
  // фотореалистичният изглед (ai-render.js): точният кадър от камерата → Gemini → сравнение
  if(!EMBED && !CAPTURE){
    const aiRender = aiPanel = setupAiRender({
      THREE, renderer, scene, camera, tr, draw, resize,
      buttons: [el('dockAi'), el('pvAi')],
      helpers: () => [selection, heatGroup],
      fullDetail: on => { setDetail(furnitureGroup, on ? 0 : 'auto'); if(!on && picked) setDetail(picked, 0); },
      furniture: () => furnitureGroup, meta: () => meta, style: () => currentStyle,
      mode: () => mode, night: () => night, cut: () => cutPlane,
      finishes: () => {
        const floor = (meta.floors || []).find(f => f.id === el('floorSelect').value);
        return {style: STYLE_NAMES[currentStyle] || currentStyle, floor: floor ? tr(floor.name) : null,
                walls: el('wallColor').value || null};
      },
    });
    el('dockAi').addEventListener('click', () => { closePops(); aiRender.open(); });
    el('pvAi').addEventListener('click', () => aiRender.open());
  }
  // ?film=1 — за заснемане на видео: камерата и действията, които потребителят има в интерфейса
  if(PARAMS.get('film') === '1')
    window.film = {THREE, camera, orbit, scene, renderer, draw, look, applyLook, setMode, goToCamera, findCamera,
                   select, deselect, switchStyle, changeTime, setDecorLevel, setPresent, swapPiece,
                   furniturePieces, presets, get mode(){ return mode; }, get meta(){ return meta; }};

  const largest = meta.rooms.reduce((a, b) => (b.area_m2 > a.area_m2 ? b : a), meta.rooms[0]);
  if(largest) spawn.set(largest.label[0], EYE_HEIGHT, largest.label[2]);

  const box = new THREE.Box3().setFromObject(gltf.scene);
  modelBox = box.clone();
  modelSphere = box.getBoundingSphere(new THREE.Sphere());
  world = new World(scene, box);
  world.setInterior(false, EMBED);
  probes = new Probes(renderer, scene);
  probes.setRooms(meta.rooms.map(r => ({id: r.id, position: [r.label[0], 1.3, r.label[2]]})));
  if(window.dbg) Object.assign(window.dbg, {probes, world});
  const middle = box.getCenter(new THREE.Vector3());
  key.target.position.set(middle.x, 0, middle.z);
  key.position.set(middle.x + 9.5, 6.8, middle.z + 3.2);
  scene.add(key.target);
  if(parts.glass) parts.glass.castShadow = false;
  lightTheWindows();
  floorSize = Math.max(box.max.x - box.min.x, box.max.z - box.min.z);
  orbit.minDistance = floorSize * 0.2;
  orbit.maxDistance = floorSize * 5;

  presets = {
    iso:     {dir: new THREE.Vector3( 0.85, 0.75,  0.95),  margin: 1.18},
    top:     {dir: new THREE.Vector3( 0.00, 1.00,  0.001), margin: 1.06},
    windows: {dir: new THREE.Vector3( 0.00, 0.38, -1.10),  margin: 1.14},
    // стръмно отгоре — за сайта: вижда се вътрешността, не външните стени
    above:   {dir: new THREE.Vector3( 0.62, 1.55,  0.78),  margin: 0.98},
    // отпред и високо, както е нарисуван планът: север горе, вход долу.
    // Същата композиция е на първата страница на сайта (?view=hero&cut=1.2).
    hero:    {dir: new THREE.Vector3(-0.18, 1.45,  1.00),  margin: 0.92, fov: HERO_FOV},
    entry:   {dir: new THREE.Vector3( 1.10, 0.38,  0.00),  margin: 1.14}
  };
  presets.front = presets.hero;         // старото име в адресите
  const wanted = new URLSearchParams(location.search).get('view');
  const start = presets[wanted] ? wanted : 'hero';
  const [p0, t0] = viewFor(presets[start]);
  camera.position.copy(p0);
  orbit.target.copy(t0);
  orbit.update();
  document.querySelectorAll('button.view')
          .forEach(b => b.setAttribute('aria-pressed', String(b.dataset.view === start)));

  buildMaterialPanel();
  buildCeilingPanel();
  buildCameraPicker();
  buildStyleButtons();
  initBudgets();
  resize();
  renderer.setAnimationLoop(tick);

  const styles = Object.keys(meta.styles || {});
  const askedStyle = new URLSearchParams(location.search).get('style');
  if(styles.length){
    await switchStyle(styles.includes(askedStyle) ? askedStyle : (meta.default_style || styles[0]));
  }
  loadingEl.style.display = 'none';

  // ?camera=living|kitchen|bedroom|bath|R1… — направо в стаята
  const askedCamera = findCamera(PARAMS.get('camera'));
  if(askedCamera) goToCamera(askedCamera);

  const cut = parseFloat(PARAMS.get('cut'));
  if(cut > 0.3 && cut < meta.ceiling_m){ setCut(cut); el('t-cut').checked = true; }

  // ?tab=materials|catalogue|light — сайтът отваря огледа на нужния раздел
  const tab = PARAMS.get('tab');
  if(['materials', 'catalogue', 'light'].includes(tab)){
    document.querySelector(`#tabs button[data-tab="${tab}"]`).click();
  }
  if(EMBED){
    orbit.enableZoom = false;          // колелото остава за страницата
    // Изгледът „като плана" стои неподвижен — до него е чертежът, по който е
    // построен, и завъртян вече не се сравнява с него.
    orbit.autoRotate = PARAMS.get('view') !== 'hero'
                       && !matchMedia('(prefers-reduced-motion: reduce)').matches;
    orbit.autoRotateSpeed = 0.35;
    if(TOUR) await startTour();
    tellParent({type: 'archistudio:ready'});
  }
  if(PARAMS.get('present') === '1' && !EMBED && !CAPTURE) setPresent(true);
  if(QA_CAPTURE) captureQa();
  else if(SCRUB_CAPTURE) captureScrub();
  else if(TOUR_CAPTURE) captureTour();
  else if(CAPTURE) captureShots();
}).catch(error => {
  loadingEl.style.display = 'none';
  errorEl.style.display = 'grid';
  errorEl.innerHTML = tr('Моделът не се зареди: {грешка}', {грешка: error.message}) + '<br><br>' +
    tr('Страницата ползва ES модули и <code>fetch</code>, затова иска локален сървър.') + '<br>' +
    tr('Пусни: <code>python build.py план.json -o папка --furnish --serve</code>');
});

/* ---------- декор (core/decor.py) ----------
   Книгите, свещите, възглавниците, растенията — в четири нива: всяко ниво
   добавя към предишното. По подразбиране „премиум"; ?decor=minimal|
   standard|premium|luxury. Декорът не е продукт и не влиза в сметката. */
const DECOR_LEVELS = {minimal: 1, standard: 2, premium: 3, luxury: 4};
let decorLevel = DECOR_LEVELS[PARAMS.get('decor')] || 3;
const isDecor = piece => !!piece.userData.entry?.decor;
const decorShown = piece => !isDecor(piece) || piece.userData.entry.level <= decorLevel;
function applyDecorLevel(){
  furnitureGroup.children.forEach(piece => {
    if(isDecor(piece)) piece.visible = decorShown(piece) && !piece.userData.cutHidden;
  });
  // лампите от декора светят само ако ги има
  // скритият декор гаси лампата си със сила, не с видимост — броят на
  // светлините в сцената остава постоянен (`assignLamps`)
  lampGroup.children.forEach(light => {
    if(light.userData.piece && isDecor(light.userData.piece)) light.userData.off = !light.userData.piece.visible;
  });
  setTimeParams(tod);
  document.querySelectorAll('.decor-row')
          .forEach(row => { row.hidden = +row.dataset.level > decorLevel; });
  document.querySelectorAll('#decorLevels button, #pvDecor button')
          .forEach(b => b.setAttribute('aria-pressed', String(+b.dataset.level === decorLevel)));
  if(picked && !picked.visible) deselect();
  renderer.shadowMap.needsUpdate = true;
  refreshWindowShadows();
}
function setDecorLevel(level){
  if(level === decorLevel) return;
  const reveal = crossfade(350);
  decorLevel = level;
  applyDecorLevel();
  if(furnitureGroup.children.length) reflectMirrors();
  scheduleProbes();
  reveal();
}
['decorLevels', 'pvDecor'].forEach(id => el(id).addEventListener('click', event => {
  const button = event.target.closest('button[data-level]');
  if(button) setDecorLevel(+button.dataset.level);
}));

/* ---------- стилове ---------- */
function buildStyleButtons(){
  // сканираният дом (core/scan.py): първият стил е обзавеждането, както е в жилището
  Object.entries(meta.styles || {}).forEach(([name, style]) => { if(style.scanned) STYLE_NAMES[name] = tr('Както е сега'); });
  const host = el('styles');
  Object.keys(meta.styles || {}).forEach(name => {
    const button = document.createElement('button');
    button.className = 'pop-opt';
    button.dataset.style = name;
    button.textContent = STYLE_NAMES[name] || name;
    button.setAttribute('aria-pressed', 'false');
    button.addEventListener('click', () => switchStyle(name));
    host.appendChild(button);
  });
}

/* ---------- бюджет (core/budget.py) ----------
   Стилът носи вариантите с други суми: общият списък с мебелите
   (budget_items) и за всеки вариант — кои от тях, декорът, сметката и
   осветеността (null — като на избрания). При смяна вариантът става
   съдържанието на стила и стилът се презарежда: сметката, осветлението и
   кухнята го четат оттам, както досега. ?budget=6000 отваря с този вариант. */
const budgetIndex = {};
const budgetVariants = name => meta.styles?.[name]?.budgets || [];
// хилядите — с интервал на български (6 000 €, както при качването), със запетая на английски
const euros = v => String(Math.round(v)).replace(/\B(?=(\d{3})+(?!\d))/g, lang === 'bg' ? '\u00a0' : ',') + ' €';
const budgetLabel = v => v.amount ? euros(v.amount) : tr('Без ограничение');
function useBudget(name, index){
  const style = meta.styles[name], variant = style?.budgets?.[index];
  if(!variant) return;
  Object.assign(style, {
    items: variant.items.map(i => style.budget_items[i]),
    decor: variant.decor, total: variant.total, under_cabinet: variant.under_cabinet,
    backsplash: variant.backsplash, lighting: variant.lighting || style._lighting,
  });
  budgetIndex[name] = index;
}
function initBudgets(){
  const asked = Number(PARAMS.get('budget'));
  Object.keys(meta.styles || {}).forEach(name => {
    const variants = budgetVariants(name);
    if(!variants.length) return;
    meta.styles[name]._lighting = meta.styles[name].lighting;      // осветеността на избрания
    const chosen = Math.max(0, variants.findIndex(v => v.chosen));
    const wanted = asked ? variants.findIndex(v => v.amount === asked) : -1;
    if(wanted >= 0 && wanted !== chosen) useBudget(name, wanted);
    else budgetIndex[name] = chosen;
  });
}
function buildBudgetButtons(){
  const variants = budgetVariants(currentStyle), style = meta.styles?.[currentStyle];
  el('budgetItem').hidden = el('pvBudget').hidden = variants.length < 2;
  const host = el('budgets'), seg = el('pvBudget');
  host.querySelectorAll('button, .pop-note').forEach(node => node.remove());
  seg.textContent = '';
  variants.forEach((variant, index) => {
    const pressed = String(index === budgetIndex[currentStyle]);
    const button = document.createElement('button');
    button.className = 'pop-opt';
    button.setAttribute('aria-pressed', pressed);
    button.innerHTML = '<span class="pop-two"><b></b><small></small></span>';
    button.querySelector('b').textContent = budgetLabel(variant)
      + (variant.chosen && style.budget?.amount ? ' · ' + tr('вашият') : '');
    button.querySelector('small').textContent = tr('{сума} · {брой} предмета',
      {сума: euros(variant.total?.total_eur || 0), брой: variant.items.length});
    button.addEventListener('click', () => switchBudget(index));
    host.appendChild(button);
    const chip = document.createElement('button');
    chip.setAttribute('aria-pressed', pressed);
    chip.textContent = budgetLabel(variant);
    chip.addEventListener('click', () => switchBudget(index));
    seg.appendChild(chip);
  });
  if(style?.budget?.amount && !style.budget.fits){
    const note = document.createElement('p');
    note.className = 'pop-note';
    note.textContent = tr('Сумата не стига за най-необходимото — най-евтиният вариант е {сума}.',
                          {сума: euros(style.budget.min_eur)});
    host.appendChild(note);
  }
}
async function switchBudget(index){
  const name = currentStyle;
  if(!name || budgetIndex[name] === index) return;
  useBudget(name, index);
  currentStyle = null;                   // switchStyle презарежда само друг стил
  await switchStyle(name);
}

async function switchStyle(name){
  const style = meta.styles?.[name];
  if(!style || name === currentStyle) return;
  currentStyle = name;

  document.querySelectorAll('#styles button, #pvStyles button')
          .forEach(b => b.setAttribute('aria-pressed', String(b.dataset.style === name)));
  deselect();

  /* Първият стил се чака на празен екран. Следващият се зарежда, докато
     старото обзавеждане още стои, и двете се преливат едно в друго. */
  const first = !furnitureGroup.children.length;
  const busy = el('busy');
  const progress = (done, all, unit) => {
    const text = unit === 'MB'
      ? tr('Зареждане на обзавеждането… {готови} от {всички} MB', {готови: done.toFixed(1), всички: all.toFixed(1)})
      : tr('Зареждане на обзавеждането… {готови} от {всички}', {готови: done, всички: all});
    if(first) loadingEl.textContent = text; else busy.textContent = text;
  };
  if(first){ loadingEl.textContent = tr('Зареждане на обзавеждането…'); loadingEl.style.display = 'grid'; }
  else busy.hidden = false;
  const next = await loadStyle([...style.items, ...(style.decor || [])], progress, name);
  busy.hidden = true;
  if(currentStyle !== name){ disposeGroup(next); return; }   // междувременно е избран друг
  const reveal = first ? () => {} : crossfade(650);

  scene.remove(furnitureGroup);
  disposeGroup(furnitureGroup);
  furnitureGroup = next;
  await applyEdits(name);                 // добавеното и махнатото от каталога
  // стените и подът в тона на стила — докато човек не избере свои
  if(!wallChosen) paintWalls(STYLE_WALL[name] || WALL_COLOURS[0], false);
  // подът по стила, докато човекът не е избрал свой: класическият — рибена кост
  const стилов = STYLE_FLOOR[name];
  if(!floorChosen && стилов && [...el('floorSelect').options].some(o => o.value === стилов)) el('floorSelect').value = стилов;
  if(el('floorSelect').value) setFloor(el('floorSelect').value);
  dressBath();
  buildBacksplash();

  furnitureGroup.visible = el('t-furniture').checked;
  splashGroup.visible = furnitureGroup.visible;
  scene.add(furnitureGroup);
  collectGlowing();
  lightTheLamps();
  applyDecorLevel();
  applyTime();

  /* ?debug=facing рисува стрелка от всяка мебел по посоката, в която
     гледа. Проверката трябва да минава по същия път като същинския код —
     отделна страница вече веднъж ме подведе. */
  if(new URLSearchParams(location.search).get('debug') === 'facing'){
    furnitureGroup.children.forEach(piece => {
      const box = new THREE.Box3().setFromObject(piece);
      const centre = box.getCenter(new THREE.Vector3());
      const forward = new THREE.Vector3(0, 0, -1).applyQuaternion(piece.quaternion);
      const arrow = new THREE.ArrowHelper(forward, new THREE.Vector3(centre.x, box.max.y + 0.05, centre.z),
                                          0.6, 0xcc2222, 0.18, 0.12);
      furnitureGroup.add(arrow);
    });
  }
  colliders = [parts.walls, parts.glass, ...furnitureGroup.children].filter(Boolean);
  if(cutPlane) setCut(cutPlane);
  refreshWindowShadows();
  // кадрите за сайта и проверката са с пълните модели, огледът — по разстоянието
  setDetail(furnitureGroup, captureDetail ? 0 : 'auto');

  const total = showTotals(style);
  buildDecorList(style);
  applyDecorLevel();
  updateResetButton();
  if(presenting && mode === 'walk'){
    // предметите на новия стил — пълните модели отблизо
    setDetail(furnitureGroup, 'auto');
  }
  await whenTexturesReady();
  await precompile();
  loadingEl.style.display = 'none';
  reveal();
  buildBudgetButtons();
  tellParent({type: 'archistudio:style', style: name, total: total.total_eur ?? null});
}

/* ---------- каталогът в прозорец: какво има, добави, махни, ресет ----------
   Промените на гледащия — добавени предмети, махнати, преместени — се пазят
   в този браузър, за този оглед и стил (localStorage). „Ресет“ ги трие и
   връща обзавеждането, както го е генерирал планът. */
const EUR_TO_BGN = 1.95583;
let applyingEdits = false;
const editsKey = style => {
  const variant = budgetVariants(style)[budgetIndex[style]];
  return 'archistudio-edits:' + location.pathname + ':' + style
    + (variant && !variant.chosen ? ':' + (variant.amount || 'all') : '');
};
function readEdits(style){
  try{ return JSON.parse(prefs.get(editsKey(style))) || null; }catch{ return null; }
}
const furniturePieces = () => furnitureGroup.children.filter(p => p.userData.entry && !p.userData.entry.decor);

/* Записът: махнатите по име, преместените — с колко, добавените — целият ред
   с новото място (стъпва там, където е оставен). */
function saveEdits(){
  if(applyingEdits || !currentStyle || !meta?.styles?.[currentStyle]) return;
  const original = new Set(meta.styles[currentStyle].items.map(e => e.node));
  const present = new Set(furniturePieces().map(p => p.name));
  const edits = {v: 1, removed: [...original].filter(n => !present.has(n)), moved: {}, added: []};
  furniturePieces().forEach(piece => {
    const home = piece.userData.home;
    const dx = piece.position.x - home.position.x, dz = piece.position.z - home.position.z;
    const dr = piece.rotation.y - home.rotationY;
    if(piece.userData.added){
      const e = piece.userData.entry;
      edits.added.push({...e, position: [e.position[0] + dx, e.position[1], e.position[2] + dz],
                        yaw_deg: e.yaw_deg + THREE.MathUtils.radToDeg(dr)});
    }else if(Math.abs(dx) > 0.001 || Math.abs(dz) > 0.001 || Math.abs(dr) > 0.001){
      edits.moved[piece.name] = [dx, dz, dr];
    }
  });
  const empty = !edits.removed.length && !edits.added.length && !Object.keys(edits.moved).length;
  try{
    if(empty) prefs.remove(editsKey(currentStyle));
    else prefs.set(editsKey(currentStyle), JSON.stringify(edits));
  }catch{ /* частен прозорец — промените важат до затварянето */ }
}

async function applyEdits(style){
  const edits = readEdits(style);
  if(!edits) return;
  applyingEdits = true;
  try{
    edits.removed?.forEach(node => {
      const piece = furnitureGroup.getObjectByName(node);
      if(piece) furnitureGroup.remove(piece);
    });
    Object.entries(edits.moved || {}).forEach(([node, [dx, dz, dr]]) => {
      const piece = furnitureGroup.getObjectByName(node);
      if(!piece) return;
      piece.position.x += dx; piece.position.z += dz; piece.rotation.y += dr;
    });
    for(const entry of edits.added || []){
      const piece = await makePiece(entry, style).catch(() => null);
      if(piece){ piece.userData.added = true; furnitureGroup.add(piece); }
    }
  }finally{
    applyingEdits = false;
  }
}

/* Сумата и списъците — по това, което е в апартамента сега. */
function showTotals(style = meta.styles[currentStyle]){
  const items = furniturePieces().map(p => p.userData.entry);
  const priced = items.filter(e => e.product?.price != null);
  const eur = Math.round(priced.reduce((sum, e) => sum + e.product.price, 0) * 100) / 100;
  const total = {total_eur: eur, total_bgn: Math.round(eur * EUR_TO_BGN * 100) / 100,
                 total_items: items.length, unpriced_items: items.length - priced.length};
  el('factPrice').textContent = eur ? money(eur) + ' €' : '—';
  el('factPrice').title = eur
    ? tr('{лева} лв. · {брой} предмета, {без} без цена', {лева: money(total.total_bgn), брой: total.total_items, без: total.unpriced_items})
    : '';
  buildCatalogue({...style, items, total});
  return total;
}

/* След всяка промяна: светлината на лампите, сблъсъците при разходка, сенките. */
function furnishingChanged(){
  colliders = [parts.walls, parts.glass, ...furnitureGroup.children].filter(Boolean);
  collectGlowing();
  lightTheLamps();
  applyDecorLevel();
  applyTime();
  refreshWindowShadows();
  renderer.shadowMap.needsUpdate = true;
  const total = showTotals();
  buildDecorList(meta.styles[currentStyle]);
  applyDecorLevel();
  updateResetButton();
  if(!shop.hidden) renderShop();
  tellParent({type: 'archistudio:style', style: currentStyle, total: total.total_eur || null});
}

let shopProducts = null, shopKinds = {}, shopView = 'catalogue';
const entryCache = new Map();
const shop = el('shop');
const undoStack = [];             // махнатите — за „Върни“

async function loadShopProducts(){
  if(shopProducts) return true;
  try{
    const data = await (await fetch('/api/catalogue')).json();
    shopProducts = data.products || [];
    shopKinds = data.categories || {};
    const used = [...new Set(shopProducts.map(p => p.category))]
      .sort((a, b) => String(shopKinds[a] || a).localeCompare(String(shopKinds[b] || b)));
    el('shopKind').insertAdjacentHTML('beforeend',
      used.map(k => `<option value="${esc(k)}">${esc(shopKinds[k] || k)}</option>`).join(''));
    return true;
  }catch{
    return false;
  }
}

async function openShop(view = shopView){
  shop.hidden = false;
  note('');
  fillRooms();
  setShopView(view);
  if(!shopProducts){
    el('shopList').innerHTML = `<p class="shop-empty">${tr('Зареждане…')}</p>`;
    if(!await loadShopProducts()){
      el('shopList').innerHTML = `<p class="shop-empty">${tr('Каталогът не се зареди.')}</p>`;
      return;
    }
    renderShop();
  }
  setTimeout(() => el('shopQ').focus(), 50);
}
function closeShop(){
  shop.hidden = true;
  const last = furnitureGroup.children.find(p => p.name === lastAdded);
  if(last){ select(last); lastAdded = null; }          // току-що добавеното — избрано, за да се премести
}
shop.addEventListener('click', event => { if(event.target.closest('[data-close]')) closeShop(); });
addEventListener('keydown', event => { if(event.key === 'Escape' && !shop.hidden){ event.stopPropagation(); closeShop(); } }, true);

/* Превключвателят: хапчето се плъзга под избрания раздел. */
function placePill(){
  const on = el('shopSeg').querySelector('button[aria-selected="true"]');
  const pill = el('shopSeg').querySelector('.cseg-pill');
  if(!on) return;
  pill.style.width = on.offsetWidth + 'px';
  pill.style.transform = `translateX(${on.offsetLeft}px)`;
}
function setShopView(view){
  shopView = view;
  el('shopSeg').querySelectorAll('button[data-view]').forEach(b => {
    const on = b.dataset.view === view;
    b.setAttribute('aria-selected', String(on));
    b.tabIndex = on ? 0 : -1;
  });
  el('shopRoomField').hidden = view !== 'catalogue';
  el('shopFilters').classList.toggle('active', view !== 'catalogue');
  el('shopQ').placeholder = view === 'catalogue' ? tr('Търси: диван, лампа, JYSK…') : tr('Търси в апартамента…');
  renderShop();
  requestAnimationFrame(placePill);
}
el('shopSeg').addEventListener('click', event => {
  const button = event.target.closest('button[data-view]');
  if(button) setShopView(button.dataset.view);
});
el('shopSeg').addEventListener('keydown', event => {
  if(event.key !== 'ArrowLeft' && event.key !== 'ArrowRight') return;
  setShopView(shopView === 'catalogue' ? 'active' : 'catalogue');
  el('shopSeg').querySelector('button[aria-selected="true"]').focus();
});
addEventListener('resize', () => { if(!shop.hidden) placePill(); });

const esc = value => String(value ?? '').replace(/[&<>"']/g, ch => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[ch]));
function note(html){ el('cartNote').innerHTML = html; }

function fillRooms(){
  const select = el('shopRoom');
  const keep = select.value || picked?.userData.entry?.room;
  const rooms = [...(meta.rooms || [])].sort((a, b) => b.area_m2 - a.area_m2);
  select.innerHTML = rooms.map(room => `<option value="${esc(room.id)}">${esc(tr(room.name))}</option>`).join('');
  const match = rooms.find(room => room.id === keep || room.name === keep);
  if(match) select.value = match.id;
}

const matches = (texts, category) => {
  const q = el('shopQ').value.trim().toLowerCase();
  const kind = el('shopKind').value;
  return (!kind || category === kind) && (!q || texts.join(' ').toLowerCase().includes(q));
};
const kindName = category => shopKinds[category] || tr(category);

function renderShop(){
  el('segCat').textContent = shopProducts ? shopProducts.length : '…';
  el('cartCount').textContent = furniturePieces().length;
  const total = furniturePieces().reduce((sum, p) => sum + (p.userData.entry.product?.price || 0), 0);
  el('cartTotal').textContent = total ? money(total) + ' €' : '—';
  if(shopView === 'catalogue') renderProducts(); else renderActive();
  requestAnimationFrame(placePill);
}
el('shopQ').addEventListener('input', renderShop);
el('shopKind').addEventListener('change', renderShop);

function renderProducts(){
  if(!shopProducts) return;
  const list = shopProducts
    .filter(p => matches([p.name, p.shop, p.category_name, kindName(p.category)], p.category))
    .sort((a, b) => ((b.styles || []).includes(currentStyle) - (a.styles || []).includes(currentStyle)) ||
                    String(a.category_name).localeCompare(String(b.category_name)));
  el('shopList').innerHTML = list.length ? list.map(p => `
    <div class="p-row">
      <span class="p-img"${p.image ? ` style="background-image:url(&quot;${esc(photo(p.image))}&quot;)"` : ''}></span>
      <span class="p-main">
        <span class="p-top"><b title="${esc(p.name)}">${esc(p.name)}</b><em class="p-tag">${esc(p.category_name || kindName(p.category))}</em></span>
        <small><b>${p.price != null ? money(p.price) + ' €' : tr('без цена')}</b> • ${esc(p.shop || '')}</small>
      </span>
      <button class="p-add" type="button" data-add="${esc(p.id)}">+ ${tr('Добави')}</button>
    </div>`).join('') : `<p class="shop-empty">${tr('Нищо не отговаря на търсенето.')}</p>`;
}

/* Активните предмети: по продукт, със снимката от магазина и броя им.
   Клик по реда маха един (първо добавените); „+“ добавя още един. */
function activeGroups(){
  const groups = new Map();
  furniturePieces().forEach(piece => {
    const e = piece.userData.entry;
    const key = e.item_id || e.node;
    if(!groups.has(key)) groups.set(key, {key, entry: e, pieces: []});
    groups.get(key).pieces.push(piece);
  });
  return [...groups.values()];
}
const TRASH = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M4 7h16M9 7V4h6v3M6 7l1 13h10l1-13M10 11v6M14 11v6"/></svg>';
function renderActive(){
  const groups = activeGroups()
    .filter(({entry, pieces}) => matches([entry.product?.name, tr(entry.name), entry.product?.shop, kindName(entry.category),
                                          ...pieces.map(p => tr(p.userData.entry.room || ''))], entry.category))
    .sort((a, b) => String(tr(a.entry.room || '')).localeCompare(String(tr(b.entry.room || ''))) ||
                    String(kindName(a.entry.category)).localeCompare(String(kindName(b.entry.category))));
  el('shopList').innerHTML = groups.length ? groups.map(({key, entry, pieces}) => {
    const rooms = [...new Set(pieces.map(p => tr(p.userData.entry.room || '')))].filter(Boolean).join(', ');
    const price = entry.product?.price;
    const name = entry.product?.name || tr(entry.name);
    return `<div class="p-row a-row" data-item="${esc(key)}" role="button" tabindex="0" title="${esc(tr('Махни от апартамента'))}">
      <span class="p-img"${entry.product?.image ? ` style="background-image:url(&quot;${esc(photo(entry.product.image))}&quot;)"` : ''}></span>
      <span class="p-main">
        <span class="p-top"><b>${esc(name)}</b><em class="p-tag">${esc(kindName(entry.category))}</em></span>
        <small><b>${price != null ? money(price * pieces.length) + ' €' : tr('без цена')}</b> • ${esc(rooms)}</small>
      </span>
      ${pieces.length > 1 ? `<span class="a-qty">× ${pieces.length}</span>` : ''}
      <span class="a-del">${TRASH}${tr('Махни')}</span>
      <button class="a-more" type="button" data-more title="${esc(tr('Добави още един'))}" aria-label="${esc(tr('Добави още един'))}">+</button>
    </div>`;
  }).join('') : `<p class="shop-empty">${furniturePieces().length ? tr('Нищо не отговаря на търсенето.') : tr('Апартаментът е празен — добавете нещо от каталога.')}</p>`;
}

const piecesOf = itemId => furniturePieces().filter(p => (p.userData.entry.item_id || p.name) === itemId);
let lastAdded = null, addCounter = 0;

/* Маха предмета от сцената (без да го унищожава — „Върни“ го слага обратно). */
function removePiece(piece){
  if(picked === piece) deselect();
  furnitureGroup.remove(piece);
  undoStack.push(piece);
  furnishingChanged();
  note(`${esc(tr('Махнато: {име}', {име: piece.userData.entry.product?.name || tr(piece.userData.entry.name)}))}`
       + ` <button type="button" data-undo>${tr('Върни')}</button>`);
}
el('cartNote').addEventListener('click', event => {
  if(!event.target.closest('[data-undo]')) return;
  const piece = undoStack.pop();
  if(!piece) return;
  if(piece.swap){                                   // сменен: новият излиза, старият и нещата върху него се връщат
    if(picked === piece.added) deselect();
    furnitureGroup.remove(piece.added);
    furnitureGroup.add(piece.removed);
    piece.riders.forEach(([rider, at]) => rider.position.copy(at));
    furnishingChanged();
    select(piece.removed);
  }else{
    furnitureGroup.add(piece);
    furnishingChanged();
  }
  note(esc(tr('Върнато.')));
});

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
  if(picked?.userData.entry !== entry) return;            // междувременно е избран друг
  const {list, index} = alternatives(shopProducts, entry);
  if(list.length < 2) return;
  el('swapInfo').textContent = index >= 0
    ? tr('{номер} от {брой}', {номер: index + 1, брой: list.length})
    : tr('{брой} в каталога', {брой: list.length});
  row.hidden = false;
}
async function swapPiece(dir){
  if(swapBusy || !picked || picked.userData.entry?.decor || !shopProducts) return;
  const piece = picked, entry = piece.userData.entry;
  const old = frameOf(piece);
  const riders = [], obstacles = [];
  furnitureGroup.children.forEach(other => {
    if(other === piece) return;
    const box = boxOfPiece(other);
    if(restsOn(old, box)) riders.push({piece: other, box});
    else if(!other.userData.entry?.decor) obstacles.push(box);
  });
  const {list, index} = alternatives(shopProducts, entry);
  swapBusy = true;
  el('productSwap').classList.add('busy');
  try{
    for(const k of around(list.length, index, dir)){
      const product = list[k];
      const [w, d, h] = (product.size_mm || []).map(v => v / 1000);
      if(!w || !d || !h) continue;
      const spot = placeFor({old, size: {w, d, h}, distance: wallDistance, obstacles, ceiling: meta.ceiling_m || 2.6});
      if(spot.reason) continue;
      if(!entryCache.has(product.id)){
        const reply = await fetch('/api/catalogue/entry/' + encodeURIComponent(product.id));
        if(!reply.ok) continue;
        entryCache.set(product.id, await reply.json());
      }
      const fresh = entryCache.get(product.id);
      const next = await makePiece({...fresh, node: `Добавен__${Date.now().toString(36)}${addCounter++}__${fresh.item_id}`,
                                    room: entry.room, position: [spot.x, spot.bottom, spot.z],
                                    yaw_deg: THREE.MathUtils.radToDeg(old.yaw)}, currentStyle);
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
      deselect();
      furnitureGroup.remove(piece);
      furnitureGroup.add(next);
      undoStack.push({swap: true, removed: piece, added: next, riders: moved});
      furnishingChanged();
      select(next);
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
  const y = entry.mount === 'ceiling' ? meta.ceiling_m - h / 1000 : (typeof entry.mount === 'number' ? entry.mount : entry.position?.[1] || 0);
  const base = near ? [near.x + 0.35 + w / 2000, near.z] : [room.label[0] + (n % 3) * 0.45 - 0.45, room.label[2] + Math.floor(n / 3) * 0.45];
  const placed = {...entry, node: `Добавен__${Date.now().toString(36)}${addCounter++}__${entry.item_id}`, room: room.name,
                  position: [base[0], y, base[1]]};
  const piece = await makePiece(placed, currentStyle);
  piece.userData.added = true;
  furnitureGroup.add(piece);
  lastAdded = piece.name;
  furnishingChanged();
  return piece;
}

el('shopList').addEventListener('click', async event => {
  const add = event.target.closest('[data-add]');
  if(add){
    const id = add.dataset.add;
    const room = (meta.rooms || []).find(r => r.id === el('shopRoom').value) || meta.rooms[0];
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
    const room = (meta.rooms || []).find(r => r.name === last.userData.entry.room) || meta.rooms[0];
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
  if(picked && !picked.userData.entry?.decor) removePiece(picked);
});

el('cartReset').addEventListener('click', async () => {
  if(!confirm(tr('Да върна ли обзавеждането, както го е генерирал планът? Добавеното и махнатото се губят.'))) return;
  prefs.remove(editsKey(currentStyle));
  undoStack.length = 0;
  const name = currentStyle;
  currentStyle = null;
  await switchStyle(name);
  renderShop();
  note(esc(tr('Обзавеждането е върнато.')));
});

/* „Виж нощем“ в „Светлина“ — същото като „Нощ“ долу */
function syncNightButton(){
  const button = el('lightNight');
  button.querySelector('span').textContent = night ? tr('Виж денем') : tr('Виж нощем');
}
el('lightNight').addEventListener('click', () => changeTime(!night));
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
  prefs.set(SIDE_KEY, closed ? '1' : '0');
}
el('sideHandle').addEventListener('click', () => setSide(!document.body.classList.contains('side-closed')));
if(prefs.get(SIDE_KEY) === '1') setSide(true);

/* ---------- лентата: менютата над бутоните ----------
   Едно отворено меню наведнъж; затваря се с клик навън, с Esc и след избор
   (без „Слоеве“ — там се пускат няколко превключвателя подред). */
const dock = el('dock');
function closePops(except){
  dock.querySelectorAll('[data-pop]').forEach(button => {
    if(button === except) return;
    button.setAttribute('aria-expanded', 'false');
    el(button.dataset.pop).hidden = true;
  });
}
dock.addEventListener('click', event => {
  const opener = event.target.closest('[data-pop]');
  if(opener){
    const open = opener.getAttribute('aria-expanded') !== 'true';
    closePops(opener);
    opener.setAttribute('aria-expanded', String(open));
    el(opener.dataset.pop).hidden = !open;
    return;
  }
  const choice = event.target.closest('.dock-pop button');
  if(choice) setTimeout(() => closePops(), 120);
});
addEventListener('click', event => { if(!event.target.closest('#dock')) closePops(); });
addEventListener('keydown', event => { if(event.key === 'Escape') closePops(); });
el('roomCamera').addEventListener('change', () => closePops());
el('dockShop').addEventListener('click', () => { closePops(); openShop(); });

/* ---------- вграден в сайта ----------
   Страницата около огледа сменя стила и времето със съобщения, а огледът
   ѝ казва кой стил е зареден и колко струва. Само от същия произход. */
function tellParent(message){
  if(EMBED && parent !== window) parent.postMessage(message, location.origin);
}
if(EMBED){
  addEventListener('message', event => {
    if(event.origin !== location.origin) return;
    const data = event.data || {};
    if(data.type === 'archistudio:style' && meta?.styles?.[data.style]) switchStyle(data.style).then(countTourRooms);
    if(data.type === 'archistudio:time') changeTime(!!data.night);
    // обиколката (?tour=1): докъде е скролът, накъде е мишката, точките
    if(data.type === 'archistudio:tour'){
      if(Number.isFinite(data.p)) tour.goal = Math.min(1, Math.max(0, data.p));
      if(Number.isFinite(data.left)) tour.left = Math.min(0.6, Math.max(0, data.left));
    }
    if(data.type === 'archistudio:tilt'){
      tour.tiltGoal.x = Math.max(-1, Math.min(1, +data.x || 0));
      tour.tiltGoal.y = Math.max(-1, Math.min(1, +data.y || 0));
    }
    if(data.type === 'archistudio:pins') tour.pins = !!data.on;
    // извън екрана сайтът спира огледа — не рисува напразно
    if(data.type === 'archistudio:pause') tour.paused = !!data.on;
  });
}

/* ---------- каталог ----------
   Списък на всичко, което стилът е сложил, групирано по помещения. Всеки
   ред казва от кой магазин е и колко струва; бутонът за подробности
   показва размерите и откъде е 3D моделът. Щракването намира предмета в
   тримерния изглед. */
el('tabs').addEventListener('click', event => {
  const button = event.target.closest('button[data-tab]');
  if(!button) return;
  const wanted = button.dataset.tab;
  if(wanted === 'catalogue'){ openShop(); return; }   // каталогът е в прозорец в средата
  document.querySelectorAll('#tabs button')
          .forEach(b => b.setAttribute('aria-pressed', String(b.dataset.tab === wanted)));
  el('tab-materials').hidden = wanted !== 'materials';
  el('tab-catalogue').hidden = wanted !== 'catalogue';
  el('tab-light').hidden = wanted !== 'light';
});

function buildCatalogue(style){
  const list = el('catList');
  list.textContent = '';

  const total = style.total || {};
  const shops = new Set(style.items.filter(e => e.product).map(e => e.product.shop));
  el('catSummary').innerHTML =
    '<b>' + (total.total_eur ? money(total.total_eur) + ' €' : tr('без сметка')) + '</b>' +
    (total.total_eur ? '<span class="inbgn">' + money(total.total_bgn) + ' ' + tr('лв.') + '</span>' : '') +
    tr('{брой} предмета · {с_цена} с цена от {магазини} магазина',
      {брой: total.total_items, с_цена: total.total_items - total.unpriced_items, магазини: shops.size});

  const byRoom = new Map();
  style.items.forEach(entry => {
    const room = entry.room || tr('Друго');
    if(!byRoom.has(room)) byRoom.set(room, []);
    byRoom.get(room).push(entry);
  });

  byRoom.forEach((entries, room) => {
    const heading = document.createElement('h4');
    heading.textContent = tr(room);
    list.appendChild(heading);

    entries.forEach(entry => {
      const product = entry.product;
      const row = document.createElement('button');
      row.className = 'row';
      row.dataset.node = entry.node;
      row.innerHTML =
        '<span class="n">' + entry.name + '</span>' +
        '<span class="shop' + (product ? ' has' : '') + '">' +
          (product ? (product.match === 'similar' ? '~' : '') + product.shop +
                     ' · ' + product.price_label : '—') + '</span>' +
        '<span class="info" title="' + tr('подробности') + '">i</span>';

      const details = document.createElement('div');
      details.className = 'details';
      details.hidden = true;
      const [w, d, h] = entry.size_mm.map(v => (v / 10).toFixed(0));
      details.innerHTML =
        `${w} × ${d} × ${h} ${tr('см')}<br>${tr('3D модел: {автор}', {автор: tr(entry.credit)})}` +
        (entry.approximate ? ' · ' + tr('видът е приблизителен') : '') + '<br>' +
        (product
          ? `<span class="price">${product.price_label}</span> · ${product.shop}` +
            (product.match === 'similar' ? ' · ' + tr('подобен продукт, размерите са на модела') : '') +
            (product.checked_on ? ' · ' + tr('цена към {дата}', {дата: product.checked_on}) : '') +
            `<br><a href="${product.url}" target="_blank" rel="noopener noreferrer">${tr('Отвори в магазина')}</a>`
          : tr('няма избран продукт')) +
        ((entry.search || []).length
          ? '<br>' + (product ? tr('Сравни в:') + ' ' : tr('Търси в:') + ' ') +
            entry.search.map(l => `<a href="${l.url}" target="_blank" rel="noopener noreferrer">${l.shop}</a>`)
                        .join(' · ')
          : '');

      row.addEventListener('click', event => {
        if(event.target.classList.contains('info')){
          details.hidden = !details.hidden;
          return;
        }
        const piece = furnitureGroup.children.find(p => p.name === entry.node);
        if(piece) select(piece);
      });

      list.appendChild(row);
      list.appendChild(details);
    });
  });
}

/* Декорът — в края на списъка, отделно и без цени: не е продукт. */
function buildDecorList(style){
  const list = el('catList');
  const decor = style.decor || [];
  if(!decor.length) return;
  const heading = document.createElement('h4');
  heading.textContent = tr('Декор Dometria · без цена');
  list.appendChild(heading);
  decor.forEach(entry => {
    const row = document.createElement('button');
    row.className = 'row decor-row';
    row.dataset.node = entry.node;
    row.dataset.level = entry.level;
    const n = document.createElement('span');
    n.className = 'n';
    n.textContent = tr(entry.name);
    const s = document.createElement('span');
    s.className = 'shop';
    s.textContent = tr(entry.room || '') + ' · ' + ['', tr('мин.'), tr('станд.'), tr('премиум'), tr('лукс')][entry.level];
    row.append(n, s);
    row.addEventListener('click', () => {
      const piece = furnitureGroup.children.find(p => p.name === entry.node);
      if(piece && piece.visible) select(piece);
    });
    list.appendChild(row);
  });
}

function markCatalogueRow(node){
  document.querySelectorAll('.row').forEach(row =>
    row.classList.toggle('active', row.dataset.node === node));
}

/* ---------- избор ---------- */
const picker = new THREE.Raycaster();
const pointer = new THREE.Vector2();

function pieceAt(clientX, clientY){
  const rect = canvas.getBoundingClientRect();
  pointer.x = ((clientX - rect.left) / rect.width) * 2 - 1;
  pointer.y = -((clientY - rect.top) / rect.height) * 2 + 1;
  picker.setFromCamera(pointer, camera);
  const hit = picker.intersectObjects(furnitureGroup.children, true)[0];
  return hit ? (hit.object.userData.pieceRoot || hit.object) : null;
}

function select(piece){
  if(picked && picked !== piece && !captureDetail) setDetail(picked, 'auto');
  picked = piece;
  setDetail(piece, 0);
  selection.setFromObject(piece);
  selection.visible = !presenting;
  showProduct(piece.userData.entry);
  markCatalogueRow(piece.name);
  updateSwap(piece.userData.entry);
  syncRotation();
}

function deselect(){
  if(picked && !captureDetail) setDetail(picked, 'auto');
  picked = null;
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
    ? 'url("' + photo(product.image) + '")' : '';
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
        ? '<span class="thumb" style="background-image:url(&quot;' + photo(option.image) + '&quot;)"></span>'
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

/* ---------- местене ----------
   Предметът се влачи по водоравна равнина на своята височина. Оригиналното
   му положение стои в userData.home, затова „Върни по местата" е точно и
   не зависи от това колко пъти е местен. */
const dragPlane = new THREE.Plane();
const dragPoint = new THREE.Vector3();
const dragOffset = new THREE.Vector3();
let dragging = null, downAt = null;

const moveEnabled = () => el('t-move').checked && mode === 'orbit';

canvas.addEventListener('pointerdown', event => {
  downAt = {x: event.clientX, y: event.clientY};

  if(mode === 'walk'){
    look.dragging = true;
    capture(event.pointerId);
    // вграден браузър и киоск го забраняват — тогава се гледа с влачене
    if(!presenting) Promise.resolve(canvas.requestPointerLock?.()).catch(() => {});
    return;
  }
  if(!moveEnabled() || event.button !== 0) return;

  const piece = pieceAt(event.clientX, event.clientY);
  if(!piece) return;

  select(piece);
  dragging = piece;
  orbit.enabled = false;
  document.body.classList.add('dragging');
  capture(event.pointerId);

  dragPlane.setFromNormalAndCoplanarPoint(new THREE.Vector3(0, 1, 0), piece.position);
  if(picker.ray.intersectPlane(dragPlane, dragPoint)){
    dragOffset.copy(piece.position).sub(dragPoint);
  }else{
    dragOffset.set(0, 0, 0);
  }
});

canvas.addEventListener('pointermove', event => {
  if(mode === 'walk'){
    if(document.pointerLockElement === canvas || look.dragging){
      turn(event.movementX || 0, event.movementY || 0);
    }
    return;
  }
  if(!dragging) return;

  const rect = canvas.getBoundingClientRect();
  pointer.x = ((event.clientX - rect.left) / rect.width) * 2 - 1;
  pointer.y = -((event.clientY - rect.top) / rect.height) * 2 + 1;
  picker.setFromCamera(pointer, camera);
  if(picker.ray.intersectPlane(dragPlane, dragPoint)){
    dragging.position.copy(dragPoint).add(dragOffset);
    selection.setFromObject(dragging);
    renderer.shadowMap.needsUpdate = true;        // сянката върви с мебелта
  }
});

canvas.addEventListener('pointerup', event => {
  look.dragging = false;
  release(event.pointerId);

  if(dragging){
    dragging = null;
    orbit.enabled = mode === 'orbit';
    document.body.classList.remove('dragging');
    updateResetButton();
    followLamps();
    return;
  }

  if(!downAt) return;
  const moved = Math.hypot(event.clientX - downAt.x, event.clientY - downAt.y);
  downAt = null;
  if(moved > 5) return;                      // било е въртене на камерата

  const walkLocked = mode === 'walk' && document.pointerLockElement === canvas;
  const rect = canvas.getBoundingClientRect();
  const piece = walkLocked
    ? pieceAt(rect.left + rect.width / 2, rect.top + rect.height / 2)
    : pieceAt(event.clientX, event.clientY);
  piece ? select(piece) : deselect();
});

/* Завъртане на избрания предмет: по-лесно от влачене за ъгъл. */
addEventListener('keydown', event => {
  if(!picked || mode !== 'orbit' || event.target.closest?.('input, select, textarea')) return;
  if(event.code === 'KeyQ') rotatePicked(-15);
  else if(event.code === 'KeyE') rotatePicked(15);
});

/* Завъртане на избрания предмет — от картата му (плъзгач и стъпки) и от Q/E. Ъгълът е на 3D предмета:
   при „Върни по местата“ се връща към този от плана, а ръчното завъртане се пази с останалите промени. */
const degOf = piece => {
  const d = THREE.MathUtils.radToDeg(piece.rotation.y) % 360;
  return Math.round(d > 180 ? d - 360 : d < -180 ? d + 360 : d);
};
function syncRotation(){
  const box = el('productRotate');
  box.hidden = !picked || mode !== 'orbit';
  if(box.hidden) return;
  const d = degOf(picked);
  el('rotRange').value = d;
  el('rotValue').textContent = d + '°';
}
function rotatePicked(deg, absolute = false){
  if(!picked || mode !== 'orbit') return;
  picked.rotation.y = absolute ? THREE.MathUtils.degToRad(deg) : picked.rotation.y + THREE.MathUtils.degToRad(deg);
  selection.setFromObject(picked);
  renderer.shadowMap.needsUpdate = true;          // сянката върви с предмета
  followLamps();
  syncRotation();
  updateResetButton();
}
el('rotLeft').addEventListener('click', () => rotatePicked(-15));
el('rotRight').addEventListener('click', () => rotatePicked(15));
el('rotRange').addEventListener('input', event => rotatePicked(+event.target.value, true));

function updateResetButton(){
  const moved = movedCount(furnitureGroup);
  const button = el('resetAll');
  button.disabled = moved === 0;
  button.title = moved ? tr('Върни по местата ({брой})', {брой: moved}) : tr('Върни по местата');
  el('resetCount').hidden = !moved;
  el('resetCount').textContent = moved;
  saveEdits();
}

el('resetAll').addEventListener('click', () => {
  restoreHome(furnitureGroup);
  followLamps();
  if(picked) selection.setFromObject(picked);
  updateResetButton();
  syncRotation();
});

el('t-move').addEventListener('change', event => {
  document.body.classList.toggle('moving', event.target.checked);
  el('hint').innerHTML = event.target.checked
    ? tr('Влачи предмет, за да го местиш · завъртане — плъзгачът в картата му или <kbd>Q</kbd><kbd>E</kbd>')
    : tr('Плъзни — въртене · колело — мащаб · десен бутон — преместване');
});

/* ---------- режими ---------- */
let mode = 'orbit';

/* ---------- разрез (?cut=1.2) ----------
   Презентационен изглед: стените, стъклата, облицовката и завесите се
   режат на дадена височина — вижда се вътрешността на всяка стая отгоре.
   Срязаната стена отвътре е куха; гърбът ѝ се рисува плътно тъмен и
   отгоре се чете като сечение — както стените на чертежа, от който е
   построен моделът. Окаченото над разреза (горни шкафове, огледала,
   картини, аплици, полилеи) остава без стената си и се скрива.
   Светлината на лампите остава. */
let cutPlane = null;
let captureDetail = false;          // при заснемане — пълните модели
const CAP = new THREE.MeshBasicMaterial({color: 0x34312d, side: THREE.BackSide});
function setCut(height){
  height = height > 0.3 && height < (meta?.ceiling_m || 2.6) ? height : 0;
  const clip = height ? [new THREE.Plane(new THREE.Vector3(0, -1, 0), height)] : [];
  cutPlane = height || null;
  renderer.localClippingEnabled = !!height;
  CAP.clippingPlanes = clip;
  CAP.needsUpdate = true;
  const cutMaterial = material => {
    material.clippingPlanes = clip;
    material.needsUpdate = true;
  };
  [parts.walls, parts.cladding, parts.slats].filter(Boolean).forEach(node => {
    cutMaterial(node.material);
    let cap = node.getObjectByName('Сечение');
    if(!cap){
      cap = new THREE.Mesh(node.geometry, CAP);
      cap.name = 'Сечение';
      cap.raycast = () => {};
      node.add(cap);
    }
    cap.visible = !!height;
  });
  [parts.glass, parts.joinery, parts.cove, parts.strip, parts.island, parts.islandStrip,
   parts.islandSlats, parts.islandFelt, parts.ledLines].filter(Boolean)
    .forEach(node => cutMaterial(node.material));
  // плочките на банята — със стените (иначе над срязаната баня стърчеше кутия)
  (parts.bathTiles || []).forEach(({node}) => cutMaterial(node.material));
  furnitureGroup.children.forEach(piece => {
    const kind = piece.userData.entry?.category;
    if(kind === 'curtain' || kind === 'blind'){
      piece.traverse(node => {
        if(!node.isMesh) return;
        if(!node.userData.ownMaterial){ node.material = node.material.clone(); node.userData.ownMaterial = true; }
        cutMaterial(node.material);
      });
      return;
    }
    const box = new THREE.Box3().setFromObject(piece);
    if(height && box.min.y > 0.05 && box.max.y > height){
      piece.visible = false;
      piece.userData.cutHidden = true;
    }else if(piece.userData.cutHidden){
      piece.userData.cutHidden = false;
      piece.visible = decorShown(piece);
    }
  });
  if(!height) updateCeilingParts();      // луните пак само при разходка
  refreshWindowShadows();
  renderer.shadowMap.needsUpdate = true;
}

const {setMode, TOUR, startTour, captureQa, captureScrub, captureTour, captureShots, countTourRooms, tour, tourStep, nextFrames} = setupCapture({CAP, CAPTURE_Q, CUT_HEIGHT, EMBED, HERO_FOV, ORBIT_FOV, PARAMS, WALK_FOV, applyDusk, applyLook, applyTime, camera, canvas, deselect, draw, el, labelGroup, look, orbit, quality, refreshWindowShadows, renderer, scene, scheduleProbes, setCut, setTimeParams, settleProbes, showLux, switchStyle, tellParent, tr, updateCeilingParts, viewFor}, {
  get captureDetail(){ return captureDetail; }, set captureDetail(x){ captureDetail = x; },
  get currentStyle(){ return currentStyle; },
  get cutPlane(){ return cutPlane; }, set cutPlane(x){ cutPlane = x; },
  get exposureBias(){ return exposureBias; }, set exposureBias(x){ exposureBias = x; },
  get findCamera(){ return findCamera; },
  get furnitureGroup(){ return furnitureGroup; },
  get goToCamera(){ return goToCamera; },
  get meta(){ return meta; },
  get mode(){ return mode; }, set mode(x){ mode = x; },
  get modelBox(){ return modelBox; },
  get modelSphere(){ return modelSphere; },
  get night(){ return night; }, set night(x){ night = x; },
  get presets(){ return presets; },
  get probesDirty(){ return probesDirty; }, set probesDirty(x){ probesDirty = x; },
  get spawn(){ return spawn; },
  get t(){ return t; }, set t(x){ t = x; },
  get tod(){ return tod; },
  get walkFly(){ return walkFly; }, set walkFly(x){ walkFly = x; },
  get walkLens(){ return walkLens; },
  get world(){ return world; }
});
/* ---------- разходка ---------- */
function setWalkLens(lens){
  if(!WALK_LENSES.includes(lens)) return;
  walkLens = lens;
  document.querySelectorAll('#walkLens button, #pvLens button')
          .forEach(b => b.setAttribute('aria-pressed', String(Number(b.dataset.lens) === lens)));
  prefs.set(LENS_KEY, String(lens));
  if(mode === 'walk'){
    camera.userData.zoom = lens;
    camera.updateProjectionMatrix();
  }
}
['walkLens', 'pvLens'].forEach(id => el(id).addEventListener('click', event => {
  const button = event.target.closest('button[data-lens]');
  if(button) setWalkLens(Number(button.dataset.lens));
}));
document.querySelectorAll('#walkLens button, #pvLens button')
        .forEach(b => b.setAttribute('aria-pressed', String(Number(b.dataset.lens) === walkLens)));

const pressed = new Set();
addEventListener('keydown', e => pressed.add(e.code));
addEventListener('keyup', e => pressed.delete(e.code));
addEventListener('blur', () => pressed.clear());

const ray = new THREE.Raycaster();
const forward = new THREE.Vector3(), right = new THREE.Vector3(), step = new THREE.Vector3();

function blocked(from, direction, distance){
  if(!colliders.length) return false;
  ray.set(from, direction);
  ray.far = distance + BODY_RADIUS;
  return ray.intersectObjects(colliders, true).length > 0;
}

function moveWalker(delta){
  const speed = (pressed.has('ShiftLeft') || pressed.has('ShiftRight') ? RUN_SPEED : WALK_SPEED) * delta;
  let ahead = 0, side = 0;
  if(pressed.has('KeyW') || pressed.has('ArrowUp'))    ahead += 1;
  if(pressed.has('KeyS') || pressed.has('ArrowDown'))  ahead -= 1;
  if(pressed.has('KeyD') || (!presenting && pressed.has('ArrowRight'))) side  += 1;
  if(pressed.has('KeyA') || (!presenting && pressed.has('ArrowLeft')))  side  -= 1;
  if(!ahead && !side) return;

  camera.getWorldDirection(forward);
  forward.y = 0;
  forward.normalize();
  right.crossVectors(forward, camera.up).normalize();
  step.set(0, 0, 0).addScaledVector(forward, ahead).addScaledVector(right, side);
  if(step.lengthSq() === 0) return;
  step.normalize().multiplyScalar(speed);

  const from = camera.position.clone();
  for(const axis of ['x', 'z']){
    if(Math.abs(step[axis]) < 1e-6) continue;
    const direction = new THREE.Vector3();
    direction[axis] = Math.sign(step[axis]);
    if(!blocked(from, direction, Math.abs(step[axis]))) camera.position[axis] += step[axis];
  }
  camera.position.y = EYE_HEIGHT;
}

/* ---------- изгледи, слоеве, материали ---------- */
/* ---------- камери на стаите ----------
   Изчислени от плана (`core.build3d.стайни_камери`): от вратата към
   стаята, на височината на фотограф. Отвеждат в разходка — там е таванът. */
function goToCamera(cam, animate = false){
  if(!cam) return;
  if(mode !== 'walk'){ setMode('walk'); animate = false; }
  const dx = cam.target[0] - cam.position[0], dy = cam.target[1] - cam.position[1],
        dz = cam.target[2] - cam.position[2];
  const goal = {position: new THREE.Vector3(...cam.position), yaw: Math.atan2(-dx, -dz),
                pitch: Math.atan2(dy, Math.hypot(dx, dz)), hfov: cam.hfov || 0, shift: cam.shift || 0};
  currentCamera = cam;
  exposureBias = cam.kind === 'balcony' ? 0.72 : 1;
  setTimeParams(tod);
  if(animate && !CAPTURE && !matchMedia('(prefers-reduced-motion: reduce)').matches){
    // по-късия път около оста — иначе от 350° до 10° се върти през целия кръг
    let yaw = goal.yaw;
    while(yaw - look.yaw > Math.PI) yaw -= 2 * Math.PI;
    while(yaw - look.yaw < -Math.PI) yaw += 2 * Math.PI;
    walkFly = {k: 0, from: {position: camera.position.clone(), yaw: look.yaw, pitch: look.pitch,
                            hfov: camera.userData.hfov || hfovOf(camera), shift: camera.userData.shift || 0},
               to: {...goal, yaw, hfov: goal.hfov || hfovOf(camera)}};
    return;
  }
  walkFly = null;
  camera.position.copy(goal.position);
  look.yaw = goal.yaw;
  look.pitch = goal.pitch;
  camera.userData.hfov = goal.hfov;
  camera.userData.shift = goal.shift;
  if(!goal.hfov) camera.fov = WALK_FOV;
  camera.updateProjectionMatrix();
  applyLook();
}
let currentCamera = null, walkFly = null;
const WALK_FLY_SECONDS = 0.9;
const hfovOf = cam => THREE.MathUtils.radToDeg(
  2 * Math.atan(Math.tan(THREE.MathUtils.degToRad(cam.fov) / 2) * cam.aspect));
function stepWalkFly(delta){
  if(!walkFly) return false;
  walkFly.k = Math.min(1, walkFly.k + delta / WALK_FLY_SECONDS);
  const e = easeInOut(walkFly.k), a = walkFly.from, b = walkFly.to;
  camera.position.lerpVectors(a.position, b.position, e);
  look.yaw = a.yaw + (b.yaw - a.yaw) * e;
  look.pitch = a.pitch + (b.pitch - a.pitch) * e;
  camera.userData.hfov = a.hfov + (b.hfov - a.hfov) * e;
  camera.userData.shift = a.shift + (b.shift - a.shift) * e;
  camera.updateProjectionMatrix();
  applyLook();
  if(walkFly.k >= 1){
    if(!b.hfov) camera.userData.hfov = 0;
    walkFly = null;
  }
  return true;
}
const findCamera = key => (meta?.cameras || []).find(c => c.id === key || c.kind === key);

function buildCameraPicker(){
  const select = el('roomCamera');
  (meta.cameras || []).forEach(cam => {
    const option = document.createElement('option');
    option.value = cam.id;
    option.textContent = tr(cam.name);
    select.appendChild(option);
  });
  select.hidden = !(meta.cameras || []).length;
  select.addEventListener('change', e => { goToCamera(findCamera(e.target.value), true); e.target.value = ''; });
}

el('views').addEventListener('click', event => {
  const button = event.target.closest('button.view');
  if(!button || !presets[button.dataset.view]) return;
  document.querySelectorAll('button.view')
          .forEach(b => b.setAttribute('aria-pressed', String(b === button)));
  flyTo(...viewFor(presets[button.dataset.view]));
});

const bind = (id, apply) => el(id).addEventListener('change', e => apply(e.target.checked));
bind('t-glass', on => { if(parts.glass) parts.glass.visible = on; });
bind('t-labels', on => { labelGroup.visible = on && mode === 'orbit'; });
bind('t-cut', on => {
  if(on && mode === 'walk') setMode('orbit');
  setCut(on ? CUT_HEIGHT : 0);
});
bind('t-furniture', on => {
  furnitureGroup.visible = on;
  splashGroup.visible = on;
  if(!on) deselect();
});

const WALL_COLOURS = ['#d6d2cb', '#efece6', '#c9cec4', '#b9a89a', '#8f9a8c', '#6b705c'];

/* Стилът избира тона на стените и на дъба: модерният е топло сиво-бежово
   с натурален дъб, скандинавският — почти бяло с избелен дъб, класическият
   — кремаво с топъл, по-тъмен дъб. Архитектурата не се мени. */
const STYLE_WALL = {modern: '#dcd6cd', nordic: '#efede8', classic: '#e8dfcf'};
// дъбът по стила: модерен — естествен светъл (не оранжев), скандинавски — с бяло
// масло, класически — опушен; както в днешните проекти с „топъл минимализъм“
const STYLE_OAK = {modern: [0.74, 0.62, 0.47], nordic: [0.85, 0.77, 0.64], classic: [0.50, 0.36, 0.25]};
const BASE_OAK = [0.71, 0.58, 0.42];    // средният тон на текстурата (tools/make_textures.ДЪБ_ЕСТЕСТВЕН)
const STYLE_FLOOR = {modern: 'parquet', nordic: 'parquet', classic: 'herring'};
let wallChosen = false, floorChosen = false;

function floorTint(kind){
  if(kind !== 'parquet' && kind !== 'herring') return new THREE.Color(1, 1, 1);
  const target = new THREE.Color().setRGB(...(STYLE_OAK[currentStyle] || STYLE_OAK.modern),
                                          THREE.SRGBColorSpace);
  const base = new THREE.Color().setRGB(...BASE_OAK, THREE.SRGBColorSpace);
  return new THREE.Color(target.r / base.r, target.g / base.g, target.b / base.b);
}

function paintWalls(hex, chosen = true){
  if(chosen) wallChosen = true;
  if(parts.walls) parts.walls.material.color.set(hex);
  scheduleProbes();
  document.querySelectorAll('.swatch')
          .forEach(s => s.setAttribute('aria-pressed', String(s.dataset.hex === hex)));
  el('wallColor').value = hex;
}

/* Сухите стаи получават избраната настилка, мокрите — гранитогрес (или
   избраното, ако е плочка или камък). Без покритие — навсякъде плочата. */
const WET_OK = new Set(['tiles', 'terrazzo', 'concrete', 'none', 'calacatta-gloss', 'calacatta-satin']);
// мокрите помещения по стила: модерен — сив Calacatta с гланц, класически — бял
// Calacatta сатен, скандинавски — матов гранитогрес; кухнята лъщи като в проектите
const STYLE_WET = {modern: 'calacatta-gloss', classic: 'calacatta-satin', nordic: 'tiles'};
// и за модели, построени преди мраморните настилки (model.json без тях)
const FLOOR_DEFAULTS = {
  'calacatta-gloss': {texture: 'marble-120x60', look: 'marble', finish: 'gloss', colour: '#8f8e8b'},
  'calacatta-satin': {texture: 'marble-120x60', look: 'marble', finish: 'satin', colour: '#ece8e1'},
};
const floorEntry = id => (meta.floors || []).find(f => f.id === id) || FLOOR_DEFAULTS[id];
const textureOf = id => floorEntry(id)?.texture || id;
// колко лъщи: гланцът е почти огледален, сатенът — мек отблясък, матът и дървото — не
const ROUGH = {gloss: 0.32, satin: 0.72, matte: 1.2};
function setFloor(id){
  if(parts.roomFloors?.length){
    const cache = new Map();
    const textureFor = kind => {
      if(!cache.has(kind)) cache.set(kind, makeFloorTextureMeters(kind));
      return cache.get(kind);
    };
    parts.roomFloors.forEach(({node, wet, room}) => {
      if(meta.bath?.[room]) return;          // банята — с плочките на стила (dressBath)
      const kind = wet && !WET_OK.has(id) ? (STYLE_WET[currentStyle] || 'tiles') : id;
      const material = node.material;
      if(!material.map?.userData?.shared) material.map?.dispose();
      // Паркетът и гранитогресът са от генерираните текстури: цвят, релеф на
      // фугите и грапавост. Останалите се рисуват в <canvas>.
      const maps = floorMaps(textureOf(kind));
      const entry = floorEntry(kind);
      if(maps){
        [maps.map, maps.rh].forEach(t => {
          t.repeat.set(1 / maps.meters, 1 / maps.meters);
          t.userData.shared = true;
        });
        material.map = maps.map;
        material.bumpMap = maps.rh;
        material.bumpScale = 2.0;
        material.roughnessMap = maps.rh;
        // лакиран с мат лак: отблясъкът на слънцето е мек, не огледален;
        // плочките — по повърхността на продукта (гланц, сатен, мат)
        material.roughness = ROUGH[entry?.finish] ?? (kind === 'tiles' ? 1.1 : 1.25);
        if(entry?.look === 'marble') material.color.set(entry.colour || '#ffffff');
        else material.color.copy(floorTint(kind));
        material.userData.finish = entry?.finish || (kind === 'parquet' || kind === 'herring' ? 'wood' : 'matte');
      }else{
        material.map = textureFor(kind);
        material.bumpMap = material.roughnessMap = null;
        material.color.set(material.map ? 0xffffff : 0xb8b3ac);
        material.roughness = kind === 'tiles' || kind === 'terrazzo' ? 0.45 : 0.72;
      }
      material.needsUpdate = true;
    });
    showFloorInfo(id);
    dressBath();
    scheduleProbes();
    return;
  }
  if(parts.slab){
    const material = parts.slab.material;
    const previous = material.map;
    material.map = makeFloorTexture(id, floorSize);
    material.color.set(material.map ? 0xffffff : 0xb0aca6);
    material.needsUpdate = true;
    previous?.dispose();
  }
  showFloorInfo(id);
}

/* Банята е облицована: една плочка за стените и една за пода — по стила
   (data/materials.json → bath). Текстурата е светла и носи фугите, жилката
   и грапавостта; цветът е на продукта. UV е в метри, плочата — в истински
   размер. */
function dressTile(material, tile, wall){
  const maps = tile && floorMaps(tile.texture);
  if(!maps){ material.map = null; material.color.set(tile?.colour || 0xe6e2dc); return; }
  // по стената: v на glTF е 1 − височината (trimesh обръща v), затова
  // отместване −1 оборот — първият ред плочки стъпва на пода, не на 1 м
  const [map, rh] = [maps.map, maps.rh].map(t => {
    const own = wall ? t.clone() : t;
    own.repeat.set(1 / maps.meters, 1 / maps.meters);
    if(wall) own.offset.set(0, -1 / maps.meters);
    own.userData.shared = !wall;
    return own;
  });
  if(!material.map?.userData?.shared) material.map?.dispose();
  material.map = map;
  material.bumpMap = rh;
  material.bumpScale = wall ? 1.2 : 1.6;
  material.roughnessMap = rh;
  // по продукта: гланц — почти огледален, сатен — мек отблясък, мат — без
  material.roughness = ROUGH[tile.finish] ?? (tile.look === 'marble' ? 0.9 : 1.2);
  material.userData.finish = tile.finish || 'matte';
  material.color.set(tile.colour || '#ffffff');
  material.needsUpdate = true;
}
/* Гърбът на кухнята (meta.styles[стил].backsplash): участъци по стената зад
   плота, от горния ръб на плота до горните шкафове. UV — в метри, v = 1 − h
   като при стените от trimesh, за да стъпи `dressTile` на същите редове. */
function buildBacksplash(){
  splashGroup.children.forEach(m => { m.geometry.dispose(); m.material.map?.dispose(); m.material.dispose(); });
  splashGroup.clear();
  parts.backsplash = [];
  const splash = meta?.styles?.[currentStyle]?.backsplash;
  if(!splash?.panels?.length || !splash.tile) return;
  const material = new THREE.MeshStandardMaterial({color: splash.tile.colour || '#ffffff'});
  splash.panels.forEach(({room, a, b, inward, bottom, top}) => {
    const length = Math.hypot(b[0] - a[0], b[1] - a[1]);
    const position = [a[0], bottom, a[1], b[0], bottom, b[1], b[0], top, b[1], a[0], top, a[1]];
    const uv = [0, 1 - bottom, length, 1 - bottom, length, 1 - top, 0, 1 - top];
    const geometry = new THREE.BufferGeometry();
    geometry.setAttribute('position', new THREE.Float32BufferAttribute(position, 3));
    geometry.setAttribute('uv', new THREE.Float32BufferAttribute(uv, 2));
    geometry.setAttribute('normal', new THREE.Float32BufferAttribute(Array(4).fill([inward[0], 0, inward[1]]).flat(), 3));
    // лицето — към стаята: обходът се обръща, ако гледа към стената
    const facing = (b[0] - a[0]) * inward[1] - (b[1] - a[1]) * inward[0];
    geometry.setIndex(facing > 0 ? [0, 1, 2, 0, 2, 3] : [0, 2, 1, 0, 3, 2]);
    const node = new THREE.Mesh(geometry, material.clone());
    node.receiveShadow = true;
    dressTile(node.material, splash.tile, true);
    splashGroup.add(node);
    parts.backsplash.push({node, room});
  });
  material.dispose();
}

function dressBath(){
  const bath = meta?.bath;
  if(!bath) return;
  (parts.bathTiles || []).forEach(({node, room}) =>
    dressTile(node.material, bath[room]?.styles?.[currentStyle]?.wall, true));
  (parts.roomFloors || []).forEach(({node, room}) => {
    if(bath[room]) dressTile(node.material, bath[room].styles?.[currentStyle]?.floor, false);
  });
  showBathInfo();
  scheduleProbes();
}
function showBathInfo(){
  const rooms = Object.entries(meta?.bath || {});
  el('bathField').hidden = !rooms.length && !meta?.styles?.[currentStyle]?.backsplash?.panels?.length;
  const line = (label, tile) => {
    if(!tile) return '';
    const p = tile.product;
    const cost = p ? ' — <b>' + money(p.total) + ' ' + p.symbol + '</b> (' + tr('{площ} м² + 10 % резерв', {площ: money(tile.area_m2)}) + ')' : '';
    const link = p ? ' · <a href="' + p.url + '" target="_blank" rel="noopener noreferrer">' + p.shop + '</a>' : '';
    return label + ': ' + tr(tile.name) + cost + link + '<br>';
  };
  const splash = meta?.styles?.[currentStyle]?.backsplash;
  el('bathInfo').innerHTML = rooms.map(([, b]) => {
    const s = b.styles?.[currentStyle] || {};
    return line(tr('Стени'), s.wall) + line(tr('Под'), s.floor);
  }).join('') + line(tr('Гръб на кухнята'), splash?.panels?.length ? splash.tile : null);
}

/* Настилката се купува на квадратен метър, затова цената ѝ се умножава по
   площта, разпозната от плана — числото е за този апартамент, не общо. */
function showFloorInfo(id){
  const floor = (meta.floors || []).find(f => f.id === id);
  const host = el('floorInfo');
  if(!floor){ host.textContent = ''; return; }

  const product = floor.product;
  if(!product){
    host.innerHTML = '<span class="spec">' + tr(floor.note || floor.spec || '') + '</span>';
    return;
  }
  const rate = money(product.price_per_m2);
  const total = money(product.total);
  host.innerHTML =
    '<b>' + total + ' ' + product.symbol + '</b>' +
    rate + ' ' + product.symbol + '/' + tr('м²') + ' × ' + money(meta.total_area_m2) + ' ' + tr('м²') + '<br>' +
    (floor.spec ? '<span class="spec">' + tr(floor.spec) + '</span><br>' : '') +
    '<a href="' + product.url + '" target="_blank" rel="noopener noreferrer">' +
    product.name + ' · ' + product.shop + '</a>' +
    (product.checked_on ? '<br><span class="spec">' + tr('цена към {дата}', {дата: product.checked_on}) + '</span>' : '');
}

/* Облицовката е слой върху най-дългия чист участък от стената на всяка
   стая — точно както се лепи ламперия. Геометрията е изнесена винаги:
   тук само се показва или скрива, защото кое покритие е избрано е
   решение на гледащия, а не на модела.

   Летвите вървят само с ламперията. При плочи се вижда самата
   плоскост, а „само боя" скрива и двете. */
function setCladding(id){
  const finish = (meta.walls || []).find(w => w.id === id);
  const kind = finish ? finish.kind : 'paint';
  const colour = (finish && finish.colour) || '#8a8378';
  if(parts.cladding){
    parts.cladding.visible = kind !== 'paint';
    parts.cladding.material = parts.cladding.material.clone();
    // зад ламелите — тъмен акустичен филц, както при днешните ламелни панели;
    // само той получава сиянието на LED профила
    parts.cladding.material.color.set(kind === 'slats' ? '#1f1d1b' : colour);
    if(kind === 'slats'){
      parts.cladding.material.roughness = 1.0;
      dressSlats(parts.cladding.material, {top: meta.ceiling_m, wood: false});
    }
  }
  if(parts.slats){
    parts.slats.visible = kind === 'slats';
    parts.slats.material = parts.slats.material.clone();
    parts.slats.material.color.set(colour);
    parts.slats.material.roughness = 0.62;              // дъб с масло — мек отблясък
    dressSlats(parts.slats.material, {top: meta.ceiling_m});
  }
  showCladdingInfo(id);
  scheduleProbes();
}

/* По-тъмен тон за дъното между летвите — оттам идва сянката, която
   прави ламелите ламели, а не нарисувани райета. */
function shade(hex, factor){
  const n = parseInt(hex.slice(1), 16);
  const rgb = [(n >> 16) & 255, (n >> 8) & 255, n & 255]
    .map(v => Math.max(0, Math.round(v * factor)));
  return '#' + rgb.map(v => v.toString(16).padStart(2, '0')).join('');
}

function showCladdingInfo(id){
  const finish = (meta.walls || []).find(w => w.id === id);
  const host = el('claddingInfo');
  if(!finish){ host.textContent = ''; return; }
  const product = finish.product;
  if(!product){
    host.innerHTML = '<span class="spec">' + tr(finish.note || finish.spec || '') + '</span>';
    return;
  }
  const rate = money(product.price_per_m2);
  host.innerHTML =
    '<b>' + money(product.total) + ' ' + product.symbol + '</b>' +
    rate + ' ' + product.symbol + '/' + tr('м²') + ' × ' + money(meta.cladding_area_m2 || 0) + ' ' + tr('м²') + '<br>' +
    (finish.spec ? '<span class="spec">' + tr(finish.spec) + '</span><br>' : '') +
    '<a href="' + product.url + '" target="_blank" rel="noopener noreferrer">' +
    product.name + ' · ' + product.shop + '</a>' +
    (product.checked_on ? '<br><span class="spec">' + tr('цена към {дата}', {дата: product.checked_on}) + '</span>' : '');
}

function buildCladdingPanel(){
  const select = el('claddingSelect');
  const списък = meta.walls || [];
  if(!списък.length){
    select.closest('.field').style.display = 'none';
    return;
  }
  списък.forEach(finish => {
    const option = document.createElement('option');
    option.value = finish.id;
    option.textContent = tr(finish.name);
    select.appendChild(option);
  });
  /* Тръгва с ламелите: заради тях е цялата работа. */
  const начало = списък.find(w => w.kind === 'slats') || списък[0];
  select.value = начало.id;
  cards(el('claddingCards'), select, списък.map(finish => ({
    id: finish.id, name: tr(finish.name), image: claddingThumb(finish),
    price: finish.product ? `${money(finish.product.total)} ${finish.product.symbol}` : tr('само боя')})),
    id => setCladding(id));
  setCladding(начало.id);
  select.addEventListener('change', e => setCladding(e.target.value));
}

/* Изборът като карти: картина на материала, име, цена за този апартамент.
   Скритият <select> остава източникът — картите само го сменят. */
function cards(host, select, options, apply){
  host.textContent = '';
  const mark = () => host.querySelectorAll('.opt')
    .forEach(b => b.setAttribute('aria-pressed', String(b.dataset.id === select.value)));
  options.forEach(option => {
    const button = document.createElement('button');
    button.className = 'opt';
    button.dataset.id = option.id;
    button.title = option.name;
    const th = document.createElement('span');
    th.className = 'th';
    if(option.image) th.style.background = option.image;
    const nm = document.createElement('span');
    nm.className = 'nm';
    nm.textContent = option.name;
    const pr = document.createElement('span');
    pr.className = 'pr';
    pr.textContent = option.price;
    button.append(th, nm, pr);
    button.addEventListener('click', () => { select.value = option.id; mark(); apply(option.id); });
    host.appendChild(button);
  });
  select.addEventListener('change', mark);
  mark();
}

/* Картината на настилката — от същата текстура, която се слага на пода. */
function floorThumb(id){
  // готовата мостра от сървъра; цялата текстура се тегли само за положения под
  const thumb = floorThumbUrl(textureOf(id));
  if(thumb) return `center/cover url("${thumb}")`;
  const texture = makeFloorTextureMeters(id);
  const image = texture?.image;
  if(image?.width){
    // мостра за картичка — 200 px, не цялата текстура в JPEG (беше секунди)
    const k = 200 / Math.max(image.width, image.height);
    const small = document.createElement('canvas');
    small.width = Math.max(1, Math.round(image.width * k));
    small.height = Math.max(1, Math.round(image.height * k));
    small.getContext('2d').drawImage(image, 0, 0, small.width, small.height);
    return `center/cover url("${small.toDataURL('image/jpeg', 0.8)}")`;
  }
  return '#cfcac2';
}
function claddingThumb(finish){
  const colour = finish.colour || '#d6d2cb';
  if(finish.kind === 'slats'){
    const dark = shade(colour, 0.55);
    return `repeating-linear-gradient(90deg, ${colour} 0 7px, ${dark} 7px 9px)`;
  }
  if(finish.kind === 'paint') return 'linear-gradient(135deg, #e7e3dc, #cfc9c0)';
  return colour;
}

function buildMaterialPanel(){
  buildCladdingPanel();
  const swatches = el('wallSwatches');
  WALL_COLOURS.forEach(hex => {
    const button = document.createElement('button');
    button.className = 'swatch';
    button.style.background = hex;
    button.dataset.hex = hex;
    button.title = hex;
    button.setAttribute('aria-pressed', 'false');
    button.addEventListener('click', () => paintWalls(hex));
    swatches.insertBefore(button, el('wallColor'));
  });
  paintWalls(WALL_COLOURS[0], false);

  /* Списъкът идва от каталога на материалите, но се показват само тези, за
     които има нарисувана настилка — иначе изборът нямаше да променя нищо. */
  const painters = new Set(FLOORS.map(f => f.id));
  const select = el('floorSelect');
  const floors = (meta.floors || []).filter(f => painters.has(f.id));
  (floors.length ? floors : FLOORS).forEach(floor => {
    const option = document.createElement('option');
    option.value = floor.id;
    option.textContent = tr(floor.name);
    select.appendChild(option);
  });
  // по подразбиране — паркет, ако го има: апартамент без под изглежда недовършен
  if([...select.options].some(o => o.value === 'parquet')) select.value = 'parquet';
  cards(el('floorCards'), select, (floors.length ? floors : FLOORS).map(floor => ({
    id: floor.id, name: tr(floor.name), image: floorThumb(floor.id),
    price: floor.product ? `${money(floor.product.total)} ${floor.product.symbol}` : tr('без цена')})),
    id => { floorChosen = true; setFloor(id); });
  setFloor(select.value);
  select.addEventListener('change', e => { floorChosen = true; setFloor(e.target.value); });
  el('wallColor').addEventListener('input', e => paintWalls(e.target.value));
}

function buildCeilingPanel(){
  const select = el('ceilingSelect');
  const ceilings = meta.ceilings || [];
  ceilings.forEach(c => {
    const option = document.createElement('option');
    option.value = c.id;
    option.textContent = tr(c.name) + (c.total_eur ? ` · ${money(c.total_eur)} €` : '');
    select.appendChild(option);
  });
  // картите: таванът с LED — със светлата ивица на нишата, гладкият — равен
  cards(el('ceilingCards'), select, ceilings.map(c => ({
    id: c.id, name: tr(c.name),
    image: c.id === 'cove' ? 'linear-gradient(#f1eee8 0 46%,#ffe6b8 52%,#fff4dc 58%,#ebe7e0 70%)'
         : c.id === 'bare' ? 'linear-gradient(#cfcac2,#bdb7ae)' : 'linear-gradient(#f4f2ee,#e7e3dc)',
    price: c.total_eur ? `${money(c.total_eur)} €` : tr('без доплащане')})), id => setCeiling(id));
  select.addEventListener('change', e => setCeiling(e.target.value));
  el('t-heatmap').addEventListener('change', showLux);
  const asked = new URLSearchParams(location.search).get('ceiling');
  const first = ceilings.find(c => c.id === asked) || ceilings.find(c => c.id === 'cove') || ceilings[0];
  if(first) setCeiling(first.id);
  const time = new URLSearchParams(location.search).get('time');
  if(time === 'night' || time === 'dusk') night = true;
  if(time === 'dusk') dusk = true;
}

/* ---------- визуализация ----------
   Режимът за гледане: апартаментът на цял екран, само най-нужното отгоре
   и отдолу, камерите на фотограф една след друга. Всичко останало —
   мебелите, цените, избора с мишката — работи както в редактирането. */
let presenting = false, shotIndex = 0, shots = [];
const SHOT_NAMES = {hero: tr('Общ план'), living: tr('Дневна'), kitchen: tr('Кухня'), bedroom: tr('Спалня'),
                    bath: tr('Баня'), balcony: tr('Балкон')};

function presentationShots(){
  const list = ['hero', 'living', 'kitchen', 'bedroom', 'bath', 'balcony']
    .map(kind => (meta.cameras || []).find(c => c.kind === kind))
    .filter(Boolean)
    .map(cam => ({cam, name: SHOT_NAMES[cam.kind] || tr(cam.name)}));
  list.push({top: true, name: tr('Отгоре')});
  return list;
}

function buildPresentation(){
  shots = presentationShots();
  const host = el('pvCams');
  host.textContent = '';
  shots.forEach((shot, index) => {
    const button = document.createElement('button');
    button.setAttribute('role', 'tab');
    button.textContent = shot.name;
    button.addEventListener('click', () => goShot(index));
    host.appendChild(button);
  });
  const styles = el('pvStyles');
  styles.textContent = '';
  Object.keys(meta.styles || {}).forEach(name => {
    const button = document.createElement('button');
    button.dataset.style = name;
    button.textContent = STYLE_NAMES[name] || name;
    button.setAttribute('aria-pressed', String(name === currentStyle));
    button.addEventListener('click', () => switchStyle(name));
    styles.appendChild(button);
  });
  el('pvTitle').textContent = meta.name || '';
}

/* Смяната на кадъра без прелитане (отгоре → в стаята) е затъмняване:
   последният кадър остава като картина над сцената и се разтапя. */
function crossfade(ms = 480){
  if(CAPTURE) return () => {};
  draw();
  const snap = document.createElement('canvas');
  snap.width = canvas.width;
  snap.height = canvas.height;
  try{ snap.getContext('2d').drawImage(canvas, 0, 0); }catch{ return () => {}; }
  snap.className = 'fade';
  stage.insertBefore(snap, el('labels'));
  return () => {
    draw();
    snap.style.transition = `opacity ${ms}ms ease`;
    requestAnimationFrame(() => { snap.style.opacity = '0'; });
    setTimeout(() => snap.remove(), ms + 80);
  };
}

function goShot(index, animate = true){
  if(!shots.length) return;
  shotIndex = (index + shots.length) % shots.length;
  const shot = shots[shotIndex];
  document.querySelectorAll('#pvCams button')
          .forEach((b, i) => b.setAttribute('aria-selected', String(i === shotIndex)));
  deselect();
  if(shot.top){
    const reveal = crossfade();
    if(mode !== 'orbit') setMode('orbit');
    const [position, target] = viewFor(presets.hero);
    camera.position.copy(position);
    orbit.target.copy(target);
    orbit.update();
    t = 1;
    setCut(CUT_HEIGHT);
    el('t-cut').checked = true;
    labelGroup.visible = false;
    reveal();
    return;
  }
  if(mode === 'walk' && animate){
    goToCamera(shot.cam, true);
    return;
  }
  const reveal = crossfade();
  goToCamera(shot.cam);
  labelGroup.visible = false;
  reveal();
}

/* Демото, отворено от сайта (`?present=1` — „Отвори демото“): „Изход“ връща
   в сайта, на страницата, от която е дошъл човекът (иначе на началната).
   Esc и „Редактиране“ водят в огледа както досега — оттам нататък и
   „Изход“ на наново пуснатата презентация връща в огледа. */
let presentFromSite = PARAMS.get('present') === '1' && /^\/demo\//.test(location.pathname)
                      && window.top === window && !EMBED && !CAPTURE;
const EXIT_TITLE = el('pvExit').title;
if(presentFromSite) el('pvExit').title = tr('Обратно към сайта');
function leaveToSite(){
  let sameSite = false;
  try{ sameSite = !!document.referrer && new URL(document.referrer).origin === location.origin; }catch{ /* без адрес */ }
  if(sameSite && history.length > 1) history.back();
  else location.assign('/');
}
function setPresent(on){
  if(on === presenting || !meta) return;
  if(!on && presentFromSite){ presentFromSite = false; el('pvExit').title = EXIT_TITLE; }
  presenting = on;
  document.body.classList.toggle('present', on);
  el('pv').hidden = !on;
  document.querySelectorAll('#viewMode button')
          .forEach(b => b.setAttribute('aria-pressed', String((b.dataset.present === '1') === on)));
  const url = new URL(location.href);
  if(on) url.searchParams.set('present', '1'); else url.searchParams.delete('present');
  history.replaceState(null, '', url);
  if(on){
    if(el('t-move').checked){ el('t-move').checked = false; el('t-move').dispatchEvent(new Event('change')); }
    buildPresentation();
    goShot(0, false);
  }else{
    const reveal = crossfade();
    if(document.pointerLockElement === canvas) document.exitPointerLock();
    setMode('orbit');
    const [position, target] = viewFor(presets.hero);
    camera.position.copy(position);
    orbit.target.copy(target);
    orbit.update();
    setCut(0);
    el('t-cut').checked = false;
    labelGroup.visible = el('t-labels').checked;
    document.querySelectorAll('button.view')
            .forEach(b => b.setAttribute('aria-pressed', String(b.dataset.view === 'hero')));
    reveal();
  }
  resize();
}

el('viewMode').addEventListener('click', event => {
  const button = event.target.closest('button[data-present]');
  if(button) setPresent(button.dataset.present === '1');
});
el('pvExit').addEventListener('click', () => (presentFromSite ? leaveToSite() : setPresent(false)));
el('pvPrev').addEventListener('click', () => goShot(shotIndex - 1));
el('pvNext').addEventListener('click', () => goShot(shotIndex + 1));
document.querySelectorAll('.pv-time').forEach(button =>
  button.addEventListener('click', () => changeTime(button.dataset.time === 'night')));
addEventListener('keydown', event => {
  if(!presenting || event.target.closest?.('input, select, textarea')) return;
  if(event.code === 'ArrowRight'){ goShot(shotIndex + 1); event.preventDefault(); }
  else if(event.code === 'ArrowLeft'){ goShot(shotIndex - 1); event.preventDefault(); }
  else if(event.code === 'Escape' && document.pointerLockElement !== canvas) setPresent(false);
});

/* ---------- кадър ---------- */
/* Смяна на профила по време на огледа (viewer/quality.js): слънцето,
   прозорците и наборът лампи се пренастройват, шейдърите се превеждат
   предварително — без замръзване на първия кадър. */
function applyProfile(profile, reason){
  if(key.shadow.mapSize.x !== profile.sunShadow){
    key.shadow.map?.dispose(); key.shadow.map = null;
    key.shadow.mapSize.set(profile.sunShadow, profile.sunShadow);
    key.shadow.needsUpdate = true;
  }
  Object.assign(POOL_SHADOWS, profile.lampShadows);
  if(meta) lightTheWindows();
  setTimeParams(tod);
  renderer.shadowMap.needsUpdate = true;
  if(reason) console.info(`Огледът: ${reason} на кадър — профил ${profile.name}`);
  precompile();
}

// ?perf=1 — числата на кадъра в ъгъла; само на екрана, нищо не се праща
const perfPanel = PARAMS.get('perf') === '1' && !CAPTURE ? new PerfPanel(renderer, quality, () => {
  let lights = 0, shadows = 0;
  scene.traverseVisible(o => { if(o.isLight){ lights++; if(o.castShadow && o.shadow) shadows++; } });
  return {lights, shadows};
}) : null;

function tick(){
  clock.update();
  const raw = clock.getDelta();
  const delta = Math.min(raw, 0.1);   // след дълга пауза delta е огромна
  if(perfPanel){ perfPanel.frameStart(); perfPanel.update(performance.now()); }
  // зареждането и превеждането на шейдърите не са бавна видеокарта
  if(!compiling && meta && loadingEl.style.display === 'none') quality.sample(raw);
  lampClock += delta;
  if(lampClock > 0.3){
    lampClock = 0;
    if(lampGroup.visible) assignLamps();
    if(windowLights.visible) assignWindows();
  }
  stepTime(delta);
  stepProbes(delta);
  if(tour.on){
    if(tour.paused) return;
    tourStep(delta);
    draw();
    return;
  }
  if(mode === 'walk'){
    if(!stepWalkFly(delta)) moveWalker(delta);
  }else{
    if(t < 1){
      t = Math.min(1, t + delta / FLY_SECONDS);
      const k = easeInOut(t);
      camera.position.lerpVectors(fromPos, toPos, k);
      orbit.target.lerpVectors(fromTarget, toTarget, k);
    }
    orbit.update();
  }
  draw();
  labelRenderer.render(scene, camera);
}

setupReport({CAPTURE, PARAMS, applyLook, camera, draw, el, findCamera, furniturePieces, goToCamera, look, nextFrames, orbit, renderer, setMode, settleProbes, tr, viewFor}, {
  get currentCamera(){ return currentCamera; }, set currentCamera(x){ currentCamera = x; },
  get currentStyle(){ return currentStyle; },
  get mode(){ return mode; },
  get presets(){ return presets; },
  get t(){ return t; }, set t(x){ t = x; },
  get world(){ return world; }
});
const {wait} = setupHelp({CAPTURE, PARAMS, closePops, closeShop, deselect, dock, el, esc, furniturePieces, loadingEl, openShop, select, setPresent, setSide, shop, tr}, {
  get AI_ASKED(){ return AI_ASKED; },
  get allowed(){ return allowed; },
  get picked(){ return picked; },
  get prefs(){ return prefs; },
  get presenting(){ return presenting; }
});
/* ---------- от каталога: ?add=<продукт>&room=<стая> — поставя предмета ----------
   Каталогът (/catalog → „Добави в апартамента“) отваря огледа с продукта и
   стаята. Предметът идва в истинските си размери (същият ред като от „Каталог“
   в огледа), сумата се смята наново; адресът се чисти — презареждане не го
   добавя втори път. */
/* ?ai=1 — „Опитай AI Render“ от началната (през таблото): щом апартаментът и
   текстурите са готови, се отваря AI Render. Без план Про/Макс той сам показва
   защо не може и откъде се взима — тук нищо не се заобикаля. */
const AI_ASKED = PARAMS.get('ai') === '1';
if(AI_ASKED){
  (async () => {
    for(let i = 0; i < 240 && (loadingEl.style.display !== 'none' || !furniturePieces().length || !aiPanel); i++) await wait(500);
    const clean = new URLSearchParams(location.search);
    clean.delete('ai');
    history.replaceState(null, '', location.pathname + (clean.toString() ? '?' + clean : '') + location.hash);
    if(!aiPanel) return;
    // фотографията е на стая, не на макета отгоре: камерата на фотографа в дневната
    if(mode === 'orbit'){
      const cam = findCamera('hero') || findCamera('living');
      if(cam){ goToCamera(cam); settleProbes(); }
    }
    await whenTexturesReady().catch(() => null);
    for(let i = 0; i < 20; i++) await nextFrame();
    aiPanel.open();
  })();
}

if(PARAMS.get('add')){
  (async () => {
    for(let i = 0; i < 240 && (loadingEl.style.display !== 'none' || !furniturePieces().length); i++) await wait(500);
    const id = PARAMS.get('add');
    const rooms = meta.rooms || [];
    const room = rooms.find(r => r.id === PARAMS.get('room')) || rooms[0];
    const clean = new URLSearchParams(location.search);
    clean.delete('add');
    clean.delete('room');
    history.replaceState(null, '', location.pathname + (clean.toString() ? '?' + clean : '') + location.hash);
    if(!room) return;
    try{
      if(!entryCache.has(id)){
        const reply = await fetch('/api/catalogue/entry/' + encodeURIComponent(id));
        if(!reply.ok) throw new Error(reply.status);
        entryCache.set(id, await reply.json());
      }
      const piece = await addPiece(entryCache.get(id), room);
      select(piece);
      note(esc(tr('Добавено от каталога в „{стая}“ — преместете го с „Мести“.', {стая: tr(room.name)})));
    }catch{
      note(esc(tr('Предметът от каталога не се зареди — опитайте пак.')));
    }
  })();
}

el('repCopy').addEventListener('click', async () => {
  try{ await navigator.clipboard.writeText(el('repLink').value); el('repMsg').textContent = tr('Линкът е копиран'); }
  catch{ el('repLink').select(); el('repMsg').textContent = tr('Копирайте линка с Ctrl+C'); }
});

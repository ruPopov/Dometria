/**
 * Библиотеката от материали на огледа.
 *
 * Моделите от Blender носят за всеки материал цвят, грапавост, метал и
 * **вид** (`userData.archi` — glTF extras): „дърво", „плат", „метал"…
 * Видът е прочетен от името на продукта (`core.colours.материали_от_името`).
 * Тук по него материалът става материал, а не цвят:
 *
 *  - текстура на детайла (`viewer/textures/*.webp`, от tools/make_textures):
 *    жилка на дървото, нишка на плата, четка на метала — нанесена
 *    тристранно (triplanar) в координатите на предмета, без UV; мести ли се
 *    предметът, шарката върви с него;
 *  - релеф от височината в текстурата — нормалата се пречупва по нея;
 *  - физика по вида: мекият блясък по ръба на плата (sheen), лакът на
 *    глазурата (clearcoat), пречупването на стъклото (transmission);
 *  - малко различие между еднаквите предмети: четири еднакви стола не са
 *    четири копия — тонът, грапавостта и мястото на шарката се местят с
 *    число, изведено от името на предмета. Не е случайно: същият предмет
 *    изглежда еднакво при всяко отваряне.
 *
 * Цветът остава този от продукта — текстурата само го разлюлява с ±15 %.
 */
import {paintArt} from './art.js';
import * as THREE from 'three';

const BASE = new URL('./textures/', import.meta.url);
const texLoader = new THREE.TextureLoader();
let manifest = null;
const textures = new Map();

export async function loadLibrary(){
  if(manifest) return manifest;
  try{
    manifest = await fetch(new URL('textures.json', BASE)).then(r => r.json());
  }catch{
    manifest = {materials: {}, floors: {}};
  }
  return manifest;
}

// Текстурите идват по мрежата; заснемането чака всичките, преди да рисува.
const pending = new Set();
export function whenTexturesReady(){
  return Promise.all([...pending]);
}

function texture(file, color = false){
  if(!textures.has(file)){
    let done;
    const ready = new Promise(resolve => { done = resolve; });
    pending.add(ready);
    const t = texLoader.load(new URL(file, BASE).href, () => done(), undefined, () => done());
    t.wrapS = t.wrapT = THREE.RepeatWrapping;
    t.colorSpace = color ? THREE.SRGBColorSpace : THREE.NoColorSpace;
    t.anisotropy = 8;
    textures.set(file, t);
  }
  return textures.get(file);
}

/* ---------- детерминирано различие ---------- */
export function hash(text){
  let h = 2166136261;
  for(let i = 0; i < text.length; i++){
    h ^= text.charCodeAt(i);
    h = Math.imul(h, 16777619);
  }
  return (h >>> 0) / 4294967296;
}
const rnd = (seed, k) => hash(seed + ':' + k);

/* ---------- физика по вида ----------
   amp — колко силно текстурата мени цвета; rough — грапавостта; bump —
   колко дълбок е релефът; sheen — мекият блясък на влакното по ръба. */
const KINDS = {
  'дърво':     {amp: 0.8, roughAmp: 0.8, bump: 0.3},
  // сатенен лак: мек отблясък, не огледален гланц
  'лак':       {amp: 0.6, roughAmp: 0.6, bump: 0.08, clearcoat: 0.15, clearcoatRoughness: 0.45},
  'плат':      {amp: 0.3, roughAmp: 0.4, bump: 0.35, sheen: 0.7, sheenRoughness: 0.75, minRough: 0.82},
  // букле, лен, плетиво — текстурата е самият плат: релефът е висок
  'букле':     {amp: 0.5, roughAmp: 0.3, bump: 0.9, sheen: 0.5, sheenRoughness: 0.8, minRough: 0.9},
  'лен':       {amp: 0.45, roughAmp: 0.5, bump: 0.5, sheen: 0.25, sheenRoughness: 0.85, minRough: 0.85},
  'плетиво':   {amp: 0.55, roughAmp: 0.3, bump: 1.0, sheen: 0.45, sheenRoughness: 0.8, minRough: 0.9},
  'восък':     {amp: 0.1, roughAmp: 0.2, bump: 0.02, texture: 'керамика'},
  'кадифе':    {amp: 0.35, roughAmp: 0.3, bump: 0.4, sheen: 1.0, sheenRoughness: 0.42, minRough: 0.85},
  'плюш':      {amp: 0.4, roughAmp: 0.3, bump: 0.7, sheen: 0.9, sheenRoughness: 0.55, minRough: 0.88},
  'полар':     {amp: 0.4, roughAmp: 0.3, bump: 0.7, sheen: 0.9, sheenRoughness: 0.6, minRough: 0.9},
  'килим':     {amp: 0.45, roughAmp: 0.3, bump: 0.9, sheen: 0.35, sheenRoughness: 0.8, minRough: 0.9},
  'метал':     {amp: 0.6, roughAmp: 0.6, bump: 0.08},
  'стъкло':    {transmission: true},
  'огледало':  {mirror: true},
  'керамика':  {amp: 0.5, roughAmp: 0.6, bump: 0.05, clearcoat: 0.6, clearcoatRoughness: 0.08},
  'мрамор':    {amp: 1.0, roughAmp: 0.6, bump: 0.05, clearcoat: 0.4, clearcoatRoughness: 0.12},
  'травертин': {amp: 1.0, roughAmp: 0.6, bump: 0.35},
  'бамбук':    {amp: 1.0, roughAmp: 0.4, bump: 0.7},
  'абажур':    {amp: 0.3, roughAmp: 0.3, bump: 0.3, sheen: 0.3, sheenRoughness: 0.8, texture: 'плат'},
  'листо':     {amp: 0.8, roughAmp: 0.5, bump: 0.2, sheen: 0.25, sheenRoughness: 0.5},
  'пръст':     {amp: 1.0, roughAmp: 0.2, bump: 0.8, minRough: 0.9},
  'хартия':    {art: true},
};

/* ---------- тристранното нанасяне ----------
   В шейдъра се добавя една функция и три реда: цветът, грапавостта и
   нормалата се пипат след стандартните им части. */
const VERT_DECL = /* glsl */`
varying vec3 vArchiPos;
varying vec3 vArchiNrm;
`;
const FRAG_DECL = /* glsl */`
uniform sampler2D archiMap;
uniform float archiScale;
uniform vec3 archiOffset;
uniform float archiAmp;
uniform float archiRoughAmp;
uniform float archiBump;
uniform float archiSwap;
varying vec3 vArchiPos;
varying vec3 vArchiNrm;
vec3 archiSample(){
  // Мрежи без нормали (стените идват от булеви операции) дават нула —
  // тогава посоката се взима от наклона на самата повърхност.
  vec3 nn = vArchiNrm;
  if(dot(nn, nn) < 1e-8) nn = cross(dFdx(vArchiPos), dFdy(vArchiPos));
  vec3 n = abs(normalize(nn));
  n = pow(n, vec3(4.0));
  n /= (n.x + n.y + n.z);
  vec3 p = vArchiPos / archiScale + archiOffset;
  // жилката на дървото в текстурата е по u; archiSwap = 1 я изправя —
  // вратите и страниците на гардероба са с отвесна жилка
  bool sw = archiSwap > 0.5;
  vec3 tx = texture2D(archiMap, sw ? p.yz : p.zy).rgb;
  vec3 ty = texture2D(archiMap, sw ? p.zx : p.xz).rgb;
  vec3 tz = texture2D(archiMap, sw ? p.yx : p.xy).rgb;
  return tx * n.x + ty * n.y + tz * n.z;
}
vec3 archiPerturb(vec3 surfPos, vec3 surfNorm, vec2 dHdxy, float faceDir){
  vec3 sx = normalize(dFdx(surfPos));
  vec3 sy = normalize(dFdy(surfPos));
  vec3 r1 = cross(sy, surfNorm);
  vec3 r2 = cross(surfNorm, sx);
  float det = dot(sx, r1) * faceDir;
  vec3 grad = sign(det) * (dHdxy.x * r1 + dHdxy.y * r2);
  return normalize(abs(det) * surfNorm - grad);
}
`;

function triplanar(material, uniforms){
  uniforms.archiSwap ??= {value: 0};
  material.onBeforeCompile = shader => {
    Object.assign(shader.uniforms, uniforms);
    shader.vertexShader = shader.vertexShader
      .replace('#include <common>', '#include <common>\n' + VERT_DECL)
      .replace('#include <begin_vertex>',
               '#include <begin_vertex>\nvArchiPos = transformed;\nvArchiNrm = objectNormal;');
    shader.fragmentShader = shader.fragmentShader
      .replace('#include <common>', '#include <common>\n' + FRAG_DECL)
      .replace('#include <map_fragment>',
               '#include <map_fragment>\nvec3 archiT = archiSample();\n' +
               'diffuseColor.rgb *= 1.0 + (archiT.r - 0.5) * 2.0 * archiAmp;')
      .replace('#include <roughnessmap_fragment>',
               '#include <roughnessmap_fragment>\n' +
               'roughnessFactor = clamp(roughnessFactor * (1.0 + (archiT.g - 0.5) * 2.0 * archiRoughAmp), 0.03, 1.0);')
      .replace('#include <normal_fragment_maps>',
               '#include <normal_fragment_maps>\n' +
               'normal = archiPerturb(-vViewPosition, normal, vec2(dFdx(archiT.b), dFdy(archiT.b)) * archiBump, faceDirection);');
  };
  material.customProgramCacheKey = () => 'archi-triplanar';
}

/* ---------- картина в рамката ----------
   Рамките се продават празни, а картините — с чужда рисунка. Огледът
   рисува своя (`art.js`): по жанра и палитрата на продукта, а декорът и
   празните рамки — по стила и номера `archi_art`. */
const artCache = new Map();
function artTexture(id, style, genre, palette, aspect, piece){
  const key = [style, id, genre, palette, aspect.toFixed(2), piece].join(':');
  if(artCache.has(key)) return artCache.get(key);
  const canvas = paintArt({seed: id, style, genre, aspect, piece,
                           palette: palette ? String(palette).split(',') : null});
  const t = new THREE.CanvasTexture(canvas);
  t.colorSpace = THREE.SRGBColorSpace;
  t.anisotropy = 4;
  // UV на glTF са с v = 0 горе — като текстурите от самия файл; платното
  // по подразбиране се обръща и небето на пейзажа излизаше долу
  t.flipY = false;
  artCache.set(key, t);
  return t;
}

/* Пропорцията на отпечатъка: от върховете на частта с този материал (в
   слятия модел рамката, паспартуто и листът са една мрежа). */
function printAspect(geometry, materialIndex){
  const pos = geometry.attributes.position, index = geometry.index;
  const group = geometry.groups.find(gr => gr.materialIndex === materialIndex);
  const from = group ? group.start : 0, count = group ? group.count : (index ? index.count : pos.count);
  let minX = Infinity, maxX = -Infinity, minY = Infinity, maxY = -Infinity;
  for(let i = from; i < from + count; i++){
    const v = index ? index.getX(i) : i;
    const x = pos.getX(v), y = pos.getY(v);
    if(x < minX) minX = x; if(x > maxX) maxX = x;
    if(y < minY) minY = y; if(y > maxY) maxY = y;
  }
  const w = maxX - minX, h = maxY - minY;
  return w > 0 && h > 0 ? w / h : 0.75;
}

/* ---------- тънкото стъкло ----------
   Стъклото с пречупване (transmission) кара three.js да рисува всичко
   непрозрачно още веднъж — всеки кадър, докато стъкло е на екрана: в общия
   изглед това бяха 849 рисувания вместо 457 и двойно повече триъгълници.
   Стъклото на мебелите е тънко (душ, плот, витрина) и пречупването му не се
   вижда, затова тук е без втория проход. Смесването е „src + dst·(1 − a)“:
   зад стъклото се вижда, приглушено колкото го приглушава цветът му
   (черната стъклокерамика на плота — повече, бистрото стъкло — едва), а
   отражението се добавя в пълна сила. Стъклото не разсейва светлина, затова
   дифузна част няма — с нея тъмното зад него посивяваше (сравнено на кадър).
   `?glass=transmission` връща старото — за сравнение. */
const TRANSMISSION = typeof location !== 'undefined'
  && new URLSearchParams(location.search).get('glass') === 'transmission';
function thinGlass(m){
  m.transmission = 0;
  m.metalness = 0.0;
  m.roughness = 0.04;
  m.color.lerp(new THREE.Color(1, 1, 1), 0.6);
  // пропуснатото е цветът по (1 − отразеното при прав поглед, ~4 %)
  const passed = (0.2126 * m.color.r + 0.7152 * m.color.g + 0.0722 * m.color.b) * 0.96;
  m.transparent = true;
  m.opacity = THREE.MathUtils.clamp(1 - passed, 0.04, 0.9);
  m.depthWrite = false;
  m.premultipliedAlpha = false;
  m.blending = THREE.CustomBlending;
  m.blendSrc = THREE.OneFactor;
  m.blendDst = THREE.OneMinusSrcAlphaFactor;
  m.blendSrcAlpha = THREE.OneFactor;
  m.blendDstAlpha = THREE.OneMinusSrcAlphaFactor;
  m.onBeforeCompile = shader => {
    shader.fragmentShader = shader.fragmentShader.replace('#include <opaque_fragment>',
      'gl_FragColor = vec4( totalSpecular, diffuseColor.a );');
  };
  m.customProgramCacheKey = () => 'archi-thin-glass';
  return m;
}

/* ---------- замяната ---------- */
function physical(source){
  const m = new THREE.MeshPhysicalMaterial();
  THREE.MeshStandardMaterial.prototype.copy.call(m, source);   // цвят, грапавост, метал, прозрачност
  // копието на Standard връща define-ите само на STANDARD — без PHYSICAL
  // блясъкът на плата и стъклото не влизат в шейдъра
  m.defines = {STANDARD: '', PHYSICAL: ''};
  m.name = source.name;
  m.userData = {...source.userData};
  return m;
}

/**
 * Прилага библиотеката към един предмет.
 * @param {THREE.Object3D} piece — предметът (вече клониран за себе си)
 * @param {string} seed — ключ за различието, напр. името на възела
 * @param {string} style — стилът (за отпечатъка в картините)
 */
export function dressPiece(piece, seed, style){
  if(!manifest) return;
  const done = new Map();
  piece.traverse(node => {
    if(!node.isMesh || node.userData.contactShadow) return;
    const list = Array.isArray(node.material) ? node.material : [node.material];
    list.forEach((source, i) => {
      if(source?.userData?.archi_art !== undefined && source.userData.aspect === undefined)
        source.userData.aspect = printAspect(node.geometry, Array.isArray(node.material) ? i : 0);
    });
    const dressed = list.map(source => {
      if(!source || !source.userData?.archi) return source;
      if(done.has(source)) return done.get(source);
      const m = dress(source, seed, style);
      done.set(source, m);
      return m;
    });
    node.material = Array.isArray(node.material) ? dressed : dressed[0];
    if(dressed.some(m => m.userData.glass)) node.castShadow = false;
  });
}

function dress(source, seed, style){
  const kind = source.userData.archi;
  const spec = KINDS[kind] || {};
  const m = physical(source);
  const key = seed + ':' + source.name;
  // Текстура от снимките на продукта (`archi_photo`, core.reconstruct.texture):
  // шарката и цветът вече са истинските — тонът не се разлюлява и шарката на
  // библиотеката не се слага отгоре. Физиката по вида (блясъкът на плата) остава.
  const photo = !!(source.userData.archi_photo && m.map);

  // малко различие: тон, светлина, грапавост
  const hsl = {};
  m.color.getHSL(hsl);
  if(!photo)
    m.color.setHSL(hsl.h + (rnd(key, 1) - 0.5) * 0.012,
                   Math.min(1, hsl.s * (1 + (rnd(key, 2) - 0.5) * 0.10)),
                   Math.min(1, hsl.l * (1 + (rnd(key, 3) - 0.5) * 0.06)));
  m.roughness = THREE.MathUtils.clamp(m.roughness * (1 + (rnd(key, 4) - 0.5) * 0.12),
                                      0.02, 1.0);
  if(spec.minRough) m.roughness = Math.max(m.roughness, spec.minRough);

  if(spec.mirror){
    m.metalness = 1.0;
    m.roughness = 0.02;
    m.envMapIntensity = 2.2;
    return m;
  }
  if(spec.transmission){
    m.userData.glass = true;
    if(!TRANSMISSION) return thinGlass(m);
    m.transparent = false;
    m.opacity = 1.0;
    m.transmission = 1.0;
    m.thickness = 0.008;
    m.ior = 1.5;
    m.roughness = 0.04;
    m.metalness = 0.0;
    m.depthWrite = true;
    m.color.lerp(new THREE.Color(1, 1, 1), 0.6);
    return m;
  }
  if(spec.art){
    if(source.userData.archi_art !== undefined){
      // две еднакви рамки една до друга не бива да носят един и същ лист
      const u = source.userData;
      // жанрът и палитрата са на продукта — тогава рисунката е една и съща
      // за всички негови екземпляри; декорът се различава по възела
      const art = u.archi_art_genre ? u.archi_art : u.archi_art * 1000 + Math.floor(rnd(key, 9) * 1000);
      m.map = artTexture(art, style, u.archi_art_genre, u.archi_art_palette, u.aspect || 0.75, u.archi_art % 2);
      m.color.set(0xffffff);
    }
    m.roughness = 0.75;
    return m;
  }
  if(spec.sheen){
    m.sheen = photo ? spec.sheen * 0.5 : spec.sheen;
    m.sheenRoughness = spec.sheenRoughness;
    m.sheenColor = m.color.clone().lerp(new THREE.Color(1, 1, 1), 0.35);
  }
  if(spec.clearcoat){
    m.clearcoat = spec.clearcoat;
    m.clearcoatRoughness = spec.clearcoatRoughness;
  }
  const entry = photo ? null : manifest.materials[spec.texture || kind];
  if(entry){
    const scale = entry.meters * (0.9 + rnd(key, 5) * 0.2);
    triplanar(m, {
      archiMap: {value: texture(entry.file)},
      archiScale: {value: scale},
      archiOffset: {value: new THREE.Vector3(rnd(key, 6), rnd(key, 7), rnd(key, 8))},
      archiAmp: {value: spec.amp ?? 1.0},
      archiRoughAmp: {value: spec.roughAmp ?? 0.5},
      archiBump: {value: spec.bump ?? 0.3},
      // посоката на жилката — от модела (`archi_grain` в glTF extras)
      archiSwap: {value: source.userData.archi_grain === 'vertical' ? 1 : 0},
    });
  }
  return m;
}

/**
 * Стените: боядисана мазилка — почти равна, с много ниска вълна.
 * Тристранно в координатите на обвивката (метри).
 */
/* Скритият LED профил над ламелите: топло сияние от горния ръб надолу —
   денем едва личи, вечер облива ламелите (`setLedGlow` от времето на деня). */
export const LED_GLOW = {value: 0.15};
const LED_COLOUR = new THREE.Color(1.0, 0.72, 0.42);   // 2700 K

/* Ламелите на акцентната стена: истински дъб с жилка по дължината (отвесно)
   и сиянието на LED профила; дъното — тъмен акустичен филц, само със сиянието. */
export function dressSlats(material, {top, wood = true}){
  const entry = manifest?.materials?.['дърво'];
  const uniforms = {
    archiMap: {value: entry ? texture(entry.file) : null},
    archiScale: {value: entry ? entry.meters : 1},
    archiOffset: {value: new THREE.Vector3(0.41, 0.07, 0.73)},
    archiAmp: {value: wood && entry ? 1.1 : 0.0},
    archiRoughAmp: {value: wood ? 0.6 : 0.0},
    archiBump: {value: wood ? 0.25 : 0.0},
    archiSwap: {value: 1},
    archiGlow: LED_GLOW,
    archiGlowTop: {value: top},
    archiGlowFall: {value: 0.7},
    archiGlowColour: {value: LED_COLOUR},
  };
  if(!entry) return;
  triplanar(material, uniforms);
  const base = material.onBeforeCompile;
  material.onBeforeCompile = shader => {
    base(shader);
    // височината — в света (метри от пода), не в координатите на облицовката
    shader.vertexShader = shader.vertexShader
      .replace('#include <common>', '#include <common>\nvarying float vArchiWorldY;')
      .replace('#include <begin_vertex>', '#include <begin_vertex>\nvArchiWorldY = (modelMatrix * vec4(transformed, 1.0)).y;');
    shader.fragmentShader = shader.fragmentShader
      .replace('#include <common>', '#include <common>\nvarying float vArchiWorldY;\nuniform float archiGlow;\n' +
               'uniform float archiGlowTop;\nuniform float archiGlowFall;\nuniform vec3 archiGlowColour;')
      .replace('#include <emissivemap_fragment>',
               '#include <emissivemap_fragment>\n' +
               // профил под тавана и профил при пода — панелът „плава“, както в проектите
               'float archiLed = exp(-max(archiGlowTop - vArchiWorldY, 0.0) / archiGlowFall)\n' +
               '               + 0.85 * exp(-max(vArchiWorldY, 0.0) / 0.32);\n' +
               'totalEmissiveRadiance += archiGlowColour * archiGlow * archiLed * diffuseColor.rgb * 2.4;');
  };
  material.customProgramCacheKey = () => 'archi-slats-' + (wood ? 'wood' : 'felt');
  material.needsUpdate = true;
}

export function dressWalls(material){
  if(!manifest?.materials?.['мазилка']) return;
  const entry = manifest.materials['мазилка'];
  triplanar(material, {
    archiMap: {value: texture(entry.file)},
    archiScale: {value: entry.meters},
    archiOffset: {value: new THREE.Vector3(0.13, 0.57, 0.31)},
    archiAmp: {value: 0.8},
    archiRoughAmp: {value: 0.6},
    archiBump: {value: 0.12},
  });
  material.needsUpdate = true;
}

/**
 * Настилка от генерираните текстури: цвят + релеф и грапавост в един файл
 * (R — релеф за bumpMap, G — грапавост за roughnessMap). null, ако такава
 * настилка няма — тогава огледът рисува своята в <canvas>.
 */
/** Мострата на настилката (200 px, от tools/make_textures) — без да тегли текстурата. */
export function floorThumbUrl(id){
  const thumb = manifest?.floors?.[id]?.thumb;
  return thumb ? new URL(thumb, BASE).href : null;
}

export function floorMaps(id){
  const entry = manifest?.floors?.[id];
  if(!entry) return null;
  const map = texture(entry.file, true);
  const rh = texture(entry.rh);
  return {map, rh, meters: entry.meters, url: new URL(entry.file, BASE).href};
}

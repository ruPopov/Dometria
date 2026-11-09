/**
 * Зареждане и подреждане на мебелите.
 *
 * Мебелите не са част от GLB файла на апартамента — идват от model.json и
 * се зареждат тук. Така един и същ апартамент се показва в няколко стила
 * без ново построяване, а всеки предмет остава отделен обект, който може
 * да се мести и връща на мястото си.
 */
import * as THREE from 'three';
import {GLTFLoader} from 'three/addons/loaders/GLTFLoader.js';
import {MeshoptDecoder} from 'three/addons/libs/meshopt_decoder.module.js';
import {loadLibrary, dressPiece} from './materials.js';

// моделите в пакетите са свити с gltfpack (build.свит_модел)
const loader = new GLTFLoader().setMeshoptDecoder(MeshoptDecoder);
const cache = new Map();   // адрес → обещание за заредения модел

/* Печатът на строежа (`model.json` → `build`): с него адресите са
   неизменни и браузърът ги пази — новият строеж има нов печат и старото
   не се показва. Без печат (стар строеж) — часът, както досега. */
let свежо = '?v=' + Date.now();

/* Пакетите: всички модели на стила в един файл, събрани на сървъра
   (`build.за_зрителя`). Една заявка вместо сто и трийсет; моделите се
   разчитат от парчетата му. */
const bundles = new Map();     // стил → {url, bytes, files}
const bundleData = new Map();  // url на пакета → обещание за байтовете
const inBundle = new Map();    // url на модела → [[пакет, отместване, дължина], …] — по стилове

export function useBuild(build, styles){
  if(build) свежо = '?v=' + build;
  Object.entries(styles || {}).forEach(([style, data]) => {
    if(!data.bundle) return;
    bundles.set(style, data.bundle);
    Object.entries(data.bundle.files).forEach(([url, [offset, length]]) => {
      if(!inBundle.has(url)) inBundle.set(url, []);
      inBundle.get(url).push([data.bundle, offset, length]);
    });
  });
}

/* Сваля пакета веднъж и казва докъде е стигнал (в мегабайти). Всеки модел
   се разчита, щом пристигнат неговите байтове — не след целия пакет: при
   бавна връзка разчитането върви успоредно със свалянето. */
const streams = new Map();     // url на пакета → {data, got, error, waiters, listeners}
function wake(stream){ stream.waiters = stream.waiters.filter(check => !check()); }
function fetchBundle(bundle, onBytes){
  if(!bundleData.has(bundle.url)){
    const stream = {data: new Uint8Array(bundle.bytes), got: 0, error: null, waiters: [], listeners: []};
    streams.set(bundle.url, stream);
    const loading = (async () => {
      const response = await fetch(bundle.url + свежо);
      if(!response.ok) throw new Error(bundle.url + ' (' + response.status + ')');
      if(!response.body){
        stream.data = new Uint8Array(await response.arrayBuffer());
        stream.got = stream.data.length;
        wake(stream);
        return stream.data.buffer;
      }
      const reader = response.body.getReader();
      for(;;){
        const {done, value} = await reader.read();
        if(done) break;
        if(stream.got + value.length > stream.data.length){
          // пакетът е по-голям от обявеното (стар model.json) — расте
          const bigger = new Uint8Array(Math.max(stream.data.length * 2, stream.got + value.length));
          bigger.set(stream.data.subarray(0, stream.got));
          stream.data = bigger;
        }
        stream.data.set(value, stream.got);
        stream.got += value.length;
        stream.listeners.forEach(listener => listener(stream.got, bundle.bytes));
        wake(stream);
      }
      return stream.data.buffer;
    })();
    loading.catch(error => { stream.error = error; wake(stream); });
    bundleData.set(bundle.url, loading);
  }
  if(onBytes) streams.get(bundle.url).listeners.push(onBytes);
  return bundleData.get(bundle.url);
}
/* Байтовете на един модел — щом пристигнат. */
function bytesOf(bundle, offset, length){
  fetchBundle(bundle);
  const stream = streams.get(bundle.url);
  return new Promise((resolve, reject) => {
    const check = () => {
      if(stream.got >= offset + length){ resolve(stream.data.slice(offset, offset + length).buffer); return true; }
      if(stream.error){ reject(stream.error); return true; }
      return false;
    };
    if(!check()) stream.waiters.push(check);
  });
}

/* Общият стол е в пакетите на няколко стила: взима се пакетът на стила,
   който се зарежда, иначе вече сваленият — не се тегли чужд пакет. */
function placeOf(url, style){
  const места = inBundle.get(url);
  if(!места) return null;
  return места.find(([bundle]) => bundles.get(style) === bundle)
      || места.find(([bundle]) => bundleData.has(bundle.url))
      || места[0];
}

/** Зарежда модел веднъж, колкото и предмета да го ползват. */
function loadModel(url, style = ''){
  if(!cache.has(url)){
    const място = placeOf(url, style);
    const alone = () => loader.loadAsync(url + свежо).then(gltf => gltf.scene);
    cache.set(url, място
      // пакетът не дойде — моделът поотделно
      ? bytesOf(...място).then(bytes => loader.parseAsync(bytes, ''), () => null)
                         .then(gltf => gltf ? gltf.scene : alone())
      : alone());
  }
  return cache.get(url);
}

/* ---------- сянка при допира с пода ----------
   Без нея мебелите изглеждат залепени върху пода, не стъпили на него:
   сенката от слънцето пада настрани, а под самия предмет и около
   основата му няма потъмняване, каквото окото очаква. Тук то е меко
   петно по контура на предмета — правоъгълник със заоблени, разлени
   краища. Един материал за всички: размерът е в атрибутите. */
const BLOB = new THREE.ShaderMaterial({
  uniforms: {strength: {value: 0.42}},
  vertexShader: `
    attribute vec2 aRel; attribute vec3 aHalf;
    varying vec2 vRel; varying vec3 vHalf;
    void main(){
      vRel = aRel; vHalf = aHalf;
      gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0);
    }`,
  fragmentShader: `
    uniform float strength;
    varying vec2 vRel; varying vec3 vHalf;
    void main(){
      vec2 q = abs(vRel) - vHalf.xy;
      float dist = length(max(q, 0.0)) + min(max(q.x, q.y), 0.0);
      float margin = vHalf.z;
      float alpha = strength * (1.0 - smoothstep(-margin * 0.6, margin, dist));
      gl_FragColor = vec4(0.0, 0.0, 0.0, alpha);
    }`,
  transparent: true,
  depthWrite: false,
});
// меките неща и онова, което виси, не стъпват на пода
const NO_BLOB = new Set(['rug', 'curtain', 'blind', 'throw', 'cushion']);

function contactShadow(piece, entry, localBox){
  if(NO_BLOB.has(entry.category) || entry.position[1] > 0.01) return;
  const size = localBox.getSize(new THREE.Vector3());
  const centre = localBox.getCenter(new THREE.Vector3());
  const margin = Math.min(0.12, Math.max(0.05, Math.min(size.x, size.z) * 0.18));
  const geometry = new THREE.PlaneGeometry(size.x + 2 * margin, size.z + 2 * margin);
  geometry.rotateX(-Math.PI / 2);
  geometry.translate(centre.x, localBox.min.y + 0.006 / (entry.scale?.[1] || 1), centre.z);
  const position = geometry.attributes.position;
  const rel = new Float32Array(position.count * 2), half = new Float32Array(position.count * 3);
  for(let i = 0; i < position.count; i++){
    rel[2 * i] = position.getX(i) - centre.x;
    rel[2 * i + 1] = position.getZ(i) - centre.z;
    half.set([size.x / 2, size.z / 2, margin], 3 * i);
  }
  geometry.setAttribute('aRel', new THREE.BufferAttribute(rel, 2));
  geometry.setAttribute('aHalf', new THREE.BufferAttribute(half, 3));
  const blob = new THREE.Mesh(geometry, BLOB);
  blob.name = 'Сянка';
  blob.renderOrder = 1;
  blob.castShadow = blob.receiveShadow = false;
  blob.raycast = () => {};            // не се избира и не спира разходката
  blob.userData.contactShadow = true;
  piece.add(blob);
}

/**
 * Прави един предмет по описанието му от model.json.
 * Оригиналното положение се пази в userData.home, за да има какво да се върне.
 */
/* Тежките модели имат и опростен вариант за отдалеч (`lod1_url`, същият
   габарит, около четвърт от стените). Отгоре целият апартамент е на
   петнайсет метра и шевовете на възглавниците не се виждат; отблизо —
   разходката, избраният предмет, кадрите за сайта — е пълният модел. */
export const LOD_DISTANCE = 8.0;     // м от камерата

export async function makePiece(entry, style){
  const source = await loadModel(entry.model_url, style);
  const far = entry.lod1_url ? await loadModel(entry.lod1_url, style).catch(() => null) : null;
  const near = source.clone(true);
  const localBox = new THREE.Box3().setFromObject(near);
  let piece = near;
  if(far){
    piece = new THREE.LOD();
    piece.addLevel(near, 0);
    piece.addLevel(far.clone(true), LOD_DISTANCE);
  }

  piece.name = entry.node;
  piece.scale.set(...entry.scale);
  // облегнатата възглавница: първо посоката, после наклонът назад (лицето е −Z)
  piece.rotation.set(THREE.MathUtils.degToRad(entry.lean_deg || 0),
                     THREE.MathUtils.degToRad(entry.yaw_deg), 0, 'YXZ');
  piece.position.set(...entry.position);

  /* Началото на файла не е задължително в центъра на предмета — при
     старите библиотечни модели беше в ъгъла, тоест на половин размер от
     центъра. Без поправка всяка мебел стои изместена и по-едрите излизат
     през стените. Затова центрираме в план и стъпваме на пода. */
  const box = new THREE.Box3().setFromObject(piece);
  const centre = box.getCenter(new THREE.Vector3());
  piece.position.x += entry.position[0] - centre.x;
  piece.position.z += entry.position[2] - centre.z;
  piece.position.y += entry.position[1] - box.min.y - (entry.sink_mm || 0) / 1000;

  piece.traverse(node => {
    if(node.isMesh){
      node.castShadow = true;
      node.receiveShadow = true;
      node.userData.pieceRoot = piece;
      if(entry.tint){
        node.material = node.material.clone();
        node.material.color.set(entry.tint);
      }
      // Огледалото няма какво друго да отрази освен околната среда —
      // с нейната сила излизаше сиво петно на стената.
      const m = node.material;
      if(m?.metalness > 0.9 && m.roughness < 0.1) m.envMapIntensity = 2.2;
      // стъклото (душ кабина) пропуска светлината — без плътна сянка
      if(node.material?.name?.startsWith('стъкло')){
        node.castShadow = false;
        node.material.depthWrite = false;
      }
    }
  });
  // материалът по вида му: жилка, нишка, блясък — и различие по предмет
  dressPiece(piece, entry.node, style);
  contactShadow(piece, entry, localBox);

  piece.userData.entry = entry;
  piece.userData.home = {
    position: piece.position.clone(),
    rotationY: piece.rotation.y,
  };
  return piece;
}

/** Зарежда цял стил и връща групата с предметите. */
export async function loadStyle(entries, onProgress, style = ''){
  const group = new THREE.Group();
  group.name = 'Мебели';
  await loadLibrary();

  // пакетът на стила с напредъка в мегабайти; предметите се правят, докато
  // той пристига, и се показват заедно накрая
  const bundle = bundles.get(style);
  let downloading = false;
  if(bundle && onProgress){
    downloading = true;
    fetchBundle(bundle, (got, all) => onProgress(got / 1e6, all / 1e6, 'MB'))
      .catch(() => null).finally(() => { downloading = false; });
  }
  let done = 0;
  const pieces = await Promise.all(entries.map(async entry => {
    let piece = null;
    try{
      piece = await makePiece(entry, style);
    }catch(error){
      console.warn('Не се зареди', entry.model_url, error);
    }
    ++done;
    if(onProgress && !downloading) onProgress(done, entries.length);
    return piece;
  }));

  pieces.filter(Boolean).forEach(piece => group.add(piece));
  warnIfDisplaced(group);
  return group;
}

/**
 * Проверява, че всеки предмет стои там, където го иска планът.
 *
 * Изместването е тихо: мебелта просто е на грешно място, а по-едрите
 * излизат през стените. Случи се веднъж, защото началото на файла при
 * старите библиотечни модели беше в ъгъла, не в центъра.
 */
function warnIfDisplaced(group, tolerance = 0.002){
  const box = new THREE.Box3();
  const centre = new THREE.Vector3();
  const off = [];
  group.children.forEach(piece => {
    const entry = piece.userData.entry;
    box.setFromObject(piece).getCenter(centre);
    const dx = Math.abs(centre.x - entry.position[0]);
    const dz = Math.abs(centre.z - entry.position[2]);
    const dy = Math.abs(box.min.y - (entry.position[1] - (entry.sink_mm || 0) / 1000));
    if(dx > tolerance || dz > tolerance || dy > tolerance){
      off.push(`${entry.name}: Δ${dx.toFixed(3)}/${dy.toFixed(3)}/${dz.toFixed(3)} м`);
    }
  });
  if(off.length) console.warn('Изместени мебели:', off);
  else console.info(`Всички ${group.children.length} мебели са по местата си.`);
}

/**
 * Пълният модел навсякъде (0) или по разстоянието ('auto'). Кадрите за
 * сайта и избраният предмет са винаги с пълния.
 */
export function setDetail(target, level){
  const pieces = target.isLOD ? [target] : target.children.filter(p => p.isLOD);
  pieces.forEach(piece => {
    piece.autoUpdate = level === 'auto';
    if(level !== 'auto') piece.levels.forEach((l, i) => { l.object.visible = i === level; });
  });
}

/** Освобождава паметта на цял стил — иначе смяната им я трупа. */
export function disposeGroup(group){
  group.traverse(node => {
    if(!node.isMesh) return;
    node.geometry?.dispose();
  });
  group.clear();
}

export function restoreHome(group){
  let moved = 0;
  group.children.forEach(piece => {
    const home = piece.userData.home;
    if(!home) return;
    if(piece.position.distanceTo(home.position) > 0.001 ||
       Math.abs(piece.rotation.y - home.rotationY) > 0.001){
      moved++;
    }
    piece.position.copy(home.position);
    piece.rotation.y = home.rotationY;
  });
  return moved;
}

export function movedCount(group){
  return group.children.filter(piece => {
    const home = piece.userData.home;
    return home && (piece.position.distanceTo(home.position) > 0.001 ||
                    Math.abs(piece.rotation.y - home.rotationY) > 0.001);
  }).length;
}

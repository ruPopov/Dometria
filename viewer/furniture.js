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
import {loadLibrary, dressPiece} from './materials.js';

const loader = new GLTFLoader();
const cache = new Map();   // адрес → обещание за заредения модел

/* Печат на времето за заявките: при проектиране моделите се
   преизграждат постоянно, а браузърът иначе показва вчерашния файл.
   В рамките на едно отваряне печатът е един и същ, така че кешът в
   `cache` продължава да върши работа. */
const свежо = '?v=' + Date.now();

/** Зарежда модел веднъж, колкото и предмета да го ползват. */
function loadModel(url){
  if(!cache.has(url)){
    cache.set(url, loader.loadAsync(url + свежо).then(gltf => gltf.scene));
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
  const source = await loadModel(entry.model_url);
  const far = entry.lod1_url ? await loadModel(entry.lod1_url).catch(() => null) : null;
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

  let done = 0;
  const pieces = await Promise.all(entries.map(async entry => {
    let piece = null;
    try{
      piece = await makePiece(entry, style);
    }catch(error){
      console.warn('Не се зареди', entry.model_url, error);
    }
    if(onProgress) onProgress(++done, entries.length);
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

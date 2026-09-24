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

/**
 * Прави един предмет по описанието му от model.json.
 * Оригиналното положение се пази в userData.home, за да има какво да се върне.
 */
async function makePiece(entry){
  const source = await loadModel(entry.model_url);
  const piece = source.clone(true);

  piece.name = entry.node;
  piece.scale.set(...entry.scale);
  piece.rotation.y = THREE.MathUtils.degToRad(entry.yaw_deg);
  piece.position.set(...entry.position);

  /* Началото на файла рядко съвпада с центъра на предмета — при моделите
     на Kenney то е в ъгъла, тоест на половин размер от центъра. Ако това
     не се поправи, всяка мебел стои изместена и по-едрите излизат през
     стените. Затова центрираме в план и стъпваме на пода. */
  const box = new THREE.Box3().setFromObject(piece);
  const centre = box.getCenter(new THREE.Vector3());
  piece.position.x += entry.position[0] - centre.x;
  piece.position.z += entry.position[2] - centre.z;
  piece.position.y += entry.position[1] - box.min.y;

  piece.traverse(node => {
    if(node.isMesh){
      node.castShadow = true;
      node.receiveShadow = true;
      node.userData.pieceRoot = piece;
      if(entry.tint){
        node.material = node.material.clone();
        node.material.color.set(entry.tint);
      }
    }
  });

  piece.userData.entry = entry;
  piece.userData.home = {
    position: piece.position.clone(),
    rotationY: piece.rotation.y,
  };
  return piece;
}

/** Зарежда цял стил и връща групата с предметите. */
export async function loadStyle(entries, onProgress){
  const group = new THREE.Group();
  group.name = 'Мебели';

  let done = 0;
  const pieces = await Promise.all(entries.map(async entry => {
    let piece = null;
    try{
      piece = await makePiece(entry);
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
 * моделите на Kenney е в ъгъла, не в центъра.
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
    const dy = Math.abs(box.min.y - entry.position[1]);
    if(dx > tolerance || dz > tolerance || dy > tolerance){
      off.push(`${entry.name}: Δ${dx.toFixed(3)}/${dy.toFixed(3)}/${dz.toFixed(3)} м`);
    }
  });
  if(off.length) console.warn('Изместени мебели:', off);
  else console.info(`Всички ${group.children.length} мебели са по местата си.`);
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

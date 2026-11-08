/* 3D прегледът на продукт в каталога (08.11.2026): истинският модел, който
   влиза в апартамента — същият файл, мащаб и посока като в огледа
   (/api/catalogue/entry/<id>). Върти се, приближава се, показва размерите.
   Зарежда се само при отваряне на изгледа „3D модел“. */
import * as THREE from 'three';
import {GLTFLoader} from 'three/addons/loaders/GLTFLoader.js';
import {OrbitControls} from 'three/addons/controls/OrbitControls.js';
import {RoomEnvironment} from 'three/addons/environments/RoomEnvironment.js';

const loader = new GLTFLoader();

function label(text){
  const el = document.createElement('span');
  el.textContent = text;
  el.style.cssText = 'position:absolute;transform:translate(-50%,-50%);padding:3px 7px;background:rgba(36,48,30,.88);color:#fdfcf9;' +
                     'font:600 11px/1.2 Manrope,system-ui,sans-serif;white-space:nowrap;pointer-events:none';
  return el;
}

export async function mount(holder, product, {t, cm, lean = false}){
  const entry = await (await fetch('/api/catalogue/entry/' + encodeURIComponent(product.id))).json();
  if(!entry?.model_url) throw new Error('няма модел');
  holder.innerHTML = '';
  const renderer = new THREE.WebGLRenderer({antialias: true, alpha: true, preserveDrawingBuffer: false});
  renderer.setPixelRatio(Math.min(devicePixelRatio, 2));
  renderer.outputColorSpace = THREE.SRGBColorSpace;
  renderer.toneMapping = THREE.ACESFilmicToneMapping;
  renderer.toneMappingExposure = 1.0;              // като в огледа
  holder.appendChild(renderer.domElement);
  renderer.domElement.setAttribute('aria-label', t('3D модел на {име} — влачете, за да го завъртите', {име: product.name}));
  renderer.domElement.setAttribute('role', 'img');

  const scene = new THREE.Scene();
  const pmrem = new THREE.PMREMGenerator(renderer);
  scene.environment = pmrem.fromScene(new RoomEnvironment(), 0.04).texture;
  scene.environmentIntensity = 0.45;
  const key = new THREE.DirectionalLight(0xffffff, 1.1);
  key.position.set(-2.5, 4, -3);                   // отпред-отляво: лицето на модела е към −Z
  scene.add(key, new THREE.HemisphereLight(0xffffff, 0xd9d3c7, 0.35));

  const gltf = await loader.loadAsync(entry.model_url);
  const piece = gltf.scene;
  piece.scale.set(...(entry.scale || [1, 1, 1]));
  piece.rotation.y = THREE.MathUtils.degToRad(entry.yaw_deg || 0);
  // материалите — същите като в огледа (жилка, нишка, блясък), ако се заредят
  try{
    const mats = await import('/demo/materials.js');
    await mats.loadLibrary();
    mats.dressPiece(piece, entry.node || product.id, (product.styles || [])[0] || 'modern');
  }catch{ /* без тях — цветовете от модела */ }
  scene.add(piece);
  // в центъра, стъпил на земята
  let box = new THREE.Box3().setFromObject(piece);
  const centre = box.getCenter(new THREE.Vector3());
  piece.position.x -= centre.x;
  piece.position.z -= centre.z;
  piece.position.y -= box.min.y;
  box = new THREE.Box3().setFromObject(piece);
  const size = box.getSize(new THREE.Vector3());
  const radius = Math.max(size.x, size.y, size.z) * 0.5 || 0.5;

  // мека сянка отдолу — предметът стои, а не плува
  const shadowTex = (() => {
    const c = document.createElement('canvas');
    c.width = c.height = 128;
    const g = c.getContext('2d');
    const grad = g.createRadialGradient(64, 64, 4, 64, 64, 64);
    grad.addColorStop(0, 'rgba(36,48,30,.32)');
    grad.addColorStop(1, 'rgba(36,48,30,0)');
    g.fillStyle = grad;
    g.fillRect(0, 0, 128, 128);
    return new THREE.CanvasTexture(c);
  })();
  const shadow = new THREE.Mesh(new THREE.PlaneGeometry(size.x * 1.5 + 0.2, size.z * 1.5 + 0.2),
                                new THREE.MeshBasicMaterial({map: shadowTex, transparent: true, depthWrite: false}));
  shadow.rotation.x = -Math.PI / 2;
  shadow.position.y = 0.002;
  scene.add(shadow);

  // размерите: три линии с етикети (ширина, дълбочина, височина) — от продукта, не от модела
  const dims = new THREE.Group();
  const mat = new THREE.LineBasicMaterial({color: 0x2f5bff});
  const line = (a, b) => dims.add(new THREE.Line(new THREE.BufferGeometry().setFromPoints([a, b]), mat));
  const {min, max} = box;
  const pad = radius * 0.08;
  // отпред (−Z): ширината по предния ръб, дълбочината отдясно, височината отляво
  line(new THREE.Vector3(min.x, 0.001, min.z - pad), new THREE.Vector3(max.x, 0.001, min.z - pad));
  line(new THREE.Vector3(max.x + pad, 0.001, min.z), new THREE.Vector3(max.x + pad, 0.001, max.z));
  line(new THREE.Vector3(min.x - pad, 0, min.z), new THREE.Vector3(min.x - pad, max.y, min.z));
  dims.visible = false;
  scene.add(dims);
  const [w, d, h] = product.size_mm || [size.x * 1000, size.z * 1000, size.y * 1000];
  const tags = [[label(`${cm(w)} ${t('см')}`), new THREE.Vector3(0, 0.001, min.z - pad * 2.2)],
                [label(`${cm(d)} ${t('см')}`), new THREE.Vector3(max.x + pad * 2.2, 0.001, 0)],
                [label(`${cm(h)} ${t('см')}`), new THREE.Vector3(min.x - pad * 2.2, max.y / 2, min.z)]];
  const overlay = document.createElement('div');
  overlay.style.cssText = 'position:absolute;inset:0;pointer-events:none;overflow:hidden';
  tags.forEach(([el]) => { el.hidden = true; overlay.appendChild(el); });
  holder.appendChild(overlay);

  const camera = new THREE.PerspectiveCamera(32, 1, 0.01, 100);
  const controls = new OrbitControls(camera, renderer.domElement);
  controls.enableDamping = true;
  controls.target.set(0, size.y * 0.45, 0);
  controls.minDistance = radius * 1.2;
  controls.maxDistance = radius * 8;
  controls.maxPolarAngle = Math.PI * 0.52;
  // разстоянието — да влиза целият и по тясната страна на кадъра
  const fit = () => {
    const v = THREE.MathUtils.degToRad(camera.fov / 2);
    const h = Math.atan(Math.tan(v) * camera.aspect);
    return radius * 1.15 / Math.sin(Math.min(v, h)) * (lean ? 1.15 : 1);
  };
  const home = () => {
    const dist = fit();
    camera.position.set(-dist * 0.55, size.y * 0.45 + dist * 0.3, -dist * 0.78);   // три четвърти отпред
    controls.update();
  };

  const ui = document.createElement('div');
  ui.className = 'cg-3d-ui';
  ui.innerHTML = `<p>${t('Влачете — върти · колелце — приближава')}</p>
    <span><button type="button" data-3d="dims" aria-pressed="false">${t('Размери')}</button>
    <button type="button" data-3d="front">${t('Отпред')}</button>
    <button type="button" data-3d="home">${t('Отначало')}</button></span>`;
  holder.appendChild(ui);
  ui.addEventListener('click', event => {
    const b = event.target.closest('[data-3d]');
    if(!b) return;
    if(b.dataset['3d'] === 'dims'){
      dims.visible = !dims.visible;
      tags.forEach(([el]) => { el.hidden = !dims.visible; });
      b.setAttribute('aria-pressed', String(dims.visible));
    }else if(b.dataset['3d'] === 'front'){
      const dist = camera.position.distanceTo(controls.target);
      camera.position.set(0, controls.target.y + 0.05, -dist);  // лицето на модела е към −Z
      controls.update();
    }else home();
  });

  const resize = () => {
    const {clientWidth: cw, clientHeight: ch} = holder;
    if(!cw || !ch) return;
    renderer.setSize(cw, ch, false);
    camera.aspect = cw / ch;
    camera.updateProjectionMatrix();
  };
  const observer = new ResizeObserver(resize);
  observer.observe(holder);
  resize();
  home();

  let running = true;
  const projected = new THREE.Vector3();
  const tick = () => {
    if(!running) return;
    controls.update();
    renderer.render(scene, camera);
    if(dims.visible){
      tags.forEach(([el, at]) => {
        projected.copy(at).project(camera);
        el.style.left = `${(projected.x + 1) / 2 * holder.clientWidth}px`;
        el.style.top = `${(1 - projected.y) / 2 * holder.clientHeight}px`;
      });
    }
    requestAnimationFrame(tick);
  };
  tick();

  return {
    dispose(){
      running = false;
      observer.disconnect();
      controls.dispose();
      scene.traverse(o => {
        o.geometry?.dispose();
        (Array.isArray(o.material) ? o.material : [o.material]).forEach(m => { m?.map?.dispose(); m?.dispose(); });
      });
      pmrem.dispose();
      renderer.dispose();
      renderer.forceContextLoss?.();
    },
  };
}

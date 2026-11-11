/* Dometria Studio — общото за всички раздели: заявките към сървъра, известията,
   диалозите, заглавието на страницата и 3D прегледът (един за цялото студио). */
import * as THREE from 'three';
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';
import { RoomEnvironment } from 'three/addons/environments/RoomEnvironment.js';

export const $ = (s, r = document) => r.querySelector(s);
export const $$ = (s, r = document) => [...r.querySelectorAll(s)];
const ESC = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' };
export const esc = (v) => String(v ?? '').replace(/[&<>"']/g, (c) => ESC[c]);
export const icon = (id, cls = '') => `<svg class="${cls}" aria-hidden="true"><use href="#${id}"/></svg>`;
export const pct = (v) => (v == null ? '—' : `${Math.round(v * 100)} %`);
export const cm = (mm) => (mm == null || mm === '' ? '' : String(+(mm / 10).toFixed(1)));
export const reduced = () => matchMedia('(prefers-reduced-motion: reduce)').matches;
export const cap = (s) => (s ? s[0].toUpperCase() + s.slice(1) : s);
export const money = (price, currency) => (price == null ? '—'
  : `${price.toLocaleString('bg-BG', { minimumFractionDigits: 0, maximumFractionDigits: 2 })} ${currency === 'BGN' ? 'лв.' : '€'}`);
export const STYLE = { modern: 'Модерен', nordic: 'Скандинавски', classic: 'Класически' };

export async function api(path, body) {
  const res = await fetch(path, body === undefined ? { credentials: 'same-origin' }
    : { method: 'POST', credentials: 'same-origin', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
  if (res.status === 401) { location.replace('/login'); throw new Error('влез отново'); }
  const data = await res.json().catch(() => ({ error: 'сървърът не отговори' }));
  if (!res.ok) throw new Error(data.error || `грешка ${res.status}`);
  return data;
}

export function toast(text, kind = 'ok') {
  const t = document.createElement('div');
  t.className = `toast ${kind}`;
  t.innerHTML = `<i>${icon(kind === 'ok' ? 'i-check' : 'i-x')}</i><span>${esc(cap(text))}</span>`;
  $('#toasts').append(t);
  setTimeout(() => { t.classList.add('out'); setTimeout(() => t.remove(), 300); }, kind === 'ok' ? 4000 : 7000);
}

export function busy(btn, on) {
  if (!btn) return;
  btn.classList.toggle('busy', on);
  if (on && !$('.spin', btn)) btn.insertAdjacentHTML('beforeend', '<i class="spin"></i>');
}

export function hue(text) { let h = 0; for (const ch of String(text)) h = (h * 31 + ch.codePointAt(0)) % 360; return h; }
export const initials = (s) => String(s || '?').split(/[\s@._-]+/).filter(Boolean).slice(0, 2).map((w) => w[0].toUpperCase()).join('') || '?';

export function modal({ title, html = '', ok = 'Потвърди', cancel = 'Откажи', danger = false, onOk }) {
  return new Promise((resolve) => {
    const m = document.createElement('div');
    m.className = 'modal';
    m.innerHTML = `<div class="box" role="alertdialog" aria-modal="true"><h3>${esc(title)}</h3>${html}
      <p class="m-err" role="alert" hidden></p>
      <div class="row-btns"><button class="btn" type="button" data-a="no">${esc(cancel)}</button><button class="btn ${danger ? 'danger' : 'primary'}" type="button" data-a="yes">${esc(ok)}</button></div></div>`;
    let working = false;
    const done = (v) => { removeEventListener('keydown', onKey, true); m.classList.add('out'); setTimeout(() => m.remove(), 180); resolve(v); };
    const go = async () => {
      if (working) return;
      if (!onOk) return done(true);
      working = true; busy($('[data-a="yes"]', m), true);
      try { done(await onOk(m)); } catch (er) {
        working = false; busy($('[data-a="yes"]', m), false);
        const p = $('.m-err', m); p.textContent = cap(er.message); p.hidden = false;
      }
    };
    function onKey(e) { if (e.key === 'Escape' && !working) { e.stopPropagation(); done(null); } }
    m.addEventListener('click', (e) => {
      if (working) return;
      if (e.target === m) return done(null);
      const a = e.target.closest('[data-a]')?.dataset.a;
      if (a === 'no') done(null);
      if (a === 'yes') go();
    });
    addEventListener('keydown', onKey, true);
    document.body.append(m);
    ($('textarea, input', m) || $('[data-a="yes"]', m)).focus();
  });
}

/* заглавието горе: къде съм, името и (по желание) състояние и бутони вдясно */
export function setTop(title, crumb, pill, actions = '') {
  $('#title').textContent = title;
  $('#crumb').innerHTML = crumb;
  document.title = `${title} — Dometria Studio`;
  const p = $('#pill');
  p.hidden = !pill;
  if (pill) { p.className = `st-pill ${pill[1]}`; $('span', p).textContent = pill[0]; }
  $('#top-actions').innerHTML = actions;
}

/* ---------- 3D прегледът (един за цялата страница — сменя само модела) ---------- */
export class Viewer {
  constructor() {
    this.renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true });
    this.renderer.setPixelRatio(Math.min(2, devicePixelRatio));
    this.renderer.outputColorSpace = THREE.SRGBColorSpace;
    this.renderer.toneMapping = THREE.ACESFilmicToneMapping;
    this.renderer.toneMappingExposure = 1.0;
    this.renderer.shadowMap.enabled = true;
    this.renderer.shadowMap.type = THREE.PCFShadowMap;
    this.scene = new THREE.Scene();
    const pmrem = new THREE.PMREMGenerator(this.renderer);
    this.scene.environment = pmrem.fromScene(new RoomEnvironment(), 0.04).texture;
    const sun = new THREE.DirectionalLight(0xffffff, 1.5);
    sun.position.set(2.5, 5, -3);
    sun.castShadow = true;
    sun.shadow.mapSize.set(2048, 2048);
    sun.shadow.radius = 6;
    this.sun = sun;
    this.scene.add(sun, sun.target, new THREE.HemisphereLight(0xffffff, 0xd9d4c6, 0.55));
    this.ground = new THREE.Mesh(new THREE.CircleGeometry(4, 64), new THREE.ShadowMaterial({ opacity: 0.16 }));
    this.ground.rotation.x = -Math.PI / 2;
    this.ground.receiveShadow = true;
    this.scene.add(this.ground);
    this.grid = new THREE.GridHelper(6, 30, 0x8f9684, 0xc9cbbb);         // мрежа през 20 см — мъх върху камък
    this.grid.material.transparent = true; this.grid.material.opacity = 0.5;
    this.scene.add(this.grid);
    this.camera = new THREE.PerspectiveCamera(32, 4 / 3, 0.01, 100);
    this.controls = new OrbitControls(this.camera, this.renderer.domElement);
    this.controls.enableDamping = true;
    this.controls.autoRotateSpeed = 0.9;
    this.controls.addEventListener('start', () => { this.controls.autoRotate = false; });
    this.url = null; this.root = null; this.ro = null;
    this.renderer.setAnimationLoop(() => {
      if (!this.renderer.domElement.isConnected) return;
      this.controls.update();
      this.renderer.render(this.scene, this.camera);
    });
  }
  mount(host) {
    host.prepend(this.renderer.domElement);
    this.ro?.disconnect();
    const resize = () => {
      const r = host.getBoundingClientRect();
      if (!r.width) return;
      this.renderer.setSize(r.width, r.height, false);
      this.camera.aspect = r.width / r.height;
      this.camera.updateProjectionMatrix();
    };
    this.ro = new ResizeObserver(resize); this.ro.observe(host); resize();
  }
  /* scale — (x, y, z) в сцената; за ред от каталога: ширина, височина, дълбочина */
  async load(url, { scale = null, yaw = 0 } = {}) {
    const key = `${url}|${scale}|${yaw}`;
    if (key === this.url) return false;
    this.url = key;
    const gltf = await new GLTFLoader().loadAsync(url);
    if (this.url !== key) return false;                          // докато се зареждаше, е избран друг
    if (this.root) this.scene.remove(this.root);
    this.root = gltf.scene;
    if (scale) this.root.scale.set(...scale);
    if (yaw) this.root.rotation.y = THREE.MathUtils.degToRad(yaw);
    this.root.traverse((o) => { if (o.isMesh) { o.castShadow = true; o.receiveShadow = true; } });
    this.scene.add(this.root);
    this.frame();
    return true;
  }
  rescale(scale) {
    if (!this.root) return;
    this.root.scale.set(...scale);
    this.frame(false);
  }
  clear() {
    if (this.root) this.scene.remove(this.root);
    this.root = null; this.url = null;
  }
  frame(spin = true) {
    const box = new THREE.Box3().setFromObject(this.root), size = box.getSize(new THREE.Vector3());
    const r = Math.max(size.x, size.y, size.z) || 1;
    this.controls.target.set(0, size.y / 2, 0);
    this.camera.position.set(r * 1.25, size.y * 0.75 + r * 0.55, -r * 1.75);    // лицето на модела гледа към −Z
    this.camera.near = r / 100; this.camera.far = r * 40; this.camera.updateProjectionMatrix();
    this.sun.position.set(r * 1.5, r * 3, -r * 2);
    this.sun.shadow.camera.left = this.sun.shadow.camera.bottom = -r * 1.5;
    this.sun.shadow.camera.right = this.sun.shadow.camera.top = r * 1.5;
    this.sun.shadow.camera.updateProjectionMatrix();
    this.ground.scale.setScalar(Math.max(0.6, r));
    if (spin) this.controls.autoRotate = !reduced();
  }
}
let shared = null;
export const getViewer = () => (shared ??= new Viewer());

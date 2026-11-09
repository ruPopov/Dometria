/**
 * Светът около апартамента.
 *
 * През прозореца на снимка на интериор се вижда небе и нещо отвън —
 * съседни сгради, дървета, светлините на града вечер. Бял правоъгълник на
 * мястото на прозореца издава, че е модел. Тук светът е лек и изцяло
 * процедурен: купол на небето, земя, няколко десетки сгради и дървета,
 * нарисувани с по един шейдър и по едно рисуване (instancing), без
 * текстури и без външни файлове. Сградите са поне на 38 м — достатъчно
 * далеч, за да са фон, не гледка, която някой би взел за истинска.
 *
 * Отгоре (огледът „като макет") светът не се вижда: там апартаментът стои
 * на светъл студиен фон, с меката си сянка под него.
 *
 * Време на деня: 0 — ден, 0,5 — залез, 1 — нощ; всичко между тях се
 * смесва плавно (`setTime`).
 */
import * as THREE from 'three';

const DEG = Math.PI / 180;

// детерминирано: същият свят при всяко отваряне
function hash(n){
  const x = Math.sin(n * 127.1 + 311.7) * 43758.5453;
  return x - Math.floor(x);
}

/* Цветовете на небето за трите опорни часа — линейни, преди тоналната
   крива. Денят е ярък нарочно: през прозореца небето е по-светло от
   стаята, както на всяка снимка на интериор. */
const SKY = {
  day:    {zenith: [0.32, 0.52, 0.95], horizon: [1.55, 1.68, 1.80], ground: [0.30, 0.31, 0.29],
           sun: [3.0, 2.8, 2.4], haze: 1.0},
  sunset: {zenith: [0.18, 0.22, 0.48], horizon: [1.75, 0.88, 0.45], ground: [0.16, 0.12, 0.10],
           sun: [3.2, 1.5, 0.6], haze: 1.0},
  night:  {zenith: [0.004, 0.007, 0.018], horizon: [0.030, 0.034, 0.050], ground: [0.004, 0.004, 0.005],
           sun: [0.0, 0.0, 0.0], haze: 0.0},
};
const STUDIO = {day: '#efeeea', dusk: '#1b1e18', night: '#0c0e0a'};    // фонът — в камъка на сайта (Мъх и камък, 07.11.2026)

function mix3(a, b, k){ return a.map((v, i) => v + (b[i] - v) * k); }
function skyAt(t){
  const a = t <= 0.5 ? SKY.day : SKY.sunset, b = t <= 0.5 ? SKY.sunset : SKY.night;
  const k = t <= 0.5 ? t / 0.5 : (t - 0.5) / 0.5;
  const out = {};
  for(const key of Object.keys(a)) out[key] = Array.isArray(a[key]) ? mix3(a[key], b[key], k)
                                                                   : a[key] + (b[key] - a[key]) * k;
  return out;
}

const SKY_VERT = /* glsl */`
varying vec3 vDir;
void main(){
  vDir = normalize(position);
  gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0);
}`;
const SKY_FRAG = /* glsl */`
uniform vec3 zenith, horizon, ground, sunColor, sunDir;
uniform float stars;
varying vec3 vDir;
float h21(vec2 p){ return fract(sin(dot(p, vec2(127.1, 311.7))) * 43758.5453); }
void main(){
  vec3 d = normalize(vDir);
  float up = d.y;
  vec3 c = up > 0.0 ? mix(horizon, zenith, pow(clamp(up, 0.0, 1.0), 0.45))
                    : mix(horizon * 0.55, ground, clamp(-up * 6.0, 0.0, 1.0));
  // ореолът около слънцето и лекото просветляване под него
  float s = max(dot(d, sunDir), 0.0);
  c += sunColor * (pow(s, 900.0) * 6.0 + pow(s, 12.0) * 0.28);
  // нощем — рядко звезди, само високо
  if(stars > 0.0 && up > 0.12){
    vec2 cell = floor(vec2(atan(d.z, d.x) * 180.0, up * 260.0));
    float r = h21(cell);
    c += vec3(0.9, 0.95, 1.0) * step(0.9965, r) * stars * (r - 0.9965) * 90.0 * up;
  }
  gl_FragColor = vec4(c, 1.0);
}`;

/* Сградите: боядисана фасада с прозорци на всеки етаж, осветена просто
   (слънце + небе) и потъваща в мъглата на далечината. Нощем част от
   прозорците светят топло — различни при всяка сграда. */
const BUILDING_VERT = /* glsl */`
varying vec3 vWorld;
varying vec3 vNormal;
varying float vSeed;
attribute float seed;
void main(){
  vec4 w = modelMatrix * instanceMatrix * vec4(position, 1.0);
  vWorld = w.xyz;
  vNormal = normalize(mat3(modelMatrix * instanceMatrix) * normal);
  vSeed = seed;
  gl_Position = projectionMatrix * viewMatrix * w;
}`;
const BUILDING_FRAG = /* glsl */`
uniform vec3 horizon, sunDir, sunColor, skyLight;
uniform float lit, dayK;
uniform vec3 centre;
varying vec3 vWorld;
varying vec3 vNormal;
varying float vSeed;
float h21(vec2 p){ return fract(sin(dot(p, vec2(127.1, 311.7))) * 43758.5453); }
void main(){
  vec3 n = normalize(vNormal);
  // фасадата: мазилка в тон, различен за всяка сграда
  vec3 wall = mix(vec3(0.62, 0.60, 0.56), vec3(0.78, 0.72, 0.62), fract(vSeed * 7.13));
  wall = mix(wall, vec3(0.55, 0.58, 0.62), step(0.7, fract(vSeed * 3.71)));
  float side = abs(n.x) > abs(n.z) ? vWorld.z : vWorld.x;
  vec2 g = vec2(side / 3.4, (vWorld.y + 40.0) / 3.0);
  vec2 f = fract(g);
  float isWin = step(0.18, f.x) * step(f.x, 0.82) * step(0.30, f.y) * step(f.y, 0.80);
  isWin *= step(0.1, abs(n.y) < 0.5 ? 1.0 : 0.0);
  float roof = step(0.5, n.y);
  // стъклото отразява небето — по-светло горе в прозореца, тъмно долу
  vec3 glass = mix(vec3(0.07, 0.08, 0.09), skyLight * 0.55, 0.25 + 0.5 * smoothstep(0.3, 0.8, f.y));
  glass = mix(glass, vec3(dot(glass, vec3(0.33))), 0.35);
  vec3 base = mix(wall, glass, isWin);
  base = mix(base, vec3(0.35, 0.34, 0.33), roof);
  float diff = max(dot(n, sunDir), 0.0);
  vec3 col = base * (skyLight * (0.55 + 0.25 * n.y) + sunColor * diff * 0.55);
  // нощем — топли прозорци, около всеки трети
  float on = step(0.66, h21(floor(g) + vSeed * 13.0));
  col += isWin * on * lit * vec3(1.6, 1.05, 0.55) * (0.6 + 0.4 * h21(floor(g) * 1.7));
  // въздушната перспектива: далечното избледнява към хоризонта
  float dist = length(vWorld.xz - centre.xz);
  col = mix(col, horizon, smoothstep(40.0, 230.0, dist) * 0.72 * dayK);
  gl_FragColor = vec4(col, 1.0);
}`;

const GROUND_FRAG = /* glsl */`
uniform vec3 horizon, sunColor, skyLight;
uniform float dayK, lit;
uniform vec3 centre;
varying vec3 vWorld;
float h21(vec2 p){ return fract(sin(dot(p, vec2(127.1, 311.7))) * 43758.5453); }
void main(){
  vec2 p = vWorld.xz;
  float n = h21(floor(p / 6.0)) * 0.5 + h21(floor(p / 1.5)) * 0.5;
  vec3 grass = mix(vec3(0.20, 0.27, 0.13), vec3(0.28, 0.33, 0.17), n);
  // алеите и паркингът между блоковете
  float road = step(0.72, fract((p.x + 3.0) / 46.0)) + step(0.78, fract((p.y + 11.0) / 58.0));
  vec3 col = mix(grass, vec3(0.30, 0.30, 0.31), clamp(road, 0.0, 1.0));
  col *= skyLight * 0.8 + sunColor * 0.35;
  // уличните лампи нощем — топли петна по алеите
  float lamp = smoothstep(4.0, 0.0, length(fract(p / 23.0) * 23.0 - 11.5)) * clamp(road, 0.0, 1.0);
  col += lamp * lit * vec3(0.9, 0.6, 0.3) * 0.5;
  float dist = length(p - centre.xz);
  col = mix(col, horizon, smoothstep(30.0, 260.0, dist) * 0.8 * dayK);
  gl_FragColor = vec4(col, 1.0);
}`;
const GROUND_VERT = /* glsl */`
varying vec3 vWorld;
void main(){
  vec4 w = modelMatrix * vec4(position, 1.0);
  vWorld = w.xyz;
  gl_Position = projectionMatrix * viewMatrix * w;
}`;

const TREE_VERT = /* glsl */`
varying vec3 vNormal;
varying vec3 vWorld;
varying float vSeed;
attribute float seed;
void main(){
  vec4 w = modelMatrix * instanceMatrix * vec4(position, 1.0);
  vWorld = w.xyz;
  vNormal = normalize(mat3(modelMatrix * instanceMatrix) * normal);
  vSeed = seed;
  gl_Position = projectionMatrix * viewMatrix * w;
}`;
const TREE_FRAG = /* glsl */`
uniform vec3 horizon, sunDir, sunColor, skyLight;
uniform float dayK;
uniform vec3 centre;
varying vec3 vNormal;
varying vec3 vWorld;
varying float vSeed;
void main(){
  vec3 n = normalize(vNormal);
  vec3 leaf = mix(vec3(0.14, 0.24, 0.09), vec3(0.26, 0.34, 0.12), fract(vSeed * 5.3));
  // шумата е на букети, не гладка топка
  vec3 q = vWorld * 1.3 + vSeed * 17.0;
  float clump = sin(q.x * 2.1 + sin(q.y * 1.7)) * sin(q.y * 2.3 + sin(q.z * 1.9)) * sin(q.z * 1.9 + sin(q.x * 2.2));
  leaf *= 0.82 + 0.3 * clump + 0.12 * n.y;
  float diff = max(dot(n, sunDir), 0.0);
  vec3 col = leaf * (skyLight * (0.45 + 0.35 * n.y) + sunColor * diff * 0.6);
  float dist = length(vWorld.xz - centre.xz);
  col = mix(col, horizon, smoothstep(40.0, 230.0, dist) * 0.7 * dayK);
  gl_FragColor = vec4(col, 1.0);
}`;

/* Сянката под модела е само от слънцето. ShadowMaterial смесва сенките от
   всички светлини, а лампите в стаите без прозорец светят и денем: за тях
   стените закриват цялата земя около апартамента — тя излизаше засенчена
   навсякъде и сянката на сградата не личеше (от есента). */
const SUN_SHADOW_MASK = /* glsl */`
float getShadowMask() {
  float shadow = 1.0;
  #ifdef USE_SHADOWMAP
  #if NUM_DIR_LIGHT_SHADOWS > 0
  DirectionalLightShadow directionalLight;
  #pragma unroll_loop_start
  for ( int i = 0; i < NUM_DIR_LIGHT_SHADOWS; i ++ ) {
    directionalLight = directionalLightShadows[ i ];
    shadow *= receiveShadow ? getShadow( directionalShadowMap[ i ], directionalLight.shadowMapSize, directionalLight.shadowIntensity, directionalLight.shadowBias, directionalLight.shadowRadius, vDirectionalShadowCoord[ i ] ) : 1.0;
  }
  #pragma unroll_loop_end
  #endif
  #endif
  return shadow;
}
`;
function sunShadowOnly(material){
  material.onBeforeCompile = shader => {
    shader.fragmentShader = shader.fragmentShader.replace('#include <shadowmask_pars_fragment>', SUN_SHADOW_MASK);
  };
  material.customProgramCacheKey = () => 'archi-sun-shadow-only';
  return material;
}

export class World {
  /**
   * @param {THREE.Scene} scene
   * @param {THREE.Box3} box — габаритът на апартамента
   */
  constructor(scene, box){
    this.scene = scene;
    this.centre = box.getCenter(new THREE.Vector3());
    this.floorY = box.min.y;
    this.group = new THREE.Group();
    this.group.name = 'Свят';
    this.studio = new THREE.Group();
    this.studio.name = 'Студио';
    scene.add(this.group, this.studio);

    const common = {
      horizon: {value: new THREE.Vector3()}, sunDir: {value: new THREE.Vector3(0, 1, 0)},
      sunColor: {value: new THREE.Vector3()}, skyLight: {value: new THREE.Vector3()},
      lit: {value: 0}, dayK: {value: 1}, centre: {value: this.centre},
    };
    this.common = common;

    // небето
    this.skyMaterial = new THREE.ShaderMaterial({
      vertexShader: SKY_VERT, fragmentShader: SKY_FRAG, side: THREE.BackSide, depthWrite: false,
      uniforms: {zenith: {value: new THREE.Vector3()}, horizon: common.horizon,
                 ground: {value: new THREE.Vector3()}, sunColor: common.sunColor,
                 sunDir: common.sunDir, stars: {value: 0}},
    });
    const sky = new THREE.Mesh(new THREE.SphereGeometry(460, 32, 16), this.skyMaterial);
    sky.name = 'Небе';
    sky.frustumCulled = false;
    sky.renderOrder = -10;
    sky.position.copy(this.centre);
    this.group.add(sky);

    // земята — апартаментът е на четвъртия етаж
    const groundY = this.floorY - 10.5;
    const ground = new THREE.Mesh(new THREE.CircleGeometry(440, 48).rotateX(-Math.PI / 2),
      new THREE.ShaderMaterial({vertexShader: GROUND_VERT, fragmentShader: GROUND_FRAG,
                                uniforms: {...common}}));
    ground.position.set(this.centre.x, groundY, this.centre.z);
    ground.name = 'Земя';
    this.group.add(ground);

    // сградите: пръстен от блокове, най-близкият на 38 м
    const count = 46;
    const buildings = new THREE.InstancedMesh(new THREE.BoxGeometry(1, 1, 1).translate(0, 0.5, 0),
      new THREE.ShaderMaterial({vertexShader: BUILDING_VERT, fragmentShader: BUILDING_FRAG,
                                uniforms: {...common}}), count);
    const seeds = new Float32Array(count);
    const m = new THREE.Matrix4(), q = new THREE.Quaternion(), s = new THREE.Vector3(), p = new THREE.Vector3();
    for(let i = 0; i < count; i++){
      const angle = (i / count) * Math.PI * 2 + hash(i) * 0.12;
      const dist = 38 + hash(i + 50) * 150 + (i % 3) * 22;
      const height = 12 + Math.floor(hash(i + 100) * 7) * 3 + (dist > 120 ? 12 : 0);
      s.set(14 + hash(i + 150) * 26, height, 11 + hash(i + 200) * 12);
      q.setFromAxisAngle(new THREE.Vector3(0, 1, 0), Math.round(angle / (Math.PI / 2)) * Math.PI / 2
                                                     + (hash(i + 250) - 0.5) * 0.3);
      p.set(this.centre.x + Math.cos(angle) * dist, groundY, this.centre.z + Math.sin(angle) * dist);
      m.compose(p, q, s);
      buildings.setMatrixAt(i, m);
      seeds[i] = hash(i + 300);
    }
    buildings.geometry.setAttribute('seed', new THREE.InstancedBufferAttribute(seeds, 1));
    buildings.frustumCulled = false;
    buildings.name = 'Сгради';
    this.group.add(buildings);

    // дърветата: между блоковете, по-близо от тях
    const trees = 90;
    const crowns = new THREE.InstancedMesh(new THREE.IcosahedronGeometry(1, 3),
      new THREE.ShaderMaterial({vertexShader: TREE_VERT, fragmentShader: TREE_FRAG,
                                uniforms: {...common}}), trees);
    const treeSeeds = new Float32Array(trees);
    for(let i = 0; i < trees; i++){
      const angle = hash(i + 400) * Math.PI * 2;
      const dist = 30 + hash(i + 500) * 80;
      const r = 1.8 + hash(i + 600) * 1.8;
      s.set(r, r * (1.2 + hash(i + 650) * 0.5), r);
      p.set(this.centre.x + Math.cos(angle) * dist, groundY + 2.5 + r, this.centre.z + Math.sin(angle) * dist);
      m.compose(p, new THREE.Quaternion(), s);
      crowns.setMatrixAt(i, m);
      treeSeeds[i] = hash(i + 700);
    }
    crowns.geometry.setAttribute('seed', new THREE.InstancedBufferAttribute(treeSeeds, 1));
    crowns.frustumCulled = false;
    crowns.name = 'Дървета';
    this.group.add(crowns);

    /* Студиото: сянката на апартамента върху безкраен светъл под. Самият
       под е невидим — остава само сянката, фонът е градиент. */
    const catcher = new THREE.Mesh(new THREE.PlaneGeometry(120, 120).rotateX(-Math.PI / 2), sunShadowOnly(
                                   new THREE.ShadowMaterial({opacity: 0.16, depthWrite: false})));
    catcher.position.set(this.centre.x, this.floorY - 0.002, this.centre.z);
    catcher.receiveShadow = true;
    catcher.name = 'Сянка под модела';
    catcher.raycast = () => {};
    this.studio.add(catcher);
    this.backdrop = this._backdrop();

    this.group.traverse(node => { node.raycast = () => {}; });
    this.interior = false;
    this.t = 0;
    this.sunDir = new THREE.Vector3(0.8, 0.45, 0.35).normalize();
  }

  /* Фонът отгоре: радиален градиент — по-светло зад модела, по-тъмно към
     ръбовете. Рисува се веднъж за всяко време на деня. */
  _backdrop(){
    const canvas = document.createElement('canvas');
    canvas.width = canvas.height = 256;
    const texture = new THREE.CanvasTexture(canvas);
    texture.colorSpace = THREE.SRGBColorSpace;
    this._paintBackdrop = (inner, outer) => {
      const g = canvas.getContext('2d');
      const grad = g.createRadialGradient(128, 110, 10, 128, 128, 190);
      grad.addColorStop(0, inner);
      grad.addColorStop(1, outer);
      g.fillStyle = grad;
      g.fillRect(0, 0, 256, 256);
      texture.needsUpdate = true;
    };
    return texture;
  }

  /** Отвътре — светът; отвън — студиото. `transparent` — без фон (вграден в сайта). */
  setInterior(inside, transparent = false){
    this.interior = inside;
    this.transparent = transparent;
    this.group.visible = inside;
    this.studio.visible = !inside;
    this.scene.background = inside || transparent ? null : this.backdrop;
  }

  /** Посоката на слънцето (към слънцето). */
  setSun(direction){
    this.sunDir.copy(direction).normalize();
  }

  /** 0 — ден, 0,5 — залез, 1 — нощ. */
  setTime(t){
    this.t = t;
    const k = skyAt(t);
    const u = this.skyMaterial.uniforms;
    u.zenith.value.fromArray(k.zenith);
    u.ground.value.fromArray(k.ground);
    u.stars.value = THREE.MathUtils.smoothstep(t, 0.75, 1.0);
    this.common.horizon.value.fromArray(k.horizon);
    this.common.sunColor.value.fromArray(k.sun);
    this.common.sunDir.value.copy(this.sunDir);
    // светлината от небето върху сградите и дърветата
    this.common.skyLight.value.fromArray(mix3(k.zenith, k.horizon, 0.5)).multiplyScalar(0.8);
    this.common.lit.value = THREE.MathUtils.smoothstep(t, 0.45, 0.95);
    this.common.dayK.value = k.haze + 0.15;
    // студиото
    const inner = t < 0.5 ? new THREE.Color(STUDIO.day).lerp(new THREE.Color(STUDIO.dusk), t / 0.5)
                          : new THREE.Color(STUDIO.dusk).lerp(new THREE.Color(STUDIO.night), (t - 0.5) / 0.5);
    const outer = inner.clone().multiplyScalar(t < 0.5 ? 0.9 : 0.75);
    this._paintBackdrop('#' + inner.getHexString(), '#' + outer.getHexString());
    this.studio.children[0].material.opacity = 0.16 * (1 - THREE.MathUtils.smoothstep(t, 0.3, 0.7));
  }
}

export {DEG};

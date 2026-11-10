/**
 * Засенчване в ъглите (screen-space ambient occlusion).
 *
 * Там, където две повърхности се срещат — стена и под, мебел и стена,
 * възглавница и седалка — околната светлина стига по-малко. Окото чете
 * по това дълбочината на стаята; без него всичко изглежда залепено и
 * плоско. Истинското засенчване се смята с лъчи; тук е приближението,
 * което се ползва в игрите: по дълбочината на кадъра се гледа колко от
 * съседните точки са „пред" повърхността.
 *
 * Стъпките: сцената се рисува в текстура (с дълбочина), от дълбочината
 * се смята засенчването на половин разделителна способност, изглажда се
 * в две посоки без да прелива през ръбове, и накрая цветът се умножава
 * по него — тогава се прилагат тоналната крива и sRGB, както ги прилага
 * three.js при рисуване направо на екрана.
 *
 * Същият проход довършва кадъра като фотограф (`grade`):
 *  - меко сияние около лампите и лентите (bloom) — само от това, което е
 *    по-ярко от бялото в кадъра, на четвърт и осмина разделителна способност;
 *  - тонална крива, после лека корекция: контраст, наситеност, топлина
 *    на бялото и винетка. Числата са малки нарочно — целта е снимка на
 *    интериор, не филтър.
 *
 * Без външни файлове: само three.js, който огледът вече има.
 */
import * as THREE from 'three';

const QUAD_VERT = /* glsl */`
varying vec2 vUv;
void main(){ vUv = uv; gl_Position = vec4(position.xy, 0.0, 1.0); }`;

// позиция в пространството на камерата от дълбочината на кадъра
const VIEW_POS = /* glsl */`
uniform sampler2D tDepth;
uniform mat4 invProjection;
vec3 viewPos(vec2 uv){
  float d = texture2D(tDepth, uv).x;
  vec4 ndc = vec4(uv * 2.0 - 1.0, d * 2.0 - 1.0, 1.0);
  vec4 v = invProjection * ndc;
  return v.xyz / v.w;
}`;

const AO_FRAG = /* glsl */`
varying vec2 vUv;
uniform vec2 texel;          // 1/размер на дълбочината
uniform float radius;        // м
uniform float projScale;     // пиксели на метър на разстояние 1
uniform float intensity;
${VIEW_POS}
float ign(vec2 p){ return fract(52.9829189 * fract(dot(p, vec2(0.06711056, 0.00583715)))); }
// Центърът на пиксел от половинната разделителна способност пада точно на
// границата между пикселите на дълбочината; без прищипване вземането
// скачаше ту наляво, ту надясно и нормалата излизаше на отвесни линии.
vec2 snap(vec2 uv){ return (floor(uv / texel) + 0.5) * texel; }
void main(){
  vec2 uv0 = snap(vUv);
  float d = texture2D(tDepth, uv0).x;
  if(d >= 0.99999){ gl_FragColor = vec4(1.0); return; }
  vec3 p = viewPos(uv0);
  // нормалата — от по-близкия съсед във всяка посока: така ръбът на
  // предмета не взима наклона на стената зад него
  vec3 pr = viewPos(uv0 + vec2(texel.x, 0.0)), pl = viewPos(uv0 - vec2(texel.x, 0.0));
  vec3 pu = viewPos(uv0 + vec2(0.0, texel.y)), pd = viewPos(uv0 - vec2(0.0, texel.y));
  vec3 dx = abs(pr.z - p.z) < abs(p.z - pl.z) ? pr - p : p - pl;
  vec3 dy = abs(pu.z - p.z) < abs(p.z - pd.z) ? pu - p : p - pd;
  vec3 n = normalize(cross(dx, dy));
  float screenR = radius * projScale / max(-p.z, 0.1);
  screenR = min(screenR, 90.0);
  const int N = 14;
  float turn = ign(gl_FragCoord.xy) * 6.2831853;
  float ao = 0.0;
  for(int i = 0; i < N; i++){
    float a = (float(i) + 0.5) / float(N);
    float ang = turn + float(i) * 2.3999632;
    vec2 off = vec2(cos(ang), sin(ang)) * a * screenR * texel;
    vec3 q = viewPos(snap(uv0 + off));
    vec3 v = q - p;
    float vv = dot(v, v);
    float vn = dot(v, n);
    float fall = max(0.0, 1.0 - vv / (radius * radius));
    // ъглово отместване: проба почти в равнината на повърхността не е
    // препятствие — по равна стена под остър ъгъл неточността на
    // дълбочината иначе излизаше на отвесни ивици
    ao += fall * max(0.0, vn - 0.2 * sqrt(vv) - 0.01 * -p.z) / (vv + 0.02);
  }
  ao = clamp(1.0 - 2.0 * intensity * ao / float(N), 0.0, 1.0);
  gl_FragColor = vec4(vec3(ao), 1.0);
}`;

const BLUR_FRAG = /* glsl */`
varying vec2 vUv;
uniform sampler2D tAO;
uniform vec2 dir;            // стъпка в uv
${VIEW_POS}
void main(){
  float z0 = viewPos(vUv).z;
  // наклонът на повърхността по посоката на изглаждането: по стена, гледана
  // под остър ъгъл, дълбочината се мени бързо и сравнението с централната
  // точка спираше изглаждането — шумът оставаше на отвесни ивици
  float slope = (viewPos(vUv + dir).z - viewPos(vUv - dir).z) * 0.5;
  float sum = 0.0, w = 0.0;
  for(int i = -4; i <= 4; i++){
    vec2 uv = vUv + dir * float(i);
    float z = viewPos(uv).z;
    // не прелива през ръб: съсед извън равнината почти не тежи
    float k = exp(-float(i * i) / 10.0) / (1.0 + 60.0 * abs(z - (z0 + slope * float(i))));
    sum += texture2D(tAO, uv).x * k;
    w += k;
  }
  gl_FragColor = vec4(vec3(sum / w), 1.0);
}`;

// ярката част на кадъра — плавно над прага, за да няма ръб
const BRIGHT_FRAG = /* glsl */`
varying vec2 vUv;
uniform sampler2D tColor;
uniform vec2 texel;          // на изходния кадър
uniform float threshold;
void main(){
  vec3 c = vec3(0.0);
  // четири проби — свиването до четвърт не губи тънката LED лента
  c += texture2D(tColor, vUv + texel * vec2(-1.0, -1.0)).rgb;
  c += texture2D(tColor, vUv + texel * vec2( 1.0, -1.0)).rgb;
  c += texture2D(tColor, vUv + texel * vec2(-1.0,  1.0)).rgb;
  c += texture2D(tColor, vUv + texel * vec2( 1.0,  1.0)).rgb;
  c *= 0.25;
  // невалидна точка (NaN, безкрайност) иначе се размазва в черно петно
  if(any(isnan(c)) || any(isinf(c))) c = vec3(0.0);
  c = min(c, vec3(32.0));
  float l = max(max(c.r, c.g), c.b);
  float k = clamp((l - threshold) / max(threshold, 1e-3), 0.0, 1.0);
  gl_FragColor = vec4(c * k * k, 1.0);
}`;

const GLOW_BLUR_FRAG = /* glsl */`
varying vec2 vUv;
uniform sampler2D tIn;
uniform vec2 dir;
void main(){
  vec3 s = texture2D(tIn, vUv).rgb * 0.2270270;
  s += (texture2D(tIn, vUv + dir * 1.3846154).rgb + texture2D(tIn, vUv - dir * 1.3846154).rgb) * 0.3162162;
  s += (texture2D(tIn, vUv + dir * 3.2307692).rgb + texture2D(tIn, vUv - dir * 3.2307692).rgb) * 0.0702703;
  gl_FragColor = vec4(s, 1.0);
}`;

const OUT_FRAG = /* glsl */`
varying vec2 vUv;
uniform sampler2D tColor;
uniform sampler2D tAO;
uniform sampler2D tDepth;
uniform sampler2D tGlowA;
uniform sampler2D tGlowB;
uniform float strength;
uniform float glow;          // сила на сиянието
uniform float contrast;      // 1 — без промяна
uniform float saturation;
uniform vec3 balance;        // бялото — умножител по канали
uniform float vignette;      // 0 — без
uniform float aspect;
float luma(vec3 c){ return dot(c, vec3(0.2126, 0.7152, 0.0722)); }
void main(){
  vec4 c = texture2D(tColor, vUv);
  if(any(isnan(c.rgb))) c.rgb = vec3(0.0);
  float ao = mix(1.0, texture2D(tAO, vUv).x, strength);
  vec3 col = c.rgb * ao;
  col += (texture2D(tGlowA, vUv).rgb * 0.65 + texture2D(tGlowB, vUv).rgb * 0.35) * glow;
  bool sky = texture2D(tDepth, vUv).x >= 0.99999;
  // фонът не минава през тоналната крива — така го рисува и three.js,
  // когато рисува направо на екрана; иначе светлият фон посивява
  #ifdef TONE_MAPPING
  if(!sky) col = toneMapping(col);
  #endif
  col = clamp(col, 0.0, 1.0);
  // корекцията е в перцептивното пространство (≈ sRGB), където „контраст"
  // значи това, което вижда окото
  vec3 g = pow(col * balance, vec3(1.0 / 2.2));
  g = mix(vec3(0.5), g, contrast);
  g = mix(vec3(luma(g)), g, saturation);
  vec2 q = (vUv - 0.5) * vec2(aspect, 1.0);
  g *= 1.0 - vignette * smoothstep(0.35, 1.05, length(q) * 1.15);
  col = pow(clamp(g, 0.0, 1.0), vec3(2.2));
  gl_FragColor = linearToOutputTexel(vec4(col, c.a));
}`;

// Корекцията на кадъра по подразбиране — дневна снимка на интериор.
export const GRADE_DAY = {glow: 0.35, threshold: 1.0, contrast: 1.06, saturation: 1.03,
                          balance: [1.0, 1.0, 1.0], vignette: 0.16};

export class Occlusion {
  constructor(renderer, {radius = 0.5, intensity = 1.0, strength = 0.75} = {}){
    this.renderer = renderer;
    this.enabled = true;
    const make = (w, h, extra = {}) => new THREE.WebGLRenderTarget(w, h, {
      type: THREE.HalfFloatType, minFilter: THREE.LinearFilter, magFilter: THREE.LinearFilter,
      depthBuffer: false, ...extra});
    this.sceneTarget = make(1, 1, {samples: 4, depthBuffer: true});
    this.sceneTarget.depthTexture = new THREE.DepthTexture(1, 1, THREE.FloatType);
    this.aoTarget = make(1, 1);
    this.blurTarget = make(1, 1);

    this.quadScene = new THREE.Scene();
    this.quadCamera = new THREE.OrthographicCamera(-1, 1, 1, -1, 0, 1);
    this.quad = new THREE.Mesh(new THREE.PlaneGeometry(2, 2));
    this.quad.frustumCulled = false;
    this.quadScene.add(this.quad);

    const depth = {tDepth: {value: this.sceneTarget.depthTexture},
                   invProjection: {value: new THREE.Matrix4()}};
    this.aoMaterial = new THREE.ShaderMaterial({
      vertexShader: QUAD_VERT, fragmentShader: AO_FRAG, depthTest: false, depthWrite: false,
      uniforms: {...depth, texel: {value: new THREE.Vector2()}, radius: {value: radius},
                 projScale: {value: 1}, intensity: {value: intensity}},
    });
    this.blurMaterial = new THREE.ShaderMaterial({
      vertexShader: QUAD_VERT, fragmentShader: BLUR_FRAG, depthTest: false, depthWrite: false,
      uniforms: {...depth, tAO: {value: null}, dir: {value: new THREE.Vector2()}},
    });
    // сиянието: ярката част на четвърт и на осмина от кадъра
    this.glowA = make(1, 1); this.glowA2 = make(1, 1);
    this.glowB = make(1, 1); this.glowB2 = make(1, 1);
    this.brightMaterial = new THREE.ShaderMaterial({
      vertexShader: QUAD_VERT, fragmentShader: BRIGHT_FRAG, depthTest: false, depthWrite: false,
      uniforms: {tColor: {value: null}, texel: {value: new THREE.Vector2()}, threshold: {value: 1.0}},
    });
    this.glowBlurMaterial = new THREE.ShaderMaterial({
      vertexShader: QUAD_VERT, fragmentShader: GLOW_BLUR_FRAG, depthTest: false, depthWrite: false,
      uniforms: {tIn: {value: null}, dir: {value: new THREE.Vector2()}},
    });
    this.outMaterial = new THREE.ShaderMaterial({
      vertexShader: QUAD_VERT, fragmentShader: OUT_FRAG, depthTest: false, depthWrite: false,
      transparent: true, blending: THREE.NoBlending,
      uniforms: {tColor: {value: this.sceneTarget.texture}, tAO: {value: this.aoTarget.texture},
                 tDepth: {value: this.sceneTarget.depthTexture}, strength: {value: strength},
                 tGlowA: {value: this.glowA.texture}, tGlowB: {value: this.glowB.texture},
                 glow: {value: 0}, contrast: {value: 1}, saturation: {value: 1},
                 balance: {value: new THREE.Vector3(1, 1, 1)}, vignette: {value: 0},
                 aspect: {value: 1}},
    });
    this.grade = {...GRADE_DAY};
    this.size = new THREE.Vector2();
  }

  setSize(width, height){
    const w = Math.max(1, Math.round(width)), h = Math.max(1, Math.round(height));
    if(this.size.x === w && this.size.y === h) return;
    this.size.set(w, h);
    this.sceneTarget.setSize(w, h);
    this.aoTarget.setSize(Math.ceil(w / 2), Math.ceil(h / 2));
    this.blurTarget.setSize(Math.ceil(w / 2), Math.ceil(h / 2));
    [this.glowA, this.glowA2].forEach(r => r.setSize(Math.ceil(w / 4), Math.ceil(h / 4)));
    [this.glowB, this.glowB2].forEach(r => r.setSize(Math.ceil(w / 8), Math.ceil(h / 8)));
  }

  /** Корекцията на кадъра: частично — останалото се пази. */
  setGrade(grade){
    Object.assign(this.grade, grade);
  }

  _glow(){
    const g = this.grade;
    if(!(g.glow > 0)) return;
    const b = this.brightMaterial.uniforms;
    b.tColor.value = this.sceneTarget.texture;
    b.texel.value.set(1 / this.size.x, 1 / this.size.y);
    b.threshold.value = g.threshold;
    this._pass(this.brightMaterial, this.glowA);
    const blur = (from, via, target) => {
      const u = this.glowBlurMaterial.uniforms;
      u.tIn.value = from.texture;
      u.dir.value.set(1 / from.width, 0);
      this._pass(this.glowBlurMaterial, via);
      u.tIn.value = via.texture;
      u.dir.value.set(0, 1 / from.height);
      this._pass(this.glowBlurMaterial, target);
    };
    blur(this.glowA, this.glowA2, this.glowA);
    // осминката — от вече размазаната четвърт: по-широк, по-слаб ореол
    const u = this.glowBlurMaterial.uniforms;
    u.tIn.value = this.glowA.texture;
    u.dir.value.set(0, 0);
    this._pass(this.glowBlurMaterial, this.glowB);
    blur(this.glowB, this.glowB2, this.glowB);
  }

  _pass(material, target){
    this.quad.material = material;
    this.renderer.setRenderTarget(target);
    this.renderer.render(this.quadScene, this.quadCamera);
  }

  /* Нивото на качество — огледът го сваля само, когато кадрите на
     устройството са бавни: 0 — всичко; 1 — без изглаждането на ръбовете
     (MSAA); 2 — и без сиянието около лампите; 3 — и без засенчването в
     ъглите. Картината остава същата, само по-проста. */
  setQuality(level){
    this.quality = Math.max(0, Math.min(3, level | 0));
    const samples = this.quality >= 1 ? 0 : 4;
    if(this.sceneTarget.samples !== samples){
      this.sceneTarget.samples = samples;
      this.sceneTarget.dispose();
    }
    this.enabled = this.quality < 3 && this.enabled !== false;
    return this.quality;
  }

  render(scene, camera){
    const r = this.renderer;
    if(!this.enabled){
      r.setRenderTarget(null);
      r.render(scene, camera);
      return;
    }
    const size = r.getDrawingBufferSize(new THREE.Vector2());
    this.setSize(size.x, size.y);

    r.setRenderTarget(this.sceneTarget);
    r.render(scene, camera);

    const inv = camera.projectionMatrixInverse;
    [this.aoMaterial, this.blurMaterial].forEach(m => m.uniforms.invProjection.value.copy(inv));
    const u = this.aoMaterial.uniforms;
    u.texel.value.set(1 / this.size.x, 1 / this.size.y);
    // колко пиксела е един метър на разстояние 1 м пред камерата
    u.projScale.value = camera.projectionMatrix.elements[5] * this.size.y * 0.5;
    this._pass(this.aoMaterial, this.aoTarget);

    const b = this.blurMaterial.uniforms;
    b.tAO.value = this.aoTarget.texture;
    b.dir.value.set(1.5 / this.size.x, 0);
    this._pass(this.blurMaterial, this.blurTarget);
    b.tAO.value = this.blurTarget.texture;
    b.dir.value.set(0, 1.5 / this.size.y);
    this._pass(this.blurMaterial, this.aoTarget);

    if(!(this.quality >= 2)) this._glow();
    const o = this.outMaterial.uniforms, g = this.grade;
    o.glow.value = this.quality >= 2 ? 0 : (g.glow || 0);
    o.contrast.value = g.contrast;
    o.saturation.value = g.saturation;
    o.balance.value.fromArray(g.balance);
    o.vignette.value = g.vignette;
    o.aspect.value = this.size.x / this.size.y;
    this._pass(this.outMaterial, null);
  }
}

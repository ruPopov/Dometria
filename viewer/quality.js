/* Качеството по устройство.

   Огледът се отваря на мощен компютър, на лаптоп с вградена видеокарта и на
   телефон. Една и съща сцена не може да е еднакво скъпа навсякъде, затова
   тук има три профила — HIGH, BALANCED и PERFORMANCE. Профилът решава колко
   прозорци светят със сянка, колко лампи хвърлят сянка, колко са големи
   картите на сенките и в какви граници се движи плътността на пикселите.
   Самите лампи са еднакво много навсякъде: с по-малко нощем дневната
   потъмняваше (сравнено на кадър). Красотата не се пипа:
   светлината на небето, лампите, материалите и довършването на кадъра са
   същите — по-слабото устройство пести от неща, които окото не вижда
   (далечните прозорци, излишната острота на сенките, пикселите отвъд
   екрана).

   Профилът се познава по видеокартата (името ѝ от WebGL), ядрата и
   паметта; после се проверява с истинските кадри — ако дори с най-ниската
   плътност устройството не стига целта, профилът слиза с едно стъпало.
   Обратно се връща само до познатия при отваряне и само след дълго
   спокойствие (хистерезис), иначе картината би пулсирала.

   `?quality=high|balanced|performance` заковава профила (за проверки и за
   сравнение); `?perf=1` показва панел с числата. Нищо не се праща никъде. */

export const PROFILES = {
  high: {
    name: 'HIGH',
    // целта е 60 кадъра; плътността — до 1,5 (ретина) и до ~4,5 Mpx, не под 0,8
    targetMs: 17, maxRatio: 1.5, maxPixels: 4.5e6, minRatio: 0.8,
    sunShadow: 4096,
    windows: 6, windowShadow: 1024, windowRadius: 3,
    lampShadows: {spot: 2, point: 1},
  },
  balanced: {
    name: 'BALANCED',
    targetMs: 22, maxRatio: 1.5, maxPixels: 3.0e6, minRatio: 0.7,
    sunShadow: 2048,
    windows: 5, windowShadow: 1024, windowRadius: 3,
    lampShadows: {spot: 2, point: 1},
  },
  performance: {
    name: 'PERFORMANCE',
    // 30 кадъра стигат за разглеждане; под 0,65 картината става мътна.
    // Таванът е в пиксели, не в плътност: на телефона 1,5 е по-малко
    // пиксели от 1 на голям екран
    targetMs: 30, maxRatio: 1.5, maxPixels: 2.1e6, minRatio: 0.65,
    sunShadow: 2048,
    // четири: стаята с най-много отвори в примера (хол с кухня) ги има всичките
    windows: 4, windowShadow: 1024, windowRadius: 3,
    lampShadows: {spot: 1, point: 1},
  },
};
const ORDER = ['performance', 'balanced', 'high'];

/* Името на видеокартата. Chrome и Edge дават истинското; Firefox и Safari
   понякога само „WebKit WebGL“ — тогава решават ядрата и паметта. */
export function gpuName(gl){
  try{
    const ext = gl.getExtension('WEBGL_debug_renderer_info');
    return String(ext ? gl.getParameter(ext.UNMASKED_RENDERER_WEBGL) : gl.getParameter(gl.RENDERER)) || '';
  }catch{ return ''; }
}

/* Профилът при отваряне — само по това, което браузърът казва за машината. */
export function guessProfile(gpu, nav = navigator){
  const g = gpu.toLowerCase();
  const cores = nav.hardwareConcurrency || 4;
  const memory = nav.deviceMemory || 8;           // само Chrome; иначе не пречи
  const touch = (nav.maxTouchPoints || 0) > 0 && !!globalThis.matchMedia?.('(pointer: coarse)').matches;
  // софтуерно рисуване — без видеокарта
  if(/swiftshader|llvmpipe|softpipe|software|microsoft basic/.test(g)) return 'performance';
  // телефони и таблети
  if(touch || /mali|adreno|powervr|apple gpu|videocore/.test(g)) return memory >= 6 && /apple gpu|adreno \(tm\) 7[3-9]/.test(g)
    ? 'balanced' : 'performance';
  if(memory <= 4 || cores <= 4) return 'performance';
  // отделни видеокарти и Apple M (с много ядра)
  if(/nvidia|geforce|quadro|rtx|radeon rx|radeon pro|arc\(tm\) a|intel\(r\) arc a/.test(g)) return 'high';
  if(/apple m\d (pro|max|ultra)/.test(g)) return 'high';
  // вградени: Iris Xe, Radeon в процесора, Apple M — средата
  if(/iris|radeon|apple m\d|arc/.test(g)) return 'balanced';
  // старите вградени Intel (HD, UHD, Alder Lake-N)
  if(/intel/.test(g)) return 'performance';
  return cores >= 8 ? 'balanced' : 'performance';
}

/* Плътността на пикселите и профилът — по истинските кадри.

   Всяка половин секунда се гледа средното време на кадър. Над целта (с
   15 % отстъп) плътността слиза с 0,1–0,25; под 70 % от целта, задържано 2 s,
   се качва с 0,05 — бавно нагоре, бързо надолу. Ако качването веднага
   доведе до сваляне, следващото чака двойно повече: така не се люшка.
   Стигнала долната граница и пак бавно 2 s — профилът слиза.

   Ако по-малко пиксели не помагат (кадърът чака процесора — много мрежи и
   материали, напр. общият изглед), острота се губи напразно: плътността се
   връща и не слиза повече, докато изгледът не се смени (`reset`). */
export class QualityManager {
  constructor({renderer, gpu, forced, devicePixelRatio = 1, viewport = () => [innerWidth, innerHeight], nav,
               onProfile, onRatio, onExhausted}){
    this.renderer = renderer;
    this.gpu = gpu;
    this.forced = forced && PROFILES[forced] ? forced : null;
    this.detected = this.forced || guessProfile(gpu, nav);
    this.key = this.detected;
    this.dpr = devicePixelRatio;
    this.onProfile = onProfile;
    this.onRatio = onRatio;
    this.onExhausted = onExhausted;
    this.viewport = viewport;
    this.window = {sum: 0, n: 0, worst: 0};
    this.frames = [];               // последните времена за панела
    this.calm = 0;                  // колко секунди кадрите са под целта
    this.slowAtFloor = 0;           // колко секунди е бавно при най-ниската плътност
    this.hold = 0;                  // докога не се качва след сваляне
    this.backoff = 3;
    this.lastUp = -1e9;
    this.time = 0;
    this.ratio = this.maxRatio();
    this.paused = false;
    this.warm = 2;                  // първите секунди превеждат шейдъри и качват текстури
    this.trial = null;              // последното сваляне — помогна ли
    this.floor = 0;                 // под това не слиза (пикселите не помагат)
  }
  /* Нов изглед (разходка ↔ отгоре) — друго е тясното място. */
  reset(){
    this.floor = 0;
    this.trial = null;
    this.calm = this.slowAtFloor = 0;
    this.warm = Math.max(this.warm, 1);
    this.window.sum = this.window.n = 0;
  }
  get profile(){ return PROFILES[this.key]; }
  maxRatio(){
    const [w, h] = this.viewport();
    const byPixels = Math.sqrt(this.profile.maxPixels / Math.max(1, w * h));
    // не под 1 на обикновен екран заради пикселите — там пести долната граница
    return Math.max(Math.min(1, this.dpr), Math.min(this.dpr, this.profile.maxRatio, byPixels));
  }
  minRatio(){ return Math.min(this.maxRatio(), Math.max(this.profile.minRatio, this.floor)); }

  setRatio(value){
    const next = Math.round(Math.max(this.minRatio(), Math.min(this.maxRatio(), value)) * 100) / 100;
    if(next === this.ratio && this.renderer.getPixelRatio() === next) return false;
    this.ratio = next;
    this.renderer.setPixelRatio(next);
    this.onRatio?.(next);
    return true;
  }

  setProfile(key, reason){
    if(!PROFILES[key] || key === this.key) return;
    this.key = key;
    this.calm = this.slowAtFloor = 0;
    this.warm = 1.5;
    this.onProfile?.(this.profile, reason);
    // новите граници на плътността
    this.setRatio(this.ratio);
  }

  /* Едно време на кадър (в секунди). Скрит раздел, пауза и дълги замръзвания
     (зареждане, превеждане на шейдъри) не са бавна видеокарта. */
  sample(delta){
    if(this.paused || globalThis.document?.hidden || delta <= 0) return;
    this.frames.push(delta * 1000);
    if(this.frames.length > 120) this.frames.shift();
    if(delta > 0.25) return;
    if(this.warm > 0){ this.warm -= delta; return; }
    this.time += delta;
    const w = this.window;
    w.sum += delta; w.n++;
    if(w.sum < 0.5) return;
    const ms = (w.sum / w.n) * 1000;
    const span = w.sum;
    w.sum = w.n = 0;
    this.adapt(ms, span);
  }

  adapt(ms, span){
    const target = this.profile.targetMs;
    if(this.trial){
      // две половинки секунда след смяната — едната е шумна
      const trial = this.trial;
      trial.after.push(ms);
      if(trial.after.length < 2) return;
      this.trial = null;
      ms = (trial.after[0] + trial.after[1]) / 2;
      if(ms > trial.ms * 0.93){
        // седем процента по-малко пиксели не дадоха и 7 % — не е видеокартата
        this.floor = trial.from;
        this.setRatio(trial.from);
        return;
      }
    }
    if(ms > target * 1.15){
      this.calm = 0;
      if(this.time - this.lastUp < 2) this.backoff = Math.min(60, this.backoff * 2);
      this.hold = this.time + this.backoff;
      if(this.ratio > this.minRatio() + 1e-3){
        // колкото по-далеч от целта, толкова по-голяма стъпка (до 0,25)
        const step = Math.min(0.25, Math.max(0.1, (ms / target - 1) * 0.25));
        const from = this.ratio;
        if(this.setRatio(this.ratio - step)){
          this.trial = {from, ms, after: []};
          this.warm = 0.25;           // новият размер на целите за рисуване
        }
        this.slowAtFloor = 0;
      }else if(!this.forced && !this.floor){
        // (стената е процесорът — по-малко светлини не биха помогнали)
        this.slowAtFloor += span;
        const lower = ORDER[ORDER.indexOf(this.key) - 1];
        if(this.slowAtFloor >= 2){
          if(lower) this.setProfile(lower, `${ms.toFixed(0)} ms`);
          else if(this.onExhausted?.(ms)) this.slowAtFloor = 0;
        }
      }
      return;
    }
    this.slowAtFloor = 0;
    if(ms < target * 0.7){
      this.calm += span;
      if(this.calm >= 2 && this.time >= this.hold){
        this.calm = 0;
        if(this.ratio < this.maxRatio() - 1e-3){
          this.setRatio(this.ratio + 0.05);
          this.lastUp = this.time;
        }else if(!this.forced && ORDER.indexOf(this.key) < ORDER.indexOf(this.detected) && ms < target * 0.5){
          // обратно към познатия профил — само при голям запас
          this.setProfile(ORDER[ORDER.indexOf(this.key) + 1], `${ms.toFixed(0)} ms`);
          this.lastUp = this.time;
        }
      }
    }else this.calm = 0;
  }

  stats(){
    const f = [...this.frames].sort((a, b) => a - b);
    const avg = f.length ? f.reduce((s, x) => s + x, 0) / f.length : 0;
    return {fps: avg ? 1000 / avg : 0, ms: avg, p95: f.length ? f[Math.floor(f.length * 0.95)] : 0};
  }
}

/* Панелът с числата (`?perf=1`). Броенето е на целия кадър — сенките,
   засенчването и довършването са отделни рисувания, затова броячите на
   three.js се нулират ръчно в началото на кадъра (`frameStart`). */
export class PerfPanel {
  constructor(renderer, quality, extra = () => ({})){
    this.renderer = renderer;
    this.quality = quality;
    this.extra = extra;
    renderer.info.autoReset = false;
    this.box = document.createElement('pre');
    this.box.className = 'perf-panel';
    this.box.setAttribute('aria-hidden', 'true');
    // на телефона горе е заглавието и лентата с бутоните — панелът е долу
    const narrow = (globalThis.innerWidth || 1024) < 700;
    Object.assign(this.box.style, {
      position: 'fixed', left: '10px', zIndex: 60, margin: 0, padding: '8px 10px',
      fontSize: narrow ? '10px' : '11px', ...(narrow ? {bottom: '10px'} : {top: '64px'}),
      maxWidth: 'calc(100vw - 20px)', overflow: 'hidden', boxSizing: 'border-box',
      fontFamily: 'ui-monospace, SFMono-Regular, Menlo, Consolas, monospace', lineHeight: 1.45, color: '#e8efe2',
      background: 'rgba(28, 34, 24, 0.82)', borderRadius: '8px', pointerEvents: 'none',
      whiteSpace: 'pre', backdropFilter: 'blur(6px)',
    });
    document.body.appendChild(this.box);
    this.last = 0;
    this.frame = {calls: 0, triangles: 0};
  }
  frameStart(){
    const r = this.renderer.info.render;
    this.frame = {calls: r.calls, triangles: r.triangles};
    this.renderer.info.reset();
  }
  update(now){
    if(now - this.last < 500) return;
    this.last = now;
    const q = this.quality, s = q.stats(), info = this.renderer.info, x = this.extra();
    const heap = performance.memory ? `${(performance.memory.usedJSHeapSize / 1048576).toFixed(0)} MB` : '—';
    const lines = [
      `${s.fps.toFixed(0).padStart(3)} fps  ${s.ms.toFixed(1)} ms  p95 ${s.p95.toFixed(0)} ms`,
      `profile   ${q.profile.name}${q.forced ? ' (forced)' : q.key !== q.detected ? ` (from ${PROFILES[q.detected].name})` : ''}`,
      `ratio     ${q.ratio.toFixed(2)}  [${q.minRatio().toFixed(2)}–${q.maxRatio().toFixed(2)}]  ${this.renderer.domElement.width}×${this.renderer.domElement.height}`,
      `draws     ${this.frame.calls}   tris ${(this.frame.triangles / 1000).toFixed(0)}k`,
      `programs  ${info.programs?.length ?? '—'}   textures ${info.memory.textures}   geometries ${info.memory.geometries}`,
      `lights    ${x.lights ?? '—'}   shadow maps ${x.shadows ?? '—'}`,
      `heap      ${heap}`,
      `gpu       ${q.gpu.replace(/^ANGLE \((.*)\)$/, '$1').split(', ').slice(0, 2).join(', ').slice(0, 72) || '—'}`,
    ];
    this.box.textContent = lines.join('\n');
  }
}

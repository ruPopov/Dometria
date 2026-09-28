/**
 * Отразената светлина — по една проба на стая.
 *
 * В истинска стая таванът не е тъмен, макар никоя лампа да не свети към
 * него: светлината от пода, стените и прозореца се отразява и пълни
 * сенките с цвета на стаята — топло от паркета, хладно от небето.
 * Директната светлина three.js я смята; отразената — не.
 *
 * Тук за всяка стая се снима кубичен кадър от средата ѝ (32 точки на
 * страна) — с вече осветените под, стени и небе в прозореца — и от него
 * се смятат девет коефициента на сферичните хармоници (както
 * `LightProbeGenerator` на three.js): от коя посока колко и какъв цвят
 * светлина идва. Това е `LightProbe` — меко осветяване от всички посоки,
 * различно за всяка стая. Пробата на стаята, в която е камерата, свети;
 * при минаване в друга стая се прелива за половин секунда.
 *
 * Снима се рядко: при смяна на стила, времето, настилката или цвета на
 * стените — не всеки кадър.
 */
import * as THREE from 'three';

const SIZE = 32;

function project(renderer, target){
  const coefficients = Array.from({length: 9}, () => new THREE.Vector3());
  const basis = new Array(9);
  const data = new Float32Array(SIZE * SIZE * 4);
  const coord = new THREE.Vector3(), dir = new THREE.Vector3();
  const pixel = 2 / SIZE;
  let total = 0;
  for(let face = 0; face < 6; face++){
    renderer.readRenderTargetPixels(target, 0, 0, SIZE, SIZE, data, face);
    for(let i = 0; i < data.length; i += 4){
      const index = i / 4;
      const col = -1 + (index % SIZE + 0.5) * pixel;
      const row = 1 - (Math.floor(index / SIZE) + 0.5) * pixel;
      switch(face){
        case 0: coord.set(1, row, -col); break;
        case 1: coord.set(-1, row, col); break;
        case 2: coord.set(col, 1, -row); break;
        case 3: coord.set(col, -1, row); break;
        case 4: coord.set(col, row, 1); break;
        case 5: coord.set(-col, row, -1); break;
      }
      const lengthSq = coord.lengthSq();
      const weight = 4 / (Math.sqrt(lengthSq) * lengthSq);
      total += weight;
      dir.copy(coord).normalize();
      THREE.SphericalHarmonics3.getBasisAt(dir, basis);
      // много ярко петно (слънцето в прозореца) не бива да реши всичко
      const r = Math.min(data[i], 8), g = Math.min(data[i + 1], 8), b = Math.min(data[i + 2], 8);
      for(let j = 0; j < 9; j++){
        coefficients[j].x += basis[j] * r * weight;
        coefficients[j].y += basis[j] * g * weight;
        coefficients[j].z += basis[j] * b * weight;
      }
    }
  }
  const norm = (4 * Math.PI) / total;
  coefficients.forEach(c => c.multiplyScalar(norm));
  return coefficients;
}

export class Probes {
  constructor(renderer, scene){
    this.renderer = renderer;
    this.scene = scene;
    this.rooms = new Map();          // id → {position, sh}
    this.light = new THREE.LightProbe();
    this.light.name = 'Отразена светлина';
    this.light.intensity = 0;
    scene.add(this.light);
    const type = renderer.extensions.has('EXT_color_buffer_float') ? THREE.FloatType : THREE.HalfFloatType;
    this.target = new THREE.WebGLCubeRenderTarget(SIZE, {type, generateMipmaps: false});
    this.camera = new THREE.CubeCamera(0.05, 60, this.target);
    this.current = null;
    this.fade = null;
    this.strength = 0.8;
  }

  setRooms(rooms){
    this.rooms.clear();
    rooms.forEach(room => this.rooms.set(room.id, {position: new THREE.Vector3(...room.position), sh: null}));
  }

  /** Снима всички стаи. `prepare(on)` включва и изключва това, което не бива
   *  да влиза в кадъра (самата проба, етикети) — огледът знае кое е то. */
  bake(prepare){
    const r = this.renderer;
    const autoUpdate = r.shadowMap.autoUpdate;
    r.shadowMap.autoUpdate = false;           // сенките вече са сметнати
    const previous = this.light.intensity;
    this.light.intensity = 0;                 // пробата не свети сама на себе си
    prepare?.(true);
    this.rooms.forEach(room => {
      this.camera.position.copy(room.position);
      this.camera.update(r, this.scene);
      room.sh = project(r, this.target);
    });
    prepare?.(false);
    r.shadowMap.autoUpdate = autoUpdate;
    this.light.intensity = previous;
    if(this.current) this._show(this.current, 1);
  }

  /** Коя стая да свети; `null` — никоя (отгоре апартаментът е макет). */
  use(roomId, instant = false){
    if(roomId === this.current && !instant) return;
    const from = this.light.sh.coefficients.map(c => c.clone());
    const fromIntensity = this.light.intensity;
    this.current = roomId;
    if(instant){ this._show(roomId, 1); return; }
    this.fade = {from, fromIntensity, k: 0};
  }

  _show(roomId, k, from = null, fromIntensity = 0){
    const room = roomId ? this.rooms.get(roomId) : null;
    const target = room?.sh;
    const coefficients = this.light.sh.coefficients;
    for(let j = 0; j < 9; j++){
      const goal = target ? target[j] : new THREE.Vector3();
      if(from) coefficients[j].copy(from[j]).lerp(goal, k);
      else coefficients[j].copy(goal);
    }
    const intensity = target ? this.strength : 0;
    this.light.intensity = from ? fromIntensity + (intensity - fromIntensity) * k : intensity;
  }

  step(delta){
    if(!this.fade) return;
    this.fade.k = Math.min(1, this.fade.k + delta / 0.5);
    this._show(this.current, this.fade.k, this.fade.from, this.fade.fromIntensity);
    if(this.fade.k >= 1) this.fade = null;
  }
}

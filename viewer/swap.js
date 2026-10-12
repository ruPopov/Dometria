/**
 * Смяна на избрания предмет с друг от същия вид — само сметката, без three.js.
 *
 * viewer.html подава сцената като числа: рамката на стария предмет (къде
 * е средата му, накъде гледа, колко е голям), размера на новия, разстояние
 * до стената по водоравен лъч и кутиите на мебелите наоколо. Връща къде да
 * застане новият — или защо не може.
 *
 * Рамката е тази на разположението (без поправката за посоката на модела):
 * x — надясно по ширината, z — назад по дълбочината; лицето гледа към −z.
 */

export const TOUCH = 0.02;        // 2 см — допиране, не застъпване
const AT_WALL = 0.12;             // гръб по-близо от 12 см до стена — предметът е опрян на нея
const FEW = 1e-6;

/** Посоките на рамката в света (x, z): надясно и назад. */
export function axes(yaw){
  const c = Math.cos(yaw), s = Math.sin(yaw);
  return {right: [c, -s], back: [s, c]};
}

/** Другите продукти от същия вид — по цена, после по име. `index` е на
    текущия; −1, ако го няма в каталога. */
export function alternatives(products, entry){
  const list = products
    .filter(p => p.category === entry.category)
    .sort((a, b) => (a.price ?? Infinity) - (b.price ?? Infinity) || String(a.name).localeCompare(String(b.name)));
  return {list, index: list.findIndex(p => p.id === entry.item_id)};
}

/** Индексите по кръга в посоката `dir` (+1/−1), без началния. */
export function around(count, from, dir){
  const out = [];
  if(from < 0){
    for(let k = 0; k < count; k++) out.push(dir > 0 ? k : count - 1 - k);
  }else{
    for(let k = 1; k < count; k++) out.push(((from + dir * k) % count + count) % count);
  }
  return out;
}

/** Водоравната кутия на завъртяна рамка: {min:[x,y,z], max:[x,y,z]}. */
export function boxOf(f){
  const c = Math.abs(Math.cos(f.yaw)), s = Math.abs(Math.sin(f.yaw));
  const hx = c * f.w / 2 + s * f.d / 2, hz = s * f.w / 2 + c * f.d / 2;
  return {min: [f.x - hx, f.bottom, f.z - hz], max: [f.x + hx, f.bottom + f.h, f.z + hz]};
}

/** Застъпват ли се две кутии повече от допирането. */
export function overlaps(a, b, touch = TOUCH){
  for(let i = 0; i < 3; i++){
    if(a.min[i] >= b.max[i] - touch || a.max[i] <= b.min[i] + touch) return false;
  }
  return true;
}

/* Височините на лъчите: ниско (под перваза на прозореца), по средата и
   високо (над вратата) — стената е отвесна, а отворите са на различна
   височина, затова се взима най-близката. */
function heights(f, ceiling){
  const ys = [f.bottom + 0.1, f.bottom + f.h / 2, ceiling - 0.3]
    .map(y => Math.min(Math.max(y, 0.05), ceiling - 0.05));
  return [...new Set(ys.map(y => Math.round(y * 1000) / 1000))];
}

/**
 * Колко влиза всяка страна в стената, м (отрицателно — разстояние до нея):
 * [дясна, лява, гръб, лице]. Лъчите тръгват от средата и от двата края на
 * страната; `distance(x, y, z, dx, dz)` дава разстоянието до стената по
 * водоравния лъч (Infinity, ако няма).
 */
export function intrusion(f, distance, ceiling){
  const {right, back} = axes(f.yaw);
  const neg = v => [-v[0], -v[1]];
  const sides = [[right, f.w / 2, back, f.d / 2], [neg(right), f.w / 2, back, f.d / 2],
                 [back, f.d / 2, right, f.w / 2], [neg(back), f.d / 2, right, f.w / 2]];
  const ys = heights(f, ceiling);
  return sides.map(([dir, half, across, span]) => {
    let worst = -Infinity;
    for(const y of ys){
      for(const k of [-0.9, 0, 0.9]){
        const ox = f.x + across[0] * span * k, oz = f.z + across[1] * span * k;
        worst = Math.max(worst, half - distance(ox, y, oz, dir[0], dir[1]));
      }
    }
    return worst;
  });
}

/**
 * Мястото на новия предмет вместо стария.
 *
 *   old       — рамката на стария: {x, z, yaw, w, d, h, bottom} (м, рад)
 *   size      — новият: {w, d, h}
 *   distance  — разстоянието до стената по лъч (виж intrusion)
 *   obstacles — кутиите на мебелите наоколо (без стария и нещата върху него)
 *   ceiling   — височината на тавана, м
 *
 * Опреният на стена остава опрян — гърбът му е на същото място. Окаченото
 * на тавана остава окачено — горният му край е на същото място. По-широкият
 * се пробва в средата, после подравнен вдясно и вляво (ако старият е бил в
 * ъгъла). Брои се само новото застъпване: каквото е допирал старият (стол
 * под масата, възглавница в дивана), може да допира и новият.
 *
 * Връща {x, z, bottom} или {reason: 'wall' | 'furniture' | 'ceiling'}.
 */
export function placeFor({old, size, distance, obstacles = [], ceiling = 2.6}){
  const top = old.bottom + old.h;
  const hanging = old.bottom > 0.3 && ceiling - top < 0.05;
  const bottom = hanging ? top - size.h : old.bottom;
  if(bottom < -FEW) return {reason: 'ceiling'};
  if(bottom + size.h > Math.max(ceiling, top) + TOUCH) return {reason: 'ceiling'};

  const before = intrusion(old, distance, ceiling);
  const {right, back} = axes(old.yaw);
  const toBack = before[2] > -AT_WALL ? (old.d - size.d) / 2 : 0;
  const spread = (size.w - old.w) / 2;
  const shifts = spread > 0.005 ? [0, spread, -spread] : [0];
  const oldBox = boxOf(old);
  const fresh = obstacles.filter(o => !overlaps(oldBox, o));

  let reason = 'wall';
  for(const shift of shifts){
    const f = {x: old.x + back[0] * toBack + right[0] * shift, z: old.z + back[1] * toBack + right[1] * shift,
               yaw: old.yaw, w: size.w, d: size.d, h: size.h, bottom};
    const now = intrusion(f, distance, ceiling);
    if(now.some((p, i) => p > Math.max(before[i], 0) + TOUCH)){ reason = 'wall'; continue; }
    const box = boxOf(f);
    if(fresh.some(o => overlaps(box, o))){ reason = 'furniture'; continue; }
    return {x: f.x, z: f.z, bottom};
  }
  return {reason};
}

/**
 * Новото място на нещо, което стои върху стария предмет (възглавница,
 * ваза, телевизор): в същата пропорция по ширина, дълбочина и височина.
 * `point` е {x, y, z} — средата в план и дъното; връща същото за новия.
 */
export function carry(old, next, point){
  const a = axes(old.yaw), b = axes(next.yaw);
  const dx = point.x - old.x, dz = point.z - old.z;
  const u = (dx * a.right[0] + dz * a.right[1]) / Math.max(old.w, FEW);
  const v = (dx * a.back[0] + dz * a.back[1]) / Math.max(old.d, FEW);
  const k = (point.y - old.bottom) / Math.max(old.h, FEW);
  return {x: next.x + b.right[0] * u * next.w + b.back[0] * v * next.d,
          z: next.z + b.right[1] * u * next.w + b.back[1] * v * next.d,
          y: next.bottom + k * next.h};
}

/** Стои ли нещо с тази кутия върху предмета: средата му е над стъпката на
    предмета, а дъното — над пода му и не по-високо от горния му край. */
export function restsOn(f, box){
  const {right, back} = axes(f.yaw);
  const cx = (box.min[0] + box.max[0]) / 2 - f.x, cz = (box.min[2] + box.max[2]) / 2 - f.z;
  const u = cx * right[0] + cz * right[1], v = cx * back[0] + cz * back[1];
  return Math.abs(u) <= f.w / 2 && Math.abs(v) <= f.d / 2 &&
         box.min[1] >= f.bottom + 0.05 && box.min[1] <= f.bottom + f.h + 0.03;
}

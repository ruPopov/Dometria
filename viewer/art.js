/* Картините на стената — нарисувани тук, детерминирано.

   Изображението на истинската картина е на художника и на магазина;
   моделът не го копира, а го представя по вид: каталогът казва жанра и
   палитрата, прочетени от снимката на продукта (`Item.art`), а тук по тях
   се рисува своя картина — абстракция с четка, клонки евкалипт, пампасова
   трева, цветя, пейзаж с езеро, мост към морето, лист монстера. Декорът
   без продукт получава жанр по стила и номера си.

   Всичко е от семето: една и съща картина излиза еднаква при всяко
   зареждане. Пропорцията е на самия отпечатък — хоризонталното платно не
   се разтяга от вертикална рисунка. */

const PALETTES = {
  //         фон        тъмно      средно     акцент     светло
  modern:  ['#efe9e1', '#2b2927', '#9a8f84', '#b5653f', '#d9d2c7'],
  nordic:  ['#eef0ec', '#55645a', '#a7b5a6', '#c9b38f', '#dde4dc'],
  classic: ['#ece3d3', '#4a3a2c', '#a68b69', '#8c5a3c', '#d9c9ad'],
};
// декорът без продукт: жанрът по стила, редува се по номера
const DECOR_GENRES = {
  modern: ['brush', 'shapes', 'landscape', 'flower'],
  nordic: ['eucalyptus', 'shapes', 'landscape', 'flower'],
  classic: ['landscape', 'pampas', 'brush', 'flower'],
};

function random(seed){
  let a = 0;
  for(const ch of String(seed)) a = (Math.imul(a ^ ch.charCodeAt(0), 2654435761) + 0x9e3779b9) | 0;
  return () => {
    a = (a + 0x6d2b79f5) | 0;
    let t = Math.imul(a ^ (a >>> 15), 1 | a);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}
const lerp = (a, b, t) => a + (b - a) * t;
function rgb(hex){ const n = parseInt(hex.slice(1), 16); return [(n >> 16) & 255, (n >> 8) & 255, n & 255]; }
function mix(a, b, t){
  const [x, y] = [rgb(a), rgb(b)];
  return '#' + x.map((v, i) => Math.round(lerp(v, y[i], t)).toString(16).padStart(2, '0')).join('');
}
function rgba(hex, alpha){ const [r, g, b] = rgb(hex); return `rgba(${r},${g},${b},${alpha})`; }

/* ---------- жанровете ---------- */

// абстракция с четка: бяло поле, широки полупрозрачни мазки в лента през
// средата, суха четка по ръбовете, пръски и драскотини с въглен
function brush(g, W, H, P, r){
  ground(g, W, H, P[0], mix(P[0], P[4], 0.35), r);
  const S = Math.min(W, H);
  // композицията — диагонален сноп през средата, полетата остават светли
  const cx = W * lerp(0.4, 0.6, r()), cy = H * lerp(0.42, 0.58, r());
  const tilt = (r() < 0.5 ? -1 : 1) * lerp(0.2, 0.55, r());
  const spot = () => {
    const along = (r() - 0.5) * W * 0.9, across = (r() - 0.5) * S * 0.45 * (1 - Math.abs(along) / W);
    return [cx + Math.cos(tilt) * along - Math.sin(tilt) * across, cy + Math.sin(tilt) * along + Math.cos(tilt) * across];
  };
  // 1. широки полета с шпатула
  for(let i = 0; i < 7; i++){
    const [x, y] = spot();
    knife(g, x, y, S * lerp(0.18, 0.45, r()), S * lerp(0.08, 0.2, r()), tilt + (r() - 0.5) * 0.9,
          [P[4], P[2], mix(P[2], P[0], 0.5), mix(P[4], '#ffffff', 0.4)][i % 4], lerp(0.45, 0.8, r()), r);
  }
  // 2. смели мазки
  for(let i = 0; i < 12; i++){
    const [x, y] = spot();
    dryStroke(g, x, y, W * lerp(0.12, 0.35, r()), tilt + (r() - 0.5) * 0.8, S * lerp(0.025, 0.07, r()),
              [P[2], P[4], mix(P[2], P[1], 0.3), '#ffffff'][i % 4], r, lerp(0.6, 0.95, r()));
  }
  // 3. тъмните — котвата на картината
  for(let i = 0; i < 4; i++){
    const [x, y] = spot();
    dryStroke(g, x, y, W * lerp(0.06, 0.2, r()), tilt + (r() - 0.5) * 1.2, S * lerp(0.008, 0.025, r()), P[1], r, 0.9);
  }
  // 4. акцентът — едно-две ярки петна с шпатула и тънка мазка
  for(let i = 0; i < 2; i++){
    const [x, y] = spot();
    knife(g, x, y, S * lerp(0.05, 0.12, r()), S * lerp(0.04, 0.1, r()), tilt + (r() - 0.5), P[3], 0.92, r);
  }
  { const [x, y] = spot(); dryStroke(g, x, y, W * 0.12, tilt, S * 0.012, P[3], r, 0.9); }
  // пръски и драскотини с въглен
  for(let i = 0; i < 60; i++){
    const [x, y] = spot();
    g.fillStyle = rgba(r() < 0.75 ? P[1] : P[3], lerp(0.35, 0.85, r()));
    g.beginPath(); g.arc(x + (r() - 0.5) * S * 0.3, y + (r() - 0.5) * S * 0.3, lerp(0.6, 3.5, r() ** 2) * S / 700, 0, Math.PI * 2); g.fill();
  }
  g.strokeStyle = rgba(P[1], 0.75);
  for(let i = 0; i < 5; i++){
    let [x, y] = spot();
    g.lineWidth = lerp(0.8, 2.0, r()) * S / 700;
    g.beginPath(); g.moveTo(x, y);
    for(let k = 0; k < 7; k++){ x += (r() - 0.35) * S * 0.07; y += (r() - 0.5) * S * 0.06; g.lineTo(x, y); }
    g.stroke();
  }
}

// петно с шпатула: правоъгълник с начупени ръбове и бразди по посоката
function knife(g, x, y, l, w, ang, colour, alpha, r){
  g.save();
  g.translate(x, y); g.rotate(ang);
  g.fillStyle = rgba(colour, alpha);
  g.beginPath();
  const n = 14;
  for(let k = 0; k <= n; k++) g.lineTo(-l / 2 + l * k / n, -w / 2 + (r() - 0.5) * w * 0.25);
  for(let k = n; k >= 0; k--) g.lineTo(-l / 2 + l * k / n + (k === n ? (r() - 0.5) * w : 0), w / 2 + (r() - 0.5) * w * 0.35);
  g.fill();
  for(let k = 0; k < 18; k++){
    const yy = (r() - 0.5) * w * 0.9;
    g.strokeStyle = r() < 0.5 ? rgba('#ffffff', lerp(0.1, 0.35, r())) : rgba(mix(colour, '#000000', 0.25), lerp(0.08, 0.25, r()));
    g.lineWidth = lerp(0.5, 2.5, r());
    g.beginPath(); g.moveTo(-l / 2 + r() * l * 0.3, yy); g.lineTo(l / 2 - r() * l * 0.3, yy + (r() - 0.5) * 3); g.stroke();
  }
  g.restore();
}

function dryStroke(g, x, y, len, ang, w, colour, r, body){
  const dx = Math.cos(ang), dy = Math.sin(ang), nx = -dy, ny = dx;
  const bend = (r() - 0.5) * w * 2.5;
  g.lineCap = 'round';
  // тялото на мазката
  g.strokeStyle = rgba(colour, body * 0.55);
  g.lineWidth = w;
  g.beginPath();
  g.moveTo(x, y);
  g.quadraticCurveTo(x + dx * len / 2 + nx * bend, y + dy * len / 2 + ny * bend, x + dx * len, y + dy * len);
  g.stroke();
  // косъмчетата на четката: тънки линии с прекъсвания по края
  const hairs = Math.max(6, Math.floor(w / 1.6));
  for(let k = 0; k < hairs; k++){
    const off = (k / hairs - 0.5) * w * 1.15 + (r() - 0.5) * 2;
    const start = r() * 0.15, end = 1 - r() * 0.25;
    g.strokeStyle = rgba(colour, lerp(0.10, 0.45, r()) * body);
    g.lineWidth = lerp(0.6, 2.2, r());
    g.setLineDash([lerp(8, 60, r()), lerp(0, 14, r() ** 2)]);
    g.beginPath();
    const p = t => [x + dx * len * t + nx * (off + bend * 4 * t * (1 - t)), y + dy * len * t + ny * (off + bend * 4 * t * (1 - t))];
    const [ax, ay] = p(start);
    g.moveTo(ax, ay);
    for(let s = 1; s <= 8; s++){ const [bx, by] = p(lerp(start, end, s / 8)); g.lineTo(bx, by); }
    g.stroke();
  }
  g.setLineDash([]);
}

// клонки евкалипт: тънки извити стъбла с кръгли листа по двойки,
// по-малки към върха; мека сянка като на хубав отпечатък
function eucalyptus(g, W, H, P, r){
  ground(g, W, H, P[0], mix(P[0], P[4], 0.6), r);
  const stems = 2 + Math.floor(r() * 2);
  for(let s = 0; s < stems; s++){
    const x0 = W * lerp(0.3, 0.7, (s + 0.5) / stems) + (r() - 0.5) * W * 0.1, y0 = H * 1.02;
    const x1 = x0 + (r() - 0.5) * W * 0.5, y1 = H * lerp(0.08, 0.25, r());
    const cx = lerp(x0, x1, 0.5) + (r() - 0.5) * W * 0.35, cy = H * 0.55;
    const at = t => [(1 - t) ** 2 * x0 + 2 * (1 - t) * t * cx + t * t * x1, (1 - t) ** 2 * y0 + 2 * (1 - t) * t * cy + t * t * y1];
    g.strokeStyle = rgba(mix(P[1], P[3], 0.4), 0.9);
    g.lineWidth = W / 380;
    g.beginPath(); g.moveTo(x0, y0); g.quadraticCurveTo(cx, cy, x1, y1); g.stroke();
    for(let t = 0.12, i = 0; t < 0.99; t += lerp(0.045, 0.07, r()), i++){
      const [px, py] = at(t), [qx, qy] = at(Math.min(1, t + 0.01));
      const tang = Math.atan2(qy - py, qx - px);
      const size = Math.min(W, H) * lerp(0.075, 0.03, t) * lerp(0.8, 1.15, r());
      for(const side of [-1, 1]){
        if(r() < 0.12) continue;
        const a = tang + side * lerp(1.0, 1.5, r());
        const lx = px + Math.cos(a) * size * 0.75, ly = py + Math.sin(a) * size * 0.75;
        const leaf = [P[2], mix(P[2], P[4], 0.4), mix(P[2], P[1], 0.35), mix(P[2], P[3], 0.3)][Math.floor(r() * 4)];
        g.save();
        g.shadowColor = 'rgba(0,0,0,0.16)'; g.shadowBlur = size * 0.25; g.shadowOffsetY = size * 0.06;
        g.translate(lx, ly); g.rotate(a);
        const grad = g.createLinearGradient(-size, 0, size, 0);
        grad.addColorStop(0, mix(leaf, P[1], 0.15)); grad.addColorStop(1, mix(leaf, P[4], 0.25));
        g.fillStyle = grad;
        g.globalAlpha = 0.95;
        g.beginPath(); g.ellipse(0, 0, size * 0.78, size * 0.62, 0, 0, Math.PI * 2); g.fill();
        g.restore();
        g.strokeStyle = rgba(P[4], 0.35); g.lineWidth = W / 900;
        g.beginPath(); g.moveTo(px, py); g.lineTo(lx + Math.cos(a) * size * 0.6, ly + Math.sin(a) * size * 0.6); g.stroke();
      }
    }
  }
}

// пампасова трева: пера от хиляди тънки щрихи по горната част на
// стъблото; нечетните части на комплекта — гипсофила (бели точици)
function pampas(g, W, H, P, r, piece){
  ground(g, W, H, P[0], mix(P[0], P[1], 0.15), r);
  if(piece % 2){ gypsophila(g, W, H, P, r); return; }
  const stems = 3 + Math.floor(r() * 2);
  for(let s = 0; s < stems; s++){
    const x0 = W * lerp(0.4, 0.6, r()), y0 = H * 1.02;
    const x1 = W * lerp(0.15, 0.85, s / (stems - 1 || 1)) + (r() - 0.5) * W * 0.1, y1 = H * lerp(0.08, 0.3, r());
    const at = t => [lerp(x0, x1, t) + Math.sin(t * Math.PI) * W * 0.04 * (s - stems / 2), lerp(y0, y1, t)];
    g.strokeStyle = rgba(mix(P[4], P[3], 0.4), 0.8); g.lineWidth = W / 600;
    g.beginPath(); g.moveTo(x0, y0);
    for(let t = 0.05; t <= 1.0001; t += 0.05){ const [x, y] = at(t); g.lineTo(x, y); }
    g.stroke();
    const from = lerp(0.45, 0.6, r());
    for(let i = 0; i < 1400; i++){
      const t = lerp(from, 1, r() ** 0.8), [x, y] = at(t);
      const width = Math.sin((t - from) / (1 - from) * Math.PI) ** 0.7;
      const ang = Math.atan2(y1 - y0, x1 - x0) + (r() < 0.5 ? -1 : 1) * lerp(0.25, 0.9, r());
      const l = Math.min(W, H) * lerp(0.02, 0.09, r()) * (0.3 + width);
      g.strokeStyle = rgba(r() < 0.75 ? P[4] : mix(P[4], P[3], 0.5), lerp(0.12, 0.4, r()));
      g.lineWidth = lerp(0.6, 1.6, r()) * W / 700;
      g.beginPath(); g.moveTo(x, y);
      g.quadraticCurveTo(x + Math.cos(ang) * l * 0.5, y + Math.sin(ang) * l * 0.5 - l * 0.15, x + Math.cos(ang) * l, y + Math.sin(ang) * l);
      g.stroke();
    }
  }
}

function gypsophila(g, W, H, P, r){
  const branch = (x, y, ang, len, depth) => {
    const x2 = x + Math.cos(ang) * len, y2 = y + Math.sin(ang) * len;
    g.strokeStyle = rgba(mix(P[4], P[2], 0.5), 0.6); g.lineWidth = Math.max(0.6, depth * 0.7) * W / 700;
    g.beginPath(); g.moveTo(x, y); g.lineTo(x2, y2); g.stroke();
    if(depth <= 0){
      for(let i = 0; i < 7; i++){
        g.fillStyle = rgba(P[4], lerp(0.6, 0.95, r()));
        g.beginPath(); g.arc(x2 + (r() - 0.5) * len * 0.5, y2 + (r() - 0.5) * len * 0.5, lerp(1.5, 3.6, r()) * W / 700, 0, Math.PI * 2); g.fill();
      }
      return;
    }
    const n = 2 + Math.floor(r() * 2);
    for(let i = 0; i < n; i++) branch(x2, y2, ang + (r() - 0.5) * 1.3, len * lerp(0.55, 0.8, r()), depth - 1);
  };
  for(let s = 0; s < 3; s++) branch(W * lerp(0.42, 0.58, r()), H * 1.02, -Math.PI / 2 + (s - 1) * 0.25, H * 0.3, 4);
}

// големи цветя: листенца с меко преливане от бяло към сиво, жълто сърце
function flower(g, W, H, P, r){
  ground(g, W, H, mix(P[0], P[2], 0.22), P[0], r);
  const S = Math.min(W, H);
  const blooms = 1 + Math.floor(r() * 2);
  for(let b = 0; b < blooms; b++){
    const cx = W * (blooms === 1 ? lerp(0.42, 0.58, r()) : lerp(0.3, 0.7, b)), cy = H * lerp(0.3, 0.5, r()) + b * H * 0.14;
    const R = S * (blooms === 1 ? lerp(0.32, 0.4, r()) : lerp(0.24, 0.3, r()));
    g.strokeStyle = rgba(mix(P[1], P[2], 0.4), 0.7); g.lineWidth = S / 300;
    g.beginPath(); g.moveTo(cx, cy); g.quadraticCurveTo(cx + (r() - 0.5) * W * 0.3, cy + (H - cy) * 0.5, cx + (r() - 0.5) * W * 0.15, H * 1.02); g.stroke();
    // лист на стъблото
    g.fillStyle = rgba(mix(P[2], P[1], 0.3), 0.8);
    g.save(); g.translate(cx + (r() - 0.5) * W * 0.05, cy + (H - cy) * 0.55); g.rotate(-0.6 + r() * 0.3);
    g.beginPath(); g.ellipse(R * 0.25, 0, R * 0.3, R * 0.08, 0, 0, Math.PI * 2); g.fill(); g.restore();
    for(const ring of [1.0, 0.72, 0.45]){
      const petals = ring > 0.9 ? 6 : 5, turn = r() * Math.PI;
      for(let i = 0; i < petals; i++){
        const a = turn + i / petals * Math.PI * 2 + (r() - 0.5) * 0.35, L = R * ring * lerp(0.9, 1.08, r());
        g.save();
        g.translate(cx, cy); g.rotate(a);
        g.shadowColor = 'rgba(0,0,0,0.22)'; g.shadowBlur = R * 0.08; g.shadowOffsetY = R * 0.02;
        const grad = g.createLinearGradient(0, 0, L, 0);
        grad.addColorStop(0, mix(P[2], P[4], 0.25)); grad.addColorStop(0.45, mix(P[4], P[2], 0.12));
        grad.addColorStop(1, mix(P[4], '#ffffff', 0.5));
        g.fillStyle = grad;
        g.beginPath();
        g.moveTo(0, 0);
        g.bezierCurveTo(L * 0.3, -L * 0.5, L * 1.02, -L * 0.42, L, 0);
        g.bezierCurveTo(L * 1.02, L * 0.42, L * 0.3, L * 0.5, 0, 0);
        g.fill();
        g.shadowColor = 'transparent';
        g.strokeStyle = rgba(P[2], 0.25); g.lineWidth = 1;
        for(let v = -2; v <= 2; v++){ g.beginPath(); g.moveTo(L * 0.1, 0); g.quadraticCurveTo(L * 0.5, v * L * 0.06, L * 0.9, v * L * 0.12); g.stroke(); }
        g.restore();
      }
    }
    for(let i = 0; i < 40; i++){
      g.fillStyle = rgba(mix(P[3], '#c9a43a', 0.6), 0.95);
      const a = r() * Math.PI * 2, d = r() ** 0.6 * R * 0.1;
      g.beginPath(); g.arc(cx + Math.cos(a) * d, cy + Math.sin(a) * d, R * 0.016, 0, Math.PI * 2); g.fill();
    }
  }
}

// пейзаж: небе, планини на три плана, езеро с отражение, бряг
function landscape(g, W, H, P, r){
  const horizon = H * lerp(0.52, 0.6, r());
  const sky = g.createLinearGradient(0, 0, 0, horizon);
  sky.addColorStop(0, mix(P[4], P[2], 0.25)); sky.addColorStop(1, mix(P[0], '#ffffff', 0.3));
  g.fillStyle = sky; g.fillRect(0, 0, W, horizon);
  const ridges = [];
  for(let layer = 0; layer < 3; layer++){
    const base = horizon, top = H * lerp(0.18, 0.4, r()) + layer * H * 0.06;
    const colour = mix(mix(P[2], P[4], 0.5), P[1], layer / 2.4);
    const f = [r() * 6, r() * 6, r() * 6];
    const ridge = x => top + (base - top) * (0.5 + 0.22 * Math.sin(x / W * 5 + f[0]) + 0.16 * Math.sin(x / W * 11 + f[1]) + 0.08 * Math.sin(x / W * 23 + f[2]));
    ridges.push([ridge, colour]);
    g.fillStyle = colour;
    g.beginPath(); g.moveTo(0, base);
    for(let x = 0; x <= W; x += W / 120) g.lineTo(x, Math.min(base, ridge(x)));
    g.lineTo(W, base); g.fill();
  }
  // езерото — огледалото на планините, размазано и по-светло
  const water = g.createLinearGradient(0, horizon, 0, H);
  water.addColorStop(0, mix(P[2], P[4], 0.5)); water.addColorStop(1, mix(P[2], P[1], 0.3));
  g.fillStyle = water; g.fillRect(0, horizon, W, H - horizon);
  g.save();
  g.filter = `blur(${Math.round(W / 300)}px)`;
  g.globalAlpha = 0.45;
  ridges.forEach(([ridge, colour]) => {
    g.fillStyle = colour;
    g.beginPath(); g.moveTo(0, horizon);
    for(let x = 0; x <= W; x += W / 120) g.lineTo(x, horizon + (horizon - Math.min(horizon, ridge(x))) * 0.8);
    g.lineTo(W, horizon); g.fill();
  });
  g.restore();
  for(let i = 0; i < 60; i++){
    g.strokeStyle = rgba(P[4], lerp(0.1, 0.35, r())); g.lineWidth = 1;
    const y = lerp(horizon + 4, H * 0.92, r() ** 0.7), x = W * r();
    g.beginPath(); g.moveTo(x, y); g.lineTo(x + W * lerp(0.03, 0.15, r()), y); g.stroke();
  }
  // брегът отпред
  g.fillStyle = mix(P[1], P[3], 0.2);
  g.beginPath(); g.moveTo(0, H);
  for(let x = 0; x <= W; x += W / 60) g.lineTo(x, H * (0.93 - 0.05 * Math.sin(x / W * 4 + 1)) + (r() - 0.5) * 4);
  g.lineTo(W, H); g.fill();
}

// мост към морето: пясък с трева, дъсчена пътека в перспектива, море
function jetty(g, W, H, P, r){
  const horizon = H * lerp(0.4, 0.46, r());
  const sky = g.createLinearGradient(0, 0, 0, horizon);
  sky.addColorStop(0, mix(P[4], '#ffffff', 0.3)); sky.addColorStop(1, P[0]);
  g.fillStyle = sky; g.fillRect(0, 0, W, horizon);
  // меки облаци
  g.save(); g.filter = `blur(${Math.round(W / 60)}px)`;
  for(let i = 0; i < 7; i++){
    g.fillStyle = rgba('#ffffff', lerp(0.35, 0.7, r()));
    g.beginPath(); g.ellipse(W * r(), horizon * lerp(0.15, 0.75, r()), W * lerp(0.12, 0.3, r()), horizon * lerp(0.04, 0.1, r()), 0, 0, Math.PI * 2); g.fill();
  }
  g.restore();
  g.fillStyle = mix(P[2], P[4], 0.3); g.fillRect(0, horizon, W, H * 0.05);
  const sand = g.createLinearGradient(0, horizon, 0, H);
  sand.addColorStop(0, mix(P[0], P[3], 0.3)); sand.addColorStop(1, mix(P[0], P[3], 0.55));
  g.fillStyle = sand; g.fillRect(0, horizon + H * 0.05, W, H);
  const vx = W * lerp(0.45, 0.55, r()), vy = horizon + H * 0.05;
  const left = W * 0.18, right = W * 0.82;
  g.fillStyle = mix(P[3], P[1], 0.25);
  g.beginPath(); g.moveTo(left, H); g.lineTo(vx - W * 0.012, vy); g.lineTo(vx + W * 0.012, vy); g.lineTo(right, H); g.fill();
  g.strokeStyle = rgba(P[1], 0.35); g.lineWidth = 1.2;
  for(let k = 1; k < 40; k++){
    const t = (k / 40) ** 2.2, y = lerp(vy, H, t);
    g.beginPath(); g.moveTo(lerp(vx - W * 0.012, left, t), y); g.lineTo(lerp(vx + W * 0.012, right, t), y); g.stroke();
  }
  for(let i = 0; i < 900; i++){
    const side = r() < 0.5 ? r() * left * 0.95 : right + r() * (W - right);
    const y = lerp(vy + H * 0.05, H, r() ** 0.6), l = H * lerp(0.02, 0.08, r()) * ((y - vy) / (H - vy));
    g.strokeStyle = rgba(r() < 0.5 ? P[3] : P[2], lerp(0.3, 0.7, r())); g.lineWidth = lerp(0.6, 1.6, r());
    g.beginPath(); g.moveTo(side, y); g.lineTo(side + (r() - 0.5) * l * 0.6, y - l); g.stroke();
  }
}

// лист монстера: сърцевиден, с прорези до средата и светли жилки
function monstera(g, W, H, P, r){
  ground(g, W, H, P[0], mix(P[0], P[4], 0.5), r);
  const S = Math.min(W, H);
  const k = S * lerp(0.021, 0.025, r());        // мащабът на сърцето (то е 32 × 29 единици)
  g.save();
  g.translate(W * lerp(0.47, 0.53, r()), H * lerp(0.5, 0.56, r()));
  g.rotate((r() - 0.5) * 0.8);
  // дръжката — от вдлъбнатината при основата надолу
  g.strokeStyle = rgba(P[1], 0.95); g.lineWidth = S / 170; g.lineCap = 'round';
  g.beginPath(); g.moveTo(0, 4 * k); g.quadraticCurveTo(4 * k, 14 * k, 1.5 * k, H); g.stroke();
  // контурът: сърце с вдлъбнатина долу (при дръжката), с по-обла горна част
  const at = t => {
    const y = (13 * Math.cos(t) - 5 * Math.cos(2 * t) - 2 * Math.cos(3 * t) - Math.cos(4 * t));
    return [1.15 * 16 * Math.sin(t) ** 3 * k, (y < 0 ? y * 0.82 : y) * k];
  };
  const leaf = new Path2D();
  for(let n = 0; n <= 240; n++){ const [x, y] = at(n / 240 * Math.PI * 2); n ? leaf.lineTo(x, y) : leaf.moveTo(x, y); }
  leaf.closePath();
  const grad = g.createLinearGradient(-16 * k, -16 * k, 16 * k, 10 * k);
  grad.addColorStop(0, mix(P[2], P[1], 0.3)); grad.addColorStop(1, P[1]);
  g.fillStyle = grad;
  g.shadowColor = 'rgba(0,0,0,0.22)'; g.shadowBlur = S * 0.02; g.shadowOffsetY = S * 0.006;
  g.fill(leaf);
  g.shadowColor = 'transparent';
  const base = [0, 3.5 * k];                    // където дръжката влиза в листа
  const mid = t => [0, lerp(base[1], -13.5 * k, t)];
  // докъде стига листът по лъча от основата
  const reach = ang => {
    const dx = Math.sin(ang), dy = -Math.cos(ang);
    let d = k;
    while(d < 40 * k && g.isPointInPath(leaf, ...toCanvas(base[0] + dx * d, base[1] + dy * d))) d += k * 0.25;
    return d - k * 0.25;
  };
  // isPointInPath мери в координатите на платното — затова през матрицата
  const m = g.getTransform();
  const toCanvas = (x, y) => [m.a * x + m.c * y + m.e, m.b * x + m.d * y + m.f];
  // прорезите — ветрило от основата: от ръба навътре, широки отвън
  g.fillStyle = mix(P[0], P[4], 0.3);
  const cuts = 7 + Math.floor(r() * 2);
  for(const side of [-1, 1]){
    for(let c = 0; c < cuts; c++){
      const ang = side * lerp(0.35, 2.55, (c + 0.5) / cuts) + (r() - 0.5) * 0.06;
      const dx = Math.sin(ang), dy = -Math.cos(ang), len = reach(ang);
      const inner = len * lerp(0.42, 0.6, r()), w = k * lerp(0.55, 0.9, r());
      const [ox, oy] = [base[0] + dx * (len + k), base[1] + dy * (len + k)];
      const [ix, iy] = [base[0] + dx * inner, base[1] + dy * inner];
      g.beginPath();
      g.moveTo(ox - dy * w * 1.4, oy + dx * w * 1.4);
      g.quadraticCurveTo(lerp(ox, ix, 0.5) - dy * w * 0.5, lerp(oy, iy, 0.5) + dx * w * 0.5, ix, iy);
      g.quadraticCurveTo(lerp(ox, ix, 0.5) + dy * w * 0.5, lerp(oy, iy, 0.5) - dx * w * 0.5, ox + dy * w * 1.4, oy - dx * w * 1.4);
      g.fill();
      // дупка между прорезите, по-близо до жилката
      if(c % 2 === 1 && c < cuts - 1){
        const a2 = ang + side * 0.5 / cuts * 2.2, d2 = reach(a2) * lerp(0.25, 0.33, r());
        g.beginPath();
        g.ellipse(base[0] + Math.sin(a2) * d2, base[1] - Math.cos(a2) * d2, k * 0.85, k * 0.4, a2 - Math.PI / 2, 0, Math.PI * 2);
        g.fill();
      }
    }
  }
  // жилките — средната и ветрило от основата между прорезите
  g.strokeStyle = rgba(P[4], 0.45); g.lineWidth = S / 420;
  g.beginPath(); g.moveTo(...base); g.quadraticCurveTo(k, -5 * k, 0, -13 * k); g.stroke();
  g.lineWidth = S / 1000;
  for(const side of [-1, 1]){
    for(let c = 0; c <= cuts; c++){
      const ang = side * lerp(0.35, 2.55, c / cuts), d = reach(ang) * 0.9;
      g.beginPath(); g.moveTo(...base); g.lineTo(base[0] + Math.sin(ang) * d, base[1] - Math.cos(ang) * d); g.stroke();
    }
  }
  g.restore();
}

// модерни форми: арки, слънце и хълмове, органично петно, тънка линия
function shapes(g, W, H, P, r){
  ground(g, W, H, P[0], mix(P[0], P[4], 0.4), r);
  const layout = Math.floor(r() * 3);
  const S = Math.min(W, H);
  if(layout === 0){
    // вложени арки
    const cx = W * lerp(0.4, 0.6, r()), base = H * 0.78, colours = [P[1], P[2], P[3], P[4]];
    for(let i = 0; i < 4; i++){
      const R = S * (0.36 - i * 0.075);
      g.fillStyle = colours[(i + Math.floor(r() * 2)) % 4];
      g.beginPath(); g.moveTo(cx - R, base); g.arc(cx, base, R, Math.PI, 0); g.closePath(); g.fill();
    }
    g.fillStyle = mix(P[0], P[2], 0.2); g.fillRect(0, base, W, H - base);
  }else if(layout === 1){
    // слънце над хълмове
    g.fillStyle = P[3];
    g.beginPath(); g.arc(W * lerp(0.3, 0.7, r()), H * lerp(0.28, 0.4, r()), S * 0.14, 0, Math.PI * 2); g.fill();
    [P[2], P[1], mix(P[1], P[2], 0.4)].forEach((colour, i) => {
      g.fillStyle = colour;
      const y = H * (0.6 + i * 0.1), f = r() * 6;
      g.beginPath(); g.moveTo(0, H);
      for(let x = 0; x <= W; x += W / 80) g.lineTo(x, y + Math.sin(x / W * (2.5 + i) + f) * H * 0.05);
      g.lineTo(W, H); g.fill();
    });
  }else{
    // органични петна и линия
    for(let i = 0; i < 3; i++){
      g.fillStyle = [P[2], P[3], P[1]][i];
      g.globalAlpha = i === 2 ? 1 : 0.9;
      const cx = W * lerp(0.25, 0.75, r()), cy = H * lerp(0.25, 0.75, r()), R = S * lerp(0.12, 0.22, r());
      g.beginPath();
      for(let k = 0; k <= 48; k++){
        const a = k / 48 * Math.PI * 2, rr = R * (1 + 0.18 * Math.sin(a * 3 + i) + 0.08 * Math.sin(a * 5 + 2 * i));
        g.lineTo(cx + Math.cos(a) * rr, cy + Math.sin(a) * rr * (i === 2 ? 0.35 : 1));
      }
      g.fill();
    }
    g.globalAlpha = 1;
    g.strokeStyle = P[1]; g.lineWidth = S / 220;
    g.beginPath(); g.moveTo(W * 0.15, H * lerp(0.6, 0.8, r()));
    g.bezierCurveTo(W * 0.4, H * 0.2, W * 0.6, H * 0.9, W * 0.85, H * lerp(0.2, 0.4, r())); g.stroke();
  }
}

/* ---------- общото ---------- */

function ground(g, W, H, a, b, r){
  const grad = g.createLinearGradient(0, 0, W * (r() - 0.5), H);
  grad.addColorStop(0, a); grad.addColorStop(1, b);
  g.fillStyle = grad; g.fillRect(0, 0, W, H);
}

let weave = null;
// тъканта на платното и зърното на хартията — едва се вижда, но без нея
// картината е екран, а не отпечатък
function grain(g, W, H){
  if(!weave){
    weave = document.createElement('canvas');
    weave.width = weave.height = 128;
    const w = weave.getContext('2d'), img = w.createImageData(128, 128), r = random('тъкан');
    for(let i = 0; i < 128 * 128; i++){
      const x = i % 128, y = (i / 128) | 0;
      const v = 128 + 40 * (Math.sin(x * Math.PI / 2) * Math.sin(y * Math.PI / 2)) + (r() - 0.5) * 70;
      img.data.set([v, v, v, 255], i * 4);
    }
    w.putImageData(img, 0, 0);
  }
  g.save();
  g.globalCompositeOperation = 'overlay';
  g.globalAlpha = 0.18;
  g.fillStyle = g.createPattern(weave, 'repeat');
  g.fillRect(0, 0, W, H);
  g.restore();
}

const PAINTERS = {brush, eucalyptus, pampas, flower, landscape, jetty, monstera, shapes};

/**
 * Рисува картина и връща платното.
 * @param {object} o — {seed, style, genre, palette, aspect, piece}
 */
export function paintArt({seed, style, genre, palette, aspect = 0.75, piece = 0}){
  const P = palette?.length >= 3 ? [...palette] : [...(PALETTES[style] || PALETTES.modern)];
  while(P.length < 5) P.push(mix(P[0], P[2], 0.5));
  const choice = PAINTERS[genre] ? genre
    : (DECOR_GENRES[style] || DECOR_GENRES.modern)[Math.abs(Math.floor(seed)) % 4];
  const long = 1024;
  const W = aspect >= 1 ? long : Math.round(long * aspect), H = aspect >= 1 ? Math.round(long / aspect) : long;
  const canvas = document.createElement('canvas');
  canvas.width = Math.max(64, W); canvas.height = Math.max(64, H);
  const g = canvas.getContext('2d');
  PAINTERS[choice](g, canvas.width, canvas.height, P, random(choice + ':' + seed), piece);
  grain(g, canvas.width, canvas.height);
  return canvas;
}

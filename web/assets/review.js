/* Проверката на разчетения план — изгледът #proverka/<номер> в таблото.

   След разчитането планът чака човека (core/review.py, етап „преглед“): тук се
   вижда разпознатото върху самия чертеж — стени, врати, прозорци, проходи и
   помещения — и се поправя, трие или добавя. Нищо не се записва само: „Запази“
   и „Потвърди и строй 3D“ са единствените записи; каченият чертеж и разчетеното
   (plan-read.json) не се пипат никога.

   Геометрията се държи в пиксели на чертежа (така върви с картинката под нея);
   милиметрите са x = (px − ox)·k, y = (oy − py)·k — както core/calibrate.to_mm.
   Затова „Нагласи мащаба“ сменя само k: чертежът и стените не мърдат, а
   площите стават верни. */
import {$, $$, api, number, reducedMotion, t, text} from './site.js';

const NS = 'http://www.w3.org/2000/svg';
const json = {'Content-Type': 'application/json'};
const SNAP = 12;                     // екранни пиксела до край или стена, за да се закачи
const AXIS = 4 * Math.PI / 180;      // по-близо до хоризонтала/вертикала — става точно права
const DEFAULTS = {
  door: {width_mm: 800, height_mm: 2050, sill_mm: 0, prefix: 'D'},
  window: {width_mm: 1200, height_mm: 1500, sill_mm: 850, prefix: 'O'},
  passage: {width_mm: 900, height_mm: 2100, sill_mm: 0, prefix: 'P'},
};
const KIND_WORD = {door: t('Врата'), window: t('Прозорец'), passage: t('Проход')};
const TOOL_HELP = {
  select: t('Избор: щракнете върху стена, отвор или помещение, за да го поправите. Влачете краищата на стените и точките на помещенията. Delete трие избраното.'),
  wall: t('Стена: щракнете за начало и пак за край; продължава от последната точка. Esc или двоен клик — край. Краищата се закачат за близки стени.'),
  door: t('Врата: щракнете върху стена, където е вратата.'),
  window: t('Прозорец: щракнете върху стена, където е прозорецът.'),
  passage: t('Проход: щракнете върху стена, където е отворът без врата.'),
  room: t('Помещение: щракнете вътре в стая, която не е разпозната, и я наименувайте вдясно.'),
  measure: t('Размер: щракнете в двата края на размер, който знаете от чертежа (например линията с „11000“), и въведете истинската му дължина — така се нагласява мащабът.'),
};
const TOOL_KEYS = {v: 'select', w: 'wall', d: 'door', o: 'window', p: 'passage', r: 'room', m: 'measure'};

let state = null;          // {id, k, k_read, origin, walls, openings, rooms, ceiling, name}
let check = null;          // последната проверка от сървъра
let meta = null;           // {image, editable, stage, warnings, calibration}
let selected = null;       // {type: 'wall'|'opening'|'room', id}
let tool = 'select';
let dirty = false;
let history = [], future = [];
let view = {s: 1, x: 0, y: 0};
let img = {w: 1000, h: 800};
let drag = null, draft = null, hover = null;
let checkTimer = null, checkSeq = 0;
let currentId = null;
let showDims = true;       // дължините по стените
let viewMode = 'both';     // drawing | both | plan
let measure = null;        // {a, b, done} — мярката за мащаба
let typed = '';            // набраната дължина, докато се чертае стена
let fitS = 1;              // мащабът на „целият чертеж“ — за процента
let ping = null;           // {p, r} — кръгът около намерената грешка

const svg = () => $('#rv-svg');
const world = () => $('#rv-world');

/* =================== пиксели ↔ милиметри =================== */
const toMm = ([x, y]) => [(x - state.origin[0]) * state.k, (state.origin[1] - y) * state.k];
const toPx = ([x, y]) => [state.origin[0] + x / state.k, state.origin[1] - y / state.k];
const r1 = v => Math.round(v * 10) / 10;
const dist = (a, b) => Math.hypot(a[0] - b[0], a[1] - b[1]);
const wallLenMm = w => dist(w.a, w.b) * state.k;
const wallById = id => state.walls.find(w => w.id === id);

function fromPlan(plan, k, origin){
  state = {...state, k, origin, ceiling: plan.ceiling_mm, name: plan.name};
  state.walls = plan.walls.map(w => ({id: w.id, a: toPx(w.start), b: toPx(w.end), thickness_mm: w.thickness_mm,
                                      exterior: !!w.exterior}));
  state.openings = (plan.openings || []).map(o => {
    const w = state.walls.find(x => x.id === o.wall_id);
    const len = w ? wallLenMm(w) : 1;
    return {id: o.id, kind: o.kind, wall: o.wall_id, t: Math.min(1, Math.max(0, o.offset_mm / len)),
            width_mm: o.width_mm, height_mm: o.height_mm, sill_mm: o.sill_mm || 0};
  });
  state.rooms = (plan.rooms || []).map(r => ({id: r.id, name: r.name, p: toPx(r.marker),
                                              stated: r.stated_area_m2 ?? null}));
}
function toPlan(){
  return {
    name: state.name, ceiling_mm: state.ceiling,
    walls: state.walls.map(w => ({id: w.id, start: toMm(w.a).map(r1), end: toMm(w.b).map(r1),
                                  thickness_mm: w.thickness_mm, exterior: w.exterior})),
    openings: state.openings.filter(o => wallById(o.wall)).map(o => ({id: o.id, kind: o.kind, wall_id: o.wall,
      offset_mm: r1(o.t * wallLenMm(wallById(o.wall))), width_mm: r1(o.width_mm), height_mm: r1(o.height_mm),
      sill_mm: r1(o.sill_mm)})),
    rooms: state.rooms.map(r => ({id: r.id, name: r.name, marker: toMm(r.p).map(r1),
                                  ...(r.stated ? {stated_area_m2: r.stated} : {})})),
  };
}

/* =================== отваряне =================== */
export async function openReview(id){
  if(!/^[0-9a-f]{12}$/.test(id)){ location.hash = '#planove'; return; }
  currentId = id;
  selected = null; tool = 'select'; history = []; future = []; dirty = false; check = null;
  $('#rv-error').hidden = true;
  $('#rv-body').hidden = true;
  $('#rv-loading').hidden = false;
  let data;
  try{ data = await api(`/api/my/plans/${id}/review`); }catch(error){
    $('#rv-loading').hidden = true;
    $('#rv-error').hidden = false;
    $('#rv-error').textContent = error.status === 404 ? t('Този план няма разчитане за проверка.') : error.message;
    return;
  }
  if(currentId !== id) return;
  meta = {image: data.image, editable: data.editable, stage: data.stage, warnings: data.warnings || [],
          calibration: data.calibration || {}};
  measure = null; typed = ''; ping = null;
  $('#rv-measure').hidden = true;
  state = {id};
  state.k_read = data.mm_per_px_read;
  fromPlan(data.plan, data.mm_per_px, data.origin_px);
  check = data.check;
  $('#rv-name').textContent = data.plan.name || t('Проверка на плана');
  $('#rv-badge').textContent = data.editable ? t('Чака проверка') : t('Потвърден');
  $('#rv-badge').className = 'dash-badge ' + (data.editable ? 'work' : 'ok');
  $('#rv-readonly').hidden = data.editable;
  $$('[data-rv-edit]').forEach(el => { el.hidden = !data.editable; });
  $('#rv-edited').hidden = !data.edited;
  await loadImage(data.image);
  if(currentId !== id) return;
  $('#rv-loading').hidden = true;
  $('#rv-body').hidden = false;
  setTool('select');
  fit();
  render();
  renderSide();
  syncButtons();
  requestAnimationFrame(placePill);
}

function loadImage(src){
  return new Promise(resolve => {
    const probe = new Image();
    probe.onload = () => { img = {w: probe.naturalWidth || 1000, h: probe.naturalHeight || 800}; resolve(); };
    probe.onerror = () => resolve();
    probe.src = src;
  });
}

/* =================== рисуването =================== */
function el(name, attrs = {}, parent){
  const node = document.createElementNS(NS, name);
  for(const [k, v] of Object.entries(attrs)) if(v != null) node.setAttribute(k, v);
  if(parent) parent.appendChild(node);
  return node;
}
const screenPx = n => n / view.s;          // n екранни пиксела в пиксели на чертежа

function render(){
  const root = svg();
  if(!root || !state) return;
  root.textContent = '';
  root.classList.toggle('only-drawing', viewMode === 'drawing');
  $('#rv-zoom-level').textContent = `${Math.round(view.s / fitS * 100)} %`;
  const g = el('g', {id: 'rv-world', transform: `translate(${view.x} ${view.y}) scale(${view.s})`}, root);
  el('image', {href: meta.image, x: 0, y: 0, width: img.w, height: img.h, class: 'rv-img', style: `opacity:${imageOpacity()}`}, g);
  // помещенията — светлата площ от последната проверка
  const rooms = el('g', {class: 'rv-rooms'}, g);
  for(const room of check?.rooms || []){
    if(!room.polygon) continue;
    const pts = room.polygon.map(p => toPx(p).join(',')).join(' ');
    el('polygon', {points: pts, class: 'rv-room' + (selected?.type === 'room' && selected.id === room.id ? ' on' : '')}, rooms);
  }
  // стените
  const walls = el('g', {class: 'rv-walls'}, g);
  for(const w of state.walls){
    const on = selected?.type === 'wall' && selected.id === w.id;
    el('line', {x1: w.a[0], y1: w.a[1], x2: w.b[0], y2: w.b[1], class: 'rv-wall-hit', 'data-wall': w.id,
                'stroke-width': Math.max(w.thickness_mm / state.k, screenPx(14))}, walls);
    el('line', {x1: w.a[0], y1: w.a[1], x2: w.b[0], y2: w.b[1], class: 'rv-wall' + (on ? ' on' : '') + (w.exterior ? ' ext' : ''),
                'stroke-width': Math.max(w.thickness_mm / state.k, screenPx(2.5)), 'pointer-events': 'none'}, walls);
  }
  // отворите — по стената си
  const opens = el('g', {class: 'rv-openings'}, g);
  for(const o of state.openings){
    const w = wallById(o.wall);
    if(!w) continue;
    const [a, b] = openingEnds(o, w);
    const on = selected?.type === 'opening' && selected.id === o.id;
    el('line', {x1: a[0], y1: a[1], x2: b[0], y2: b[1], class: `rv-open rv-${o.kind}` + (on ? ' on' : ''), 'data-opening': o.id,
                'stroke-width': Math.max(w.thickness_mm / state.k * 1.6, screenPx(7))}, opens);
  }
  // висящите краища от проверката
  const ends = el('g', {class: 'rv-dangling'}, g);
  for(const p of check?.dangling || []){
    const [x, y] = toPx(p);
    el('circle', {cx: x, cy: y, r: screenPx(7), class: 'rv-dangle'}, ends);
  }
  // дължините по стените — до стената, от страната навън от плана, винаги четими (не наопаки)
  if(showDims) renderDims(el('g', {class: 'rv-dims'}, g));
  // точките и имената на помещенията — името над точката, площта под нея
  const marks = el('g', {class: 'rv-marks'}, g);
  for(const r of state.rooms){
    const info = check?.rooms?.find(x => x.id === r.id);
    const bad = info && !info.area_m2;
    const on = selected?.type === 'room' && selected.id === r.id;
    const gr = el('g', {class: 'rv-mark' + (bad ? ' bad' : '') + (on ? ' on' : ''), 'data-room': r.id}, marks);
    el('circle', {cx: r.p[0], cy: r.p[1], r: screenPx(on ? 8 : 6)}, gr);
    const label = el('text', {x: r.p[0], y: r.p[1] - screenPx(11), 'font-size': screenPx(13), 'text-anchor': 'middle'}, gr);
    label.textContent = t(r.name);
    const area = el('text', {x: r.p[0], y: r.p[1] + screenPx(22), 'font-size': screenPx(12), 'text-anchor': 'middle'}, gr);
    area.textContent = info?.area_m2 ? `${number(info.area_m2, 1)} ${t('м²')}` : (bad ? t('не е затворено') : '');
  }
  // краищата на избраната стена — за влачене
  if(selected?.type === 'wall' && meta.editable){
    const w = wallById(selected.id);
    const handles = el('g', {class: 'rv-handles'}, g);
    if(w) for(const end of ['a', 'b'])
      el('circle', {cx: w[end][0], cy: w[end][1], r: screenPx(7), class: 'rv-handle', 'data-handle': `${w.id}:${end}`}, handles);
  }
  // чернова на нова стена и подсказки; набраната дължина се вижда до курсора
  if(draft){
    el('line', {x1: draft.a[0], y1: draft.a[1], x2: draft.b[0], y2: draft.b[1], class: 'rv-draft',
                'stroke-width': Math.max(120 / state.k, screenPx(2.5))}, g);
    el('circle', {cx: draft.a[0], cy: draft.a[1], r: screenPx(5), class: 'rv-snap'}, g);
    const len = dist(draft.a, draft.b) * state.k;
    const tip = el('text', {x: draft.b[0] + screenPx(10), y: draft.b[1] + screenPx(18), 'font-size': screenPx(12), class: 'rv-tip'}, g);
    tip.textContent = typed ? `${typed} ${t('м')} ↵` : `${number(len / 1000, 2)} ${t('м')}`;
  }
  // мярката за мащаба
  if(measure){
    el('line', {x1: measure.a[0], y1: measure.a[1], x2: measure.b[0], y2: measure.b[1], class: 'rv-measure-line',
                'stroke-width': screenPx(2.5)}, g);
    for(const p of [measure.a, measure.b]) el('circle', {cx: p[0], cy: p[1], r: screenPx(5), class: 'rv-measure-end'}, g);
    const tip = el('text', {x: (measure.a[0] + measure.b[0]) / 2 + screenPx(8), y: (measure.a[1] + measure.b[1]) / 2 - screenPx(8),
                            'font-size': screenPx(12), class: 'rv-measure-tip'}, g);
    tip.textContent = t('{м} м при сегашния мащаб', {м: number(dist(measure.a, measure.b) * state.k / 1000, 2)});
  }
  if(ping) el('circle', {cx: ping.p[0], cy: ping.p[1], r: ping.r, class: 'rv-ping'}, g);
  if(hover?.snap) el('circle', {cx: hover.snap[0], cy: hover.snap[1], r: screenPx(6), class: 'rv-snap'}, g);
  if(hover?.wall && ['door', 'window', 'passage'].includes(tool)){
    const w = wallById(hover.wall);
    if(w) el('line', {x1: w.a[0], y1: w.a[1], x2: w.b[0], y2: w.b[1], class: 'rv-wall-hover',
                      'stroke-width': Math.max(w.thickness_mm / state.k, screenPx(4)), 'pointer-events': 'none'}, g);
  }
}

function openingEnds(o, w){
  const len = dist(w.a, w.b) || 1;
  const half = o.width_mm / state.k / 2 / len;
  const t0 = Math.max(0, o.t - half), t1 = Math.min(1, o.t + half);
  const at = tt => [w.a[0] + (w.b[0] - w.a[0]) * tt, w.a[1] + (w.b[1] - w.a[1]) * tt];
  return [at(t0), at(t1)];
}

function imageOpacity(){
  if(viewMode === 'plan') return 0;
  if(viewMode === 'drawing') return 1;
  return $('#rv-opacity').value / 100;
}

function renderDims(group){
  if(!state.walls.length) return;
  const ends = state.walls.flatMap(w => [w.a, w.b]);
  const mid = [ends.reduce((s, p) => s + p[0], 0) / ends.length, ends.reduce((s, p) => s + p[1], 0) / ends.length];
  const size = screenPx(11);
  for(const w of state.walls){
    const len = dist(w.a, w.b);
    const label = `${number(wallLenMm(w) / 1000, 2)}`;
    if(len * view.s < label.length * 7 + 18) continue;          // късата стена няма място за надпис
    const c = [(w.a[0] + w.b[0]) / 2, (w.a[1] + w.b[1]) / 2];
    let n = [-(w.b[1] - w.a[1]) / len, (w.b[0] - w.a[0]) / len];
    if((c[0] - mid[0]) * n[0] + (c[1] - mid[1]) * n[1] < 0) n = [-n[0], -n[1]];
    const off = w.thickness_mm / state.k / 2 + screenPx(9);
    const p = [c[0] + n[0] * off, c[1] + n[1] * off];
    let angle = Math.atan2(w.b[1] - w.a[1], w.b[0] - w.a[0]) * 180 / Math.PI;
    if(angle > 90) angle -= 180;
    if(angle <= -90) angle += 180;
    const on = selected?.type === 'wall' && selected.id === w.id;
    const tx = el('text', {x: p[0], y: p[1], 'font-size': size, 'text-anchor': 'middle', 'dominant-baseline': 'middle',
                           transform: `rotate(${r1(angle)} ${p[0]} ${p[1]})`, class: 'rv-dim' + (on ? ' on' : '')}, group);
    tx.textContent = label;
  }
}

/* =================== страничната колона =================== */
function renderSide(){
  if(!state) return;
  // помещенията — с полета за име и площ, достъпни и без мишка
  const list = $('#rv-rooms');
  const total = check?.area_m2 || 0;
  $('#rv-total').textContent = total ? `${number(total, 1)} ${t('м²')}` : '';
  list.innerHTML = state.rooms.map(r => {
    const info = check?.rooms?.find(x => x.id === r.id);
    const diff = info?.area_m2 && r.stated ? (info.area_m2 - r.stated) / r.stated * 100 : null;
    return `<li class="rv-room-row${selected?.type === 'room' && selected.id === r.id ? ' on' : ''}${info && !info.area_m2 ? ' bad' : ''}" data-room-row="${text(r.id)}">
      <label class="rv-room-name"><span class="sr-only">${text(t('Име на помещението'))}</span>
        <input type="text" maxlength="60" value="${text(r.name)}" data-room-name="${text(r.id)}" ${meta.editable ? '' : 'disabled'}></label>
      <span class="rv-room-area" title="${text(t('Изчислена светла площ'))}">${info?.area_m2 ? `${number(info.area_m2, 2)} ${t('м²')}` : `<b>${text(t('не е затворено'))}</b>`}</span>
      <label class="rv-room-stated"><span>${text(t('по чертежа'))}</span>
        <input type="number" min="0.5" max="1000" step="0.01" inputmode="decimal" value="${r.stated ?? ''}" placeholder="—" data-room-stated="${text(r.id)}" ${meta.editable ? '' : 'disabled'}>
        <em>${text(t('м²'))}</em></label>
      ${diff != null && Math.abs(diff) >= 3 ? `<small class="rv-diff">${diff > 0 ? '+' : ''}${number(diff, 1)} %</small>` : ''}
      ${meta.editable ? `<button type="button" class="rv-x" data-room-del="${text(r.id)}" aria-label="${text(t('Изтрий помещението „{име}“', {име: r.name}))}">×</button>` : ''}
    </li>`;
  }).join('') || `<li class="dash-muted">${text(t('Няма помещения — добавете с инструмента „Помещение“.'))}</li>`;

  // какво пречи на строежа
  const problems = check?.problems || [];
  $('#rv-problems-box').hidden = !problems.length && !meta.warnings.length;
  $('#rv-problems').innerHTML = problems.map(p =>
    `<li class="bad"${p.id ? ` data-problem="${text(p.id)}"` : ''}>${text(t(p.text))}</li>`).join('')
    + meta.warnings.map(w => `<li class="calm">${text(t(w))}</li>`).join('');
  $('#rv-problems-h').textContent = problems.length ? t('За поправяне ({брой})', {брой: problems.length}) : t('Бележки от разчитането');

  // мащабът
  $('#rv-scale-now').textContent = t('1 пиксел от чертежа = {мм} мм', {мм: number(state.k, 2)});
  const pairs = state.rooms.map(r => [r.stated, check?.rooms?.find(x => x.id === r.id)?.area_m2]).filter(([s, a]) => s && a);
  const stated = pairs.reduce((s, [v]) => s + v, 0), computed = pairs.reduce((s, [, a]) => s + a, 0);
  const off = pairs.length ? (stated - computed) / computed * 100 : 0;
  $('#rv-scale-fit').hidden = !(meta.editable && pairs.length && Math.abs(off) >= 2);
  $('#rv-scale-note').textContent = pairs.length
    ? t('Въведените площи по чертежа са средно {п} % {посока} от изчислените ({брой} помещения).',
        {п: number(Math.abs(off), 1), посока: off > 0 ? t('по-големи') : t('по-малки'), брой: pairs.length})
    : t('Попълнете площта „по чертежа“ на поне едно помещение, за да проверите мащаба.');
  $('#rv-scale-fit').dataset.factor = pairs.length ? String(Math.sqrt(stated / computed)) : '1';
  $('#rv-scale-back').hidden = !(meta.editable && Math.abs(state.k - state.k_read) > 1e-9);

  // несигурният мащаб е най-честата грешка — затова е най-горе, а не скрит в „Мащаб“
  const changed = Math.abs(state.k - state.k_read) > 1e-9;
  const unsure = !changed && (['median_fallback', 'single'].includes(meta.calibration.method)
                              || meta.warnings.some(w => w.includes('мащабът е несигурен')));
  const offBig = pairs.length && Math.abs(off) >= 5;
  const alert = $('#rv-scale-alert');
  alert.hidden = !(meta.editable && (offBig || unsure));
  $('#rv-scale-fit2').hidden = !(meta.editable && pairs.length && Math.abs(off) >= 2);
  $('#rv-scale-alert-text').textContent = [
    offBig ? t('Площите от чертежа са средно {п} % {посока} от изчислените.',
               {п: number(Math.abs(off), 1), посока: off > 0 ? t('по-големи') : t('по-малки')}) : '',
    unsure ? t('Размерите по чертежа не съвпадат помежду си, затова мащабът е приблизителен.') : '',
    t('Нагласете го по площите или измерете един размер, който знаете.'),
  ].filter(Boolean).join(' ');
  if(!alert.hidden) $('#rv-scale').open = true;

  // лентата под чертежа — накратко какво е състоянието
  const stProblems = $('#rv-st-problems');
  stProblems.textContent = problems.length ? t('{брой} за поправяне', {брой: problems.length}) : t('Няма грешки');
  stProblems.className = 'rv-st ' + (problems.length ? 'bad' : 'ok');
  stProblems.disabled = !problems.length;
  const totalStated = state.rooms.reduce((s, r) => s + (r.stated || 0), 0);
  $('#rv-st-area').textContent = total
    ? t('Площ {м} м²', {м: number(total, 1)}) + (totalStated ? ' · ' + t('по чертежа {м} м²', {м: number(totalStated, 1)}) : '')
    : '';
  $('#rv-st-area').className = 'rv-st' + (offBig ? ' warn' : '');
  $('#rv-st-scale').textContent = t('Мащаб 1 px = {мм} мм', {мм: number(state.k, 2)});
  $('#rv-st-scale').className = 'rv-st' + (unsure ? ' warn' : '');

  renderProps();
}

function fitScaleToAreas(){
  const factor = Number($('#rv-scale-fit').dataset.factor) || 1;
  if(Math.abs(factor - 1) < 1e-6) return;
  change(() => { state.k *= factor; });
  say(t('Мащабът е нагласен по въведените площи.'));
}

function renderProps(){
  const box = $('#rv-props-body');
  const off = meta.editable ? '' : 'disabled';
  if(!selected){
    box.innerHTML = `<p class="dash-muted">${text(meta.editable ? t('Изберете стена, отвор или помещение върху чертежа — или добавете липсващо с инструментите отгоре.') : t('Планът е потвърден — тук се вижда как е построен.'))}</p>`;
    return;
  }
  if(selected.type === 'wall'){
    const w = wallById(selected.id);
    if(!w){ selected = null; return renderProps(); }
    const n = state.openings.filter(o => o.wall === w.id).length;
    box.innerHTML = `<h3>${text(t('Стена'))}</h3>
      <label class="dash-field">${text(t('Дължина, м'))}<span class="rv-len"><input class="input" type="number" min="0.1" max="100" step="0.01"
        value="${(wallLenMm(w) / 1000).toFixed(2)}" data-prop="length" ${off}></span></label>
      ${meta.editable ? `<p class="dash-muted rv-small">${text(t('Новата дължина мести втория край по посоката на стената — заедно със стените, закачени за него.'))}</p>` : ''}
      <dl class="rv-facts"><div><dt>${text(t('Отвори'))}</dt><dd>${n}</dd></div></dl>
      <label class="dash-field">${text(t('Дебелина, мм'))}<input class="input" type="number" min="40" max="800" step="10" value="${w.thickness_mm}" data-prop="thickness_mm" ${off}></label>
      <label class="rv-check"><input type="checkbox" data-prop="exterior" ${w.exterior ? 'checked' : ''} ${off}> ${text(t('Външна стена'))}</label>
      ${meta.editable ? `<button type="button" class="dash-btn dash-btn-sm dash-btn-danger" data-delete-selected>${text(n ? t('Изтрий стената и отворите ѝ') : t('Изтрий стената'))}</button>` : ''}`;
  }else if(selected.type === 'opening'){
    const o = state.openings.find(x => x.id === selected.id);
    if(!o){ selected = null; return renderProps(); }
    box.innerHTML = `<h3>${text(KIND_WORD[o.kind])}</h3>
      <label class="dash-field">${text(t('Вид'))}<select class="input" data-prop="kind" ${off}>
        ${Object.entries(KIND_WORD).map(([k, w]) => `<option value="${k}" ${k === o.kind ? 'selected' : ''}>${text(w)}</option>`).join('')}</select></label>
      <label class="dash-field">${text(t('Ширина, мм'))}<input class="input" type="number" min="300" max="6000" step="10" value="${Math.round(o.width_mm)}" data-prop="width_mm" ${off}></label>
      <label class="dash-field">${text(t('Височина, мм'))}<input class="input" type="number" min="300" max="3000" step="10" value="${Math.round(o.height_mm)}" data-prop="height_mm" ${off}></label>
      ${o.kind === 'window' ? `<label class="dash-field">${text(t('Перваз, мм'))}<input class="input" type="number" min="0" max="2000" step="10" value="${Math.round(o.sill_mm)}" data-prop="sill_mm" ${off}></label>` : ''}
      <p class="dash-muted rv-small">${text(t('Влачете отвора по стената, за да го преместите.'))}</p>
      ${meta.editable ? `<button type="button" class="dash-btn dash-btn-sm dash-btn-danger" data-delete-selected>${text(t('Изтрий отвора'))}</button>` : ''}`;
  }else{
    const r = state.rooms.find(x => x.id === selected.id);
    if(!r){ selected = null; return renderProps(); }
    const info = check?.rooms?.find(x => x.id === r.id);
    box.innerHTML = `<h3>${text(t('Помещение'))}</h3>
      <label class="dash-field">${text(t('Име'))}<input class="input" type="text" maxlength="60" value="${text(r.name)}" data-prop="name" ${off}></label>
      <label class="dash-field">${text(t('Площ по чертежа, м²'))}<input class="input" type="number" min="0.5" max="1000" step="0.01" value="${r.stated ?? ''}" placeholder="—" data-prop="stated" ${off}></label>
      <dl class="rv-facts"><div><dt>${text(t('Изчислена площ'))}</dt><dd>${info?.area_m2 ? `${number(info.area_m2, 2)} ${t('м²')}` : text(t('не е затворено'))}</dd></div></dl>
      <p class="dash-muted rv-small">${text(t('Точката на помещението трябва да е вътре в него — влачете я, ако е встрани.'))}</p>
      ${meta.editable ? `<button type="button" class="dash-btn dash-btn-sm dash-btn-danger" data-delete-selected>${text(t('Изтрий помещението'))}</button>` : ''}`;
  }
}

function syncButtons(){
  const problems = check?.problems?.length || 0;
  $('#rv-save').disabled = !dirty;
  $('#rv-undo').disabled = !history.length;
  $('#rv-redo').disabled = !future.length;
  $('#rv-confirm').disabled = !meta?.editable;
  $('#rv-confirm-note').textContent = problems
    ? t('Има {брой} неща за поправяне — вижте списъка вдясно.', {брой: problems})
    : (dirty ? t('Промените ще се запишат при потвърждението.') : t('Всичко изглежда наред.'));
  $('#rv-confirm-note').classList.toggle('bad', problems > 0);
}

/* =================== промени, отмяна, проверка =================== */
const snapshot = () => JSON.stringify({walls: state.walls, openings: state.openings, rooms: state.rooms, k: state.k});
function restore(s){
  const d = JSON.parse(s);
  Object.assign(state, d);
}
function change(fn, {recheck = true} = {}){
  history.push(snapshot());
  if(history.length > 100) history.shift();
  future = [];
  fn();
  dirty = true;
  afterChange(recheck);
}
function afterChange(recheck = true){
  render(); renderSide(); syncButtons();
  if(recheck) scheduleCheck();
}
function undo(){
  if(!history.length) return;
  future.push(snapshot());
  restore(history.pop());
  dirty = true;
  afterChange();
}
function redo(){
  if(!future.length) return;
  history.push(snapshot());
  restore(future.pop());
  dirty = true;
  afterChange();
}
function scheduleCheck(){
  clearTimeout(checkTimer);
  checkTimer = setTimeout(runCheck, 350);
}
async function runCheck(){
  const seq = ++checkSeq;
  $('#rv-checking').hidden = false;
  try{
    const reply = await api(`/api/my/plans/${state.id}/review-check`, {method: 'POST', headers: json,
      body: JSON.stringify({plan: toPlan(), mm_per_px: state.k})});
    if(seq !== checkSeq) return;
    check = reply.check;
    $('#rv-error').hidden = true;
  }catch(error){
    if(seq !== checkSeq) return;
    $('#rv-error').hidden = false;
    $('#rv-error').textContent = error.message;
  }finally{
    if(seq === checkSeq) $('#rv-checking').hidden = true;
  }
  render(); renderSide(); syncButtons();
}
function say(message){
  const live = $('#rv-live');
  live.textContent = '';
  requestAnimationFrame(() => { live.textContent = message; });
}

function nextId(prefix, list){
  let n = list.length + 1;
  while(list.some(x => x.id === prefix + n)) n++;
  return prefix + n;
}

function deleteSelected(){
  if(!selected || !meta.editable) return;
  const {type, id} = selected;
  change(() => {
    if(type === 'wall'){
      state.walls = state.walls.filter(w => w.id !== id);
      state.openings = state.openings.filter(o => o.wall !== id);
    }else if(type === 'opening') state.openings = state.openings.filter(o => o.id !== id);
    else state.rooms = state.rooms.filter(r => r.id !== id);
    selected = null;
  });
  say(t('Изтрито.'));
}

/* =================== мишка, пръст, клавиатура =================== */
function pointAt(event){
  const box = svg().getBoundingClientRect();
  return [(event.clientX - box.left - view.x) / view.s, (event.clientY - box.top - view.y) / view.s];
}
function nearestWall(p, maxPx){
  let best = null;
  for(const w of state.walls){
    const vx = w.b[0] - w.a[0], vy = w.b[1] - w.a[1];
    const len2 = vx * vx + vy * vy || 1;
    const tt = Math.max(0, Math.min(1, ((p[0] - w.a[0]) * vx + (p[1] - w.a[1]) * vy) / len2));
    const q = [w.a[0] + vx * tt, w.a[1] + vy * tt];
    const d = dist(p, q);
    if(d <= maxPx && (!best || d < best.d)) best = {wall: w, t: tt, q, d};
  }
  return best;
}
/* Закачане: към край на стена, после към стена (Т-образно), после права линия. */
function snapPoint(p, from = null, skip = null){
  const tol = screenPx(SNAP);
  let best = null;
  for(const w of state.walls) for(const end of ['a', 'b']){
    if(skip && skip.some(s => s.w === w && s.end === end)) continue;
    const d = dist(p, w[end]);
    if(d <= tol && (!best || d < best.d)) best = {p: [...w[end]], d};
  }
  if(best) return {p: best.p, snap: best.p};
  const near = nearestWall(p, tol);
  if(near && (!skip || !skip.some(s => s.w === near.wall))) return {p: near.q, snap: near.q};
  if(from){
    const dx = p[0] - from[0], dy = p[1] - from[1];
    const angle = Math.atan2(dy, dx);
    for(const target of [0, Math.PI / 2, Math.PI, -Math.PI / 2, -Math.PI]){
      if(Math.abs(angle - target) < AXIS){
        const len = Math.hypot(dx, dy);
        return {p: [from[0] + Math.cos(target) * len, from[1] + Math.sin(target) * len], snap: null};
      }
    }
  }
  return {p, snap: null};
}

const pointers = new Map();
function onDown(event){
  if(!state) return;
  svg().setPointerCapture?.(event.pointerId);
  pointers.set(event.pointerId, [event.clientX, event.clientY]);
  if(pointers.size === 2){            // два пръста — мащаб и местене
    drag = {type: 'pinch', start: [...pointers.values()], view: {...view}};
    draft = null;
    return;
  }
  const p = pointAt(event);
  const target = event.target;
  if(event.button === 1 || (event.button === 0 && event.altKey && tool === 'select' && !target.dataset.handle)){
    drag = {type: 'pan', from: [event.clientX, event.clientY], view: {...view}};
    return;
  }
  if(!meta.editable || tool === 'select'){
    const handle = target.dataset?.handle;
    if(handle && meta.editable){
      const [wid, end] = handle.split(':');
      const w = wallById(wid);
      // заедно с краищата на другите стени в същата точка (Alt — само този)
      const joined = event.shiftKey ? [{w, end}] : state.walls.flatMap(x => ['a', 'b']
        .filter(e => dist(x[e], w[end]) < 0.5).map(e => ({w: x, end: e})));
      drag = {type: 'handle', joined, before: snapshot(), moved: false};
      return;
    }
    const room = target.closest?.('[data-room]')?.dataset.room;
    const opening = target.dataset?.opening;
    const wall = target.dataset?.wall;
    if(room){ select({type: 'room', id: room}); if(meta.editable) drag = {type: 'room', id: room, before: snapshot(), moved: false}; return; }
    if(opening){ select({type: 'opening', id: opening}); if(meta.editable) drag = {type: 'opening', id: opening, before: snapshot(), moved: false}; return; }
    if(wall){ select({type: 'wall', id: wall}); return; }
    select(null);
    drag = {type: 'pan', from: [event.clientX, event.clientY], view: {...view}};
    return;
  }
  if(tool === 'wall'){
    const s = event.shiftKey ? {p} : snapPoint(p, draft?.a);
    typed = '';
    if(!draft){ draft = {a: s.p, b: s.p}; render(); return; }
    if(dist(draft.a, s.p) < screenPx(4)){ draft = null; render(); return; }
    addWall(draft.a, s.p);
    return;
  }
  if(tool === 'measure'){
    const s = event.shiftKey ? {p} : snapPoint(p, measure && !measure.done ? measure.a : null);
    if(!measure || measure.done){
      measure = {a: s.p, b: s.p, done: false};
      $('#rv-measure').hidden = true;
    }else if(dist(measure.a, s.p) >= screenPx(6)){
      measure.b = s.p; measure.done = true;
      $('#rv-measure').hidden = false;
      const input = $('#rv-measure-m');
      input.value = '';
      requestAnimationFrame(() => input.focus());
    }
    render();
    return;
  }
  if(DEFAULTS[tool]){
    const near = nearestWall(p, screenPx(SNAP * 1.5));
    if(!near){ say(t('Щракнете по-близо до стена.')); return; }
    const d = DEFAULTS[tool];
    const len = wallLenMm(near.wall);
    if(len < d.width_mm + 100){ say(t('Стената е твърде къса за този отвор.')); return; }
    const half = d.width_mm / 2 / len;
    change(() => {
      const id = nextId(d.prefix, state.openings);
      state.openings.push({id, kind: tool, wall: near.wall.id, t: Math.min(1 - half, Math.max(half, near.t)),
                           width_mm: d.width_mm, height_mm: d.height_mm, sill_mm: d.sill_mm});
      selected = {type: 'opening', id};
    });
    say(t('Добавен отвор: {вид}.', {вид: KIND_WORD[tool]}));
    return;
  }
  if(tool === 'room'){
    change(() => {
      const id = nextId('R', state.rooms);
      state.rooms.push({id, name: t('Помещение {номер}', {номер: state.rooms.length + 1}), p, stated: null});
      selected = {type: 'room', id};
    });
    setTool('select');
    requestAnimationFrame(() => { const input = $('#rv-props-body [data-prop="name"]'); input?.focus(); input?.select(); });
  }
}
function addWall(a, b){
  change(() => {
    const id = nextId('W', state.walls);
    state.walls.push({id, a, b, thickness_mm: 120, exterior: false});
    selected = {type: 'wall', id};
  });
  draft = {a: b, b};
  typed = '';
  say(t('Добавена стена, {м} м.', {м: number(dist(a, b) * state.k / 1000, 2)}));
}
/* „3,5“ или „3.5“ е в метри; над 100 е в милиметри (както по чертежа: „3500“). */
function parseLength(value){
  const v = Number(String(value).trim().replace(',', '.'));
  if(!Number.isFinite(v) || v <= 0) return null;
  return v > 100 ? v : v * 1000;
}
/* Набраната дължина: стената върви натам, накъдето сочи курсорът. */
function wallFromTyped(){
  const mm = parseLength(typed);
  const len = dist(draft.a, draft.b);
  if(!mm || len < 1e-6){ say(t('Насочете стената с мишката, после въведете дължината.')); return; }
  const k = mm / state.k / len;
  addWall(draft.a, [draft.a[0] + (draft.b[0] - draft.a[0]) * k, draft.a[1] + (draft.b[1] - draft.a[1]) * k]);
}
/* Нова дължина на стена: вторият край се мести по посоката ѝ, а с него и закачените стени. */
function setWallLength(w, mm){
  const len = dist(w.a, w.b);
  if(len < 1e-6) return;
  const old = [...w.b];
  const k = mm / state.k / len;
  const b = [w.a[0] + (w.b[0] - w.a[0]) * k, w.a[1] + (w.b[1] - w.a[1]) * k];
  const oldMm = wallLenMm(w);
  for(const x of state.walls) for(const end of ['a', 'b']) if(dist(x[end], old) < 0.5) x[end] = [...b];
  for(const o of state.openings) if(o.wall === w.id) o.t = Math.min(1, o.t * oldMm / mm);
}
function applyMeasure(){
  const mm = parseLength($('#rv-measure-m').value);
  if(!mm || !measure?.done){ $('#rv-measure-m').focus(); return; }
  const px = dist(measure.a, measure.b);
  change(() => { state.k = mm / px; });
  measure = null;
  $('#rv-measure').hidden = true;
  setTool('select');
  say(t('Мащабът е нагласен: 1 пиксел = {мм} мм.', {мм: number(state.k, 2)}));
}
function cancelMeasure(){
  measure = null;
  $('#rv-measure').hidden = true;
  render();
}
/* Щракване по грешка: чертежът отива при нея и я огражда за миг. */
function focusItem(type, id){
  let pts = [];
  if(type === 'wall'){ const w = wallById(id); if(w) pts = [w.a, w.b]; }
  else if(type === 'opening'){
    const o = state.openings.find(x => x.id === id), w = o && wallById(o.wall);
    if(w) pts = openingEnds(o, w);
  }else{
    const r = state.rooms.find(x => x.id === id);
    const poly = check?.rooms?.find(x => x.id === id)?.polygon;
    if(poly) pts = poly.map(toPx);
    else if(r){ const d = 2500 / state.k; pts = [[r.p[0] - d, r.p[1] - d], [r.p[0] + d, r.p[1] + d]]; }
  }
  if(!pts.length) return;
  const xs = pts.map(p => p[0]), ys = pts.map(p => p[1]);
  const box = [Math.min(...xs), Math.min(...ys), Math.max(...xs), Math.max(...ys)];
  const c = [(box[0] + box[2]) / 2, (box[1] + box[3]) / 2];
  const area = svg().getBoundingClientRect();
  const W = area.width || 800, H = area.height || 560;
  const need = Math.max(box[2] - box[0], box[3] - box[1], 1500 / state.k);
  const s = Math.min(20, Math.max(fitS, Math.min(W, H) * 0.6 / need));
  const target = {s, x: W / 2 - c[0] * s, y: H / 2 - c[1] * s};
  ping = {p: c, r: need * 0.6};
  clearTimeout(focusItem.timer);
  focusItem.timer = setTimeout(() => { ping = null; render(); }, 2400);
  if(reducedMotion()){ view = target; render(); return; }
  const from = {...view}, start = performance.now();
  const step = now => {
    const k = Math.min(1, (now - start) / 320), e = 1 - (1 - k) ** 3;
    view = {s: from.s + (target.s - from.s) * e, x: from.x + (target.x - from.x) * e, y: from.y + (target.y - from.y) * e};
    render();
    if(k < 1) requestAnimationFrame(step);
  };
  requestAnimationFrame(step);
}
function onMove(event){
  if(!state) return;
  if(pointers.has(event.pointerId)) pointers.set(event.pointerId, [event.clientX, event.clientY]);
  if(drag?.type === 'pinch' && pointers.size === 2){
    const [a, b] = [...pointers.values()], [a0, b0] = drag.start;
    const scale = Math.hypot(b[0] - a[0], b[1] - a[1]) / (Math.hypot(b0[0] - a0[0], b0[1] - a0[1]) || 1);
    const box = svg().getBoundingClientRect();
    const mid0 = [(a0[0] + b0[0]) / 2 - box.left, (a0[1] + b0[1]) / 2 - box.top];
    const mid = [(a[0] + b[0]) / 2 - box.left, (a[1] + b[1]) / 2 - box.top];
    const s = Math.min(20, Math.max(0.05, drag.view.s * scale));
    view = {s, x: mid[0] - (mid0[0] - drag.view.x) * s / drag.view.s, y: mid[1] - (mid0[1] - drag.view.y) * s / drag.view.s};
    render();
    return;
  }
  const p = pointAt(event);
  if(drag?.type === 'pan'){
    view = {...drag.view, x: drag.view.x + event.clientX - drag.from[0], y: drag.view.y + event.clientY - drag.from[1]};
    render();
    return;
  }
  if(drag?.type === 'handle'){
    const fixed = drag.joined.length === 1 ? drag.joined[0].w[drag.joined[0].end === 'a' ? 'b' : 'a'] : null;
    const s = snapPoint(p, fixed, drag.joined);
    drag.joined.forEach(({w, end}) => { w[end] = [...s.p]; });
    drag.moved = true;
    hover = {snap: s.snap};
    render();
    return;
  }
  if(drag?.type === 'room'){
    const r = state.rooms.find(x => x.id === drag.id);
    r.p = p; drag.moved = true;
    render();
    return;
  }
  if(drag?.type === 'opening'){
    const o = state.openings.find(x => x.id === drag.id);
    const w = wallById(o.wall);
    const vx = w.b[0] - w.a[0], vy = w.b[1] - w.a[1];
    const len2 = vx * vx + vy * vy || 1;
    const half = o.width_mm / 2 / wallLenMm(w);
    o.t = Math.max(half, Math.min(1 - half, ((p[0] - w.a[0]) * vx + (p[1] - w.a[1]) * vy) / len2));
    drag.moved = true;
    render();
    return;
  }
  if(tool === 'wall'){
    const s = event.shiftKey ? {p, snap: null} : snapPoint(p, draft?.a);
    hover = {snap: s.snap};
    if(draft) draft.b = s.p;
    render();
  }else if(tool === 'measure'){
    const s = event.shiftKey ? {p, snap: null} : snapPoint(p, measure && !measure.done ? measure.a : null);
    hover = {snap: s.snap};
    if(measure && !measure.done) measure.b = s.p;
    render();
  }else if(DEFAULTS[tool]){
    hover = {wall: nearestWall(p, screenPx(SNAP * 1.5))?.wall.id};
    render();
  }
}
function onUp(event){
  pointers.delete(event.pointerId);
  if(!drag) return;
  if(['handle', 'room', 'opening'].includes(drag.type) && drag.moved){
    history.push(drag.before);
    if(history.length > 100) history.shift();
    future = [];
    dirty = true;
    hover = null;
    afterChange();
  }
  if(drag.type !== 'pinch' || pointers.size === 0) drag = null;
}
function onWheel(event){
  if(!state) return;
  event.preventDefault();
  const box = svg().getBoundingClientRect();
  zoomAt(event.clientX - box.left, event.clientY - box.top, Math.exp(-event.deltaY * 0.0015));
}
function zoomAt(cx, cy, factor){
  const s = Math.min(20, Math.max(0.05, view.s * factor));
  view = {s, x: cx - (cx - view.x) * s / view.s, y: cy - (cy - view.y) * s / view.s};
  render();
}
function fit(){
  const box = svg().getBoundingClientRect();
  const w = box.width || 800, h = box.height || 560;
  const s = Math.min(w / img.w, h / img.h) * 0.94;
  fitS = s;
  view = {s, x: (w - img.w * s) / 2, y: (h - img.h * s) / 2};
  render();
}
function select(what){
  selected = what;
  render(); renderSide();
  if(what?.type === 'room') $(`[data-room-row="${CSS.escape(what.id)}"]`)?.scrollIntoView({block: 'nearest', behavior: reducedMotion() ? 'auto' : 'smooth'});
}
function setTool(name){
  if(!meta?.editable) name = 'select';
  tool = name;
  draft = null; hover = null; typed = '';
  if(name !== 'measure'){ measure = null; $('#rv-measure').hidden = true; }
  $$('[data-tool]').forEach(b => b.setAttribute('aria-pressed', String(b.dataset.tool === name)));
  $('#rv-help').textContent = TOOL_HELP[name];
  $('#rv-canvas').dataset.tool = name;
  placePill();
  render();
}
/* Плъзгащото се петно под избрания инструмент (като „Toolbar Dock“). */
function placePill(){
  const on = $('.rv-dock [data-tool][aria-pressed="true"]'), pill = $('.rv-dock-pill');
  if(!on || !pill || !on.offsetWidth) return;
  pill.style.width = on.offsetWidth + 'px';
  pill.style.transform = `translateX(${on.offsetLeft}px)`;
}
/* Една подсказка за цялата лента — плъзга се към бутона и казва клавиша му. */
function showTip(button){
  const dock = button.closest('.rv-dock');
  const tip = dock ? $('#rv-tiprail') : $('#rv-hudtip');
  if(!tip || !button.dataset.label) return;
  tip.querySelector('b').textContent = button.dataset.label;
  tip.querySelector('kbd').textContent = button.dataset.key || '';
  tip.classList.add('on');
  if(dock){
    const x = button.offsetLeft + button.offsetWidth / 2 - tip.offsetWidth / 2;
    tip.style.transform = `translateX(${Math.max(0, Math.min(dock.offsetWidth - tip.offsetWidth, x))}px)`;
    return;
  }
  const canvas = $('#rv-canvas').getBoundingClientRect(), b = button.getBoundingClientRect();
  const x = Math.max(6, Math.min(canvas.width - tip.offsetWidth - 6, b.left - canvas.left + b.width / 2 - tip.offsetWidth / 2));
  const below = b.top - canvas.top < canvas.height / 2;
  const y = below ? b.bottom - canvas.top + 8 : b.top - canvas.top - tip.offsetHeight - 8;
  tip.style.transform = `translate(${x}px, ${y}px)`;
}
function hideTip(){ $$('#rv-tiprail, #rv-hudtip').forEach(x => x.classList.remove('on')); }
function setViewMode(mode){
  viewMode = mode;
  $$('[data-view-mode]').forEach(b => b.setAttribute('aria-pressed', String(b.dataset.viewMode === mode)));
  render();
}
function toggleDims(){
  showDims = !showDims;
  $('#rv-dims').setAttribute('aria-pressed', String(showDims));
  render();
}
function toggleKeys(force){
  const box = $('#rv-keys');
  const open = force ?? box.hidden;
  box.hidden = !open;
  $('#rv-keys-btn').setAttribute('aria-expanded', String(open));
}

function onKey(event){
  if($('[data-view="proverka"]').hidden || !state) return;
  const typing = /^(INPUT|SELECT|TEXTAREA)$/.test(document.activeElement?.tagName);
  if((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 'z' && !typing){
    event.preventDefault();
    if(event.shiftKey) redo(); else undo();
    return;
  }
  if((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 'y' && !typing){ event.preventDefault(); redo(); return; }
  if(typing || event.ctrlKey || event.metaKey || event.altKey) return;
  // докато се чертае стена, цифрите са дължината ѝ: „3,5“ и Enter
  if(tool === 'wall' && draft && dist(draft.a, draft.b) > 0){
    if(/^[0-9.,]$/.test(event.key)){ event.preventDefault(); typed += event.key; render(); return; }
    if(event.key === 'Backspace' && typed){ event.preventDefault(); typed = typed.slice(0, -1); render(); return; }
    if(event.key === 'Enter' && typed){ event.preventDefault(); wallFromTyped(); return; }
  }
  const key = event.key.toLowerCase();
  if(TOOL_KEYS[key] && meta.editable){ setTool(TOOL_KEYS[key]); return; }
  if(key === 'l'){ toggleDims(); return; }
  if(event.key === '?'){ toggleKeys(); return; }
  if(event.key === 'Escape'){
    if(!$('#rv-keys').hidden) toggleKeys(false);
    else if(typed){ typed = ''; render(); }
    else if(draft){ draft = null; render(); }
    else if(measure) cancelMeasure();
    else if(tool !== 'select') setTool('select');
    else select(null);
    return;
  }
  if((event.key === 'Delete' || event.key === 'Backspace') && selected){ event.preventDefault(); deleteSelected(); return; }
  if(document.activeElement === $('#rv-canvas')){
    const step = 40;
    const moves = {ArrowLeft: [step, 0], ArrowRight: [-step, 0], ArrowUp: [0, step], ArrowDown: [0, -step]};
    if(moves[event.key]){ event.preventDefault(); view.x += moves[event.key][0]; view.y += moves[event.key][1]; render(); }
    if(event.key === '+' || event.key === '='){ const b = svg().getBoundingClientRect(); zoomAt(b.width / 2, b.height / 2, 1.25); }
    if(event.key === '-'){ const b = svg().getBoundingClientRect(); zoomAt(b.width / 2, b.height / 2, 0.8); }
    if(event.key === '0') fit();
  }
}

/* =================== запис и потвърждение =================== */
async function save(){
  try{
    $('#rv-save').disabled = true;
    const reply = await api(`/api/my/plans/${state.id}/review`, {method: 'POST', headers: json,
      body: JSON.stringify({plan: toPlan(), mm_per_px: state.k})});
    fromPlan(reply.plan, reply.mm_per_px, state.origin);
    check = reply.check;
    dirty = false;
    $('#rv-edited').hidden = false;
    afterChange(false);
    say(t('Промените са записани.'));
  }catch(error){ alert(error.message); syncButtons(); }
}
async function confirmPlan(){
  const button = $('#rv-confirm');
  button.disabled = true;
  try{
    await api(`/api/my/plans/${state.id}/confirm`, {method: 'POST', headers: json,
      body: JSON.stringify(dirty ? {plan: toPlan(), mm_per_px: state.k} : {})});
    dirty = false;
    location.hash = '#plan/' + state.id;
  }catch(error){
    button.disabled = false;
    if(error.status === 422){
      try{ check = (await api(`/api/my/plans/${state.id}/review`)).check; }catch{ /* старата проверка остава */ }
      render(); renderSide(); syncButtons();
      $('#rv-problems-box').scrollIntoView({block: 'nearest', behavior: reducedMotion() ? 'auto' : 'smooth'});
      say(error.message);
    }else alert(error.message);
  }
}
async function resetPlan(){
  if(!confirm(t('Да върна ли плана, както го разчете системата? Вашите промени ще се изгубят.'))) return;
  try{
    const data = await api(`/api/my/plans/${state.id}/review-reset`, {method: 'POST', headers: json, body: '{}'});
    state.k_read = data.mm_per_px_read;
    fromPlan(data.plan, data.mm_per_px, data.origin_px);
    check = data.check;
    history = []; future = []; dirty = false; selected = null;
    $('#rv-edited').hidden = true;
    afterChange(false);
    say(t('Планът е върнат както е разчетен.'));
  }catch(error){ alert(error.message); }
}

export const reviewDirty = () => dirty && !$('[data-view="proverka"]').hidden;

/* =================== връзките =================== */
function wire(){
  const canvas = $('#rv-canvas');
  if(!canvas || canvas.dataset.wired) return;
  canvas.dataset.wired = '1';
  const root = svg();
  root.addEventListener('pointerdown', onDown);
  root.addEventListener('pointermove', onMove);
  root.addEventListener('pointerup', onUp);
  root.addEventListener('pointercancel', onUp);
  root.addEventListener('dblclick', () => { if(tool === 'wall'){ draft = null; render(); } });
  root.addEventListener('wheel', onWheel, {passive: false});
  addEventListener('keydown', onKey);
  addEventListener('resize', () => { if(!$('[data-view="proverka"]').hidden && state) render(); });
  addEventListener('beforeunload', event => { if(reviewDirty()){ event.preventDefault(); event.returnValue = ''; } });
  $$('[data-tool]').forEach(b => b.addEventListener('click', () => setTool(b.dataset.tool)));
  $('#rv-undo').addEventListener('click', undo);
  $('#rv-redo').addEventListener('click', redo);
  $('#rv-fit').addEventListener('click', fit);
  $('#rv-zoom-in').addEventListener('click', () => { const b = svg().getBoundingClientRect(); zoomAt(b.width / 2, b.height / 2, 1.25); });
  $('#rv-zoom-out').addEventListener('click', () => { const b = svg().getBoundingClientRect(); zoomAt(b.width / 2, b.height / 2, 0.8); });
  $('#rv-opacity').addEventListener('input', () => {
    if(viewMode !== 'both') return setViewMode('both');
    const image = $('#rv-svg .rv-img');
    if(image) image.style.opacity = imageOpacity();
  });
  $$('[data-view-mode]').forEach(b => b.addEventListener('click', () => setViewMode(b.dataset.viewMode)));
  $('#rv-dims').addEventListener('click', toggleDims);
  $('#rv-keys-btn').addEventListener('click', () => toggleKeys());
  $$('.rv-dock [data-label], .rv-hud [data-label]').forEach(b => {
    b.addEventListener('pointerenter', () => showTip(b));
    b.addEventListener('focus', () => showTip(b));
    b.addEventListener('pointerleave', hideTip);
    b.addEventListener('blur', hideTip);
  });
  $('#rv-measure').addEventListener('submit', event => { event.preventDefault(); applyMeasure(); });
  $('#rv-measure-cancel').addEventListener('click', cancelMeasure);
  $('#rv-measure').addEventListener('keydown', event => { if(event.key === 'Escape'){ event.stopPropagation(); cancelMeasure(); $('#rv-canvas').focus(); } });
  $('#rv-st-problems').addEventListener('click', () => $('#rv-problems [data-problem]')?.click());
  $$('[data-tool-go]').forEach(b => b.addEventListener('click', () => {
    setTool(b.dataset.toolGo);
    $('#rv-canvas').scrollIntoView({block: 'nearest', behavior: reducedMotion() ? 'auto' : 'smooth'});
    $('#rv-canvas').focus({preventScroll: true});
  }));
  addEventListener('resize', placePill);
  $('#rv-save').addEventListener('click', save);
  $('#rv-confirm').addEventListener('click', confirmPlan);
  $('#rv-reset').addEventListener('click', resetPlan);
  $('#rv-scale-fit').addEventListener('click', fitScaleToAreas);
  $('#rv-scale-fit2').addEventListener('click', fitScaleToAreas);
  $('#rv-scale-back').addEventListener('click', () => { change(() => { state.k = state.k_read; }); });
  // полетата вдясно — промяната се записва при напускане на полето (без история за всяка буква)
  document.addEventListener('change', event => {
    const field = event.target;
    if(!field.closest('[data-view="proverka"]') || !state || !meta.editable) return;
    if(field.dataset.roomName || field.dataset.roomStated){
      const r = state.rooms.find(x => x.id === (field.dataset.roomName || field.dataset.roomStated));
      if(!r) return;
      change(() => {
        if(field.dataset.roomName) r.name = field.value.trim() || r.name;
        else r.stated = field.value === '' ? null : Math.max(0.5, Math.min(1000, Number(field.value)));
      }, {recheck: !!field.dataset.roomStated || true});
      return;
    }
    const prop = field.dataset.prop;
    if(!prop || !selected) return;
    change(() => {
      if(selected.type === 'wall'){
        const w = wallById(selected.id);
        if(prop === 'exterior') w.exterior = field.checked;
        else if(prop === 'length'){
          const mm = parseLength(field.value);
          if(mm) setWallLength(w, Math.max(100, Math.min(100000, mm)));
        }
        else w.thickness_mm = Math.max(40, Math.min(800, Number(field.value) || w.thickness_mm));
      }else if(selected.type === 'opening'){
        const o = state.openings.find(x => x.id === selected.id);
        if(prop === 'kind'){
          o.kind = field.value;
          if(o.kind === 'window' && !o.sill_mm) o.sill_mm = DEFAULTS.window.sill_mm;
          if(o.kind !== 'window') o.sill_mm = 0;
        }else{
          const limits = {width_mm: [300, 6000], height_mm: [300, 3000], sill_mm: [0, 2000]}[prop];
          o[prop] = Math.max(limits[0], Math.min(limits[1], Number(field.value) || o[prop]));
        }
      }else{
        const r = state.rooms.find(x => x.id === selected.id);
        if(prop === 'name') r.name = field.value.trim() || r.name;
        else r.stated = field.value === '' ? null : Math.max(0.5, Math.min(1000, Number(field.value)));
      }
    });
  });
  document.addEventListener('click', event => {
    if(!event.target.closest('[data-view="proverka"]') || !state) return;
    if(event.target.closest('[data-delete-selected]')){ deleteSelected(); return; }
    const del = event.target.closest('[data-room-del]');
    if(del){ selected = {type: 'room', id: del.dataset.roomDel}; deleteSelected(); return; }
    const row = event.target.closest('[data-room-row]');
    if(row && !event.target.closest('input')) select({type: 'room', id: row.dataset.roomRow});
    const problem = event.target.closest('[data-problem]');
    if(problem){
      const id = problem.dataset.problem;
      const type = state.rooms.some(r => r.id === id) ? 'room' : state.openings.some(o => o.id === id) ? 'opening' : 'wall';
      select({type, id});
      focusItem(type, id);
      if(matchMedia('(max-width: 1100px)').matches) $('#rv-canvas').scrollIntoView({block: 'start', behavior: reducedMotion() ? 'auto' : 'smooth'});
    }
  });
  $('#rv-rooms').addEventListener('focusin', event => {
    const id = event.target.dataset?.roomName || event.target.dataset?.roomStated;
    if(id && !(selected?.type === 'room' && selected.id === id)){ selected = {type: 'room', id}; render(); renderProps(); }
  });
}
wire();

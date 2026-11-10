/* Dometria Admin — панелът (admin.<домейна>). Без външни библиотеки: графиките
   са SVG, движението — CSS + requestAnimationFrame. Данните — /api/* (core/admin_web.py).
   Разделите: #/ табло · #/users потребители · #/activity активност · #/discord съобщения от
   бота (discord.js) · #/settings настройки. */
import { renderDiscord } from './discord.js';
const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => [...r.querySelectorAll(s)];
const ESC = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' };
const esc = (v) => String(v ?? '').replace(/[&<>"']/g, (c) => ESC[c]);
const nf = new Intl.NumberFormat('bg-BG');
const money = new Intl.NumberFormat('bg-BG', { style: 'currency', currency: 'EUR', maximumFractionDigits: 2 });
const reduced = () => matchMedia('(prefers-reduced-motion: reduce)').matches;
const icon = (id, cls = '') => `<svg class="${cls}" aria-hidden="true"><use href="#${id}"/></svg>`;

const PLANS = {
  free: { name: 'Free', site: 'Безплатен', icon: '🆓', color: '#a3adbb' },
  pro: { name: 'Pro', site: 'Про', icon: '⭐', color: '#7097fe' },
  max: { name: 'Max', site: 'Макс', icon: '👑', color: '#f5c542' },
};
const EVENTS = {
  signup: { icon: 'i-plus', c: 'var(--ok)', label: 'Регистрации' },
  plan: { icon: 'i-star', c: 'var(--pro)', label: 'Планове' },
  generations: { icon: 'i-gift', c: 'var(--warn)', label: 'Генерирания' },
  billing: { icon: 'i-card', c: '#8d96ff', label: 'Абонаменти' },
  discord: { icon: 'i-link', c: '#8d96ff', label: 'Discord' },
  unlink: { icon: 'i-link', c: 'var(--bad)', label: 'Развързан' },
  delete: { icon: 'i-trash', c: 'var(--bad)', label: 'Изтрити' },
};

/* ---------- помощни ---------- */
async function api(path, opts = {}) {
  const res = await fetch(path, { credentials: 'same-origin', ...opts,
    headers: opts.body ? { 'Content-Type': 'application/json' } : {} });
  if (res.status === 401) { location.replace('/login'); throw new Error('влез отново'); }
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.error || `Грешка ${res.status}`);
  return data;
}
const post = (path, body = {}) => api(path, { method: 'POST', body: JSON.stringify(body) });

const fmtDate = (s) => new Date(s * 1000).toLocaleDateString('bg-BG', { day: 'numeric', month: 'short', year: 'numeric' });
const fmtShort = (s) => new Date(s * 1000).toLocaleDateString('bg-BG', { day: 'numeric', month: 'short' });
function rel(s) {
  const d = Date.now() / 1000 - s;
  if (d < 60) return 'току-що';
  if (d < 3600) return `преди ${Math.floor(d / 60)} мин`;
  if (d < 86400) return `преди ${Math.floor(d / 3600)} ч`;
  if (d < 172800) return 'вчера';
  if (d < 7 * 86400) return `преди ${Math.floor(d / 86400)} дни`;
  return fmtDate(s);
}
function hue(text) {
  let h = 0;
  for (const ch of String(text)) h = (h * 31 + ch.codePointAt(0)) % 360;
  return h;
}
const initials = (name) => String(name || '?').split(/[\s@._-]+/).filter(Boolean).slice(0, 2).map((w) => w[0].toUpperCase()).join('') || '?';
const ava = (name, email, cls = '') => `<span class="ava ${cls}" style="--h:${hue(email || name)}">${esc(initials(name))}</span>`;
const hasDc = (du) => du && !du.missing && du.avatar;
const pfp = (u, cls = '') => hasDc(u.discord_user)
  ? `<img class="ava ${cls}" src="${esc(u.discord_user.avatar)}" alt="" loading="lazy" referrerpolicy="no-referrer">` : ava(u.name, u.email, cls);
const planChip = (p) => `<span class="chip ${p}">${PLANS[p]?.icon || ''} ${esc(PLANS[p]?.name || p)}</span>`;

function countUp(el, to, { from = 0, format = (v) => nf.format(Math.round(v)), dur = 1300 } = {}) {
  if (reduced() || from === to) { el.textContent = format(to); return; }
  const t0 = performance.now();
  const step = (t) => {
    const k = Math.min(1, (t - t0) / dur);
    const e = k === 1 ? 1 : 1 - Math.pow(2, -10 * k);           // easeOutExpo
    el.textContent = format(from + (to - from) * e);
    if (k < 1) requestAnimationFrame(step);
  };
  requestAnimationFrame(step);
}

function toast(text, kind = 'ok') {
  const t = document.createElement('div');
  t.className = `toast ${kind}`;
  t.innerHTML = `<i>${kind === 'ok' ? '✓' : '!'}</i><span>${esc(text)}</span>`;
  $('#toasts').append(t);
  setTimeout(() => { t.classList.add('out'); setTimeout(() => t.remove(), 400); }, 4000);
}

function confirmBox({ title, text, ok = 'Потвърди', danger = false }) {
  return new Promise((resolve) => {
    const m = document.createElement('div');
    m.className = 'modal';
    m.innerHTML = `<div class="box" role="alertdialog" aria-modal="true"><h3>${esc(title)}</h3><p>${esc(text)}</p>
      <div class="row-btns"><button class="btn" data-a="no">Откажи</button><button class="btn ${danger ? 'danger' : 'primary'}" data-a="yes">${esc(ok)}</button></div></div>`;
    const done = (v) => { m.remove(); resolve(v); };
    m.addEventListener('click', (e) => { if (e.target === m) done(false); const a = e.target.closest('[data-a]')?.dataset.a; if (a) done(a === 'yes'); });
    document.body.append(m);
    $('[data-a="yes"]', m).focus();
  });
}

// вълничка при натискане на бутон
document.addEventListener('pointerdown', (e) => {
  const b = e.target.closest('.btn');
  if (!b || reduced()) return;
  const r = b.getBoundingClientRect(), s = Math.max(r.width, r.height);
  const w = document.createElement('span');
  w.className = 'ripple';
  Object.assign(w.style, { width: `${s}px`, height: `${s}px`, left: `${e.clientX - r.left - s / 2}px`, top: `${e.clientY - r.top - s / 2}px` });
  b.append(w);
  setTimeout(() => w.remove(), 650);
});

function busy(btn, on) { btn.classList.toggle('busy', on); if (on && !$('.spin', btn)) btn.insertAdjacentHTML('beforeend', '<i class="spin"></i>'); }

/* ---------- графики ---------- */
function smooth(pts) {                                   // Catmull-Rom → Безие
  if (pts.length < 2) return '';
  let d = `M${pts[0][0]},${pts[0][1]}`;
  for (let i = 0; i < pts.length - 1; i++) {
    const p0 = pts[i - 1] || pts[i], p1 = pts[i], p2 = pts[i + 1], p3 = pts[i + 2] || p2;
    const c1 = [p1[0] + (p2[0] - p0[0]) / 6, p1[1] + (p2[1] - p0[1]) / 6];
    const c2 = [p2[0] - (p3[0] - p1[0]) / 6, p2[1] - (p3[1] - p1[1]) / 6];
    d += ` C${c1[0].toFixed(1)},${Math.min(c1[1], 9999).toFixed(1)} ${c2[0].toFixed(1)},${c2[1].toFixed(1)} ${p2[0].toFixed(1)},${p2[1].toFixed(1)}`;
  }
  return d;
}
const dayLabel = (day) => { const [, m, d] = day.split('-'); return `${+d}.${m}`; };
const niceMax = (v) => { const m = Math.max(4, v); const p = Math.pow(10, Math.floor(Math.log10(m))); return Math.ceil(m / p * 2) / 2 * p; };

function drawLine(path) {
  const len = path.getTotalLength();
  path.style.setProperty('--len', len);
  path.classList.add('draw');
}

function areaChart(box, data, unit) {
  const W = box.clientWidth || 600, H = box.clientHeight || 230, L = 30, B = 24, T = 10;
  const max = niceMax(Math.max(...data.map((d) => d.count)));
  const x = (i) => L + (i / (data.length - 1)) * (W - L - 6), y = (v) => T + (1 - v / max) * (H - T - B);
  const pts = data.map((d, i) => [x(i), y(d.count)]);
  const line = smooth(pts);
  const grid = [0, .25, .5, .75, 1].map((k) => `<line class="gridl" x1="${L}" x2="${W}" y1="${y(max * k)}" y2="${y(max * k)}"/>
    <text class="axis" x="${L - 8}" y="${y(max * k) + 3}" text-anchor="end">${nf.format(Math.round(max * k))}</text>`).join('');
  const xs = data.map((d, i) => ((i % 7 === 0 && data.length - 1 - i > 3) || i === data.length - 1) ? `<text class="axis" x="${x(i)}" y="${H - 6}" text-anchor="middle">${dayLabel(d.day)}</text>` : '').join('');
  box.innerHTML = `<svg viewBox="0 0 ${W} ${H}" preserveAspectRatio="none">${grid}${xs}
    <path class="fadein" d="${line} L${x(data.length - 1)},${y(0)} L${x(0)},${y(0)} Z" fill="url(#fillg)"/>
    <path class="line" d="${line}"/><line class="cross" y1="${T}" y2="${H - B}"/><circle class="dot" r="5"/>
    <rect x="${L}" y="0" width="${W - L}" height="${H}" fill="transparent"/></svg><div class="tip"></div>`;
  drawLine($('.line', box));
  hover(box, data, pts, unit);
}

function hover(box, data, pts, unit) {
  const svg = $('svg', box), tip = $('.tip', box), cross = $('.cross', box), dot = $('.dot', box);
  const show = (on) => [tip, cross, dot].forEach((e) => { if (e) e.style.opacity = on ? 1 : 0; });
  svg.addEventListener('pointermove', (e) => {
    const r = svg.getBoundingClientRect(), vb = svg.viewBox.baseVal;
    const px = (e.clientX - r.left) / r.width * vb.width;
    let i = 0;
    pts.forEach((p, k) => { if (Math.abs(p[0] - px) < Math.abs(pts[i][0] - px)) i = k; });
    const [cx, cy] = pts[i];
    if (cross) { cross.setAttribute('x1', cx); cross.setAttribute('x2', cx); }
    if (dot) { dot.setAttribute('cx', cx); dot.setAttribute('cy', cy); }
    tip.innerHTML = `<b>${nf.format(data[i].count)}</b>${unit} · ${dayLabel(data[i].day)}`;
    tip.style.left = `${cx / vb.width * r.width}px`;
    tip.style.top = `${cy / vb.height * r.height}px`;
    show(true);
  });
  svg.addEventListener('pointerleave', () => show(false));
}

function barChart(box, data, unit) {
  const W = box.clientWidth || 600, H = box.clientHeight || 230, L = 30, B = 24, T = 10;
  const max = niceMax(Math.max(...data.map((d) => d.count)));
  const bw = (W - L) / data.length, y = (v) => T + (1 - v / max) * (H - T - B);
  const grid = [0, .5, 1].map((k) => `<line class="gridl" x1="${L}" x2="${W}" y1="${y(max * k)}" y2="${y(max * k)}"/>
    <text class="axis" x="${L - 8}" y="${y(max * k) + 3}" text-anchor="end">${nf.format(Math.round(max * k))}</text>`).join('');
  const bars = data.map((d, i) => {
    const h = Math.max(d.count ? 3 : 0, (H - T - B) * d.count / max);
    return `<rect class="bar" style="--i:${i}" x="${L + i * bw + bw * .18}" y="${H - B - h}" width="${bw * .64}" height="${h}" rx="${Math.min(4, bw * .3)}" fill="url(#barg)"/>`;
  }).join('');
  const xs = data.map((d, i) => ((i % 7 === 0 && data.length - 1 - i > 3) || i === data.length - 1) ? `<text class="axis" x="${L + i * bw + bw / 2}" y="${H - 6}" text-anchor="middle">${dayLabel(d.day)}</text>` : '').join('');
  box.innerHTML = `<svg viewBox="0 0 ${W} ${H}" preserveAspectRatio="none">${grid}${bars}${xs}
    <rect x="${L}" y="0" width="${W - L}" height="${H}" fill="transparent"/></svg><div class="tip"></div>`;
  hover(box, data, data.map((d, i) => [L + i * bw + bw / 2, y(d.count)]), unit);
}

function sparkline(data, color = '#80a4fe') {
  const W = 200, H = 42, max = Math.max(1, ...data);
  const pts = data.map((v, i) => [i / (data.length - 1) * W, H - 4 - v / max * (H - 8)]);
  const d = smooth(pts);
  return `<svg class="spark" viewBox="0 0 ${W} ${H}" preserveAspectRatio="none"><path d="${d} L${W},${H} L0,${H} Z" fill="${color}" fill-opacity=".12" class="fadein"/>
    <path d="${d}" fill="none" stroke="${color}" stroke-width="2" stroke-linecap="round" class="spark-line"/></svg>`;
}

function split(parts, format = (v) => nf.format(v)) {
  const total = parts.reduce((a, [, v]) => a + v, 0);
  if (!total) return '<div class="split-legend" style="margin-top:22px">още няма</div>';
  return `<div class="split">${parts.filter(([, v]) => v).map(([, v, c], i) => `<span style="--w:${v / total * 100}%;--c:${c};--d:${i}"></span>`).join('')}</div>
    <div class="split-legend">${parts.map(([l, v, c]) => `<span style="--c:${c}"><i></i>${l} ${esc(format(v))}</span>`).join('')}</div>`;
}

function donut(box, plans, names) {
  const R = 60, C = 2 * Math.PI * R, total = Object.values(plans).reduce((a, b) => a + b, 0) || 1;
  let off = 0;
  const segs = Object.entries(plans).map(([p, n]) => {
    const len = n / total * C, gap = n && n < total ? 3 : 0;
    const s = `<circle class="seg" r="${R}" cx="75" cy="75" stroke="${PLANS[p]?.color}" stroke-dasharray="0 ${C}" data-len="${Math.max(0, len - gap)}"
      stroke-dashoffset="${-off}" style="transition:stroke-dasharray 1.3s var(--ease) ${off / C * .6}s"><title>${esc(names[p])}: ${n}</title></circle>`;
    off += len;
    return s;
  }).join('');
  box.innerHTML = `<div class="donut"><svg viewBox="0 0 150 150" width="150" height="150"><circle r="${R}" cx="75" cy="75" fill="none" stroke="rgba(255,255,255,.05)" stroke-width="16"/>${segs}</svg>
    <div class="mid"><b data-count="${total}">0</b><small>профила</small></div></div>
    <ul class="legend">${Object.entries(plans).map(([p, n]) => `<li style="--c:${PLANS[p]?.color}"><i></i><span>${PLANS[p]?.icon} ${esc(names[p])}</span><b>${nf.format(n)}</b>
      <div class="barline"><span data-w="${n / total * 100}"></span></div></li>`).join('')}</ul>`;
  requestAnimationFrame(() => requestAnimationFrame(() => {
    $$('.seg', box).forEach((s) => s.setAttribute('stroke-dasharray', `${s.dataset.len} ${C}`));
    $$('.barline span', box).forEach((s) => { s.style.width = `${s.dataset.w}%`; });
    countUp($('.mid b', box), total === 1 && !Object.values(plans).some(Boolean) ? 0 : total);
  }));
}

/* ---------- активност ---------- */
function feedItems(events, { withDays = false } = {}) {
  if (!events.length) return '<div class="empty"><b>Още няма събития</b>Тук ще се появят регистрации, планове и промени.</div>';
  let last = '';
  return `<ul class="feed">${events.map((e, k) => {
    const ev = EVENTS[e.type] || EVENTS.plan;
    let head = '';
    if (withDays) {
      const d = new Date(e.at * 1000).toDateString();
      if (d !== last) {
        last = d;
        const diff = Math.round((new Date().setHours(0, 0, 0, 0) - new Date(e.at * 1000).setHours(0, 0, 0, 0)) / 86400000);
        head = `<li class="dayhead" style="display:block;padding:14px 8px 6px;color:var(--ink-3);font:500 .7rem/1 var(--mono);letter-spacing:.12em;text-transform:uppercase">${diff === 0 ? 'Днес' : diff === 1 ? 'Вчера' : esc(fmtDate(e.at))}</li>`;
      }
    }
    const open = e.user_id && !e.gone;                    // изтритият профил вече не се отваря
    return `${head}<li class="${open ? 'who' : ''}" data-user="${open ? e.user_id : ''}" style="--c:${ev.c};animation:rise .5s var(--ease) both;animation-delay:${Math.min(k, 20) * 30}ms">
      <span class="ic">${icon(ev.icon)}</span>
      <div><b>${esc(e.text)}</b><span>${esc(e.email || '—')}${e.by ? ` · от ${esc(e.by)}` : ''}</span></div>
      <time datetime="${new Date(e.at * 1000).toISOString()}" title="${esc(new Date(e.at * 1000).toLocaleString('bg-BG'))}">${esc(rel(e.at))}</time></li>`;
  }).join('')}</ul>`;
}
document.addEventListener('click', (e) => {
  const li = e.target.closest('.feed li.who');
  if (li && li.dataset.user) openUser(Number(li.dataset.user));
});

/* ---------- раздели ---------- */
const VIEWS = {
  dash: { title: 'Табло', crumb: 'Преглед', render: renderDash },
  users: { title: 'Потребители', crumb: 'Профили', render: renderUsers },
  activity: { title: 'Активност', crumb: 'Събития', render: renderActivity },
  discord: { title: 'Discord', crumb: 'Съобщения от бота', render: (view) => renderDiscord(view, { $, $$, api, post, esc, toast, confirmBox, busy }) },
  settings: { title: 'Настройки', crumb: 'Профил', render: renderSettings },
};
let current = null, dashTimer = null;

function route() {
  const name = { '#/users': 'users', '#/activity': 'activity', '#/discord': 'discord', '#/settings': 'settings' }[location.hash] || 'dash';
  if (name === current) return;
  current = name;
  clearInterval(dashTimer);
  const v = VIEWS[name];
  $('#title').textContent = v.title;
  $('#crumb').textContent = `Dometria · ${v.crumb}`;
  document.title = `${v.title} — Dometria Admin`;
  $$('#nav a').forEach((a) => a.classList.toggle('on', a.dataset.view === name));
  movePill();
  const view = $('#view');
  view.className = 'view';
  void view.offsetWidth;
  view.className = 'view';
  v.render(view);
}
function movePill() {
  const a = $('#nav a.on'), pill = $('#pill');
  if (!a) return;
  pill.style.width = `${a.offsetWidth}px`;
  pill.style.height = `${a.offsetHeight}px`;
  pill.style.transform = `translate(${a.offsetLeft}px, ${a.offsetTop}px)`;
}
addEventListener('resize', movePill);
addEventListener('hashchange', route);

/* — табло — */
async function renderDash(view) {
  const sk = (h) => `<div class="sk" style="height:${h}px"></div>`;
  view.innerHTML = `<div class="grid kpis">${[0, 1, 2, 3].map(() => `<div class="card kpi">${sk(12)}<div style="height:16px"></div>${sk(34)}<div style="height:10px"></div>${sk(42)}</div>`).join('')}</div>
    <div class="grid charts"><div class="card">${sk(240)}</div><div class="card">${sk(240)}</div></div>`;
  let s;
  try { s = await api('/api/stats'); } catch (e) { view.innerHTML = `<div class="card empty"><b>Грешка</b>${esc(e.message)}</div>`; return; }
  if (current !== 'dash') return;
  const last14 = (arr) => arr.slice(-14).map((d) => d.count);
  const delta = s.users_week - s.users_prev_week;
  view.innerHTML = `
    <div class="grid kpis stagger">
      <div class="card kpi" style="--i:0;--glow:rgba(72,117,255,.4)"><span class="lbl">${icon('i-users')}Потребители</span>
        <div class="val" data-k="users">0</div>
        <div class="meta"><span class="delta ${delta > 0 ? 'up' : delta < 0 ? 'down' : 'flat'}">${delta > 0 ? '▲' : delta < 0 ? '▼' : '•'} ${nf.format(s.users_week)}</span>за 7 дни</div>
        ${sparkline(last14(s.signups))}</div>
      <div class="card kpi" style="--i:1;--glow:rgba(245,197,66,.3);--accent:var(--max)"><span class="lbl">${icon('i-star')}Платени</span>
        <div class="val" data-k="paid">0</div>
        <div class="meta">${nf.format(s.subscriptions)} абонамента · ${nf.format(s.gifted_paid)} подарени</div>
        ${split([['Pro', s.plans.pro || 0, 'var(--pro)'], ['Max', s.plans.max || 0, 'var(--max)']])}</div>
      <div class="card kpi" style="--i:2;--glow:rgba(86,197,139,.3);--accent:var(--ok)"><span class="lbl">${icon('i-euro')}Приходи / месец</span>
        <div class="val" data-k="mrr">0</div>
        <div class="meta">≈ ${money.format(s.mrr * 12)} годишно</div>
        ${split([['Pro', s.revenue?.pro || 0, 'var(--pro)'], ['Max', s.revenue?.max || 0, 'var(--max)']], (v) => money.format(v))}</div>
      <div class="card kpi" style="--i:3;--glow:rgba(88,101,242,.35);--accent:#8d96ff"><span class="lbl">${icon('i-bolt')}Генерирания</span>
        <div class="val" data-k="gens">0</div>
        <div class="meta">този месец · 🎁 ${nf.format(s.bonus_total)} подарени</div>
        ${sparkline(last14(s.generations), '#8d96ff')}</div>
    </div>
    <div class="grid charts stagger">
      <div class="card" style="--i:4"><h2>Регистрации<small>последните 30 дни</small></h2><div class="chart" id="ch-signups"></div></div>
      <div class="card" style="--i:5"><h2>Планове<small>${icon('i-discord')} ${nf.format(s.discord_linked)} в Discord</small></h2><div class="donut-wrap" id="ch-plans"></div></div>
    </div>
    <div class="grid duo stagger">
      <div class="card" style="--i:6"><h2>Генерирания<small>последните 30 дни</small></h2><div class="chart" id="ch-gens"></div></div>
      <div class="card" style="--i:7"><h2>Последна активност<small><a href="#/activity">всичко</a></small></h2><div id="feed">${feedItems(s.activity)}</div></div>
    </div>`;
  $$('.spark-line', view).forEach(drawLine);
  setKpis(s, null);
  areaChart($('#ch-signups'), s.signups, ' регистрации');
  barChart($('#ch-gens'), s.generations, ' генерирания');
  donut($('#ch-plans'), s.plans, s.plan_names);
  let prev = s;
  dashTimer = setInterval(async () => {                    // „на живо“ — числата се обновяват тихо
    if (document.hidden || current !== 'dash') return;
    try { const n = await api('/api/stats'); setKpis(n, prev); prev = n; $('#feed').innerHTML = feedItems(n.activity); } catch { /* следващия път */ }
  }, 60000);
}
function setKpis(s, prev) {
  const set = (k, v, was, format) => { const el = $(`[data-k="${k}"]`); if (el) countUp(el, v, { from: was ?? 0, format }); };
  set('users', s.users, prev?.users);
  set('paid', s.paid, prev?.paid);
  set('mrr', s.mrr, prev?.mrr, (v) => money.format(v));
  set('gens', s.generations_month, prev?.generations_month);
}

/* — потребители — */
const usersState = { q: '', plan: '', items: [], total: 0 };
async function renderUsers(view) {
  view.innerHTML = `
    <div class="toolbar">
      <label class="search">${icon('i-search')}<input id="q" type="search" placeholder="Търси по имейл или име…" value="${esc(usersState.q)}" autocomplete="off"></label>
      <div class="seg" id="plan-seg"><span class="thumb"></span>
        ${[['', 'Всички'], ['free', 'Free'], ['pro', 'Pro'], ['max', 'Max']].map(([v, l]) => `<button type="button" data-v="${v}" class="${usersState.plan === v ? 'on' : ''}">${l}</button>`).join('')}</div>
    </div>
    <div class="card" style="padding:10px 6px"><table class="table"><thead><tr><th>Човек</th><th>План</th><th>Генерирания</th><th>Discord</th><th>Профил от</th></tr></thead>
      <tbody id="rows"></tbody></table><div id="users-empty"></div></div>
    <div class="more"><button class="btn" id="more" hidden>Зареди още</button></div>`;
  segment($('#plan-seg'), (v) => { usersState.plan = v; loadUsers(true); });
  let t;
  $('#q').addEventListener('input', (e) => { clearTimeout(t); t = setTimeout(() => { usersState.q = e.target.value.trim(); loadUsers(true); }, 260); });
  $('#more').addEventListener('click', () => loadUsers(false));
  $('#rows').addEventListener('click', (e) => { const tr = e.target.closest('tr[data-id]'); if (tr) openUser(Number(tr.dataset.id)); });
  loadUsers(true);
}
function segment(seg, onPick) {
  const thumb = $('.thumb', seg);
  const place = () => { const on = $('button.on', seg) || $('button', seg); thumb.style.width = `${on.offsetWidth}px`; thumb.style.transform = `translateX(${on.offsetLeft - 4}px)`; };
  seg.addEventListener('click', (e) => {
    const b = e.target.closest('button');
    if (!b) return;
    $$('button', seg).forEach((x) => x.classList.toggle('on', x === b));
    place();
    onPick(b.dataset.v);
  });
  requestAnimationFrame(place);
  addEventListener('resize', place);
}
function userRow(u, i) {
  const p = Math.min(100, u.limit ? u.used / u.limit * 100 : 0);
  return `<tr data-id="${u.id}" style="--i:${i}">
    <td class="c-person"><div class="person">${pfp(u)}<div><b>${esc(u.name)}</b><span>${esc(u.email)}</span></div></div></td>
    <td>${planChip(u.plan)}${u.until ? `<div class="mono" style="margin-top:4px;color:var(--ink-3);font-size:.7rem">до ${esc(fmtShort(u.until))}</div>` : ''}</td>
    <td><div class="usage"><small>${nf.format(u.used)} / ${nf.format(u.limit)}${u.bonus ? ` · 🎁${nf.format(u.bonus)}` : ''}</small>
      <div class="meter ${u.used >= u.limit ? 'full' : ''}"><span style="--p:${p}%"></span></div></div></td>
    <td class="c-dc">${!u.discord ? '<span style="color:var(--ink-4)">—</span>'
      : hasDc(u.discord_user) ? `<span class="dc-user" title="${esc(u.discord_user.name)} · ${esc(u.discord)}"><img src="${esc(u.discord_user.avatar)}" alt="" loading="lazy" referrerpolicy="no-referrer">@${esc(u.discord_user.username)}</span>`
      : `<span class="dc-dot" title="Discord ${esc(u.discord)} — не е в сървъра">${icon('i-discord')}</span>`}</td>
    <td class="c-created mono" style="color:var(--ink-3);font-size:.78rem">${esc(fmtDate(u.created_at))}</td></tr>`;
}
async function loadUsers(reset) {
  const rows = $('#rows');
  if (!rows) return;
  if (reset) {
    usersState.items = [];
    rows.innerHTML = Array.from({ length: 6 }, () => `<tr><td colspan="5"><div class="sk" style="height:38px"></div></td></tr>`).join('');
  }
  const btn = $('#more');
  busy(btn, true);
  try {
    const qs = new URLSearchParams({ q: usersState.q, plan: usersState.plan, offset: usersState.items.length });
    const d = await api(`/api/users?${qs}`);
    if (!$('#rows')) return;
    const start = usersState.items.length;
    usersState.items.push(...d.users);
    usersState.total = d.total;
    const html = d.users.map((u, i) => userRow(u, i)).join('');
    if (reset) rows.innerHTML = html; else rows.insertAdjacentHTML('beforeend', html);
    $('#users-empty').innerHTML = usersState.items.length ? '' : `<div class="empty"><b>Няма намерени</b>Опитай с друго търсене или филтър.</div>`;
    btn.hidden = usersState.items.length >= d.total;
    if (start === 0) $('#crumb').textContent = `Dometria · ${nf.format(d.total)} профила`;
  } catch (e) { toast(e.message, 'bad'); }
  busy(btn, false);
}

/* — страничният панел на човек — */
let drawerUser = null;
function openDrawer() {
  const d = $('#drawer'), s = $('#scrim');
  s.hidden = false;
  d.inert = false;
  requestAnimationFrame(() => { s.classList.add('on'); d.classList.add('on'); });
}
function closeDrawer() {
  const d = $('#drawer'), s = $('#scrim');
  d.classList.remove('on'); s.classList.remove('on');
  d.inert = true;
  setTimeout(() => { if (!d.classList.contains('on')) s.hidden = true; }, 400);
  drawerUser = null;
}
$('#scrim').addEventListener('click', closeDrawer);
addEventListener('keydown', (e) => { if (e.key === 'Escape' && $('#drawer').classList.contains('on') && !$('.modal')) closeDrawer(); });

async function openUser(id) {
  drawerUser = id;
  $('#drawer').innerHTML = `<header><div class="sk" style="width:64px;height:64px;border-radius:20px"></div><div style="flex:1"><div class="sk" style="height:18px;width:60%"></div><div style="height:8px"></div><div class="sk" style="height:12px;width:80%"></div></div></header>
    <div class="body">${'<div class="sk" style="height:90px;margin-bottom:14px"></div>'.repeat(4)}</div>`;
  openDrawer();
  try {
    const u = await api(`/api/users/${id}`);
    if (drawerUser === id) renderUser(u);
  } catch (e) { toast(e.message, 'bad'); closeDrawer(); }
}

function renderUser(u, fresh = true) {
  const left = Math.max(0, u.limit - u.used), C = 2 * Math.PI * 34;
  const sub = u.subscription;
  const subActive = sub && ['active', 'trialing', 'past_due'].includes(sub.status);
  const history = [
    ...u.events.map((e) => ({ at: e.at, text: e.text, sub: e.by ? `от ${e.by}` : '', c: (EVENTS[e.type] || EVENTS.plan).c })),
    ...u.history.map((h) => ({ at: h.at, text: h.kind === 'admin' ? 'Отнето генериране' : h.kind === 'bonus' ? 'Генериране (подарено)' : 'Генериране',
      sub: h.kind === 'admin' ? 'администратор' : `#${h.job}`, c: h.kind === 'bonus' ? 'var(--warn)' : h.kind === 'admin' ? 'var(--bad)' : 'var(--brand-2)' })),
  ].sort((a, b) => b.at - a.at).slice(0, 25);
  const d = $('#drawer');
  d.innerHTML = `
    <header>${pfp(u, 'big')}<div style="min-width:0"><h3 id="dr-name">${esc(u.name)}</h3><p>${esc(u.email)}</p>
      <div style="margin-top:8px">${planChip(u.plan)} ${u.discord ? `<span class="chip dc">${icon('i-discord')} Discord</span>` : ''}</div></div>
      <button class="x" type="button" aria-label="Затвори" id="dr-x"><svg viewBox="0 0 24 24"><use href="#i-x"/></svg></button></header>
    <div class="body">
      <section style="--i:0"><div class="ring"><svg viewBox="0 0 84 84"><circle class="bg" cx="42" cy="42" r="34"/>
        <circle class="fg" cx="42" cy="42" r="34" stroke-dasharray="${C}" stroke-dashoffset="${C}" data-off="${C * (1 - Math.min(1, u.used / (u.limit || 1)))}"/></svg>
        <div><b>${nf.format(left)}</b> <span style="color:var(--ink-3)">остават</span><p>${nf.format(u.used)} от ${nf.format(u.limit)} този месец${u.bonus ? ` · 🎁 ${nf.format(u.bonus)} подарени` : ''}<br>Нулира се на 1-во число</p></div></div></section>
      <section style="--i:1"><div class="facts">
        <div class="fact"><small>План</small><b>${PLANS[u.plan]?.icon} ${esc(PLANS[u.plan]?.site)}</b><div class="mono" style="color:var(--ink-3);font-size:.72rem">${u.plan === 'free' ? '—' : u.until ? `до ${esc(fmtDate(u.until))}` : 'без край'}</div></div>
        <div class="fact"><small>Профил от</small><b>${esc(fmtDate(u.created_at))}</b></div>
        <div class="fact"><small>Вход с</small><b>${esc(u.providers.join(', ') || '—')}</b></div>
        <div class="fact"><small>Абонамент</small><b>${sub ? `${esc(PLANS[sub.plan]?.site || sub.plan || '')} · ${esc(sub.status)}` : 'няма'}</b>${sub?.period_end ? `<div class="mono" style="color:var(--ink-3);font-size:.72rem">до ${esc(sub.period_end.slice(0, 10))}</div>` : ''}</div>
        <div class="fact"><small>Discord</small><b>${hasDc(u.discord_user) ? `@${esc(u.discord_user.username)}` : u.discord ? 'вързан' : '—'}</b></div>
        <div class="fact"><small>Активни сесии</small><b>${nf.format(u.sessions)}</b></div></div></section>
      <section style="--i:2"><h4>Смени плана</h4>
        <div class="picker" id="pk">${Object.entries(PLANS).map(([k, p]) => `<button type="button" data-p="${k}" style="--c:${p.color}" class="${u.plan === k ? 'on' : ''}"><span>${p.icon}</span>${p.name}</button>`).join('')}</div>
        <div class="chips" id="dur">${[[7 * 86400, '7 дни'], [30 * 86400, '1 месец'], [90 * 86400, '3 месеца'], [365 * 86400, '1 година'], [0, 'Без край']]
          .map(([s, l]) => `<button type="button" data-s="${s}" class="${s === 0 ? 'on' : ''}">${l}</button>`).join('')}</div>
        <button class="btn primary" type="button" id="save-plan" style="width:100%">Запази плана</button>
        ${subActive ? `<p class="note">⚠️ Има активен абонамент в Creem (${esc(sub.status)}). При следващото плащане Creem ще върне плана на абонамента.</p>` : ''}</section>
      <section style="--i:3"><h4>Генерирания</h4>
        <div class="stepper"><button type="button" data-step="-1" aria-label="По-малко">−</button><input id="gn" type="number" min="1" max="1000" value="10" inputmode="numeric" aria-label="Брой"><button type="button" data-step="1" aria-label="Повече">+</button>
          <div class="chips" style="margin:0 0 0 4px">${[5, 10, 30, 100].map((n) => `<button type="button" data-n="${n}">${n}</button>`).join('')}</div></div>
        <div class="row-btns"><button class="btn ok" type="button" id="give">${icon('i-gift')}<span>Дай</span></button><button class="btn danger" type="button" id="take"><span>➖ Махни</span></button></div></section>
      <section style="--i:4"><h4>Discord</h4>
        ${u.discord ? discordCard(u) : '<p style="margin:0;color:var(--ink-3)">Не е вързан — човекът натиска „Verify“ в Discord.</p>'}</section>
      <section style="--i:5"><h4>История</h4>${history.length ? `<ul class="timeline">${history.map((h) => `<li style="--c:${h.c}"><b>${esc(h.text)}</b><span>${esc(rel(h.at))}${h.sub ? ` · ${esc(h.sub)}` : ''}</span></li>`).join('')}</ul>`
        : '<p style="margin:0;color:var(--ink-3)">Още няма история.</p>'}</section>
      <section class="danger-zone" style="--i:6"><h4>${icon('i-trash')}Изтриване на профила</h4>
        <p>Завинаги: профилът, плановете с 3D огледите, сесиите, историята, снимката и връзката с Discord.</p>
        ${u.paid_active ? `<p class="note">Има течащ платен абонамент (${esc(sub?.status || '')}). Първо го прекрати в Creem — иначе ще продължи да се таксува.</p>` : ''}
        <button class="btn danger" type="button" id="del-user" ${u.paid_active ? 'disabled' : ''}>${icon('i-trash')}<span>Изтрий профила</span></button></section>
    </div>`;
  if (!fresh) $$('section', d).forEach((s) => { s.style.animation = 'none'; });
  requestAnimationFrame(() => requestAnimationFrame(() => { const fg = $('.ring .fg', d); fg.setAttribute('stroke-dashoffset', fg.dataset.off); }));
  $('#dr-x').addEventListener('click', closeDrawer);
  $('#dr-x').focus({ preventScroll: true });

  let plan = u.plan, secs = 0;
  const durBox = $('#dur');
  const syncDur = () => { durBox.style.display = plan === 'free' ? 'none' : ''; };
  syncDur();
  $('#pk').addEventListener('click', (e) => { const b = e.target.closest('button'); if (!b) return; plan = b.dataset.p; $$('#pk button').forEach((x) => x.classList.toggle('on', x === b)); syncDur(); });
  durBox.addEventListener('click', (e) => { const b = e.target.closest('button'); if (!b) return; secs = Number(b.dataset.s); $$('button', durBox).forEach((x) => x.classList.toggle('on', x === b)); });
  $('#save-plan').addEventListener('click', async (e) => {
    const btn = e.currentTarget;
    busy(btn, true);
    try {
      const n = await post(`/api/users/${u.id}/plan`, { plan, seconds: plan === 'free' ? 0 : secs });
      toast(`${PLANS[n.plan].icon} ${n.email} — ${PLANS[n.plan].site}${n.until ? ` до ${fmtDate(n.until)}` : ''}`);
      renderUser(n, false); refreshUsers();
    } catch (er) { toast(er.message, 'bad'); busy(btn, false); }
  });

  const gn = $('#gn');
  d.querySelector('.stepper').addEventListener('click', (e) => {
    const b = e.target.closest('button');
    if (!b) return;
    if (b.dataset.n) gn.value = b.dataset.n;
    else gn.value = Math.max(1, Math.min(1000, (Number(gn.value) || 0) + Number(b.dataset.step)));
  });
  const gens = async (btn, sign) => {
    const n = Math.max(1, Math.min(1000, Number(gn.value) || 0));
    if (sign < 0 && !(await confirmBox({ title: `Махни ${n} генерирания?`, text: `От ${u.email}. Първо се махат подарените, после от оставащите за месеца.`, ok: 'Махни', danger: true }))) return;
    busy(btn, true);
    try {
      const r = await post(`/api/users/${u.id}/generations`, { change: sign * n });
      toast(r.change > 0 ? `🎁 +${r.change} генерирания за ${r.email}` : `➖ ${-r.change} генерирания махнати от ${r.email}`, r.change ? 'ok' : 'bad');
      renderUser(r, false); refreshUsers();
    } catch (er) { toast(er.message, 'bad'); busy(btn, false); }
  };
  $('#give').addEventListener('click', (e) => gens(e.currentTarget, 1));
  $('#take').addEventListener('click', (e) => gens(e.currentTarget, -1));
  $('#unlink')?.addEventListener('click', async (e) => {
    const btn = e.currentTarget;
    if (!(await confirmBox({ title: 'Развържи Discord?', text: `${u.email} ще загуби ролите в Discord до 5 минути и ще трябва да се верифицира пак.`, ok: 'Развържи', danger: true }))) return;
    busy(btn, true);
    try { const r = await post(`/api/users/${u.id}/unlink`); toast(`Discord е развързан от ${r.email}`); renderUser(r, false); refreshUsers(); }
    catch (er) { toast(er.message, 'bad'); busy(btn, false); }
  });
  $('#del-user').addEventListener('click', async () => {
    const r = await deleteBox(u);
    if (!r) return;
    closeDrawer();
    toast(`Профилът ${r.email} е изтрит${r.plans ? ` · ${r.plans} ${r.plans === 1 ? 'план' : 'плана'}` : ''}`);
    refreshUsers();
    if (current === 'dash') { current = null; route(); }
  });
}

/* Изтриването: прозорец, в който се пише имейлът — бутонът светва, щом съвпадне.
   Заявката е оттук, за да остане прозорецът при грешка (план се генерира, абонамент). */
function deleteBox(u) {
  return new Promise((resolve) => {
    const m = document.createElement('div');
    m.className = 'modal';
    m.innerHTML = `<div class="box del" role="alertdialog" aria-modal="true" aria-labelledby="del-t" aria-describedby="del-d">
      <span class="del-ic">${icon('i-trash')}</span>
      <h3 id="del-t">Изтрий профила?</h3>
      <p id="del-d">${pfp(u)}<span><b>${esc(u.name)}</b>${esc(u.email)}</span></p>
      <ul class="del-list"><li>плановете и 3D огледите им</li><li>сесиите — излиза навсякъде</li><li>историята и снимката</li>${u.discord ? '<li>връзката с Discord — ролите падат до 5 мин</li>' : ''}</ul>
      <label class="field"><input id="del-in" type="text" placeholder=" " autocomplete="off" autocapitalize="off" spellcheck="false"><span>Напиши имейла, за да потвърдиш</span></label>
      <p class="del-err" role="alert" hidden></p>
      <div class="row-btns"><button class="btn" type="button" data-a="no">Откажи</button>
        <button class="btn danger" type="button" data-a="yes" disabled>${icon('i-trash')}<span>Изтрий завинаги</span></button></div></div>`;
    const box = $('.box', m), input = $('#del-in', m), yes = $('[data-a="yes"]', m), err = $('.del-err', m);
    const match = () => input.value.trim().toLowerCase() === u.email.toLowerCase();
    let working = false;
    const done = (v) => { removeEventListener('keydown', onKey, true); m.classList.add('out'); setTimeout(() => m.remove(), 200); resolve(v); };
    const go = async () => {
      if (!match() || working) return;
      working = true;
      busy(yes, true);
      err.hidden = true;
      try { done(await post(`/api/users/${u.id}/delete`, { confirm: input.value.trim() })); }
      catch (er) {
        working = false;
        busy(yes, false);
        err.textContent = er.message;
        err.hidden = false;
        box.classList.remove('shake'); void box.offsetWidth; box.classList.add('shake');
      }
    };
    function onKey(e) {
      if (e.key === 'Escape' && !working) { e.stopPropagation(); done(null); }
      if (e.key === 'Enter' && document.activeElement === input) { e.preventDefault(); go(); }
    }
    input.addEventListener('input', () => { yes.disabled = !match(); box.classList.toggle('ready', match()); });
    m.addEventListener('click', (e) => {
      if (working) return;
      if (e.target === m) return done(null);
      const a = e.target.closest('[data-a]')?.dataset.a;
      if (a === 'no') done(null);
      if (a === 'yes') go();
    });
    addEventListener('keydown', onKey, true);
    document.body.append(m);
    input.focus();
  });
}
function discordCard(u) {
  const du = u.discord_user || {}, ok = hasDc(du), id = u.discord.discord_id;
  return `<div class="dcard">${ok ? `<img class="dcard-ava" src="${esc(du.avatar)}" alt="" referrerpolicy="no-referrer">` : `<span class="dcard-ava none">${icon('i-discord')}</span>`}
      <div class="dcard-main"><b>${esc(ok ? du.name : 'Не е в сървъра')}</b><span>${ok ? `@${esc(du.username)}` : 'напуснал е или ботът не отговаря'}</span>
        <button class="idcopy" type="button" data-copy="${esc(id)}" title="Копирай ID">ID ${esc(id)} <i>⧉</i></button></div></div>
    <div class="facts" style="margin-top:10px">
      <div class="fact"><small>Роля в сървъра</small><b>${du.current ? `${PLANS[du.current]?.icon} ${esc(PLANS[du.current]?.name)}` : 'няма'}</b></div>
      <div class="fact"><small>В сървъра от</small><b>${du.joined_at ? esc(fmtDate(du.joined_at)) : '—'}</b></div>
      <div class="fact"><small>Вързан</small><b>${esc(rel(u.discord.at))}</b></div>
      <div class="fact"><small>Discord профил от</small><b>${du.created_at ? esc(fmtDate(du.created_at)) : '—'}</b></div></div>
    <div class="row-btns" style="margin-top:10px"><a class="btn small" href="https://discord.com/users/${esc(id)}" target="_blank" rel="noopener noreferrer">${icon('i-discord')}<span>Отвори в Discord</span></a>
      <button class="btn danger small" type="button" id="unlink">Развържи</button></div>`;
}
document.addEventListener('click', async (e) => {
  const b = e.target.closest('[data-copy]');
  if (!b) return;
  try { await navigator.clipboard.writeText(b.dataset.copy); toast('ID е копирано'); } catch { toast(b.dataset.copy); }
});

function refreshUsers() { if (current === 'users') loadUsers(true); }

/* — активност — */
async function renderActivity(view) {
  view.innerHTML = `<div class="toolbar"><div class="seg" id="act-seg"><span class="thumb"></span>
      ${[['', 'Всичко'], ...Object.entries(EVENTS).filter(([k]) => k !== 'unlink').map(([k, v]) => [k, v.label])].map(([v, l], i) => `<button type="button" data-v="${v}" class="${i === 0 ? 'on' : ''}">${l}</button>`).join('')}</div></div>
    <div class="card" id="act"><div class="sk" style="height:300px"></div></div>`;
  const load = async (kind) => {
    $('#act').innerHTML = '<div class="sk" style="height:300px"></div>';
    try { const d = await api(`/api/activity?kind=${encodeURIComponent(kind)}`); if ($('#act')) $('#act').innerHTML = feedItems(d.events, { withDays: true }); }
    catch (e) { toast(e.message, 'bad'); }
  };
  segment($('#act-seg'), load);
  load('');
}

/* — настройки — */
async function renderSettings(view) {
  view.innerHTML = `<div class="grid settings stagger">
    <div class="card" style="--i:0"><h2>Смяна на парола</h2>
      <form id="pw" autocomplete="on">
        <input type="email" name="username" autocomplete="username" value="${esc(me?.email || '')}" hidden>
        <label class="field"><input id="old" type="password" autocomplete="current-password" placeholder=" " required><span>Сегашна парола</span></label>
        <label class="field"><input id="new1" type="password" autocomplete="new-password" placeholder=" " minlength="12" required><span>Нова парола (поне 12 знака)</span></label>
        <label class="field"><input id="new2" type="password" autocomplete="new-password" placeholder=" " required><span>Нова парола отново</span></label>
        <button class="btn primary" type="submit" id="pw-go"><span>Смени паролата</span></button></form></div>
    <div class="card" style="--i:1"><h2>Сесия</h2>
      <p style="margin:0 0 14px;color:var(--ink-2)">Влязъл си като <b>${esc(me?.email || '')}</b>. Сесията изтича ${me ? esc(new Date(me.expires_at * 1000).toLocaleString('bg-BG', { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' })) : ''}.</p>
      <button class="btn danger" type="button" id="all-out">${icon('i-out')}<span>Изход от всички устройства</span></button></div>
    <div class="card" style="--i:2"><h2>Tripo — 3D модели от снимки</h2>
      <p style="margin:0 0 10px"><span class="chip dim" id="tripo-state">проверявам…</span></p>
      <p style="margin:0 0 10px;color:var(--ink-2)" id="tripo-model"></p>
      <p style="margin:0 0 14px;color:var(--ink-2);font-size:.86rem">Когато в Dometria Studio натиснеш „Генерирай с Tripo“,
        избраните снимки на продукта се изпращат към Tripo (tripo3d.ai) за обработка и се харчат кредити от сметката
        в Tripo. Ключът се чете само от <code>TRIPO_API_KEY</code> на сървъра и не се показва никъде.</p>
      <button class="btn" type="button" id="tripo-check" hidden><span>Провери ключа (баланс)</span></button>
      <p style="margin:10px 0 0;color:var(--ink-2)" id="tripo-balance" role="status"></p></div>
    <div class="card" style="--i:3"><h2>Dometria</h2><p style="margin:0;color:var(--ink-2)">Сайтът: <a href="https://dometria.app" target="_blank" rel="noopener">dometria.app</a> · таблото: <a href="https://app.dometria.app" target="_blank" rel="noopener">app.dometria.app</a></p></div>
  </div>`;
  $('#pw').addEventListener('submit', async (e) => {
    e.preventDefault();
    const n1 = $('#new1').value, n2 = $('#new2').value;
    if (n1.length < 12) return toast('Новата парола трябва да е поне 12 знака.', 'bad');
    if (n1 !== n2) return toast('Двете нови пароли не съвпадат.', 'bad');
    const btn = $('#pw-go');
    busy(btn, true);
    try { await post('/api/password', { old: $('#old').value, new: n1 }); toast('Паролата е сменена.'); e.target.reset(); }
    catch (er) { toast(er.message, 'bad'); }
    busy(btn, false);
  });
  api('/api/integrations').then(({ tripo }) => {
    const state = $('#tripo-state');
    state.className = `chip ${tripo.configured ? 'ok' : 'bad'}`;
    state.textContent = tripo.configured ? 'Tripo е настроен' : 'Липсва API ключ';
    $('#tripo-model').textContent = tripo.configured
      ? `Модел: ${tripo.model} · ${tripo.endpoint}`
      : 'Сложи TRIPO_API_KEY (и по желание TRIPO_MODEL) в .env на сървъра и рестартирай сайта.';
    $('#tripo-check').hidden = !tripo.configured;
  }).catch(() => { $('#tripo-state').textContent = 'не се провери'; });
  $('#tripo-check').addEventListener('click', async (e) => {
    const btn = e.currentTarget;
    busy(btn, true);
    try {
      const b = await post('/api/tripo-balance');
      $('#tripo-balance').textContent = `Ключът работи · налични ${b.balance ?? '—'} кредита, замразени ${b.frozen ?? '—'}.`;
    } catch (er) { $('#tripo-balance').textContent = er.message; }
    busy(btn, false);
  });
  $('#all-out').addEventListener('click', async () => {
    if (!(await confirmBox({ title: 'Изход от всички устройства?', text: 'Всички сесии, включително тази, ще бъдат прекратени.', ok: 'Изход навсякъде', danger: true }))) return;
    await post('/api/logout-all').catch(() => {});
    location.replace('/login');
  });
}

/* ---------- старт ---------- */
let me = null;
function clock() {
  $('#clock').textContent = new Date().toLocaleString('bg-BG', { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' });
}
$('#logout').addEventListener('click', async () => { await post('/api/logout').catch(() => {}); location.replace('/login'); });
(async () => {
  clock(); setInterval(clock, 30000);
  try {
    me = await api('/api/me');
    const [local, domain] = me.email.split('@');            // на два реда — иначе не се събира в картата
    $('#me-email').innerHTML = `${esc(local)}<span>@${esc(domain || '')}</span>`;
    $('#me-email').title = me.email;
    $('#me-ava').textContent = initials(me.email);
    $('#me-ava').style.setProperty('--h', hue(me.email));
  } catch { return; }
  route();
})();

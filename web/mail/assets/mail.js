/* Dometria Mail — пощата support@ (core/mail_web.py, core/webmail.py).

   Папки отляво, списък в средата, писмото отдясно (на телефон — едно след
   друго). Писмото се показва в iframe без скриптове, на бял „лист“. Новото
   писмо е плаващ прозорец: форматиране, файлове с влачене, подсказки за
   адреси, черновата се пази сама, „Отмени“ 5 секунди след „Изпрати“.
   Адресът е #/ПАПКА или #/ПАПКА/НОМЕР — „назад“ в браузъра работи. */

const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => [...r.querySelectorAll(s)];
const esc = v => String(v ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
const sleep = ms => new Promise(r => setTimeout(r, ms));
const phone = matchMedia('(max-width: 760px)');
const UNDO_MS = 5000;

/* --- иконки ------------------------------------------------------------------------ */
const ICONS = {
  inbox: '<path d="M3 13h5l1.5 3h5L16 13h5"/><path d="M5.5 5h13L21 13v5a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-5z"/>',
  star: '<path d="m12 3 2.8 5.7 6.2.9-4.5 4.4 1.1 6.2L12 17.3l-5.6 2.9 1.1-6.2L3 9.6l6.2-.9z"/>',
  send: '<path d="M21 3 10 14"/><path d="m21 3-7 18-4-7-7-4z"/>',
  draft: '<path d="M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8z"/><path d="M14 3v5h5"/><path d="m9 17 .8-2.6 4.7-4.7 1.8 1.8-4.7 4.7z"/>',
  archive: '<rect x="3" y="4" width="18" height="5" rx="1.5"/><path d="M5 9v9a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V9"/><path d="M10 13h4"/>',
  spam: '<path d="M8 3h8l5 5v8l-5 5H8l-5-5V8z"/><path d="M12 8v5"/><path d="M12 16.5v.01"/>',
  trash: '<path d="M4 7h16"/><path d="M9 7V4h6v3"/><path d="m6 7 1 13h10l1-13"/><path d="M10 11v6M14 11v6"/>',
  pen: '<path d="M12 20h9"/><path d="M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4z"/>',
  search: '<circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5"/>',
  x: '<path d="M18 6 6 18M6 6l12 12"/>',
  menu: '<path d="M4 7h16M4 12h16M4 17h16"/>',
  refresh: '<path d="M20 11a8 8 0 1 0-2.3 5.7"/><path d="M20 4v7h-7"/>',
  left: '<path d="m15 18-6-6 6-6"/>', right: '<path d="m9 18 6-6-6-6"/>',
  back: '<path d="M19 12H5"/><path d="m11 18-6-6 6-6"/>',
  reply: '<path d="M9 14 4 9l5-5"/><path d="M4 9h10a6 6 0 0 1 6 6v4"/>',
  replyAll: '<path d="M7 14 2 9l5-5"/><path d="M12 14 7 9l5-5"/><path d="M7 9h8a6 6 0 0 1 6 6v4"/>',
  forward: '<path d="m15 14 5-5-5-5"/><path d="M20 9H10a6 6 0 0 0-6 6v4"/>',
  clip: '<path d="m21 11-8.6 8.6a5 5 0 0 1-7.1-7.1l8.6-8.6a3.4 3.4 0 0 1 4.8 4.8l-8.6 8.5a1.7 1.7 0 0 1-2.4-2.4L16 7"/>',
  download: '<path d="M12 4v11"/><path d="m7 10 5 5 5-5"/><path d="M5 20h14"/>',
  read: '<path d="M3 10 12 4l9 6v9a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1z"/><path d="m3 10 9 6 9-6"/>',
  unread: '<rect x="3" y="5" width="18" height="14" rx="2"/><path d="m3 7 9 6 9-6"/>',
  settings: '<path d="M4 6h9M17 6h3M4 12h3M11 12h9M4 18h11M19 18h1"/><circle cx="15" cy="6" r="2"/><circle cx="9" cy="12" r="2"/><circle cx="17" cy="18" r="2"/>',
  logout: '<path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4"/><path d="m16 17 5-5-5-5"/><path d="M21 12H9"/>',
  keyboard: '<rect x="2" y="6" width="20" height="12" rx="2"/><path d="M6 10h.01M10 10h.01M14 10h.01M18 10h.01M7 14h10"/>',
  bold: '<path d="M7 5h6a3.5 3.5 0 0 1 0 7H7z"/><path d="M7 12h7a3.5 3.5 0 0 1 0 7H7z"/>',
  italic: '<path d="M10 5h8M6 19h8M15 5 9 19"/>',
  underline: '<path d="M7 4v7a5 5 0 0 0 10 0V4"/><path d="M5 20h14"/>',
  strike: '<path d="M5 12h14"/><path d="M16 6.5A4 4 0 0 0 12 5c-2.5 0-4 1.3-4 3 0 1.5 1 2.4 3 3"/><path d="M8 17.5a4.5 4.5 0 0 0 4 1.5c2.5 0 4-1.3 4-3.2 0-.6-.1-1.1-.4-1.6"/>',
  ul: '<path d="M9 6h11M9 12h11M9 18h11"/><path d="M4.5 6h.01M4.5 12h.01M4.5 18h.01"/>',
  ol: '<path d="M10 6h10M10 12h10M10 18h10"/><path d="M4 5l1.5-1v5"/><path d="M3.5 14.5a1.5 1.5 0 1 1 2.5 1.2L3.5 19H6"/>',
  quote: '<path d="M7 17c-2.2 0-3.5-1.6-3.5-4 0-3 2-5.7 5-7"/><path d="M16 17c-2.2 0-3.5-1.6-3.5-4 0-3 2-5.7 5-7"/>',
  link: '<path d="M10 14a4.5 4.5 0 0 0 6.4 0l3-3a4.5 4.5 0 0 0-6.4-6.4l-1 1"/><path d="M14 10a4.5 4.5 0 0 0-6.4 0l-3 3a4.5 4.5 0 0 0 6.4 6.4l1-1"/>',
  eraser: '<path d="m7 21-4-4 10-10 7 7-6 7z"/><path d="M14 21h7"/><path d="m9 11 6 6"/>',
  minus: '<path d="M5 12h14"/>',
  expand: '<path d="M15 3h6v6M9 21H3v-6M21 3l-7 7M3 21l7-7"/>',
  shrink: '<path d="M4 14h6v6M20 10h-6V4M14 10l7-7M3 21l7-7"/>',
  check: '<path d="m5 12 5 5 9-10"/>',
  shield: '<path d="M12 3 4 6v6c0 5 3.5 8 8 9 4.5-1 8-4 8-9V6z"/><path d="M12 9v4M12 16v.01"/>',
  undo: '<path d="M9 14 4 9l5-5"/><path d="M4 9h11a5 5 0 0 1 0 10h-3"/>',
  restore: '<path d="M3 12a9 9 0 1 0 3-6.7"/><path d="M3 4v5h5"/>',
  inboxIn: '<path d="M3 13h5l1.5 3h5L16 13h5"/><path d="M5.5 5H8M16 5h2.5L21 13v5a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-5z"/><path d="M12 3v8M9 8l3 3 3-3"/>',
  bell: '<path d="M6 8a6 6 0 1 1 12 0c0 7 3 9 3 9H3s3-2 3-9"/><path d="M10.3 21a1.9 1.9 0 0 0 3.4 0"/>',
  palette: '<path d="M12 3a9 9 0 1 0 0 18c1.3 0 1.9-.8 1.9-1.8 0-.9-.7-1.4-.7-2.3 0-1 .8-1.6 1.8-1.6H17a4 4 0 0 0 4-4C21 6.8 17 3 12 3z"/><circle cx="7.5" cy="11.5" r="1.1"/><circle cx="10" cy="7.5" r="1.1"/><circle cx="14.5" cy="7.5" r="1.1"/>',
  chevUp: '<path d="m6 15 6-6 6 6"/>',
};
const icon = (name, cls = 'i') => `<svg class="${cls}" viewBox="0 0 24 24" aria-hidden="true">${ICONS[name] || ''}</svg>`;
const CHECK = '<i></i><svg viewBox="0 0 24 24" aria-hidden="true"><path d="m5 12 5 5 9-10"/></svg>';
const FOLDER_ICON = {inbox: 'inbox', starred: 'star', sent: 'send', drafts: 'draft', archive: 'archive', junk: 'spam', trash: 'trash'};

/* --- малки помощници ---------------------------------------------------------------- */
const hue = s => { let h = 0; for(const c of String(s)) h = (h * 31 + c.charCodeAt(0)) % 360; return h; };
const nameOf = p => p?.name || (p?.address || '').split('@')[0] || '—';
const initial = p => (nameOf(p).trim()[0] || '?').toUpperCase();
const avatar = (p, cls = 'av') => `<span class="${cls}" style="--h:${hue(p?.address || p?.name)}" aria-hidden="true">${esc(initial(p))}</span>`;
const folderOf = id => String(id).split('/')[0];
const bytes = n => n < 1024 ? `${n} B` : n < 1048576 ? `${Math.round(n / 1024)} KB` : `${(n / 1048576).toFixed(1).replace('.', ',')} MB`;
const sameDay = (a, b) => a.toDateString() === b.toDateString();
function shortDate(ts){
  const d = new Date(ts * 1000), now = new Date(), вчера = new Date(now - 864e5);
  if(sameDay(d, now)) return d.toLocaleTimeString('bg-BG', {hour: '2-digit', minute: '2-digit'});
  if(sameDay(d, вчера)) return 'вчера';
  if(d.getFullYear() === now.getFullYear()) return d.toLocaleDateString('bg-BG', {day: 'numeric', month: 'short'});
  return d.toLocaleDateString('bg-BG', {day: 'numeric', month: 'numeric', year: '2-digit'});
}
const longDate = ts => new Date(ts * 1000).toLocaleString('bg-BG', {weekday: 'short', day: 'numeric', month: 'long', year: 'numeric', hour: '2-digit', minute: '2-digit'});
function ago(ts){
  const s = (ts * 1000 - Date.now()) / 1000, rtf = new Intl.RelativeTimeFormat('bg', {numeric: 'auto'});
  for(const [unit, n] of [['year', 31536e3], ['month', 2592e3], ['week', 6048e2], ['day', 864e2], ['hour', 3600], ['minute', 60]]){
    if(Math.abs(s) >= n) return rtf.format(Math.round(s / n), unit);
  }
  return 'току-що';
}
const EXT_HUE = {pdf: 2, doc: 215, docx: 215, xls: 140, xlsx: 140, csv: 140, ppt: 22, pptx: 22, zip: 45, rar: 45, png: 280, jpg: 280, jpeg: 280, gif: 280, webp: 280, svg: 280, txt: 250, mp4: 320, mp3: 190};
const extOf = name => (String(name).split('.').pop() || '').toLowerCase().slice(0, 4);

async function api(path, options = {}){
  const reply = await fetch(path, {...options, headers: {...(options.body ? {'Content-Type': 'application/json'} : {}), ...options.headers}});
  if(reply.status === 401){ location.replace('/login'); throw new Error('влезте отново'); }
  const data = await reply.json().catch(() => ({}));
  if(!reply.ok) throw Object.assign(new Error(data.error || 'Нещо се обърка — опитайте пак.'), {status: reply.status});
  return data;
}
const post = (path, body) => api(path, {method: 'POST', body: JSON.stringify(body)});

/* --- известия ------------------------------------------------------------------------ */
function toast(text, {kind = '', iconName = 'check', action = null, ms = 4500} = {}){
  const el = document.createElement('div');
  el.className = `toast ${kind}`;
  el.innerHTML = `${icon(iconName)}<span>${esc(text)}</span>${action ? `<button class="link" type="button">${esc(action.label)}</button>` : ''}` +
                 `<i class="time" style="animation-duration:${ms}ms"></i>`;
  const close = () => { if(!el.isConnected) return; el.classList.add('out'); setTimeout(() => el.remove(), 300); };
  if(action) el.querySelector('button').addEventListener('click', () => { close(); action.run(); });
  $('#toasts').append(el);
  const timer = setTimeout(close, ms);
  el.addEventListener('mouseenter', () => clearTimeout(timer), {once: true});
  el.addEventListener('mouseleave', () => setTimeout(close, 1500), {once: true});
  return {close, el};
}

/* --- състоянието -------------------------------------------------------------------- */
const S = {folder: 'INBOX', page: 0, q: '', only: '', list: [], total: 0, pages: 1, sel: new Set(),
           open: null, msg: null, folders: [], me: null, contacts: null, cursor: -1, last: 0, unread: 0,
           counts: {}, images: new Set()};

/* --- папките ------------------------------------------------------------------------ */
async function loadFolders(){
  try{
    const {folders} = await api('/api/folders');
    S.folders = folders;
    renderFolders();
    setState(true);
  }catch(error){
    setState(false, error.message);
  }
}
function badge(f){
  if(f.role === 'drafts') return f.total ? `<b class="muted">${f.total}</b>` : '';
  if(['inbox', 'junk'].includes(f.role) && f.unread) return `<b>${f.unread}</b>`;
  return '';
}
function renderFolders(){
  const ul = $('#folders'), pill = $('#pill').parentElement;
  ul.replaceChildren(pill);
  for(const f of S.folders){
    const li = document.createElement('li');
    const стар = S.counts[f.id];
    li.innerHTML = `<button class="folder${f.id === S.folder ? ' on' : ''}" type="button" data-folder="${esc(f.id)}"
      aria-current="${f.id === S.folder ? 'page' : 'false'}">${icon(FOLDER_ICON[f.role])}<span>${esc(f.name)}</span>${badge(f)}</button>`;
    if(стар !== undefined && f.unread > стар) li.querySelector('b')?.classList.add('bump');
    S.counts[f.id] = f.unread;
    ul.append(li);
  }
  requestAnimationFrame(movePill);
  const inbox = S.folders.find(f => f.role === 'inbox');
  S.unread = inbox?.unread || 0;
  title();
}
function movePill(){
  const on = $('.folder.on'), pill = $('#pill');
  if(!on){ pill.style.opacity = 0; return; }
  pill.style.opacity = 1;
  pill.style.height = on.offsetHeight + 'px';
  pill.style.transform = `translateY(${on.offsetTop}px)`;
}
function title(){
  const f = S.folders.find(x => x.id === S.folder);
  document.title = `${S.unread ? `(${S.unread}) ` : ''}${f ? f.name + ' — ' : ''}Dometria Mail`;
}
function setState(ok, text = ''){
  $('#dot').classList.toggle('bad', !ok);
  $('#boxState').textContent = ok ? 'Свързано' : (text.length > 40 ? 'Не е свързано' : text || 'Не е свързано');
  $('#boxState').title = text;
}

/* --- списъкът ----------------------------------------------------------------------- */
let listRequest = 0;
async function loadList({quiet = false, fresh = false} = {}){
  const my = ++listRequest;
  if(!quiet) skeleton();
  const params = new URLSearchParams({folder: S.folder, page: S.page});
  if(S.q) params.set('q', S.q);
  if(S.only) params.set('only', S.only);
  try{
    const data = await api('/api/messages?' + params);
    if(my !== listRequest) return;
    const преди = new Set(S.list.map(m => m.id));
    Object.assign(S, {list: data.messages, total: data.total, pages: data.pages});
    S.sel = new Set([...S.sel].filter(id => S.list.some(m => m.id === id)));
    renderList(fresh ? преди : null);
  }catch(error){
    if(my !== listRequest) return;
    renderBar();
    $('#list').innerHTML = `<li class="empty">${emptyArt('bad')}<b>Писмата не се заредиха</b><span>${esc(error.message)}</span>
      <button class="btn small" type="button" data-act="retry">${icon('refresh')}Опитай пак</button></li>`;
  }
}
function skeleton(){
  renderBar();
  $('#list').innerHTML = Array.from({length: 9}, (_, i) =>
    `<li class="skel" style="opacity:${1 - i * .09}"><i></i><div><i style="width:${40 + (i * 13) % 35}%"></i><i style="width:${70 + (i * 7) % 25}%"></i></div><i></i></li>`).join('');
}
function emptyArt(kind){
  const цвят = kind === 'bad' ? '#ff8a7a' : '#80a4fe';
  return `<svg viewBox="0 0 120 96" aria-hidden="true"><ellipse cx="60" cy="88" rx="36" ry="5" fill="rgba(0,0,0,.35)"/>
    <rect x="18" y="22" width="84" height="58" rx="12" fill="${цвят}" opacity=".9"/><path d="m24 30 36 28 36-28" fill="none" stroke="#fff" stroke-width="4" stroke-linecap="round" stroke-linejoin="round"/>
    <circle cx="98" cy="18" r="4" fill="#f7c948"/><circle cx="14" cy="50" r="2.5" fill="#56c58b"/></svg>`;
}
const currentFolder = () => S.folders.find(f => f.id === S.folder) || {id: S.folder, role: 'inbox', name: 'Поща'};

function renderBar(){
  const bar = $('#listBar'), n = S.sel.size;
  const всички = S.list.length && S.list.every(m => S.sel.has(m.id));
  const check = `<button class="check ${всички ? 'on' : n ? 'part' : ''}" type="button" data-act="all" aria-label="Избери всички">${CHECK}</button>`;
  if(n){
    const роля = currentFolder().role;
    bar.innerHTML = `${check}<div class="bulk"><span class="n">${n} избрани</span>${actionButtons(роля, 'bulk')}</div><span class="grow"></span>
      <button class="ic small" type="button" data-act="clearSel" data-tip="Откажи" aria-label="Откажи">${icon('x')}</button>`;
    return;
  }
  const от = S.total ? S.page * 50 + 1 : 0, до = Math.min(S.total, (S.page + 1) * 50);
  bar.innerHTML = `${check}<div class="title"><h1>${esc(currentFolder().name)}</h1></div><span class="grow"></span>
    <div class="pager"><span class="count">${S.total ? `${от}–${до} от ${S.total}` : ''}</span>
    <button class="ic small" type="button" data-act="prev" ${S.page ? '' : 'disabled'} aria-label="По-нови">${icon('left')}</button>
    <button class="ic small" type="button" data-act="next" ${S.page + 1 < S.pages ? '' : 'disabled'} aria-label="По-стари">${icon('right')}</button></div>`;
}
function actionButtons(роля, where){
  const b = (act, ic, tip) => `<button class="ic small" type="button" data-act="${act}" data-tip="${tip}" aria-label="${tip}">${icon(ic)}</button>`;
  if(роля === 'trash') return b('restore', 'restore', 'Върни във входящи') + b('delete', 'trash', 'Изтрий завинаги');
  if(роля === 'junk') return b('notspam', 'inboxIn', 'Не е спам') + b('delete', 'trash', 'Изтрий завинаги');
  if(роля === 'drafts') return b('delete', 'trash', 'Изхвърли');
  const архив = роля === 'archive' ? b('restore', 'inboxIn', 'Във входящи') : b('archive', 'archive', 'Архивирай');
  return архив + b('spam', 'spam', 'Спам') + b('delete', 'trash', 'Изтрий') +
         (where === 'bulk' ? b('read', 'read', 'Прочетено') + b('unread', 'unread', 'Непрочетено') + b('star', 'star', 'Звезда') : '');
}
function renderChips(){
  const роля = currentFolder().role;
  const chips = [['', 'Всички'], ['unread', 'Непрочетени'], ...(роля === 'starred' ? [] : [['starred', 'Със звезда']])];
  $('#chips').innerHTML = chips.map(([v, t]) => `<button class="chip${S.only === v ? ' on' : ''}" type="button" data-only="${v}" aria-pressed="${S.only === v}">${t}</button>`).join('');
  const notes = [];
  if(S.q) notes.push(`<div class="search-chip">${icon('search')}<span>Търсене <b>„${esc(S.q)}“</b> в ${esc(currentFolder().name)}</span>
    <button class="ic small" type="button" data-act="clearSearch" aria-label="Изчисти търсенето">${icon('x')}</button></div>`);
  if(['trash', 'junk'].includes(роля) && S.total) notes.push(`<div class="banner">${icon('shield')}<span>${роля === 'trash' ? 'Писмата в кошчето' : 'Спамът'} може да се изтрие завинаги.</span>
    <button class="btn small danger" type="button" data-act="empty">Изпразни ${роля === 'trash' ? 'кошчето' : 'спама'}</button></div>`);
  $('#notes').innerHTML = notes.join('');
}
function rowHtml(m, i){
  const изпратени = ['Sent', 'Drafts'].includes(folderOf(m.id));
  const хора = изпратени ? (m.to.length ? 'До: ' + m.to.map(nameOf).join(', ') : '(без получател)') : nameOf(m.from);
  const кой = изпратени ? (m.to[0] || m.from) : m.from;
  const тема = m.subject || '(без тема)';
  return `<li class="row${m.seen ? '' : ' unread'}${S.sel.has(m.id) ? ' sel' : ''}${S.open === m.id ? ' open' : ''}${S.sel.size ? ' selecting' : ''}"
      data-id="${esc(m.id)}" style="--i:${Math.min(i, 14)}" draggable="${phone.matches ? 'false' : 'true'}" tabindex="-1" aria-selected="${S.open === m.id}">
    <button class="check" type="button" data-act="check" aria-label="Избери">${CHECK}</button>
    <button class="star${m.flagged ? ' on' : ''}" type="button" data-act="star" aria-label="${m.flagged ? 'Махни звездата' : 'Звезда'}"><svg viewBox="0 0 24 24">${ICONS.star}</svg></button>
    ${avatar(кой)}
    <div class="who"><span>${esc(хора)}</span>${m.draft ? '<em>чернова</em>' : ''}</div>
    <div class="meta">${m.answered ? icon('reply') : ''}${m.attachments ? icon('clip') : ''}<time datetime="${new Date(m.date * 1000).toISOString()}">${shortDate(m.date)}</time></div>
    <div class="line"><b>${esc(тема)}</b>${m.snippet ? ' — ' + esc(m.snippet) : ''}</div>
    <div class="hover">${actionButtons(currentFolder().role, 'row')}<button class="ic small" type="button" data-act="${m.seen ? 'unread' : 'read'}"
      data-tip="${m.seen ? 'Непрочетено' : 'Прочетено'}" aria-label="${m.seen ? 'Непрочетено' : 'Прочетено'}">${icon(m.seen ? 'unread' : 'read')}</button></div>
  </li>`;
}
function renderList(преди = null){
  renderBar();
  renderChips();
  const list = $('#list');
  if(!S.list.length){
    const роля = currentFolder().role;
    const [заглавие, текст] = S.q ? ['Нищо не намерих', `Няма писма с „${S.q}“ тук. Опитайте с друга дума.`]
      : S.only === 'unread' ? ['Всичко е прочетено', 'Няма непрочетени писма.']
      : {inbox: ['Входящите са празни', 'Новите писма до support@ ще се появят тук.'], starred: ['Няма писма със звезда', 'Звездата отбелязва писмата, към които ще се връщате.'],
         sent: ['Още нищо не е изпратено', 'Изпратените писма се пазят тук.'], drafts: ['Няма чернови', 'Недовършените писма се пазят тук сами.'],
         archive: ['Архивът е празен', 'Архивирайте писмата, с които сте приключили — изчезват от входящи, но не се трият.'],
         junk: ['Няма спам', 'Чисто.'], trash: ['Кошчето е празно', 'Изтритите писма стоят тук, докато не го изпразните.']}[роля] || ['Няма писма', ''];
    list.innerHTML = `<li class="empty">${emptyArt()}<b>${esc(заглавие)}</b><span>${esc(текст)}</span></li>`;
    return;
  }
  list.innerHTML = S.list.map(rowHtml).join('');
  if(преди) $$('.row', list).forEach(row => { if(!преди.has(row.dataset.id)) row.classList.add('fresh'); });
  if(S.cursor >= S.list.length) S.cursor = S.list.length - 1;
  markCursor();
}
const rowOf = id => $(`.row[data-id="${CSS.escape(id)}"]`);
function markCursor(scroll = false){
  $$('.row.cursor').forEach(r => r.classList.remove('cursor'));
  const m = S.list[S.cursor];
  const row = m && rowOf(m.id);
  if(row){ row.classList.add('cursor'); if(scroll) row.scrollIntoView({block: 'nearest', behavior: 'smooth'}); }
}

function patchRow(id){
  const m = S.list.find(x => x.id === id), row = rowOf(id);
  if(!m || !row) return;
  row.classList.toggle('unread', !m.seen);
  const star = $('.star', row);
  star.classList.toggle('on', !!m.flagged);
  star.setAttribute('aria-label', m.flagged ? 'Махни звездата' : 'Звезда');
  const b = $('.hover [data-act="read"], .hover [data-act="unread"]', row);
  if(b){
    b.dataset.act = m.seen ? 'unread' : 'read';
    b.dataset.tip = m.seen ? 'Непрочетено' : 'Прочетено';
    b.setAttribute('aria-label', b.dataset.tip);
    b.innerHTML = icon(m.seen ? 'unread' : 'read');
  }
}

/* --- действия върху писма (оптимистично, с „Отмени“) ------------------------------- */
const MOVES = {archive: ['Archive', 'Архивирано'], spam: ['Junk', 'Преместено в спам'], notspam: ['INBOX', 'Върнато във входящи'],
               restore: ['INBOX', 'Върнато във входящи']};
function targetIds(id){
  if(id) return [id];
  if(S.sel.size) return [...S.sel];
  if(S.open) return [S.open];
  const m = S.list[S.cursor];
  return m ? [m.id] : [];
}
function removeRows(ids){
  for(const id of ids){
    const row = rowOf(id);
    if(row){ row.style.height = row.offsetHeight + 'px'; row.classList.add('gone'); }
  }
  const index = S.list.findIndex(m => ids.includes(m.id));
  setTimeout(() => {
    S.list = S.list.filter(m => !ids.includes(m.id));
    S.total = Math.max(0, S.total - ids.length);
    ids.forEach(id => S.sel.delete(id));
    renderList();
    if(S.open && ids.includes(S.open)){
      const next = S.list[Math.min(index, S.list.length - 1)];
      next && !phone.matches ? go(S.folder, next.id) : closeMessage();
    }
  }, 360);
}
async function act(kind, id = null){
  const ids = targetIds(id);
  if(!ids.length) return;
  try{
    if(kind in MOVES){
      const [към, текст] = MOVES[kind];
      removeRows(ids);
      const {moved} = await post('/api/move', {ids, to: към});
      const от = folderOf(ids[0]);
      toast(ids.length > 1 ? `${текст}: ${ids.length} писма` : текст, {iconName: kind === 'spam' ? 'spam' : 'archive',
        action: moved?.length ? {label: 'Отмени', run: () => undoMove(moved, от)} : null});
    }else if(kind === 'delete'){
      const завинаги = ['Trash', 'Junk', 'Drafts'].includes(folderOf(ids[0]));
      removeRows(ids);
      const {moved} = await post('/api/delete', {ids});
      toast(завинаги ? (folderOf(ids[0]) === 'Drafts' ? 'Черновата е изхвърлена' : 'Изтрито завинаги')
                     : ids.length > 1 ? `В кошчето: ${ids.length} писма` : 'Преместено в кошчето',
            {iconName: 'trash', action: moved?.length ? {label: 'Отмени', run: () => undoMove(moved, folderOf(ids[0]))} : null});
    }else if(['read', 'unread', 'star', 'unstar'].includes(kind)){
      const flags = kind === 'read' ? {seen: true} : kind === 'unread' ? {seen: false} : {flagged: kind === 'star'};
      for(const m of S.list.filter(m => ids.includes(m.id))){
        if('seen' in flags) m.seen = flags.seen; else m.flagged = flags.flagged;
      }
      if(S.msg && ids.includes(S.msg.id) && 'flagged' in flags){ S.msg.flagged = flags.flagged; syncReaderStar(); }
      if(kind === 'unread' && S.open && ids.includes(S.open)) closeMessage();
      if(ids.length === 1 && !S.sel.size && rowOf(ids[0])) patchRow(ids[0]);
      else { S.sel.clear(); renderList(); }
      await post('/api/flags', {ids, ...flags});
    }
    loadFolders();
  }catch(error){
    toast(error.message, {kind: 'bad', iconName: 'spam', ms: 7000});
    loadList({quiet: true});
  }
}
async function undoMove(moved, към){
  try{
    await post('/api/move', {ids: moved, to: към});
    toast('Върнато', {iconName: 'undo'});
    loadList({quiet: true, fresh: true});
    loadFolders();
  }catch(error){ toast(error.message, {kind: 'bad', iconName: 'spam'}); }
}
async function toggleStar(id, button){
  const m = S.list.find(x => x.id === id) || (S.msg?.id === id ? S.msg : null);
  if(!m) return;
  const on = !m.flagged;
  if(button){ button.classList.toggle('on', on); button.classList.remove('pop'); void button.offsetWidth; if(on) button.classList.add('pop'); }
  await act(on ? 'star' : 'unstar', id);
}

/* --- писмото ------------------------------------------------------------------------ */
let readRequest = 0;
async function openMessage(id){
  if(folderOf(id) === 'Drafts') return openDraft(id);
  const my = ++readRequest;
  S.open = id;
  S.cursor = S.list.findIndex(m => m.id === id);
  $$('.row.open').forEach(r => { r.classList.remove('open'); r.setAttribute('aria-selected', 'false'); });
  const row = rowOf(id);
  row?.classList.add('open'); row?.setAttribute('aria-selected', 'true');
  markCursor(true);
  const m = S.list.find(x => x.id === id);
  if(m && !m.seen){
    m.seen = true;
    row?.classList.remove('unread');
    const f = S.folders.find(f => f.id === folderOf(id));
    if(f && f.unread){ f.unread--; renderFolders(); }
  }
  $('#welcome').hidden = true;
  const reader = $('#reader');
  reader.hidden = false;
  if(!S.msg || S.msg.id !== id) reader.innerHTML = `<div class="reader-bar">${readerButtons()}</div><div class="msg"><div class="skel"><i></i><div><i style="width:60%"></i><i style="width:35%"></i></div><i></i></div></div>`;
  $('#readPane').classList.add('show');
  document.body.classList.add('reading');
  try{
    const data = await api(`/api/message?id=${encodeURIComponent(id)}${S.images.has(id) ? '&images=1' : ''}`);
    if(my !== readRequest) return;
    S.msg = data;
    renderMessage(data);
  }catch(error){
    if(my !== readRequest) return;
    reader.innerHTML = `<div class="reader-bar">${readerButtons()}</div><div class="empty">${emptyArt('bad')}<b>Писмото не се отвори</b><span>${esc(error.message)}</span></div>`;
  }
}
function closeMessage(){
  S.open = null; S.msg = null;
  readRequest++;
  $$('.row.open').forEach(r => r.classList.remove('open'));
  $('#readPane').classList.remove('show');
  document.body.classList.remove('reading');
  $('#reader').hidden = true;
  $('#welcome').hidden = false;
  if(location.hash.split('/').length > 2) history.replaceState(null, '', `#/${S.folder}`);
}
function readerButtons(){
  const роля = S.folders.find(f => f.id === folderOf(S.open || ''))?.role || currentFolder().role;
  const i = S.list.findIndex(m => m.id === S.open);
  return `<button class="ic back" type="button" data-act="back" aria-label="Назад">${icon('back')}</button>${actionButtons(роля, 'reader')}
    <span class="sep"></span><button class="ic small" type="button" data-act="unread" data-tip="Непрочетено" aria-label="Непрочетено">${icon('unread')}</button>
    <span class="grow" style="flex:1"></span>
    <span class="count" style="color:var(--ink-3);font-size:12px;white-space:nowrap">${i >= 0 ? `${S.page * 50 + i + 1} от ${S.total}` : ''}</span>
    <button class="ic small" type="button" data-act="newer" ${i > 0 ? '' : 'disabled'} aria-label="По-ново">${icon('left')}</button>
    <button class="ic small" type="button" data-act="older" ${i >= 0 && i < S.list.length - 1 ? '' : 'disabled'} aria-label="По-старо">${icon('right')}</button>`;
}
function people(list){ return list.map(p => p.name ? `${esc(p.name)}` : esc(p.address)).join(', '); }
function renderMessage(d){
  const f = S.folders.find(f => f.id === d.folder);
  const до = [d.to.length ? 'до ' + people(d.to) : '', d.cc.length ? 'копие ' + people(d.cc) : '', d.bcc.length ? 'скрито ' + people(d.bcc) : ''].filter(Boolean).join(' · ');
  const файлове = d.attachments.map((a, i) => {
    const ext = extOf(a.name);
    return `<a class="file" href="${esc(a.url)}" download="${esc(a.name)}" style="--i:${i};--h:${EXT_HUE[ext] ?? 255}" title="Свали ${esc(a.name)}">
      <span class="ext">${esc(ext.toUpperCase() || 'FILE')}</span><span class="nm"><b>${esc(a.name)}</b><small>${bytes(a.size)}</small></span>${icon('download')}</a>`;
  }).join('');
  $('#reader').innerHTML = `<div class="reader-bar">${readerButtons()}</div>
    <article class="msg" aria-label="${esc(d.subject || 'Писмо')}">
      <h2>${esc(d.subject || '(без тема)')}</h2>
      <div class="tags"><span class="tag">${icon(FOLDER_ICON[f?.role] || 'inbox')}${esc(f?.name || d.folder)}</span>
        ${d.attachments.length ? `<span class="tag">${icon('clip')}${d.attachments.length} ${d.attachments.length === 1 ? 'файл' : 'файла'}</span>` : ''}
        <button class="star tag-star${d.flagged ? ' on' : ''}" type="button" data-act="starOpen" aria-label="Звезда"><svg viewBox="0 0 24 24">${ICONS.star}</svg></button></div>
      <div class="from">${avatar(d.from, 'av big')}
        <div class="names"><b>${esc(nameOf(d.from))}</b><span class="addr">&lt;${esc(d.from.address)}&gt;</span><span class="to" title="${esc(до)}">${до}</span></div>
        <div class="when">${esc(longDate(d.date))}<small>${esc(ago(d.date))}</small></div></div>
      ${(d.bounce || []).map(b => `<div class="notice bad">${icon('spam')}<div><b>${b.action === 'delayed' ? 'Още не е доставено до' : 'Не е доставено до'} ${esc(b.recipient)}</b>
        ${b.explain ? `<p>${esc(b.explain)}</p>` : ''}<small>${esc(b.status ? b.status + ' · ' : '')}${esc(b.reason)}</small></div></div>`).join('')}
      ${d.remote_images ? `<div class="notice">${icon('shield')}<span>Снимките от чужди адреси са скрити, за да не разбере подателят кога сте отворили писмото.</span>
        <button class="btn small" type="button" data-act="images">Покажи снимките</button></div>` : ''}
      <div class="paper"><iframe title="Съдържанието на писмото" sandbox="allow-same-origin allow-popups allow-popups-to-escape-sandbox" referrerpolicy="no-referrer"></iframe></div>
      ${файлове ? `<div class="files">${файлове}</div>` : ''}
      <div class="reply-row">
        <button class="btn" type="button" data-act="reply">${icon('reply')}Отговори</button>
        ${d.to.length + d.cc.length > 1 ? `<button class="btn" type="button" data-act="replyAll">${icon('replyAll')}Отговори на всички</button>` : ''}
        <button class="btn" type="button" data-act="forward">${icon('forward')}Препрати</button>
      </div>
    </article>`;
  const frame = $('#reader iframe');
  frame.srcdoc = `<!doctype html><html><head><meta charset="utf-8"><base target="_blank"><style>
    html,body{margin:0}body{padding:26px 28px;font:15px/1.6 -apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,Arial,sans-serif;color:#1b2114;background:#fff;overflow-wrap:anywhere}
    img{max-width:100%;height:auto}table{max-width:100%}a{color:#274aff}pre{white-space:pre-wrap}
    .plain{white-space:normal}.q{color:#6c705f}blockquote{margin:6px 0 6px 2px;padding-left:12px;border-left:3px solid #dcd7cc;color:#535949}
    </style></head><body>${d.html}</body></html>`;
  const fit = () => { try{ frame.style.height = Math.max(80, frame.contentDocument.documentElement.scrollHeight) + 'px'; }catch{} };
  frame.addEventListener('load', () => {
    fit();
    try{
      new ResizeObserver(fit).observe(frame.contentDocument.body);
      $$('img', frame.contentDocument).forEach(img => img.addEventListener('load', fit));
    }catch{}
  });
}
function syncReaderStar(){
  const b = $('#reader .tag-star');
  if(b && S.msg) b.classList.toggle('on', !!S.msg.flagged);
}
function stepMessage(dir){
  const i = S.list.findIndex(m => m.id === S.open) + dir;
  if(S.list[i]) go(S.folder, S.list[i].id, true);
}

/* --- темите на писмата ---------------------------------------------------------------
   Получателят вижда писмото в рамката на темата (core/mail_theme.py); тук листът
   под текста показва същото — шапка, подпис, долна част. */
const THEMES = [['dometria', 'Dometria', 'Шапка с логото, подпис и връзки'], ['light', 'Светла', 'Бяло писмо с малко лого'],
                ['plain', 'Без тема', 'Само текстът и подписът']];
const themeName = id => (THEMES.find(t => t[0] === id) || THEMES[0])[1];
const themeCards = (on, attr) => THEMES.map(([id, име, описание]) => `<button class="tcard${id === on ? ' on' : ''}" type="button" ${attr}="${id}" role="menuitemradio" aria-checked="${id === on}">
    <i class="mini ${id}" aria-hidden="true"><b></b><u></u><u></u><s></s></i><span><b>${име}</b><small>${описание}</small></span>${icon('check', 'i ok')}</button>`).join('');
function sheetParts(theme){
  const me = S.me || {}, домейн = (me.address || 'support@dometria.app').split('@')[1];
  const подпис = me.signature ? `<div class="s-text">${me.signature}</div>` : '';
  if(theme === 'dometria') return {
    head: `<img src="/email/logo-on-indigo.png" alt="Dometria" width="134" height="24"><span>${esc(домейн)}</span>`,
    sig: `<img src="/email/mark.png" alt="" width="34" height="34"><div><b>${esc(me.name || 'Dometria')}</b>${подпис}<a>${esc(me.address || '')}</a></div>`,
    foot: `${socialRow(26)}<div><b>Dometria</b> — от чертеж до обзаведен 3D апартамент</div><span>${esc(домейн)} · ${esc(me.address || '')}</span>`};
  if(theme === 'light') return {
    head: `<img src="/email/logo.png" alt="Dometria" width="112" height="20">`,
    sig: `<div><b>${esc(me.name || 'Dometria')}</b>${подпис}<a>${esc(me.address || '')}</a></div>`,
    foot: `<span>Dometria · ${esc(домейн)}</span>${socialRow(20)}`};
  return {head: '', sig: '', foot: ''};
}
const SOCIAL = [['site', 'Сайт'], ['discord', 'Discord'], ['instagram', 'Instagram'], ['tiktok', 'TikTok'], ['youtube', 'YouTube']];
const socialRow = size => `<span class="soc">${SOCIAL.map(([k, n]) => `<img src="/email/ic-${k}.png" alt="${n}" title="${n}" width="${size}" height="${size}">`).join('')}</span>`;
const sigHtml = sig => `<div class="sig">-- <br>${sig}</div>`;

/* --- новото писмо ------------------------------------------------------------------- */
const composers = new Set();
const EMAIL = /^[^@\s<>,;"]+@[^@\s<>,;"]+\.[^@\s<>,;"]+$/;
function parseAddress(text){
  const t = text.trim().replace(/[,;]+$/, '');
  if(!t) return null;
  const m = t.match(/^\s*"?([^"<]*?)"?\s*<([^>]+)>\s*$/);
  return m ? {name: m[1].trim(), address: m[2].trim()} : {name: '', address: t};
}
const formatPerson = p => p.name ? `${p.name} <${p.address}>` : p.address;
async function contacts(){
  if(!S.contacts) S.contacts = api('/api/contacts').then(d => d.contacts).catch(() => []);
  return S.contacts;
}
const quoteHead = d => `На ${esc(longDate(d.date))}, ${esc(nameOf(d.from))} &lt;${esc(d.from.address)}&gt; написа:`;

class Composer {
  constructor(init = {}){
    if(composers.size >= (phone.matches ? 1 : 3)) [...composers][0].close();
    this.init = init;
    this.draftUid = init.draft_uid || null;
    this.files = (init.files || []).filter(f => f.data !== null);
    this.forwardParts = (init.forward_parts || []).map(p => ({...p}));
    this.quote = init.quote || '';
    this.dirty = false;
    const el = this.el = document.createElement('section');
    el.className = 'cw';
    el.setAttribute('role', 'dialog');
    el.setAttribute('aria-label', init.title || 'Ново писмо');
    el.innerHTML = `
      <header class="cw-head" data-act="toggleMin"><b>${esc(init.title || 'Ново писмо')}</b><span class="state" aria-live="polite"></span>
        <button class="ic small" type="button" data-act="min" aria-label="Смали">${icon('minus')}</button>
        <button class="ic small" type="button" data-act="max" aria-label="Цял екран">${icon('expand')}</button>
        <button class="ic small" type="button" data-act="close" aria-label="Затвори">${icon('x')}</button></header>
      <div class="cw-body">
        <div class="fld" data-field="to"><label>До</label><div class="people"></div>
          <div class="toggles"><button type="button" data-act="showCc">Копие</button><button type="button" data-act="showBcc">Скрито</button></div></div>
        <div class="fld" data-field="cc" hidden><label>Копие</label><div class="people"></div></div>
        <div class="fld" data-field="bcc" hidden><label>Скрито</label><div class="people"></div></div>
        <div class="fld"><label>Тема</label><input type="text" class="subject" maxlength="300" autocomplete="off"></div>
        <div class="tools" role="toolbar" aria-label="Форматиране">
          ${[['bold', 'bold', 'Получер (Ctrl+B)'], ['italic', 'italic', 'Курсив (Ctrl+I)'], ['underline', 'underline', 'Подчертан (Ctrl+U)'], ['strikeThrough', 'strike', 'Зачертан']]
            .map(([c, ic, t]) => `<button class="ic" type="button" data-cmd="${c}" data-tip="${t}" aria-label="${t}">${icon(ic)}</button>`).join('')}
          <span class="sep"></span>
          ${[['insertUnorderedList', 'ul', 'Списък'], ['insertOrderedList', 'ol', 'Номериран списък'], ['blockquote', 'quote', 'Цитат'], ['link', 'link', 'Връзка'], ['removeFormat', 'eraser', 'Без форматиране']]
            .map(([c, ic, t]) => `<button class="ic" type="button" data-cmd="${c}" data-tip="${t}" aria-label="${t}">${icon(ic)}</button>`).join('')}
        </div>
        <div class="sheet"><div class="sheet-card">
          <div class="sheet-head" aria-hidden="true"></div>
          <div class="editor" contenteditable="true" role="textbox" aria-multiline="true" aria-label="Текст на писмото" data-placeholder="Напишете писмото…"></div>
          ${this.quote ? `<button class="quote-toggle" type="button" data-act="showQuote" title="Покажи цитираното писмо">···</button>` : ''}
          <div class="sheet-sig" aria-hidden="true"></div>
          <div class="sheet-foot" aria-hidden="true"></div>
        </div></div>
        <div class="attach"></div>
      </div>
      <footer class="cw-foot">
        <button class="btn primary send" type="button" data-act="send">Изпрати${icon('send', 'i plane')}</button>
        <label class="ic" data-tip="Прикачи файл" aria-label="Прикачи файл">${icon('clip')}<input type="file" multiple hidden></label>
        <div class="theme-pick"><button class="theme-btn" type="button" data-act="themeMenu" aria-haspopup="menu" aria-expanded="false" title="Тема на писмото">
          ${icon('palette')}<span class="tname"></span>${icon('chevUp', 'i chev')}</button></div>
        <span class="grow"></span>
        <button class="ic" type="button" data-act="discard" data-tip="Изхвърли" aria-label="Изхвърли">${icon('trash')}</button>
      </footer>`;
    this.subject = $('.subject', el);
    this.editor = $('.editor', el);
    this.subject.value = init.subject || '';
    this.signature = init.signature || '';
    this.theme = THEMES.some(t => t[0] === init.theme) ? init.theme : (S.me?.theme || 'dometria');
    this.editor.innerHTML = init.html || '';
    if(this.theme === 'plain' && this.signature) this.placeSig(init.sigAt);
    this.applyTheme(this.theme, false);
    this.fields = {};
    for(const name of ['to', 'cc', 'bcc']) this.fields[name] = new PeopleField($(`[data-field="${name}"] .people`, el), init[name] || [], () => this.changed());
    if(init.cc?.length) this.show('cc');
    if(init.bcc?.length) this.show('bcc');
    this.renderFiles();
    this.wire();
    $('#composers').append(el);
    composers.add(this);
    // веднага, не на следващия кадър — иначе първите букви отиват към страницата като клавиши (A, R, !)
    init.focus === 'editor' || init.to?.length ? this.focusEditor() : this.fields.to.focus();
  }
  wire(){
    const el = this.el;
    el.addEventListener('click', event => {
      const t = event.target.closest('[data-act],[data-cmd]');
      if(!t) return;
      if(t.dataset.cmd){ event.preventDefault(); return this.format(t.dataset.cmd); }
      const a = t.dataset.act;
      if(a !== 'toggleMin') event.stopPropagation();
      if(a === 'toggleMin' && el.classList.contains('min')) el.classList.remove('min');
      else if(a === 'min') el.classList.toggle('min');
      else if(a === 'max'){ el.classList.toggle('max'); t.innerHTML = icon(el.classList.contains('max') ? 'shrink' : 'expand'); }
      else if(a === 'close') this.close();
      else if(a === 'discard') this.discard();
      else if(a === 'send') this.send();
      else if(a === 'themeMenu') this.themeMenu(t);
      else if(a === 'showCc') this.show('cc', true);
      else if(a === 'showBcc') this.show('bcc', true);
      else if(a === 'showQuote'){ this.editor.insertAdjacentHTML('beforeend', `<div class="quoted">${this.quote}</div>`); this.quote = ''; t.remove(); this.changed(); }
      else if(a === 'removeFile'){ this.files.splice(+t.dataset.i, 1); this.renderFiles(); this.changed(); }
      else if(a === 'removeFwd'){ this.forwardParts.splice(+t.dataset.i, 1); this.renderFiles(); this.changed(); }
    });
    for(const node of [this.subject, this.editor]) node.addEventListener('input', () => this.changed());
    el.addEventListener('keydown', event => {
      if((event.ctrlKey || event.metaKey) && event.key === 'Enter'){ event.preventDefault(); this.send(); }
      if(event.key === 'Escape' && !event.target.closest('.people')){ event.preventDefault(); this.close(); }
    });
    $('input[type=file]', el).addEventListener('change', event => { this.addFiles(event.target.files); event.target.value = ''; });
    let depth = 0;
    el.addEventListener('dragenter', event => { if(!event.dataTransfer.types.includes('Files')) return; event.preventDefault(); if(depth++ === 0) this.dropzone(true); });
    el.addEventListener('dragleave', () => { if(--depth <= 0){ depth = 0; this.dropzone(false); } });
    el.addEventListener('dragover', event => { if(event.dataTransfer.types.includes('Files')) event.preventDefault(); });
    el.addEventListener('drop', event => { if(!event.dataTransfer.files.length) return; event.preventDefault(); depth = 0; this.dropzone(false); this.addFiles(event.dataTransfer.files); });
    this.editor.addEventListener('paste', event => {
      const html = event.clipboardData.getData('text/html');
      if(!html) return;
      event.preventDefault();                                      // поставеното — без стиловете и скриптовете на източника
      const doc = new DOMParser().parseFromString(html, 'text/html');
      $$('script,style,meta,link,iframe,object', doc).forEach(n => n.remove());
      $$('*', doc.body).forEach(n => [...n.attributes].forEach(a => { if(!['href', 'src', 'alt'].includes(a.name)) n.removeAttribute(a.name); }));
      document.execCommand('insertHTML', false, doc.body.innerHTML);
    });
  }
  /* подписът в самото писмо — само без тема; в темите е в рамката */
  placeSig(at = 'end'){
    if(!this.signature || $('.sig', this.editor)) return;
    if(at === 'start') this.editor.insertAdjacentHTML('afterbegin', `<br>${sigHtml(this.signature)}`);
    else this.editor.insertAdjacentHTML('beforeend', `<br><br>${sigHtml(this.signature)}`);
  }
  applyTheme(theme, animate = true){
    this.theme = theme;
    const card = $('.sheet-card', this.el), parts = sheetParts(theme);
    $('.sheet', this.el).dataset.theme = theme;
    $('.sheet-head', this.el).innerHTML = parts.head;
    $('.sheet-sig', this.el).innerHTML = parts.sig;
    $('.sheet-foot', this.el).innerHTML = parts.foot;
    $('.tname', this.el).textContent = themeName(theme);
    if(theme === 'plain') this.placeSig(this.init.sigAt);
    else $$('.sig', this.editor).forEach(n => { const prev = n.previousSibling; n.remove(); if(prev?.nodeName === 'BR') prev.remove(); });
    if(animate){ card.classList.remove('swap'); void card.offsetWidth; card.classList.add('swap'); }
  }
  themeMenu(button){
    const host = button.parentElement;
    const open = $('.theme-pop', host);
    if(open){ open.remove(); button.setAttribute('aria-expanded', 'false'); return; }
    const pop = document.createElement('div');
    pop.className = 'theme-pop';
    pop.setAttribute('role', 'menu');
    pop.innerHTML = `<p>Как ще изглежда писмото</p>${themeCards(this.theme, 'data-pick')}`;
    pop.addEventListener('click', e => {
      const b = e.target.closest('[data-pick]');
      if(!b) return;
      e.stopPropagation();
      this.applyTheme(b.dataset.pick);
      this.changed();
      pop.remove();
      button.setAttribute('aria-expanded', 'false');
      this.state(`Тема: ${themeName(b.dataset.pick)}`);
    });
    host.append(pop);
    button.setAttribute('aria-expanded', 'true');
    setTimeout(() => addEventListener('click', e => { if(!host.contains(e.target)){ pop.remove(); button.setAttribute('aria-expanded', 'false'); } }, {once: true}));
  }
  show(name, focus = false){
    $(`[data-field="${name}"]`, this.el).hidden = false;
    $(`[data-act="show${name === 'cc' ? 'Cc' : 'Bcc'}"]`, this.el)?.remove();
    if(focus) this.fields[name].focus();
  }
  focusEditor(){
    this.editor.focus();
    const range = document.createRange();
    range.setStart(this.editor, 0);
    range.collapse(true);
    getSelection().removeAllRanges();
    getSelection().addRange(range);
  }
  format(cmd){
    this.editor.focus();
    if(cmd === 'link'){
      const url = prompt('Адрес на връзката', 'https://');
      if(url && /^(https?:|mailto:)/i.test(url.trim())) document.execCommand('createLink', false, url.trim());
    }else if(cmd === 'blockquote'){
      document.execCommand('formatBlock', false, 'blockquote');
    }else{
      document.execCommand(cmd, false, null);
    }
    this.changed();
  }
  dropzone(on){
    $('.dropzone', this.el)?.remove();
    if(on) $('.cw-body', this.el).insertAdjacentHTML('beforeend', '<div class="dropzone">Пуснете файловете тук</div>');
  }
  async addFiles(list){
    for(const file of list){
      const total = this.files.reduce((s, f) => s + f.size, 0) + this.forwardParts.reduce((s, f) => s + f.size, 0);
      if(total + file.size > 10 * 1024 * 1024){ toast(`„${file.name}“ не влиза — най-много 10 MB в едно писмо.`, {kind: 'bad', iconName: 'clip'}); continue; }
      const item = {name: file.name, type: file.type, size: file.size, data: null, progress: 0};
      this.files.push(item);
      this.renderFiles();
      item.data = await new Promise((ok, fail) => {
        const reader = new FileReader();
        reader.onprogress = e => { item.progress = e.loaded / e.total; this.renderFiles(); };
        reader.onload = () => ok(String(reader.result).split(',')[1] || '');
        reader.onerror = () => fail(reader.error);
        reader.readAsDataURL(file);
      }).catch(() => null);
      if(item.data === null){ this.files.splice(this.files.indexOf(item), 1); toast(`„${file.name}“ не се прочете.`, {kind: 'bad', iconName: 'clip'}); }
      item.progress = 1;
      this.renderFiles();
      this.changed();
    }
  }
  renderFiles(){
    const chip = (f, i, act) => `<span class="att">${icon('clip')}<span title="${esc(f.name)}">${esc(f.name)}</span><small>${bytes(f.size)}</small>
      <button type="button" data-act="${act}" data-i="${i}" aria-label="Махни ${esc(f.name)}">${icon('x')}</button>
      ${f.progress !== undefined && f.progress < 1 ? `<i class="bar-p" style="width:${Math.round(f.progress * 100)}%"></i>` : ''}</span>`;
    $('.attach', this.el).innerHTML = this.forwardParts.map((f, i) => chip(f, i, 'removeFwd')).join('') + this.files.map((f, i) => chip(f, i, 'removeFile')).join('');
  }
  html(){ return this.editor.innerHTML + (this.quote ? `<div class="quoted">${this.quote}</div>` : ''); }
  data(){
    const init = this.init;
    return {to: this.fields.to.values(), cc: this.fields.cc.values(), bcc: this.fields.bcc.values(), subject: this.subject.value, html: this.html(),
            attachments: this.files.filter(f => f.data !== null).map(({name, type, data}) => ({name, type, data})),
            in_reply_to: init.in_reply_to || '', references: init.references || '', reply_to_id: init.reply_to_id || '',
            forward: init.forward || '', forward_parts: this.forwardParts.map(p => p.part), draft_uid: this.draftUid, theme: this.theme};
  }
  empty(){ const d = this.data(); return !d.to.length && !d.cc.length && !d.subject.trim() && !this.editor.textContent.trim() && !d.attachments.length; }
  changed(){
    this.dirty = true;
    clearTimeout(this.timer);
    this.timer = setTimeout(() => this.save(), 2500);
  }
  state(text){ $('.state', this.el).textContent = text; }
  async save(){
    if(!this.dirty || this.empty() || this.files.some(f => f.data === null)) return;
    this.dirty = false;
    this.state('Записване…');
    try{
      const {draft_uid} = await post('/api/draft', this.data());
      this.draftUid = draft_uid;
      this.state('Записано в Чернови');
      if(S.folder === 'Drafts') loadList({quiet: true});
    }catch(error){
      this.dirty = true;
      this.state('Не се записа');
    }
  }
  async close(){
    clearTimeout(this.timer);
    composers.delete(this);
    this.el.classList.add('closing');
    setTimeout(() => this.el.remove(), 300);
    if(!this.empty() && (this.dirty || !this.draftUid)){
      this.dirty = true;
      await this.save();
      toast('Записано в Чернови', {iconName: 'draft'});
      loadFolders();
    }
  }
  async discard(){
    clearTimeout(this.timer);
    composers.delete(this);
    this.el.classList.add('closing');
    setTimeout(() => this.el.remove(), 300);
    if(this.draftUid){ await post('/api/delete', {ids: [`Drafts/${this.draftUid}`]}).catch(() => {}); loadFolders(); if(S.folder === 'Drafts') loadList({quiet: true}); }
    toast('Писмото е изхвърлено', {iconName: 'trash'});
  }
  async send(){
    for(const f of Object.values(this.fields)) f.commit();
    const d = this.data();
    if(!d.to.length && !d.cc.length && !d.bcc.length){
      toast('Добавете поне един получател.', {kind: 'bad', iconName: 'send'});
      this.fields.to.focus();
      return;
    }
    const лоши = [...d.to, ...d.cc, ...d.bcc].filter(a => !EMAIL.test(parseAddress(a)?.address || ''));
    if(лоши.length){ toast(`„${лоши[0]}“ не е имейл адрес.`, {kind: 'bad', iconName: 'send'}); return; }
    if(this.files.some(f => f.data === null)){ toast('Файловете още се зареждат — момент.', {iconName: 'clip'}); return; }
    clearTimeout(this.timer);
    composers.delete(this);
    this.el.classList.add('sending');
    setTimeout(() => this.el.remove(), 560);
    const reopen = () => new Composer({...this.init, title: this.init.title, to: d.to.map(parseAddress), cc: d.cc.map(parseAddress), bcc: d.bcc.map(parseAddress),
                                       subject: d.subject, html: this.editor.innerHTML, quote: this.quote, signature: this.signature, theme: this.theme, draft_uid: this.draftUid,
                                       forward_parts: this.forwardParts, files: this.files});
    let отменено = false;
    const t = toast('Изпращане…', {iconName: 'send', ms: UNDO_MS, action: {label: 'Отмени', run: () => { отменено = true; reopen(); }}});
    await sleep(UNDO_MS);
    if(отменено) return;
    t.close();
    try{
      const r = await post('/api/send', d);
      toast('Писмото е изпратено', {kind: 'ok', iconName: 'check', action: {label: 'Виж го', run: () => go('Sent', r.id)}});
      loadFolders();
      if(['Sent', 'Drafts'].includes(S.folder) || (S.open && d.reply_to_id === S.open)) loadList({quiet: true, fresh: true});
      S.contacts = null;
    }catch(error){
      toast(error.message, {kind: 'bad', iconName: 'spam', ms: 9000});
      reopen();
    }
  }
}

/* Полето с хората: всеки адрес е „чип“; подсказки от писаните и получените. */
class PeopleField {
  constructor(host, initial, onChange){
    this.host = host;
    this.list = initial.filter(Boolean).map(p => typeof p === 'string' ? parseAddress(p) : p).filter(Boolean);
    this.onChange = onChange;
    this.input = document.createElement('input');
    this.input.type = 'text';
    this.input.autocomplete = 'off';
    this.input.spellcheck = false;
    this.input.setAttribute('aria-autocomplete', 'list');
    this.render();
    this.input.addEventListener('keydown', e => this.key(e));
    this.input.addEventListener('input', () => this.suggest());
    this.input.addEventListener('blur', () => setTimeout(() => { this.commit(); this.hide(); }, 150));
    this.input.addEventListener('paste', e => {
      const text = e.clipboardData.getData('text');
      if(/[,;\n]/.test(text)){ e.preventDefault(); text.split(/[,;\n]+/).forEach(t => this.add(t)); }
    });
    host.addEventListener('click', e => {
      const x = e.target.closest('[data-remove]');
      if(x){ this.list.splice(+x.dataset.remove, 1); this.render(); this.onChange(); }
      this.input.focus();
    });
  }
  render(){
    this.host.innerHTML = this.list.map((p, i) => `<span class="person${EMAIL.test(p.address) ? '' : ' bad'}" title="${esc(p.address)}">${avatar(p)}${esc(p.name || p.address)}
      <button type="button" data-remove="${i}" aria-label="Махни ${esc(p.address)}">${icon('x')}</button></span>`).join('');
    this.host.append(this.input);
  }
  focus(){ this.input.focus(); }
  values(){ return this.list.map(formatPerson); }
  add(text){
    const p = parseAddress(text);
    if(!p || this.list.some(x => x.address.toLowerCase() === p.address.toLowerCase())) return;
    this.list.push(p);
    this.render();
    this.onChange();
    this.input.focus();
  }
  commit(){ if(this.input.value.trim()){ this.add(this.input.value); this.input.value = ''; } }
  key(e){
    const items = $$('li', this.box || document.createElement('ul'));
    if(this.box && ['ArrowDown', 'ArrowUp'].includes(e.key)){
      e.preventDefault();
      this.active = (this.active + (e.key === 'ArrowDown' ? 1 : -1) + items.length) % items.length;
      items.forEach((li, i) => li.classList.toggle('on', i === this.active));
      return;
    }
    if(['Enter', 'Tab', ',', ';'].includes(e.key) && (this.input.value.trim() || this.box)){
      if(e.key !== 'Tab' || this.input.value.trim()) e.preventDefault();
      const pick = this.box && items[this.active];
      if(pick){ this.add(pick.dataset.value); }
      else this.commit();
      this.input.value = '';
      this.hide();
    }else if(e.key === 'Backspace' && !this.input.value && this.list.length){
      this.list.pop();
      this.render();
      this.onChange();
      this.input.focus();
    }else if(e.key === 'Escape' && this.box){ e.stopPropagation(); this.hide(); }
  }
  async suggest(){
    const q = this.input.value.trim().toLowerCase();
    if(!q){ this.hide(); return; }
    const found = (await contacts()).filter(c => (c.address.includes(q) || c.name.toLowerCase().includes(q)) && !this.list.some(p => p.address === c.address)).slice(0, 6);
    this.hide();
    if(!found.length || this.input.value.trim().toLowerCase() !== q) return;
    this.active = 0;
    this.box = document.createElement('ul');
    this.box.className = 'suggest';
    this.box.setAttribute('role', 'listbox');
    this.box.innerHTML = found.map((c, i) => `<li role="option" class="${i ? '' : 'on'}" data-value="${esc(formatPerson(c))}">${avatar(c)}<div>${esc(c.name || c.address)}${c.name ? `<small>${esc(c.address)}</small>` : ''}</div></li>`).join('');
    this.box.addEventListener('mousedown', e => { const li = e.target.closest('li'); if(li){ e.preventDefault(); this.add(li.dataset.value); this.input.value = ''; this.hide(); } });
    this.host.append(this.box);
  }
  hide(){ this.box?.remove(); this.box = null; }
}

async function openDraft(id){
  try{
    const d = await api(`/api/message?id=${encodeURIComponent(id)}`);
    for(const c of composers) if(c.draftUid === d.uid){ c.el.classList.remove('min'); c.focusEditor(); return; }
    new Composer({title: d.subject || 'Чернова', to: d.to, cc: d.cc, bcc: d.bcc, subject: d.subject, html: d.html, draft_uid: d.uid, focus: 'editor',
                  theme: d.theme, signature: S.me?.signature || ''});
  }catch(error){ toast(error.message, {kind: 'bad', iconName: 'spam'}); }
}
function compose(kind = 'new'){
  const sig = S.me?.signature || '';
  const d = S.msg;
  if(kind === 'new' || !d) return new Composer({signature: sig});
  const мен = (S.me?.address || '').toLowerCase();
  const не_аз = p => p.address.toLowerCase() !== мен;
  const тема = d.subject || '';
  const цитат = `<br><div>${quoteHead(d)}</div><blockquote>${d.html}</blockquote>`;
  if(kind === 'forward'){
    const глава = `<div>---------- Препратено писмо ----------<br>От: ${esc(nameOf(d.from))} &lt;${esc(d.from.address)}&gt;<br>Дата: ${esc(longDate(d.date))}<br>` +
                  `Тема: ${esc(тема)}<br>До: ${esc(d.to.map(formatPerson).join(', '))}</div><br>`;
    return new Composer({title: 'Препращане: ' + тема, subject: /^fwd?:/i.test(тема) ? тема : 'Fwd: ' + тема, html: `<br><br>${глава}${d.html}`,
                         signature: sig, sigAt: 'start',
                         forward: d.id, forward_parts: d.attachments.map(a => ({part: a.part, name: a.name, size: a.size}))});
  }
  const до = d.reply_to.length ? d.reply_to : [d.from];
  const всички = kind === 'replyAll';
  return new Composer({title: 'Отговор: ' + тема, focus: 'editor',
    to: (folderOf(d.id) === 'Sent' ? d.to : до), cc: всички ? [...d.to, ...d.cc].filter(не_аз).filter(p => !до.some(x => x.address === p.address)) : [],
    subject: /^re:/i.test(тема) ? тема : 'Re: ' + тема, html: '', signature: sig, quote: цитат,
    in_reply_to: d.message_id, references: `${d.references} ${d.message_id}`.trim(), reply_to_id: d.id});
}

/* --- навигация ---------------------------------------------------------------------- */
function go(folder, id = null, replace = false){
  const hash = `#/${folder}${id ? '/' + id : ''}`;
  if(location.hash === hash) return route();
  replace ? history.replaceState(null, '', hash) : history.pushState(null, '', hash);
  route();
}
async function route(){
  const [, folder = 'INBOX', папка, uid] = location.hash.split('/');
  const known = !S.folders.length || S.folders.some(f => f.id === folder);
  const f = known ? folder : 'INBOX';
  if(f !== S.folder){
    Object.assign(S, {folder: f, page: 0, only: '', sel: new Set(), cursor: -1});
    renderFolders();
    closeMessage();
    await loadList();
  }
  if(папка && uid && /^\d+$/.test(uid)) openMessage(`${папка}/${uid}`);
  else if(S.open) closeMessage();
  $('#rail').classList.remove('open');
  document.body.classList.remove('drawer');
  $('.scrim')?.remove();
}
addEventListener('popstate', route);

/* --- събитията ---------------------------------------------------------------------- */
$('#folders').addEventListener('click', event => {
  const b = event.target.closest('[data-folder]');
  if(!b) return;
  if(b.dataset.folder === S.folder){ S.page = 0; S.q = ''; $('#q').value = ''; closeMessage(); history.pushState(null, '', `#/${S.folder}`); loadList(); }
  else go(b.dataset.folder);
});
$('#chips').addEventListener('click', event => {
  const b = event.target.closest('[data-only]');
  if(!b || b.dataset.only === S.only) return;
  S.only = b.dataset.only; S.page = 0;
  loadList();
});
document.addEventListener('click', event => {
  const t = event.target.closest('[data-act]');
  if(!t || t.closest('.cw')) return;
  const a = t.dataset.act, row = t.closest('.row');
  if(row && a !== 'check') event.stopPropagation();
  switch(a){
    case 'check': { event.stopPropagation(); const id = row.dataset.id; S.sel.has(id) ? S.sel.delete(id) : S.sel.add(id); renderList(); break; }
    case 'all': S.sel = S.list.every(m => S.sel.has(m.id)) ? new Set() : new Set(S.list.map(m => m.id)); renderList(); break;
    case 'clearSel': S.sel.clear(); renderList(); break;
    case 'star': toggleStar(row.dataset.id, t); break;
    case 'starOpen': toggleStar(S.open, t); break;
    case 'prev': S.page--; loadList(); $('#list').scrollTop = 0; break;
    case 'next': S.page++; loadList(); $('#list').scrollTop = 0; break;
    case 'retry': loadList(); break;
    case 'clearSearch': S.q = ''; $('#q').value = ''; S.page = 0; loadList(); break;
    case 'empty': emptyFolder(); break;
    case 'back': phone.matches && history.length > 1 ? history.back() : go(S.folder); break;
    case 'newer': stepMessage(-1); break;
    case 'older': stepMessage(1); break;
    case 'images': S.images.add(S.open); openMessage(S.open); break;
    case 'reply': case 'replyAll': case 'forward': compose(a); break;
    default: if(['archive', 'spam', 'notspam', 'restore', 'delete', 'read', 'unread'].includes(a)) act(a, row?.dataset.id || null);
  }
});
$('#list').addEventListener('click', event => {
  const row = event.target.closest('.row');
  if(!row || event.target.closest('button')) return;
  if(S.sel.size && phone.matches){ const id = row.dataset.id; S.sel.has(id) ? S.sel.delete(id) : S.sel.add(id); renderList(); return; }
  go(S.folder, row.dataset.id);
});
async function emptyFolder(){
  const f = currentFolder();
  if(!confirm(`Да изтрия ли завинаги всички писма в „${f.name}“?`)) return;
  try{ await post('/api/empty', {folder: f.id}); toast(`${f.name} — изпразнено`, {iconName: 'trash'}); loadList(); loadFolders(); }
  catch(error){ toast(error.message, {kind: 'bad', iconName: 'spam'}); }
}

/* влачене на писма към папка */
$('#list').addEventListener('dragstart', event => {
  const row = event.target.closest('.row');
  if(!row) return;
  const ids = S.sel.has(row.dataset.id) ? [...S.sel] : [row.dataset.id];
  event.dataTransfer.setData('application/x-dometria-mail', JSON.stringify(ids));
  event.dataTransfer.effectAllowed = 'move';
  const ghost = document.createElement('div');
  ghost.className = 'toast';
  ghost.style.cssText = 'position:fixed;top:-100px;left:-100px';
  ghost.innerHTML = `${icon('unread')}<span>${ids.length > 1 ? `${ids.length} писма` : esc(S.list.find(m => m.id === ids[0])?.subject || 'Писмо')}</span>`;
  document.body.append(ghost);
  event.dataTransfer.setDragImage(ghost, 20, 20);
  setTimeout(() => ghost.remove());
});
$('#folders').addEventListener('dragover', event => {
  const f = event.target.closest('[data-folder]');
  if(!f || !event.dataTransfer.types.includes('application/x-dometria-mail') || ['Starred', 'Drafts', 'Sent'].includes(f.dataset.folder)) return;
  event.preventDefault();
  $$('.folder.drop').forEach(x => x !== f && x.classList.remove('drop'));
  f.classList.add('drop');
});
$('#folders').addEventListener('dragleave', event => event.target.closest?.('[data-folder]')?.classList.remove('drop'));
$('#folders').addEventListener('drop', async event => {
  const f = event.target.closest('[data-folder]');
  $$('.folder.drop').forEach(x => x.classList.remove('drop'));
  if(!f) return;
  event.preventDefault();
  const ids = JSON.parse(event.dataTransfer.getData('application/x-dometria-mail') || '[]');
  if(!ids.length || folderOf(ids[0]) === f.dataset.folder) return;
  removeRows(ids);
  try{
    const {moved} = f.dataset.folder === 'Trash' ? await post('/api/delete', {ids}) : await post('/api/move', {ids, to: f.dataset.folder});
    toast(`Преместено в „${S.folders.find(x => x.id === f.dataset.folder)?.name}“`, {iconName: 'archive', action: moved?.length ? {label: 'Отмени', run: () => undoMove(moved, folderOf(ids[0]))} : null});
    loadFolders();
  }catch(error){ toast(error.message, {kind: 'bad', iconName: 'spam'}); loadList({quiet: true}); }
});

/* плъзгане на ред на телефона: наляво — архив, надясно — прочетено/непрочетено */
let swipe = null;
$('#list').addEventListener('pointerdown', event => {
  const row = event.target.closest('.row');
  if(!row || event.pointerType !== 'touch' || event.target.closest('button')) return;
  swipe = {row, x: event.clientX, y: event.clientY, dx: 0, on: false, timer: setTimeout(() => {      // задържане — избиране
    if(swipe && !swipe.on){ navigator.vibrate?.(12); S.sel.add(row.dataset.id); renderList(); swipe = null; }
  }, 520)};
});
$('#list').addEventListener('pointermove', event => {
  if(!swipe) return;
  const dx = event.clientX - swipe.x, dy = event.clientY - swipe.y;
  if(!swipe.on){
    if(Math.abs(dy) > 10){ clearTimeout(swipe.timer); swipe = null; return; }
    if(Math.abs(dx) < 12) return;
    swipe.on = true;
    clearTimeout(swipe.timer);
    swipe.row.classList.add('swiping');
    swipe.row.insertAdjacentHTML('afterbegin', '<div class="swipe"></div>');
  }
  swipe.dx = dx;
  const m = S.list.find(x => x.id === swipe.row.dataset.id);
  const bg = $('.swipe', swipe.row);
  const вляво = dx < 0;
  bg.style.background = вляво ? 'linear-gradient(90deg,transparent,#2f9d68)' : 'linear-gradient(90deg,#274aff,transparent)';
  bg.innerHTML = вляво ? `<span></span><span style="display:flex;gap:8px;align-items:center">Архив ${icon('archive')}</span>`
                       : `<span style="display:flex;gap:8px;align-items:center">${icon(m?.seen ? 'unread' : 'read')} ${m?.seen ? 'Непрочетено' : 'Прочетено'}</span><span></span>`;
  bg.style.opacity = Math.min(1, Math.abs(dx) / 90);
  swipe.row.style.transform = `translateX(${dx}px)`;
});
const endSwipe = () => {
  if(!swipe) return;
  clearTimeout(swipe.timer);
  const {row, dx, on} = swipe;
  swipe = null;
  if(!on) return;
  row.classList.remove('swiping');
  if(Math.abs(dx) > 90){
    const m = S.list.find(x => x.id === row.dataset.id);
    if(dx < 0 && ['inbox', 'starred'].includes(currentFolder().role)){
      row.style.transform = 'translateX(-110%)';
      return act('archive', row.dataset.id);
    }
    if(dx > 0) act(m?.seen ? 'unread' : 'read', row.dataset.id);
  }
  row.style.transform = '';
  setTimeout(() => $('.swipe', row)?.remove(), 300);
};
$('#list').addEventListener('pointerup', endSwipe);
$('#list').addEventListener('pointercancel', endSwipe);
$('#list').addEventListener('scroll', () => $('#fab').classList.toggle('tight', $('#list').scrollTop > 60), {passive: true});

/* търсене */
$('#searchForm').addEventListener('submit', event => {
  event.preventDefault();
  S.q = $('#q').value.trim();
  S.page = 0;
  closeMessage();
  loadList();
  $('#q').blur();
});

/* горе вдясно, бутоните */
$('#compose').addEventListener('click', () => compose());
$('#fab').addEventListener('click', () => compose());
$('#refreshBtn').addEventListener('click', event => {
  const svg = event.currentTarget.querySelector('svg');
  svg.animate([{transform: 'rotate(0)'}, {transform: 'rotate(360deg)'}], {duration: 600, easing: 'cubic-bezier(.2,.8,.2,1)'});
  loadList({quiet: true, fresh: true});
  loadFolders();
});
$('#menuBtn').addEventListener('click', () => {
  $('#rail').classList.add('open');
  document.body.classList.add('drawer');
  const scrim = document.createElement('div');
  scrim.className = 'scrim';
  scrim.addEventListener('click', () => { $('#rail').classList.remove('open'); document.body.classList.remove('drawer'); scrim.remove(); });
  $('#app').append(scrim);                        // в същия слой като чекмеджето — под него
});
$$('[data-open]').forEach(b => b.addEventListener('click', () => openDialog(b.dataset.open)));
$$('[data-close]').forEach(b => b.addEventListener('click', () => b.closest('dialog').close()));
$('#meBtn').addEventListener('click', event => {
  event.stopPropagation();
  if($('.menu')) return $('.menu').remove();
  const r = event.currentTarget.getBoundingClientRect();
  const menu = document.createElement('div');
  menu.className = 'menu';
  menu.style.cssText = `top:${r.bottom + 8}px;right:${innerWidth - r.right}px`;
  menu.innerHTML = `<div class="who"><b>${esc(S.me?.email || '')}</b><small>Поща ${esc(S.me?.address || '')}</small></div>
    <button type="button" data-menu="settings">${icon('settings')}Настройки</button>
    <button type="button" data-menu="help">${icon('keyboard')}Клавиши</button>
    <button type="button" data-menu="logout">${icon('logout')}Изход</button>`;
  menu.addEventListener('click', async e => {
    const b = e.target.closest('[data-menu]');
    if(!b) return;
    menu.remove();
    if(b.dataset.menu === 'logout'){ await post('/api/logout', {}).catch(() => {}); location.replace('/login'); }
    else openDialog(b.dataset.menu);
  });
  document.body.append(menu);
  setTimeout(() => addEventListener('click', () => menu.remove(), {once: true}));
});
function openDialog(name){
  const dlg = $('#' + name);
  if(name === 'settings'){
    $('#setName').value = S.me?.name || '';
    $('#setSig').innerHTML = S.me?.signature || '';
    $('#setNotify').checked = localStorage.getItem('mail-notify') === '1' && window.Notification?.permission === 'granted';
    $('#setTheme').innerHTML = themeCards(S.me?.theme || 'dometria', 'data-default-theme');
  }
  dlg.showModal();
}
$('#settings').addEventListener('close', async () => {
  if($('#settings').returnValue !== 'save') return;
  const want = $('#setNotify').checked;
  if(want && window.Notification && Notification.permission !== 'granted') await Notification.requestPermission();
  localStorage.setItem('mail-notify', want && window.Notification?.permission === 'granted' ? '1' : '0');
  try{
    const тема = $('#setTheme .tcard.on')?.dataset.defaultTheme || S.me?.theme;
    const saved = await post('/api/settings', {name: $('#setName').value, signature: $('#setSig').innerHTML, theme: тема});
    Object.assign(S.me, saved);
    toast('Настройките са запазени');
  }catch(error){ toast(error.message, {kind: 'bad', iconName: 'spam'}); }
});
$$('[data-icon]').forEach(b => { b.innerHTML = icon(b.dataset.icon); });
$('#setTheme').addEventListener('click', event => {
  const b = event.target.closest('[data-default-theme]');
  if(!b) return;
  $$('#setTheme .tcard').forEach(c => { c.classList.toggle('on', c === b); c.setAttribute('aria-checked', String(c === b)); });
});

/* клавиши, като в Gmail */
let gPending = false;
document.addEventListener('keydown', event => {
  if(event.target.closest('input, textarea, [contenteditable="true"]')){
    if(event.key === 'Escape' && event.target.id === 'q'){ event.target.blur(); }
    return;
  }
  if(event.ctrlKey || event.metaKey || event.altKey || $('dialog[open]')) return;
  const k = event.key;
  if(k === 'Enter' && event.target.closest('button, a')) return;
  if(gPending){
    gPending = false;
    const цел = {i: 'INBOX', s: 'Starred', t: 'Sent', d: 'Drafts', a: 'Archive'}[k.toLowerCase()];
    if(цел){ event.preventDefault(); go(цел); }
    return;
  }
  const keys = {
    c: () => compose(), '/': () => $('#q').focus(), '?': () => openDialog('help'), g: () => { gPending = true; setTimeout(() => { gPending = false; }, 1200); },
    j: () => (S.open ? stepMessage(1) : moveCursor(1)), k: () => (S.open ? stepMessage(-1) : moveCursor(-1)),
    o: () => S.list[S.cursor] && go(S.folder, S.list[S.cursor].id), Enter: () => S.list[S.cursor] && go(S.folder, S.list[S.cursor].id),
    u: () => S.open && go(S.folder), Escape: () => (S.sel.size ? (S.sel.clear(), renderList()) : S.open && go(S.folder)),
    e: () => act(currentFolder().role === 'archive' ? 'restore' : 'archive'), '#': () => act('delete'), '!': () => act('spam'),
    r: () => S.msg && compose('reply'), a: () => S.msg && compose('replyAll'), f: () => S.msg && compose('forward'),
    s: () => { const id = S.open || S.list[S.cursor]?.id; if(id) toggleStar(id, rowOf(id)?.querySelector('.star')); },
    x: () => { const m = S.list[S.cursor]; if(m){ S.sel.has(m.id) ? S.sel.delete(m.id) : S.sel.add(m.id); renderList(); } },
    I: () => act('read'), U: () => act('unread'),
  };
  if(keys[k]){ event.preventDefault(); keys[k](); }
});
function moveCursor(dir){
  if(!S.list.length) return;
  S.cursor = Math.max(0, Math.min(S.list.length - 1, S.cursor + dir));
  markCursor(true);
}

/* нови писма — проверка на 25 секунди и когато прозорецът се върне */
async function poll(){
  try{
    const p = await api('/api/poll');
    if(S.last && p.last > S.last){
      loadFolders();
      if(S.folder === 'INBOX' && !S.q && !S.page){
        await loadList({quiet: true, fresh: true});
        const нов = S.list[0];
        if(нов && !нов.seen){
          toast(`Ново писмо от ${nameOf(нов.from)}`, {iconName: 'bell', action: {label: 'Отвори', run: () => go('INBOX', нов.id)}});
          if(document.hidden && localStorage.getItem('mail-notify') === '1' && window.Notification?.permission === 'granted'){
            const n = new Notification(nameOf(нов.from), {body: нов.subject || нов.snippet, icon: '/favicon.svg', tag: нов.id});
            n.onclick = () => { focus(); go('INBOX', нов.id); n.close(); };
          }
        }
      }else{
        toast('Ново писмо във входящи', {iconName: 'bell', action: {label: 'Покажи', run: () => go('INBOX')}});
      }
    }
    S.last = p.last;
    setState(true);
  }catch(error){ if(error.status >= 500) setState(false, error.message); }
}
setInterval(poll, 25000);
document.addEventListener('visibilitychange', () => { if(!document.hidden) poll(); });
addEventListener('resize', () => requestAnimationFrame(movePill));
addEventListener('beforeunload', event => {
  if([...composers].some(c => c.dirty && !c.empty())){ composers.forEach(c => c.save()); event.preventDefault(); }
});

/* --- начало ------------------------------------------------------------------------ */
$('#compose').innerHTML = `${icon('pen')}<span>Ново писмо</span>`;
$('#fab').innerHTML = `${icon('pen')}<span>Ново</span>`;
$('#menuBtn').innerHTML = icon('menu');
$('#searchIcon').outerHTML = icon('search');
$('#refreshBtn').innerHTML = icon('refresh');
$$('.top-actions [data-open="help"]').forEach(b => { b.innerHTML = icon('keyboard'); });
$$('[data-open="settings"]').forEach(b => { b.innerHTML = icon('settings'); });

(async function start(){
  const [, folder] = location.hash.split('/');
  S.folder = folder || 'INBOX';
  skeleton();
  try{
    S.me = await api('/api/me');
    $('#meAv').textContent = (S.me.email || 'D')[0].toUpperCase();
    $('#meAv').style.setProperty('--h', hue(S.me.email));
    $('#box').textContent = S.me.address;
    if(!S.me.configured){
      setState(false, 'Пощата не е свързана с кутията');
      $('#welcomeTitle').textContent = 'Пощата още не е свързана';
      $('#welcomeText').innerHTML = 'На сървъра пуснете <kbd>deploy/mail-keys.sh</kbd> — пита паролата на кутията ' + esc(S.me.address) + ' и я записва.';
    }
  }catch{ /* 401 пренасочва към входа */ }
  await loadFolders();
  if(!S.folders.some(f => f.id === S.folder)) S.folder = 'INBOX';
  renderFolders();
  await loadList();
  route();
  poll();
})();

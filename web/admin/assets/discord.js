/* Раздел „Discord“ — съобщения от името на бота (core/admin_discord.py → ботът).
   Вляво се съставя, вдясно е прегледът — както ще изглежда в Discord: текстът с
   Discord markdown (# заглавия, **удебелено**, списъци, цитати, код, спойлери,
   споменавания), картите, файловете, анкетата, бутоните и менютата. Отдолу —
   пратеното от панела: отвори, редактирай, прати пак, изтрий. */

const MAX_FILES = 10, MAX_BYTES = 10 * 1024 * 1024;
const COLORS = ['#2f5bff', '#3e4a35', '#eeeae1', '#5865f2', '#57f287', '#fee75c', '#eb459e', '#ed4245', '#ffffff', '#23272a'];
const STYLES = { primary: 'Синьо', secondary: 'Сиво', success: 'Зелено', danger: 'Червено' };
const DURATIONS = [[1, '1 час'], [4, '4 часа'], [8, '8 часа'], [24, '1 ден'], [72, '3 дни'], [168, '1 седмица'], [336, '2 седмици']];
const DRAFT = 'dm-admin-discord-draft';

const blank = () => ({ channel: '', content: '', embeds: [], components: [], poll: null, files: [],
  mentions: { everyone: false, roles: false, users: true }, silent: false });
const blankEmbed = () => ({ color: '#2f5bff', title: '', url: '', description: '', author: { name: '', icon_url: '' },
  fields: [], image: { url: '' }, thumbnail: { url: '' }, footer: { text: '', icon_url: '' }, timestamp: false, open: true });

export function renderDiscord(view, h) {
  const { $, $$, api, post, esc, toast, confirmBox, busy } = h;
  let meta = null, state = blank(), editing = null, posts = [];
  try { const d = JSON.parse(localStorage.getItem(DRAFT) || 'null'); if (d) state = { ...blank(), ...d, files: [] }; } catch { /* без чернова */ }
  const saveDraft = () => { try { if (!editing) localStorage.setItem(DRAFT, JSON.stringify({ ...state, files: [] })); } catch { /* пълно/забранено */ } };

  view.innerHTML = `<div class="dc-grid">
    <div class="dc-compose" id="dc-compose"><div class="card"><p class="dc-muted">Зареждам каналите на сървъра…</p></div></div>
    <aside class="dc-side"><div class="dc-preview-head"><span>Преглед</span><small id="dc-where"></small></div>
      <div class="dc-preview" id="dc-preview"></div>
      <div class="dc-actions" id="dc-actions"></div></aside>
  </div>
  <div class="card dc-history"><h2>Пратени от панела <small id="dc-count"></small></h2><div id="dc-posts"><p class="dc-muted">…</p></div></div>`;

  /* ---------- данните ---------- */
  Promise.all([api('/api/discord/meta'), api('/api/discord/posts')]).then(([m, p]) => {
    meta = m; posts = p.posts;
    if (!state.channel || !meta.channels.some((c) => c.id === state.channel)) state.channel = meta.channels[0]?.id || '';
    compose(); preview(); history();
  }).catch((er) => {
    $('#dc-compose').innerHTML = `<div class="card"><h2>Ботът не отговаря</h2><p class="dc-muted">${esc(er.message)}</p>
      <p class="dc-muted">Ботът трябва да работи (tmux сесия „dometria“ на сървъра) и да е с новата версия.</p></div>`;
  });

  const roleById = (id) => meta?.roles.find((r) => r.id === id);
  const chanById = (id) => meta?.channels.find((c) => c.id === id);
  const assignable = () => (meta?.roles || []).filter((r) => r.assignable);

  /* ---------- съставянето ---------- */
  function channelOptions() {
    const groups = new Map();
    for (const c of meta.channels) { if (!groups.has(c.category)) groups.set(c.category, []); groups.get(c.category).push(c); }
    return [...groups].map(([cat, list]) => `<optgroup label="${esc(cat || 'Без категория')}">${list.map((c) =>
      `<option value="${c.id}" ${c.id === state.channel ? 'selected' : ''}>${c.announcement ? '📢' : '#'} ${esc(c.name)}</option>`).join('')}</optgroup>`).join('');
  }
  const roleOptions = (sel, onlyAssignable = true) => `<option value="">— роля —</option>` + (onlyAssignable ? assignable() : meta.roles)
    .map((r) => `<option value="${r.id}" ${r.id === sel ? 'selected' : ''}>@${esc(r.name)}</option>`).join('');

  const TOOLS = [
    ['h1', 'H1', 'Голямо заглавие (# )'], ['h2', 'H2', 'Средно заглавие (## )'], ['h3', 'H3', 'Малко заглавие (### )'], ['sub', '-#', 'Дребен текст (-# )'],
    ['b', '<b>B</b>', 'Удебелено (**)'], ['i', '<i>I</i>', 'Курсив (*)'], ['u', '<u>U</u>', 'Подчертано (__)'], ['s', '<s>S</s>', 'Зачертано (~~)'],
    ['code', '&lt;/&gt;', 'Код (`)'], ['block', '{ }', 'Блок с код (```)'], ['quote', '❝', 'Цитат (> )'], ['ul', '•', 'Списък (- )'], ['ol', '1.', 'Номериран списък'],
    ['spoiler', '▒', 'Спойлер (||)'], ['link', '🔗', 'Връзка [текст](адрес)'], ['mention', '@', 'Споменаване'], ['emoji', '☺', 'Емоджи на сървъра'],
  ];
  const toolbar = (target) => `<div class="dc-tools" data-for="${target}">${TOOLS.map(([k, t, title]) =>
    `<button type="button" data-tool="${k}" title="${esc(title)}" aria-label="${esc(title)}">${t}</button>`).join('')}</div>`;

  function compose() {
    const s = state;
    $('#dc-compose').innerHTML = `
      ${editing ? `<div class="dc-editing">✎ Редактираш съобщение в <b>#${esc(editing.channel_name || '')}</b> <button type="button" class="btn small" data-act="cancel-edit">Откажи</button></div>` : ''}
      <section class="card"><h2>Къде</h2>
        <label class="dc-l">Канал<select id="dc-channel" ${editing ? 'disabled' : ''}>${channelOptions()}</select></label>
        <div class="dc-row dc-checks">
          <label><input type="checkbox" data-k="silent" ${s.silent ? 'checked' : ''} ${editing ? 'disabled' : ''}> Тихо (без известие)</label>
          <label><input type="checkbox" data-m="everyone" ${s.mentions.everyone ? 'checked' : ''}> Позволи @everyone / @here</label>
          <label><input type="checkbox" data-m="roles" ${s.mentions.roles ? 'checked' : ''}> Позволи споменаване на роли</label>
          <label><input type="checkbox" data-m="users" ${s.mentions.users !== false ? 'checked' : ''}> Позволи споменаване на хора</label>
        </div></section>
      <section class="card"><h2>Текст <small id="dc-len"></small></h2>
        ${toolbar('content')}
        <textarea id="dc-content" class="dc-text" rows="7" maxlength="2000" placeholder="Пиши тук. # Заглавие, **удебелено**, *курсив*, - списък, > цитат…">${esc(s.content)}</textarea>
      </section>
      <section class="card"><h2>Карти (embeds) <small>${s.embeds.length}/10</small></h2>
        <div id="dc-embeds">${s.embeds.map(embedEditor).join('')}</div>
        <button type="button" class="btn small" data-act="add-embed" ${s.embeds.length >= 10 ? 'disabled' : ''}>+ Карта</button></section>
      <section class="card"><h2>Бутони и менюта <small>${s.components.length}/5 реда</small></h2>
        <div id="dc-rows">${s.components.map(rowEditor).join('')}</div>
        <div class="dc-row"><button type="button" class="btn small" data-act="add-row" ${s.components.length >= 5 ? 'disabled' : ''}>+ Ред с бутони</button>
          <button type="button" class="btn small" data-act="add-select" ${s.components.length >= 5 ? 'disabled' : ''}>+ Меню с избори</button></div>
        <p class="dc-hint">Бутоните могат да водят към адрес, да дават/махат роля или да показват скрит отговор (вижда го само натисналият).
          Ролите на плановете (Free/Pro/Max) не се раздават оттук — те идват от верификацията.</p></section>
      <section class="card"><h2>Анкета <label class="dc-switch"><input type="checkbox" data-act="poll" ${s.poll ? 'checked' : ''} ${editing ? 'disabled' : ''}><span></span></label></h2>
        ${s.poll ? pollEditor() : `<p class="dc-hint">Истинска анкета на Discord — с гласуване и резултати. След пращане не се редактира.</p>`}</section>
      <section class="card"><h2>Файлове <small>${s.files.length}/10 · до 10 MB</small></h2>
        <div class="dc-files">${s.files.map((f, i) => `<span class="dc-file">${f.data ? (f.type?.startsWith('image/') ? '🖼' : '📄') : '☁'} ${esc(f.name)}
          ${f.data ? `<small>${Math.ceil((f.size || 0) / 1024)} KB</small>` : '<small>вече качен</small>'}<button type="button" data-act="rm-file" data-i="${i}" aria-label="Махни">×</button></span>`).join('')}</div>
        <label class="btn small dc-upload">+ Качи файлове<input type="file" id="dc-file" multiple hidden></label>
        ${editing ? '<p class="dc-hint">При редакция новите файлове заменят старите; без нови — старите остават.</p>' : ''}</section>`;
    bind();
  }

  function embedEditor(e, n) {
    const imgs = state.files.filter((f) => f.data && f.type?.startsWith('image/') || (!f.data && /\.(png|jpe?g|gif|webp)$/i.test(f.name)));
    const imgPick = (slot) => imgs.length ? `<select data-e="${n}" data-pick="${slot}"><option value="">или качен файл…</option>${imgs.map((f) =>
      `<option value="attachment://${esc(f.name)}" ${e[slot].url === 'attachment://' + f.name ? 'selected' : ''}>${esc(f.name)}</option>`).join('')}</select>` : '';
    return `<div class="dc-embed" style="--c:${esc(e.color || '#202225')}">
      <div class="dc-embed-head"><button type="button" class="dc-fold" data-act="fold" data-e="${n}">${e.open ? '▾' : '▸'} Карта ${n + 1}${e.title ? ' — ' + esc(e.title.slice(0, 40)) : ''}</button>
        <span class="dc-mini"><button type="button" data-act="up" data-e="${n}" title="Нагоре">↑</button><button type="button" data-act="down" data-e="${n}" title="Надолу">↓</button>
        <button type="button" data-act="dup" data-e="${n}" title="Копирай">⧉</button><button type="button" data-act="rm-embed" data-e="${n}" title="Махни">×</button></span></div>
      ${e.open ? `<div class="dc-embed-body">
        <div class="dc-row"><label class="dc-l">Цвят<span class="dc-colors"><input type="color" data-e="${n}" data-f="color" value="${esc(e.color || '#2f5bff')}">
          ${COLORS.map((c) => `<button type="button" class="dc-sw" style="background:${c}" data-act="color" data-e="${n}" data-c="${c}" title="${c}"></button>`).join('')}</span></label></div>
        <div class="dc-row"><label class="dc-l">Автор<input data-e="${n}" data-f="author.name" value="${esc(e.author.name)}" maxlength="256"></label>
          <label class="dc-l">Снимка на автора (адрес)<input data-e="${n}" data-f="author.icon_url" value="${esc(e.author.icon_url)}" placeholder="https://…"></label></div>
        <div class="dc-row"><label class="dc-l">Заглавие<input data-e="${n}" data-f="title" value="${esc(e.title)}" maxlength="256"></label>
          <label class="dc-l">Връзка на заглавието<input data-e="${n}" data-f="url" value="${esc(e.url)}" placeholder="https://…"></label></div>
        <label class="dc-l">Текст${toolbar('e' + n)}<textarea data-e="${n}" data-f="description" rows="4" maxlength="4096">${esc(e.description)}</textarea></label>
        <div class="dc-fields">${e.fields.map((f, k) => `<div class="dc-field"><input data-e="${n}" data-fi="${k}" data-ff="name" value="${esc(f.name)}" placeholder="Име на полето" maxlength="256">
          <textarea data-e="${n}" data-fi="${k}" data-ff="value" rows="2" placeholder="Текст" maxlength="1024">${esc(f.value)}</textarea>
          <label><input type="checkbox" data-e="${n}" data-fi="${k}" data-ff="inline" ${f.inline ? 'checked' : ''}> в ред</label>
          <button type="button" data-act="rm-field" data-e="${n}" data-fi="${k}" aria-label="Махни полето">×</button></div>`).join('')}
          <button type="button" class="btn small" data-act="add-field" data-e="${n}" ${e.fields.length >= 25 ? 'disabled' : ''}>+ Поле</button></div>
        <div class="dc-row"><label class="dc-l">Голяма снимка (адрес)<input data-e="${n}" data-f="image.url" value="${esc(e.image.url)}" placeholder="https://…">${imgPick('image')}</label>
          <label class="dc-l">Малка снимка вдясно<input data-e="${n}" data-f="thumbnail.url" value="${esc(e.thumbnail.url)}" placeholder="https://…">${imgPick('thumbnail')}</label></div>
        <div class="dc-row"><label class="dc-l">Долен ред<input data-e="${n}" data-f="footer.text" value="${esc(e.footer.text)}" maxlength="2048"></label>
          <label class="dc-l">Иконка на долния ред (адрес)<input data-e="${n}" data-f="footer.icon_url" value="${esc(e.footer.icon_url)}" placeholder="https://…"></label></div>
        <label class="dc-check"><input type="checkbox" data-e="${n}" data-f="timestamp" ${e.timestamp ? 'checked' : ''}> Час на пращане долу</label>
      </div>` : ''}</div>`;
  }

  function rowEditor(row, r) {
    const items = row.items;
    const head = `<div class="dc-embed-head"><span class="dc-rowname">${items[0]?.kind === 'select' ? 'Меню' : 'Ред с бутони'} ${r + 1}</span>
      <span class="dc-mini"><button type="button" data-act="row-up" data-r="${r}" title="Нагоре">↑</button><button type="button" data-act="row-down" data-r="${r}" title="Надолу">↓</button><button type="button" data-act="rm-row" data-r="${r}" title="Махни реда">×</button></span></div>`;
    if (items[0]?.kind === 'select') {
      const m = items[0];
      return `<div class="dc-comp">${head}
        <div class="dc-row"><label class="dc-l">Какво прави<select data-r="${r}" data-sf="mode"><option value="roles" ${m.mode === 'roles' ? 'selected' : ''}>Дава избраните роли</option><option value="reply" ${m.mode !== 'roles' ? 'selected' : ''}>Показва скрит отговор</option></select></label>
          <label class="dc-l">Подсказка<input data-r="${r}" data-sf="placeholder" value="${esc(m.placeholder)}" maxlength="150" placeholder="Избери…"></label></div>
        <div class="dc-row"><label class="dc-l">Най-малко избори<input type="number" min="0" max="25" data-r="${r}" data-sf="min" value="${m.min}"></label>
          <label class="dc-l">Най-много избори<input type="number" min="1" max="25" data-r="${r}" data-sf="max" value="${m.max}"></label></div>
        ${m.options.map((o, k) => `<div class="dc-opt"><input data-r="${r}" data-oi="${k}" data-of="emoji" value="${esc(o.emoji)}" placeholder="😀" class="dc-emo">
          <input data-r="${r}" data-oi="${k}" data-of="label" value="${esc(o.label)}" placeholder="Надпис" maxlength="100">
          <input data-r="${r}" data-oi="${k}" data-of="description" value="${esc(o.description)}" placeholder="Описание (по желание)" maxlength="100">
          ${m.mode === 'roles' ? `<select data-r="${r}" data-oi="${k}" data-of="role">${roleOptions(o.role)}</select>`
            : `<textarea data-r="${r}" data-oi="${k}" data-of="text" rows="2" placeholder="Отговорът при този избор" maxlength="2000">${esc(o.text)}</textarea>`}
          <button type="button" data-act="rm-opt" data-r="${r}" data-oi="${k}" aria-label="Махни избора">×</button></div>`).join('')}
        <button type="button" class="btn small" data-act="add-opt" data-r="${r}" ${m.options.length >= 25 ? 'disabled' : ''}>+ Избор</button></div>`;
    }
    return `<div class="dc-comp">${head}${items.map((b, k) => `<div class="dc-btn-ed">
        <div class="dc-row"><label class="dc-l">Вид<select data-r="${r}" data-bi="${k}" data-bf="kind">
          <option value="link" ${b.kind === 'link' ? 'selected' : ''}>Връзка</option><option value="role" ${b.kind === 'role' ? 'selected' : ''}>Роля (сложи/махни)</option><option value="reply" ${b.kind === 'reply' ? 'selected' : ''}>Скрит отговор</option></select></label>
          <label class="dc-l">Надпис<input data-r="${r}" data-bi="${k}" data-bf="label" value="${esc(b.label)}" maxlength="80"></label>
          <label class="dc-l dc-emo-l">Емоджи<input data-r="${r}" data-bi="${k}" data-bf="emoji" value="${esc(b.emoji)}" class="dc-emo" placeholder="😀"></label>
          ${b.kind !== 'link' ? `<label class="dc-l">Цвят<select data-r="${r}" data-bi="${k}" data-bf="style">${Object.entries(STYLES).map(([v, t]) => `<option value="${v}" ${b.style === v ? 'selected' : ''}>${t}</option>`).join('')}</select></label>` : ''}
          <button type="button" class="dc-x" data-act="rm-btn" data-r="${r}" data-bi="${k}" aria-label="Махни бутона">×</button></div>
        ${b.kind === 'link' ? `<label class="dc-l">Адрес<input data-r="${r}" data-bi="${k}" data-bf="url" value="${esc(b.url)}" placeholder="https://dometria.app"></label>`
          : b.kind === 'role' ? `<label class="dc-l">Роля<select data-r="${r}" data-bi="${k}" data-bf="role">${roleOptions(b.role)}</select></label>`
          : `<label class="dc-l">Отговорът (вижда го само натисналият)<textarea data-r="${r}" data-bi="${k}" data-bf="text" rows="2" maxlength="2000">${esc(b.text)}</textarea></label>`}
      </div>`).join('')}
      <button type="button" class="btn small" data-act="add-btn" data-r="${r}" ${items.length >= 5 ? 'disabled' : ''}>+ Бутон</button></div>`;
  }

  function pollEditor() {
    const p = state.poll;
    return `<label class="dc-l">Въпрос<input data-p="question" value="${esc(p.question)}" maxlength="300"></label>
      ${p.answers.map((a, k) => `<div class="dc-opt"><input data-pa="${k}" data-paf="emoji" value="${esc(a.emoji)}" placeholder="😀" class="dc-emo">
        <input data-pa="${k}" data-paf="text" value="${esc(a.text)}" placeholder="Отговор ${k + 1}" maxlength="55">
        <button type="button" data-act="rm-ans" data-k="${k}" aria-label="Махни отговора">×</button></div>`).join('')}
      <button type="button" class="btn small" data-act="add-ans" ${p.answers.length >= 10 ? 'disabled' : ''}>+ Отговор</button>
      <div class="dc-row"><label class="dc-l">Продължителност<select data-p="hours">${DURATIONS.map(([v, t]) => `<option value="${v}" ${p.hours === v ? 'selected' : ''}>${t}</option>`).join('')}</select></label>
        <label class="dc-check"><input type="checkbox" data-p="multi" ${p.multi ? 'checked' : ''}> Няколко отговора</label></div>`;
  }

  /* ---------- събитията ---------- */
  const setPath = (obj, pathStr, value) => { const ks = pathStr.split('.'); let o = obj; ks.slice(0, -1).forEach((k) => { o = o[k] ??= {}; }); o[ks.at(-1)] = value; };
  const changed = (rebuild = false) => { if (rebuild) compose(); preview(); saveDraft(); };

  function bind() {
    const root = $('#dc-compose');
    $('#dc-channel')?.addEventListener('change', (ev) => { state.channel = ev.target.value; changed(); });
    root.addEventListener('input', (ev) => {
      const t = ev.target, d = t.dataset, val = t.type === 'checkbox' ? t.checked : t.value;
      if (t.id === 'dc-content') state.content = val;
      else if (d.k) state[d.k] = val;
      else if (d.m) state.mentions[d.m] = val;
      else if (d.f && d.e !== undefined) setPath(state.embeds[+d.e], d.f, val);
      else if (d.ff) state.embeds[+d.e].fields[+d.fi][d.ff] = val;
      else if (d.pick) { state.embeds[+d.e][d.pick].url = val; return changed(true); }
      else if (d.sf) { const m = state.components[+d.r].items[0]; m[d.sf] = ['min', 'max'].includes(d.sf) ? Number(val) : val; if (d.sf === 'mode') return changed(true); }
      else if (d.of) state.components[+d.r].items[0].options[+d.oi][d.of] = val;
      else if (d.bf) { state.components[+d.r].items[+d.bi][d.bf] = val; if (d.bf === 'kind') return changed(true); }
      else if (d.p) state.poll[d.p] = d.p === 'hours' ? Number(val) : val;
      else if (d.paf) state.poll.answers[+d.pa][d.paf] = val;
      else return;
      if (d.f === 'color' || d.f === 'title') { const card = t.closest('.dc-embed'); if (card && d.f === 'color') card.style.setProperty('--c', val); }
      changed();
    });
    root.addEventListener('click', onClick);
    $('#dc-file')?.addEventListener('change', onFiles);
    $('#dc-content')?.addEventListener('input', length);
    length();
  }
  function length() { const n = state.content.length; const l = $('#dc-len'); if (l) { l.textContent = `${n}/2000`; l.classList.toggle('bad', n > 2000); } }

  function onClick(ev) {
    const b = ev.target.closest('button, [data-act]');
    if (!b) return;
    if (b.dataset.tool) return tool(b);
    const a = b.dataset.act, e = +b.dataset.e, r = +b.dataset.r;
    const s = state;
    const swap = (arr, i, j) => { if (j < 0 || j >= arr.length) return; [arr[i], arr[j]] = [arr[j], arr[i]]; };
    switch (a) {
      case 'cancel-edit': editing = null; state = blank(); state.channel = meta.channels[0]?.id || ''; return changed(true);
      case 'add-embed': s.embeds.push(blankEmbed()); break;
      case 'rm-embed': s.embeds.splice(e, 1); break;
      case 'dup': s.embeds.splice(e + 1, 0, structuredClone(s.embeds[e])); break;
      case 'up': swap(s.embeds, e, e - 1); break;
      case 'down': swap(s.embeds, e, e + 1); break;
      case 'fold': s.embeds[e].open = !s.embeds[e].open; break;
      case 'color': s.embeds[e].color = b.dataset.c; break;
      case 'add-field': s.embeds[e].fields.push({ name: '', value: '', inline: false }); break;
      case 'rm-field': s.embeds[e].fields.splice(+b.dataset.fi, 1); break;
      case 'add-row': s.components.push({ items: [{ kind: 'link', label: 'Отвори Dometria', url: 'https://dometria.app', emoji: '', style: 'primary' }] }); break;
      case 'add-select': s.components.push({ items: [{ kind: 'select', mode: 'roles', placeholder: '', min: 0, max: 1, options: [{ label: '', description: '', emoji: '', role: '', text: '' }] }] }); break;
      case 'rm-row': s.components.splice(r, 1); break;
      case 'row-up': swap(s.components, r, r - 1); break;
      case 'row-down': swap(s.components, r, r + 1); break;
      case 'add-btn': s.components[r].items.push({ kind: 'reply', label: '', emoji: '', style: 'secondary', text: '', url: '', role: '' }); break;
      case 'rm-btn': s.components[r].items.splice(+b.dataset.bi, 1); if (!s.components[r].items.length) s.components.splice(r, 1); break;
      case 'add-opt': s.components[r].items[0].options.push({ label: '', description: '', emoji: '', role: '', text: '' }); break;
      case 'rm-opt': s.components[r].items[0].options.splice(+b.dataset.oi, 1); break;
      case 'poll': s.poll = b.checked ? { question: '', answers: [{ text: '', emoji: '' }, { text: '', emoji: '' }], hours: 24, multi: false } : null; break;
      case 'add-ans': s.poll.answers.push({ text: '', emoji: '' }); break;
      case 'rm-ans': s.poll.answers.splice(+b.dataset.k, 1); break;
      case 'rm-file': s.files.splice(+b.dataset.i, 1); break;
      default: return;
    }
    changed(true);
  }

  /* лентата: обгражда маркираното или слага знак в началото на редовете */
  function tool(b) {
    const bar = b.closest('.dc-tools'), target = bar.dataset.for;
    const ta = target === 'content' ? $('#dc-content') : bar.parentElement.querySelector('textarea');
    const k = b.dataset.tool;
    if (k === 'mention' || k === 'emoji') return menu(b, ta, k);
    const { selectionStart: a, selectionEnd: z, value: v } = ta;
    const sel = v.slice(a, z);
    const wrap = { b: '**', i: '*', u: '__', s: '~~', code: '`', spoiler: '||' }[k];
    let out, caret;
    if (wrap) { out = v.slice(0, a) + wrap + (sel || 'текст') + wrap + v.slice(z); caret = [a + wrap.length, a + wrap.length + (sel || 'текст').length]; }
    else if (k === 'block') { const t = '```\n' + (sel || 'код') + '\n```'; out = v.slice(0, a) + t + v.slice(z); caret = [a + 4, a + 4 + (sel || 'код').length]; }
    else if (k === 'link') { const t = `[${sel || 'текст'}](https://)`; out = v.slice(0, a) + t + v.slice(z); caret = [a + t.length - 9, a + t.length - 1]; }
    else {
      const pre = { h1: '# ', h2: '## ', h3: '### ', sub: '-# ', quote: '> ', ul: '- ' }[k];
      const ls = v.lastIndexOf('\n', a - 1) + 1;
      const lines = v.slice(ls, z).split('\n');
      const done = lines.map((l, i) => (k === 'ol' ? `${i + 1}. ` : pre) + l.replace(/^(#{1,3} |-# |> |- |\d+\. )/, '')).join('\n');
      out = v.slice(0, ls) + done + v.slice(z); caret = [ls + done.length, ls + done.length];
    }
    ta.value = out; ta.focus(); ta.setSelectionRange(...caret);
    ta.dispatchEvent(new Event('input', { bubbles: true }));
  }
  function menu(b, ta, kind) {
    $('.dc-menu')?.remove();
    const list = kind === 'emoji'
      ? (meta.emojis.length ? meta.emojis.map((e) => [`<${e.animated ? 'a' : ''}:${e.name}:${e.id}>`, `<img src="${esc(e.url)}" alt=""> :${esc(e.name)}:`]) : [['', 'Сървърът няма свои емоджита — обикновените се пишат направо 🙂']])
      : [['@everyone', '@everyone'], ['@here', '@here'], ...meta.roles.map((r) => [`<@&${r.id}>`, `<span style="color:${esc(r.color || 'inherit')}">@${esc(r.name)}</span>`]),
        ...meta.channels.map((c) => [`<#${c.id}>`, `# ${esc(c.name)}`])];
    const m = document.createElement('div');
    m.className = 'dc-menu';
    m.innerHTML = list.map(([v, t]) => `<button type="button" data-v="${esc(v)}" ${v ? '' : 'disabled'}>${t}</button>`).join('');
    b.parentElement.append(m);
    const close = (ev) => { if (!m.contains(ev.target) && ev.target !== b) { m.remove(); removeEventListener('pointerdown', close, true); } };
    addEventListener('pointerdown', close, true);
    m.addEventListener('click', (ev) => {
      const v = ev.target.closest('[data-v]')?.dataset.v;
      if (!v) return;
      const { selectionStart: a, selectionEnd: z, value } = ta;
      ta.value = value.slice(0, a) + v + ' ' + value.slice(z);
      ta.focus(); ta.setSelectionRange(a + v.length + 1, a + v.length + 1);
      ta.dispatchEvent(new Event('input', { bubbles: true }));
      if (v.startsWith('@') && !state.mentions.everyone) toast('Внимание: за @everyone/@here включи „Позволи @everyone“ горе.', 'bad');
      if (v.startsWith('<@&') && !state.mentions.roles) toast('За да се уведоми ролята, включи „Позволи споменаване на роли“.', 'bad');
      m.remove();
    });
  }

  function onFiles(ev) {
    const files = [...ev.target.files];
    ev.target.value = '';
    let total = state.files.reduce((n, f) => n + (f.size || 0), 0);
    for (const f of files) {
      if (state.files.length >= MAX_FILES) { toast('Най-много 10 файла.', 'bad'); break; }
      if (total + f.size > MAX_BYTES) { toast(`„${f.name}“ не се побира — до 10 MB общо.`, 'bad'); continue; }
      total += f.size;
      const name = f.name.replace(/[^\w.-]+/g, '_').slice(0, 80) || 'file';
      const entry = { name, type: f.type, size: f.size, data: null, url: null };
      state.files.push(entry);
      const rd = new FileReader();
      rd.onload = () => { entry.url = rd.result; entry.data = String(rd.result).split(',')[1]; changed(true); };
      rd.readAsDataURL(f);
    }
    changed(true);
  }

  /* ---------- прегледът ---------- */
  function md(text, { inline = false } = {}) {
    if (!text) return '';
    const keep = [];
    const hold = (html) => `\u0000${keep.push(html) - 1}\u0000`;
    let t = String(text);
    // блоковете с код — както са
    t = t.replace(/```(?:[\w+-]*\n)?([\s\S]*?)```/g, (_, c) => hold(`<pre class="dcp-pre">${esc(c.replace(/\n$/, ''))}</pre>`));
    t = t.replace(/`([^`\n]+)`/g, (_, c) => hold(`<code class="dcp-code">${esc(c)}</code>`));
    t = t.replace(/<@&(\d+)>/g, (_, id) => { const r = roleById(id); return hold(`<span class="dcp-mention" ${r?.color ? `style="color:${esc(r.color)};background:${esc(r.color)}22"` : ''}>@${esc(r?.name || 'роля')}</span>`); });
    t = t.replace(/<#(\d+)>/g, (_, id) => hold(`<span class="dcp-mention"># ${esc(chanById(id)?.name || 'канал')}</span>`));
    t = t.replace(/<@!?(\d+)>/g, () => hold('<span class="dcp-mention">@човек</span>'));
    t = t.replace(/@(everyone|here)\b/g, (_, w) => hold(`<span class="dcp-mention">@${w}</span>`));
    t = t.replace(/<(a?):(\w{2,32}):(\d{5,25})>/g, (_, a, n, id) => hold(`<img class="dcp-emoji" src="https://cdn.discordapp.com/emojis/${id}.${a ? 'gif' : 'png'}?size=48" alt=":${esc(n)}:">`));
    t = t.replace(/<t:(\d+)(?::([tTdDfFR]))?>/g, (_, s) => hold(`<span class="dcp-time">${esc(new Date(s * 1000).toLocaleString('bg-BG'))}</span>`));
    t = t.replace(/\[([^\]\n]+)\]\((https?:\/\/[^\s)]+)\)/g, (_, label, url) => hold(`<a href="${esc(url)}" target="_blank" rel="noopener noreferrer">${inlineMd(esc(label))}</a>`));
    t = t.replace(/https?:\/\/[^\s<]+/g, (url) => hold(`<a href="${esc(url)}" target="_blank" rel="noopener noreferrer">${esc(url)}</a>`));
    t = esc(t);
    const html = inline ? inlineMd(t) : blocks(t);
    return html.replace(/\u0000(\d+)\u0000/g, (_, i) => keep[+i]);
  }
  function inlineMd(t) {
    return t
      .replace(/\|\|(.+?)\|\|/g, '<span class="dcp-spoiler" tabindex="0">$1</span>')
      .replace(/\*\*\*(.+?)\*\*\*/g, '<b><i>$1</i></b>')
      .replace(/\*\*(.+?)\*\*/g, '<b>$1</b>')
      .replace(/__(.+?)__/g, '<u>$1</u>')
      .replace(/(^|[^*\w])\*(?!\s)(.+?)\*(?!\w)/g, '$1<i>$2</i>')
      .replace(/(^|[^_\w])_(?!\s)(.+?)_(?!\w)/g, '$1<i>$2</i>')
      .replace(/~~(.+?)~~/g, '<s>$1</s>');
  }
  function blocks(t) {
    const lines = t.split('\n'), out = [];
    let list = null;
    const flush = () => { if (list) { out.push(`<${list.tag} class="dcp-list">${list.items.join('')}</${list.tag}>`); list = null; } };
    for (let i = 0; i < lines.length; i++) {
      const l = lines[i];
      let m;
      if (l.startsWith('&gt;&gt;&gt; ')) { flush(); out.push(`<blockquote class="dcp-quote">${[l.slice(13), ...lines.slice(i + 1)].map(inlineMd).join('<br>')}</blockquote>`); break; }
      if ((m = /^(#{1,3}) (.+)$/.exec(l))) { flush(); out.push(`<div class="dcp-h${m[1].length}">${inlineMd(m[2])}</div>`); continue; }
      if ((m = /^-# (.+)$/.exec(l))) { flush(); out.push(`<div class="dcp-sub">${inlineMd(m[1])}</div>`); continue; }
      if ((m = /^&gt; ?(.*)$/.exec(l))) { flush(); out.push(`<blockquote class="dcp-quote">${inlineMd(m[1]) || '&nbsp;'}</blockquote>`); continue; }
      if ((m = /^(\s*)[-*] (.+)$/.exec(l))) { if (!list || list.tag !== 'ul') { flush(); list = { tag: 'ul', items: [] }; } list.items.push(`<li${m[1].length >= 2 ? ' class="dcp-nested"' : ''}>${inlineMd(m[2])}</li>`); continue; }
      if ((m = /^(\d+)\. (.+)$/.exec(l))) { if (!list || list.tag !== 'ol') { flush(); list = { tag: 'ol', items: [] }; } list.items.push(`<li>${inlineMd(m[2])}</li>`); continue; }
      flush();
      out.push(l.trim() === '' ? '<div class="dcp-gap"></div>' : `<div>${inlineMd(l)}</div>`);
    }
    flush();
    return out.join('');
  }

  const fileUrl = (u) => { if (!u?.startsWith('attachment://')) return u; const f = state.files.find((x) => x.name === u.slice(13)); return f?.url || ''; };
  const img = (u, cls) => { const src = fileUrl(u); return src ? `<img class="${cls}" src="${esc(src)}" alt="" referrerpolicy="no-referrer">` : (u ? `<span class="${cls} dcp-imgph">снимка</span>` : ''); };

  function embedHtml(e) {
    const fields = e.fields.filter((f) => f.name || f.value);
    let row = 0;
    return `<div class="dcp-embed" style="--c:${esc(e.color || '#1e1f22')}"><div class="dcp-embed-main">
      ${e.author.name ? `<div class="dcp-author">${e.author.icon_url ? `<img src="${esc(e.author.icon_url)}" alt="">` : ''}${esc(e.author.name)}</div>` : ''}
      ${e.title ? `<div class="dcp-title">${e.url ? `<a href="${esc(e.url)}" target="_blank" rel="noopener noreferrer">${md(e.title, { inline: true })}</a>` : md(e.title, { inline: true })}</div>` : ''}
      ${e.description ? `<div class="dcp-desc">${md(e.description)}</div>` : ''}
      ${fields.length ? `<div class="dcp-fields">${fields.map((f) => {
        const span = f.inline ? (row = (row % 3) + 1, 'span 4') : (row = 0, '1 / -1');
        return `<div class="dcp-field" style="grid-column:${span}"><b>${md(f.name, { inline: true })}</b><div>${md(f.value)}</div></div>`;
      }).join('')}</div>` : ''}
      ${img(e.image.url, 'dcp-image')}
      ${e.footer.text || e.timestamp ? `<div class="dcp-footer">${e.footer.icon_url ? `<img src="${esc(e.footer.icon_url)}" alt="">` : ''}${esc(e.footer.text)}${e.footer.text && e.timestamp ? ' • ' : ''}${e.timestamp ? 'Днес в ' + new Date().toLocaleTimeString('bg-BG', { hour: '2-digit', minute: '2-digit' }) : ''}</div>` : ''}
      </div>${e.thumbnail.url ? img(e.thumbnail.url, 'dcp-thumb') : ''}</div>`;
  }
  const emo = (v) => { const m = /^<(a?):(\w+):(\d+)>$/.exec(v || ''); return m ? `<img class="dcp-emoji" src="https://cdn.discordapp.com/emojis/${m[3]}.${m[1] ? 'gif' : 'png'}?size=48" alt="">` : esc(v || ''); };
  function compsHtml() {
    return state.components.map((row) => {
      const it = row.items;
      if (it[0]?.kind === 'select') {
        const m = it[0];
        return `<div class="dcp-row"><div class="dcp-select" tabindex="0"><span>${esc(m.placeholder || 'Направи избор')}</span><i>▾</i>
          <div class="dcp-select-list">${m.options.filter((o) => o.label).map((o) => `<div>${o.emoji ? emo(o.emoji) + ' ' : ''}<b>${esc(o.label)}</b>${o.description ? `<small>${esc(o.description)}</small>` : ''}</div>`).join('')}</div></div></div>`;
      }
      return `<div class="dcp-row">${it.map((b) => `<span class="dcp-button ${b.kind === 'link' ? 'secondary' : b.style || 'secondary'}" title="${esc(b.kind === 'link' ? b.url : b.kind === 'role' ? `роля @${roleById(b.role)?.name || '?'}` : 'скрит отговор')}">${b.emoji ? emo(b.emoji) : ''}${esc(b.label)}${b.kind === 'link' ? '<i>↗</i>' : ''}</span>`).join('')}</div>`;
    }).join('');
  }
  function pollHtml() {
    const p = state.poll;
    if (!p) return '';
    const hours = DURATIONS.find(([v]) => v === p.hours)?.[1] || `${p.hours} ч`;
    return `<div class="dcp-poll"><div class="dcp-poll-q">${esc(p.question || 'Въпросът')}</div><small>${p.multi ? 'Избери един или повече отговора' : 'Избери един отговор'}</small>
      ${p.answers.filter((a) => a.text).map((a) => `<div class="dcp-poll-a">${a.emoji ? emo(a.emoji) + ' ' : ''}${esc(a.text)}<i></i></div>`).join('')}
      <small>0 гласа · остават ${esc(hours)}</small></div>`;
  }

  function preview() {
    if (!meta) return;
    const s = state;
    const ch = chanById(s.channel);
    $('#dc-where').textContent = ch ? `#${ch.name}` : '';
    const files = s.files.map((f) => (f.type?.startsWith('image/') || /\.(png|jpe?g|gif|webp)$/i.test(f.name)) && !s.embeds.some((e) => [e.image.url, e.thumbnail.url].includes('attachment://' + f.name))
      ? (f.url ? `<img class="dcp-attach" src="${esc(f.url)}" alt="">` : `<span class="dcp-file">🖼 ${esc(f.name)}</span>`)
      : (s.embeds.some((e) => [e.image.url, e.thumbnail.url].includes('attachment://' + f.name)) ? '' : `<span class="dcp-file">📄 ${esc(f.name)}</span>`)).join('');
    const empty = !s.content && !s.embeds.length && !s.files.length && !s.poll && !s.components.length;
    $('#dc-preview').innerHTML = `<div class="dcp-msg">
      <img class="dcp-ava" src="${esc(meta.bot.avatar)}" alt="">
      <div class="dcp-body"><div class="dcp-head"><b>${esc(meta.bot.name)}</b><span class="dcp-app">✓ APP</span><small>Днес в ${new Date().toLocaleTimeString('bg-BG', { hour: '2-digit', minute: '2-digit' })}</small></div>
        ${empty ? '<div class="dcp-empty">Започни да пишеш — тук се вижда как ще изглежда в Discord.</div>' : ''}
        ${s.content ? `<div class="dcp-content">${md(s.content)}</div>` : ''}
        ${files ? `<div class="dcp-files">${files}</div>` : ''}
        ${s.embeds.map(embedHtml).join('')}
        ${pollHtml()}
        ${compsHtml()}
        ${s.silent ? '<div class="dcp-silent">🔕 тихо съобщение — без известие</div>' : ''}
      </div></div>`;
    $$('#dc-preview .dcp-spoiler').forEach((sp) => sp.addEventListener('click', () => sp.classList.add('open')));
    $('#dc-actions').innerHTML = `<button type="button" class="btn primary" id="dc-send">${editing ? 'Запази промените' : 'Прати в Discord'}</button>
      <button type="button" class="btn small" id="dc-clear">${editing ? 'Откажи' : 'Изчисти'}</button>`;
    $('#dc-send').addEventListener('click', send);
    $('#dc-clear').addEventListener('click', async () => {
      if (!editing && !(await confirmBox({ title: 'Да изчистя ли съобщението?', text: 'Текстът, картите, бутоните и файловете ще изчезнат.', ok: 'Изчисти', danger: true }))) return;
      editing = null; state = blank(); state.channel = meta.channels[0]?.id || ''; changed(true);
    });
  }

  /* ---------- пращането ---------- */
  function payload() {
    const s = state;
    return {
      channel: editing ? editing.channel_id : s.channel, content: s.content, silent: s.silent, mentions: s.mentions,
      embeds: s.embeds.map(({ open, ...e }) => e), components: s.components, poll: editing ? undefined : s.poll,
      files: s.files.filter((f) => f.data).map((f) => ({ name: f.name, data: f.data })),
    };
  }
  async function send() {
    const s = state, ch = chanById(editing ? editing.channel_id : s.channel);
    if (s.files.some((f) => !f.data && f.url === null)) return toast('Файловете още се зареждат…', 'bad');
    const ok = await confirmBox(editing
      ? { title: 'Да запазя ли промените?', text: `Съобщението в #${ch?.name || editing.channel_name} ще се смени — Discord ще го отбележи „(edited)“.`, ok: 'Запази' }
      : { title: `Да пратя ли в #${ch?.name || '?'}?`, text: `${s.silent ? 'Тихо, без известие. ' : ''}${s.mentions.everyone && /@(everyone|here)/.test(s.content) ? 'Ще уведоми всички в канала (@everyone/@here). ' : ''}Изпраща се от името на бота ${meta.bot.name}.`, ok: 'Прати' });
    if (!ok) return;
    const btn = $('#dc-send');
    busy(btn, true);
    try {
      const out = editing ? await post(`/api/discord/posts/${editing.id}/edit`, payload()) : await post('/api/discord/send', payload());
      toast(editing ? 'Промените са запазени.' : `Пратено в #${out.channel_name}.`);
      if (!editing) { try { localStorage.removeItem(DRAFT); } catch { /* */ } }
      editing = null; state = blank(); state.channel = out.channel || meta.channels[0]?.id || '';
      posts = (await api('/api/discord/posts')).posts;
      changed(true); history();
    } catch (er) { toast(er.message, 'bad'); }
    busy(btn, false);
  }

  /* ---------- пратеното ---------- */
  function history() {
    $('#dc-count').textContent = posts.length ? String(posts.length) : '';
    if (!posts.length) { $('#dc-posts').innerHTML = '<div class="empty"><b>Още нищо</b>Пратеното от панела ще се появи тук.</div>'; return; }
    $('#dc-posts').innerHTML = `<div class="dc-posts">${posts.map((p) => {
      const pl = p.payload, text = pl.content || pl.embeds?.[0]?.title || pl.embeds?.[0]?.description || pl.poll?.question || '(без текст)';
      return `<div class="dc-post ${p.deleted_at ? 'gone' : ''}"><div><b>#${esc(p.channel_name || '?')}</b> <small>${esc(new Date(p.at * 1000).toLocaleString('bg-BG', { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' }))}
        · ${esc(p.admin)}${p.edited_at ? ' · редактирано' : ''}${p.deleted_at ? ' · изтрито' : ''}</small>
        <p>${esc(String(text).slice(0, 140))}</p>
        <small>${[pl.embeds?.length && `${pl.embeds.length} карти`, pl.components?.length && `${pl.components.length} реда бутони`, pl.poll && 'анкета', pl.files?.length && `${pl.files.length} файла`].filter(Boolean).join(' · ')}</small></div>
        <div class="dc-post-act">${p.url && !p.deleted_at ? `<a class="btn small" href="${esc(p.url)}" target="_blank" rel="noopener">Отвори</a>` : ''}
          ${!p.deleted_at && !pl.poll ? `<button type="button" class="btn small" data-edit="${p.id}">Редактирай</button>` : ''}
          <button type="button" class="btn small" data-copy="${p.id}">Прати пак</button>
          ${!p.deleted_at ? `<button type="button" class="btn small danger" data-del="${p.id}">Изтрий</button>` : ''}</div></div>`;
    }).join('')}</div>`;
    $('#dc-posts').onclick = async (ev) => {
      const b = ev.target.closest('button');
      if (!b) return;
      const p = posts.find((x) => String(x.id) === (b.dataset.edit || b.dataset.copy || b.dataset.del));
      if (!p) return;
      const load = () => ({ ...blank(), ...structuredClone(p.payload), embeds: (p.payload.embeds || []).map((e) => ({ ...blankEmbed(), ...e, author: { ...blankEmbed().author, ...e.author },
        footer: { ...blankEmbed().footer, ...e.footer }, image: { url: '', ...e.image }, thumbnail: { url: '', ...e.thumbnail }, open: false })) });
      if (b.dataset.edit) { editing = p; state = load(); state.poll = null; changed(true); scrollTo({ top: 0, behavior: 'smooth' }); }
      if (b.dataset.copy) { editing = null; state = load(); state.files = []; changed(true); scrollTo({ top: 0, behavior: 'smooth' }); toast('Копирано — избери канал и прати.'); }
      if (b.dataset.del) {
        if (!(await confirmBox({ title: 'Да изтрия ли съобщението?', text: `Ще изчезне от #${p.channel_name} в Discord. Не може да се върне.`, ok: 'Изтрий', danger: true }))) return;
        try { await post(`/api/discord/posts/${p.id}/delete`); toast('Изтрито.'); posts = (await api('/api/discord/posts')).posts; history(); }
        catch (er) { toast(er.message, 'bad'); }
      }
    };
  }
}

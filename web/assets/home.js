/* Началната страница (07.11.2026). Данните са истинските: витрината и броят
   продукти — от /api/site, плановете — от /api/pricing (същата логика за
   плащане като досега: план → /checkout, текущият платен → страницата на
   абонамента в Creem). Без библиотеки. */
import {$, $$, api, euro, number, t, text, lang, reducedMotion} from './site.js';
import {isPhone, desktopNotice} from './desktop.js';
import {photo} from './photo.js';

/* ---------- картинките с надписи на езика на страницата ---------- */
$$('[data-lang-src]').forEach(img => { img.src = img.dataset.langSrc.replace('{lang}', lang === 'bg' ? 'bg' : 'en'); });

/* ---------- методът: чертеж → обем → интериор ---------- */
{
  const tabs = $$('.hp-stages [data-stage]');
  const frames = $$('.hp-stage-frame img');
  const name = $('[data-stage-name]');
  const STEP_MS = 5200;
  let current = 0, timer = null;
  document.documentElement.style.setProperty('--stage-ms', STEP_MS + 'ms');
  const show = i => {
    current = i;
    tabs.forEach((tab, k) => tab.setAttribute('aria-selected', String(k === i)));
    frames.forEach((img, k) => img.classList.toggle('on', k === i));
    name.textContent = `${String(i + 1).padStart(2, '0')} / ${tabs[i].querySelector('b').textContent}`;
  };
  const stop = () => { clearInterval(timer); timer = null; };
  const play = () => { if(!timer && !reducedMotion()) timer = setInterval(() => show((current + 1) % tabs.length), STEP_MS); };
  tabs.forEach((tab, i) => tab.addEventListener('click', () => { stop(); show(i); }));
  if('IntersectionObserver' in window){
    new IntersectionObserver(entries => entries.forEach(e => (e.isIntersecting ? play() : stop())), {threshold: .35})
      .observe($('.hp-stage'));
  }
}

/* ---------- огледът: живият оглед се зарежда чак при клик ---------- */
{
  const button = $('[data-live]');
  const frame = $('#hp-screen iframe');
  button?.addEventListener('click', () => {
    if(isPhone()){ desktopNotice({url: location.origin + '/demo/viewer.html'}); return; }
    frame.src = '/demo/viewer.html';
    frame.hidden = false;
    $('#hp-screen img').hidden = true;
    const full = Object.assign(document.createElement('a'), {className: button.className, href: '/demo/viewer.html'});
    full.innerHTML = `${text(t('Отворете на цял екран'))} <span aria-hidden="true">→</span>`;
    button.replaceWith(full);
  });
}

/* ---------- светлината: ден → здрач → нощ ---------- */
{
  const range = $('#hp-light-range');
  const [, dusk, night] = $$('#hp-light img');
  const names = [t('Ден'), t('Здрач'), t('Нощ')];
  const apply = () => {
    const v = Number(range.value);
    dusk.style.opacity = String(Math.min(1, v / 100));
    night.style.opacity = String(Math.max(0, (v - 100) / 100));
    range.setAttribute('aria-valuetext', names[Math.round(v / 100)]);
  };
  $$('#hp-light img').forEach(img => img.classList.add('on'));
  range?.addEventListener('input', apply);
  if(range) apply();
}

/* ---------- каталогът: истинските продукти ---------- */
const cm = mm => number(mm / 10, mm % 10 ? 1 : 0);
const day = iso => {
  if(!iso) return '';
  const d = new Date(iso + 'T12:00:00');
  return d.toLocaleDateString(lang === 'bg' ? 'bg-BG' : 'en-GB', {day: 'numeric', month: 'short', year: 'numeric'});
};
function products(list){
  $('#hp-products').innerHTML = list.slice(0, 5).map(p => {
    const size = Array.isArray(p.size_mm) && p.size_mm.length === 3 ? p.size_mm.map(cm).join(' × ') + ' ' + t('см') : '';
    return `<a class="hp-product" href="${text(p.url)}" target="_blank" rel="noopener noreferrer"
               title="${text(t('{име} — отваря се в {магазин}', {име: p.name, магазин: p.shop}))}">
      <figure><img src="${text(photo(p.image))}" alt="" loading="lazy" decoding="async"></figure>
      <div class="hp-pmeta">
        <span class="hp-num">${text(p.category_name)}</span>
        <b>${text(p.name)}</b>
        ${size ? `<span class="hp-dims">${text(size)}</span>` : ''}
        <div class="hp-row"><span class="hp-price">${euro(p.price, p.price % 1 ? 2 : 0)}</span>
          <span class="hp-shop">${text(p.shop)}${p.checked_on ? `<br>${text(t('проверена {дата}', {дата: day(p.checked_on)}))}` : ''}</span></div>
      </div></a>`;
  }).join('');
}

/* ---------- AI Render: плъзгач между 3D кадъра и фотографията ----------
   Вляво от линията — кадърът от огледа, вдясно — същият кадър след AI Render.
   Влачи се с мишка или пръст (вертикалното превъртане остава на пръста),
   стрелките движат невидимия плъзгач. При първата поява линията веднъж
   минава от 3D към резултата — без това при намалено движение. */
{
  const frame = $('.hp-ai-frame');
  const range = $('.hp-ai-range');
  if(frame && range){
    let pos = 50, glide = null;
    const set = value => {
      pos = Math.max(0, Math.min(100, value));
      frame.style.setProperty('--pos', pos + '%');
      frame.dataset.edge = pos < 14 ? 'left' : pos > 86 ? 'right' : '';
      range.value = String(Math.round(pos));
    };
    const stopGlide = () => { if(glide){ cancelAnimationFrame(glide); glide = null; } };
    const fromPointer = event => {
      const box = frame.getBoundingClientRect();
      set((event.clientX - box.left) / box.width * 100);
    };
    let dragging = false;
    frame.addEventListener('pointerdown', event => {
      stopGlide();
      dragging = true;
      frame.classList.add('is-dragging');
      frame.setPointerCapture?.(event.pointerId);
      fromPointer(event);
    });
    frame.addEventListener('pointermove', event => { if(dragging) fromPointer(event); });
    const end = () => { dragging = false; frame.classList.remove('is-dragging'); };
    frame.addEventListener('pointerup', end);
    frame.addEventListener('pointercancel', end);
    range.addEventListener('input', () => { stopGlide(); set(Number(range.value)); });
    set(50);
    if(!reducedMotion() && 'IntersectionObserver' in window){
      const watch = new IntersectionObserver(entries => {
        if(!entries.some(e => e.isIntersecting)) return;
        watch.disconnect();
        const from = 88, to = 50, ms = 1600, start = performance.now();
        const ease = k => 1 - Math.pow(1 - k, 3);
        const step = now => {
          const k = Math.min(1, (now - start) / ms);
          set(from + (to - from) * ease(k));
          glide = k < 1 ? requestAnimationFrame(step) : null;
        };
        set(from);
        glide = requestAnimationFrame(step);
      }, {threshold: .45});
      watch.observe(frame);
    }
  }
}

/* ---------- цените ---------- */
async function pricing(section){
  let data;
  try{ data = await (await fetch('/api/pricing')).json(); }catch{ return; }
  // в кои планове е AI Render и колко на месец — от същите данни като цените
  const withAi = data.plans.filter(p => p.ai_renders > 0);
  if(withAi.length) $$('[data-ai-plans]').forEach(el => {
    el.textContent = t('Включен в {планове}', {планове: withAi.map(p => t('{план} — {брой} на месец', {план: p.name, брой: p.ai_renders})).join(' · ')});
  });
  let cycle = 'month';
  const money = v => euro(v, Math.round(v * 100) % 100 ? 2 : 0);
  const yearly = p => p.yearly ?? p.monthly * 12 * (1 - data.yearly_discount);
  let status = {plan: null};
  try{ status = await (await fetch('/api/billing/status')).json(); }catch{ /* без сървър — само плановете */ }

  const button = p => {
    if(status.plan === p.id && p.monthly)
      return `<button type="button" class="hp-plan-btn" data-portal>${text(t('Текущ план — управление'))}</button>`;
    if(status.plan === p.id) return `<span class="hp-plan-btn" aria-disabled="true">${text(t('Текущ план'))}</span>`;
    if(!p.monthly) return `<a class="hp-plan-btn" href="/upload">${text(p.cta)}</a>`;
    return p.popular ? `<button type="button" class="hp-cta hp-cta-lg" data-plan="${text(p.id)}"><i aria-hidden="true"></i>${text(p.cta)}</button>`
                     : `<button type="button" class="hp-plan-btn" data-plan="${text(p.id)}">${text(p.cta)}</button>`;
  };
  const render = () => {
    $('#hp-plans').innerHTML = data.plans.map(p => {
      const year = cycle === 'year' && p.monthly;
      const perMonth = year ? Math.floor(yearly(p) / 12 * 100) / 100 : p.monthly;
      const features = p.features.filter(f => !f.startsWith(String(p.limit)));
      return `<article class="hp-plan${p.popular ? ' is-popular' : ''}">
        <h3>${text(p.name)}${p.popular ? `<small>${text(t('Препоръчваме'))}</small>` : ''}</h3>
        <p class="hp-blurb">${text(p.blurb)}</p>
        <div>
          <p class="hp-amount"><b>${money(perMonth)}</b><span>${p.monthly ? text(year ? t('на месец, при годишно плащане') : t('на месец')) : text(t('завинаги'))}</span></p>
          <p class="hp-year">${year ? text(t('{годишно} на година — {по_малко} по-малко', {годишно: money(yearly(p)), по_малко: money(p.monthly * 12 - yearly(p))})) : ''}</p>
        </div>
        <dl>
          <div><dt>${text(t('Генерирания на месец'))}</dt><dd>${p.limit}</dd></div>
          <div><dt>${text(t('Фотореалистичен AI изглед'))}</dt><dd>${p.ai_renders ? text(t('{брой} на месец', {брой: p.ai_renders})) : '—'}</dd></div>
          <div><dt>${text(t('Цена на генериране'))}</dt><dd>${p.monthly ? '≈ ' + euro(perMonth / p.limit, 2) : text(t('безплатно'))}</dd></div>
        </dl>
        <ul>${features.map(f => `<li>${text(f)}</li>`).join('')}</ul>
        ${button(p)}
      </article>`;
    }).join('');
  };
  render();
  $$('[data-cycle]', section).forEach(control => control.addEventListener('click', () => {
    cycle = control.dataset.cycle;
    $$('[data-cycle]', section).forEach(b => b.setAttribute('aria-pressed', String(b === control)));
    render();
  }));
  const note = $('#hp-plans-note');
  const say = message => { note.textContent = message; note.hidden = !message; };
  section.addEventListener('click', async event => {
    const portal = event.target.closest('[data-portal]');
    const pick = event.target.closest('[data-plan]');
    if(pick && !portal){ location.assign(`/checkout?plan=${encodeURIComponent(pick.dataset.plan)}&cycle=${cycle}`); return; }
    if(!portal) return;
    portal.classList.add('is-loading');
    try{
      const reply = await fetch('/api/billing/portal', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: '{}'});
      const answer = await reply.json().catch(() => ({}));
      if(reply.status === 401){ location.assign('/login?next=' + encodeURIComponent('/#ceni')); return; }
      if(reply.ok && answer.url){ location.assign(answer.url); return; }
      say(answer.error || t('Страницата за абонамента не се отвори — опитайте пак.'));
    }catch{
      say(t('Няма връзка със сървъра — опитайте пак.'));
    }finally{
      portal.classList.remove('is-loading');
    }
  });
}
pricing($('#ceni'));

/* ---------- броят продукти и тестове, витрината ---------- */
api('/api/site').then(site => {
  if(site.stats?.tests) $$('[data-bind="tests"]').forEach(el => { el.textContent = number(site.stats.tests); });
  if(site.stats?.products) $$('[data-bind="products"]').forEach(el => { el.textContent = String(site.stats.products); });
  if(site.showcase?.length) products(site.showcase);
}).catch(() => { /* без данни секциите остават с текста си */ });

/* ---------- поява: спокойно, веднъж ---------- */
if(!reducedMotion() && 'IntersectionObserver' in window){
  const items = $$('.hp-split, .hp-stage, .hp-screen, .hp-feats, .hp-walk, .hp-ai, .hp-ai-points, .hp-style, .hp-swatches li, .hp-steps, .hp-facts, .hp-plans, .hp-qa, .hp-products');
  items.forEach(el => el.classList.add('rv'));
  const seen = new IntersectionObserver(entries => entries.forEach(e => {
    if(e.isIntersecting){ e.target.classList.add('in'); seen.unobserve(e.target); }
  }), {rootMargin: '0px 0px -10% 0px'});
  items.forEach(el => seen.observe(el));
}

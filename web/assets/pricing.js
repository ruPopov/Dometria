/* Цените на началната страница — по „Pricing Cards" на lyanchouss
   (21st.dev, React): линиите се дочертават, прахът се издига, картите
   влизат една след друга, средната е изпъкнала. Тук без React; плановете
   идват от /api/pricing (data/pricing.json) — сървърът брои по същите
   лимити. Прахът спира, щом секцията не се вижда, и при „по-малко
   движение" изобщо не тръгва. */
import {$, $$, euro, locale, t, text, reducedMotion} from './site.js';

export async function pricing(section){
  if(!section) return;
  let data;
  try{ data = await (await fetch('/api/pricing')).json(); }catch{ return; }
  let cycle = 'month';
  const money = v => euro(v, Math.round(v * 100) % 100 ? 2 : 0);
  // годишната цена — от pricing.json (yearly), иначе месечната × 12 с отстъпката
  const yearly = p => p.yearly ?? p.monthly * 12 * (1 - data.yearly_discount);
  // кой е влязъл и на какъв план е — за „Текущ план" и за плащането
  let status = {configured: false, plan: null};
  try{ status = await (await fetch('/api/billing/status')).json(); }catch{ /* без сървър — само картите */ }

  function render(){
    $('#pr-cards', section).innerHTML = data.plans.map((p, i) => {
      const year = cycle === 'year' && p.monthly;
      const месечно = year ? Math.floor(yearly(p) / 12 * 100) / 100 : p.monthly;
      return `<article class="pr-card${p.popular ? ' pop' : ''}" style="--d:${0.1 + i * 0.08}s">
        ${p.popular ? `<span class="pr-chip">${t('Препоръчан')}</span>` : ''}
        <h3>${text(p.name)}</h3>
        <div class="pr-price"><b>${money(месечно)}</b><span>${p.monthly ? (year ? t('/мес, при годишно') : t('/месец')) : t('завинаги')}</span></div>
        <small class="pr-year">${year ? t('{годишно} годишно · {по_малко} по-малко', {годишно: money(yearly(p)), по_малко: money(p.monthly * 12 - yearly(p))}) : '&nbsp;'}</small>
        <p>${text(p.blurb)}</p>
        <ul>${p.features.map(f => `<li>${text(f)}</li>`).join('')}</ul>
        ${status.plan === p.id && p.monthly ? `<button type="button" class="pr-btn current" data-portal>${t('Текущ план · управление')}</button>`
          : status.plan === p.id ? `<span class="pr-btn current">${t('Текущ план')}</span>`
          : p.monthly ? `<button type="button" class="pr-btn${p.popular ? ' primary' : ''}" data-plan="${p.id}">${text(p.cta)}</button>`
          : `<a class="pr-btn" href="/upload">${text(p.cta)}</a>`}
      </article>`;
    }).join('');
  }
  render();

  $$('[data-cycle]', section).forEach(button => button.addEventListener('click', () => {
    cycle = button.dataset.cycle;
    $$('[data-cycle]', section).forEach(b => b.setAttribute('aria-pressed', String(b === button)));
    section.classList.toggle('year', cycle === 'year');
    render();
    section.classList.add('ready');
  }));
  const note = $('#pr-note', section);
  const say = message => { note.textContent = message; note.classList.remove('flash'); void note.offsetWidth; note.classList.add('flash'); };
  if(status.configured) note.textContent = t('Плащането е през Creem — с карта, Apple Pay или Google Pay. Спирате абонамента по всяко време.');

  section.addEventListener('click', async event => {
    const portal = event.target.closest('[data-portal]');
    const pick = event.target.closest('[data-plan]');
    if(!portal && !pick) return;
    if(pick && !portal){                         // плановете — страницата за плащане (без профил — първо вход)
      location.assign(`/checkout?plan=${encodeURIComponent(pick.dataset.plan)}&cycle=${cycle}`);
      return;
    }
    const button = portal || pick;
    button.disabled = true;
    try{
      const reply = await fetch(portal ? '/api/billing/portal' : '/api/billing/checkout', {
        method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify(portal ? {} : {plan: pick.dataset.plan, cycle})});
      const data = await reply.json().catch(() => ({}));
      if(reply.status === 401){ location.assign('/login?next=' + encodeURIComponent('/#ceni')); return; }
      if(reply.ok && data.url){ location.assign(data.url); return; }
      say(reply.status === 503
        ? t('Плащането за „{план}“ се включва скоро — безплатният план работи веднага.', {план: pick?.closest('.pr-card').querySelector('h3').textContent || t('плана')})
        : (data.error || t('Нещо не стана — опитайте пак.')));
    }catch{
      say(t('Няма връзка със сървъра — опитайте пак.'));
    }finally{
      button.disabled = false;
    }
  });

  // поява и прах — само когато секцията е на екрана
  const canvas = $('.pr-dust', section);
  let running = false, raf = 0, dust = [];
  const ctx = canvas.getContext('2d');
  const accent = getComputedStyle(document.documentElement).getPropertyValue('--acc-rgb').trim() || '232,201,164';
  function size(){
    const r = section.getBoundingClientRect();
    canvas.width = Math.max(1, Math.floor(r.width));
    canvas.height = Math.max(1, Math.floor(r.height));
    dust = Array.from({length: Math.min(140, Math.floor(canvas.width * canvas.height / 14000))}, () => speck(true));
  }
  function speck(anywhere){
    return {x: Math.random() * canvas.width, y: anywhere ? Math.random() * canvas.height : canvas.height + Math.random() * 40,
            v: Math.random() * 0.25 + 0.05, o: Math.random() * 0.3 + 0.12};
  }
  function frame(){
    ctx.clearRect(0, 0, canvas.width, canvas.height);
    for(const p of dust){
      p.y -= p.v;
      if(p.y < 0) Object.assign(p, speck(false));
      ctx.fillStyle = `rgba(${accent},${p.o})`;
      ctx.fillRect(p.x, p.y, 0.8, 2.2);
    }
    if(running) raf = requestAnimationFrame(frame);
  }
  const seen = new IntersectionObserver(([entry]) => {
    if(entry.isIntersecting) section.classList.add('ready');
    if(reducedMotion()) return;
    if(entry.isIntersecting && !running){ running = true; size(); raf = requestAnimationFrame(frame); }
    if(!entry.isIntersecting && running){ running = false; cancelAnimationFrame(raf); }
  }, {threshold: 0.05});
  seen.observe(section);
  addEventListener('resize', () => { if(running) size(); }, {passive: true});
}

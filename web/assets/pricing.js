/* Цените на началната страница — едно сравнение на трите плана. Плановете
   идват от /api/pricing (data/pricing.json), сървърът брои по същите
   лимити. Изборът на план води към страницата за плащане (/checkout);
   текущият платен план отваря страницата за абонамента в Creem. */
import {$, $$, euro, t, text} from './site.js';

export async function pricing(section){
  if(!section) return;
  let data;
  try{ data = await (await fetch('/api/pricing')).json(); }catch{ return; }
  let cycle = 'month';
  const money = v => euro(v, Math.round(v * 100) % 100 ? 2 : 0);
  // годишната цена — от pricing.json (yearly), иначе месечната × 12 с отстъпката
  const yearly = p => p.yearly ?? p.monthly * 12 * (1 - data.yearly_discount);
  // кой е влязъл и на какъв план е — за „Текущ план" и за бележката под цените
  let status = {configured: false, plan: null};
  try{ status = await (await fetch('/api/billing/status')).json(); }catch{ /* без сървър — само плановете */ }

  function button(p){
    if(status.plan === p.id && p.monthly)
      return `<button type="button" class="btn btn-secondary is-current" data-portal>${text(t('Текущ план — управление'))}</button>`;
    if(status.plan === p.id) return `<span class="btn btn-secondary is-current" aria-disabled="true">${text(t('Текущ план'))}</span>`;
    if(!p.monthly) return `<a class="btn btn-secondary" href="/upload">${text(p.cta)}</a>`;
    return `<button type="button" class="btn ${p.popular ? 'btn-primary' : 'btn-secondary'}" data-plan="${text(p.id)}">${text(p.cta)}</button>`;
  }

  function render(){
    $('#pr-cards', section).innerHTML = data.plans.map(p => {
      const year = cycle === 'year' && p.monthly;
      const perMonth = year ? Math.floor(yearly(p) / 12 * 100) / 100 : p.monthly;
      return `<article class="plan${p.popular ? ' is-popular' : ''}">
        <header><h3>${text(p.name)}</h3>${p.popular ? `<span class="plan-tag">${text(t('Препоръчваме'))}</span>` : ''}</header>
        <p class="plan-price"><b>${money(perMonth)}</b><span>${p.monthly ? (year ? text(t('на месец, при годишно плащане')) : text(t('на месец'))) : text(t('завинаги'))}</span></p>
        <p class="plan-year">${year ? text(t('{годишно} на година — {по_малко} по-малко', {годишно: money(yearly(p)), по_малко: money(p.monthly * 12 - yearly(p))})) : ''}</p>
        <p class="plan-blurb">${text(p.blurb)}</p>
        <ul>${p.features.map(f => `<li>${text(f)}</li>`).join('')}</ul>
        ${button(p)}
      </article>`;
    }).join('');
  }
  render();

  $$('[data-cycle]', section).forEach(control => control.addEventListener('click', () => {
    cycle = control.dataset.cycle;
    $$('[data-cycle]', section).forEach(b => b.setAttribute('aria-pressed', String(b === control)));
    render();
  }));

  const note = $('#pr-note', section);
  const say = (message, error = false) => { note.textContent = message; note.classList.toggle('is-error', error); };
  if(status.configured) say(t('Плащането е през Creem — с карта, Apple Pay или Google Pay. Абонаментът се спира по всяко време.'));

  section.addEventListener('click', async event => {
    const portal = event.target.closest('[data-portal]');
    const pick = event.target.closest('[data-plan]');
    if(pick && !portal){                           // план — към страницата за плащане (без профил — първо вход)
      location.assign(`/checkout?plan=${encodeURIComponent(pick.dataset.plan)}&cycle=${cycle}`);
      return;
    }
    if(!portal) return;
    portal.classList.add('is-loading');            // страницата за абонамента в Creem
    try{
      const reply = await fetch('/api/billing/portal', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: '{}'});
      const answer = await reply.json().catch(() => ({}));
      if(reply.status === 401){ location.assign('/login?next=' + encodeURIComponent('/#ceni')); return; }
      if(reply.ok && answer.url){ location.assign(answer.url); return; }
      say(answer.error || t('Страницата за абонамента не се отвори — опитайте пак.'), true);
    }catch{
      say(t('Няма връзка със сървъра — опитайте пак.'), true);
    }finally{
      portal.classList.remove('is-loading');
    }
  });
}

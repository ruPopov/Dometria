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
        ${p.popular ? `<span class="pr-chip"><i></i>${t('Препоръчан')}</span>` : ''}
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
  if(status.configured) note.textContent = t('Плащането е през Stripe — карта, Apple Pay или Google Pay. Спирате абонамента по всяко време.');
  // --- поръчката: планът, промо кодът, после безплатно или формата на Stripe ---
  const dialog = $('#pr-checkout', section);
  let order = null;                      // {plan, cycle, price, promo}
  const months = c => c === 'year' ? 12 : 1;
  function openOrder(planId){
    const p = data.plans.find(x => x.id === planId);
    const цена = cycle === 'year' ? yearly(p) : p.monthly;
    order = {plan: p, cycle, price: Math.round(цена * 100) / 100, promo: null};
    $('#co-plan-name', dialog).textContent = `ArchiStudio ${p.name}`;
    $('#co-plan-cycle', dialog).textContent = cycle === 'year' ? t('годишно') : t('месечно');
    $('#co-plan-limit', dialog).textContent = t('{брой} генерирания на месец · и трите стила', {брой: p.limit});
    $('#co-code', dialog).value = '';
    $('#co-msg', dialog).textContent = '';
    $$('[data-co-step]', dialog).forEach(s => { s.hidden = s.dataset.coStep !== 'order'; });
    paintOrder();
    dialog.showModal();
    setTimeout(() => $('#co-code', dialog).focus(), 50);
  }
  function paintOrder(){
    const {price, promo} = order;
    const отстъпка = promo ? Math.round(price * promo.percent) / 100 : 0;
    const общо = Math.max(0, price - отстъпка);
    $('#co-price', dialog).textContent = `${money(price)} / ${order.cycle === 'year' ? t('година') : t('месец')}`;
    $('#co-discount-row', dialog).hidden = !promo;
    if(promo){
      $('#co-code-name', dialog).textContent = promo.code;
      $('#co-discount', dialog).textContent = `−${money(отстъпка)}`;
    }
    $('#co-total', dialog).textContent = money(общо);
    const go = $('#co-go', dialog);
    if(promo?.free){
      go.textContent = promo.months === 1 ? t('Вземи плана безплатно — 1 месец') : t('Вземи плана безплатно — {брой} месеца', {брой: promo.months});
      go.disabled = false;
    }else{
      go.textContent = status.configured ? t('Продължи към плащане →') : t('Плащането с карта се включва скоро');
      go.disabled = !status.configured;
    }
  }
  async function post(path, body){
    const reply = await fetch(path, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)});
    const data_ = await reply.json().catch(() => ({}));
    if(!reply.ok){ const error = new Error(data_.error || t('Нещо не стана — опитайте пак.')); error.status = reply.status; throw error; }
    return data_;
  }
  $('#co-apply', dialog).addEventListener('click', async () => {
    const code = $('#co-code', dialog).value.trim();
    const msg = $('#co-msg', dialog);
    if(!code){ msg.textContent = t('Въведете промо код.'); msg.className = 'co-msg bad'; return; }
    try{
      order.promo = await post('/api/billing/promo', {code, plan: order.plan.id, cycle: order.cycle});
      msg.textContent = order.promo.free ? (order.promo.months === 1 ? t('Кодът важи: планът е безплатен за 1 месец.') : t('Кодът важи: планът е безплатен за {брой} месеца.', {брой: order.promo.months}))
                                         : t('Кодът важи: −{процент} %.', {процент: order.promo.percent});
      msg.className = 'co-msg ok';
    }catch(error){
      order.promo = null;
      msg.textContent = error.message; msg.className = 'co-msg bad';
      const field = $('#co-code', dialog); field.classList.remove('shake'); void field.offsetWidth; field.classList.add('shake');
    }
    paintOrder();
  });
  $('#co-code', dialog).addEventListener('keydown', event => { if(event.key === 'Enter'){ event.preventDefault(); $('#co-apply', dialog).click(); } });
  $('#co-go', dialog).addEventListener('click', async () => {
    const go = $('#co-go', dialog);
    go.disabled = true;
    try{
      if(order.promo?.free){
        const r = await post('/api/billing/promo', {code: order.promo.code, plan: order.plan.id, cycle: order.cycle, apply: true});
        const до = new Date(r.until * 1000).toLocaleDateString(locale, {day: 'numeric', month: 'long', year: 'numeric'});
        $('#co-done-title', dialog).textContent = t('Планът „{план}“ е ваш', {план: order.plan.name});
        $('#co-done-text', dialog).textContent = t('Безплатно до {дата} — {брой} генерирания на месец и трите стила.', {дата: до, брой: order.plan.limit});
        $$('[data-co-step]', dialog).forEach(s => { s.hidden = s.dataset.coStep !== 'done'; });
        status.plan = order.plan.id; render();
        return;
      }
      const {client_secret, publishable_key} = await post('/api/billing/checkout',
        {plan: order.plan.id, cycle: order.cycle, code: order.promo?.code || null});
      await showPayment(client_secret, publishable_key);
      go.disabled = false;
    }catch(error){
      const msg = $('#co-msg', dialog); msg.textContent = error.message; msg.className = 'co-msg bad';
      go.disabled = false;
    }
  });
  dialog.addEventListener('click', event => {
    if(event.target === dialog || event.target.closest('[data-co-close]')) dialog.close();
  });

  /* Плащането — вградената форма на Stripe (Stripe.js от js.stripe.com, в
     iframe на Stripe). Сървърът дава само client_secret; след „Плати“ Stripe
     връща към таблото (?paid=…), а планът се включва с известието. */
  const APPEARANCE = {
    theme: 'stripe', labels: 'auto', inputs: 'spaced',
    variables: {borderRadius: '4px', colorBackground: '#ffffff', colorDanger: '#df1b41', colorPrimary: '#0570de',
                colorSuccess: '#00c853', colorText: '#30313d', fontFamily: 'default', fontSizeBase: '16px', spacingUnit: '4px'},
  };
  let payForm = null;
  async function showPayment(clientSecret, key){
    if(typeof Stripe !== 'function') throw new Error(t('Формата за плащане не се зареди — опитайте пак.'));
    const msg = $('#co-pay-msg', dialog);
    msg.textContent = '';
    $('#co-pay-plan', dialog).textContent = `ArchiStudio ${order.plan.name}`;
    $('#co-pay-sum', dialog).textContent = $('#co-total', dialog).textContent + ' / ' + (order.cycle === 'year' ? t('година') : t('месец'));
    $$('[data-co-step]', dialog).forEach(s => { s.hidden = s.dataset.coStep !== 'pay'; });
    try{ payForm?.unmount?.(); }catch{ /* вече я няма */ }
    $('#checkout-form', dialog).replaceChildren();
    const stripe = Stripe(key, {betas: ['custom_checkout_payment_form_1']});
    const checkout = stripe.initCheckoutFormSdk({clientSecret: Promise.resolve(clientSecret), appearance: APPEARANCE});
    payForm = checkout.createForm({layout: 'expanded'});
    payForm.mount('#checkout-form');
    const loaded = await checkout.loadActions();
    if(loaded.type !== 'success'){
      msg.textContent = loaded.error?.message || t('Формата за плащане не се зареди — опитайте пак.');
      msg.className = 'co-msg bad';
      return;
    }
    payForm.on('confirm', async event => {
      msg.textContent = '';
      try{
        const result = await loaded.actions.confirm({formConfirmEvent: event});
        if(result?.type === 'error'){ msg.textContent = result.error.message; msg.className = 'co-msg bad'; }
      }catch(error){
        console.error('Payment confirmation error:', error);
        msg.textContent = t('Плащането не мина — проверете данните и опитайте пак.');
        msg.className = 'co-msg bad';
      }
    });
  }
  $('#co-back', dialog).addEventListener('click', () => {
    $$('[data-co-step]', dialog).forEach(s => { s.hidden = s.dataset.coStep !== 'order'; });
  });

  section.addEventListener('click', async event => {
    const portal = event.target.closest('[data-portal]');
    const pick = event.target.closest('[data-plan]');
    if(!portal && !pick) return;
    if(pick && !portal){                         // плановете — през поръчката (промо код или плащане)
      if(!status.plan){ location.assign('/login?next=' + encodeURIComponent('/#ceni')); return; }
      openOrder(pick.dataset.plan);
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
      ctx.fillStyle = `rgba(232,201,164,${p.o})`;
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

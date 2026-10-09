/* Страницата за плащане — /checkout?plan=pro&cycle=year.
   Вляво поръчката: планът, периодът, какво включва, сумата. Вдясно
   плащането: профилът, промо кодът и картата. Код от 100 % взима плана
   веднага (/api/billing/promo); картата е формата на Stripe — показва се,
   само когато плащането със Stripe е включено, иначе мястото ѝ казва „Скоро“
   и нищо не се попълва. */
import {$, $$, api, euro, locale, t, text} from './site.js';

const params = new URLSearchParams(location.search);
const state = {plan: params.get('plan') === 'max' ? 'max' : 'pro', cycle: params.get('cycle') === 'year' ? 'year' : 'month',
               promo: null};
let pricing = null, status = {configured: false}, me = null;

const money = v => euro(v, Math.round(v * 100) % 100 ? 2 : 0);
const plan = () => pricing.plans.find(p => p.id === state.plan);
const yearly = p => p.yearly ?? p.monthly * 12 * (1 - pricing.yearly_discount);
const priceOf = p => state.cycle === 'year' ? yearly(p) : p.monthly;
const post = (path, body) => api(path, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)});

function say(message, kind = ''){
  const box = $('#co-msg');
  box.textContent = message;
  box.className = 'co-msg' + (kind ? ' ' + kind : '');
}

/* ---------- поръчката ---------- */
function renderPlans(){
  $('#co-plans').innerHTML = `<legend class="sr-only">${text(t('План'))}</legend>` + pricing.plans.filter(p => p.monthly).map(p => `
    <label class="co-plan"><input type="radio" name="plan" value="${text(p.id)}"${p.id === state.plan ? ' checked' : ''}>
      <b>${text(p.name)}</b>
      <span><em>${money(priceOf(p))}</em> / ${state.cycle === 'year' ? text(t('година')) : text(t('месец'))}</span>
      <span>${text(t('{брой} генерирания на месец', {брой: p.limit}))}</span>
    </label>`).join('');
}

function render(){
  const p = plan();
  renderPlans();
  $$('.co-cycle button').forEach(b => b.setAttribute('aria-checked', String(b.dataset.cycle === state.cycle)));
  $('#co-features').innerHTML = (p.features || []).map(f => `<li>${text(f)}</li>`).join('');
  const цена = Math.round(priceOf(p) * 100) / 100;
  const promo = state.promo;
  const отстъпка = promo ? (promo.free ? цена : Math.round(цена * promo.percent) / 100) : 0;
  $('#co-line-name').textContent = `ArchiStudio ${p.name} — ${state.cycle === 'year' ? t('годишно') : t('месечно')}`;
  $('#co-line-price').textContent = money(цена);
  $('#co-discount-row').hidden = !promo;
  if(promo){
    $('#co-code-tag').textContent = promo.code;
    $('#co-discount').textContent = '−' + money(отстъпка);
  }
  $('#co-total').textContent = money(Math.max(0, цена - отстъпка));
  $('#co-after').textContent = promo?.free
    ? (promo.months === 1 ? t('Безплатно за 1 месец — после планът се връща на „Безплатен“, ако не изберете друго.')
                          : t('Безплатно за {брой} месеца — после планът се връща на „Безплатен“, ако не изберете друго.', {брой: promo.months}))
    : state.cycle === 'year' ? t('Подновява се след година за {сума}. Спирате по всяко време.', {сума: money(yearly(p))})
                             : t('После {сума} всеки месец. Спирате по всяко време.', {сума: money(p.monthly)});
  paintGo();
  const url = new URL(location.href);
  url.searchParams.set('plan', state.plan);
  url.searchParams.set('cycle', state.cycle);
  history.replaceState(null, '', url);
}

function paintGo(){
  const go = $('#co-go');
  const promo = state.promo;
  go.hidden = !!(status.configured && !promo?.free);             // формата на Stripe има свой бутон
  if(promo?.free){
    go.disabled = false;
    go.textContent = promo.months === 1
      ? t('Активирай „{план}“ безплатно — 1 месец', {план: plan().name})
      : t('Активирай „{план}“ безплатно — {брой} месеца', {план: plan().name, брой: promo.months});
  }else{
    go.disabled = true;
    go.textContent = promo ? t('Отстъпката важи при плащане с карта') : t('Въведете промо код');
  }
}

$('#co-plans').addEventListener('change', event => {
  if(event.target.name !== 'plan') return;
  state.plan = event.target.value;
  recheck();
});
$$('.co-cycle button').forEach(b => b.addEventListener('click', () => { state.cycle = b.dataset.cycle; recheck(); }));

/* ---------- промо кодът ---------- */
async function applyCode(code){
  try{
    state.promo = await post('/api/billing/promo', {code, plan: state.plan, cycle: state.cycle});
    $('#co-code-box').hidden = true;
    $('#co-applied').hidden = false;
    $('#co-applied-code').textContent = state.promo.code;
    $('#co-applied-text').textContent = state.promo.free
      ? (state.promo.months === 1 ? t('безплатно за 1 месец') : t('безплатно за {брой} месеца', {брой: state.promo.months}))
      : t('−{процент} %', {процент: state.promo.percent});
    say(state.promo.free ? t('Кодът важи.') : (status.configured ? t('Кодът важи — отстъпката е в сумата.')
                                                              : t('Кодът дава отстъпка — тя важи при плащане с карта, което се включва скоро.')),
        state.promo.free || status.configured ? 'ok' : '');
    return true;
  }catch(error){
    state.promo = null;
    say(error.message, 'bad');
    const field = $('#co-code');
    field.classList.remove('shake'); void field.offsetWidth; field.classList.add('shake');
    return false;
  }finally{
    render();
    mountStripe();
  }
}
$('#co-apply').addEventListener('click', () => {
  const code = $('#co-code').value.trim();
  if(!code){ say(t('Въведете промо код.'), 'bad'); $('#co-code').focus(); return; }
  applyCode(code);
});
$('#co-code').addEventListener('keydown', event => { if(event.key === 'Enter'){ event.preventDefault(); $('#co-apply').click(); } });
$('#co-remove').addEventListener('click', () => {
  state.promo = null;
  $('#co-applied').hidden = true;
  $('#co-code-box').hidden = false;
  $('#co-code').value = '';
  say('');
  render();
  mountStripe();
  $('#co-code').focus();
});
/* смяна на плана или периода — кодът може да важи само за някои планове */
async function recheck(){
  if(state.promo){ await applyCode(state.promo.code); return; }
  render();
  mountStripe();
}

/* ---------- активиране с код ---------- */
$('#co-go').addEventListener('click', async () => {
  if(!state.promo?.free) return;
  const go = $('#co-go');
  go.disabled = true;
  go.classList.add('busy');
  try{
    const r = await post('/api/billing/promo', {code: state.promo.code, plan: state.plan, cycle: state.cycle, apply: true});
    const до = new Date(r.until * 1000).toLocaleDateString(locale, {day: 'numeric', month: 'long', year: 'numeric'});
    $('#co-done-title').textContent = t('Планът „{план}“ е активен', {план: plan().name});
    $('#co-done-text').textContent = t('Безплатно до {дата} — {брой} генерирания на месец и трите стила.', {дата: до, брой: plan().limit});
    $('#co-grid').hidden = true;
    $('#co-done').hidden = false;
    $$('.co-steps li').forEach(li => { li.className = li.dataset.step === '3' ? 'on' : 'done'; });
    scrollTo({top: 0, behavior: 'smooth'});
  }catch(error){
    say(error.message, 'bad');
    go.disabled = false;
  }finally{
    go.classList.remove('busy');
  }
});

/* ---------- картата: формата на Stripe, когато плащането е включено ---------- */
const APPEARANCE = {
  theme: 'stripe', labels: 'auto', inputs: 'spaced',
  variables: {borderRadius: '4px', colorBackground: '#ffffff', colorDanger: '#df1b41', colorPrimary: '#0570de',
              colorSuccess: '#00c853', colorText: '#30313d', fontFamily: 'default', fontSizeBase: '16px', spacingUnit: '4px'},
};
let payForm = null, mounting = 0;
async function mountStripe(){
  const host = $('#checkout-form');
  const show = status.configured && !state.promo?.free && typeof Stripe === 'function';
  host.hidden = !show;
  $('#co-card-off').hidden = show;
  if(!show){ try{ payForm?.unmount?.(); }catch{ /* вече я няма */ } payForm = null; return; }
  const ticket = ++mounting;                       // последната смяна печели
  try{
    const {client_secret, publishable_key} = await post('/api/billing/checkout',
      {plan: state.plan, cycle: state.cycle, code: state.promo?.code || null});
    if(ticket !== mounting) return;
    try{ payForm?.unmount?.(); }catch{ /* вече я няма */ }
    host.replaceChildren();
    const stripe = Stripe(publishable_key, {betas: ['custom_checkout_payment_form_1']});
    const checkout = stripe.initCheckoutFormSdk({clientSecret: Promise.resolve(client_secret), appearance: APPEARANCE});
    payForm = checkout.createForm({layout: 'expanded'});
    payForm.mount('#checkout-form');
    const loaded = await checkout.loadActions();
    if(loaded.type !== 'success'){ say(loaded.error?.message || t('Формата за плащане не се зареди — опитайте пак.'), 'bad'); return; }
    payForm.on('confirm', async event => {
      try{
        const result = await loaded.actions.confirm({formConfirmEvent: event});
        if(result?.type === 'error') say(result.error.message, 'bad');
      }catch(error){
        console.error('Payment confirmation error:', error);
        say(t('Плащането не мина — проверете данните и опитайте пак.'), 'bad');
      }
    });
  }catch(error){
    say(error.message, 'bad');
    host.hidden = true;
    $('#co-card-off').hidden = false;
  }
}

/* ---------- начало ---------- */
async function main(){
  let user;
  try{ ({user} = await api('/api/auth/me')); }catch{ user = null; }
  if(!user){ location.assign('/login?next=' + encodeURIComponent(location.pathname + location.search)); return; }
  me = user;
  $('#co-name').textContent = me.name;
  $('#co-email').textContent = me.email;
  $('#co-avatar').innerHTML = me.avatar ? `<img src="${text(me.avatar)}" alt="">`
                                        : `<i>${text((me.name.trim()[0] || '?').toUpperCase())}</i>`;
  $('#co-switch').href = '/login?next=' + encodeURIComponent(location.pathname + location.search);
  $('#co-switch').addEventListener('click', async event => {      // друг профил — първо изход
    event.preventDefault();
    await fetch('/api/auth/logout', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: '{}'});
    location.assign($('#co-switch').href);
  });
  [pricing, status] = await Promise.all([api('/api/pricing'), api('/api/billing/status').catch(() => ({configured: false}))]);
  $$('.co-steps li').forEach(li => { li.className = li.dataset.step === '1' ? 'done' : li.dataset.step === '2' ? 'on' : ''; });
  render();
  mountStripe();
  const code = params.get('code');
  if(code){ $('#co-code').value = code; applyCode(code); }
}
main();

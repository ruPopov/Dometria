/* Страницата за плащане — /checkout?plan=pro&cycle=year.
   Вляво поръчката: планът, периодът, какво включва, сумата. Вдясно
   плащането: профилът, промо кодът и PayPal. Код от 100 % взима плана
   веднага (/api/billing/promo); бутоните на PayPal (с PayPal профил или с
   карта) се показват, само когато PayPal има ключове и планове — иначе мястото
   им казва „Скоро“ и нищо не се натиска. */
import {$, $$, api, euro, lang, locale, t, text} from './site.js';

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
  const отстъпка = promo?.free ? цена : 0;                // частична отстъпка при PayPal няма
  $('#co-line-name').textContent = `ArchiStudio ${p.name} — ${state.cycle === 'year' ? t('годишно') : t('месечно')}`;
  $('#co-line-price').textContent = money(цена);
  $('#co-discount-row').hidden = !promo?.free;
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
  go.hidden = !!(status.configured && !promo?.free);             // PayPal има свои бутони
  if(promo?.free){
    go.disabled = false;
    go.textContent = promo.months === 1
      ? t('Активирай „{план}“ безплатно — 1 месец', {план: plan().name})
      : t('Активирай „{план}“ безплатно — {брой} месеца', {план: plan().name, брой: promo.months});
  }else{
    go.disabled = true;
    go.textContent = promo ? t('Отстъпката не важи при PayPal') : t('Въведете промо код');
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
    say(state.promo.free ? t('Кодът важи.') : t('Този код дава отстъпка, а при PayPal отстъпки засега няма — сумата е пълната.'),
        state.promo.free ? 'ok' : '');
    return true;
  }catch(error){
    state.promo = null;
    say(error.message, 'bad');
    const field = $('#co-code');
    field.classList.remove('shake'); void field.offsetWidth; field.classList.add('shake');
    return false;
  }finally{
    render();
    mountPayPal();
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
  mountPayPal();
  $('#co-code').focus();
});
/* смяна на плана или периода — кодът може да важи само за някои планове */
async function recheck(){
  if(state.promo){ await applyCode(state.promo.code); return; }
  render();
  mountPayPal();
}

function showDone(title, body){
  $('#co-done-title').textContent = title;
  $('#co-done-text').textContent = body;
  $('#co-grid').hidden = true;
  $('#co-done').hidden = false;
  $$('.co-steps li').forEach(li => { li.className = li.dataset.step === '3' ? 'on' : 'done'; });
  scrollTo({top: 0, behavior: 'smooth'});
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
    showDone(t('Планът „{план}“ е активен', {план: plan().name}),
             t('Безплатно до {дата} — {брой} генерирания на месец и трите стила.', {дата: до, брой: plan().limit}));
  }catch(error){
    say(error.message, 'bad');
    go.disabled = false;
  }finally{
    go.classList.remove('busy');
  }
});

/* ---------- PayPal: бутоните, когато плащането е включено ----------
   Абонаментът се създава на сървъра (/api/billing/subscribe — с номера на
   профила), PayPal иска одобрение, после сървърът го проверява в самия PayPal
   (/api/billing/confirm) и включва плана. Планът и периодът се четат при
   натискането — бутоните не се рисуват наново при всяка смяна. */
let paypalReady = null, paypalShown = false;
function loadPayPal(){
  paypalReady ||= new Promise((resolve, reject) => {
    const script = document.createElement('script');
    const query = new URLSearchParams({'client-id': status.client_id, vault: 'true', intent: 'subscription',
                                       currency: 'EUR', components: 'buttons', locale: lang === 'bg' ? 'bg_BG' : 'en_GB'});
    script.src = 'https://www.paypal.com/sdk/js?' + query;
    script.onload = () => resolve(window.paypal);
    script.onerror = () => { paypalReady = null; reject(new Error(t('PayPal не се зареди — опитайте пак.'))); };
    document.head.appendChild(script);
  });
  return paypalReady;
}
async function mountPayPal(){
  const host = $('#paypal-buttons');
  const show = !!(status.configured && status.client_id && !state.promo?.free);
  host.hidden = !show;
  $('#co-card-off').hidden = show;
  if(!show || paypalShown) return;
  try{
    const paypal = await loadPayPal();
    paypalShown = true;
    await paypal.Buttons({
      style: {layout: 'vertical', shape: 'rect', color: 'gold', label: 'subscribe', height: 45},
      createSubscription: async () => (await post('/api/billing/subscribe', {plan: state.plan, cycle: state.cycle})).id,
      onApprove: async data => {
        say(t('Проверяваме абонамента…'));
        try{
          const r = await post('/api/billing/confirm', {subscription_id: data.subscriptionID});
          const p = pricing.plans.find(x => x.id === r.plan) || plan();
          showDone(t('Планът „{план}“ е активен', {план: p.name}),
                   state.cycle === 'year'
                     ? t('Абонаментът се подновява всяка година през PayPal — спирате го по всяко време от PayPal.')
                     : t('Абонаментът се подновява всеки месец през PayPal — спирате го по всяко време от PayPal.'));
        }catch(error){ say(error.message, 'bad'); }
      },
      onCancel: () => say(t('Плащането е прекъснато — нищо не е таксувано.')),
      onError: error => { console.error('PayPal:', error); say(t('PayPal върна грешка — опитайте пак.'), 'bad'); },
    }).render('#paypal-buttons');
  }catch(error){
    paypalShown = false;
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
  mountPayPal();
  const code = params.get('code');
  if(code){ $('#co-code').value = code; applyCode(code); }
}
main();

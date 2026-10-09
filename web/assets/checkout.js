/* Страницата за плащане — /checkout?plan=pro&cycle=year.
   Вляво поръчката: планът, периодът, какво включва, сумата. Вдясно
   плащането: профилът, промо кодът и картата. Код от 100 % взима плана
   веднага (/api/billing/promo); бутоните на PayPal (с PayPal профил или с
   карта) се показват, когато PayPal има ключове и планове — дотогава на
   мястото им е формата за карта. Тя се попълва и проверява изцяло тук, в
   браузъра: данните ѝ не се пращат никъде, а натиснато „Плати“ казва
   честно, че с карта още не се плаща. */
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

const paypalOn = () => !!(status.configured && status.client_id);

function paintGo(){
  if(!pricing) return;
  const go = $('#co-go');
  const promo = state.promo;
  go.hidden = !!(paypalOn() && !promo?.free);                    // PayPal има свои бутони
  if(promo?.free){
    go.disabled = false;
    go.textContent = promo.months === 1
      ? t('Активирай „{план}“ безплатно — 1 месец', {план: plan().name})
      : t('Активирай „{план}“ безплатно — {брой} месеца', {план: plan().name, брой: promo.months});
  }else{
    const ready = !Object.keys(cardErrors()).length;
    go.disabled = !ready;
    go.textContent = ready ? t('Плати {сума}', {сума: money(Math.round(priceOf(plan()) * 100) / 100)}) : t('Попълнете всички полета');
  }
}

/* какво се вижда за плащане: бутоните на PayPal, формата за карта или нищо
   (с код от 100 % карта не трябва) */
function paintMethod(){
  const free = !!state.promo?.free;
  $('#co-method').hidden = free;
  $('#co-nocard').hidden = !free;
  $('#paypal-buttons').hidden = !paypalOn();
  $('#cc').hidden = paypalOn();
  $('#co-method-title').textContent = paypalOn() ? t('PayPal или карта') : t('Дебитна или кредитна карта');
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
    paintMethod();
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
  paintMethod();
  mountPayPal();
  $('#co-code').focus();
});
/* смяна на плана или периода — кодът може да важи само за някои планове */
async function recheck(){
  sayPay('');
  if(state.promo){ await applyCode(state.promo.code); return; }
  render();
}

function showDone(title, body){
  $('#co-done-title').textContent = title;
  $('#co-done-text').textContent = body;
  $('#co-grid').hidden = true;
  $('#co-done').hidden = false;
  $$('.co-steps li').forEach(li => { li.className = li.dataset.step === '3' ? 'on' : 'done'; });
  scrollTo({top: 0, behavior: 'smooth'});
}

/* ---------- „Плати“ / „Активирай“ ---------- */
$('#co-go').addEventListener('click', () => state.promo?.free ? activate() : payByCard());

async function activate(){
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
}

/* ---------- картата ----------
   Номерът се подрежда по марката (Amex 4-6-5, останалите по 4), марката се
   познава по първите цифри, проверката е по Luhn; срокът — да не е минал;
   CVV — 3 цифри (Amex — 4). Грешка се показва, след като полето е напуснато. */
const BRANDS = [
  {id: 'amex', re: /^3[47]/, lengths: [15], gaps: [4, 10], cvv: 4},
  {id: 'visa', re: /^4/, lengths: [13, 16, 19], gaps: [4, 8, 12, 16], cvv: 3},
  {id: 'mastercard', re: /^(5[1-5]|2[2-7])/, lengths: [16], gaps: [4, 8, 12], cvv: 3},
  {id: 'discover', re: /^(6011|65|64[4-9])/, lengths: [16, 19], gaps: [4, 8, 12, 16], cvv: 3},
  {id: 'maestro', re: /^(5[06-9]|6\d)/, lengths: [12, 13, 14, 15, 16, 17, 18, 19], gaps: [4, 8, 12, 16], cvv: 3},
];
const ANY = {id: '', lengths: [16], gaps: [4, 8, 12], cvv: 3};
const LOGO = {visa: '<span class="visa">VISA</span>', mastercard: '<span class="mc"><i></i><i></i></span>',
              maestro: '<span class="mc ms"><i></i><i></i></span>', amex: '<span class="ax">AMEX</span>',
              discover: '<span class="dc">DISCOVER</span>'};
const digitsOf = () => $('#cc-number').value.replace(/\D/g, '');
const brandOf = digits => BRANDS.find(b => b.re.test(digits)) || ANY;
const touched = new Set();

function luhn(digits){
  let sum = 0;
  for(let i = 0; i < digits.length; i++){
    let n = +digits[digits.length - 1 - i];
    if(i % 2){ n *= 2; if(n > 9) n -= 9; }
    sum += n;
  }
  return sum % 10 === 0;
}

function group(digits, gaps){
  let out = '';
  [...digits].forEach((d, i) => { out += (gaps.includes(i) ? ' ' : '') + d; });
  return out;
}

function cardErrors(){
  const digits = digitsOf(), brand = brandOf(digits), errors = {};
  if(!brand.lengths.includes(digits.length) || !luhn(digits)) errors.number = t('Номерът на картата не е верен.');
  if(!/\p{L}.*\p{L}/u.test($('#cc-name').value)) errors.name = t('Въведете името, както е на картата.');
  const month = +$('#cc-month').value, year = +$('#cc-year').value, now = new Date();
  if(!month || !year) errors.exp = t('Изберете месец и година.');
  else if(year < now.getFullYear() || (year === now.getFullYear() && month < now.getMonth() + 1)) errors.exp = t('Картата е изтекла.');
  if($('#cc-cvv').value.length !== brand.cvv) errors.cvv = t('Нужни са {брой} цифри от гърба.', {брой: brand.cvv});
  return errors;
}

function paintErrors(){
  const errors = cardErrors();
  for(const field of ['number', 'name', 'exp', 'cvv']){
    const box = $(`.cc-field[data-field="${field}"]`), shown = touched.has(field) && errors[field];
    box.classList.toggle('bad', !!shown);
    box.classList.toggle('ok', touched.has(field) && !errors[field]);
    $(`#cc-${field}-err`).textContent = shown || '';
    box.querySelectorAll('input, select').forEach(el => el.setAttribute('aria-invalid', String(!!shown)));
  }
}

/* картата отпред: цифра по цифра; средните осем се скриват, щом номерът не се пише */
let shownNumber = '';
function paintCard(){
  const digits = digitsOf(), brand = brandOf(digits);
  const card = $('#cc-card');
  card.dataset.brand = brand.id;
  $('#cc-brand').innerHTML = $('#cc-brand-back').innerHTML = LOGO[brand.id] || '';
  const length = Math.max(brand.lengths.find(l => l >= digits.length) || brand.lengths.at(-1), digits.length);
  const typing = document.activeElement === $('#cc-number');
  let html = '';
  for(let i = 0; i < length; i++){
    if(brand.gaps.includes(i)) html += '<span class="gap"> </span>';
    const d = digits[i];
    const hide = d && !typing && i >= 4 && i < length - 4;
    const fresh = d && d !== shownNumber[i] ? ' in' : '';
    html += d ? `<span class="${fresh.trim()}">${hide ? '•' : d}</span>` : '<span class="ph">#</span>';
  }
  shownNumber = digits;
  $('#cc-number-view').innerHTML = html;
  const name = $('#cc-name').value.trim();
  $('#cc-name-view').textContent = name || t('ИМЕ ФАМИЛИЯ');
  $('#cc-name-view').classList.toggle('ph', !name);
  const month = $('#cc-month').value, year = $('#cc-year').value;
  $('#cc-exp-view').textContent = month || year ? `${month || t('ММ')}/${year ? year.slice(-2) : t('ГГ')}` : t('ММ/ГГ');
  $('#cc-exp-view').classList.toggle('ph', !(month && year));
  $('#cc-cvv-view').textContent = '•'.repeat($('#cc-cvv').value.length);
  ['cc-month', 'cc-year'].forEach(id => $('#' + id).classList.toggle('empty', !$('#' + id).value));
}

/* рамката върху частта от картата, която се попълва */
const TARGET = {'cc-number': '#cc-number-view', 'cc-name': '.cc-holder', 'cc-month': '.cc-expires', 'cc-year': '.cc-expires'};
function paintFocus(){
  const id = document.activeElement?.id;
  $('#cc-card').classList.toggle('flipped', id === 'cc-cvv');
  const ring = $('#cc-focus'), target = TARGET[id] && $(TARGET[id]);
  ring.classList.toggle('on', !!target);
  if(!target) return;
  let x = 0, y = 0;                                                   // отместванията не зависят от обръщането
  for(let n = target; n && n !== ring.offsetParent; n = n.offsetParent){ x += n.offsetLeft; y += n.offsetTop; }
  Object.assign(ring.style, {left: x - 2 + 'px', top: y - 2 + 'px',
                             width: target.offsetWidth + 4 + 'px', height: target.offsetHeight + 4 + 'px'});
}

function cardChanged(){
  paintCard();
  paintErrors();
  paintGo();
  sayPay('');
}

$('#cc-number').addEventListener('input', event => {
  const input = event.target;
  const before = input.value.slice(0, input.selectionStart).replace(/\D/g, '').length;
  let digits = digitsOf();
  const brand = brandOf(digits);
  digits = digits.slice(0, Math.max(...brand.lengths));
  input.value = group(digits, brand.gaps);
  if(document.activeElement === input){                               // курсорът — след същата цифра
    let at = 0;
    for(let seen = 0; at < input.value.length && seen < before; at++) if(/\d/.test(input.value[at])) seen++;
    input.setSelectionRange(at, at);
  }
  const cvv = $('#cc-cvv');
  cvv.maxLength = brand.cvv;
  cvv.value = cvv.value.slice(0, brand.cvv);
  cardChanged();
  paintFocus();
});
$('#cc-name').addEventListener('input', event => {
  event.target.value = event.target.value.replace(/[^\p{L}\s'.-]/gu, '').replace(/\s{2,}/g, ' ').trimStart();
  cardChanged();
  paintFocus();
});
$('#cc-cvv').addEventListener('input', event => {
  event.target.value = event.target.value.replace(/\D/g, '').slice(0, brandOf(digitsOf()).cvv);
  cardChanged();
});
['cc-month', 'cc-year'].forEach(id => $('#' + id).addEventListener('change', () => {
  if($('#cc-month').value && $('#cc-year').value) touched.add('exp');
  cardChanged();
  paintFocus();
}));
$('#cc').addEventListener('focusin', () => { paintCard(); paintFocus(); });
$('#cc').addEventListener('focusout', event => {
  const box = event.target.closest('.cc-field');                      // месец → година не е „напуснато“
  if(box && event.target.value && !box.contains(event.relatedTarget)) touched.add(box.dataset.field);
  setTimeout(() => { paintCard(); paintFocus(); paintErrors(); });     // фокусът вече е другаде
});
addEventListener('resize', paintFocus);

function fillDates(){
  const months = Array.from({length: 12}, (_, i) => String(i + 1).padStart(2, '0'));
  const first = new Date().getFullYear();
  const years = Array.from({length: 12}, (_, i) => String(first + i));
  $('#cc-month').insertAdjacentHTML('beforeend', months.map(m => `<option value="${m}">${m}</option>`).join(''));
  $('#cc-year').insertAdjacentHTML('beforeend', years.map(y => `<option value="${y}">${y}</option>`).join(''));
}

function sayPay(message, kind = ''){
  const box = $('#co-pay-msg');
  box.textContent = message;
  box.className = 'co-msg co-pay-msg' + (kind ? ' ' + kind : '');
}

/* „Плати“ — докато PayPal не е включен, с карта не се плаща: казваме го
   направо, без да пращаме данните никъде */
function payByCard(){
  ['number', 'name', 'exp', 'cvv'].forEach(f => touched.add(f));
  paintErrors();
  if(Object.keys(cardErrors()).length){ $('.cc-field.bad input, .cc-field.bad select')?.focus(); return; }
  sayPay(t('Плащането с карта още не е включено — нищо не е таксувано и данните на картата не са изпратени никъде. Засега плановете се взимат с промо код.'));
}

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
  if(!paypalOn() || state.promo?.free || paypalShown) return;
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
  fillDates();
  paintCard();
  render();
  paintMethod();
  mountPayPal();
  const code = params.get('code');
  if(code){ $('#co-code').value = code; applyCode(code); }
}
main();

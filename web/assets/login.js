/* Вход и регистрация: първо имейлът, после — според това дали има профил —
   паролата или нов профил. Google и Discord отиват през сървъра
   (/auth/google, /auth/discord); ако входът не е настроен, бутонът го казва.

   Линиите отляво са „FloatingPaths" от „Auth Page" на Efferd (21st.dev):
   същите криви в две огледални групи. Рисуват се веднъж и стоят — в
   оригинала всяка линия се движи сама (pathOffset), а това кара браузъра
   да прерисува половин екран на всеки кадър и страницата лагваше. Тук
   се движи само целият слой, с CSS transform (видеокартата, без
   прерисуване). */
import {$, $$, api, reducedMotion, t} from './site.js';
import {langSwitch} from './i18n.js';

const params = new URLSearchParams(location.search);
const next = (n => n && n.startsWith('/') && !n.startsWith('//') ? n : '/upload')(params.get('next'));

// --- стъпките -----------------------------------------------------------------
const steps = $('.auth-steps');
const order = ['start', 'login', 'sent', 'register', 'code', 'provider', 'done'];
let current = $('.auth-step.on');
let email = '';

function go(name){
  const target = $(`.auth-step[data-step="${name}"]`);
  if(!target || target === current) return;
  const back = order.indexOf(name) < order.indexOf(current.dataset.step);
  $$('[data-email]').forEach(el => { el.textContent = email; });
  if(reducedMotion()){
    current.hidden = true; current.classList.remove('on');
    target.hidden = false; target.classList.add('on');
    current = target;
    focusFirst(target);
    return;
  }
  const from = current;
  steps.style.height = steps.offsetHeight + 'px';
  from.classList.toggle('back', back);
  target.classList.toggle('back', back);
  from.classList.add('leaving');
  from.classList.remove('on');
  target.hidden = false;
  target.classList.add('entering', 'on');
  steps.style.height = target.offsetHeight + 'px';
  requestAnimationFrame(() => requestAnimationFrame(() => target.classList.remove('entering')));
  setTimeout(() => {
    from.hidden = true;
    from.classList.remove('leaving', 'back');
    target.classList.remove('back');
    steps.style.height = '';
  }, 460);
  current = target;
  setTimeout(() => focusFirst(target), 200);
}
function focusFirst(step){
  const field = $('input:not([type=hidden])', step);
  if(field) field.focus({preventScroll: true});
}
$$('[data-back]').forEach(button => button.addEventListener('click', () => {
  go('start');
  $('#auth-email').select();
}));

function busy(form, on){                       // докато чака — не се натиска втори път
  const button = $('.auth-submit', form);
  if(!button) return;
  button.classList.toggle('busy', on);
  button.disabled = on;
  button.setAttribute('aria-busy', String(on));
}
function fail(form, message, field){
  const box = $('.auth-error', form);
  box.textContent = message;
  box.hidden = false;
  box.style.animation = 'none'; void box.offsetWidth; box.style.animation = '';
  if(field){
    const wrap = field.closest('.auth-field');
    wrap.classList.remove('bad'); void wrap.offsetWidth; wrap.classList.add('bad');
    field.setAttribute('aria-invalid', 'true');
    field.focus();
  }
}
function clear(form){
  $('.auth-error', form).hidden = true;
  $$('.auth-field.bad', form).forEach(f => f.classList.remove('bad'));
  $$('[aria-invalid]', form).forEach(f => f.removeAttribute('aria-invalid'));
}
$$('.auth-field input').forEach(input => input.addEventListener('input', () => {
  input.closest('.auth-field').classList.remove('bad');
  input.removeAttribute('aria-invalid');
}));

const post = (path, body) => api(path, {method: 'POST', headers: {'Content-Type': 'application/json'},
                                        body: JSON.stringify(body)});

function done(user, fresh){
  $('[data-done-title]').textContent = fresh ? t('Профилът е създаден') : t('Здравейте, {име}', {име: user.name});
  go('done');
  setTimeout(() => location.assign(next), reducedMotion() ? 300 : 1500);
}

// 1. имейлът
const start = $('.auth-step[data-step="start"]');
start.addEventListener('submit', async event => {
  event.preventDefault();
  clear(start);
  const input = $('#auth-email');
  email = input.value.trim().toLowerCase();
  if(!/^[^@\s]+@[^@\s]+\.[^@\s]{2,}$/.test(email)) return fail(start, t('Въведете валиден имейл адрес — например ime@primer.bg.'), input);
  busy(start, true);
  try{
    const status = await post('/api/auth/check', {email});
    if(!status.exists) go('register');
    else if(status.password) go('login');
    else{
      // профил без парола — бутоните на доставчиците, с които е влизал
      const ways = (status.providers || []).filter(p => p === 'google' || p === 'discord');
      if(!ways.length) ways.push('google');
      $('[data-provider-buttons]').replaceChildren(...ways.map(p => $(`.auth-provider[data-provider="${p}"]`, start).cloneNode(true)));
      $$('[data-provider-buttons] .auth-provider').forEach(wireProvider);
      $('[data-provider-title]').textContent = ways.length > 1 ? t('Този имейл влиза с Google или Discord')
        : ways[0] === 'discord' ? t('Този имейл влиза с Discord') : t('Този имейл влиза с Google');
      go('provider');
    }
  }catch(error){
    fail(start, error.message);
  }finally{
    busy(start, false);
  }
});

// 2а. вход
const loginForm = $('.auth-step[data-step="login"]');
loginForm.addEventListener('submit', async event => {
  event.preventDefault();
  clear(loginForm);
  const input = $('#auth-password');
  if(!input.value) return fail(loginForm, t('Въведете паролата.'), input);
  busy(loginForm, true);
  try{
    const reply = await post('/api/auth/login', {email, password: input.value});
    if(reply.verify) askCode(reply.verify);         // двуфакторна защита — код на имейла
    else done(reply.user, false);
  }catch(error){
    input.select();
    fail(loginForm, error.message, input);
  }finally{
    busy(loginForm, false);
  }
});

// 2г. забравена парола — писмо с връзка (core/password_reset.py); „Изпрати отново“ след минута
const sent = $('.auth-step[data-step="sent"]');
const resend = $('[data-resend]', sent);
let wait = null;
function cooldown(seconds = 60){
  clearInterval(wait);
  let left = seconds;
  const tick = () => {
    resend.disabled = left > 0;
    $('span', resend).textContent = left > 0 ? t('Изпрати отново след {сек} с', {сек: left}) : t('Изпрати отново');
    if(left-- <= 0) clearInterval(wait);
  };
  tick();
  wait = setInterval(tick, 1000);
}
async function forgot(button, form){
  button.classList.add('busy');
  button.disabled = true;
  try{
    await post('/api/auth/forgot', {email});
    return true;
  }catch(error){
    fail(form, error.message);
    return false;
  }finally{
    button.classList.remove('busy');
    button.disabled = false;
  }
}
$('[data-forgot]').addEventListener('click', async event => {
  clear(loginForm);
  if(await forgot(event.currentTarget, loginForm)){
    $('[data-resent]', sent).hidden = true;
    sent.classList.remove('play'); void sent.offsetWidth; sent.classList.add('play');
    go('sent');
    cooldown();
  }
});
resend.addEventListener('click', async () => {
  clear(sent);
  if(await forgot(resend, sent)){
    const ok = $('[data-resent]', sent);
    ok.textContent = t('Изпратихме го отново.');
    ok.hidden = false;
    sent.classList.remove('play'); void sent.offsetWidth; sent.classList.add('play');
    cooldown();
  }
});
$('[data-back-login]', sent).addEventListener('click', () => go('login'));

// 2б. регистрация
const registerForm = $('.auth-step[data-step="register"]');
const meter = $('.auth-meter');
const LEVELS = ['', t('слаба'), t('става'), t('добра'), t('силна')];
$('#auth-new-password').addEventListener('input', event => {
  const v = event.target.value;
  let level = 0;
  if(v.length >= 8) level = 1;
  if(level && v.length >= 10 && /[a-zа-я]/i.test(v) && /\d/.test(v)) level = 2;
  if(level >= 2 && (/[^\p{L}\d]/u.test(v) || (/[a-zа-я]/.test(v) && /[A-ZА-Я]/.test(v)))) level = 3;
  if(level >= 3 && v.length >= 14) level = 4;
  if(v && !level) level = 1;
  meter.dataset.level = String(level);
  $('span', meter).textContent = v.length && v.length < 8 ? t('още {брой}', {брой: 8 - v.length}) : LEVELS[level];
});
registerForm.addEventListener('submit', async event => {
  event.preventDefault();
  clear(registerForm);
  const input = $('#auth-new-password');
  if(input.value.length < 8) return fail(registerForm, t('Паролата трябва да е поне 8 знака.'), input);
  busy(registerForm, true);
  try{
    const reply = await post('/api/auth/register', {email, password: input.value, name: $('#auth-name').value});
    if(reply.verify) askCode(reply.verify);         // профилът идва с кода от имейла
    else done(reply.user, true);
  }catch(error){
    fail(registerForm, error.message, error.status === 409 ? null : input);
  }finally{
    busy(registerForm, false);
  }
});

// 2д. кодът от имейла (core/email_codes.py): регистрация или вход с двуфакторна защита.
// Шестте цифри се изпращат сами; „Изпрати нов код“ — след 45 секунди.
const codeForm = $('.auth-step[data-step="code"]');
const codeInput = $('#auth-code');
const codeResend = $('[data-code-resend]', codeForm);
let ticket = '', codePurpose = 'login', codeWait = null;
function askCode(verify){
  ticket = verify.ticket;
  codePurpose = verify.purpose === 'register' ? 'register' : 'login';
  $$('[data-code-for]', codeForm).forEach(el => { el.hidden = el.dataset.codeFor !== codePurpose; });
  codeInput.value = '';
  $('[data-code-sent]', codeForm).hidden = true;
  clear(codeForm);
  go('code');
  codeCooldown();
}
function codeCooldown(seconds = 45){
  clearInterval(codeWait);
  let left = seconds;
  const tick = () => {
    codeResend.disabled = left > 0;
    $('span', codeResend).textContent = left > 0 ? t('Нов код след {сек} с', {сек: left}) : t('Изпрати нов код');
    if(left-- <= 0) clearInterval(codeWait);
  };
  tick();
  codeWait = setInterval(tick, 1000);
}
codeInput.addEventListener('input', () => {
  const digits = codeInput.value.replace(/\D/g, '').slice(0, 6);
  if(codeInput.value !== digits) codeInput.value = digits;
  if(digits.length === 6 && !codeForm.querySelector('.auth-submit').disabled) codeForm.requestSubmit();
});
codeForm.addEventListener('submit', async event => {
  event.preventDefault();
  clear(codeForm);
  const code = codeInput.value.replace(/\D/g, '');
  if(code.length !== 6) return fail(codeForm, t('Въведете 6-цифрения код от писмото.'), codeInput);
  busy(codeForm, true);
  try{
    const {user} = await post('/api/auth/verify', {ticket, code});
    done(user, codePurpose === 'register');
  }catch(error){
    codeInput.select();
    fail(codeForm, error.message, codeInput);
  }finally{
    busy(codeForm, false);
  }
});
codeResend.addEventListener('click', async () => {
  clear(codeForm);
  codeResend.classList.add('busy');
  codeResend.disabled = true;
  try{
    await post('/api/auth/resend', {ticket});
    const ok = $('[data-code-sent]', codeForm);
    ok.textContent = t('Пратихме нов код.');
    ok.hidden = false;
    codeInput.value = '';
    codeInput.focus();
    codeCooldown();
  }catch(error){
    fail(codeForm, error.message);
    codeResend.disabled = false;
  }finally{
    codeResend.classList.remove('busy');
  }
});
// след Google/Discord с двуфакторна защита сървърът праща тук с #verify=<знак>
const fromGoogle = /^#verify=([\w-]+)$/.exec(location.hash);
if(fromGoogle){
  history.replaceState(null, '', location.pathname + location.search);     // знакът — не в историята
  api('/api/auth/challenge?t=' + encodeURIComponent(fromGoogle[1]))
    .then(info => { email = info.email; askCode({ticket: fromGoogle[1], purpose: info.purpose}); })
    .catch(error => fail(start, error.message));
}

// 2в. профил само с Google/Discord — може да си зададе и парола: връзка по имейла (като „Забравена парола“)
const providerStep = $('.auth-step[data-step="provider"]');
$('[data-provider-password]', providerStep).addEventListener('click', async event => {
  clear(providerStep);
  if(await forgot(event.currentTarget, providerStep)){
    $('[data-resent]', sent).hidden = true;
    sent.classList.remove('play'); void sent.offsetWidth; sent.classList.add('play');
    go('sent');
    cooldown();
  }
});

// показване на паролата
$$('.auth-eye').forEach(button => button.addEventListener('click', () => {
  const input = $('input', button.closest('.auth-field'));
  const show = input.type === 'password';
  input.type = show ? 'text' : 'password';
  button.setAttribute('aria-pressed', String(show));
  button.setAttribute('aria-label', show ? t('Скрий паролата') : t('Покажи паролата'));
  input.focus();
}));

// --- Google и Discord ---------------------------------------------------------------
const ready = {};
function wireProvider(link){
  const provider = link.dataset.provider;
  link.href = `/auth/${provider}?next=${encodeURIComponent(next)}`;
  link.onclick = event => {
    if(ready[provider]) return;
    event.preventDefault();
    const form = link.closest('.auth-step');
    if($('.auth-error', form)) fail(form, provider === 'discord'
      ? t('Входът с Discord още не е включен на този сървър — засега влезте с имейл.')
      : t('Входът с Google още не е включен на този сървър — засега влезте с имейл.'));
    link.classList.remove('nope'); void link.offsetWidth; link.classList.add('nope');
  };
}
api('/api/auth/providers').then(p => Object.assign(ready, p)).catch(() => {});
$$('.auth-provider').forEach(wireProvider);

// грешка, върната от Google или Discord
if(params.get('error')) fail(start, params.get('error').slice(0, 160));

// езикът — горе вдясно, до „Начало“
$('.auth-home')?.after(langSwitch('auth-lang'));

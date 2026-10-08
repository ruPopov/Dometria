/* Вход и регистрация: първо имейлът, после — според това дали има профил —
   паролата или нов профил. Google отива през сървъра (/auth/google); ако
   не е настроен, бутонът го казва.

   Линиите отляво са „FloatingPaths" от „Auth Page" на Efferd (21st.dev):
   същите криви в две огледални групи. Рисуват се веднъж и стоят — в
   оригинала всяка линия се движи сама (pathOffset), а това кара браузъра
   да прерисува половин екран на всеки кадър и страницата лагваше. Тук
   се движи само целият слой, с CSS transform (видеокартата, без
   прерисуване). */
import {$, $$, api, reducedMotion, t} from './site.js';
import {langButton} from './i18n.js';

const SVG = 'http://www.w3.org/2000/svg';
const params = new URLSearchParams(location.search);
const next = (n => n && n.startsWith('/') && !n.startsWith('//') ? n : '/upload')(params.get('next'));

// --- линиите: веднъж -----------------------------------------------------------
function floatingPaths(svg){
  const position = Number(svg.dataset.position) || 1;
  const count = 28;
  for(let i = 0; i < count; i++){
    const k = i * (36 / count);
    const x = v => (v - k * 5 * position).toFixed(1);
    const y = v => v.toFixed(1);
    const d = `M-${x(380)} -${y(189 + k * 6)}C-${x(380)} -${y(189 + k * 6)} -${x(312)} ${y(216 - k * 6)} ${x(152)} ${y(343 - k * 6)}`
            + `C${x(616)} ${y(470 - k * 6)} ${x(684)} ${y(875 - k * 6)} ${x(684)} ${y(875 - k * 6)}`;
    const path = document.createElementNS(SVG, 'path');
    path.setAttribute('d', d);
    path.setAttribute('stroke-width', String(0.5 + k * 0.03));
    path.setAttribute('stroke-opacity', String(Math.min(1, 0.1 + k * 0.03)));
    svg.append(path);
  }
}
$$('.auth-paths').forEach(floatingPaths);

// --- стъпките -----------------------------------------------------------------
const steps = $('.auth-steps');
const order = ['start', 'login', 'register', 'provider', 'done'];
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

function busy(form, on){
  $('.auth-submit', form)?.classList.toggle('busy', on);
}
function fail(form, message, field){
  const box = $('.auth-error', form);
  box.textContent = message;
  box.hidden = false;
  box.style.animation = 'none'; void box.offsetWidth; box.style.animation = '';
  if(field){
    const wrap = field.closest('.auth-field');
    wrap.classList.remove('bad'); void wrap.offsetWidth; wrap.classList.add('bad');
    field.focus();
  }
}
function clear(form){
  $('.auth-error', form).hidden = true;
  $$('.auth-field.bad', form).forEach(f => f.classList.remove('bad'));
}
$$('.auth-field input').forEach(input => input.addEventListener('input', () => {
  input.closest('.auth-field').classList.remove('bad');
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
  if(!/^[^@\s]+@[^@\s]+\.[^@\s]{2,}$/.test(email)) return fail(start, t('Въведете имейл адрес — например ime@primer.bg.'), input);
  busy(start, true);
  try{
    const status = await post('/api/auth/check', {email});
    if(!status.exists) go('register');
    else if(status.password) go('login');
    else{
      $('[data-provider-buttons]').replaceChildren($('.auth-provider').cloneNode(true));
      wireGoogle($('[data-provider-buttons] .auth-provider'));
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
    const {user} = await post('/api/auth/login', {email, password: input.value});
    done(user, false);
  }catch(error){
    input.select();
    fail(loginForm, error.message, input);
  }finally{
    busy(loginForm, false);
  }
});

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
    const {user} = await post('/api/auth/register', {email, password: input.value, name: $('#auth-name').value});
    done(user, true);
  }catch(error){
    fail(registerForm, error.message, error.status === 409 ? null : input);
  }finally{
    busy(registerForm, false);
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

// --- Google ------------------------------------------------------------------------
let googleReady = false;
function wireGoogle(link){
  link.href = `/auth/google?next=${encodeURIComponent(next)}`;
  link.onclick = event => {
    if(googleReady) return;
    event.preventDefault();
    const form = link.closest('.auth-step');
    if($('.auth-error', form)) fail(form, t('Входът с Google още не е включен на този сървър — засега влезте с имейл.'));
    link.classList.remove('nope'); void link.offsetWidth; link.classList.add('nope');
  };
}
api('/api/auth/providers').then(p => { googleReady = !!p.google; }).catch(() => {});
$$('.auth-provider').forEach(wireGoogle);

// грешка, върната от Google
if(params.get('error')) fail(start, params.get('error').slice(0, 160));

// езикът — горе вдясно, до „Начало“
$('.auth-home')?.after(langButton('lang-toggle auth-lang'));

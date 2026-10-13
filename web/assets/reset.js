/* Нова парола от връзката в писмото (core/password_reset.py). Знакът от адреса
   се маха веднага от лентата на браузъра — да не остане в историята или на
   снимка на екрана; заявките го носят сами. */
import {$, $$, api, reducedMotion, t} from './site.js';
import {langSwitch} from './i18n.js';

const token = new URLSearchParams(location.search).get('t') || '';
history.replaceState(null, '', location.pathname);

const steps = $('.auth-steps');
let current = $('.auth-step.on');
function go(name){
  const target = $(`.auth-step[data-step="${name}"]`);
  if(!target || target === current) return;
  if(reducedMotion()){
    current.hidden = true; current.classList.remove('on');
    target.hidden = false; target.classList.add('on');
    current = target;
    return;
  }
  const from = current;
  steps.style.height = steps.offsetHeight + 'px';
  from.classList.add('leaving');
  from.classList.remove('on');
  target.hidden = false;
  target.classList.add('entering', 'on');
  steps.style.height = target.offsetHeight + 'px';
  requestAnimationFrame(() => requestAnimationFrame(() => target.classList.remove('entering')));
  setTimeout(() => { from.hidden = true; from.classList.remove('leaving'); steps.style.height = ''; }, 460);
  current = target;
  setTimeout(() => $('input', target)?.focus({preventScroll: true}), 200);
}
function invalid(message){
  if(message) $('[data-invalid]').textContent = message;
  go('invalid');
}

const form = $('.auth-step[data-step="form"]');
const input = $('#reset-password');
const button = $('.auth-submit', form);
function fail(message){
  const box = $('.auth-error', form);
  box.textContent = message;
  box.hidden = false;
  const wrap = input.closest('.auth-field');
  wrap.classList.remove('bad'); void wrap.offsetWidth; wrap.classList.add('bad');
  input.setAttribute('aria-invalid', 'true');
  input.focus();
}
input.addEventListener('input', () => {
  input.closest('.auth-field').classList.remove('bad');
  input.removeAttribute('aria-invalid');
  $('.auth-error', form).hidden = true;
  const v = input.value, meter = $('.auth-meter');
  let level = 0;
  if(v.length >= 8) level = 1;
  if(level && v.length >= 10 && /[a-zа-я]/i.test(v) && /\d/.test(v)) level = 2;
  if(level >= 2 && (/[^\p{L}\d]/u.test(v) || (/[a-zа-я]/.test(v) && /[A-ZА-Я]/.test(v)))) level = 3;
  if(level >= 3 && v.length >= 14) level = 4;
  if(v && !level) level = 1;
  meter.dataset.level = String(level);
  $('span', meter).textContent = v.length && v.length < 8 ? t('още {брой}', {брой: 8 - v.length})
    : ['', t('слаба'), t('става'), t('добра'), t('силна')][level];
});
$('.auth-eye').addEventListener('click', event => {
  const show = input.type === 'password';
  input.type = show ? 'text' : 'password';
  event.currentTarget.setAttribute('aria-pressed', String(show));
  event.currentTarget.setAttribute('aria-label', show ? t('Скрий паролата') : t('Покажи паролата'));
  input.focus();
});
form.addEventListener('submit', async event => {
  event.preventDefault();
  if(input.value.length < 8) return fail(t('Паролата трябва да е поне 8 знака.'));
  button.classList.add('busy');
  button.disabled = true;
  try{
    await api('/api/auth/reset', {method: 'POST', headers: {'Content-Type': 'application/json'},
                                  body: JSON.stringify({t: token, password: input.value})});
    go('done');
    setTimeout(() => location.assign('/upload'), reducedMotion() ? 300 : 1600);
  }catch(error){
    if(error.status === 410) invalid(error.message);
    else fail(error.message);
  }finally{
    button.classList.remove('busy');
    button.disabled = false;
  }
});

(async () => {
  if(!token) return invalid();
  try{
    const {email} = await api('/api/auth/reset?t=' + encodeURIComponent(token));
    $$('[data-email]').forEach(el => { el.textContent = email; });
    go('form');
  }catch(error){
    invalid(error.message);
  }
})();

$('.auth-home')?.after(langSwitch('auth-lang'));

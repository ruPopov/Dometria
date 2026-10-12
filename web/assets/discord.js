/* Верификацията в Discord — /discord?t=<знак от бота>.
   Зарежда профила (/api/auth/me) и кой Discord профил е в линка
   (/api/discord/preview — от бота), показва ролята по плана и какво
   отключва, брои докога важи линкът. „Верифицирай“ → /api/discord/verify
   и ботът слага ролята — Free, Pro или Max (core/discord.py). */
import {$, $$, api, locale, t} from './site.js';

const ROLES = {free: {icon: '🆓', name: 'Free'}, pro: {icon: '⭐', name: 'Pro'}, max: {icon: '👑', name: 'Max'}};
const INVITE = 'https://discord.gg/BhPX8GyD2b';

const main = $('#dv-main');
const token = new URLSearchParams(location.search).get('t');
let expires = Number((token || '').split('.')[1]) || 0;     // и без бота: срокът е в самия знак
let guild = null, timer = null;

const state = s => { main.dataset.state = s; };

function fail(message, invite = false){
  $('#dv-error-text').textContent = message;
  $('#dv-invite').hidden = !invite;
  $('#dv-error').hidden = false;
}

function initials(name){
  return (name || 'D').split(/[\s@._-]+/).filter(Boolean).slice(0, 2).map(w => w[0].toUpperCase()).join('') || 'D';
}

function showPlan(plan, planName){
  const role = ROLES[plan] || ROLES.free;
  main.dataset.plan = plan in ROLES ? plan : 'free';
  $('#dv-chip-icon').textContent = role.icon;
  $('#dv-chip-name').textContent = role.name;
  $('#dv-stamp-role').textContent = role.name;
  $('#dv-plan-name').textContent = planName;
  $$('.dv-unlocks li[data-paid]').forEach(li => li.classList.toggle('on', plan !== 'free'));
}

function tick(){
  const left = Math.max(0, Math.round(expires - Date.now() / 1000));
  $('#dv-left').textContent = `${Math.floor(left / 60)}:${String(left % 60).padStart(2, '0')}`;
  $('#dv-timer').classList.toggle('low', left < 120);
  if(left === 0 && main.dataset.state !== 'done'){
    clearInterval(timer);
    expire();
  }
}

function expire(){
  state('expired');
  $('#dv-link-label').textContent = t('изтекъл');
}

async function loadMe(){
  const {user} = await api('/api/auth/me');
  if(!user) return;
  $('#dv-dm-name').textContent = user.name || user.email;
  $('#dv-dm-mail').textContent = user.email;
  $('#dv-dm-initials').textContent = initials(user.name || user.email);
  if(user.avatar){
    const img = $('#dv-dm-avatar');
    img.src = user.avatar;
    img.hidden = false;
  }
  showPlan(user.plan, user.plan_name);
}

async function loadDiscord(){
  try{
    const who = await api('/api/discord/preview?t=' + encodeURIComponent(token));
    expires = who.expires || expires;
    guild = who.guild;
    $('#dv-dc-name').textContent = who.name || who.username;
    $('#dv-dc-user').textContent = '@' + who.username;
    if(who.avatar){
      const img = $('#dv-dc-avatar');
      img.src = who.avatar;
      img.hidden = false;
    }
    if(who.current){
      $('#dv-now').textContent = t('Сега в Discord: {роля}', {роля: (ROLES[who.current] || ROLES.free).name});
      $('#dv-now').hidden = false;
    }
  }catch(error){
    if(error.status === 400) return expire();          // изтекъл или подправен линк
    if(error.status === 502) fail(error.message, true); // ботът отказа — най-често не е в сървъра
    // иначе (ботът не отговаря) — страницата работи и без името от Discord
  }
}

async function load(){
  $('#dv-date').textContent = new Date().toLocaleDateString(locale, {day: '2-digit', month: '2-digit', year: 'numeric'});
  if(!token){
    $('#dv-link-label').textContent = t('няма линк');
    state('expired');
    return;
  }
  await Promise.allSettled([loadMe(), loadDiscord()]);
  if(main.dataset.state === 'expired') return;
  state('ready');
  if(expires){
    $('#dv-timer').hidden = false;
    tick();
    timer = setInterval(tick, 1000);
  }
}

$('#dv-go').addEventListener('click', async () => {
  $('#dv-error').hidden = true;
  state('busy');
  try{
    const done = await api('/api/discord/verify', {method: 'POST', headers: {'Content-Type': 'application/json'},
                                                 body: JSON.stringify({t: token})});
    clearInterval(timer);
    showPlan(done.plan, done.plan_name);
    guild = done.guild || guild;
    if(guild) $('#dv-open').href = `https://discord.com/channels/${guild}`;
    $('#dv-link-label').textContent = t('свързани');
    $('#dv-done-text').textContent = t('Ролята „{роля}“ е твоя в Discord сървъра на Dometria. Каналите вече са отключени.',
                                       {роля: done.role || done.plan_name});
    state('done');
  }catch(error){
    state('ready');
    if(error.status === 400) return expire();
    fail(error.message, error.status === 502);
  }
});

$('#dv-switch').addEventListener('click', async () => {
  try{
    await api('/api/auth/logout', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: '{}'});
  }finally{
    location.reload();                                 // без профил → входът, после пак тук
  }
});

$('#dv-invite').href = INVITE;
load();

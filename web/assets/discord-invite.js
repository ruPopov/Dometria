/* Поканата за Discord сървъра в таблото. Профил, който още не е вързан с
   Discord (/api/auth/me → discord), вижда при влизане прозорец с поканата.
   Отложи ли я („По-късно“, ×, Esc), прозорецът не идва повече, а в менюто
   остава малка картичка; натисне ли „Влез“, картичката му напомня за „Verify“.
   Изборът се пази в браузъра за всеки имейл. Вързаните не виждат нищо. */
import {$, api, t, text} from './site.js';
import {prefs, allowed} from './consent-store.js';

const INVITE = 'https://discord.gg/BhPX8GyD2b';
const KEY = 'dometria-discord-invite';
const DISCORD = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M20.32 4.37a19.8 19.8 0 0 0-4.89-1.52l-.61 1.25a18.3 18.3 0 0 0-5.49 0l-.62-1.25a19.7 19.7 0 0 0-4.88 1.52C.53 9.05-.32 13.58.1 18.06a19.9 19.9 0 0 0 6 3.03c.48-.65.9-1.34 1.26-2.06a13 13 0 0 1-1.94-.93l.47-.37c3.93 1.8 8.18 1.8 12.06 0l.47.37c-.62.36-1.27.67-1.94.93.36.72.78 1.41 1.26 2.06a19.8 19.8 0 0 0 6-3.03c.5-5.18-.84-9.67-3.55-13.69zM8.02 15.33c-1.18 0-2.16-1.08-2.16-2.42 0-1.33.96-2.42 2.16-2.42 1.21 0 2.18 1.1 2.16 2.42 0 1.34-.96 2.42-2.16 2.42zm7.97 0c-1.18 0-2.15-1.08-2.15-2.42 0-1.33.95-2.42 2.15-2.42 1.21 0 2.18 1.1 2.16 2.42 0 1.34-.95 2.42-2.16 2.42z"/></svg>';

function remembered(email){
  try{ return JSON.parse(prefs.get(KEY) || '{}')[email]?.s || null; }catch{ return null; }
}
function remember(email, s){
  try{
    const all = JSON.parse(prefs.get(KEY) || '{}');
    all[email] = {s, at: Date.now()};
    prefs.set(KEY, JSON.stringify(all));
  }catch{ /* без памет — следващия път пак се показва */ }
}

function card(joined){
  $('.dci-card')?.remove();
  const a = document.createElement('a');
  a.className = 'dci-card';
  a.href = INVITE;
  a.target = '_blank';
  a.rel = 'noopener noreferrer';
  a.title = t('Discord сървърът на Dometria');
  a.innerHTML = `<span class="dci-card-ic">${DISCORD}</span>
    <span class="dci-card-text"><b>${text(joined ? t('Остана една стъпка') : t('Общността на Dometria'))}</b>
      <small>${text(joined ? t('Натисни „Verify“ в канала verify') : t('Гивеуеи, помощ и роля по плана'))}</small></span>
    <span class="dci-card-go">${text(joined ? t('Отвори Discord') : t('Влез в Discord'))}</span>`;
  const account = $('.dash-account');
  account?.parentNode.insertBefore(a, account);
}

function modal(email){
  const box = document.createElement('div');
  box.className = 'dci';
  box.setAttribute('role', 'dialog');
  box.setAttribute('aria-modal', 'true');
  box.setAttribute('aria-labelledby', 'dci-title');
  box.innerHTML = `<div class="dci-box">
    <button class="dci-x" type="button" aria-label="${text(t('Затвори'))}">×</button>
    <div class="dci-hero"><span class="dci-hero-img"><img src="/assets/discord-banner.webp" alt="" width="1000" height="333"></span>
      <div class="dci-badges"><span class="dci-logo dm"><svg viewBox="0 0 100 100" aria-hidden="true"><use href="/assets/icons.svg#logo"/></svg></span>
        <span class="dci-link" aria-hidden="true"><i></i><i></i><i></i></span><span class="dci-logo dc">${DISCORD}</span></div></div>
    <div class="dci-body">
      <p class="dci-kicker">${text(t('Общността'))}</p>
      <h2 id="dci-title">${text(t('Влез в Discord сървъра на Dometria'))}</h2>
      <p class="dci-lead">${text(t('Хора, които проектират домовете си — като теб. Покажи плана си, питай и печели награди.'))}</p>
      <ul class="dci-perks">
        <li><span>🎁</span><div><b>${text(t('Гивеуеи'))}</b> — ${text(t('месеци Про и Макс безплатно'))}</div></li>
        <li><span>🆘</span><div><b>${text(t('Бърза помощ'))}</b> — ${text(t('тикети директно към екипа'))}</div></li>
        <li><span>💎</span><div><b>${text(t('Роля по плана ти'))}</b> — ${text(t('Premium канали за Про и Макс'))}</div></li>
        <li><span>🗳️</span><div><b>${text(t('Твоят глас'))}</b> — ${text(t('анкети за новите функции'))}</div></li>
      </ul>
      <a class="dci-go" href="${INVITE}" target="_blank" rel="noopener noreferrer">${DISCORD}<span>${text(t('Влез в Discord'))}</span></a>
      <button class="dci-later" type="button">${text(t('Може би по-късно'))}</button>
      <p class="dci-note">${text(t('След като влезеш, натисни „Verify“ в канала verify — ролята ти идва сама.'))}</p>
    </div></div>`;
  const before = document.activeElement;
  const close = (joined) => {
    remember(email, joined ? 'joined' : 'later');
    box.classList.add('out');
    removeEventListener('keydown', onKey);
    setTimeout(() => { box.remove(); before?.focus?.(); }, 300);
    card(joined);
  };
  const onKey = (e) => { if(e.key === 'Escape') close(false); };
  box.addEventListener('click', (e) => { if(e.target === box) close(false); });
  box.querySelector('.dci-x').addEventListener('click', () => close(false));
  box.querySelector('.dci-later').addEventListener('click', () => close(false));
  box.querySelector('.dci-go').addEventListener('click', () => close(true));
  addEventListener('keydown', onKey);
  document.body.append(box);
  box.querySelector('.dci-go').focus({preventScroll: true});
}

(async () => {
  let user;
  try{ ({user} = await api('/api/auth/me')); }catch{ return; }
  if(!user || user.discord !== false) return;                 // вързан (или сървърът още не казва)
  const was = remembered(user.email);
  if(was) return card(was === 'joined');
  if(!allowed('functional')) return card(false);              // без съгласие „По-късно“ не може да се запомни — само картичката
  const show = async () => {
    const view = location.hash.slice(1).split('/')[0];
    if(view && view !== 'tablo') return card(false);            // в работа — без прозорец, само картичката
    // първата разходка из таблото (onboarding.js) е с предимство: този път само картичката,
    // прозорецът — при следващо влизане (изборът не се помни)
    for(let i = 0; i < 20 && !window.dometriaGuideDecision; i++) await new Promise(r => setTimeout(r, 100));
    const guided = await Promise.race([window.dometriaGuideDecision || false, new Promise(r => setTimeout(() => r(false), 3000))]);
    if(guided || document.querySelector('.gd-pop')) return card(false);
    modal(user.email);
  };
  setTimeout(show, 1200);                                       // таблото се показва първо
})();

/* Съгласието за бисквитките — какво е разрешено (08.11.2026).

   Изборът е в бисквитката dm_consent, подписана от сървъра (core/consent.py).
   Тук само се чете и се спазва; записва се през consent.js → POST /api/consent.

   Всеки скрипт на сайта и на 3D огледа пази нещо в браузъра само през `prefs`:
   ключът се сверява с инвентара (data/cookies.json), и ако категорията му не е
   разрешена, нищо не се записва и нищо не се чете. Непознат ключ е
   „функционален“ — тоест забранен, докато човекът не го разреши.
   tests/test_consent.py следи никой друг файл да не пипа localStorage.

   Бъдещи външни услуги (аналитика и др.) тръгват само през `whenAllowed` /
   `loadScript` — и само след съгласие; CSP заглавката на страниците не пуска
   чужд скрипт иначе. */
export const POLICY = '2026-11-08';          // = core/consent.py → POLICY_VERSION
export const REVIEW_DAYS = 182;
export const COOKIE = 'dm_consent';
export const OPTIONAL = ['functional', 'analytics', 'marketing'];

/* ключовете в localStorage — по категории (data/cookies.json → items[].match) */
const NECESSARY = [/^archistudio-edits:/, /^mail-notify$/];
const FUNCTIONAL = [/^archistudio-dash-collapsed$/, /^archistudio-side-closed$/, /^dometria-walk-lens$/,
                    /^dometria-guide-dashboard$/, /^dometria-guide-viewer$/, /^dometria-discord-invite$/,
                    /^dometria-light-estimate$/, /^dometria-favourites$/, /^dometria-search-history$/,
                    /^dometria-theme$/];
export function categoryOf(key){
  if(NECESSARY.some(r => r.test(key))) return 'necessary';
  return 'functional';                         // и непознатото — без съгласие не се пази
}
export const KNOWN_KEYS = {necessary: NECESSARY, functional: FUNCTIONAL};

function fromBase64url(s){
  return atob(s.replace(/-/g, '+').replace(/_/g, '/') + '==='.slice((s.length + 3) % 4));
}

/* Валидният избор или null (няма, стара политика, изтекъл срок). Подписът се
   проверява на сървъра — подменена бисквитка той трие при следващата страница. */
export function readConsent(){
  let raw = null;
  try{ raw = document.cookie.split('; ').find(c => c.startsWith(COOKIE + '=')); }catch{ return null; }
  if(!raw) return null;
  try{
    const [version, body] = raw.slice(COOKIE.length + 1).split('.');
    if(version !== '1' || !body) return null;
    const p = JSON.parse(fromBase64url(body));
    if(p.p !== POLICY) return null;                              // политиката е сменена — питаме отново
    if(Date.now() / 1000 - Number(p.t) > REVIEW_DAYS * 86400) return null;
    return {id: p.i, functional: !!p.f, analytics: !!p.a, marketing: !!p.m, action: p.x, at: Number(p.t) * 1000};
  }catch{
    return null;
  }
}

export function allowed(category){
  if(category === 'necessary') return true;
  const c = readConsent();
  return !!(c && c[category]);
}

/* localStorage — само през тук */
export const prefs = {
  get(key){
    if(!allowed(categoryOf(key))) return null;
    try{ return localStorage.getItem(key); }catch{ return null; }
  },
  set(key, value){
    if(!allowed(categoryOf(key))) return false;
    try{ localStorage.setItem(key, String(value)); return true; }catch{ return false; }
  },
  remove(key){
    try{ localStorage.removeItem(key); }catch{ /* няма хранилище */ }
  },
};

/* Трие всичко незадължително, което вече не е разрешено (при отказ или оттегляне). */
export function purge(){
  try{
    for(let i = localStorage.length - 1; i >= 0; i--){
      const key = localStorage.key(i);
      if(key && !allowed(categoryOf(key))) localStorage.removeItem(key);
    }
  }catch{ /* няма хранилище */ }
}

/* ---------------------------------------------------------------- външни услуги
   Днес няма нито една. Когато има: `whenAllowed('analytics', start, stop)` —
   start тръгва само при съгласие (сега или когато бъде дадено), stop — при
   оттегляне. `loadScript` е същото за скрипт от адрес (адресът трябва да е
   разрешен и в CSP на сървъра — server.py → _csp). */
const watchers = [];
export function whenAllowed(category, start, stop = () => {}){
  const w = {category, start, stop, on: false};
  watchers.push(w);
  sync(w);
  return w;
}
function sync(w){
  const ok = allowed(w.category);
  if(ok && !w.on){ w.on = true; w.start(); }
  else if(!ok && w.on){ w.on = false; w.stop(); }
}
export function loadScript(category, src){
  let el = null;
  return whenAllowed(category, () => {
    el = Object.assign(document.createElement('script'), {src, async: true});
    el.dataset.consent = category;
    document.head.append(el);
  }, () => { el?.remove(); el = null; });
}

/* След нов избор: трие забраненото, спира и пуска услугите, казва на страницата. */
export function applyConsent(){
  purge();
  watchers.forEach(sync);
  const state = readConsent();
  window.dispatchEvent(new CustomEvent('dm:consent', {detail: state}));
  return state;
}

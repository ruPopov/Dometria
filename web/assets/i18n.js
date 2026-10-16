/* Езикът на страницата — английски по подразбиране, български по избор.
   Сървърът праща страницата вече преведена и с `<html lang>`; тук е
   преводът на текста, който JS слага сам: t('Остават {брой}', {брой: 3}).
   Ключът е българският текст, речникът — /i18n/en.json (core/i18n.py). */
export const lang = document.documentElement.lang === 'bg' ? 'bg' : 'en';
export const locale = lang === 'bg' ? 'bg-BG' : 'en-GB';

let dict = {};
if(lang === 'en'){
  try{ dict = await (await fetch('/i18n/en.json')).json(); }catch{ /* без речник — на български */ }
}

const fill = (s, vars) => vars ? String(s).replace(/\{([^{}\s]+)\}/g, (m, k) => (k in vars ? String(vars[k]) : m)) : String(s);
export function t(text, vars){
  const key = String(text).replace(/\s+/g, ' ').trim();
  if(lang !== 'en') return fill(text, vars);
  return fill(dict[key] ?? nameOf(key) ?? text, vars);
}

/* Имената от чертежа: „ДНЕВНА“ → „LIVING ROOM“, „СПАЛНЯ 2“ → „Bedroom 2“,
   „ДНЕВНА — общ план“ — по части (както core/i18n.py). */
function nameOf(key){
  if(key.includes(' — ')){
    const parts = key.split(' — ').map(p => [p, dict[p] ?? nameOf(p)]);
    return parts.every(([, d]) => d != null) ? parts.map(([, d]) => d).join(' — ') : null;   // само цяло
  }
  const m = key.match(/^(.*?)(\s+\d+)$/);
  if(m){ const base = dict[m[1]] ?? nameOf(m[1]); return base != null ? base + m[2] : null; }
  if(key.length > 1 && key === key.toUpperCase() && key !== key.toLowerCase()){
    const found = dict[key[0] + key.slice(1).toLowerCase()];
    return found != null ? found.toUpperCase() : null;
  }
  return null;
}

/* Смяната — бисквитка за година и наново зареждане (сървърът превежда). Когато
   таблото е на поддомейн, сървърът казва общия домейн (<html data-cookie-domain>):
   бисквитката е за него, а старата само за този адрес се трие. Адрес с ?lang=…
   (така е българската версия в търсачките) е по-силен от бисквитката — затова
   и той се сменя: към английски — без параметъра, към български — ?lang=bg. */
export function setLang(next){
  const domain = document.documentElement.dataset.cookieDomain;
  if(domain) document.cookie = 'lang=; path=/; max-age=0; samesite=lax';
  document.cookie = `lang=${next}; path=/; max-age=31536000; samesite=lax` + (domain ? `; domain=${domain}` : '');
  const url = new URL(location.href);
  if(!url.searchParams.has('lang')){ location.reload(); return; }
  if(next === 'bg') url.searchParams.set('lang', 'bg');
  else url.searchParams.delete('lang');
  location.replace(url);
}
export const LANG_NAMES = {en: 'English', bg: 'Български'};

/* Превключвателят в лентата: EN | БГ един до друг, под избрания е плъзгащо се
   хапче (по „Segmented Control“ на Halaska UI от 21st.dev, MIT). Щракването
   първо мести хапчето, после сменя езика; стрелките също го местят. */
export function langSwitch(className = ''){
  const box = document.createElement('div');
  box.className = `lang-switch ${className}`.trim();
  box.dataset.lang = lang;
  box.setAttribute('role', 'radiogroup');
  box.setAttribute('aria-label', lang === 'bg' ? 'Език' : 'Language');
  box.innerHTML = '<span class="lang-thumb" aria-hidden="true"></span>';
  const still = matchMedia('(prefers-reduced-motion: reduce)').matches;
  for(const code of ['en', 'bg']){
    const button = document.createElement('button');
    button.type = 'button';
    button.lang = code;
    button.textContent = code === 'bg' ? 'БГ' : 'EN';
    button.title = LANG_NAMES[code];
    button.setAttribute('role', 'radio');
    button.setAttribute('aria-checked', String(code === lang));
    button.tabIndex = code === lang ? 0 : -1;
    button.addEventListener('click', () => {
      if(box.dataset.lang === code) return;
      box.dataset.lang = code;
      for(const b of box.querySelectorAll('button')) b.setAttribute('aria-checked', String(b === button));
      setTimeout(() => setLang(code), still ? 0 : 280);
    });
    box.append(button);
  }
  box.addEventListener('keydown', event => {
    if(!['ArrowLeft', 'ArrowRight'].includes(event.key)) return;
    event.preventDefault();
    const other = box.querySelector(`button:not([lang="${box.dataset.lang}"])`);
    other.focus();
    other.click();
  });
  return box;
}

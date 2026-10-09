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

/* Смяната — бисквитка за година и наново зареждане (сървърът превежда). */
export function setLang(next){
  document.cookie = `lang=${next}; path=/; max-age=31536000; samesite=lax`;
  location.reload();
}
export const LANG_NAMES = {en: 'English', bg: 'Български'};

/* Бутонът в лентата: показва другия език — „БГ“ или „EN“. */
export function langButton(className = 'lang-toggle'){
  const other = lang === 'en' ? 'bg' : 'en';
  const button = document.createElement('button');
  button.type = 'button';
  button.className = className;
  button.lang = other;
  button.textContent = other === 'bg' ? 'БГ' : 'EN';
  button.title = other === 'bg' ? 'Български' : 'English';
  button.setAttribute('aria-label', other === 'bg' ? 'Смени езика на български' : 'Switch to English');
  button.addEventListener('click', () => setLang(other));
  return button;
}

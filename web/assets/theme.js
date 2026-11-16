/* Светъл и тъмен режим на сайта (15.11.2026).

   Без избор сайтът следва системата (prefers-color-scheme — в site.css, без JavaScript, затова и без
   „проблясване“ при зареждане). Бутонът в горната лента го обръща; изборът се помни само ако са разрешени
   функционалните бисквитки (`prefs` → data/cookies.json „dometria-theme“). Иначе важи до края на посещението.
   Цветовете са в променливите на :root (site.css) — тъмната палитра е същата „Мъх и камък“, обърната. */
import {prefs} from './consent-store.js';
import {t} from './i18n.js';

const KEY = 'dometria-theme';
const root = document.documentElement;
const dark = matchMedia('(prefers-color-scheme: dark)');

function apply(mode){
  if(mode === 'light' || mode === 'dark') root.dataset.theme = mode;
  else delete root.dataset.theme;
}
export const theme = () => root.dataset.theme || (dark.matches ? 'dark' : 'light');

apply(prefs.get(KEY));

// стилът на бутона е отделно — страниците без site.css (правните) също го имат
if(!document.querySelector('link[data-theme-css]')){
  const link = Object.assign(document.createElement('link'), {rel: 'stylesheet', href: '/assets/theme.css'});
  link.dataset.themeCss = '';
  document.head.append(link);
}

const SUN = '<svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4"/></svg>';
const MOON = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M20 14.5A8 8 0 0 1 9.5 4a8 8 0 1 0 10.5 10.5z"/></svg>';

function label(button){
  const тъмен = theme() === 'dark';
  button.innerHTML = тъмен ? SUN : MOON;
  const текст = тъмен ? t('Светъл режим') : t('Тъмен режим');
  button.setAttribute('aria-label', текст);
  button.title = текст;
  button.setAttribute('aria-pressed', String(тъмен));
}

function mount(){
  if(document.querySelector('.theme-btn')) return;
  const button = document.createElement('button');
  button.type = 'button';
  button.className = 'theme-btn';
  label(button);
  button.addEventListener('click', () => {
    const next = theme() === 'dark' ? 'light' : 'dark';
    apply(next);
    prefs.set(KEY, next);
    label(button);
  });
  dark.addEventListener('change', () => label(button));
  // до езика в горната лента; на входа — до езика в ъгъла; на страници без лента — в ъгъла
  const лента = document.querySelector('.nav-tools') || document.querySelector('.topbar-tools') || document.querySelector('.top nav');
  if(лента) return лента.prepend(button);
  button.classList.add('theme-btn-float');
  document.body.append(button);
  // на входа езикът идва по-късно (login.js чака) — тогава бутонът застава до него
  const доЕзика = () => {
    const език = document.querySelector('.auth-lang');
    if(!език) return false;
    const кутия = Object.assign(document.createElement('div'), {className: 'theme-auth'});
    език.replaceWith(кутия);
    button.classList.remove('theme-btn-float');
    кутия.append(button, език);
    return true;
  };
  if(!доЕзика() && document.querySelector('.auth-home')){
    const чака = new MutationObserver(() => { if(доЕзика()) чака.disconnect(); });
    чака.observe(document.body, {childList: true, subtree: true});
    setTimeout(() => чака.disconnect(), 5000);
  }
}

if(document.readyState === 'loading') document.addEventListener('DOMContentLoaded', mount);
else mount();

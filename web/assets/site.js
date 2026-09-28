/* АрхиСтудио — общото за всички страници на сайта:
   тема, меню за телефон, лентата при превъртане, появата на секциите
   и помощниците за данните. Без библиотеки — както и огледът. */

export const $ = (selector, root = document) => root.querySelector(selector);
export const $$ = (selector, root = document) => [...root.querySelectorAll(selector)];

export const reducedMotion = () => matchMedia('(prefers-reduced-motion: reduce)').matches;

/* Сума в евро, по български: 2 248,88 € → „2 249 €" в заглавия. */
export function euro(value, digits = 0){
  if(value == null) return '—';
  return number(value, digits) + ' €';
}

/* Число по български: хилядите с тесен интервал, десетичните със запетая.
   `toLocaleString('bg-BG')` не групира четирицифрените („2249") —
   по българския правопис се групират и те („2 249"). */
export function number(value, digits = 0){
  const [whole, fraction] = Math.abs(value).toFixed(digits).split('.');
  const grouped = whole.replace(/\B(?=(\d{3})+(?!\d))/g, ' ');
  return (value < 0 ? '−' : '') + grouped + (fraction ? ',' + fraction : '');
}

export async function api(path, options){
  const reply = await fetch(path, options);
  let data = null;
  try{ data = await reply.json(); }catch{ /* тяло без JSON */ }
  if(!reply.ok){
    const error = new Error((data && data.error) || `Сървърът отговори с ${reply.status}`);
    error.status = reply.status;
    throw error;
  }
  return data;
}

export function icon(id, cls = ''){
  return `<svg class="${cls}" aria-hidden="true" focusable="false"><use href="/assets/icons.svg#${id}"/></svg>`;
}

/* Текстът от данните отива като текст, не като HTML — и в съдържание, и в
   атрибути (href, alt), затова се екранират и кавичките. */
const ESCAPES = {'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'};
export function text(value){
  return String(value ?? '').replace(/[&<>"']/g, ch => ESCAPES[ch]);
}

/* ---------- тема ----------
   Изборът се помни в браузъра на гледащия; без избор — както системата. */
const THEME_KEY = 'archistudio-theme';
function storedTheme(){
  try{ return localStorage.getItem(THEME_KEY); }catch{ return null; }
}
function applyTheme(theme){
  document.documentElement.dataset.theme = theme;
  $$('.theme-toggle').forEach(button => {
    button.setAttribute('aria-pressed', String(theme === 'dark'));
    button.setAttribute('aria-label', theme === 'dark' ? 'Светла тема' : 'Тъмна тема');
  });
}
applyTheme(storedTheme() || (matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light'));
$$('.theme-toggle').forEach(button => button.addEventListener('click', () => {
  const next = document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark';
  applyTheme(next);
  try{ localStorage.setItem(THEME_KEY, next); }catch{ /* частен прозорец */ }
}));

/* ---------- горната лента ---------- */
const header = $('.site-header');
if(header && header.classList.contains('on-dark')){
  const onScroll = () => header.classList.toggle('scrolled', scrollY > 24);
  addEventListener('scroll', onScroll, {passive: true});
  onScroll();
}

/* ---------- меню за телефон ---------- */
const menuButton = $('.menu-btn');
const mobileMenu = $('#mobile-menu');
if(menuButton && mobileMenu){
  const setOpen = open => {
    menuButton.setAttribute('aria-expanded', String(open));
    menuButton.setAttribute('aria-label', open ? 'Затвори менюто' : 'Отвори менюто');
    menuButton.querySelector('use').setAttribute('href', `/assets/icons.svg#${open ? 'close' : 'menu'}`);
    mobileMenu.hidden = !open;
    if(open) mobileMenu.querySelector('a')?.focus();
  };
  menuButton.addEventListener('click', () => setOpen(mobileMenu.hidden));
  mobileMenu.addEventListener('click', event => { if(event.target.closest('a')) setOpen(false); });
  addEventListener('keydown', event => {
    if(event.key === 'Escape' && !mobileMenu.hidden){ setOpen(false); menuButton.focus(); }
  });
  matchMedia('(min-width: 961px)').addEventListener('change', event => { if(event.matches) setOpen(false); });
}

/* ---------- активната точка от менюто при превъртане ---------- */
const sectionLinks = $$('.nav-links a[href^="/#"]');
if(sectionLinks.length && 'IntersectionObserver' in window){
  const byId = new Map(sectionLinks.map(a => [a.getAttribute('href').slice(2), a]));
  const seen = new IntersectionObserver(entries => {
    entries.forEach(entry => {
      if(!entry.isIntersecting) return;
      sectionLinks.forEach(a => a.classList.remove('active'));
      byId.get(entry.target.id)?.classList.add('active');
    });
  }, {rootMargin: '-45% 0px -50% 0px'});
  byId.forEach((_, id) => { const section = document.getElementById(id); if(section) seen.observe(section); });
}

/* ---------- поява на секциите ---------- */
export function reveal(root = document){
  const items = $$('.reveal:not(.in)', root);
  if(reducedMotion() || !('IntersectionObserver' in window)){
    items.forEach(item => item.classList.add('in'));
    return;
  }
  const seen = new IntersectionObserver(entries => entries.forEach(entry => {
    if(entry.isIntersecting){ entry.target.classList.add('in'); seen.unobserve(entry.target); }
  }), {rootMargin: '0px 0px -8% 0px'});
  items.forEach(item => seen.observe(item));
}
reveal();

/* Число, което се брои до стойността си — само ако гледащият не е
   поискал по-малко движение. */
export function countUp(element, value){
  if(value == null){ element.textContent = '—'; return; }
  if(reducedMotion()){ element.textContent = String(value); return; }
  const start = performance.now(), duration = 900;
  const step = now => {
    const k = Math.min(1, (now - start) / duration);
    element.textContent = String(Math.round(value * (1 - Math.pow(1 - k, 3))));
    if(k < 1) requestAnimationFrame(step);
  };
  requestAnimationFrame(step);
}

$$('[data-year]').forEach(el => { el.textContent = String(new Date().getFullYear()); });

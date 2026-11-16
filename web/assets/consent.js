/* Бисквитките: банерът и „Настройки на бисквитките“ (08.11.2026).

   Банерът се показва, докато няма валиден избор (consent-store.js). Не спира
   сайта и не взима фокуса — стои в началото на страницата, за да е първото,
   до което стига клавиатурата. „Приемане на всички“ и „Отказ от
   незадължителните“ са еднакви бутони; „Настройки“ отваря панела.

   Панелът е <dialog>: Esc и × го затварят без промяна. Категориите и редовете
   идват от /api/cookies (data/cookies.json) — само истинските. Незадължителните
   започват изключени; „не се използва“ няма превключвател.

   Всеки елемент с [data-cookie-settings] (в долната част на страниците, в
   менюто на профила, в /cookies) отваря панела по всяко време.
   Записът е POST /api/consent; новият избор важи веднага, без презареждане. */
import {readConsent, applyConsent} from './consent-store.js';
import {t} from './i18n.js';
import './theme.js';                            // светъл/тъмен режим — на всяка страница, както банерът

const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'})[c]);
let banner = null, dialog = null, inventory = null, lastFocus = null;

function css(){
  if(document.querySelector('link[data-consent-css]')) return;
  const link = Object.assign(document.createElement('link'), {rel: 'stylesheet', href: '/assets/consent.css'});
  link.dataset.consentCss = '';
  document.head.append(link);
}

function announce(message){
  let live = document.getElementById('ck-live');
  if(!live){
    live = Object.assign(document.createElement('p'), {id: 'ck-live', className: 'ck-sr'});
    live.setAttribute('role', 'status');
    document.body.append(live);
  }
  live.textContent = '';
  requestAnimationFrame(() => { live.textContent = message; });
}

/* ---------------------------------------------------------------- записът */
async function save(choice, from){
  const msg = from?.querySelector('.ck-msg');
  if(msg){ msg.hidden = true; msg.textContent = ''; }
  from?.querySelectorAll('button').forEach(b => { b.disabled = true; });
  try{
    const reply = await fetch('/api/consent', {method: 'POST', credentials: 'same-origin',
      headers: {'Content-Type': 'application/json'}, body: JSON.stringify(choice)});
    if(!reply.ok) throw new Error(String(reply.status));
    const state = applyConsent();
    if(!state) throw new Error('cookie');        // бисквитката не се записа (блокирани бисквитки)
    hideBanner();
    if(dialog?.open) dialog.close();
    announce(t('Изборът ви за бисквитките е запазен.'));
    return true;
  }catch{
    if(msg){ msg.textContent = t('Изборът не се запази — опитайте пак.'); msg.hidden = false; }
    return false;
  }finally{
    from?.querySelectorAll('button').forEach(b => { b.disabled = b.dataset.locked === '1'; });
  }
}
const ALL = () => ({functional: offered().includes('functional'), analytics: offered().includes('analytics'),
                    marketing: offered().includes('marketing'), action: 'all'});
const NONE = {functional: false, analytics: false, marketing: false, action: 'none'};
function offered(){ return inventory?.offered || ['functional']; }

/* ---------------------------------------------------------------- банерът */
function showBanner(){
  if(banner) return;
  css();
  banner = document.createElement('section');
  banner.className = 'ck-banner';
  banner.setAttribute('aria-labelledby', 'ck-banner-title');
  banner.setAttribute('aria-describedby', 'ck-banner-text');
  banner.innerHTML = `
    <h2 id="ck-banner-title">${esc(t('Вашата поверителност има значение'))}</h2>
    <p id="ck-banner-text">${esc(t('Използваме бисквитки и подобни технологии, за да работи Dometria и — ако разрешите — да помним изборите ви в интерфейса. Не използваме аналитика и реклама. Можете да изберете кои категории да разрешите.'))}
      <a href="/cookies">${esc(t('Политика за бисквитките'))}</a></p>
    <div class="ck-actions">
      <button type="button" class="ck-btn" data-ck="all">${esc(t('Приемане на всички'))}</button>
      <button type="button" class="ck-btn" data-ck="none">${esc(t('Отказ от незадължителните'))}</button>
      <button type="button" class="ck-btn ck-btn-quiet" data-ck="settings">${esc(t('Настройки'))}</button>
    </div>
    <p class="ck-msg" role="alert" hidden></p>`;
  banner.addEventListener('click', async event => {
    const b = event.target.closest('[data-ck]');
    if(!b) return;
    if(b.dataset.ck === 'settings') return openPreferences(b);
    await loadInventory();
    save(b.dataset.ck === 'all' ? ALL() : NONE, banner);
  });
  // първото, до което стига клавиатурата (след „Към съдържанието“)
  const skip = document.querySelector('.skip');
  if(skip) skip.after(banner); else document.body.prepend(banner);
  requestAnimationFrame(() => banner?.classList.add('in'));
}
function hideBanner(){
  if(!banner) return;
  const b = banner;
  banner = null;
  if(b.contains(document.activeElement)) (document.querySelector('main, [role="main"]') || document.body).focus?.();
  b.classList.remove('in');
  setTimeout(() => b.remove(), 250);
}

/* ---------------------------------------------------------------- панелът */
async function loadInventory(){
  if(inventory) return inventory;
  try{ inventory = await (await fetch('/api/cookies', {credentials: 'same-origin'})).json(); }
  catch{ inventory = null; }
  return inventory;
}

function categoryHtml(cat, items, state){
  const always = cat.always;
  const unused = !always && !offered().includes(cat.id);
  const on = always || (!unused && !!state?.[cat.id]);
  const rows = items.filter(i => i.category === cat.id);
  const control = always
    ? `<span class="ck-status">${esc(t('Винаги активни'))}</span>
       <button type="button" class="ck-switch" role="switch" aria-checked="true" aria-disabled="true" disabled data-locked="1"
         aria-labelledby="ck-cat-${cat.id}" aria-describedby="ck-always-${cat.id}"><span></span></button>
       <span class="ck-sr" id="ck-always-${cat.id}">${esc(t('Не могат да се изключат'))}</span>`
    : unused
      ? `<span class="ck-status ck-status-muted">${esc(t('Не се използват'))}</span>`
      : `<button type="button" class="ck-switch" role="switch" aria-checked="${on}" data-cat="${cat.id}"
           aria-labelledby="ck-cat-${cat.id}"><span></span></button>`;
  const list = rows.length ? `
      <details class="ck-items">
        <summary>${esc(t('Какво точно ({брой})', {брой: rows.length}))}</summary>
        <ul>${rows.map(i => `
          <li><b>${esc(i.name)}</b><span class="ck-kind">${esc(i.kind === 'cookie' ? t('бисквитка') : t('локално хранилище'))}</span>
            <p>${esc(i.purpose)}</p>
            <dl><div><dt>${esc(t('Доставчик'))}</dt><dd>${esc(i.provider)}</dd></div>
                <div><dt>${esc(t('Срок'))}</dt><dd>${esc(i.duration)}</dd></div></dl></li>`).join('')}</ul>
      </details>` : '';
  return `
    <section class="ck-cat${unused ? ' is-unused' : ''}">
      <div class="ck-cat-head">
        <h3 id="ck-cat-${cat.id}">${esc(cat.name)}</h3>
        <div class="ck-control">${control}</div>
      </div>
      <p>${esc(cat.description)}</p>
      ${list}
    </section>`;
}

function buildDialog(){
  css();
  dialog = document.createElement('dialog');
  dialog.className = 'ck-dialog';
  dialog.setAttribute('aria-labelledby', 'ck-dialog-title');
  dialog.setAttribute('aria-describedby', 'ck-dialog-text');
  dialog.addEventListener('click', event => {
    if(event.target === dialog) dialog.close();                 // клик извън панела
    const sw = event.target.closest('.ck-switch[data-cat]');
    if(sw) sw.setAttribute('aria-checked', String(sw.getAttribute('aria-checked') !== 'true'));
    const b = event.target.closest('[data-ck]');
    if(!b) return;
    if(b.dataset.ck === 'close') return dialog.close();
    if(b.dataset.ck === 'all') return save(ALL(), dialog);
    if(b.dataset.ck === 'none') return save(NONE, dialog);
    if(b.dataset.ck === 'save'){
      const pick = cat => dialog.querySelector(`.ck-switch[data-cat="${cat}"]`)?.getAttribute('aria-checked') === 'true';
      const choice = {functional: pick('functional'), analytics: pick('analytics'), marketing: pick('marketing')};
      const all = offered().every(c => choice[c]), none = !Object.values(choice).some(Boolean);
      return save({...choice, action: all && offered().length ? 'all' : none ? 'none' : 'custom'}, dialog);
    }
  });
  dialog.addEventListener('close', () => { lastFocus?.focus?.(); });
  // Esc затваря панела, където и да е фокусът — и преди страницата да го хване
  // (таблото има свой Esc за менюто на профила)
  document.addEventListener('keydown', event => {
    if(event.key !== 'Escape' || !dialog?.open) return;
    event.preventDefault();
    event.stopImmediatePropagation();
    dialog.close();
  }, true);
  document.body.append(dialog);
}

function renderDialog(){
  const state = readConsent();
  const cats = inventory?.categories || [];
  const items = inventory?.items || [];
  dialog.innerHTML = `
    <div class="ck-dialog-in">
      <header class="ck-dialog-head">
        <div>
          <h2 id="ck-dialog-title">${esc(t('Настройки на бисквитките'))}</h2>
          <p id="ck-dialog-text">${esc(t('Изберете кои категории бисквитки разрешавате. Можете да промените избора си по всяко време.'))}</p>
        </div>
        <button type="button" class="ck-x" data-ck="close" aria-label="${esc(t('Затвори'))}">×</button>
      </header>
      <div class="ck-cats">
        ${cats.length ? cats.map(c => categoryHtml(c, items, state)).join('')
                      : `<p class="ck-msg">${esc(t('Списъкът не се зареди — опитайте пак.'))}</p>`}
      </div>
      <footer class="ck-dialog-foot">
        <p class="ck-msg" role="alert" hidden></p>
        <p class="ck-note">${state
          ? esc(t('Сегашен избор от {дата}.', {дата: new Date(state.at).toLocaleDateString(document.documentElement.lang === 'bg' ? 'bg-BG' : 'en-GB')}))
          : esc(t('Още не сте избрали — незадължителните са изключени.'))}
          <a href="/cookies">${esc(t('Политика за бисквитките'))}</a></p>
        <div class="ck-actions">
          <button type="button" class="ck-btn" data-ck="none">${esc(t('Отказ от незадължителните'))}</button>
          <button type="button" class="ck-btn" data-ck="save">${esc(t('Запазване на избора'))}</button>
          <button type="button" class="ck-btn" data-ck="all">${esc(t('Приемане на всички'))}</button>
        </div>
      </footer>
    </div>`;
}

export async function openPreferences(from){
  lastFocus = from || document.activeElement;
  if(!dialog) buildDialog();
  await loadInventory();
  renderDialog();
  if(!dialog.open) dialog.showModal();
  dialog.querySelector('.ck-switch[data-cat], [data-ck="save"]')?.focus();
}

/* ---------------------------------------------------------------- начало */
function mount(){
  if(window.__dmConsent) return;                 // веднъж на страница
  window.__dmConsent = true;
  if(window.top !== window) return;              // в рамка (огледът в таблото) — питането е в страницата отвън
  document.addEventListener('click', event => {
    const link = event.target.closest('[data-cookie-settings]');
    if(!link) return;
    event.preventDefault();
    openPreferences(link);
  });
  applyConsent();                                // забраненото от стар избор — изтрито още сега
  if(!readConsent()) showBanner();
  if(location.hash === '#nastroiki-biskvitki') openPreferences();
}
if(document.readyState === 'loading') document.addEventListener('DOMContentLoaded', mount, {once: true});
else mount();

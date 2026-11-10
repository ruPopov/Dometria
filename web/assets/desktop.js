/* 3D огледът е за компютър: на телефон вместо него — съобщение на езика на
   сайта, с линка за копиране (да се отвори после на компютъра). Ползват го
   сайтът (линковете към огледа), таблото (изгледът #3d) и самият оглед,
   когато е отворен направо. Стиловете са тук, за да изглежда еднакво навсякъде. */
import {t} from './i18n.js';

/* Телефон: малък екран (по късата страна) и пипане. Таблетът минава. */
export function isPhone(){
  const short = Math.min(screen.width, screen.height) < 600;
  return short && (matchMedia('(pointer: coarse)').matches || navigator.maxTouchPoints > 0);
}

const VIEWER = /^\/(demo\/viewer\.html|demo\/?|viewer|materials|lighting|plans\/[0-9a-f]{12}\/(viewer\.html)?)$/;
// примерният апартамент — за него на телефона има видео (от рекламата, 9:16)
const DEMO = /^\/(demo\/viewer\.html|demo\/?|viewer|materials|lighting)$/;

/* Води ли линкът към 3D огледа (на сайта или в таблото). */
export function opens3d(link){
  const href = link.getAttribute('href') || '';
  if(href.startsWith('#3d/')) return true;
  const url = new URL(link.href, location.href);
  return url.origin === location.origin && VIEWER.test(url.pathname);
}

const CSS = `
.desk-note{width:min(420px,calc(100vw - 32px));max-height:calc(100dvh - 32px);overflow:auto;margin:auto;padding:28px 24px 22px;
  border:1px solid rgba(60,101,237,.28);border-radius:22px;background:#f9f5ed;color:#1e211b;text-align:center;
  font:16px/1.55 -apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,"Noto Sans",sans-serif;box-shadow:0 24px 70px rgba(248,243,233,.6)}
.desk-note::backdrop{background:rgba(233,229,221,.72);-webkit-backdrop-filter:blur(4px);backdrop-filter:blur(4px)}
.desk-note svg{width:56px;height:56px;margin:0 auto 14px;display:block;color:#3c65ed}
.desk-note h2{margin:0 0 8px;font:600 1.3rem/1.25 'Unbounded',-apple-system,sans-serif;letter-spacing:-.01em}
.desk-note p{margin:0 0 20px;color:rgba(30,33,27,.78);font-size:.95rem}
.desk-note .desk-actions{display:grid;gap:10px}
.desk-note button,.desk-note a{display:flex;align-items:center;justify-content:center;min-height:48px;padding:0 18px;border-radius:12px;
  font:600 1rem/1 inherit;text-decoration:none;cursor:pointer;border:1px solid rgba(30,33,27,.22);background:transparent;color:#1e211b}
.desk-note .desk-main{background:#3b67fe;border-color:#3b67fe;color:#fff}
.desk-note video{display:block;width:auto;max-width:100%;height:min(52dvh,440px);aspect-ratio:9/16;margin:-8px auto 18px;border-radius:14px;
  background:#efebe2 center/cover;object-fit:cover}
.desk-note.has-video h2{font-size:1.15rem}
`;

function style(){
  if(document.getElementById('desk-note-css')) return;
  const s = document.createElement('style');
  s.id = 'desk-note-css';
  s.textContent = CSS;
  document.head.append(s);
}

/* Съобщението. url — какво да се копира; page — огледът е отворен направо:
   няма „назад“ към страница, затова бутон „Към сайта“. */
export function desktopNotice({url = location.href, page = false} = {}){
  style();
  document.querySelector('.desk-note')?.remove();
  const box = document.createElement('dialog');
  box.className = 'desk-note';
  box.setAttribute('aria-labelledby', 'desk-note-title');
  box.innerHTML = `
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
      <rect x="2.5" y="4" width="19" height="12.5" rx="2"/><path d="M8.5 20h7M12 16.5V20"/><path d="m9 11.2 3-2.4 3 2.4M10 11v2.4h4V11"/></svg>
    <h2 id="desk-note-title"></h2><p></p>
    <div class="desk-actions"><button type="button" class="desk-main" data-copy></button></div>`;
  box.querySelector('h2').textContent = t('Отворете на компютър');
  box.querySelector('p').textContent = t('3D огледът е направен за голям екран и мишка. Отворете dometria.app на компютър, за да разгледате апартамента в 3D.');
  let demo = false;
  try{ demo = DEMO.test(new URL(url, location.href).pathname); }catch{ /* чужд адрес — без видео */ }
  if(demo){
    // примерът в движение (без звук, докато не го пуснат) и пътят нататък — от телефона
    box.classList.add('has-video');
    box.querySelector('svg').replaceWith(Object.assign(document.createElement('video'), {
      src: '/assets/media/demo-9x16.mp4', poster: '/assets/media/demo-9x16.webp',
      muted: true, autoplay: true, loop: true, playsInline: true, controls: true, preload: 'metadata'}));
    box.querySelector('h2').textContent = t('Примерният апартамент в движение');
    box.querySelector('p').textContent = t('Разходката в 3D е за компютър — отворете dometria.app там. Чертежа си може да качите и от телефона.');
  }
  const copy = box.querySelector('[data-copy]');
  copy.textContent = t('Копирай линка');
  copy.addEventListener('click', async () => {
    try{ await navigator.clipboard.writeText(url); copy.textContent = t('Линкът е копиран'); }
    catch{ prompt(t('Копирай линка'), url); }
  });
  const actions = box.querySelector('.desk-actions');
  if(demo && location.pathname !== '/upload'){
    actions.prepend(Object.assign(document.createElement('a'), {href: '/upload', className: 'desk-main', textContent: t('Качи чертеж')}));
    copy.classList.remove('desk-main');
  }
  if(page){
    const home = Object.assign(document.createElement('a'), {href: '/', textContent: t('Към сайта')});
    actions.append(home);
  }else{
    const close = Object.assign(document.createElement('button'), {type: 'button', textContent: t('Разбрах')});
    close.addEventListener('click', () => box.close());
    actions.append(close);
    box.addEventListener('close', () => box.remove());
    box.addEventListener('click', e => { if(e.target === box) box.close(); });     // пипане извън прозореца
  }
  document.body.append(box);
  box.showModal();
  return box;
}

/* Линковете към огледа: на телефон — съобщението вместо огледа. */
export function guard3dLinks(){
  document.addEventListener('click', event => {
    const link = event.target.closest?.('a[href]');
    if(!link || event.defaultPrevented || !isPhone() || !opens3d(link)) return;
    event.preventDefault();
    event.stopPropagation();
    const href = link.getAttribute('href');
    desktopNotice({url: href.startsWith('#') ? location.origin + location.pathname + href : link.href});
  }, true);
}

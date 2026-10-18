/* Интерактивната разходка — общата за таблото (upload.js) и 3D огледа (viewer.html).

   Стъпката осветява един контрол (рамка около него) и показва до него кратко
   обяснение с „Назад“, „Напред“, „Пропусни“, затваряне и напредъка („2 от 5“).
   Не пречи: рамката и затъмнението не хващат мишката — таблото и 3D моделът се
   ползват, докато разходката е отворена. Клавиатура: ← → между стъпките, Esc
   затваря; фокусът отива на обяснението и се връща, откъдето е дошъл.
   Екранният четец чува всяка стъпка (aria-live), а при намалено движение няма
   анимации. Къде се помни, че е минала — решава този, който я пуска.

     const guide = createGuide({steps, dim: 0.45, onEnd: reason => …});
     guide.start(0);           // reason: 'done' | 'skip' | 'close'
   Стъпка: {target: '#id' | () => елемент, title, text, group?, before?(), after?(),
            center?: true, buttons?: [{label, primary?, action}]} */
import {t} from './i18n.js';

const CSS = `
.gd-ring{position:fixed;z-index:2147483000;pointer-events:none;border-radius:12px;border:2px solid #8f7bff;
  box-shadow:0 0 0 4px rgba(143,123,255,.28),0 0 0 9999px rgba(12,8,36,var(--gd-dim,.42));
  transition:top .22s ease,left .22s ease,width .22s ease,height .22s ease,opacity .2s}
.gd-ring.gd-nodim{box-shadow:0 0 0 4px rgba(143,123,255,.32)}
.gd-ring.gd-pulse::after{content:'';position:absolute;inset:-6px;border-radius:15px;border:2px solid rgba(143,123,255,.55);animation:gd-pulse 1.6s ease-out infinite}
@keyframes gd-pulse{from{opacity:1;transform:scale(1)}to{opacity:0;transform:scale(1.06)}}
.gd-shade{position:fixed;inset:0;z-index:2147482999;pointer-events:none;background:rgba(12,8,36,var(--gd-dim,.42));transition:opacity .2s}
.gd-pop{position:fixed;z-index:2147483001;width:min(360px,calc(100vw - 24px));box-sizing:border-box;padding:16px 16px 14px;border-radius:16px;
  background:#1d1548;color:#f4f0ff;border:1px solid rgba(167,150,255,.35);box-shadow:0 24px 60px -18px rgba(0,0,0,.6);
  font:14px/1.5 -apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,"Noto Sans",Ubuntu,Arial,sans-serif;
  transition:top .22s ease,left .22s ease,opacity .18s ease,transform .18s ease}
.gd-pop.gd-enter{opacity:0;transform:translateY(6px)}
.gd-pop.gd-center{width:min(440px,calc(100vw - 24px))}
.gd-top{display:flex;align-items:center;gap:10px;margin-bottom:8px}
.gd-step{font:600 11.5px/1 'JetBrains Mono',ui-monospace,monospace;letter-spacing:.08em;color:#b8aaff;text-transform:uppercase}
.gd-group{font-size:11.5px;color:rgba(244,240,255,.6)}
.gd-x{margin-left:auto;width:30px;height:30px;border:0;border-radius:8px;background:transparent;color:rgba(244,240,255,.7);font-size:20px;line-height:1;cursor:pointer}
.gd-x:hover{background:rgba(255,255,255,.08);color:#fff}
.gd-bar{height:3px;margin:0 0 12px;border-radius:2px;background:rgba(167,150,255,.18);overflow:hidden}
.gd-bar i{display:block;height:100%;width:var(--gd-p,0%);background:linear-gradient(90deg,#6e55ff,#a796ff);transition:width .25s ease}
.gd-title{margin:0 0 6px;font:650 17px/1.25 'Unbounded',-apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif;letter-spacing:-.01em;outline:none}
.gd-text{margin:0;color:rgba(244,240,255,.86)}
.gd-text kbd{padding:1px 6px;border:1px solid rgba(167,150,255,.45);border-radius:5px;font:600 12px/1.4 'JetBrains Mono',ui-monospace,monospace}
.gd-actions{display:flex;align-items:center;gap:8px;margin-top:14px;flex-wrap:wrap}
.gd-skip{margin-right:auto;padding:6px 4px;border:0;background:none;color:rgba(244,240,255,.65);font:500 13px/1 inherit;cursor:pointer;text-decoration:underline;text-underline-offset:3px}
.gd-skip:hover{color:#fff}
.gd-btn{min-height:36px;padding:0 14px;border:1px solid rgba(167,150,255,.45);border-radius:9px;background:transparent;color:#f4f0ff;font:600 13.5px/1 inherit;cursor:pointer}
.gd-btn:hover{border-color:#fff}
.gd-btn.gd-primary{border-color:transparent;background:#6e55ff;color:#fff}
.gd-btn.gd-primary:hover{background:#7f69ff}
.gd-btn:disabled{opacity:.4;cursor:not-allowed}
.gd-pop button:focus-visible{outline:3px solid rgba(167,150,255,.7);outline-offset:2px}
.gd-arrow{position:absolute;width:12px;height:12px;background:#1d1548;border:1px solid rgba(167,150,255,.35);transform:rotate(45deg)}
.gd-sr{position:absolute;width:1px;height:1px;overflow:hidden;clip:rect(0 0 0 0);white-space:nowrap}
@media (max-width:640px){
  .gd-pop,.gd-pop.gd-center{left:12px !important;right:12px;width:auto;top:auto !important;bottom:12px}
  .gd-arrow{display:none}
}
@media (prefers-reduced-motion:reduce){
  .gd-ring,.gd-pop,.gd-bar i,.gd-shade{transition:none}
  .gd-ring.gd-pulse::after{animation:none}
  .gd-pop.gd-enter{transform:none}
}`;

let cssDone = false;
function injectCss(){
  if(cssDone) return;
  const style = document.createElement('style');
  style.dataset.guide = '';
  style.textContent = CSS;
  document.head.appendChild(style);
  cssDone = true;
}

const reduced = () => matchMedia('(prefers-reduced-motion: reduce)').matches;
const visible = el => {
  if(!el || !el.isConnected) return false;
  const r = el.getBoundingClientRect();
  if(r.width < 2 || r.height < 2) return false;
  const style = getComputedStyle(el);
  return style.visibility !== 'hidden' && style.display !== 'none';
};
const ESC = {'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'};
const safe = s => String(s ?? '').replace(/[&<>"']/g, c => ESC[c]);
/* в текста на стъпките — само <kbd> и <b>; всичко друго става текст */
const rich = s => safe(s).replace(/&lt;(\/?)(kbd|b)&gt;/g, '<$1$2>');

export function createGuide({steps, dim = 0.42, onEnd = () => {}, label = t('Разходка с обяснения'), counter = null}){
  injectCss();
  let index = -1, ring = null, shade = null, pop = null, live = null, timer = null, back = null, running = false;
  let leaving = null;                    // after() на текущата стъпка

  function build(){
    ring = document.createElement('div');
    ring.className = 'gd-ring gd-pulse';
    ring.style.setProperty('--gd-dim', dim);
    ring.setAttribute('aria-hidden', 'true');
    shade = document.createElement('div');
    shade.className = 'gd-shade';
    shade.style.setProperty('--gd-dim', dim);
    shade.setAttribute('aria-hidden', 'true');
    pop = document.createElement('div');
    pop.className = 'gd-pop gd-enter';
    pop.setAttribute('role', 'dialog');
    pop.setAttribute('aria-modal', 'false');
    pop.setAttribute('aria-label', label);
    live = document.createElement('p');
    live.className = 'gd-sr';
    live.setAttribute('aria-live', 'polite');
    document.body.append(shade, ring, pop, live);
    pop.addEventListener('click', onClick);
    document.addEventListener('keydown', onKey, true);
    addEventListener('resize', place);
    addEventListener('scroll', place, true);
    timer = setInterval(place, 250);     // панели, които се отварят и местят
  }

  function teardown(){
    clearInterval(timer);
    removeEventListener('resize', place);
    removeEventListener('scroll', place, true);
    document.removeEventListener('keydown', onKey, true);
    [ring, shade, pop, live].forEach(el => el?.remove());
    ring = shade = pop = live = null;
  }

  const targetOf = step => {
    if(step.center || !step.target) return null;
    const el = typeof step.target === 'function' ? step.target() : document.querySelector(step.target);
    return visible(el) ? el : null;
  };

  async function show(i){
    if(!running) return;
    if(leaving){ try{ leaving(); }catch{ /* стъпката си чисти сама */ } leaving = null; }
    index = Math.max(0, Math.min(steps.length - 1, i));
    const step = steps[index];
    if(step.before){ try{ await step.before(); }catch{ /* без подготовка — пак показваме */ } }
    if(!running) return;
    leaving = step.after || null;
    const total = steps.length;
    const n = counter ? counter(index) : {now: index + 1, of: total};
    const last = index === total - 1;
    const buttons = step.buttons || [
      ...(index > 0 ? [{label: t('Назад'), action: 'prev'}] : []),
      {label: last ? t('Разбрах') : t('Напред'), primary: true, action: last ? 'done' : 'next'},
    ];
    pop.classList.toggle('gd-center', !targetOf(step));
    pop.innerHTML = `
      <div class="gd-top">${n.of > 1 ? `<span class="gd-step">${safe(t('{номер} от {брой}', {номер: n.now, брой: n.of}))}</span>` : ''}
        ${step.group ? `<span class="gd-group">· ${safe(step.group)}</span>` : ''}
        <button type="button" class="gd-x" data-gd="close" aria-label="${safe(t('Затвори разходката'))}" title="${safe(t('Затвори (Esc)'))}">×</button></div>
      ${n.of > 1 ? `<div class="gd-bar" aria-hidden="true"><i style="--gd-p:${(n.now / n.of * 100).toFixed(1)}%"></i></div>` : ''}
      <h2 class="gd-title" id="gd-title" tabindex="-1">${safe(step.title)}</h2>
      <p class="gd-text" id="gd-text">${rich(step.text)}</p>
      <div class="gd-actions">
        ${step.noSkip ? '' : `<button type="button" class="gd-skip" data-gd="skip">${safe(step.skipLabel || t('Пропусни'))}</button>`}
        ${buttons.map((b, k) => `<button type="button" class="gd-btn${b.primary ? ' gd-primary' : ''}" data-gd-btn="${k}">${safe(b.label)}</button>`).join('')}
      </div>
      <span class="gd-arrow" aria-hidden="true"></span>`;
    pop.setAttribute('aria-describedby', 'gd-text');
    pop.setAttribute('aria-labelledby', 'gd-title');
    pop._buttons = buttons;
    live.textContent = '';
    requestAnimationFrame(() => {
      if(live) live.textContent = n.of > 1 ? t('Стъпка {номер} от {брой}: {заглавие}', {номер: n.now, брой: n.of, заглавие: step.title}) : step.title;
    });
    place();
    pop.classList.add('gd-enter');
    requestAnimationFrame(() => {
      pop?.classList.remove('gd-enter');
      pop?.querySelector('#gd-title')?.focus({preventScroll: true});
    });
    const el = targetOf(step);
    if(el && !reduced()) el.scrollIntoView({block: 'nearest', inline: 'nearest'});
  }

  function place(){
    if(!pop) return;
    const step = steps[index];
    const el = step ? targetOf(step) : null;
    const arrow = pop.querySelector('.gd-arrow');
    const vw = innerWidth, vh = innerHeight, m = 12;
    if(!el){
      ring.style.opacity = '0';
      shade.style.opacity = step?.center ? '1' : '0';
      const w = pop.offsetWidth, h = pop.offsetHeight;
      pop.style.left = Math.max(m, (vw - w) / 2) + 'px';
      pop.style.top = Math.max(m, (vh - h) / 2) + 'px';
      if(arrow) arrow.style.display = 'none';
      return;
    }
    shade.style.opacity = '0';
    ring.style.opacity = '1';
    ring.classList.toggle('gd-nodim', !dim);
    const r = el.getBoundingClientRect();
    const pad = step.pad ?? 6;
    Object.assign(ring.style, {left: r.left - pad + 'px', top: r.top - pad + 'px',
                               width: r.width + pad * 2 + 'px', height: r.height + pad * 2 + 'px'});
    if(vw <= 640){ if(arrow) arrow.style.display = 'none'; return; }   // долу, като лист
    const w = pop.offsetWidth, h = pop.offsetHeight, gap = 16;
    const room = {bottom: vh - r.bottom, top: r.top, right: vw - r.right, left: r.left};
    const order = step.placement ? [step.placement, 'bottom', 'top', 'right', 'left'] : ['bottom', 'top', 'right', 'left'];
    const side = order.find(s => (s === 'bottom' || s === 'top') ? room[s] > h + gap + m : room[s] > w + gap + m) || 'bottom';
    let x, y;
    if(side === 'bottom' || side === 'top'){
      x = Math.min(vw - w - m, Math.max(m, r.left + r.width / 2 - w / 2));
      y = side === 'bottom' ? r.bottom + gap : r.top - h - gap;
    }else{
      y = Math.min(vh - h - m, Math.max(m, r.top + r.height / 2 - h / 2));
      x = side === 'right' ? r.right + gap : r.left - w - gap;
    }
    y = Math.min(vh - h - m, Math.max(m, y));
    pop.style.left = x + 'px';
    pop.style.top = y + 'px';
    if(arrow){
      arrow.style.display = '';
      const ax = Math.min(w - 22, Math.max(10, r.left + r.width / 2 - x - 6));
      const ay = Math.min(h - 22, Math.max(10, r.top + r.height / 2 - y - 6));
      Object.assign(arrow.style, side === 'bottom' ? {top: '-7px', left: ax + 'px', borderRight: '0', borderBottom: '0'}
        : side === 'top' ? {top: h - 6 + 'px', left: ax + 'px', borderLeft: '0', borderTop: '0'}
        : side === 'right' ? {left: '-7px', top: ay + 'px', borderTop: '0', borderRight: '0'}
        : {left: w - 6 + 'px', top: ay + 'px', borderBottom: '0', borderLeft: '0'});
      for(const k of ['top', 'left']) if(!arrow.style[k]) arrow.style[k] = 'auto';
    }
  }

  function onClick(event){
    const named = event.target.closest('[data-gd]')?.dataset.gd;
    if(named === 'close') return end('close');
    if(named === 'skip') return end('skip');
    const k = event.target.closest('[data-gd-btn]')?.dataset.gdBtn;
    if(k == null) return;
    const action = pop._buttons[Number(k)].action;
    if(typeof action === 'function') return action(api);
    if(action === 'next') return show(index + 1);
    if(action === 'prev') return show(index - 1);
    if(action === 'done') return end('done');
  }

  function onKey(event){
    if(!pop) return;
    if(event.key === 'Escape'){
      event.preventDefault();
      event.stopPropagation();
      return end('close');
    }
    if(!pop.contains(document.activeElement)) return;
    if(event.key === 'ArrowRight' && index < steps.length - 1){ event.preventDefault(); show(index + 1); }
    if(event.key === 'ArrowLeft' && index > 0){ event.preventDefault(); show(index - 1); }
  }

  function end(reason){
    if(!running) return;
    running = false;
    if(leaving){ try{ leaving(); }catch{ /* */ } leaving = null; }
    teardown();
    back?.focus?.({preventScroll: true});
    onEnd(reason, index);
  }

  const api = {
    start(i = 0){
      if(running) return show(i);
      back = document.activeElement;
      running = true;
      build();
      return show(i);
    },
    go: i => show(i),
    next: () => show(index + 1),
    stop: () => end('close'),
    get running(){ return running; },
    get index(){ return index; },
  };
  return api;
}

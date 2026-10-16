/* Началото като история при скрол — по идеята на AR Trail
   (artrails.netlify.app: живата карта и „превърти и извърви маршрута“).

   Сцената стои закачена (sticky) и скролът я движи; отляво се сменят
   стъпките, както там. Историята е заснета от истинския 3D модел
   (viewer.html?capture=tour → renders/tour/): скицата на плана с точките
   на стаите, стените израстват, мебелите поникват, камерата влиза в
   дневната, кухнята, спалнята и банята, накрая нощ.

   Леко за браузъра: живият оглед на целия екран изяждаше паметта, затова
   тук са само кадри — и в паметта стоят само тези около мястото, докъдето
   е скролът (WINDOW напред и назад); другите се пускат. Отгоре кадрите са
   прозрачни и стоят вдясно от текста; отвътре покриват целия екран. Лекият
   наклон след мишката е с CSS, не с 3D. */
import {$, $$, lang, number, t, text} from './site.js';

const ROOMS = [{kind: 'living', name: 'Дневна'}, {kind: 'kitchen', name: 'Кухня'},
               {kind: 'bedroom', name: 'Спалня'}, {kind: 'bath', name: 'Баня'}];
const ROOMS_FROM = 0.30, ROOM_SPAN = 0.12, NIGHT_FROM = 0.78;
const EDGES = [0.30, 0.42, 0.54, 0.66, 0.78];       // смяна отгоре ↔ вътре и между стаите
const WINDOW = 6;                                   // кадри в паметта напред и назад (~13 × 5,8 MB)
const WIDE = 1000;
// кадрите вдясно от текста: на компютър и на легнал телефон
const SIDE = matchMedia(`(min-width: ${WIDE}px), (orientation: landscape) and (max-height: 520px)`);

export function tour(section){
  const stage = $('.tour-stage', section);
  const canvas = $('.tour-frames', section);
  const pinsBox = $('.tour-pins', section);
  const hero = $('.tour-hero', section);
  const beats = $$('.tour-beat', section);
  const roomChip = $('.tour-room', section);
  const products = $('.tour-products', section);
  const frameCount = parseInt(section.dataset.frames, 10) || 0;
  const version = section.dataset.version ? '?v=' + section.dataset.version : '';
  const pad = i => String(i + 1).padStart(4, '0');
  // английската обиколка — със скица на английски (renders/tour-en/)
  const src = (lang === 'en' && section.dataset.srcEn) || section.dataset.src;
  const url = i => src.replace('{n}', pad(i)) + version;
  const clamp = x => Math.min(1, Math.max(0, x));

  let p = 0, current = -1, drawn = -1, pins = [];
  const cache = new Map();                          // индекс → Image, само около текущия

  // --- данните за стаите и продуктите: от модела на демото, не измислени ---
  fetch('/demo/model.json').then(r => r.json()).then(m => {
    const style = m.styles?.modern || m.styles?.[m.default_style] || {};
    const items = style.items || [];
    ROOMS.forEach(room => {
      room.area = (m.rooms || []).find(x => x.name === room.name)?.area_m2;
      room.items = items.filter(i => i.room === room.name).length;
    });
    const picked = [];
    for(const kind of ['sofa', 'armchair', 'coffee_table', 'dining_table', 'tv_stand', 'lamp_floor']){
      const it = items.find(i => i.room === 'Дневна' && i.category === kind && i.product?.price && i.product?.image);
      if(it && picked.length < 3) picked.push(it);
    }
    products.innerHTML = picked.map(i => `
      <a class="tour-product" href="${text(i.product.url)}" target="_blank" rel="noopener noreferrer">
        <img src="${text(i.product.image)}" alt="" width="52" height="52" loading="lazy" decoding="async">
        <span><b>${text(i.name)}</b><small>${text(i.product.shop)}</small></span>
        <em>${text(i.product.price_label || Math.round(i.product.price) + ' €')}</em></a>`).join('');
    updateCopy();
  }).catch(() => {});

  // --- точките на стаите (къде са в първия кадър — от заснемането) ---
  fetch(section.dataset.pins).then(r => r.json()).then(list => { pins = list; placePins(); }).catch(() => {});
  function frameRect(){
    // кадърът в платното е „contain" — къде точно лежи на екрана
    const r = canvas.getBoundingClientRect(), s = stage.getBoundingClientRect();
    const aspect = (canvas.width || 16) / (canvas.height || 9);
    let w = r.width, h = w / aspect;
    if(h > r.height){ h = r.height; w = h * aspect; }
    return {x: r.left - s.left + (r.width - w) / 2, y: r.top - s.top + (r.height - h) / 2, w, h};
  }
  function placePins(){
    if(!pins.length) return;
    const f = frameRect();
    pinsBox.innerHTML = pins.map(pin => `
      <span class="tour-pin" style="left:${(f.x + pin.x * f.w).toFixed(1)}px;top:${(f.y + pin.y * f.h - 30).toFixed(1)}px">
        <i></i><span class="tour-pin-card"><b>${text(t(pin.name))}</b>
        <small>${pin.area ? number(pin.area, 1) + ' ' + t('м²') : ''}${pin.items ? ' · ' + t('{брой} предмета', {брой: pin.items}) : ''}</small></span>
      </span>`).join('');
  }

  // --- кадрите: само около текущия ---
  function load(i){
    if(i < 0 || i >= frameCount || cache.has(i)) return;
    const img = new Image();
    img.decoding = 'async';
    img.onload = () => {
      // празното платно е 300×150, не 0 — размерът се слага изрично по първия кадър
      if(canvas.width !== img.naturalWidth){ canvas.width = img.naturalWidth; canvas.height = img.naturalHeight; drawn = -1; placePins(); }
      if(Math.abs(i - current) < Math.abs(drawn - current) || drawn < 0) draw();
    };
    img.src = url(i);
    cache.set(i, img);
  }
  function keepNear(i){
    for(let d = 0; d <= WINDOW; d++){ load(i + d); load(i - d); }
    for(const [k, img] of cache){
      if(Math.abs(k - i) > WINDOW + 2){ img.onload = null; img.src = ''; cache.delete(k); }
    }
  }
  function draw(){
    let i = current;
    const ok = k => cache.get(k)?.complete && cache.get(k).naturalWidth > 0;
    for(let d = 0; d <= WINDOW && !ok(i); d++){
      if(ok(current - d)){ i = current - d; break; }
      if(ok(current + d)){ i = current + d; break; }
    }
    if(!ok(i) || i === drawn) return;
    const ctx = canvas.getContext('2d');
    ctx.clearRect(0, 0, canvas.width, canvas.height);          // отгоре кадрите са прозрачни
    ctx.drawImage(cache.get(i), 0, 0, canvas.width, canvas.height);
    drawn = i;
  }

  // --- текстът отляво: начало, после стъпките ---
  function updateCopy(){
    hero.classList.toggle('on', p < 0.03);
    beats.forEach(beat => beat.classList.toggle('on', p >= +beat.dataset.from && p < +beat.dataset.to));
    const inside = p >= ROOMS_FROM && p < NIGHT_FROM;
    section.classList.toggle('tour-inside', inside);
    if(inside){
      const room = ROOMS[Math.min(3, Math.floor((p - ROOMS_FROM) / ROOM_SPAN))];
      const area = room.area ? number(room.area, 1) + ' ' + t('м²') : '';
      roomChip.innerHTML = `<b>${text(t(room.name))}</b><span>${[area, room.items ? t('{брой} предмета', {брой: room.items}) : ''].filter(Boolean).join(' · ')}</span>`;
    }
    // за миг тъмно при смяна отгоре ↔ вътре и между стаите
    const dip = Math.max(...EDGES.map(b => 1 - Math.abs(p - b) / 0.016));
    canvas.style.opacity = String(1 - clamp(dip));
    pinsBox.style.opacity = String(clamp(1 - p / 0.04));
    section.style.setProperty('--tour-p', String(p));
  }

  // --- мишката: лек наклон отгоре (CSS) ---
  if(!matchMedia('(prefers-reduced-motion: reduce)').matches){
    stage.addEventListener('pointermove', e => {
      const r = stage.getBoundingClientRect();
      section.style.setProperty('--tilt-x', ((e.clientX - r.left) / r.width * 2 - 1).toFixed(3));
      section.style.setProperty('--tilt-y', ((e.clientY - r.top) / r.height * 2 - 1).toFixed(3));
    });
    stage.addEventListener('pointerleave', () => {
      section.style.setProperty('--tilt-x', '0');
      section.style.setProperty('--tilt-y', '0');
    });
  }

  // --- скролът ---
  function measure(){
    const r = section.getBoundingClientRect();
    p = clamp(-r.top / Math.max(1, section.offsetHeight - innerHeight));
    // отгоре кадърът стои вдясно от текста
    const left = SIDE.matches ? $('.tour-copy-col', section).getBoundingClientRect().right + 16 : 0;
    section.style.setProperty('--frames-left', left + 'px');
  }
  // на изправен телефон кадрите заемат точно мястото над текста — каквато и да е
  // височината на екрана (лентите на браузъра я изяждат), не се застъпват с него
  function fitFrames(){
    if(SIDE.matches){ section.style.removeProperty('--frames-h'); return; }
    const active = [hero, ...beats].find(el => el.classList.contains('on'));
    if(!active) return;
    const top = active.getBoundingClientRect().top - stage.getBoundingClientRect().top;
    const head = parseFloat(getComputedStyle(document.documentElement).getPropertyValue('--header-h')) || 68;
    section.style.setProperty('--frames-h', Math.round(Math.max(innerHeight * 0.22, top - head - 16)) + 'px');
  }
  let queued = false;
  const onScroll = () => {
    if(queued) return;
    queued = true;
    requestAnimationFrame(() => {
      queued = false;
      measure();
      updateCopy();
      fitFrames();
      const i = Math.min(frameCount - 1, Math.round(p * (frameCount - 1)));
      if(i !== current){ current = i; keepNear(i); }
      draw();
      if(p < 0.05) placePins();
    });
  };
  addEventListener('scroll', onScroll, {passive: true});
  addEventListener('resize', () => { onScroll(); requestAnimationFrame(placePins); });
  onScroll();
  requestAnimationFrame(placePins);
}

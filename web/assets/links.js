/* Страницата с връзките: магнитната лента, светлината под показалеца, картинката над редовете,
   „Сподели“. Без бисквитки и без localStorage — нищо не се пази. */
const тихо = matchMedia('(prefers-reduced-motion: reduce)').matches;
const мишка = matchMedia('(hover: hover)').matches;

/* Лентата: всяка икона расте според това колко близо е показалецът (до 120 px). */
const лента = document.querySelector('.lk-dock');
if(лента && мишка && !тихо){
  const икони = [...лента.querySelectorAll('a')];
  лента.addEventListener('pointermove', e => {
    for(const a of икони){
      const r = a.getBoundingClientRect();
      const d = Math.abs(e.clientX - (r.left + r.width / 2));
      a.style.setProperty('--m', Math.max(0, 1 - d / 120).toFixed(3));
    }
  });
  лента.addEventListener('pointerleave', () => икони.forEach(a => a.style.setProperty('--m', 0)));
}

/* Светлината следва показалеца в блоковете .lk-spot. */
for(const el of document.querySelectorAll('.lk-spot')){
  el.addEventListener('pointermove', e => {
    const r = el.getBoundingClientRect();
    el.style.setProperty('--x', `${e.clientX - r.left}px`);
    el.style.setProperty('--y', `${e.clientY - r.top}px`);
  });
}

/* Редовете на сайта: картинката тръгва след показалеца, с малко закъснение. */
const кадър = document.querySelector('.lk-preview');
if(кадър && мишка){
  const img = кадър.querySelector('img');
  let x = 0, y = 0, cx = 0, cy = 0, върви = false;
  const стъпка = () => {
    cx += (x - cx) * (тихо ? 1 : 0.18); cy += (y - cy) * (тихо ? 1 : 0.18);
    кадър.style.setProperty('--px', `${cx}px`); кадър.style.setProperty('--py', `${cy}px`);
    if(върви) requestAnimationFrame(стъпка);
  };
  for(const row of document.querySelectorAll('.lk-row[data-preview]')){
    row.addEventListener('pointerenter', e => {
      img.src = row.dataset.preview;
      x = cx = e.clientX + 24; y = cy = e.clientY - 150;
      кадър.classList.add('on');
      if(!върви){ върви = true; requestAnimationFrame(стъпка); }
    });
    row.addEventListener('pointermove', e => { x = e.clientX + 24; y = e.clientY - 150; });
    row.addEventListener('pointerleave', () => { кадър.classList.remove('on'); върви = false; });
  }
}

/* „Сподели“: менюто на телефона, иначе копира адреса. */
const toast = document.querySelector('.lk-toast');
document.querySelector('.lk-share')?.addEventListener('click', async () => {
  const адрес = location.origin + location.pathname;
  try{
    if(navigator.share){ await navigator.share({title: document.title, url: адрес}); return; }
    await navigator.clipboard.writeText(адрес);
    toast.textContent = document.getElementById('lk-copied').textContent;
    toast.classList.add('on');
    setTimeout(() => toast.classList.remove('on'), 1800);
  }catch{ /* отказано — нищо */ }
});

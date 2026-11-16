/* Разходката из функциите и „Помощ“ в 3D огледа (web/assets/guide.js) — изнесено от app.js.
   Бърз старт или всички функции; всяка стъпка осветява контрола и казва какво прави. */

/* ctx — константите и функциите на огледа (app.js), подадени веднъж;
   live — променливите му, четени и писани на живо (get/set). */
export function setupHelp(ctx, live){
  const {CAPTURE, PARAMS, closePops, closeShop, deselect, dock, el, esc, furniturePieces, loadingEl, openShop, select, setPresent, setSide, shop, tr} = ctx;
  /* ---------- разходката и помощта (web/assets/guide.js) ----------
     При първото отваряне: избор „Бърз старт“ или „Всички функции“. Всяка стъпка
     осветява контрола и казва какво прави; моделът се върти и докато е отворена.
     Видяна — помни се в профила (prefs.guide_viewer), без профил — в браузъра.
     „Помощ“ горе: всички функции с търсене и „Покажи“ за всяка. Не се пуска във
     вграден оглед, при заснемане и в режим „Визуализация“. */
  const GUIDE_KEY = 'dometria-guide-viewer';
  const guideAllowed = !CAPTURE && !PARAMS.has('embed') && !PARAMS.has('film') && !PARAMS.has('present');
  const wait = ms => new Promise(r => setTimeout(r, ms));
  // менютата на лентата се отварят след кликa „Напред“ — иначе общият клик ги затваря веднага
  const openPop = async name => {
    await wait(40);
    const b = dock.querySelector(`[data-pop="${name}"]`);
    if(b && b.getAttribute('aria-expanded') !== 'true') b.click();
  };
  const samplePiece = () => {
    const priced = furniturePieces().filter(p => p.userData.entry.product?.price);
    return priced.find(p => p.userData.entry.category === 'sofa') || priced[0];
  };
  const sideTab = async name => {
    await wait(40);
    if(document.body.classList.contains('side-closed')) setSide(true);
    document.querySelector(`#tabs button[data-tab="${name}"]`)?.click();
  };
  const GROUPS = {move: tr('Движение'), views: tr('Изгледи'), look: tr('Стил, бюджет, ден и нощ'), layers: tr('Слоеве и разрез'),
                  decor: tr('Декор'), edit: tr('Местене и отмяна'), shop: tr('Каталог'), card: tr('Избрана мебел'),
                  panels: tr('Панели'), present: tr('Визуализация'), more: tr('Доклад и помощ')};
  function viewerSteps(){
    const all = [
      {id: 'orbit', g: 'move', target: '#modes [data-mode="orbit"]', title: tr('Оглед'),
       text: tr('Влачете с мишката, за да въртите апартамента; колелцето приближава, а с десния бутон го премествате.')},
      {id: 'walk', g: 'move', target: '#modes [data-mode="walk"]', title: tr('Разходка'),
       text: tr('Влизате вътре, на височината на очите. Движите се с <kbd>W</kbd> <kbd>A</kbd> <kbd>S</kbd> <kbd>D</kbd>, <kbd>Shift</kbd> е за бърз ход, а с влачене гледате наоколо.')},
      {id: 'views', g: 'views', before: () => openPop('views'), after: () => closePops(), target: '#views', title: tr('Изгледи на камерата'),
       text: tr('Общ изглед, отгоре, откъм входа, откъм прозорците и „Като плана“ — готови гледни точки с едно щракване.')},
      {id: 'style', g: 'look', before: () => openPop('styles'), after: () => closePops(), target: '#styles', title: tr('Стил'),
       text: tr('Модерен, Скандинавски или Класически — мебелите, материалите и осветлението се сменят на място, а сумата горе се обновява.')},
      {id: 'budget', g: 'look', when: () => !el('budgetItem').hidden, before: () => openPop('budgets'), after: () => closePops(),
       target: '#budgets', title: tr('Бюджет'),
       text: tr('Същият апартамент с други суми — от само необходимото до пълното обзавеждане с най-скъпите продукти.')},
      {id: 'time', g: 'look', target: '#daynight', title: tr('Ден и нощ'),
       text: tr('Денем слънцето влиза през прозорците; нощем светват лампите и се вижда изчислената осветеност.')},
      {id: 'layers', g: 'layers', before: () => openPop('layers'), after: () => closePops(), target: '#layers', title: tr('Слоеве и разрез'),
       text: tr('Скрийте мебелите или остъкляването, покажете етикетите на стаите, а „Разрез“ реже стените на 1,2 м — всяка стая се вижда отгоре като на чертеж.')},
      {id: 'decor', g: 'decor', before: () => openPop('decorLevels'), after: () => closePops(), target: '#decorLevels', title: tr('Декор'),
       text: tr('Четири нива — от най-нужното до визуализация като от интериорен дизайнер: книги, вази, растения, възглавници. Декорът не влиза в сумата.')},
      {id: 'edit', g: 'edit', target: '#editing', title: tr('Местене и отмяна'),
       text: tr('С „Мести“ влачите мебел с мишката, а <kbd>Q</kbd> и <kbd>E</kbd> я завъртат. „Върни по местата“ връща всичко както е генерирано.')},
      {id: 'shop', g: 'shop', target: '#dockShop', title: tr('Каталогът'),
       text: tr('Всички продукти от магазините — търсите, филтрирате по вид и добавяте с „+“ в избрана стая. Добавеното може да се мести веднага.')},
      {id: 'shop-active', g: 'shop', before: async () => { await wait(40); openShop('active'); }, after: () => { if(!shop.hidden) closeShop(); },
       target: '#shopSeg', title: tr('Активни предмети'),
       text: tr('Всичко, което е в апартамента сега: клик маха предмет, „+“ добавя още един, „Ресет“ връща генерираното, а „Общо“ е сумата.')},
      {id: 'card', g: 'card', when: () => !!samplePiece(), before: async () => { await wait(40); const p = samplePiece(); if(p) select(p); },
       after: () => deselect(), target: '#product', title: tr('Карта на мебелта'),
       text: tr('Щракнете върху мебел — показват се снимката от магазина, размерите, цената и датата на проверката ѝ, с връзки към магазина и към Google.')},
      {id: 'swap', g: 'card', when: () => !!samplePiece(), before: async () => { await wait(40); if(!live.picked){ const p = samplePiece(); if(p) select(p); } },
       after: () => deselect(), target: '#productSwap', title: tr('Друг вариант'),
       text: tr('Стрелките сменят мебелта с друга от същия вид, която се побира на същото място. Смяната се отменя с „Върни“ в бележката.')},
      {id: 'materials', g: 'panels', before: () => sideTab('materials'), target: '#side', placement: 'left', title: tr('Материали'),
       text: tr('Цвят на стените, настилки и плочки — всяка с цена на квадратен метър, сметната за площта на този апартамент.')},
      {id: 'light', g: 'panels', before: () => sideTab('light'), after: () => document.querySelector('#tabs button[data-tab="materials"]')?.click(),
       target: '#side', placement: 'left', title: tr('Светлина'),
       text: tr('Варианти за тавана с цена и оценка на осветеността на всяка стая спрямо нормата EN 12464-1; „Виж нощем“ и картата на пода показват къде е тъмно.')},
      {id: 'present', g: 'present', target: '#viewMode [data-present="1"]', title: tr('Визуализация'),
       text: tr('Апартаментът на цял екран, като интериорни снимки: камера за всяко помещение, стил, декор, бюджет и ден/нощ. Излизате с Esc.')},
      {id: 'report', g: 'more', when: () => !el('repOpen').hidden, target: '#repOpen', title: tr('Доклад за клиента'),
       text: tr('Споделяем доклад с 2D плана, 3D изгледи, продуктите и сумата по помещения — с линк и PDF.')},
      {id: 'help', g: 'more', target: '#helpOpen', title: tr('Помощ'),
       text: tr('Тук са всички функции с кратко обяснение и търсене, а разходките — бърза и пълна — се пускат отново по всяко време.')},
    ];
    return all.filter(s => !s.when || s.when()).map(s => ({...s, group: GROUPS[s.g]}));
  }
  const QUICK = ['orbit', 'walk', 'style', 'card', 'shop', 'help'];

  let guideMod = null, viewerGuide = null, guideSaved = false, guideUser = false;
  const loadGuide = async () => (guideMod ||= await import('/assets/guide.js'));
  async function rememberGuide(){
    if(guideSaved) return;
    guideSaved = true;
    live.prefs.set(GUIDE_KEY, 'done');                 // без съгласие — само в профила
    if(guideUser) fetch('/api/auth/profile', {method: 'POST', headers: {'Content-Type': 'application/json'},
                                body: JSON.stringify({prefs: {guide_viewer: 'done'}})}).catch(() => {});
  }
  async function startGuideTour(mode = 'quick', at = null){
    const {createGuide} = await loadGuide();
    viewerGuide?.stop();
    closeHelp(false);
    if(live.presenting) setPresent(false);
    const all = viewerSteps();
    const steps = mode === 'quick' ? QUICK.map(id => all.find(s => s.id === id)).filter(Boolean) : all;
    const start = at ? Math.max(0, steps.findIndex(s => s.id === at)) : 0;
    viewerGuide = createGuide({steps, dim: 0.22, label: mode === 'quick' ? tr('Бърз старт в 3D огледа') : tr('Всички функции на 3D огледа'),
                               onEnd: () => { rememberGuide(); viewerGuide = null; }});
    viewerGuide.start(start);
  }
  async function offerTour(){
    const {createGuide} = await loadGuide();
    let chosen = false;
    const pick = mode => g => { chosen = true; g.stop(); startGuideTour(mode); };
    const quick = viewerSteps().filter(s => QUICK.includes(s.id)).length;
    const chooser = createGuide({label: tr('Разходка из 3D огледа'), dim: 0.22, steps: [{center: true,
      title: tr('Добре дошли в 3D огледа'),
      text: tr('Кратка разходка показва как да се движите и какво може да се сменя. Изберете колко подробно — можете да я пуснете отново от „Помощ“ горе.'),
      skipLabel: tr('Не сега'),
      buttons: [{label: tr('Всички функции'), action: pick('full')},
                {label: tr('Бърз старт · {брой} стъпки', {брой: quick}), primary: true, action: pick('quick')}]}],
      onEnd: () => { if(!chosen) rememberGuide(); }});
    chooser.start(0);
  }

  /* помощта: всички функции с търсене */
  let helpReturn = null;
  function renderHelp(){
    const q = el('helpSearch').value.trim().toLowerCase();
    const steps = viewerSteps();
    const shown = steps.filter(s => !q || (s.title + ' ' + s.text + ' ' + s.group).toLowerCase().includes(q));
    el('helpQuickCount').textContent = tr('{брой} стъпки · около минута', {брой: QUICK.filter(id => steps.some(s => s.id === id)).length});
    el('helpFullCount').textContent = tr('{брой} стъпки по групи', {брой: steps.length});
    const groups = [...new Set(shown.map(s => s.group))];
    el('helpList').innerHTML = groups.map(g => `<h3>${esc(g)}</h3>` + shown.filter(s => s.group === g).map(s =>
      `<div class="help-item"><b>${esc(s.title)}</b><button type="button" data-help-show="${esc(s.id)}">${esc(tr('Покажи'))}</button>
        <p>${esc(s.text).replace(/&lt;(\/?)kbd&gt;/g, '<$1kbd>')}</p></div>`).join('')).join('')
      || `<p class="help-empty">${esc(tr('Няма такава функция — опитайте с друга дума.'))}</p>`;
  }
  function openHelp(){
    helpReturn = document.activeElement;
    viewerGuide?.stop();
    el('help').hidden = false;
    el('helpSearch').value = '';
    renderHelp();
    el('helpSearch').focus();
  }
  function closeHelp(restore = true){
    if(el('help').hidden) return;
    el('help').hidden = true;
    if(restore) helpReturn?.focus?.();
  }
  el('helpOpen').addEventListener('click', openHelp);
  el('helpSearch').addEventListener('input', renderHelp);
  el('help').addEventListener('click', event => {
    if(event.target.closest('[data-help-close]')) return closeHelp();
    const tour = event.target.closest('[data-tour]')?.dataset.tour;
    if(tour) return startGuideTour(tour);
    const show = event.target.closest('[data-help-show]')?.dataset.helpShow;
    if(show) startGuideTour('full', show);
  });
  el('help').addEventListener('keydown', event => {
    if(event.key === 'Escape'){ event.stopPropagation(); closeHelp(); }
    if(event.key === 'Tab'){
      const items = [...el('help').querySelectorAll('button, input')].filter(x => x.offsetParent);
      const first = items[0], last = items[items.length - 1];
      if(event.shiftKey && document.activeElement === first){ event.preventDefault(); last.focus(); }
      else if(!event.shiftKey && document.activeElement === last){ event.preventDefault(); first.focus(); }
    }
  });

  if(guideAllowed){
    el('helpOpen').hidden = false;
    (async () => {
      // след като моделът и обзавеждането са заредени
      for(let i = 0; i < 240 && (loadingEl.style.display !== 'none' || !furniturePieces().length); i++) await wait(500);
      if(loadingEl.style.display !== 'none') return;
      let done = false;
      done = live.prefs.get(GUIDE_KEY) === 'done';
      try{
        const {user} = await (await fetch('/api/auth/me')).json();
        if(user){ guideUser = true; done = user.prefs?.guide_viewer === 'done'; }   // с профил — профилът решава
      }catch{ /* без профил — браузърът */ }
      // сама се предлага само ако може да се запомни, че е видяна (профилът или
      // разрешените функционални бисквитки) — иначе би идвала при всяко отваряне;
      // от „Помощ“ се пуска винаги
      // дошли са за AI Render (?ai=1) — разходката не застава отгоре
      if(!done && !live.presenting && !live.AI_ASKED && (guideUser || live.allowed('functional'))) setTimeout(offerTour, 700);
    })();
  }

  return {wait};
}

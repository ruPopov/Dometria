/* Стиловете и бюджетът (core/budget.py): смяна на стила, вариантите по бюджет — изнесено от app.js. */
import {loadStyle, disposeGroup, setDetail} from './furniture.js';
import * as THREE from 'three';
import {whenTexturesReady} from './materials.js';

/* ctx — константите и функциите на огледа (app.js), подадени веднъж;
   live — променливите му, четени и писани на живо (get/set). */
export function setupStyles(ctx, live){
  const {PARAMS, STYLE_NAMES, applyDecorLevel, applyTime, collectGlowing, el, lang, lightTheLamps, loadingEl, parts, precompile, refreshWindowShadows, scene, splashGroup, tr} = ctx;
  /* ---------- стилове ---------- */
  function buildStyleButtons(){
    // сканираният дом (core/scan.py): първият стил е обзавеждането, както е в жилището
    Object.entries(live.meta.styles || {}).forEach(([name, style]) => { if(style.scanned) STYLE_NAMES[name] = tr('Както е сега'); });
    const host = el('styles');
    Object.keys(live.meta.styles || {}).forEach(name => {
      const button = document.createElement('button');
      button.className = 'pop-opt';
      button.dataset.style = name;
      button.textContent = STYLE_NAMES[name] || name;
      button.setAttribute('aria-pressed', 'false');
      button.addEventListener('click', () => switchStyle(name));
      host.appendChild(button);
    });
  }

  /* ---------- бюджет (core/budget.py) ----------
     Стилът носи вариантите с други суми: общият списък с мебелите
     (budget_items) и за всеки вариант — кои от тях, декорът, сметката и
     осветеността (null — като на избрания). При смяна вариантът става
     съдържанието на стила и стилът се презарежда: сметката, осветлението и
     кухнята го четат оттам, както досега. ?budget=6000 отваря с този вариант. */
  const budgetIndex = {};
  const budgetVariants = name => live.meta.styles?.[name]?.budgets || [];
  // хилядите — с интервал на български (6 000 €, както при качването), със запетая на английски
  const euros = v => String(Math.round(v)).replace(/\B(?=(\d{3})+(?!\d))/g, lang === 'bg' ? '\u00a0' : ',') + ' €';
  const budgetLabel = v => v.amount ? euros(v.amount) : tr('Без ограничение');
  function useBudget(name, index){
    const style = live.meta.styles[name], variant = style?.budgets?.[index];
    if(!variant) return;
    Object.assign(style, {
      items: variant.items.map(i => style.budget_items[i]),
      decor: variant.decor, total: variant.total, under_cabinet: variant.under_cabinet,
      backsplash: variant.backsplash, lighting: variant.lighting || style._lighting,
    });
    budgetIndex[name] = index;
  }
  function initBudgets(){
    const asked = Number(PARAMS.get('budget'));
    Object.keys(live.meta.styles || {}).forEach(name => {
      const variants = budgetVariants(name);
      if(!variants.length) return;
      live.meta.styles[name]._lighting = live.meta.styles[name].lighting;      // осветеността на избрания
      const chosen = Math.max(0, variants.findIndex(v => v.chosen));
      const wanted = asked ? variants.findIndex(v => v.amount === asked) : -1;
      if(wanted >= 0 && wanted !== chosen) useBudget(name, wanted);
      else budgetIndex[name] = chosen;
    });
  }
  function buildBudgetButtons(){
    const variants = budgetVariants(live.currentStyle), style = live.meta.styles?.[live.currentStyle];
    el('budgetItem').hidden = el('pvBudget').hidden = variants.length < 2;
    const host = el('budgets'), seg = el('pvBudget');
    host.querySelectorAll('button, .pop-note').forEach(node => node.remove());
    seg.textContent = '';
    variants.forEach((variant, index) => {
      const pressed = String(index === budgetIndex[live.currentStyle]);
      const button = document.createElement('button');
      button.className = 'pop-opt';
      button.setAttribute('aria-pressed', pressed);
      button.innerHTML = '<span class="pop-two"><b></b><small></small></span>';
      button.querySelector('b').textContent = budgetLabel(variant)
        + (variant.chosen && style.budget?.amount ? ' · ' + tr('вашият') : '');
      button.querySelector('small').textContent = tr('{сума} · {брой} предмета',
        {сума: euros(variant.total?.total_eur || 0), брой: variant.items.length});
      button.addEventListener('click', () => switchBudget(index));
      host.appendChild(button);
      const chip = document.createElement('button');
      chip.setAttribute('aria-pressed', pressed);
      chip.textContent = budgetLabel(variant);
      chip.addEventListener('click', () => switchBudget(index));
      seg.appendChild(chip);
    });
    if(style?.budget?.amount && !style.budget.fits){
      const note = document.createElement('p');
      note.className = 'pop-note';
      note.textContent = tr('Сумата не стига за най-необходимото — най-евтиният вариант е {сума}.',
                            {сума: euros(style.budget.min_eur)});
      host.appendChild(note);
    }
  }
  async function switchBudget(index){
    const name = live.currentStyle;
    if(!name || budgetIndex[name] === index) return;
    useBudget(name, index);
    live.currentStyle = null;                   // switchStyle презарежда само друг стил
    await switchStyle(name);
  }

  async function switchStyle(name){
    const style = live.meta.styles?.[name];
    if(!style || name === live.currentStyle) return;
    live.currentStyle = name;

    document.querySelectorAll('#styles button, #pvStyles button')
            .forEach(b => b.setAttribute('aria-pressed', String(b.dataset.style === name)));
    live.deselect();

    /* Първият стил се чака на празен екран. Следващият се зарежда, докато
       старото обзавеждане още стои, и двете се преливат едно в друго. */
    const first = !live.furnitureGroup.children.length;
    const busy = el('busy');
    const progress = (done, all, unit) => {
      const text = unit === 'MB'
        ? tr('Зареждане на обзавеждането… {готови} от {всички} MB', {готови: done.toFixed(1), всички: all.toFixed(1)})
        : tr('Зареждане на обзавеждането… {готови} от {всички}', {готови: done, всички: all});
      if(first) loadingEl.textContent = text; else busy.textContent = text;
    };
    if(first){ loadingEl.textContent = tr('Зареждане на обзавеждането…'); loadingEl.style.display = 'grid'; }
    else busy.hidden = false;
    const next = await loadStyle([...style.items, ...(style.decor || [])], progress, name);
    busy.hidden = true;
    if(live.currentStyle !== name){ disposeGroup(next); return; }   // междувременно е избран друг
    const reveal = first ? () => {} : live.crossfade(650);

    scene.remove(live.furnitureGroup);
    disposeGroup(live.furnitureGroup);
    live.furnitureGroup = next;
    await live.applyEdits(name);                 // добавеното и махнатото от каталога
    // стените и подът в тона на стила — докато човек не избере свои
    if(!live.wallChosen) live.paintWalls(live.STYLE_WALL[name] || live.WALL_COLOURS[0], false);
    // подът по стила, докато човекът не е избрал свой: класическият — рибена кост
    const стилов = live.STYLE_FLOOR[name];
    if(!live.floorChosen && стилов && [...el('floorSelect').options].some(o => o.value === стилов)) el('floorSelect').value = стилов;
    if(el('floorSelect').value) live.setFloor(el('floorSelect').value);
    live.dressBath();
    live.buildBacksplash();

    live.furnitureGroup.visible = el('t-furniture').checked;
    splashGroup.visible = live.furnitureGroup.visible;
    scene.add(live.furnitureGroup);
    collectGlowing();
    lightTheLamps();
    applyDecorLevel();
    applyTime();

    /* ?debug=facing рисува стрелка от всяка мебел по посоката, в която
       гледа. Проверката трябва да минава по същия път като същинския код —
       отделна страница вече веднъж ме подведе. */
    if(new URLSearchParams(location.search).get('debug') === 'facing'){
      live.furnitureGroup.children.forEach(piece => {
        const box = new THREE.Box3().setFromObject(piece);
        const centre = box.getCenter(new THREE.Vector3());
        const forward = new THREE.Vector3(0, 0, -1).applyQuaternion(piece.quaternion);
        const arrow = new THREE.ArrowHelper(forward, new THREE.Vector3(centre.x, box.max.y + 0.05, centre.z),
                                            0.6, 0xcc2222, 0.18, 0.12);
        live.furnitureGroup.add(arrow);
      });
    }
    live.colliders = [parts.walls, parts.glass, ...live.furnitureGroup.children].filter(Boolean);
    if(live.cutPlane) live.setCut(live.cutPlane);
    refreshWindowShadows();
    // кадрите за сайта и проверката са с пълните модели, огледът — по разстоянието
    setDetail(live.furnitureGroup, live.captureDetail ? 0 : 'auto');

    const total = live.showTotals(style);
    live.buildDecorList(style);
    applyDecorLevel();
    live.updateResetButton();
    if(live.presenting && live.mode === 'walk'){
      // предметите на новия стил — пълните модели отблизо
      setDetail(live.furnitureGroup, 'auto');
    }
    await whenTexturesReady();
    await precompile();
    loadingEl.style.display = 'none';
    reveal();
    buildBudgetButtons();
    live.tellParent({type: 'archistudio:style', style: name, total: total.total_eur ?? null});
  }

  return {switchStyle, buildStyleButtons, initBudgets, budgetVariants, budgetIndex};
}

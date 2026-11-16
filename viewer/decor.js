/* Декорът (core/decor.py): колко от него се вижда — изнесено от app.js. */

/* ctx — константите и функциите на огледа (app.js), подадени веднъж;
   live — променливите му, четени и писани на живо (get/set). */
export function setupDecor(ctx, live){
  const {PARAMS, el, lampGroup, reflectMirrors, refreshWindowShadows, renderer, scheduleProbes, setTimeParams} = ctx;
  /* ---------- декор (core/decor.py) ----------
     Книгите, свещите, възглавниците, растенията — в четири нива: всяко ниво
     добавя към предишното. По подразбиране „премиум"; ?decor=minimal|
     standard|premium|luxury. Декорът не е продукт и не влиза в сметката. */
  const DECOR_LEVELS = {minimal: 1, standard: 2, premium: 3, luxury: 4};
  let decorLevel = DECOR_LEVELS[PARAMS.get('decor')] || 3;
  const isDecor = piece => !!piece.userData.entry?.decor;
  const decorShown = piece => !isDecor(piece) || piece.userData.entry.level <= decorLevel;
  function applyDecorLevel(){
    live.furnitureGroup.children.forEach(piece => {
      if(isDecor(piece)) piece.visible = decorShown(piece) && !piece.userData.cutHidden;
    });
    // лампите от декора светят само ако ги има
    // скритият декор гаси лампата си със сила, не с видимост — броят на
    // светлините в сцената остава постоянен (`assignLamps`)
    lampGroup.children.forEach(light => {
      if(light.userData.piece && isDecor(light.userData.piece)) light.userData.off = !light.userData.piece.visible;
    });
    setTimeParams(live.tod);
    document.querySelectorAll('.decor-row')
            .forEach(row => { row.hidden = +row.dataset.level > decorLevel; });
    document.querySelectorAll('#decorLevels button, #pvDecor button')
            .forEach(b => b.setAttribute('aria-pressed', String(+b.dataset.level === decorLevel)));
    if(live.picked && !live.picked.visible) live.deselect();
    renderer.shadowMap.needsUpdate = true;
    refreshWindowShadows();
  }
  function setDecorLevel(level){
    if(level === decorLevel) return;
    const reveal = live.crossfade(350);
    decorLevel = level;
    applyDecorLevel();
    if(live.furnitureGroup.children.length) reflectMirrors();
    scheduleProbes();
    reveal();
  }
  ['decorLevels', 'pvDecor'].forEach(id => el(id).addEventListener('click', event => {
    const button = event.target.closest('button[data-level]');
    if(button) setDecorLevel(+button.dataset.level);
  }));

  return {isDecor, setDecorLevel, applyDecorLevel, decorShown};
}

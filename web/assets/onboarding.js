/* Първата разходка в таблото — при първото влизане в профила.

   Нов профил: какво е Dometria, после стъпка по стъпка — нов план, стил и бюджет,
   проверката на плана, 3D огледът и помощта. Профил с планове: следващите
   действия според това, което има (план за проверка, готов план за 3D, нов чертеж) —
   не го връща в началото. Свършена, пропусната или затворена — помни се в профила
   (prefs.guide_dashboard) и в браузъра; пуска се отново от „Помощ“ и от настройките. */
import {createGuide} from './guide.js';
import {t} from './i18n.js';

export const SEEN_KEY = 'dometria-guide-dashboard';

export function seen(me){
  if(me?.prefs?.guide_dashboard === 'done') return true;
  try{ return localStorage.getItem(SEEN_KEY) === me?.email; }catch{ return false; }
}

function remember(me, save){
  try{ localStorage.setItem(SEEN_KEY, me?.email || '1'); }catch{ /* без хранилище — профилът стига */ }
  save({guide_dashboard: 'done'}).catch(() => {});
}

const toTablo = () => { if(!location.hash.startsWith('#tablo') && location.hash) location.hash = '#tablo'; };
const nav = (name, phone) => () => document.querySelector(phone ? '.dash-menu' : `[data-nav="${name}"]`);

export function dashboardGuide({me, plans, phone, save}){
  const review = plans.find(p => p.stage === 'преглед');
  const ready = plans.find(p => p.stage === 'готово' && p.result);
  const computer = phone ? ' ' + t('3D огледът е за компютър — на телефона виждате плана, проверката и сумата.') : '';
  const help = {target: () => document.querySelector(phone ? '.dash-menu' : '[data-guide-start]'),
                title: t('Помощ по всяко време'),
                text: t('Тази разходка се пуска отново от „Помощ“ в менюто или от Настройки → Предпочитания. В 3D огледа има отделна разходка за всичките му функции.')};
  let steps;
  if(!plans.length){
    steps = [
      {center: true, title: t('Добре дошли в Dometria'),
       text: t('Dometria превръща чертежа на вашия апартамент в 3D модел, обзаведен с истински продукти от магазините, и смята ориентировъчната цена.'),
       buttons: [{label: t('Покажи ми как'), primary: true, action: 'next'}], skipLabel: t('Не сега')},
      {target: nav('nov', phone), title: t('Първият план започва оттук'),
       text: t('„Нов план“ отваря четири кратки стъпки. Нужна е снимка, скан или експорт на чертежа — PNG, JPEG или WebP, до 15 MB.')},
      {before: () => { if(!location.hash.startsWith('#nov')) location.hash = '#nov'; }, target: '.wiz-steps',
       title: t('Чертеж, данни, бюджет, преглед'),
       text: t('Качвате чертежа, после въвеждате мащаба и височината на тавана. На последната стъпка проверявате данните и пускате генерирането.')},
      {target: '.wiz-steps [data-step-dot="2"]', title: t('Стил и бюджет'),
       text: t('В „Данни“ избирате стила — Модерен, Скандинавски или Класически, а в „Бюджет“ — колко да струва обзавеждането. Платените планове генерират и трите стила.')},
      {target: nav('planove', phone), title: t('Проверка, после 3D'),
       text: t('След разчитането планът чака вашата проверка: поправяте стените и стаите върху чертежа и потвърждавате. Готовият план се отваря в 3D от „Моите планове“.') + computer},
      help,
    ];
  }else{
    steps = [
      {center: true, title: t('Добре дошли в таблото'),
       text: t('Ето накратко какво можете да направите с плановете си сега.'),
       buttons: [{label: t('Покажи'), primary: true, action: 'next'}], skipLabel: t('Не сега')},
    ];
    if(review) steps.push({before: toTablo, target: () => document.querySelector(`.dash-active-review[href="#proverka/${review.id}"]`)
                                                    || document.querySelector(`#recent a[href="#proverka/${review.id}"]`),
                           title: t('Един план чака проверка'),
                           text: t('Разчитането на „{име}“ е готово. Отворете „Провери плана“, поправете каквото не е вярно и потвърдете — чак тогава се строи 3D моделът.', {име: review.name})});
    if(ready) steps.push({before: toTablo, target: () => document.querySelector(`#recent a[href="#3d/${ready.id}"]`),
                          title: t('Отворете готовия план в 3D'),
                          text: t('В огледа сменяте стил, бюджет, материали и мебели, а с бутона „Доклад“ правите доклад за клиента — с линк и PDF.') + computer});
    steps.push({target: nav('nov', phone), title: t('Следващ чертеж'),
                text: t('Нов план се качва оттук — проверката на плана и 3D моделът вървят по същия начин.')});
    steps.push(help);
  }
  return createGuide({steps, dim: 0.42, label: t('Разходка из таблото'), onEnd: () => remember(me, save)});
}

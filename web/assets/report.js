/* Споделеният доклад (/r/<знак>) — данните са замразени при създаването (core/report.py):
   цените, магазините и датите на проверка са от каталога на сървъра, не от браузъра.
   „Свали като PDF“ е печатът на браузъра (report.css има оформление за печат) —
   без външна услуга и без нова библиотека. */
import {t, lang, locale} from './i18n.js';

const $ = s => document.querySelector(s);
const ESC = {'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'};
const text = v => String(v ?? '').replace(/[&<>"']/g, c => ESC[c]);
const euro = v => new Intl.NumberFormat(locale, {style: 'currency', currency: 'EUR', maximumFractionDigits: v < 100 ? 2 : 0}).format(v);
const num = (v, d = 1) => new Intl.NumberFormat(locale, {maximumFractionDigits: d}).format(v);
const day = iso => iso ? new Date(iso + 'T12:00:00').toLocaleDateString(locale, {day: 'numeric', month: 'long', year: 'numeric'}) : '—';
const shortDay = iso => iso ? new Date(iso + 'T12:00:00').toLocaleDateString(locale, {day: 'numeric', month: 'short', year: 'numeric'}) : '—';
const TOP = 10;                  // по вид — първите десет, останалите заедно
const STYLE = {modern: t('Модерен'), nordic: t('Скандинавски'), classic: t('Класически')};
const safeUrl = u => /^https?:\/\//i.test(u || '') ? u : null;

const token = location.pathname.split('/')[2] || '';

function bars(table, entries, total){
  table.innerHTML = `<caption class="sr-only">${text(table.id === 'rp-by-room' ? t('Сумата по помещения') : t('Сумата по вид'))}</caption>`
    + entries.map(([name, value]) => {
      const share = total ? value / total * 100 : 0;
      return `<tr><th scope="row">${text(t(name))}</th>
        <td class="rp-bar"><i style="--w:${share.toFixed(1)}%"></i></td>
        <td class="rp-num">${euro(value)}</td><td class="rp-share">${num(share, 0)} %</td></tr>`;
    }).join('');
}

function render(r){
  document.title = `${r.title || r.plan_name} — ${t('Доклад за проекта')} — Dometria`;
  $('#rp-title').textContent = r.title || r.plan_name || t('Апартамент');
  const created = new Date(r.created * 1000).toLocaleDateString(locale, {day: 'numeric', month: 'long', year: 'numeric'});
  $('#rp-sub').textContent = t('Създаден на {дата}', {дата: created});
  $('#rp-created').textContent = created;
  $('#rp-total').textContent = euro(r.totals.total_eur);
  $('#rp-total-sub').textContent = t('{брой} продукта от магазини', {брой: r.totals.items})
    + (r.totals.unpriced_items ? ' · ' + t('{брой} без цена не са включени', {брой: r.totals.unpriced_items}) : '');
  $('#rp-style').textContent = STYLE[r.style] || r.style;
  $('#rp-area').textContent = r.area_m2 ? `${num(r.area_m2, 1)} ${t('м²')}` : '—';
  $('#rp-rooms-count').textContent = r.rooms?.length ? t('{брой} помещения', {брой: r.rooms.length}) : '';
  const {from, to} = r.prices_checked || {};
  $('#rp-checked').textContent = from === to ? shortDay(from) : `${shortDay(from)} – ${shortDay(to)}`;

  const images = [];
  if(r.plan_svg) images.push(`<figure class="rp-fig rp-fig-plan"><img src="/r/${text(token)}/${text(r.plan_svg)}" alt="${text(t('2D план на апартамента'))}"><figcaption>${text(t('2D план'))}</figcaption></figure>`);
  (r.shots || []).forEach((shot, i) => images.push(`<figure class="rp-fig"><img src="/r/${text(token)}/${text(shot)}" alt="${text(t('3D изглед {номер}', {номер: i + 1}))}" loading="lazy"><figcaption>${text(t('3D изглед {номер}', {номер: i + 1}))}</figcaption></figure>`));
  $('#rp-images').innerHTML = images.join('') || `<p class="rp-muted">${text(t('Докладът е без изображения.'))}</p>`;

  bars($('#rp-by-room'), Object.entries(r.totals.by_room || {}), r.totals.total_eur);
  const kinds = Object.entries(r.totals.by_category || {});
  const rest = kinds.slice(TOP).reduce((s, [, v]) => s + v, 0);
  bars($('#rp-by-category'), kinds.length > TOP + 1 ? [...kinds.slice(0, TOP), [t('Останалите ({брой} вида)', {брой: kinds.length - TOP}), rest]] : kinds,
       r.totals.total_eur);

  $('#rp-items-note').textContent = t('Всеки продукт води към страницата си в магазина. Датата е денят, в който е проверена цената.');
  const rooms = [...new Set(r.items.map(i => i.room))];
  $('#rp-items').innerHTML = rooms.map(room => {
    // еднаквите продукти в една стая — на един ред, с брой
    const groups = new Map();
    r.items.filter(i => i.room === room).forEach(i => {
      const key = [i.name, i.url, i.price].join('|');
      if(groups.has(key)) groups.get(key).qty++; else groups.set(key, {...i, qty: 1});
    });
    const list = [...groups.values()];
    const sum = list.reduce((s, i) => s + (i.price_eur ?? i.price) * i.qty, 0);
    return `<section class="rp-room">
      <h3>${text(t(room))} <span>${euro(sum)}</span></h3>
      <table class="rp-items">
        <thead><tr><th scope="col">${text(t('Продукт'))}</th><th scope="col">${text(t('Вид'))}</th><th scope="col">${text(t('Магазин'))}</th>
          <th scope="col" class="rp-num">${text(t('Бр.'))}</th><th scope="col" class="rp-num">${text(t('Цена'))}</th><th scope="col">${text(t('Проверена'))}</th></tr></thead>
        <tbody>${list.map(i => {
          const url = safeUrl(i.url), google = safeUrl(i.google_url);
          return `<tr>
            <td data-label="${text(t('Продукт'))}">${url ? `<a href="${text(url)}" target="_blank" rel="noopener nofollow">${text(i.name)}</a>` : text(i.name)}
              ${i.match === 'similar' ? `<small class="rp-tag">${text(t('подобен'))}</small>` : ''}
              ${google ? `<a class="rp-google" href="${text(google)}" target="_blank" rel="noopener nofollow">${text(t('Сравни в Google'))}</a>` : ''}</td>
            <td data-label="${text(t('Вид'))}">${text(t(i.category_name))}</td>
            <td data-label="${text(t('Магазин'))}">${text(i.shop)}</td>
            <td data-label="${text(t('Бр.'))}" class="rp-num">${i.qty}</td>
            <td data-label="${text(t('Цена'))}" class="rp-num">${i.currency === 'EUR' ? euro(i.price) : `${num(i.price, 2)} ${text(i.currency)}`}</td>
            <td data-label="${text(t('Проверена'))}" class="rp-date">${text(shortDay(i.checked_on))}</td></tr>`;
        }).join('')}</tbody>
      </table></section>`;
  }).join('');
  $('#rp-loading').hidden = true;
  $('#rp-doc').hidden = false;
  $('#rp-cta').hidden = false;
}

async function main(){
  try{
    const reply = await fetch('/api/reports/' + encodeURIComponent(token));
    const data = await reply.json().catch(() => null);
    if(!reply.ok) throw new Error(data?.error || t('Докладът не е намерен — може да е изтрит от собственика.'));
    render(data);
  }catch(error){
    $('#rp-loading').hidden = true;
    $('#rp-error').hidden = false;
    $('#rp-error').textContent = error.message;
  }
}

$('#rp-print').addEventListener('click', () => print());
$('#rp-copy').addEventListener('click', async () => {
  try{
    await navigator.clipboard.writeText(location.href);
    $('#rp-copy').textContent = t('Линкът е копиран');
  }catch{
    prompt(t('Копирайте линка:'), location.href);
  }
  $('#rp-live').textContent = t('Линкът е копиран');
});
document.documentElement.lang = lang;
main();

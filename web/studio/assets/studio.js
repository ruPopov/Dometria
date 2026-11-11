/* Dometria Studio — рамката: разделите вляво, адресите (#/…) и кой е влязъл.
   #/catalog — каталогът · #/item/<id> — един предмет · #/import — нов продукт по адрес ·
   #/records — записите от вноса · #/p/<id> — един запис. */
import { $, $$, esc, api, toast, modal, hue, initials } from './ui.js';
import { renderCatalog, openItem, loadCatalog, isDirty as catalogDirty, clearDirty as clearCatalog } from './catalog.js';
import { renderImport, renderRecords, openProduct, stopPoll, loadOverview, isDirty as importDirty, clearDirty as clearImport } from './import.js';

let here = location.hash;

function nav(name) {
  $$('#nav a').forEach((a) => a.classList.toggle('on', a.dataset.nav === name));
}

async function route() {
  // незапазени промени: питаме, преди да се смени страницата
  if (location.hash !== here && (catalogDirty() || importDirty())) {
    const target = location.hash;
    history.replaceState(null, '', here || '#/catalog');
    const leave = await modal({ title: 'Има незапазени промени', ok: 'Излез без запис', cancel: 'Остани', danger: true,
      html: '<p>Промените на тази страница не са запазени и ще се изгубят.</p>' });
    if (!leave) return;
    clearCatalog(); clearImport();
    history.replaceState(null, '', target);
  }
  here = location.hash;
  stopPoll();
  scrollTo(0, 0);
  const [path, query = ''] = location.hash.replace(/^#\/?/, '').split('?');
  const [section, id] = path.split('/');
  if (section === 'item' && id) { nav('catalog'); return openItem(id); }
  if (section === 'p' && id) { nav('records'); return openProduct(id); }
  if (section === 'import' || section === 'new') { nav('import'); return renderImport(); }
  if (section === 'records') { nav('records'); return renderRecords(); }
  const show = new URLSearchParams(query).get('show') || '';
  nav(show === 'hidden' ? 'hidden' : show === 'attention' ? 'attention' : 'catalog');
  return renderCatalog(show);
}
addEventListener('hashchange', route);
addEventListener('beforeunload', (e) => { if (catalogDirty() || importDirty()) e.preventDefault(); });
$('#logout').addEventListener('click', async () => { await api('/api/logout', {}).catch(() => {}); location.replace('/login'); });

(async () => {
  try {
    const me = await api('/api/me');
    const [local, domain] = me.email.split('@');
    $('#me-email').innerHTML = `${esc(local)}<span>@${esc(domain || '')}</span>`;
    $('#me-email').title = me.email;
    $('#me-ava').textContent = initials(me.email);
    $('#me-ava').style.setProperty('--h', hue(me.email));
  } catch (er) { toast(er.message, 'bad'); return; }
  loadOverview().catch(() => {});
  route();
})();

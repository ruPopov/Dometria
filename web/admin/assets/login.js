/* Входът в админ панела: имейл и парола → /api/login, после към панела. */
const $ = (s) => document.querySelector(s);
const form = $('#form'), go = $('#go'), err = $('#err'), card = $('#card');

$('#eye').addEventListener('click', () => {
  const p = $('#password');
  p.type = p.type === 'password' ? 'text' : 'password';
  $('#eye').setAttribute('aria-label', p.type === 'password' ? 'Покажи паролата' : 'Скрий паролата');
  p.focus();
});

function fail(message) {
  err.textContent = message;
  card.classList.remove('shake');
  void card.offsetWidth;                       // рестарт на анимацията
  card.classList.add('shake');
}

form.addEventListener('submit', async (e) => {
  e.preventDefault();
  const email = $('#email').value.trim(), password = $('#password').value;
  if (!email || !password) return fail('Попълни имейла и паролата.');
  err.textContent = '';
  go.classList.add('busy');
  try {
    const res = await fetch('/api/login', { method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ email, password }), credentials: 'same-origin' });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.error || `Грешка ${res.status}`);
    card.classList.add('leaving');
    setTimeout(() => location.replace('/'), 450);
  } catch (e2) {
    go.classList.remove('busy');
    $('#password').select();
    fail(e2.message);
  }
});

$('#email').focus();

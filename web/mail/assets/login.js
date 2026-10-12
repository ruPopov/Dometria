/* Входът в пощата — същият профил като в админ панела (core/admin.py). */
const $ = id => document.getElementById(id);
const form = $('form'), card = $('card'), go = $('go'), err = $('err');

$('eye').addEventListener('click', () => {
  const field = $('password');
  field.type = field.type === 'password' ? 'text' : 'password';
  $('eye').setAttribute('aria-label', field.type === 'password' ? 'Покажи паролата' : 'Скрий паролата');
  field.focus();
});

form.addEventListener('submit', async event => {
  event.preventDefault();
  err.textContent = '';
  const email = $('email').value.trim(), password = $('password').value;
  if(!email || !password){
    err.textContent = 'Въведете имейл и парола.';
    (email ? $('password') : $('email')).focus();
    return;
  }
  go.classList.add('busy');
  go.disabled = true;
  try{
    const reply = await fetch('/api/login', {method: 'POST', headers: {'Content-Type': 'application/json'},
                                             body: JSON.stringify({email, password})});
    const data = await reply.json().catch(() => ({}));
    if(!reply.ok) throw new Error(data.error || 'Входът не стана — опитайте пак.');
    card.classList.add('done');
    setTimeout(() => location.replace('/'), 420);
  }catch(error){
    err.textContent = error.message;
    card.classList.remove('shake');
    void card.offsetWidth;                         // за да тръгне разклащането пак
    card.classList.add('shake');
    $('password').select();
    go.classList.remove('busy');
    go.disabled = false;
  }
});
$('email').focus();

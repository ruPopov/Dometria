# Stripe — какво остава

Плащането на плановете (Про и Макс, месечно и годишно) минава през Stripe Checkout с
вградената форма (`ui_mode: form`). Кодът е готов; остават ключовете и цените в Stripe.

## Values to Replace

The following values are placeholders and must be updated before going live.

**Files containing placeholders:**
- [data/pricing.json](data/pricing.json)
- [.env](.env) — не е в репото; записва се с `./deploy/stripe-keys.sh`

| Field | Current Value | What to Set |
|-------|--------------|-------------|
| `plans[pro].stripe.month` | `price_...` | ID на месечната цена 9,99 € на продукта „ArchiStudio Про“ (Stripe → Product catalog → цена → `price_…`). |
| `plans[pro].stripe.year` | `price_...` | ID на годишната цена 95,90 € на „ArchiStudio Про“. |
| `plans[max].stripe.month` | `price_...` | ID на месечната цена 19,99 € на продукта „ArchiStudio Макс“. |
| `plans[max].stripe.year` | `price_...` | ID на годишната цена 191,90 € на „ArchiStudio Макс“. |
| `STRIPE_PUBLISHABLE_KEY` | — | `pk_test_…` (после `pk_live_…`) от https://dashboard.stripe.com/test/apikeys |
| `STRIPE_SECRET_KEY` | — | `sk_test_…` (после `sk_live_…`) от същото място |
| `STRIPE_WEBHOOK_SECRET` | — | `whsec_…` от https://dashboard.stripe.com/workbench/webhooks |

`mode` е `subscription` (плановете са абонаменти) — не е заместител. Докато цената на план е
`price_...`, бутонът за плащане на този план казва, че плащането още не е включено.

## Configured Parameters

These parameters were configured in Checkout Studio and are already set correctly.

**Files containing these parameters:**
- [core/billing.py](core/billing.py) — `CHECKOUT_STUDIO` и `checkout_session()`
- [web/assets/checkout.js](web/assets/checkout.js) — `APPEARANCE` и `mountStripe()`
- [web/checkout.html](web/checkout.html) — Stripe.js и `#checkout-form`

| Parameter | Value |
|-----------|-------|
| ui_mode | form |
| billing_address_collection | auto |
| phone_number_collection | `{enabled: false}` |
| automatic_tax | `{enabled: false}` |
| payment_method_collection | always (само при `mode=subscription` — а тук е винаги) |
| submit_type | pay |
| tax_id_collection | `{enabled: true, required: "if_supported"}` |
| saved_payment_method_options | `{payment_method_save: "enabled"}` |
| integration_identifier | custom_embedded_web_0001 |
| Stripe-Version | `2026-03-25.dahlia; custom_checkout_payment_form_preview=v1` |
| Stripe.js | `https://js.stripe.com/dahlia/stripe.js`, бета `custom_checkout_payment_form_1` |

Сървърът е на Python без SDK на Stripe — заявките са направо към REST API-то с горната версия,
затова правилото за `ui_mode` според версията на SDK (`form` / `custom`) не важи: ползва се `form`.
Ако Stripe откаже някой от параметрите в режим абонамент (`submit_type` или
`saved_payment_method_options.payment_method_save` са създадени предимно за еднократни плащания),
съобщението му излиза на страницата за плащане — тогава махнете параметъра от `CHECKOUT_STUDIO`.

## Setup

1. **Продуктите и цените.** В Stripe (първо в тестов режим) създайте продукт „ArchiStudio Про“ с две
   повтарящи се цени — 9,99 €/месец и 95,90 €/година — и „ArchiStudio Макс“ с 19,99 €/месец и
   191,90 €/година. Сложете четирите `price_…` в [data/pricing.json](data/pricing.json).
2. **Известията.** Stripe → Workbench → Webhooks → нов endpoint
   `https://archistudio.rpcrest.eu/api/billing/webhook` със събития `checkout.session.completed`,
   `customer.subscription.updated`, `customer.subscription.deleted`.
3. **Ключовете.** На сървъра: `./deploy/stripe-keys.sh` — пита за трите ключа (без да ги показва),
   записва ги в `.env` и рестартира сайта. `curl https://archistudio.rpcrest.eu/api/billing/status`
   трябва да върне `"configured": true`.
4. **Порталът за клиенти.** Stripe → Settings → Billing → Customer portal — включете го (оттам
   клиентът спира абонамента; бутонът „Абонамент и плащания“ води там).
5. **Промо кодове с отстъпка** (не 100 %): създайте ги и в Stripe като promotion code със същия код.
   Кодовете от 100 % работят само на сайта (`var/promo.json`) и не стигат до Stripe.

Нищо не се инсталира — само стандартната библиотека на Python.

## Как работи

```
„Избери Про“ → /checkout?plan=pro&cycle=… (промо код) → формата на Stripe се зарежда
  → POST /api/billing/checkout → core.billing.checkout_session() → Stripe POST /v1/checkout/sessions
  ← {client_secret, publishable_key}
  → Stripe.js: initCheckoutFormSdk → createForm({layout: "expanded"}) в #checkout-form
  → „Плати“ → actions.confirm() → Stripe връща към /upload?paid=pro&session_id=…
Stripe → POST /api/billing/webhook (Stripe-Signature) → core.billing.handle_webhook()
  checkout.session.completed / customer.subscription.updated → профилът минава на плана
  customer.subscription.deleted / canceled / unpaid → обратно на „Безплатен“
Таблото (?paid=pro) проверява /api/auth/me, докато планът се включи.
```

Нови файлове: `deploy/stripe-keys.sh`, този файл. Сменени: `core/billing.py` (Creem → Stripe),
`server.py`, `web/checkout.html`, `web/assets/checkout.js`, `web/assets/pricing.js`, `data/pricing.json`, `web/privacy.html`,
`tests/test_billing.py`. Таблиците `billing` и `billing_events` в `var/accounts.sqlite` са същите —
там се пазят `customer_id` и `subscription_id` от Stripe.

## Тестване

- Тестов режим — с ключовете `pk_test_…` / `sk_test_…`.
- Карти: `4242 4242 4242 4242` (минава), `4000 0025 0000 3155` (иска 3D Secure),
  `4000 0000 0000 9995` (отказана — недостатъчно средства); всяка бъдеща дата и всеки CVC.
  Още: https://docs.stripe.com/testing
- Известия локално: `stripe listen --forward-to localhost:8090/api/billing/webhook` (Stripe CLI).
- `.venv/bin/python -m pytest tests/test_billing.py` — сесията с параметрите от Checkout Studio,
  подписът на известията, включване и спиране на плана.

## Следващи стъпки

- Преди истински плащания: ключовете `pk_live_` / `sk_live_`, цените и известията — и в истинския режим.
- Фактури и ДДС: Stripe не е Merchant of Record (за разлика от Creem) — ДДС и фактурите са ваши;
  `automatic_tax` е изключен в Checkout Studio.
- Смяна на цена: нова цена в Stripe → новото `price_…` в data/pricing.json (старите абонаменти
  остават на старата цена).

## Resources

- https://support.stripe.com
- https://docs.stripe.com/mcp

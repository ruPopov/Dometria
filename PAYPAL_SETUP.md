# PayPal — какво остава

Плановете (Про и Макс, месечно и годишно) се плащат като абонаменти в PayPal — с PayPal
профил или с карта, през бутоните на PayPal на страницата за плащане (`/checkout`). Кодът е
готов; остават ключовете. Плановете в PayPal ги създава скриптът.

## Стъпки

1. **Бизнес профил в PayPal** (https://www.paypal.com/bg/business) — верификацията е тяхна:
   лична карта и банкова сметка за теглене (IBAN-ът от Revolut става).
2. **Приложение за разработчици:** https://developer.paypal.com → Apps & Credentials →
   първо **Sandbox** → Create App. Оттам са **Client ID** и **Secret**.
3. **Известия:** в същото приложение → Webhooks → Add webhook:
   - адрес `https://archistudio.rpcrest.eu/api/billing/webhook`
   - събития: `BILLING.SUBSCRIPTION.ACTIVATED`, `BILLING.SUBSCRIPTION.UPDATED`,
     `BILLING.SUBSCRIPTION.RE-ACTIVATED`, `BILLING.SUBSCRIPTION.CANCELLED`,
     `BILLING.SUBSCRIPTION.SUSPENDED`, `BILLING.SUBSCRIPTION.EXPIRED`, `PAYMENT.SALE.COMPLETED`
   - запишете **Webhook ID**.
4. **На сървъра:** `./deploy/paypal-keys.sh` — пита за трите стойности (тайната не се вижда),
   записва ги в `.env`, създава продукта и четирите плана в PayPal
   (`python -m tools.paypal_plans` → ID-тата `P-…` в [data/pricing.json](data/pricing.json)) и
   рестартира сайта. `https://archistudio.rpcrest.eu/api/billing/status` трябва да върне
   `"configured": true`.
5. **Проба:** на `/checkout` — бутоните PayPal / „Дебитна или кредитна карта“ с пробен купувач от
   developer.paypal.com → Testing Tools → Sandbox accounts (или тестова карта оттам).
6. **Истински плащания:** същото с **Live** приложение и `./deploy/paypal-keys.sh --live`
   (плановете се създават наново в live).

## Стойности

| Къде | Какво | Откъде |
|------|-------|--------|
| `.env` → `PAYPAL_CLIENT_ID` | Client ID | Apps & Credentials |
| `.env` → `PAYPAL_CLIENT_SECRET` | Secret | Apps & Credentials |
| `.env` → `PAYPAL_WEBHOOK_ID` | Webhook ID | приложението → Webhooks |
| `.env` → `PAYPAL_MODE` | `sandbox` или `live` | скриптът |
| `data/pricing.json` → `plans[].paypal.month/year` | `P-…` | `python -m tools.paypal_plans` |

Цените: Про 9,99 €/месец и 95,90 €/година, Макс 19,99 €/месец и 191,90 €/година
(`monthly` и `yearly` в data/pricing.json). Смяна на цена → `python -m tools.paypal_plans --force`
(старите абонаменти остават на старата цена).

## Как работи

```
/checkout → бутон PayPal → POST /api/billing/subscribe → core.billing.create_subscription()
   (PayPal: POST /v1/billing/subscriptions, custom_id = номерът на профила)
→ купувачът одобрява в PayPal → POST /api/billing/confirm → core.billing.confirm()
   (PayPal: GET /v1/billing/subscriptions/{id} — същият профил и ACTIVE → планът се включва)
PayPal → POST /api/billing/webhook → проверка с /v1/notifications/verify-webhook-signature
   ACTIVATED / UPDATED / PAYMENT.SALE.COMPLETED → планът; CANCELLED → до края на платения период;
   SUSPENDED / EXPIRED → „Безплатен“
„Абонамент и плащания“ → PayPal → Автоматични плащания (там клиентът спира абонамента).
```

Промо кодовете от 100 % работят без PayPal (`var/promo.json`, `python -m tools.promo`).
Кодове с частична отстъпка при PayPal засега не се прилагат — страницата го казва.

Нищо не се инсталира — само стандартната библиотека на Python; бутоните са JS SDK на PayPal
(`https://www.paypal.com/sdk/js`), зареждат се само на `/checkout` и само с ключове.

## Ресурси

- https://developer.paypal.com/docs/subscriptions/
- https://developer.paypal.com/api/rest/webhooks/

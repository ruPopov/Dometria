# Creem — какво остава

Плановете (Про и Макс, месечно и годишно) се продават като абонаменти през Creem
(creem.io) — той е търговецът по сделката (Merchant of Record): страницата за плащане
(карта, Apple Pay, Google Pay), ДДС-то и фактурите са негови, парите идват по IBAN.
Кодът е готов, продуктите са в Creem и ID-тата им са в
[data/pricing.json](data/pricing.json); остават ключовете.

## Стъпки

1. **Продуктите** (готово): Creem → Products — по един за всеки план и период, в EUR,
   **Subscription**, „Tax included in price“ включено (иначе ДДС-то се добавя отгоре на цената
   от сайта), Tax category „Digital goods or service“.
2. **API ключ:** Creem → Settings → Developers → API keys. В **Test mode** ключът е
   `creem_test_…` и вижда само тестовите продукти; истинският е `creem_…`.
3. **Известия:** Developers → Webhooks → Add endpoint:
   - адрес `https://archistudio.rpcrest.eu/api/billing/webhook`
   - събития: всички (ползват се `checkout.completed` и `subscription.*`)
   - тайната за подписа — `whsec_…`.
4. **На сървъра** (в терминал, защото пита):
   `ssh -t rumen@192.168.100.74 'cd ~/archistudio && ./deploy/creem-keys.sh'` (тестов режим)
   или `… ./deploy/creem-keys.sh --live` (истински плащания). Ключът и тайната не се виждат на
   екрана и отиват в `.env`; после `python -m tools.creem_products --fix` проверява
   продуктите в Creem (цена, период, ДДС; разместените ID-та подрежда) и сайтът се
   рестартира. `https://archistudio.rpcrest.eu/api/billing/status` трябва да върне
   `"configured": true`.
5. **Проба:** в Test mode на `/checkout` → „Към плащането“ → тестова карта на Creem
   (`4242 4242 4242 4242`, бъдеща дата, произволен CVC) → връщане в таблото с включен план.
6. **Истински плащания:** след одобрението на профила в Creem — същите продукти без Test mode
   (ID-тата са други → в data/pricing.json, или `tools.creem_products --fix` ги подрежда,
   ако са в pricing.json), ключ и webhook от истинския режим, `./deploy/creem-keys.sh --live`.

7. **Прегледът на Creem** иска публични общи условия, свързани от сайта (`/terms`, web/terms.html),
   политика за поверителност (`/privacy`), видими цени и имейл за поддръжка (долу на сайта —
   трябва да е същият като в Creem → Settings). След промени: Balance → Payout Account →
   **Request re-review**.

## Стойности

| Къде | Какво | Откъде |
|------|-------|--------|
| `.env` → `CREEM_API_KEY` | `creem_…` / `creem_test_…` | Settings → Developers → API keys |
| `.env` → `CREEM_WEBHOOK_SECRET` | `whsec_…` | Developers → Webhooks |
| `.env` → `CREEM_TEST_MODE` | `1` в тестов режим | скриптът |
| `data/pricing.json` → `plans[].creem.month/year` | `prod_…` | Products → продуктът |

Цените: Про 9,99 €/месец и 94,99 €/година, Макс 19,99 €/месец и 189,99 €/година
(`monthly` и `yearly` в data/pricing.json — трябва да съвпадат с продуктите в Creem).

## Как работи

```
/checkout → „Към плащането“ → POST /api/billing/checkout → core.billing.checkout_url()
   (Creem: POST /v1/checkouts, metadata.user_id = номерът на профила) → страницата на Creem
→ плащане → /upload?paid=pro&checkout_id=ch_… → POST /api/billing/confirm → core.billing.confirm()
   (Creem: GET /v1/checkouts?checkout_id=… — същият профил и completed → планът се включва)
Creem → POST /api/billing/webhook → подпис HMAC-SHA256 (заглавка creem-signature)
   checkout.completed / subscription.active / .paid → планът;
   subscription.canceled / .scheduled_cancel → до края на платения период;
   subscription.expired / .unpaid / .paused → „Безплатен“
„Абонамент и плащания“ → порталът на Creem (там клиентът вижда плащанията и спира абонамента).
```

Промо кодовете от 100 % работят без Creem (`var/promo.json`, `python -m tools.promo`).
Код с частична отстъпка се подава на Creem — същият код трябва да го има и в
Creem → Discounts, иначе Creem отказва плащането с него.

Нищо не се инсталира — само стандартната библиотека на Python.

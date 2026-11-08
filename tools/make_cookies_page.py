"""Страницата „Политика за бисквитките“ (web/cookies.html) — от data/cookies.json.

Таблиците са от инвентара, затова политиката не може да се разминава с
това, което сайтът наистина ползва. Оформлението — като политиката за
поверителност (web/privacy.html). След промяна на инвентара:

    .venv/bin/python tools/make_cookies_page.py

и преводът на новите редове — в i18n/en/cookies.json."""
from __future__ import annotations

import html
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core import consent  # noqa: E402

UPDATED_ISO, UPDATED_BG = "2026-11-08", "8 ноември 2026 г."
SETTINGS = '<a class="mail" href="/cookies#nastroiki-biskvitki" data-cookie-settings>Отвори настройките на бисквитките</a>'


def esc(s: str) -> str:
    return html.escape(s, quote=False)


def table(items: list[dict]) -> str:
    rows = "\n".join(
        f"            <tr><td><code>{esc(i['name'])}</code></td><td>{'Бисквитка' if i['kind'] == 'cookie' else 'Локално хранилище'}</td>"
        f"<td>{esc(i['purpose'])}</td><td>{esc(i['provider'])}</td><td>{esc(i['duration'])}</td></tr>"
        for i in items)
    return f"""        <table class="table">
          <thead><tr><th>Име</th><th>Вид</th><th>За какво</th><th>Доставчик</th><th>Срок</th></tr></thead>
          <tbody>
{rows}
          </tbody>
        </table>"""


def main() -> int:
    data = consent.inventory()
    by = {c["id"]: [i for i in data["items"] if i["category"] == c["id"]] for c in data["categories"]}
    cats = {c["id"]: c for c in data["categories"]}
    TOC = [("kakvo", "Какво са бисквитките"), ("zashto", "Защо ги използваме"), ("vidove", "Видове бисквитки"),
           ("neobhodimi", "Необходими"), ("funkcionalni", "Функционални"), ("analitichni", "Аналитични"),
           ("marketing", "Маркетингови"), ("treti", "Услуги на трети страни"), ("srokove", "Срокове"),
           ("promyana", "Как да промените избора си"), ("ottegliane", "Оттегляне на съгласието"), ("kontakt", "Контакт")]
    toc = "\n".join(f'        <li><a href="#{a}">{t}</a></li>' for a, t in TOC)
    body = f"""<main id="main">
  <div class="wrap hero">
    <h1>Политика за бисквитките</h1>
    <p class="lead">Какво Dometria пази във вашия браузър, защо, колко дълго и как да промените избора си по всяко време.</p>
    <p class="updated">Последна актуализация: <time datetime="{UPDATED_ISO}">{UPDATED_BG}</time></p>
    <p class="actions">{SETTINGS}</p>
  </div>

  <div class="wrap layout">
    <nav class="toc" aria-label="Съдържание">
      <b>Съдържание</b>
      <ol>
{toc}
      </ol>
    </nav>

    <article>
      <section id="kakvo">
        <h2><span>1.</span> Какво са бисквитките</h2>
        <p>Бисквитките са малки текстови файлове, които сайтът записва във вашия браузър и които браузърът изпраща обратно при следващите заявки към същия сайт. Така сайтът разбира например, че сте влезли в профила си.</p>
        <p>Освен бисквитки Dometria използва и <strong>локалното хранилище на браузъра</strong> (localStorage). То също е място във вашето устройство, но не се изпраща към сървъра — четат го само скриптовете на нашите страници. Не използваме сесийно хранилище (sessionStorage), пиксели за проследяване или „отпечатъци“ на устройството.</p>
        <p>Правилата са едни и същи за всички тези технологии: необходимите се използват без разрешение, а за всичко останало първо ви питаме.</p>
      </section>

      <section id="zashto">
        <h2><span>2.</span> Защо Dometria ги използва</h2>
        <p>За да работи приложението: да останете вписани, да помним избрания език и вашата работа в 3D огледа. И — само ако разрешите — за да помним дребни избори в интерфейса, като свитата странична лента или видяната разходка из таблото.</p>
        <p>Не използваме бисквитки за реклама, за анализ на посещенията или за проследяване между сайтове. Не продаваме и не предоставяме данни от тях на никого.</p>
      </section>

      <section id="vidove">
        <h2><span>3.</span> Видове бисквитки</h2>
        <p>Разделяме ги в четири категории. Необходимите са винаги включени. Останалите са изключени, докато не ги разрешите, и можете да ги изключите по всяко време.</p>
        <ul>
          <li><strong>Необходими</strong> — без тях сайтът не работи.</li>
          <li><strong>Функционални</strong> — помнят изборите ви в интерфейса.</li>
          <li><strong>Аналитични</strong> — не се използват.</li>
          <li><strong>Маркетингови</strong> — не се използват.</li>
        </ul>
      </section>

      <section id="neobhodimi">
        <h2><span>4.</span> Необходими</h2>
        <p>{esc(cats['necessary']['description'])}</p>
{table(by['necessary'])}
      </section>

      <section id="funkcionalni">
        <h2><span>5.</span> Функционални</h2>
        <p>{esc(cats['functional']['description'])}</p>
        <p>Изключени са, докато не ги разрешите. Когато ги изключите, записаното от тях се изтрива веднага от браузъра.</p>
{table(by['functional'])}
      </section>

      <section id="analitichni">
        <h2><span>6.</span> Аналитични</h2>
        <p>{esc(cats['analytics']['description'])}</p>
      </section>

      <section id="marketing">
        <h2><span>7.</span> Маркетингови</h2>
        <p>{esc(cats['marketing']['description'])}</p>
      </section>

      <section id="treti">
        <h2><span>8.</span> Услуги на трети страни</h2>
        <p>Страниците на Dometria не зареждат скриптове, шрифтове или вградено съдържание от други сайтове. Браузърът изпълнява само наши скриптове — това е зададено и в заглавката за сигурност на страниците (Content Security Policy).</p>
        <p>Снимките на продуктите са от сайтовете на магазините, но се зареждат <strong>през нашия сървър</strong>: той ги взема веднъж и ги пази при себе си. Затова браузърът ви не се свързва с магазините, докато сами не отворите линк към тях.</p>
        <p>Външни услуги се отварят само когато вие ги изберете — и тогава важат техните правила:</p>
        <ul>
          <li>вход с Google — само ако натиснете „Вход с Google“ (условията на Google за поверителност);</li>
          <li>плащане — на страницата на Creem, доставчика ни за плащания;</li>
          <li>линковете към магазините, Discord, YouTube, TikTok и Instagram — водят към техните сайтове.</li>
        </ul>
        <p>Отделно от бисквитките сървърът записва стандартни технически данни за всяка заявка (IP адрес, време, адрес, браузър) — за сигурност и отстраняване на грешки. Те са описани в <a href="/privacy#biskvitki">политиката за поверителност</a>.</p>
      </section>

      <section id="srokove">
        <h2><span>9.</span> Срокове</h2>
        <p>Срокът на всяка бисквитка и всеки запис е в таблиците по-горе. Записите в локалното хранилище нямат собствен срок — остават, докато не ги изтриете, не оттеглите съгласието или не изчистите данните на браузъра.</p>
        <p>Изборът ви за бисквитките важи <strong>6 месеца</strong>. След това ви питаме отново, за да го потвърдите или промените. Законът не определя точен срок; избрахме 6 месеца, защото е достатъчно кратко, за да не разчитаме на стар избор, и следва препоръките на европейските надзорни органи. Ако променим целите, за които използваме бисквитки, ще ви попитаме отново веднага.</p>
      </section>

      <section id="promyana">
        <h2><span>10.</span> Как да промените избора си</h2>
        <p>По всяко време — чрез „Настройки на бисквитките“ в долната част на всяка страница, в менюто на профила в таблото или от бутона тук. Новият избор важи веднага, без да презареждате страницата и без да излизате от профила.</p>
        <p>{SETTINGS}</p>
        <p>Можете да изтриете бисквитките и локалното хранилище и от настройките на браузъра си. Ако изтриете бисквитката <code>as_session</code>, ще трябва да влезете отново; ако изтриете <code>dm_consent</code>, ще ви попитаме отново.</p>
        <p>За да можем да докажем какво сте избрали, пазим запис за всеки избор: случаен номер, датата и часа, версията на тази политика и избраните категории. Записът не съдържа име, имейл, IP адрес или друг идентификатор и се пази до 3 години.</p>
      </section>

      <section id="ottegliane">
        <h2><span>11.</span> Оттегляне на съгласието</h2>
        <p>Оттеглянето е толкова лесно, колкото даването: отворете настройките и изключете категорията или изберете „Отказ от незадължителните“. Записаното от нея се изтрива от браузъра веднага и спира да се използва.</p>
        <p>Оттеглянето на съгласието за бисквитките не изтрива профила ви и данните в него. За тях вижте правата си в <a href="/privacy#prava">политиката за поверителност</a>.</p>
      </section>

      <section id="kontakt">
        <h2><span>12.</span> Контакт</h2>
        <p>Въпроси за бисквитките и поверителността изпращайте на:</p>
        <p><a href="mailto:support@dometria.app">support@dometria.app</a></p>
      </section>
    </article>
  </div>
</main>"""
    src = (ROOT / "web" / "privacy.html").read_text(encoding="utf-8")
    page = re.sub(r"<main>.*?</main>", lambda _: body, src, count=1, flags=re.S)
    page = re.sub(r"<title>.*?</title>", "<title>Политика за бисквитките — Dometria</title>", page, count=1)
    page = re.sub(r'<meta name="description" content="[^"]*">',
                  '<meta name="description" content="Кои бисквитки и записи в браузъра използва Dometria, за какво и колко дълго — и как да промените избора си по всяко време.">',
                  page, count=1)
    page = page.replace("</style>\n</head>",
                        "  .actions{margin-top:22px}\n  .table td:first-child code{white-space:normal;word-break:break-word}\n</style>\n</head>", 1)
    assert body in page and "Политика за бисквитките — Dometria" in page
    (ROOT / "web" / "cookies.html").write_text(page, encoding="utf-8")
    print("web/cookies.html")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

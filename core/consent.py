"""Съгласието за бисквитките (08.11.2026).

Какво има: data/cookies.json — инвентарът на бисквитките и ключовете в
localStorage по категории (необходими, функционални, аналитични, маркетингови).
Dometria няма аналитика и реклама — тези категории са „не се използват“ и не
могат да се разрешат, докато в инвентара няма нещо в тях.

Изборът на човека е бисквитката dm_consent: `1.<данни>.<подпис>`. Данните са
JSON (без лични данни): случаен номер на записа, версията на политиката, кога
и какво е разрешено. Подписът е HMAC-SHA256 с ключа в var/consent.key — който
промени бисквитката в браузъра, за да „разреши“ нещо, губи подписа и сървърът
я трие при следващата страница (тогава банерът пита отново).

Всеки избор се записва и в базата (consent_log): номерът, времето, версиите
и избраното — за доказателство, че съгласието е дадено. Без IP и без профил.

Срок: изборът важи REVIEW_DAYS (6 месеца) — тогава питаме отново. GDPR не
определя срок; 6 месеца е препоръката на френския надзорен орган (CNIL) за
повторно питане и е по-краткото от разумните. Смени ли се смисълът на
политиката (нова цел, нова категория в употреба), се вдига POLICY_VERSION —
старите избори спират да важат и банерът пита наново. Същата версия е и в
web/assets/consent-store.js (тест следи да са равни)."""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
INVENTORY_PATH = ROOT / "data" / "cookies.json"
KEY_PATH = ROOT / "var" / "consent.key"

POLICY_VERSION = "2026-11-08"
REVIEW_DAYS = 182
COOKIE = "dm_consent"
CATEGORIES = ("necessary", "functional", "analytics", "marketing")
OPTIONAL = CATEGORIES[1:]
ACTIONS = {"all", "none", "custom"}
KEEP_RECORDS_DAYS = 3 * 365          # колко се пазят записите в базата (за доказателство)


class ConsentError(ValueError):
    pass


# ------------------------------------------------------------------ инвентарът

def inventory() -> dict:
    return json.loads(INVENTORY_PATH.read_text(encoding="utf-8"))


def inventory_version() -> str:
    """Отпечатъкът на инвентара — записва се до всеки избор: какво точно е видял човекът."""
    return hashlib.sha256(INVENTORY_PATH.read_bytes()).hexdigest()[:12]


def offered() -> list[str]:
    """Незадължителните категории, които имат какво да разрешат — само те имат превключвател."""
    data = inventory()
    used = {i["category"] for i in data["items"]}
    return [c["id"] for c in data["categories"]
            if c["id"] in OPTIONAL and c["id"] in used and not c.get("unused")]


def public() -> dict:
    """За панела с настройките: категориите, редовете и кое може да се избира."""
    data = inventory()
    return {"policy": POLICY_VERSION, "inventory": inventory_version(), "review_days": REVIEW_DAYS,
            "offered": offered(),
            "categories": data["categories"],
            "items": [{k: v for k, v in i.items() if k != "match"} for i in data["items"]]}


# ------------------------------------------------------------------ подписът

def _key() -> bytes:
    """Ключът за подписа — създава се веднъж, пази се извън репото (var/)."""
    if not KEY_PATH.exists():
        KEY_PATH.parent.mkdir(parents=True, exist_ok=True)
        временен = KEY_PATH.with_suffix(".tmp")
        временен.write_bytes(secrets.token_bytes(32))
        временен.chmod(0o600)
        временен.replace(KEY_PATH)
    return KEY_PATH.read_bytes()


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def _sign(body: str) -> str:
    return _b64(hmac.new(_key(), body.encode(), hashlib.sha256).digest())


def encode(state: dict) -> str:
    body = _b64(json.dumps(state, separators=(",", ":"), sort_keys=True).encode())
    return f"1.{body}.{_sign(body)}"


def decode(value: str | None) -> dict | None:
    """Подписаното съдържание или None (няма, развалено, подменено)."""
    if not value:
        return None
    if not value.isascii():                       # подписът е само ASCII — иначе е подменена
        return None
    части = value.split(".")
    if len(части) != 3 or части[0] != "1":
        return None
    if not hmac.compare_digest(_sign(части[1]), части[2]):
        return None
    try:
        state = json.loads(_unb64(части[1]))
    except (ValueError, json.JSONDecodeError):
        return None
    return state if isinstance(state, dict) else None


def from_cookie_header(header: str | None) -> str | None:
    for част in (header or "").split(";"):
        име, _, стойност = част.strip().partition("=")
        if име == COOKIE:
            return стойност
    return None


def tampered(header: str | None) -> bool:
    """Има бисквитка за съгласието, но подписът ѝ не е наш — трябва да се изтрие."""
    value = from_cookie_header(header)
    return value is not None and decode(value) is None


def current(header: str | None, now: float | None = None) -> dict | None:
    """Валидният избор: подписан, по сегашната политика и в срока."""
    state = decode(from_cookie_header(header))
    now = time.time() if now is None else now
    if not state or state.get("p") != POLICY_VERSION or now - float(state.get("t", 0)) > REVIEW_DAYS * 86400:
        return None
    return state


# ------------------------------------------------------------------ изборът

def normalise(choice: dict) -> dict:
    """Проверява заявката: само известни категории, само булеви стойности,
    нищо от „не се използва“, и действието да отговаря на избора."""
    if not isinstance(choice, dict):
        raise ConsentError("изборът трябва да е обект")
    може = set(offered())
    избор = {}
    for категория in OPTIONAL:
        стойност = choice.get(категория, False)
        if not isinstance(стойност, bool):
            raise ConsentError(f"„{категория}“ трябва да е да или не")
        if стойност and категория not in може:
            raise ConsentError(f"категорията „{категория}“ не се използва и не може да се разреши")
        избор[категория] = стойност
    действие = choice.get("action", "custom")
    if действие not in ACTIONS:
        raise ConsentError("непознато действие")
    if действие == "all" and not all(избор[к] for к in може):
        raise ConsentError("„Приемане на всички“ разрешава всичко, което се използва")
    if действие == "none" and any(избор.values()):
        raise ConsentError("„Отказ“ не разрешава нищо незадължително")
    return {**избор, "action": действие}


def record(choice: dict, db_path: Path | None = None, now: float | None = None) -> tuple[str, dict]:
    """Записва избора (без лични данни) и връща стойността на бисквитката и състоянието."""
    from core import auth

    избор = normalise(choice)
    now = time.time() if now is None else now
    номер = secrets.token_hex(8)
    state = {"i": номер, "p": POLICY_VERSION, "k": inventory_version(), "t": int(now),
             "f": int(избор["functional"]), "a": int(избор["analytics"]), "m": int(избор["marketing"]),
             "x": избор["action"]}
    con = auth._db(db_path)
    try:
        con.execute("""CREATE TABLE IF NOT EXISTS consent_log (
            id TEXT PRIMARY KEY, created REAL NOT NULL, policy TEXT NOT NULL, inventory TEXT NOT NULL,
            action TEXT NOT NULL, functional INTEGER NOT NULL, analytics INTEGER NOT NULL, marketing INTEGER NOT NULL)""")
        con.execute("INSERT INTO consent_log VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    (номер, now, POLICY_VERSION, state["k"], избор["action"],
                     state["f"], state["a"], state["m"]))
        con.execute("DELETE FROM consent_log WHERE created < ?", (now - KEEP_RECORDS_DAYS * 86400,))
        con.commit()
    finally:
        con.close()
    return encode(state), state


def cookie(value: str, secure: bool, domain: str | None = None) -> str:
    """Не е HttpOnly: скриптът в страницата трябва да прочете избора, за да го спази."""
    return (f"{COOKIE}={value}; Path=/; Max-Age={REVIEW_DAYS * 86400}; SameSite=Lax"
            + ("; Secure" if secure else "") + (f"; Domain={domain}" if domain else ""))


def clear(secure: bool, domain: str | None = None) -> str:
    return (f"{COOKIE}=; Path=/; Max-Age=0; SameSite=Lax"
            + ("; Secure" if secure else "") + (f"; Domain={domain}" if domain else ""))

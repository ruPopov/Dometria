"""Стилът на мебел по снимката — Gemini подрежда трите стила на Dometria.

    .venv/bin/python -m tools.style_rank [--apply]

За одобрените от пакетния внос (var/batch-trellis.json): Gemini гледа основната
снимка и името и казва реда modern / nordic / classic (най-подходящият първи).
После стиловете се изравняват по 1/3: първи се нареждат предметите с най-ясен
първи избор, всеки отива в първия си стил, а ако той е пълен — във втория.
Отговорите се кешират (providers.base.Cache) — повторното пускане е безплатно.
"""
from __future__ import annotations

import collections
import json
import math
import sys
import time
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

ROOT = Path(__file__).resolve().parent.parent
STATE = ROOT / "var" / "batch-trellis.json"
СТИЛОВЕ = ("modern", "nordic", "classic")

PROMPT = """Ти си интериорен дизайнер. Каталогът на Dometria има точно три стила:
- modern — модерен: чисти линии, черен метал, хром, стъкло, сиво, антрацит, гланц, геометрични форми;
- nordic — скандинавски: светло дърво (дъб, бук), бяло, бежово, лен, ракита и бамбук, меки и прости форми;
- classic — класически: тъмно дърво (орех), кадифе, наситени цветове (зелено, синьо, бордо), месинг и злато,
  капитониране, извити крака, по-богата украса.
По снимката и името на мебелта подреди трите стила от най-подходящия към най-неподходящия и кажи колко
уверен си за първия (0–1). Отговори само по схемата."""


class Ред(BaseModel):
    order: list[Literal["modern", "nordic", "classic"]] = Field(min_length=3, max_length=3)
    confidence: float = Field(ge=0, le=1)
    reason: str = Field(description="едно кратко изречение на български")


def подреди(име: str, снимка: Path | None) -> dict:
    from core.ingest.product_type import _providers
    from providers.base import Cache

    img = снимка.read_bytes() if снимка and снимка.exists() else b""
    cache = Cache()
    key = cache.key("style-rank-v1", име, img)
    if (hit := cache.get(key)) is not None:
        return hit
    последна = None
    for model, доставчик in _providers():
        for опит in range(3):
            try:
                raw = доставчик.ask([PROMPT, f"Име: {име}"] + ([img] if img else []), Ред, temperature=0.0)
                отговор = Ред.model_validate_json(raw).model_dump() | {"model": model}
                if sorted(отговор["order"]) != sorted(СТИЛОВЕ):
                    raise ValueError(f"повторен стил: {отговор['order']}")
                cache.put(key, отговор)
                return отговор
            except Exception as error:
                последна = error
                if not getattr(error, "temporary", False):
                    break
                time.sleep(4 * (опит + 1))
    raise последна or RuntimeError("Gemini не отговори")


def снимка_на(record_id: str) -> Path | None:
    from core.ingest.record import ProductRecord

    try:
        rec = ProductRecord.load(record_id)
    except (FileNotFoundError, KeyError):
        return None
    for i in rec.images:                                      # изрязаната/на равен фон — после основната
        for ключ in ("processed", "path"):
            if i.get(ключ) and Path(i[ключ]).exists() and (i.get("type") == "product" or i.get("source") == "cut"):
                return Path(i[ключ])
    първа = next((i for i in rec.images if i.get("path") and Path(i["path"]).exists()), None)
    return Path(първа["path"]) if първа else None


def изравни(редове: dict[str, dict]) -> dict[str, str]:
    """{item: стил} — всеки в първия си стил, а при пълен — във втория. Ако и двата са пълни,
    остава в първия: изравняването е колкото позволява самата стока."""
    таван = math.ceil(len(редове) / 3)
    брой = collections.Counter({s: 0 for s in СТИЛОВЕ})
    out = {}
    for item, р in sorted(редове.items(), key=lambda kv: -kv[1]["confidence"]):
        # първият стил, ако има място; иначе вторият; третият — никога (мебелта не е за него)
        s = next((x for x in р["order"][:2] if брой[x] < таван), р["order"][0])
        out[item] = s
        брой[s] += 1
    return out


def main() -> None:
    from core.catalogue import patch_item

    d = json.loads(STATE.read_text(encoding="utf-8"))
    каталог = {i["id"]: i for i in json.loads((ROOT / "data" / "catalogue.json").read_text(encoding="utf-8"))["items"]}
    одобрени = [v for v in d["items"].values() if v.get("status") == "approved" and v.get("item") in каталог]
    редове, грешки = {}, []
    for n, v in enumerate(одобрени, 1):
        try:
            редове[v["item"]] = подреди(каталог[v["item"]]["name"], снимка_на(v["record"]))
        except Exception as error:
            грешки.append((v["item"], str(error)[:120]))
        if n % 20 == 0:
            print(f"  {n}/{len(одобрени)}", flush=True)
    избор = изравни(редове)
    първи = collections.Counter(р["order"][0] for р in редове.values())
    извън_първия = sum(1 for i, s in избор.items() if редове[i]["order"][0] != s)
    трети = sum(1 for i, s in избор.items() if редове[i]["order"][2] == s)
    print(f"Gemini: {len(редове)} подредени, {len(грешки)} грешки; първи избор {dict(първи)}")
    print(f"след изравняването: {dict(collections.Counter(избор.values()))}; не в първия си стил {извън_първия}, в третия {трети}")
    for i, s in list(избор.items())[:8]:
        print(f"  {каталог[i]['name'][:46]} → {s} ({', '.join(редове[i]['order'])}; {редове[i]['reason'][:70]})")
    for i, e in грешки[:5]:
        print("  ГРЕШКА", i, e)
    if "--apply" in sys.argv:
        for i, s in избор.items():
            if каталог[i]["styles"] != [s]:
                patch_item(i, {"styles": [s]})
        for v in d["items"].values():
            if v.get("item") in избор:
                v["style"] = избор[v["item"]]
        d["styles"] = dict(collections.Counter(избор.values()))
        STATE.write_text(json.dumps(d, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        print("приложено")


if __name__ == "__main__":
    main()

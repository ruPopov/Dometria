"""Магазини и търсене по тях.

Когато за даден предмет още няма избран продукт, приложението не мълчи и
не праща към обща търсачка, а предлага **търсене в конкретни магазини**,
подбрани според вида на предмета: мебелите се търсят в мебелни магазини,
уредите — в магазин за техника, санитарията — в строителен.

Адресите са проверени: всеки от шаблоните връща работеща страница с
резултати. Кирилицата се кодира, иначе сървърите отговарят с 400.
"""

from __future__ import annotations

import json
import re
import urllib.parse
from pathlib import Path

from pydantic import BaseModel, Field, field_validator

SHOPS_PATH = Path(__file__).parent.parent / "data" / "shops.json"

# Home Max слага в заглавието артикулния номер и рекламна опашка:
# „Моноблок VERSO 07240317 на топ цена — Home Max".
ОПАШКА = re.compile(r"\s+\d{6,}\s+на топ цена.*$|\s+на топ цена.*$|\s+[—-]\s+Home Max.*$")


def чисто_име(заглавие: str) -> str:
    """Името на продукта без номера и рекламата на магазина."""
    return ОПАШКА.sub("", (заглавие or "").split("|")[0].strip()).strip()


class Shop(BaseModel):
    id: str
    name: str
    search: str = Field(description="Шаблон с {q} на мястото на думата за търсене")
    covers: list[str] = Field(default_factory=list)

    @field_validator("search")
    @classmethod
    def _has_placeholder(cls, pattern: str) -> str:
        if "{q}" not in pattern:
            raise ValueError(f"шаблонът трябва да съдържа {{q}}: {pattern!r}")
        if not pattern.startswith("https://"):
            raise ValueError(f"адресът трябва да е https: {pattern!r}")
        return pattern

    def url_for(self, query: str) -> str:
        return self.search.replace("{q}", urllib.parse.quote(query))


class Term(BaseModel):
    q: str = Field(description="Какво да се напише в търсачката на магазина")
    group: str = Field(description="Вид стока: furniture, appliance, sanitary, floor…")


class Shops(BaseModel):
    shops: list[Shop]
    terms: dict[str, Term]

    def for_category(self, category: str, limit: int = 3) -> list[dict]:
        """Къде да се търси предмет от дадена категория."""
        term = self.terms.get(category)
        if term is None:
            return []
        matching = [s for s in self.shops if term.group in s.covers]
        return [{"shop": s.name, "url": s.url_for(term.q), "query": term.q}
                for s in matching[:limit]]

    @property
    def groups(self) -> set[str]:
        return {term.group for term in self.terms.values()}


def load(path: Path = SHOPS_PATH) -> Shops:
    return Shops.model_validate(json.loads(path.read_text(encoding="utf-8")))

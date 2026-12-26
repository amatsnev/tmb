#!/usr/bin/env python3
"""Секция «## Связанное» из frontmatter — `tmb gen` (и `tmb related` руками).

Блок в теле карточки помечен `<!-- tmb:auto:связанное -->…<!-- /tmb:auto:связанное -->`
и пересобирается при каждом запуске. Что попадает:

- здание/храм/сооружение: улицы (поле `улицы`), автор проекта / архитектор, жильцы (обратно из `жил_в` персон);
- здание: ансамбль (поле `ансамбль`, ссылка на карточку ансамбля) и состав ансамбля
  (обратно: дома, у которых в `ансамбль` указан этот);
- улица: здания на ней (обратная выборка по полю `улицы`);
- некрополь: кто похоронен (обратно из `похоронен_на` персон);
- персона: должность → сводная таблица, погребение, место жительства и могила (`жил_в`, `похоронен_на`), место работы (`работал_в`);
- сводные таблицы и хронология: ссылки на держателей.
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import tmb_store as st  # noqa: E402

BLOCK_RE = re.compile(r"\n?<!-- tmb:auto:связанное -->\n.*?<!-- /tmb:auto:связанное -->\n?", re.S)
NAME_RE = re.compile(r"\[\[([^\]|#]+)")

ROLE_TABLES = {
    "епископ Тамбовский": "Епископы Тамбовской епархии",
    "генерал-губернатор": "Правители Тамбовской губернии",
    "правитель наместничества": "Правители Тамбовской губернии",
    "губернатор": "Правители Тамбовской губернии",
    "губернский предводитель дворянства": "Правители Тамбовской губернии",
    "вице-губернатор": "Правители Тамбовской губернии",
}


def _names(values) -> list[str]:
    out: list[str] = []
    if isinstance(values, str):
        values = [values]
    for value in values or []:
        for m in NAME_RE.finditer(str(value)):
            name = m.group(1).strip()
            if name not in out:
                out.append(name)
    return out


def related_for(card: st.Card, index: dict, on_street: dict[str, list[str]],
                lived: dict[str, list[str]] | None = None,
                buried: dict[str, list[str]] | None = None,
                ensemble: dict[str, list[str]] | None = None) -> list[str]:
    lived = lived or {}
    buried = buried or {}
    ensemble = ensemble or {}
    front = card.front
    items: list[str] = []
    ctype = card.type

    if ctype in ("здание", "храм", "сооружение", "некрополь", "учреждение", "предприятие"):
        for name in _names(front.get("улицы")):
            items.append(f"- [[{name}]] — улица")
        for field, label in (("архитектор", "архитектор"),
                             ("автор_проекта", "автор проекта"),
                             ("автор", "автор")):
            for name in _names(front.get(field)):
                items.append(f"- [[{name}]] — {label}")
        for name in _names(front.get("владельцы")):
            items.append(f"- [[{name}]] — владелец")
        if front.get("располагалось_в"):
            for name in _names(front.get("располагалось_в")):
                items.append(f"- [[{name}]] — здание")
        for name in _names(front.get("ансамбль")):
            items.append(f"- [[{name}]] — ансамбль")
        for name in ensemble.get(card.title, []):
            items.append(f"- [[{name}]] — в составе")
        for name in lived.get(card.title, []):
            items.append(f"- [[{name}]] — жил")
        for name in buried.get(card.title, []):
            items.append(f"- [[{name}]] — похоронен")
    elif ctype == "улица":
        buildings = on_street.get(card.title, [])
        for name in buildings:
            items.append(f"- [[{name}]]")
    elif ctype == "персона":
        table = ROLE_TABLES.get(str(front.get("должность") or ""))
        if table:
            items.append(f"- [[{table}]] — сводная таблица по годам")
        burial = str(front.get("погребение_текстом") or "")
        if burial:
            items.append(f"- Погребение: {burial}")
        for name in _names(front.get("жил_в")):
            items.append(f"- [[{name}]] — место жительства")
        for name in _names(front.get("похоронен_на")):
            items.append(f"- [[{name}]] — место погребения")
        for name in _names(front.get("работал_в")):
            items.append(f"- [[{name}]] — место работы")
    elif ctype == "список":
        if card.title in ("Правители Тамбовской губернии",):
            items.append("- [[Тамбовская губерния]] — держатель списка")
        if card.title == "Епископы Тамбовской епархии":
            items.append("- [[Тамбовская епархия]] — держатель списка")
        if card.title == "Хронология по годам":
            items.append("- [[служебное/Каталог|Каталог]] — все карточки")
    return items


def _insert_block(body: str, block: str) -> str:
    if "## Источники" in body:
        head, tail = body.split("## Источники", 1)
        return head.rstrip() + "\n\n" + block + "\n## Источники" + tail
    return body.rstrip() + "\n\n" + block


def run(dry_run: bool = False, only: set[str] | None = None) -> int:
    cards = st.iter_cards()
    index = st.build_index(cards)
    on_street: dict[str, list[str]] = {}
    lived: dict[str, list[str]] = {}
    buried: dict[str, list[str]] = {}
    ensemble: dict[str, list[str]] = {}
    for card in cards:
        for name in _names(card.front.get("улицы")):
            on_street.setdefault(name, []).append(card.title)
        for name in _names(card.front.get("ансамбль")):
            ensemble.setdefault(name, []).append(card.title)
        if card.type == "персона":
            for name in _names(card.front.get("жил_в")):
                lived.setdefault(name, []).append(card.title)
            for name in _names(card.front.get("похоронен_на")):
                buried.setdefault(name, []).append(card.title)
    changed = empty = 0
    for card in cards:
        if only and card.title not in only:
            continue
        items = related_for(card, index, on_street, lived, buried, ensemble)
        body = BLOCK_RE.sub("", card.body).rstrip("\n")
        if not items:
            empty += 1
        else:
            title = "Связанное" if card.type != "улица" else "На этой улице"
            block = ("<!-- tmb:auto:связанное -->\n"
                     f"## {title}\n\n" + "\n".join(items) + "\n"
                     "<!-- /tmb:auto:связанное -->")
            body = _insert_block(body, block)
        if body.strip() != card.body.strip():
            changed += 1
            if dry_run:
                continue
            card.body = body + "\n"
            card.front["updated"] = st.today()
            card.path.write_text(st.render(st._ordered(card.front), card.body),
                                 encoding="utf-8")
    print(f"связанное: карточек со ссылками {len(cards) - empty}, без связей {empty}, "
          f"обновлено {changed}")
    return 0


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="tmb related")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--only", nargs="+", metavar="КАРТОЧКА",
                        help="пересобрать только перечисленные карточки")
    args = parser.parse_args(argv)
    return run(args.dry_run, set(args.only) if args.only else None)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

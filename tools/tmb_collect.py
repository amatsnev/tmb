#!/usr/bin/env python3
"""Сводные таблицы из карточек — «собирающие элементы» для хронологии и должностей.

  tmb collect            — пересобрать таблицы-сборники (вызывается и из `tmb gen`)
  tmb collect --dry-run  — показать только числа

Страницы кладутся в `данные/списки/` с шапкой `tmb:auto`: их перезаписывает эта
команда, руками править не надо. Что появляется:

  списки/Правители Тамбовской губернии   — по должностям и годам
  списки/Епископы Тамбовской епархии     — по годам
  списки/Хронология по годам             — что и когда построено/учреждено
"""
from __future__ import annotations

import argparse
import collections
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import tmb_store as st  # noqa: E402

AUTO = "<!-- tmb:auto — собирается `tmb collect`, руками не править -->"

GUBERNIA_ROLES = [
    "генерал-губернатор",
    "правитель наместничества",
    "губернатор",
    "губернский предводитель дворянства",
    "вице-губернатор",
]

TYPE_LABEL = {
    "здание": "здание", "храм": "храм", "сооружение": "сооружение", "некрополь": "некрополь",
    "событие": "событие", "учреждение": "учреждение", "предприятие": "предприятие",
    "улица": "улица", "территория": "территория", "природа": "природа", "карта": "карта",
    "фотография": "фотография", "термин": "термин", "символика": "символика",
}

ROMAN = {"I": 1, "V": 5, "X": 10, "L": 50, "C": 100}
CENTURY_RE = re.compile(r"\b([IVXL]+)\s*(?:в\.|вв\.|век|века|веке)", re.I)


def roman_to_int(text: str) -> int | None:
    total, prev = 0, 0
    for ch in reversed(text.upper()):
        if ch not in ROMAN:
            return None
        value = ROMAN[ch]
        total += -value if value < prev else value
        prev = max(prev, value)
    return total or None


def century_from_text(text: str) -> int | None:
    m = CENTURY_RE.search(text)
    return roman_to_int(m.group(1)) if m else None


def parse_years(value) -> tuple[int | None, int | None]:
    years = [int(y) for y in re.findall(r"\b\d{4}\b", str(value))]
    if not years:
        return None, None
    return min(years), max(years)


def write_collection(title: str, subject: str, body: str, dry_run: bool = False) -> Path:
    path = st.card_path("списки", title)
    if dry_run:
        return path
    used = st.ids_used()
    front: dict = {"type": "список", "aliases": [], "тема": subject,
                   "tags": ["список", "сборник"]}
    if path.exists():
        old = st.read_card(path)
        front["id"] = old.front.get("id") or st.next_id("L", used)
        if old.front.get("created"):
            front["created"] = old.front["created"]
    else:
        front["id"] = st.next_id("L", used)
    front["updated"] = st.today()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(st.render(st._ordered(front), AUTO + "\n\n" + body.strip() + "\n"),
                    encoding="utf-8")
    return path


def _table(header: list[str], rows: list[list[str]]) -> list[str]:
    out = ["| " + " | ".join(header) + " |", "| " + " | ".join("---" for _ in header) + " |"]
    out += ["| " + " | ".join(row) + " |" for row in rows]
    out.append("")
    return out


def _by_years(card: st.Card) -> tuple[int, str]:
    start, _ = parse_years(card.front.get("годы_в_должности", ""))
    return (start if start else 9999, card.title)


def build_rulers(dry_run: bool = False) -> int:
    cards = [c for c in st.iter_cards(["персоны"])
             if str(c.front.get("должность") or "") in GUBERNIA_ROLES]
    by_role: dict[str, list[st.Card]] = collections.defaultdict(list)
    for card in cards:
        by_role[str(card.front["должность"])].append(card)

    body = ["Руководители Тамбовской губернии по должностям и годам. Таблица собрана из "
            "карточек персон (поля `должность` и `годы_в_должности`)[^1].", ""]
    for role in GUBERNIA_ROLES:
        rows = sorted(by_role.get(role, []), key=_by_years)
        if not rows:
            continue
        body += [f"### {role.capitalize()}", "", f"Персон: {len(rows)}.", ""]
        body += _table(["Годы", "Имя"],
                       [[str(c.front.get("годы_в_должности") or "—"), f"[[{c.title}]]"]
                        for c in rows])
    body += ["## Источники", "",
             f"[^1]: {st.md_link('Русская Википедия: Тамбовская губерния', st.wiki_url('Тамбовская губерния'))} "
             "— разделы «Руководство губернии» (генерал-губернаторы, правители наместничества, "
             "губернаторы, губернские предводители дворянства, вице-губернаторы)."]
    write_collection("Правители Тамбовской губернии", "хронология должностей",
                     "\n".join(body), dry_run)
    return len(cards)


def build_bishops(dry_run: bool = False) -> int:
    cards = [c for c in st.iter_cards(["персоны"])
             if str(c.front.get("должность") or "") == "епископ Тамбовский"]
    body = ["Епископы Тамбовской епархии по годам. Таблица собрана из карточек персон "
            "(поля `должность` и `годы_в_должности`)[^1].", ""]
    body += _table(["Годы", "Имя"],
                   [[str(c.front.get("годы_в_должности") or "—"), f"[[{c.title}]]"]
                    for c in sorted(cards, key=_by_years)])
    body += ["## Источники", "",
             f"[^1]: {st.md_link('Русская Википедия: Тамбовская епархия', st.wiki_url('Тамбовская епархия'))} "
             "— раздел «Епископы»."]
    write_collection("Епископы Тамбовской епархии", "хронология должностей",
                     "\n".join(body), dry_run)
    return len(cards)


def build_chronology(dry_run: bool = False) -> int:
    cards = st.iter_cards()
    exact: list[tuple[int, str, st.Card]] = []
    text_only: list[tuple[int, str, st.Card]] = []
    for card in cards:
        if card.type in ("персона", "улица", "источник"):
            continue
        raw = card.front.get("год") or card.front.get("дата")
        if raw:
            start, _ = parse_years(raw)
            if start:
                exact.append((start, str(raw), card))
                continue
        text = str(card.front.get("датировка_текстом") or "")
        century = century_from_text(text)
        if century:
            text_only.append((century, text, card))

    body = [f"Что и когда появилось в Тамбове: {len(exact)} карточек с точным годом "
            f"(поле `год`) и {len(text_only)} — с датировкой по веку. "
            "Таблица собирается из карточек автоматически[^1].", ""]

    decades: dict[int, list[tuple[int, str, st.Card]]] = collections.defaultdict(list)
    for start, text, card in exact:
        decades[start // 10 * 10].append((start, text, card))
    for decade in sorted(decades):
        rows = sorted(decades[decade], key=lambda item: (item[0], item[2].title))
        body += [f"## {decade}-е", ""]
        body += _table(["Год", "Что", "Тип"],
                       [[text, f"[[{card.title}]]", TYPE_LABEL.get(card.type, card.type)]
                        for _, text, card in rows])

    centuries: dict[int, list[tuple[str, st.Card]]] = collections.defaultdict(list)
    for century, text, card in text_only:
        centuries[century].append((text, card))
    if centuries:
        body += ["## Датировка только по веку", ""]
        for century in sorted(centuries):
            rows = sorted(centuries[century], key=lambda item: item[1].title)
            body += [f"### {century} век", ""]
            body += _table(["Датировка", "Что", "Тип"],
                           [[text, f"[[{card.title}]]", TYPE_LABEL.get(card.type, card.type)]
                            for text, card in rows])

    body += ["## Источники", "",
             "[^1]: поля `год` и `датировка_текстом` карточек; основа — "
             "[[Культурное наследие России — Тамбов]] и [[Викиданные]]."]
    write_collection("Хронология по годам", "хронология", "\n".join(body), dry_run)
    return len(exact) + len(text_only)


def build_all(dry_run: bool = False) -> int:
    rulers = build_rulers(dry_run)
    bishops = build_bishops(dry_run)
    chrono = build_chronology(dry_run)
    import tmb_persons
    tmb_persons.build_all(dry_run)
    import tmb_audioguides
    tmb_audioguides.build_list(dry_run)
    if not dry_run:
        print(f"сборники: Правители губернии ({rulers}), Епископы ({bishops}), "
              f"Хронология ({chrono}), персоны по векам и сферам → данные/списки/")
    return 0


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="tmb collect")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    return build_all(args.dry_run)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

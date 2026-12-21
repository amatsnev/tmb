#!/usr/bin/env python3
"""Шаблонный лид из полей карточки → `tmb fill`.

Для карточек без лида из Википедии собирает одно‑два предложения из frontmatter:
адрес, датировка, автор проекта, категория охраны, номер ОКН; для персон — годы
жизни, род занятий, должность; для улицы — сколько объектов на ней.

Блок помечен `<!-- tmb:lead -->…<!-- /tmb:lead -->` и пересобирается при каждом
запуске (руками внутри блока ничего не правим — правьте frontmatter).
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import tmb_store as st  # noqa: E402

WIKI_LEAD_MARK = "## Из Википедии"

KIND = {
    "здание": "Здание",
    "храм": "Храм",
    "сооружение": "Сооружение",
    "некрополь": "Некрополь",
    "учреждение": "Учреждение",
    "предприятие": "Предприятие",
    "территория": "Территория",
    "маршрут": "Маршрут",
}


def _street_counts(cards: list[st.Card]) -> dict[str, int]:
    """Сколько карточек ссылается на улицу через поле `улицы`."""
    counts: dict[str, int] = {}
    for card in cards:
        for link in card.front.get("улицы") or []:
            name = str(link).strip("[]").split("|")[0].strip()
            counts[name] = counts.get(name, 0) + 1
    return counts


def _date_phrase(front: dict) -> str:
    raw = front.get("год") or front.get("датировка_текстом") or ""
    return str(raw)


def lead_for(card: st.Card, street_counts: dict[str, int]) -> str | None:
    front = card.front
    ctype = card.type
    parts: list[str] = []

    if ctype in ("здание", "храм", "сооружение", "некрополь", "учреждение",
                 "предприятие", "территория"):
        kind = KIND.get(ctype, ctype.capitalize())
        if front.get("вид"):
            kind += f" ({front['вид']})"
        addr = front.get("адрес")
        date = _date_phrase(front)
        head = kind + (f" по адресу {addr}" if addr else "")
        if date:
            head += f", {date}"
        parts.append(head)
        author = front.get("архитектор") or front.get("автор") or front.get("автор_текстом")
        if author:
            parts.append(f"автор проекта — {author}")
        okn = front.get("окн")
        protection = front.get("категория_охраны")
        if okn or protection:
            phrase = "объект культурного наследия"
            if protection:
                phrase += f" категории {protection}"
            if okn:
                phrase += f" (№ ОКН {okn})"
            parts.append(phrase)
        text = "; ".join(parts) + "."
        if front.get("статус") and str(front["статус"]) != "существует":
            text += f" Состояние: {front['статус']}."
        return text

    if ctype == "персона":
        descr = str(front.get("описание") or "").strip()
        # у Викиданных описания часто на английском — в русский лид их не берём
        if descr and not re.search(r"[А-Яа-яЁё]", descr):
            descr = ""
        if descr:
            parts.append(descr[0].upper() + descr[1:] + ("" if descr.endswith(".") else "."))
        if front.get("даты_жизни"):
            parts.append(f"Годы жизни: {front['даты_жизни']}.")
        if front.get("деятельность"):
            parts.append(f"Род занятий: {front['деятельность']}.")
        if front.get("должность"):
            phrase = f"Должность: {front['должность']}"
            if front.get("годы_в_должности"):
                phrase += f" ({front['годы_в_должности']})"
            parts.append(phrase + ".")
        return " ".join(parts) or None

    if ctype == "улица":
        count = street_counts.get(card.title, 0)
        text = str(front.get("вид") or "улица").capitalize() + " Тамбова."
        if count:
            text += f" В адресах — {count} объектов культурного наследия."
        return text

    if ctype == "природа":
        kind = str(front.get("вид") or "объект природы")
        return f"{kind.capitalize()} «{card.title}»."

    if ctype == "событие":
        bits = [f"Событие в Тамбове"]
        if front.get("дата"):
            bits[0] += f", {front['дата']}"
        if front.get("место"):
            bits.append(f"место: {front['место']}")
        return "; ".join(bits) + "."

    if ctype == "список":
        return None
    return None


def apply_lead(card: st.Card, text: str | None) -> bool:
    """Переписать блок лида в теле карточки. True — если тело изменилось."""
    body = st.LEAD_BLOCK_RE.sub("", card.body).lstrip("\n")
    if not text:
        if body == card.body:
            return False
        card.body = body
        return True
    hint = str(card.front.get("источник") or "")
    source_text = hint or "см. раздел «Источники»"
    body, label = st.ensure_footnote(body, hint or None, source_text)
    block = (f"<!-- tmb:lead -->\n{text}[^{label}]\n<!-- /tmb:lead -->\n\n")
    new_body = st.insert_after_images(body, block)
    if new_body == card.body:
        return False
    card.body = new_body
    return True


def run(dry_run: bool = False, show: int = 5) -> int:
    cards = st.iter_cards()
    street_counts = _street_counts(cards)
    filled = skipped_wiki = no_data = changed = 0
    for card in cards:
        if WIKI_LEAD_MARK in card.body:
            skipped_wiki += 1
            continue
        text = lead_for(card, street_counts)
        if not text:
            no_data += 1
            if not dry_run and apply_lead(card, None):
                _save(card)
                changed += 1
            continue
        filled += 1
        if dry_run:
            if filled <= show:
                print(f"  {card.rel}: {text}")
            continue
        if apply_lead(card, text):
            _save(card)
            changed += 1
    print(f"tmb fill: лид собран у {filled} карточек, пропущено (есть лид из Википедии) "
          f"{skipped_wiki}, без данных {no_data}, обновлено файлов {changed}")
    return 0


def _save(card: st.Card) -> None:
    card.front["updated"] = st.today()
    card.path.write_text(st.render(st._ordered(card.front), card.body), encoding="utf-8")


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="tmb fill")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--show", type=int, default=5)
    args = parser.parse_args(argv)
    return run(args.dry_run, args.show)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

#!/usr/bin/env python3
"""Викификация адресов: из строк `адрес` рождаются карточки улиц и ссылки на них.

  tmb streets            — создать недостающие карточки улиц, проставить ссылки
  tmb streets --dry-run  — только показать, что будет сделано

Правило имени: «Советская улица» (прилагательное), «Улица Августа Бебеля» (родительный).
"""
from __future__ import annotations

import argparse
import collections
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import tmb_store as st  # noqa: E402

KINDS = r"улица|ул\.|переулок|проезд|бульвар|площадь|шоссе|набережная|тупик|аллея|съезд"
NAME = r"[А-ЯЁ][А-Яа-яЁё0-9.\-]*(?:\s+[А-ЯЁ][А-Яа-яЁё0-9.\-]*)*"
RE_KIND_FIRST = re.compile(rf"(?P<kind>{KINDS})\s+(?P<name>{NAME})")
RE_NAME_FIRST = re.compile(rf"(?P<name>{NAME})\s+(?P<kind>{KINDS})\b")
ADJECTIVE_ENDINGS = ("ая", "яя", "ый", "ий", "ой", "ое", "ее", "ые", "ие")


def extract_streets(address: str) -> list[tuple[str, str]]:
    """(имя улицы без «улица», как написано в адресе)."""
    out: list[tuple[str, str]] = []
    for m in RE_NAME_FIRST.finditer(address):
        out.append((m.group("name").strip(), m.group(0).strip()))
    for m in RE_KIND_FIRST.finditer(address):
        out.append((m.group("name").strip(), m.group(0).strip()))
    return out


def canonical_name(name: str) -> str:
    last = name.split()[-1].lower()
    if last.endswith(ADJECTIVE_ENDINGS):
        return f"{name} улица"
    return f"Улица {name}"


def street_link_form(text: str, canonical: str) -> str:
    return f"[[{canonical}]]" if text == canonical else f"[[{canonical}|{text}]]"


def link_in_body(body: str, text: str, canonical: str) -> tuple[str, int]:
    """Заменить упоминания улицы ссылками, не залезая внутрь уже готовых ссылок."""
    parts = re.split(r"(\\[\\[[^\\]]*\\]\\])", body)
    replaced = 0
    for i, part in enumerate(parts):
        if part.startswith("[[") and part.endswith("]]"):
            continue
        if text in part:
            replaced += part.count(text)
            parts[i] = part.replace(text, street_link_form(text, canonical))
    return "".join(parts), replaced


def main(argv: list[str]) -> int:
    return cli(argv)


def cli(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="tmb streets|rulers")
    sub = parser.add_subparsers(dest="action", required=True)
    p = sub.add_parser("streets")
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--min", type=int, default=1)
    p.set_defaults(func=cmd_streets)
    p = sub.add_parser("rulers")
    p.add_argument("--dry-run", action="store_true")
    p.set_defaults(func=cmd_rulers)
    args = parser.parse_args(argv)
    return args.func(args)


# --- руководители губернии и епископы из статей Википедии ----------------

LINK_RE = re.compile(r"\[\[([^\]|]+?)(?:\|([^\]]+))?\]\]")
YEAR_RE = re.compile(r"\b(1\d{3}|20\d{2})\b")
CLEAN_RE = re.compile(r"<[^>]+>|'''?|\[\[(?:[^\]|]*\|)?([^\]|]*)\]\]")


def strip_markup(text: str) -> str:
    return re.sub(r"\s+", " ", CLEAN_RE.sub(r"\1", text)).strip()


def split_span(text: str) -> str | None:
    """«1779—1781», «04.11.1819—10.04.1828», «1781» → год по SCHEMA (1779/1781)."""
    years = YEAR_RE.findall(text)
    if not years:
        return None
    if len(years) >= 2 and years[0] != years[-1]:
        return f"{years[0]}-{years[-1]}"
    return years[0]


def parse_wikitable(section: str) -> list[list[str]]:
    rows: list[list[str]] = []
    for chunk in re.split(r"^\s*\|-.*$", section, flags=re.M)[1:]:
        cells = [c.strip() for c in re.split(r"^\s*\|(?!\})", chunk, flags=re.M)[1:]]
        if not cells or cells[0].startswith("!"):
            continue
        rows.append(cells)
    return rows


def parse_person_cell(cell: str) -> tuple[str, str, str | None]:
    """(каноническое имя, alias для frontmatter, статья Википедии или None)."""
    m = LINK_RE.search(cell)
    if m:
        target = m.group(1).strip()
        display = strip_markup(m.group(2) or target)
        canonical = re.sub(r"\s*,\s*", " ", display).strip()
        return canonical, target, target
    display = strip_markup(cell)
    return re.sub(r"\s*,\s*", " ", display).strip(), "", None


ROLE_VALUES = {
    "генерал-губернатор",
    "правитель наместничества",
    "губернатор",
    "губернский предводитель дворянства",
    "вице-губернатор",
    "епископ Тамбовский",
}


def rulers_from_gubernia(wikitext: str) -> list[tuple[str, str, str | None, str, str | None]]:
    """Из статьи «Тамбовская губерния»: (имя, alias, статья, должность, годы)."""
    roles = {
        "Генерал-губернаторы": "генерал-губернатор",
        "Правители наместничества": "правитель наместничества",
        "Губернаторы": "губернатор",
        "Губернские предводители дворянства": "губернский предводитель дворянства",
        "Вице-губернаторы": "вице-губернатор",
    }
    out = []
    for heading, role in roles.items():
        m = re.search(rf"^===\s*{re.escape(heading)}\s*===\s*$(.*?)(?=^={{2,3}}[^=]|\Z)",
                      wikitext, flags=re.M | re.S)
        if not m:
            continue
        for cells in parse_wikitable(m.group(1)):
            if len(cells) < 3:
                continue
            canonical, alias, article = parse_person_cell(cells[0])
            if not canonical:
                continue
            span = split_span(strip_markup(cells[-1]))
            out.append((canonical, alias, article, role, span))
    return out


def rulers_from_eparchy(wikitext: str) -> list[tuple[str, str, str | None, str, str | None]]:
    m = re.search(r"^==\s*Епископы\s*==\s*$(.*?)(?=^={2,3}[^=]|\Z)", wikitext, flags=re.M | re.S)
    out = []
    if not m:
        return out
    for line in m.group(1).splitlines():
        line = line.strip()
        if not line.startswith("*"):
            continue
        body = line.lstrip("*").strip()
        parts = [p.strip() for p in body.split("—")]
        if len(parts) < 3:
            continue
        who_raw = parts[-1]
        # примечания курсивом вроде «''1938—1941 — кафедра вдовствовала''» — не персона
        if "''" in who_raw or not LINK_RE.search(who_raw):
            continue
        span = split_span(strip_markup(" ".join(parts[:-1])))
        canonical, alias, article = parse_person_cell(who_raw)
        if not canonical:
            continue
        out.append((canonical, alias, article, "епископ Тамбовский", span))
    return out


def cmd_rulers(args) -> int:
    cards = {c.title: c for c in st.iter_cards()}
    index = st.build_index(list(cards.values()))
    used = st.ids_used()
    eparchy = cards.get("Тамбовская епархия")
    gubernia = cards.get("Тамбовская губерния")
    if not eparchy or not gubernia:
        print("нет карточек «Тамбовская губерния» / «Тамбовская епархия»: "
              "сначала `tmb import wikipedia`")
        return 1
    tasks = []
    for i, holder in ((1, gubernia), (2, eparchy)):
        wikitext = json.loads((st.RAW / "импорт" / "wikipedia" / f"a{i}.json")
                              .read_text(encoding="utf-8"))["parse"]["wikitext"]["*"]
        rows = rulers_from_gubernia(wikitext) if i == 1 else rulers_from_eparchy(wikitext)
        tasks.append((holder, rows))
    created = linked = red = 0
    seen_roles: set[str] = set()
    for holder, rows in tasks:
        section = ["## Руководители" if holder is gubernia else "## Епископы", ""]
        groups: dict[str, list[str]] = collections.OrderedDict()
        for canonical, alias, article, role, span in rows:
            label = canonical if span is None else f"{span}\u2009— \u200b{canonical}"
            line = f"- [[{canonical}]]" + (f" — {span}" if span else "")
            groups.setdefault(role, []).append((canonical, line))
            if args.dry_run:
                continue
            existing = st.resolve(canonical, index)
            if existing is not None:
                changed = False
                if existing.type == "персона" and existing.front.get("должность") != role \
                        and canonical not in seen_roles:
                    existing.front["должность"] = role
                    tags = [x for x in (existing.front.get("tags") or []) if x not in ROLE_VALUES]
                    if role not in tags:
                        tags.append(role)
                    existing.front["tags"] = tags
                    changed = True
                if span and existing.front.get("годы_в_должности") != span:
                    existing.front["годы_в_должности"] = span
                    changed = True
                if changed:
                    existing.front["updated"] = st.today()
                    existing.path.write_text(
                        st.render(st._ordered(existing.front), existing.body), encoding="utf-8")
                seen_roles.add(canonical)
                linked += 1
                continue
            if st.resolve(canonical, index) is None:
                if article is None:
                    red += 1  # нет статьи в Википедии — оставляем красную ссылку
                    continue
                front = {
                    "type": "персона", "id": st.next_id("P", used),
                    "aliases": ([alias] if alias else []),
                    "должность": role, "tags": ["персона", role],
                    "wikipedia": article, "источник": "[[Русская Википедия]]",
                }
                if span:
                    front["годы_в_должности"] = span
                body = (f"{role.capitalize()} Тамбовской земли"
                        + (f", {span}" if span else "")
                        + f"[^1].\n\n## Источники\n\n"
                          f"[^1]: {st.md_link(f'Русская Википедия: {holder.title}', st.wiki_url(holder.title))}.\n")
                path, status = st.write_card("персоны", canonical, front, body)
                if status == "создано":
                    created += 1
                    card = st.read_card(path)
                    index[st.title_key(card.title)] = card
                    if alias:
                        index.setdefault(st.title_key(alias), card)
            else:
                linked += 1
        pointer = ("Правители Тамбовской губернии" if holder is gubernia
                   else "Епископы Тамбовской епархии")
        section = ["## Руководители" if holder is gubernia else "## Епископы", "",
                   f"Сводная таблица по годам и должностям — [[{pointer}]] "
                   f"(записей: {len(rows)}). Отдельные карточки — в разделе "
                   f"[[служебное/Каталог#Персона|Персоны]].", ""]
        if args.dry_run:
            print(f"{holder.title}: строк {len(rows)}")
            continue
        text = "\n".join(section).strip()
        marker = "## Руководители" if holder is gubernia else "## Епископы"
        if marker in holder.body:
            holder.body = holder.body[:holder.body.index(marker)].rstrip() + "\n\n" + text + "\n"
        else:
            # вставляем перед разделом «Источники»
            if "## Источники" in holder.body:
                head, tail = holder.body.split("## Источники", 1)
                holder.body = head.rstrip() + "\n\n" + text + "\n\n## Источники" + tail
            else:
                holder.body = holder.body.rstrip() + "\n\n" + text + "\n"
        holder.front["updated"] = st.today()
        holder.path.write_text(st.render(st._ordered(holder.front), holder.body), encoding="utf-8")
    print(f"создано карточек персон: {created}, уже были: {linked}, красных ссылок: {red}")
    return 0


def cmd_streets(args) -> int:

    cards = st.iter_cards()
    index = st.build_index(cards)
    occurrences: dict[str, list[str]] = collections.defaultdict(list)
    forms: dict[str, collections.Counter] = collections.defaultdict(collections.Counter)
    card_streets: dict[str, list[tuple[str, str]]] = {}
    for card in cards:
        address = str(card.front.get("адрес") or "")
        if not address:
            continue
        found = extract_streets(address)
        card_streets[card.title] = found
        for name, text in found:
            occurrences[name].append(card.title)
            forms[name][text] += 1

    selected = {name: refs for name, refs in occurrences.items() if len(refs) >= args.min}
    print(f"улиц в адресах: {len(occurrences)}, берём в работу: {len(selected)}")
    used_ids = st.ids_used()
    created = linked = updated = 0
    canonical_by_name: dict[str, str] = {}
    for name, refs in sorted(selected.items(), key=lambda kv: -len(kv[1])):
        canonical = canonical_name(name)
        canonical_by_name[name] = canonical
        aliases = sorted(forms[name])
        if args.dry_run:
            print(f"  {canonical}  ({len(refs)} объектов)")
            continue
        if st.resolve(canonical, index) is None:
            front = {
                "type": "улица", "id": st.next_id("R", used_ids), "aliases": aliases,
                "вид": "улица", "tags": ["улица"],
                "источник": "[[Культурное наследие России — Тамбов]]",
            }
            body = (f"Улица Тамбова. Упоминается в адресах {len(refs)} объектов "
                    f"культурного наследия[^1].\n\n## Источники\n\n"
                    f"[^1]: [[Культурное наследие России — Тамбов]], строки адресов.\n")
            path, status = st.write_card("улицы", canonical, front, body)
            if status == "создано":
                created += 1
                card = st.read_card(path)
                index[st.title_key(card.title)] = card
                for alias in aliases:
                    index.setdefault(st.title_key(alias), card)

    if args.dry_run:
        return 0

    for card in cards:
        found = card_streets.get(card.title)
        if not found:
            continue
        links = []
        for name, text in found:
            canonical = canonical_by_name.get(name)
            if not canonical:
                continue
            link = f"[[{canonical}]]"
            if link not in links:
                links.append(link)
        changed = False
        if links and card.front.get("улицы") != links:
            card.front["улицы"] = links
            changed = True
        body = card.body
        for name, text in found:
            canonical = canonical_by_name.get(name)
            if canonical:
                body, n = link_in_body(body, text, canonical)
                linked += n
        if body != card.body:
            card.body = body
            changed = True
        if changed:
            card.front["updated"] = st.today()
            card.path.write_text(st.render(st._ordered(card.front), card.body), encoding="utf-8")
            updated += 1
    print(f"создано карточек улиц: {created}, карточек обновлено: {updated}, ссылок вставлено: {linked}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

#!/usr/bin/env python3
"""tmb — CLI вики по истории Тамбова.

Команды: validate, links, wanted, mentions, dups, stats, gen, import, src, ocr,
chunks, claim, site.  Подробности — в SCHEMA.md и README.md.
"""
from __future__ import annotations

import argparse
import collections
import difflib
import math
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import tmb_store as st  # noqa: E402


# --- общие помощники ----------------------------------------------------

def _all_cards():
    return st.iter_cards()


def _root_pages() -> list[st.Card]:
    """Страницы верхнего уровня (`данные/*.md`: главная, «О проекте») — не карточки,
    но их `[[ссылки]]` тоже надо проверять."""
    return [st.read_card(p) for p in sorted(st.DATA.glob("*.md"))]


def _service_titles() -> set[str]:
    """Заголовки страниц (данные/*.md и данные/служебное/*) — ссылки на них не красные."""
    titles = {p.stem for p in st.DATA.glob("*.md")}
    folder = st.DATA / "служебное"
    if folder.exists():
        titles |= {p.stem for p in folder.glob("*.md")}
        titles |= {"служебное/" + p.stem for p in folder.glob("*.md")}
    return {st.title_key(t) for t in titles} | {st.title_key(t.split("/")[-1]) for t in titles}


def _link_report(cards, index):
    """Битые ссылки: список (цель, карточка-источник, строка)."""
    service = _service_titles()
    broken = []
    for card in list(cards) + _root_pages():
        for target, line in card.links():
            if st.resolve(target, index) is not None:
                continue
            if st.title_key(target.replace("\\", "/").split("/")[-1]) in service:
                continue
            broken.append((target, card, line))
    return broken


AUTO_NOTE = "<!-- tmb:auto — собрано `tmb gen`, руками не править -->"


def _write_auto(name: str, title: str, body: str, extra: dict | None = None) -> Path:
    path = st.DATA / "служебное" / (name + ".md")
    path.parent.mkdir(parents=True, exist_ok=True)
    front = {"type": "список", "aliases": [], "tags": ["служебное"]}
    front.update(extra or {})
    text = (
        st.dump_front(front)
        + "\n" + AUTO_NOTE + "\n\n# " + title + "\n\n" + body.strip() + "\n"
    )
    path.write_text(text, encoding="utf-8")
    return path


# --- validate -----------------------------------------------------------

ID_RE = re.compile(r"^([A-Z])-(\d{4})$")
WD_RE = re.compile(r"^Q\d+$")
OKN_RE = re.compile(r"^\d+$")


def _check_card(card: st.Card, problems: list[str]) -> None:
    def bad(msg: str) -> None:
        problems.append(f"{card.rel}: {msg}")

    front = card.front
    ctype = card.type
    if not ctype:
        bad("нет поля type")
    elif ctype not in st.CLASSES:
        bad(f"неизвестный type «{ctype}»")
    elif st.FOLDER_TO_TYPE.get(card.folder) != ctype:
        bad(f"папка «{card.folder}» не соответствует type «{ctype}»")
    cid = card.id
    if not cid:
        bad("нет поля id")
    else:
        m = ID_RE.match(cid)
        if not m:
            bad(f"id «{cid}» не вида Б-0001")
        elif ctype in st.CLASSES and m.group(1) != st.CLASSES[ctype][1]:
            bad(f"id «{cid}» с префиксом {m.group(1)}, а для «{ctype}» нужен {st.CLASSES[ctype][1]}")
    for key in ("created", "updated"):
        if key in front and not st.DATE_RE.match(str(front[key])):
            bad(f"{key}: странная дата «{front[key]}»")
    for key in st.DATE_FIELDS & set(front):
        value = front[key]
        if isinstance(value, int) and 1000 <= value <= 2200:
            continue
        if isinstance(value, str) and st.DATE_RE.match(value):
            continue
        if value not in ("", None):
            bad(f"{key}: «{value}» не по формату дат (см. SCHEMA.md)")
    if "статус" in front and str(front["статус"]) not in st.STATUS_VALUES:
        bad(f"статус «{front['статус']}» не из списка {sorted(st.STATUS_VALUES)}")
    if "причина_утраты" in front and str(front["причина_утраты"]) not in st.LOSS_CAUSES:
        bad(f"причина_утраты «{front['причина_утраты']}» не из списка {sorted(st.LOSS_CAUSES)}")
    if ("причина_утраты" in front or "утрачено_год" in front) \
            and str(front.get("статус") or "") not in st.STATUS_LOSSY:
        bad("есть причина_утраты или утрачено_год, а статус не про утрату, "
            "повреждение или перестройку")
    if "координаты" in front:
        coord = front["координаты"]
        ok = (isinstance(coord, list) and len(coord) == 2
              and all(isinstance(x, (int, float)) for x in coord)
              and -90 <= float(coord[0]) <= 90 and -180 <= float(coord[1]) <= 180)
        if not ok:
            bad(f"координаты «{coord}» — нужен список [широта, долгота]")
    if "wikidata" in front and not WD_RE.match(str(front["wikidata"])):
        bad(f"wikidata «{front['wikidata']}» не вида Q123")
    if "окн" in front and not OKN_RE.match(str(front["окн"])):
        bad(f"окн «{front['окн']}» должен быть из цифр")
    if "aliases" in front and not isinstance(front["aliases"], list):
        bad("aliases должен быть списком")
    for alias in (front.get("aliases") or []):
        if len(str(alias)) > 120:
            bad(f"алиас длиннее 120 знаков (сломает URL на сайте): «{str(alias)[:60]}…»")
    if ctype == "фотография":
        _check_photo(card, bad)
    if not card.body.strip():
        bad("пустое тело карточки")


def _check_photo(card: st.Card, bad) -> None:
    """Правила класса «фотография»: лицензия/файл/ссылка, направление, изображает."""
    front = card.front
    license_text = str(front.get("лицензия") or "").strip()
    rel = str(front.get("файл") or "").strip()
    if rel and not license_text:
        bad("есть файл, но нет лицензии: нет лицензии — нет файла (SCHEMA.md)")
    if rel and license_text.lower() == "ссылка":
        bad("лицензия «ссылка» несовместима с полем файл: файл не храним, только ссылка")
    if rel and not (st.DATA / "фотографии" / rel).exists():
        bad(f"файла нет: данные/фотографии/{rel}")
    if not rel and license_text and license_text.lower() != "ссылка" and not front.get("ссылка"):
        bad("нет файла — значит нужна ссылка на снимок (поле «ссылка»)")
    if license_text.lower() == "ссылка" and not str(front.get("ссылка") or "").strip():
        bad("лицензия «ссылка» требует поля «ссылка»")
    direction = str(front.get("направление") or "").strip().lower()
    if direction and direction not in ("n", "ne", "e", "se", "s", "sw", "w", "nw"):
        bad(f"направление «{direction}» — нужно одно из n|ne|e|se|s|sw|w|nw")
    shows = front.get("изображает")
    if shows is not None and not isinstance(shows, list):
        bad("изображает должен быть списком викиссылок")
    for item in shows or []:
        if "[[" not in str(item):
            bad(f"изображает: «{item}» — нужна викиссылка [[…]]")


def _cards_for_validate() -> tuple[list[st.Card], list[str]]:
    """Карточки для validate: нечитаемый файл — строка отчёта, а не падение команды."""
    cards: list[st.Card] = []
    problems: list[str] = []
    for path in st.card_paths():
        try:
            cards.append(st.read_card(path))
        except st.CardError as exc:
            problems.append(f"{path.relative_to(st.ROOT)}: {exc}")
    return cards, problems


def cmd_validate(args) -> int:
    cards, problems = _cards_for_validate()
    seen_titles: dict[str, str] = {}
    seen_ids: dict[str, str] = {}
    for card in cards:
        try:
            _check_card(card, problems)
        except st.CardError as exc:
            problems.append(f"{card.rel}: {exc}")
            continue
        key = st.title_key(card.title)
        if key in seen_titles:
            problems.append(f"{card.rel}: имя совпадает с {seen_titles[key]}")
        seen_titles[key] = card.rel
        if card.id:
            if card.id in seen_ids:
                problems.append(f"{card.rel}: id {card.id} уже у {seen_ids[card.id]}")
            seen_ids[card.id] = card.rel
    if problems:
        print(f"ПРОБЛЕМЫ: {len(problems)}")
        for line in problems[:400]:
            print("  ", line)
        if len(problems) > 400:
            print(f"   … ещё {len(problems) - 400}")
        return 1
    print(f"ок: {len(cards)} карточек, проблем нет")
    return 0


# --- links --------------------------------------------------------------

def cmd_links(args) -> int:
    cards = _all_cards()
    index = st.build_index(cards)
    broken = _link_report(cards, index)
    # Красная ссылка в теле — норма (очередь на написание). А вот ссылка
    # в свойстве frontmatter должна вести на существующую карточку — это ошибка.
    hard = [item for item in broken if item[2] == 0]
    if not broken:
        print(f"ок: {len(cards)} карточек, все ссылки на месте")
        return 0
    by_target = collections.defaultdict(list)
    for target, card, line in broken:
        by_target[target].append((card.title, line))
    print(f"ссылок на несуществующие карточки: {len(broken)} "
          f"(целей {len(by_target)}), из них в свойствах frontmatter: {len(hard)}")
    for target, refs in sorted(by_target.items(), key=lambda kv: -len(kv[1]))[:args.show]:
        where = ", ".join(f"{t}:{n}" if n else t for t, n in refs[:3])
        extra = f" (+{len(refs) - 3})" if len(refs) > 3 else ""
        print(f"  {target}  ← {len(refs)}: {where}{extra}")
    if hard:
        print("ОШИБКА: ссылки в свойствах должны вести на существующие карточки:")
        for target, card, _ in hard[:args.show]:
            print(f"  {card.rel}: [[{target}]]")
        return 1
    return 0


# --- wanted / gen -------------------------------------------------------

def _wanted_data(cards, index):
    """Красные ссылки: (цель → карточки, где упомянута). Служебные страницы не считаем."""
    service = _service_titles()
    counts: dict[str, list[str]] = collections.defaultdict(list)
    for card in cards:
        for target, _line in card.links():
            if st.resolve(target, index) is not None:
                continue
            name = target.replace("\\", "/").split("/")[-1].replace(".md", "").strip()
            if st.title_key(name) in service:
                continue
            counts[name].append(card.title)
    return counts


def _render_wanted(counts) -> str:
    if not counts:
        return "Красных ссылок нет — все упомянутые сущности описаны."
    rows = sorted(counts.items(), key=lambda kv: (-len(set(kv[1])), kv[0]))
    total = sum(len(v) for v in counts.values())
    out = [f"Всего красных ссылок: {total}, уникальных целей: {len(rows)}. "
           "Отсортировано по числу упоминаний.", ""]
    out += ["| Страница, которой нет | Упоминаний | Где встречается |", "| --- | --- | --- |"]
    for name, refs in rows:
        uniq = sorted(set(refs))
        where = ", ".join(f"[[{t}]]" for t in uniq[:3])
        if len(uniq) > 3:
            where += f" и ещё {len(uniq) - 3}"
        out.append(f"| {name} | {len(refs)} | {where} |")
    return "\n".join(out)


def cmd_wanted(args) -> int:
    cards = _all_cards()
    index = st.build_index(cards)
    counts = _wanted_data(cards, index)
    path = _write_auto("Нужные страницы", "Нужные страницы", _render_wanted(counts))
    print(f"нужных страниц: {len(counts)} (ссылок {sum(len(v) for v in counts.values())}) → {path.relative_to(st.ROOT)}")
    for name, refs in sorted(counts.items(), key=lambda kv: -len(kv[1]))[:args.show]:
        print(f"  {len(refs):>3}  {name}")
    return 0


def _render_stats(cards, index, broken) -> str:
    by_type = collections.Counter(c.type for c in cards)
    links = sum(len(c.links()) for c in cards)
    with_src = sum(1 for c in cards if "## Источники" in c.body or "[^" in c.body)
    with_body = sum(1 for c in cards if len(c.body) > 200)
    cited = sum(len(re.findall(r"\[\^", c.body)) for c in cards)
    inbound = collections.Counter()
    for card in cards:
        for target, _ in card.links():
            resolved = st.resolve(target, index)
            if resolved is not None:
                inbound[resolved.title] += 1
    big = sum(1 for c in cards if len(c.body) >= 400)
    wiki_lead = sum(1 for c in cards if "## Из Википедии" in c.body)
    templ_lead = sum(1 for c in cards if "<!-- tmb:lead -->" in c.body)
    photos = [c for c in cards if c.type == "фотография"]
    photos_file = sum(1 for c in photos if c.front.get("файл"))
    photos_coords = sum(1 for c in photos if c.front.get("координаты"))
    statuses = collections.Counter(str(c.front.get("статус") or "") for c in cards)
    gone = sum(statuses.get(s, 0) for s in sorted(st.STATUS_GONE))
    damaged = sum(statuses.get(s, 0) for s in sorted(st.STATUS_DAMAGED))
    multi_src = 0
    for card in cards:
        sources = set()
        for _label, text in st.footnote_defs(card.body):
            for m in st.WIKILINK_RE.finditer(text):
                sources.add(m.group(1).strip())
        if len(sources) >= 2:
            multi_src += 1
    out = [
        f"Карточек: **{len(cards)}**, викиссылок: **{links}**, битых: **{len(broken)}**.",
        f"С источниками: **{with_src}** ({with_src * 100 // max(len(cards), 1)}%), сносок: **{cited}**.",
        "",
        "## Наполнение",
        "",
        f"- с телом ≥400 знаков: **{big}** из {len(cards)}",
        f"- с лидом из Википедии: **{wiki_lead}**",
        f"- с шаблонным лидом: **{templ_lead}**",
        f"- с двумя и более разными источниками: **{multi_src}**",
        f"- с текстом >200 знаков: **{with_body}**",
        f"- здания по фото, описанию и ссылкам — [[Здания — статистика]]",
        f"- фотографий: **{len(photos)}** (с файлом {photos_file}, с координатами {photos_coords})",
        f"- утрачено: **{gone}**, повреждено (руина, аварийное, пострадало): **{damaged}** "
        "— см. [[Утраченные здания]]",
        "",
        "| Тип | Карточек |",
        "| --- | --- |",
    ]
    for ctype, n in by_type.most_common():
        out.append(f"| {ctype} | {n} |")
    out += ["", "## Самые цитируемые", "", "| Карточка | Входящих ссылок |", "| --- | --- |"]
    for title, n in inbound.most_common(20):
        out.append(f"| [[{title}]] | {n} |")
    return "\n".join(out)


def _render_conflicts() -> str:
    rows = []
    for path in sorted(st.EXTRACTS.glob("*.jsonl")):
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            import json
            rec = json.loads(line)
            if rec.get("статус") == "спорно":
                rows.append((path.stem, rec))
    if not rows:
        return ("Спорных утверждений нет. Сюда попадают строки из `извлечения/*.jsonl` "
                "со `статус: спорно` (противоречат уже принятому факту).")
    out = ["| Источник | Субъект | Признак | Значение | Цитата |", "| --- | --- | --- | --- | --- |"]
    for slug, rec in rows:
        out.append(
            f"| {slug} | {rec.get('subject', '')} | {rec.get('predicate', '')} | "
            f"{rec.get('value', '')} | {(rec.get('цитата') or '')[:120]} |"
        )
    return "\n".join(out)


CATALOG_SUBPAGE_PREFIX = "Каталог — "


def _catalog_parts(cards) -> list[tuple[str, list[str]]]:
    """Классы каталога: [(type, [заголовки])] в порядке st.CLASSES, пустые пропущены."""
    by_type = collections.defaultdict(list)
    for card in cards:
        by_type[card.type].append(card.title)
    parts = []
    for ctype in st.CLASSES:
        titles = sorted(by_type.get(ctype, []))
        if titles:
            parts.append((ctype, titles))
    return parts


def _catalog_subpage_title(ctype: str) -> str:
    """Заголовок подстраницы класса — по папке класса: «Каталог — Здания»."""
    folder, _ = st.CLASSES[ctype]
    return CATALOG_SUBPAGE_PREFIX + folder.capitalize()


def _render_catalog(cards) -> tuple[str, dict[str, str]]:
    """Каталог: короткий указатель по классам + подстраницы с полными списками.

    Раньше все 1385 ссылок лежали в одном абзаце на одной странице (92 КБ
    markdown → 408 КБ HTML, 1431 ссылка, «время чтения ~32 мин»). Теперь
    «Каталог» — указатель: у каждого класса свой заголовок `## Здание` (якоря
    `Каталог#здание`, на которые ведут плитки главной и карточки, остались на
    месте) со счётчиком и ссылкой на подстраницу «Каталог — Здания» с полным
    списком. Возвращает (текст указателя, {заголовок подстраницы: текст}).
    """
    out: list[str] = []
    pages: dict[str, str] = {}
    for ctype, titles in _catalog_parts(cards):
        sub_title = _catalog_subpage_title(ctype)
        out.append(f"## {ctype.capitalize()}")
        out.append("")
        out.append(f"Всего: {len(titles)}. Полный список — [[{sub_title}]].")
        out.append("")
        pages[sub_title] = (f"Всего: {len(titles)}. "
                            + ", ".join(f"[[{t}]]" for t in titles))
    return "\n".join(out), pages


def cmd_gen(args) -> int:
    cards = _all_cards()
    index = st.build_index(cards)
    broken = _link_report(cards, index)
    counts = _wanted_data(cards, index)
    catalog, catalog_pages = _render_catalog(cards)
    written = [
        _write_auto("Нужные страницы", "Нужные страницы", _render_wanted(counts)),
        _write_auto("Статистика", "Статистика вики", _render_stats(cards, index, broken)),
        _write_auto("Спорное", "Спорное", _render_conflicts()),
        _write_auto("Каталог", "Каталог", catalog),
    ]
    written += [_write_auto(title, title, body) for title, body in catalog_pages.items()]
    for path in written:
        print("записано:", path.relative_to(st.ROOT))
    import tmb_collect
    tmb_collect.build_all()
    import tmb_audioguides
    tmb_audioguides.run()
    import tmb_related
    tmb_related.run()
    import tmb_photo
    tmb_photo.build_years()
    tmb_photo.build_blocks()
    tmb_photo.build_map()
    import tmb_status
    tmb_status.build_lost_page()
    import tmb_buildings
    path = tmb_buildings.build_page()
    print("записано:", path.relative_to(st.ROOT))
    path = tmb_buildings.build_map_page()
    print("записано:", path.relative_to(st.ROOT))
    tmb_buildings.build_map()
    import tmb_mobgid
    tmb_mobgid.build_guide()
    path = tmb_mobgid.build_guide_page(tmb_mobgid.fetch(cache_only=True))
    print("записано:", path.relative_to(st.ROOT))
    return 0


def cmd_stats(args) -> int:
    cards = _all_cards()
    index = st.build_index(cards)
    broken = _link_report(cards, index)
    counts = _wanted_data(cards, index)
    print(f"карточек: {len(cards)}, ссылок: {sum(len(c.links()) for c in cards)}, "
          f"битых: {len(broken)}, красных целей: {len(counts)}")
    for ctype, n in collections.Counter(c.type for c in cards).most_common():
        print(f"  {n:>5}  {ctype}")
    return 0


# --- dups ---------------------------------------------------------------

# Классы объектов, которые рисуются на «Карте Тамбова» (`tmb_buildings.BUILDING_KINDS`).
MAP_KINDS = ("здание", "храм", "сооружение", "учреждение", "предприятие")

ADDR_SUFFIX_RE = re.compile(
    r"\s*\(\s*(?:улица|ул\.|переулок|проезд|бульвар|площадь|шоссе|набережная|"
    r"Кронштадтская|Советская|Комсомольская|Пролетарская)[^)]*\)\s*$")
# Номер снимка одного объекта: «Дом (…) — фото реестра ОКН 3» — та же сущность.
PHOTO_NUMBER_RE = re.compile(r"\s*[—–-]\s*фото реестра ОКН\s*\d+\s*$", re.I)


def _dup_core(title: str) -> str:
    """Имя без уточнения в скобках: «Жилой дом (Советская улица, 5)» → «Жилой дом»."""
    title = PHOTO_NUMBER_RE.sub("", title)
    return ADDR_SUFFIX_RE.sub("", title).strip().lower()


def _similar_cores(cores: set[str], cutoff: float) -> set[frozenset[str]]:
    """Пары ядер имён, у которых ratio >= cutoff.

    Сравниваются только уникальные ядра: сотни карточек «Жилой дом (адрес)»
    дают одно ядро. Отсечки по длине и по составу букв — те же верхние
    границы, что у difflib (real_quick_ratio, quick_ratio), только считается
    без создания SequenceMatcher на каждую пару; результат от этого не меняется.
    """
    found: set[frozenset[str]] = set()
    items = sorted(cores)
    counts = {item: collections.Counter(item) for item in items}
    for i, core_a in enumerate(items):
        ca = counts[core_a]
        for core_b in items[i + 1:]:
            cb = counts[core_b]
            total = len(core_a) + len(core_b)
            # M ≤ min(длин): ratio = 2·M/(la+lb) ≤ real_quick_ratio
            if 2 * min(len(core_a), len(core_b)) / total < cutoff:
                continue
            # M ≤ |общие буквы| (с учётом кратности): верхняя граница quick_ratio
            small, big = (ca, cb) if len(ca) <= len(cb) else (cb, ca)
            common = sum(min(n, big.get(ch, 0)) for ch, n in small.items())
            if 2 * common / total < cutoff:
                continue
            sm = difflib.SequenceMatcher(None, core_a, core_b)
            if sm.ratio() >= cutoff:
                found.add(frozenset((core_a, core_b)))
    return found


def cmd_dups(args) -> int:
    if getattr(args, "map", False):
        return cmd_dups_map(args)
    cards = _all_cards()
    by_type = collections.defaultdict(list)
    for card in cards:
        by_type[card.type].append(card.title)
    found = 0
    for ctype, titles in by_type.items():
        cores = {title: _dup_core(title) for title in titles}
        similar = _similar_cores(set(cores.values()), args.cutoff)
        for i, title_a in enumerate(titles):
            core_a = cores[title_a]
            for title_b in titles[i + 1:]:
                core_b = cores[title_b]
                # Разные адреса одного и того же «Жилой дом» — это не дубль.
                if core_a == core_b:
                    continue
                if frozenset((core_a, core_b)) in similar:
                    ratio = difflib.SequenceMatcher(None, core_a, core_b).ratio()
                    print(f"  похожи ({ratio:.2f}, {ctype}): «{title_a}» ~ «{title_b}»")
                    found += 1
    # одинаковый wikidata у разных карточек — верный признак дубля
    by_wd = collections.defaultdict(list)
    for card in cards:
        if card.front.get("wikidata"):
            by_wd[str(card.front["wikidata"])].append(card.title)
    for qid, titles in by_wd.items():
        if len(titles) > 1:
            print(f"  один wikidata {qid}: " + ", ".join(titles))
            found += 1
    print(f"похожих пар: {found}")
    return 1 if found and args.strict else 0


def _distance_m(a: tuple[float, float], b: tuple[float, float]) -> float:
    """Расстояние между двумя точками [широта, долгота] в метрах (гаверсинус)."""
    lat1, lon1 = a
    lat2, lon2 = b
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    h = (math.sin(dp / 2) ** 2
         + math.cos(math.radians(lat1)) * math.cos(math.radians(lat2)) * math.sin(dl / 2) ** 2)
    return 2 * 6371000 * math.asin(math.sqrt(h))


def _near_pairs(cards, limit_m: float) -> list[tuple[float, st.Card, st.Card]]:
    """Пары объектов карты, чьи точки ближе limit_m метров (по возрастанию)."""
    points: list[tuple[tuple[float, float], st.Card]] = []
    for card in cards:
        if card.type not in MAP_KINDS:
            continue
        coords = card.front.get("координаты")
        if isinstance(coords, (list, tuple)) and len(coords) == 2:
            try:
                points.append(((float(coords[0]), float(coords[1])), card))
            except (TypeError, ValueError):
                continue
    out: list[tuple[float, st.Card, st.Card]] = []
    for i in range(len(points)):
        pt_a, card_a = points[i]
        for j in range(i + 1, len(points)):
            dist = _distance_m(pt_a, points[j][0])
            if dist <= limit_m:
                out.append((dist, card_a, points[j][1]))
    out.sort(key=lambda item: item[0])
    return out


def cmd_dups_map(args) -> int:
    """`tmb dups --map`: пары объектов на карте, стоящие в одной точке (или рядом)."""
    pairs = _near_pairs(_all_cards(), args.near)
    for dist, a, b in pairs:
        same_place = "одна точка" if dist < 1 else f"{dist:.0f} м"
        print(f"  {same_place:>9} | {a.id} «{a.title}» ↔ {b.id} «{b.title}»")
    print(f"рядом на карте: {len(pairs)} (порог {args.near:g} м)")
    return 1 if pairs and args.strict else 0


# --- mentions (викификатор) ---------------------------------------------

def _names_for_mentions(cards, index):
    names = {}
    for card in cards:
        names[card.title] = card.title
        for alias in st._aliases(card.front):
            if len(alias) >= 5:
                names.setdefault(alias, card.title)
    # длинные имена раньше коротких: «Мозгалевский Евгений» съест «Мозгалевский»
    items = sorted(names.items(), key=lambda kv: -len(kv[0]))
    return items, names


def cmd_mentions(args) -> int:
    cards = _all_cards()
    index = st.build_index(cards)
    items, names = _names_for_mentions(cards, index)
    pattern = re.compile("|".join(re.escape(n) for n, _ in items))
    lookup = {st.title_key(n): t for n, t in items}
    report: list[tuple[str, str, int]] = []
    for card in cards:
        seen: set[str] = set()
        body = re.sub(r"\[\[[^\]]*\]\]", lambda m: " " * len(m.group(0)), card.body)
        for m in pattern.finditer(body):
            target = lookup[st.title_key(m.group(0))]
            if target == card.title or target in seen:
                continue
            if "\n" in body[max(0, m.start() - 0):m.end()]:
                continue
            seen.add(target)
            report.append((card.title, target, m.start(0)))
    by_card = collections.defaultdict(list)
    for src, target, _ in report:
        by_card[src].append(target)
    lines = ["| Карточка | Стоит сослаться на |", "| --- | --- |"]
    for src in sorted(by_card):
        links = ", ".join(f"[[{t}]]" for t in sorted(set(by_card[src]))[:8])
        lines.append(f"| [[{src}]] | {links} |")
    body = "\n".join(lines) if report else "Незалинкованных упоминаний не найдено."
    if report:
        _write_auto("Викификатор", "Викификатор", body)
    print(f"незалинкованных упоминаний: {len(report)} в {len(by_card)} карточках")
    for src in list(sorted(by_card, key=lambda s: -len(by_card[s])))[:args.show]:
        print(f"  {src}: " + ", ".join(sorted(set(by_card[src]))[:6]))
    if report:
        print("отчёт: данные/служебное/Викификатор.md")
    return 0


# --- разбор аргументов --------------------------------------------------

def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    cmd = argv[0] if argv else ""
    # Модули со своими подкомандами разбирают аргументы сами: argparse верхнего
    # уровня съел бы их флаги (--dry-run, --слаг, --файл).
    if cmd in ("streets", "rulers"):
        import tmb_enrich
        return tmb_enrich.cli(argv)
    if cmd == "telegram":
        import tmb_telegram
        return tmb_telegram.main(argv[1:])
    if cmd == "collect":
        import tmb_collect
        return tmb_collect.main(argv[1:])
    if cmd == "persons":
        import tmb_persons
        return tmb_persons.main(argv[1:])
    if cmd == "related":
        import tmb_related
        return tmb_related.main(argv[1:])
    if cmd == "pastvu":
        import tmb_pastvu
        return tmb_pastvu.main(argv[1:])
    if cmd == "okn-city":
        import tmb_okncity
        return tmb_okncity.main(argv[1:])
    if cmd == "tambweb":
        import tmb_tambweb
        return tmb_tambweb.main(argv[1:])
    if cmd == "buildings":
        import tmb_buildings
        return tmb_buildings.main(argv[1:])
    if cmd == "artefact":
        import tmb_artefact
        return tmb_artefact.main(argv[1:])
    if cmd == "mobgid":
        import tmb_mobgid
        return tmb_mobgid.main(argv[1:])
    if cmd == "audioguides":
        import tmb_audioguides
        return tmb_audioguides.main(argv[1:])
    if cmd == "photo":
        import tmb_photo
        return tmb_photo.main(argv[1:])
    if cmd == "status":
        import tmb_status
        return tmb_status.cli(argv[1:])
    if cmd == "coords":
        import tmb_coords
        return tmb_coords.main(argv[1:])
    if cmd == "fill":
        import tmb_fill
        return tmb_fill.main(argv[1:])
    if cmd == "import":
        import tmb_import
        return tmb_import.cli(argv[1:])
    if cmd in ("src", "ocr", "chunks", "claim"):
        import tmb_claims
        return tmb_claims.cli(cmd, argv[1:])
    if cmd == "site":
        import tmb_site
        return tmb_site.cli(argv[1:])

    parser = argparse.ArgumentParser(prog="tmb", description="Вики по истории Тамбова")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("validate", help="проверить frontmatter и имена")
    p.set_defaults(func=cmd_validate)

    p = sub.add_parser("links", help="битые викиссылки")
    p.add_argument("--show", type=int, default=40)
    p.set_defaults(func=cmd_links)

    p = sub.add_parser("wanted", help="красные ссылки → служебное/Нужные страницы.md")
    p.add_argument("--show", type=int, default=20)
    p.set_defaults(func=cmd_wanted)

    p = sub.add_parser("gen", help="пересобрать служебное/*")
    p.set_defaults(func=cmd_gen)

    p = sub.add_parser("stats", help="счётчики")
    p.set_defaults(func=cmd_stats)

    p = sub.add_parser("dups", help="похожие названия и общие wikidata")
    p.add_argument("--cutoff", type=float, default=0.87)
    p.add_argument("--strict", action="store_true")
    p.add_argument("--map", action="store_true",
                   help="вместо имён сравнивать точки на карте (по координатам)")
    p.add_argument("--near", type=float, default=25.0,
                   help="порог близости на карте в метрах (для --map), по умолчанию 25")
    p.set_defaults(func=cmd_dups)

    p = sub.add_parser("mentions", help="найти незалинкованные упоминания")
    p.add_argument("--show", type=int, default=15)
    p.set_defaults(func=cmd_mentions)

    # Команды, которые разбирают аргументы в своих модулях (см. выше).
    for name, help_text in (("related", "секция «Связанное» из frontmatter"),
                            ("pastvu", "ссылки на старые фото рядом (PastVu)"),
                            ("okn-city", "реестр ОКН города Тамбова: справки и фото"),
                            ("tambweb", "Тамбовская энциклопедия (tambweb.ru): скан и сверка"),
                            ("buildings", "статистика по зданиям: фото, описание, ссылки"),
                            ("artefact", "аудиогид выставки «Купеческий квартал» (Артефакт)"),
                            ("mobgid", "аудиогид «Мобильный гид» администрации города (WAV)"),
                            ("audioguides", "аудиогиды: теги источников и сводная таблица"),
                            ("telegram", "фото из публичной ленты Telegram-канала"),
                            ("photo", "фотографии: карточки, импорт, карта"),
                            ("status", "сохранность зданий: отчёт об утрате и запись статуса"),
                            ("coords", "сверка координат с OSM по адресам: отчёт"),
                            ("streets", "карточки улиц из адресов и ссылки на них"),
                            ("rulers", "правители губернии и епископы из статей Википедии"),
                            ("collect", "сводные таблицы-сборники (должности, хронология)"),
                            ("persons", "классификация персон: века и сферы занятий (теги)"),
                            ("fill", "шаблонный лид из полей карточки"),
                            ("import", "засев из открытых баз"),
                            ("src", "реестр источников"),
                            ("ocr", "PDF → текст по страницам"),
                            ("chunks", "нарезка текста для LLM"),
                            ("claim", "утверждения из источников"),
                            ("site", "сборка сайта")):
        sub.add_parser(name, help=help_text, add_help=False)

    args = parser.parse_args(argv)
    if not hasattr(args, "func"):
        print(f"у команды «{args.cmd}» свои флаги: tmb {args.cmd} --help")
        return 0
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())

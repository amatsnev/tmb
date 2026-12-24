#!/usr/bin/env python3
"""Статистика по зданиям — `tmb buildings`.

Печатает сводку по карточкам класса «здание» и пишет служебную страницу
«Здания — статистика» (её же обновляет `tmb gen`):

  фото — карточка-фотография с файлом, поле `фото` (Викисклад), только ссылки
         PastVu («Фотографии рядом»), без фото вовсе — и список тех, что без;
  описание — откуда текст: раздел «Реестр ОКН», «Из Википедии», шаблонный лид;
  ссылки и ключи — окн, категория охраны, координаты, Викиданные, Викисклад,
         wikipedia, аудиогид («Артефакт» и «Мобильный гид»), улицы, владельцы, автор,
         стиль, датировка, документ;
  охрана и статус — категория охраны и сохранность;
  источники — по сноскам (кто цитируется) и по полю `источник`;
  улицы — где зданий больше всего.

  Ещё пишет данные и страницу «Карта Тамбова»: объекты с координатами (здание,
  храм, сооружение, учреждение, предприятие) и признаком «есть фото» —
  `site/static/tmb/building-map.json` для компонента CityMap (на одной карте со
  слоями снимков из `photo-map.json`, см. tools/tmb_photo.py).

  tmb buildings             — напечатать сводку
  tmb buildings --dry-run   — то же плюс что записала бы страница, не записывая
"""
from __future__ import annotations

import argparse
import collections
import json
import re
import statistics
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import tmb_store as st  # noqa: E402

AUTO_NOTE = "<!-- tmb:auto — собрано `tmb gen`, руками не править -->"
PAGE = "Здания — статистика"
MAP_PAGE = "Карта Тамбова"
NAME_RE = re.compile(r"\[\[([^\]|#]+)")
# Классы, которые считаем объектами на карте «Карта Тамбова» (у всех есть координаты).
BUILDING_KINDS = ("здание", "храм", "сооружение", "учреждение", "предприятие")

# Расшифровка `категория_охраны` (так её подписывает поле `охрана_текстом`).
CATEGORY_HINT = {
    "Ф": "федерального значения",
    "Р": "регионального значения",
    "В": "выявленный объект",
    "М": "местного (муниципального) значения",
    "Ц": "исторически ценный градоформирующий объект",
    "Н": "обладает признаками объекта культурного наследия",
}
CATEGORY_ORDER = ["Ф", "Р", "В", "М", "Ц", "Н"]
STATUS_ORDER = ["существует", "руинировано", "аварийное", "пострадало",
                "перестроено", "утрачено", "строится", "неизвестно"]

# Внешние ключи и связи: поле → как назвать в таблице.
KEY_FIELDS = [
    ("окн", "номер ОКН (ЕГРКН)"),
    ("категория_охраны", "категория охраны"),
    ("координаты", "координаты"),
    ("wikidata", "Викиданные"),
    ("wikipedia", "статья Википедии"),
    ("commons", "категория Викисклада"),
    ("аудиогид", "аудиогид («Артефакт», «Мобильный гид»)"),
    ("фото", "фото в карточке (Викисклад)"),
    ("улицы", "улица (поле `улицы`)"),
    ("документ", "документ охраны"),
    ("датировка_текстом", "датировка текстом"),
    ("год", "год постройки"),
    ("владельцы", "владельцы"),
    ("стиль", "стиль"),
    ("автор", "автор проекта"),
]

# Разделы-описания в теле: заголовок → как подписать.
DESC_SECTIONS = {
    "## Реестр ОКН": "раздел «Реестр ОКН» (city.tambov.gov.ru/okn)",
    "## Из Википедии": "раздел «Из Википедии»",
    "## Соборы.ру": "раздел «Соборы.ру»",
}


def _pct(part: int, total: int) -> str:
    return f"{part * 100 / max(total, 1):.0f}%"


def _table(header: list[str], rows: list[list]) -> list[str]:
    out = ["| " + " | ".join(header) + " |",
           "| " + " | ".join("---" for _ in header) + " |"]
    out += ["| " + " | ".join(str(x) for x in row) + " |" for row in rows]
    out.append("")
    return out


def photo_targets(cards: list[st.Card], index: dict) -> dict[str, list[st.Card]]:
    """{название карточки: [карточки-фотографии]} по полю `изображает`."""
    out: dict[str, list[st.Card]] = collections.defaultdict(list)
    for photo in cards:
        if photo.type != "фотография":
            continue
        for value in photo.front.get("изображает") or []:
            for m in NAME_RE.finditer(str(value)):
                card = st.resolve(m.group(1).strip(), index)
                if card is not None:
                    out[card.title].append(photo)
    return out


def _authors(card: st.Card) -> bool:
    return bool(card.front.get("автор_проекта") or card.front.get("автор_текстом")
                or card.front.get("архитектор"))


def _sources_from_footnotes(body: str) -> set[str]:
    """Викиссылки из определений сносок — откуда взяты факты карточки."""
    names: set[str] = set()
    for _label, text in st.footnote_defs(body):
        for m in st.WIKILINK_RE.finditer(text):
            names.add(m.group(1).strip())
    return names


def photo_state(card: st.Card, own: list[st.Card]) -> dict:
    """Признаки снимков у карточки: свои фотографии, поле `фото`, PastVu, картинка в теле.

    Одни и те же признаки идут и в статистику «Здания — статистика», и в фильтр
    «с фото / без фото» на странице «Карта Тамбова».
    """
    front, body = card.front, card.body
    has_card_file = any(p.front.get("файл") for p in own)
    has_field = bool(front.get("фото"))
    has_pastvu = "tmb:auto:pastvu" in body
    has_inline = bool(st.IMAGE_LINE_RE.search(body))
    return {
        "own": own,
        "card_file": has_card_file,
        "field": has_field,
        "pastvu": has_pastvu,
        "inline": has_inline,
        "any": has_card_file or has_field or has_pastvu or has_inline,
    }


def collect() -> dict:
    cards = st.iter_cards()
    index = st.build_index(cards)
    buildings = [c for c in cards if c.type == "здание"]
    shots = photo_targets(cards, index)
    total = len(buildings)

    s: dict = {"total": total, "cards": buildings}
    counts = collections.Counter()
    categories: collections.Counter[str] = collections.Counter()
    statuses: collections.Counter[str] = collections.Counter()
    keys: collections.Counter[str] = collections.Counter()
    sections: collections.Counter[str] = collections.Counter()
    footnote_sources: collections.Counter[str] = collections.Counter()
    photo_sources: collections.Counter[str] = collections.Counter()
    photo_source_buildings: dict[str, set[str]] = collections.defaultdict(set)
    streets: collections.Counter[str] = collections.Counter()
    bodies: list[int] = []
    no_photo: list[st.Card] = []
    shots_total = 0

    for card in buildings:
        front, body = card.front, card.body
        own = shots.get(card.title, [])
        state = photo_state(card, own)
        has_card_photo = state["card_file"]
        has_field_photo = state["field"]
        has_pastvu = state["pastvu"]
        any_photo = state["any"]
        counts["card_photo"] += bool(own)
        counts["card_photo_file"] += has_card_photo
        counts["field_photo"] += has_field_photo
        counts["pastvu"] += has_pastvu
        counts["pastvu_only"] += has_pastvu and not own and not has_field_photo
        counts["any_photo"] += any_photo
        counts["no_photo"] += not any_photo
        shots_total += len(own)
        if not any_photo:
            no_photo.append(card)
        for p in own:
            src = "—"
            for m in NAME_RE.finditer(str(p.front.get("источник_фото") or "")):
                src = m.group(1).strip()
                break
            photo_sources[src] += 1
            photo_source_buildings[src].add(card.title)

        for header, label in DESC_SECTIONS.items():
            if header in body:
                sections[label] += 1
        counts["templ_lead"] += "<!-- tmb:lead -->" in body
        counts["wiki_lead"] += "## Из Википедии" in body
        has_desc = any(header in body for header in DESC_SECTIONS)
        counts["has_desc"] += has_desc
        counts["templ_only"] += ("<!-- tmb:lead -->" in body) and not has_desc
        bodies.append(len(body))
        counts["big"] += len(body) >= 400
        counts["footnotes"] += len(st.footnote_defs(body))
        srcs = _sources_from_footnotes(body)
        for name in srcs:
            footnote_sources[name] += 1
        counts["multi_src"] += len(srcs) >= 2

        categories[str(front.get("категория_охраны") or "")] += 1
        statuses[str(front.get("статус") or "")] += 1

        for field, _label in KEY_FIELDS:
            present = _authors(card) if field == "автор" else bool(front.get(field))
            keys[field] += bool(present)
        for value in front.get("улицы") or []:
            for m in NAME_RE.finditer(str(value)):
                streets[m.group(1).strip()] += 1

    s.update({
        "counts": counts,
        "categories": categories,
        "statuses": statuses,
        "keys": keys,
        "sections": sections,
        "footnote_sources": footnote_sources,
        "photo_sources": photo_sources,
        "photo_source_buildings": {k: len(v) for k, v in photo_source_buildings.items()},
        "streets": streets,
        "shots_total": shots_total,
        "no_photo": sorted(no_photo, key=lambda c: c.title),
        "mean_body": round(statistics.mean(bodies)) if bodies else 0,
        "median_body": round(statistics.median(bodies)) if bodies else 0,
    })
    return s


def render(s: dict) -> list[str]:
    total = s["total"]
    c = s["counts"]
    out: list[str] = [
        f"{total} карточек зданий: объекты культурного наследия, выявленные и исторически "
        "ценные объекты Тамбова. Ниже — чем они наполнены: снимки, откуда описание, "
        "внешние ключи и ссылки, охрана и статус, источники, улицы. Собрано `tmb buildings`; "
        "сводка по всему дереву — в [[Статистика|Статистике]].",
        "",
        "## Фото",
        "",
    ]
    out += _table(["Что со снимком", "Зданий", "Доля"], [
        ["карточка-фотография, файл у нас", c["card_photo"], _pct(c["card_photo"], total)],
        ["поле `фото` — Викисклад, прямо в карточке", c["field_photo"], _pct(c["field_photo"], total)],
        ["только ссылки PastVu («Фотографии рядом»)", c["pastvu_only"], _pct(c["pastvu_only"], total)],
        ["**с каким-либо снимком**", f"**{c['any_photo']}**", _pct(c["any_photo"], total)],
        ["**без фото**", f"**{c['no_photo']}**", _pct(c["no_photo"], total)],
    ])
    out.append(f"Снимков в карточках-фотографиях зданий: **{s['shots_total']}** "
               f"(у {c['card_photo']} зданий).")
    out.append("")
    if s["photo_sources"]:
        out += _table(["Источник снимков", "Снимков", "Зданий"], [
            [f"[[{src}]]" if src != "—" else "—",
             n, s["photo_source_buildings"].get(src, 0)]
            for src, n in s["photo_sources"].most_common()
        ])
    out += ["## Описание", ""]
    rows = [[label, n, _pct(n, total)] for label, n in s["sections"].most_common()]
    rows.append(["**есть текст-описание**", f"**{c['has_desc']}**", _pct(c["has_desc"], total)])
    rows.append(["только шаблонный лид из полей карточки", c["templ_only"],
                 _pct(c["templ_only"], total)])
    rows.append(["**без текста-описания вовсе**", f"**{total - c['has_desc']}**",
                 _pct(total - c["has_desc"], total)])
    out += _table(["Откуда текст", "Зданий", "Доля"], rows)
    out += [
        f"Тело карточки: в среднем **{s['mean_body']}** знаков (медиана {s['median_body']}), "
        f"≥400 знаков — у **{c['big']}**; сносок — **{c['footnotes']}** "
        f"(в среднем {c['footnotes'] // max(total, 1)} на карточку); "
        f"с двумя и более разными источниками — **{c['multi_src']}**.",
        "",
        "## Ссылки и ключи",
        "",
    ]
    out += _table(["Поле", "Есть", "Доля"], [
        [f"`{field}` — {label}", s["keys"][field], _pct(s["keys"][field], total)]
        for field, label in KEY_FIELDS
    ])
    out += ["## Охрана и статус", "", "### Категория охраны", ""]
    cat_rows = []
    for code in CATEGORY_ORDER:
        if s["categories"].get(code):
            cat_rows.append([code, CATEGORY_HINT.get(code, ""), s["categories"][code]])
    rest = sum(n for code, n in s["categories"].items() if code not in CATEGORY_HINT)
    if rest:
        cat_rows.append(["—", "категория не указана", rest])
    out += _table(["Код", "Что значит", "Зданий"], cat_rows)
    out += ["### Сохранность (поле `статус`)", ""]
    stat_rows = [[name, s["statuses"].get(name, 0)] for name in STATUS_ORDER
                 if s["statuses"].get(name)]
    unset = s["statuses"].get("", 0)
    if unset:
        stat_rows.append(["не указан", unset])
    out += _table(["Статус", "Зданий"], stat_rows)
    out.append("Утраченные и повреждённые по десятилетиям — [[Утраченные здания]].")
    out.append("")
    out += ["## Источники", "", "По сноскам в карточках:", ""]
    out += _table(["Источник", "Зданий"], [
        [f"[[{name}]]", n] for name, n in s["footnote_sources"].most_common(12)
    ])
    field_src = collections.Counter(
        str(card.front.get("источник") or "—") for card in s["cards"])
    out += ["По полю `источник`:", ""]
    out += _table(["Источник", "Зданий"], [
        [name if name == "—" else name, n] for name, n in field_src.most_common(6)
    ])
    out += ["## Улицы", "", "Больше всего зданий:", ""]
    out += _table(["Улица", "Зданий"], [
        [f"[[{name}]]", n] for name, n in s["streets"].most_common(15)
    ])
    if s["no_photo"]:
        out += [f"## Без фото ({len(s['no_photo'])})", "",
                "Карточки, у которых нет ни снимка в карточке, ни ссылок PastVu:", ""]
        out += [f"- [[{card.title}]]" for card in s["no_photo"]]
        out.append("")
    return out


def _write_service(name: str, title: str, body: str, extra: dict | None = None) -> Path:
    path = st.DATA / "служебное" / (name + ".md")
    path.parent.mkdir(parents=True, exist_ok=True)
    front = {"type": "список", "aliases": [], "tags": ["служебное"]}
    front.update(extra or {})
    text = (st.dump_front(front) + "\n" + AUTO_NOTE + "\n\n# " + title + "\n\n"
            + body.strip() + "\n")
    path.write_text(text, encoding="utf-8")
    return path


def build_page(dry_run: bool = False) -> Path:
    """Служебная страница «Здания — статистика» в данные/служебное/."""
    body = "\n".join(render(collect()))
    path = st.DATA / "служебное" / (PAGE + ".md")
    if dry_run:
        return path
    return _write_service(PAGE, PAGE, body)


# --- карта Тамбова (building-map.json) и страница «Карта Тамбова» ----------

def _coords(value) -> tuple[float, float] | None:
    if isinstance(value, (list, tuple)) and len(value) == 2:
        try:
            return round(float(value[0]), 6), round(float(value[1]), 6)
        except (TypeError, ValueError):
            return None
    return None


def _url_path(rel: str) -> str:
    """Путь файла от `данные/` к URL сайта (та же нормализация, что у Quartz)."""
    parts = []
    for segment in rel.replace("\\", "/").split("/"):
        parts.append(segment.replace(" ", "-").replace("&", "-and-")
                     .replace("%", "-percent").replace("?", "").replace("#", ""))
    return "/".join(parts)


def _thumb_url(own: list[st.Card], front: dict) -> str | None:
    """Миниатюра для попапа: файл своей фотокарточки, иначе поле `фото` (Викисклад)."""
    for photo in own:
        rel = str(photo.front.get("файл") or "").strip()
        if rel:
            return _url_path(f"фотографии/{rel}")
    url = str(front.get("фото") or "").strip()
    if not url.startswith(("http://", "https://")):
        return None
    # Special:FilePath у Викисклада отдаёт уменьшенную копию через ?width=
    if "/Special:FilePath/" in url and "?" not in url:
        url += "?width=320"
    return url


def map_entries(cards: list[st.Card] | None = None) -> tuple[list[dict], dict]:
    """Объекты для карты Тамбова (`building-map.json`) и счётчики по ним."""
    cards = list(cards) if cards is not None else st.iter_cards()
    index = st.build_index(cards)
    shots = photo_targets(cards, index)
    entries: list[dict] = []
    stats: dict[str, int] = collections.Counter()
    for card in cards:
        if card.type not in BUILDING_KINDS:
            continue
        stats["cards"] += 1
        front = card.front
        coords = _coords(front.get("координаты"))
        if not coords:
            continue
        own = shots.get(card.title, [])
        state = photo_state(card, own)
        entry: dict = {
            "id": card.id or "",
            "title": card.title,
            "kind": card.type,
            "lat": coords[0],
            "lon": coords[1],
            "photo": bool(state["any"]),
        }
        for key, value in (
            ("addr", str(front.get("адрес") or "").strip()),
            ("date", str(front.get("год") or front.get("датировка_текстом") or "").strip()),
            ("status", str(front.get("статус") or "").strip()),
            ("thumb", _thumb_url(own, front)),
        ):
            if value:
                entry[key] = value
        if own:
            entry["shots"] = len(own)
        entries.append(entry)
        stats["total"] += 1
        stats["photo"] += bool(state["any"])
        stats["no_photo"] += not state["any"]
        stats[f"kind:{card.type}"] += 1
        stats[f"kind_photo:{card.type}"] += bool(state["any"])
    entries.sort(key=lambda e: e["title"])
    stats["no_coords"] = stats["cards"] - stats["total"]
    return entries, dict(stats)


def build_map(dry_run: bool = False) -> int:
    """`site/static/tmb/building-map.json`: объекты для страницы «Карта Тамбова»."""
    entries, stats = map_entries()
    payload = {
        "center": [52.7167, 41.4528],
        "zoom": 13,
        "buildings": entries,
        "generated": st.today(),
    }
    target = st.ROOT / "site" / "static" / "tmb" / "building-map.json"
    if dry_run:
        print(f"building-map.json: объектов {len(entries)} (не записано)")
        return 0
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    print(f"building-map.json: объектов {len(entries)} (с фото {stats.get('photo', 0)}, "
          f"без фото {stats.get('no_photo', 0)}) → {target.relative_to(st.ROOT)}")
    return 0


def _render_map_page(stats: dict, photo: dict | None = None) -> str:
    kinds = ", ".join(
        f"{kind} — {stats[f'kind:{kind}']} (с фото {stats.get(f'kind_photo:{kind}', 0)})"
        for kind in BUILDING_KINDS if stats.get(f"kind:{kind}")
    )
    total = stats.get("total", 0)
    with_photo = stats.get("photo", 0)
    no_photo = stats.get("no_photo", 0)
    return (
        "Большая карта Тамбова: объекты города (здание, храм, сооружение, учреждение, "
        "предприятие) и старые снимки на одной карте. Слои переключаются чекбоксами, "
        "годы — двумя ползунками.\n\n"
        "- «объекты» — точка — объект с координатами из карточки, фильтр «Объекты»: "
        "**все** → **с фото** → **без фото**. «Есть фото» — снимок в карточке "
        "(фотокарточка с файлом, поле `фото` с Викисклада, ссылки PastVu или картинка "
        "в теле) — те же признаки, что считает [[Здания — статистика]]. Утраченные и "
        "повреждённые показаны серым маркером.\n"
        "- «наши фото» — точки съёмки карточек-фотографий, подпись — год из карточки.\n"
        "- «PastVu» — снимки открытого проекта [PastVu](https://pastvu.com/), которые "
        "лежат там (у нас — только ссылки).\n"
        "- «утраченные здания» — что и когда исчезло: год утраты и причина.\n\n"
        "Строка «Подложка» переключает саму карту: **Яндекс** (схема с POI и "
        "магазинами) или **OSM** (Leaflet, стандартные тайлы openstreetmap.org).\n\n"
        f"На карте: **{total}** объектов — с фото **{with_photo}**, без фото **{no_photo}**. "
        f"По классам: {kinds}. Без координат — **{stats.get('no_coords', 0)}** карточек "
        "этих классов.\n\n"
        + (
            f"Наших снимков: **{photo['photos']}** точек съёмки (карточек-фотографий "
            f"{photo['cards']}), слой PastVu — **{photo['pastvu']}**, утраченных "
            f"зданий — **{photo['lost']}**.\n\n"
            if photo
            else ""
        )
        + "Добавить снимок: `tmb photo add` (свои сканы) или `tmb photo commons` "
        "(Викисклад); что не хватает — `tmb photo check`. Списки: "
        "[[Фотографии по годам]], [[Фото — кандидаты]], [[Утраченные здания]]. "
        "Данные карты — `site/static/tmb/building-map.json` и "
        "`site/static/tmb/photo-map.json`, их пересобирает `tmb gen`."
    )


def build_map_page(dry_run: bool = False) -> Path:
    """Служебная страница «Карта Тамбова»: карту рисует компонент CityMap."""
    _, stats = map_entries()
    import tmb_photo

    path = st.DATA / "служебное" / (MAP_PAGE + ".md")
    if dry_run:
        return path
    return _write_service(MAP_PAGE, "Карта Тамбова",
                          _render_map_page(stats, tmb_photo.map_counts()),
                          {"карта": True})


def report(s: dict) -> None:
    total = s["total"]
    c = s["counts"]
    print(f"зданий: {total}")
    print(f"  фото: с карточкой-фотографией {c['card_photo']} ({s['shots_total']} снимков), "
          f"поле «фото» {c['field_photo']}, только PastVu {c['pastvu_only']}")
    print(f"  с каким-либо снимком: {c['any_photo']} ({_pct(c['any_photo'], total)}), "
          f"без фото: {c['no_photo']} ({_pct(c['no_photo'], total)})")
    print("  описание: " + ", ".join(f"{label} {n}" for label, n in s["sections"].most_common()))
    print(f"  шаблонный лид: {c['templ_lead']}, без описания: {total - c['has_desc']}, "
          f"тело в среднем {s['mean_body']} знаков, сносок {c['footnotes']}")
    print("  ключи: " + ", ".join(f"{field} {s['keys'][field]}" for field, _ in KEY_FIELDS))
    print("  категории: " + ", ".join(f"{k or '—'} {v}" for k, v in s["categories"].most_common()))
    print("  статус: " + ", ".join(f"{k or '—'} {v}" for k, v in s["statuses"].most_common()))
    print("  источники по сноскам: " + ", ".join(
        f"{name} {n}" for name, n in s["footnote_sources"].most_common(5)))
    print("  улицы: " + ", ".join(f"{name} {n}" for name, n in s["streets"].most_common(5)))


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="tmb buildings",
                                     description="Статистика по зданиям: фото, описание, ссылки")
    parser.add_argument("--dry-run", action="store_true",
                        help="не писать страницу, только посчитать")
    args = parser.parse_args(argv)
    stats = collect()
    report(stats)
    path = build_page(args.dry_run)
    if args.dry_run:
        print(f"страница не записана: {path.relative_to(st.ROOT)}")
    else:
        print(f"страница: {path.relative_to(st.ROOT)}")
    build_map(args.dry_run)
    path = build_map_page(args.dry_run)
    if args.dry_run:
        print(f"страница не записана: {path.relative_to(st.ROOT)}")
    else:
        print(f"страница: {path.relative_to(st.ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

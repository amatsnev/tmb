#!/usr/bin/env python3
"""Аудиогид с портала «Артефакт» — `tmb artefact`.

Виртуальная выставка Центральной городской библиотеки Тамбова «Купеческий квартал:
голоса торговых улиц» (`ar.culture.ru/ru/exhibition/kupecheskiy-kvartal-golosa-torgovyh-ulic`)
состоит из 11 экспонатов — домов и улиц старого Тамбова, у каждого свой аудиогид.
Команда забирает каталог выставки через API портала, сопоставляет экспонаты с нашими
карточками и пишет в карточки поле `аудиогид` — список ссылок на страницы экспонатов.

Как устроен сайт (проверено запросами):
  HTML страницы выставки несёт id проекта (`data-project`), каталог отдаёт
  `/ru/facets/v2/Subject?project=<id>`, подробности экспоната — `/api/v2/Subject/<id>`
  (в них `audio` — идентификатор аудиогида, `lead` — первый абзац с адресом);
  страница экспоната для человека — `https://ar.culture.ru/ru/subject/<slug>`.

Кэш (в git не попадает): `raw/импорт/artefact/`
  выставка.json        — карточка выставки (каталог экспонатов)
  экспонат-<slug>.json — подробности экспоната

Сопоставление — руками (EXHIBIT_CARDS): экспонат назван по дому или улице, а наша
карточка — по объекту культурного наследия, автоматически их не свести. Что не
сопоставлено (у нас нет карточки) — печатается отдельным списком.

  tmb artefact             — показать экспонаты, аудиогид и куда они ложатся
  tmb artefact --fetch     — перекачать кэш заново
  tmb artefact --apply     — записать поле `аудиогид` в карточки
  tmb artefact --apply --dry-run — показать, что было бы записано
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import urllib.parse
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import tmb_store as st  # noqa: E402

SITE = "https://ar.culture.ru"
UA = {"User-Agent": "Mozilla/5.0 (compatible; tmb-wiki/0.1; Tambov history wiki)",
      "Accept": "*/*"}
CACHE = st.RAW / "импорт" / "artefact"
TIMEOUT = 60

EXHIBITION_SLUG = "kupecheskiy-kvartal-golosa-torgovyh-ulic"
EXHIBITION_TITLE = "Купеческий квартал: голоса торговых улиц"
SUBJECT_URL = SITE + "/ru/subject/"        # + slug экспоната

# Экспонат → наши карточки (проверено глазами по текстам и снимкам, 2026-12-23).
# Ключ — слаг экспоната на «Артефакте», значение — названия карточек.
EXHIBIT_CARDS: dict[str, tuple[str, ...]] = {
    "gostinica-slavyanskaya": (
        "Доходный дом купца А.И. Толмачёва (Здание гостиницы «Славянская»)",
    ),                                     # Коммунальная, 20 / Носовская, 5
    "magazin-vinohodova": (
        "Доходный дом купца М.В. Асеева",
    ),                                     # угол Коммунальная, 21 / Носовская, 7 (таблички на снимке)
    "bratya-tolmachevy": (
        "Городская усадьба купцов А.Ф. и С.Ф. Толмачёвых",
    ),                                     # Коммунальная, 13
    "aptekarskiy-magazin-lana": (
        "Доходный дом купца А.И. Толмачёва",
    ),                                     # Коммунальная, 18 — в тексте карточки магазин Лана
    "ul-kommunalnaya-d-no-14-16": (
        "Дом жилой с магазином",           # Коммунальная, 14
        "Доходный дом купца С.М. Патутина",  # Коммунальная, 16
    ),
    "magazin-voshod--ul-kommunalnaya-d-17": (
        "Жилой дом с магазином купца А.Ф. Патутина",   # Коммунальная, 17
    ),
    "dom-kupca-shorshorova": (
        "Здание Торгового дома «Шоршоров и С-я» и гостиницы «Европейская»",
    ),                                     # Коммунальная, 10 / Карла Маркса, 142
    "ulica-nosovskaya-chetnaya-storona": ("Носовская улица",),
    "ulica-nosovskaya-nechetnaya-storona": ("Носовская улица",),
    "ulica-gimnazicheskaya-obshchiy-obzor": ("Коммунальная улица",),
    # "usadba-kupca-isaeva" — карточки нет: усадьба Исаева, улица Карла Маркса, 148
}

# Спорное сопоставление и пропуски — печатаются в отчёте.
NOTES = {
    "magazin-vinohodova":
        "в тексте экспоната угол Коммунальной 21 и Носовской 9, а таблички на доме — "
        "«Носовская 7» и «Коммунальная 21»: это угловой дом (карточка Асеева); "
        "Носовская 9 — следующее здание по улице",
    "usadba-kupca-isaeva":
        "карточки нет: усадьба купца В.А. Исаева, улица Карла Маркса, 148 (1-я Долевая)",
}


# --- сеть и кэш ---------------------------------------------------------

def _get(path: str) -> bytes:
    url = path if path.startswith("http") else SITE + path
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
        return resp.read()


def _get_json(path: str) -> dict:
    return json.loads(_get(path))


def exhibition_id(slug: str = EXHIBITION_SLUG) -> str:
    """id проекта «Артефакта» из HTML страницы выставки (data-project)."""
    page = _get("/ru/exhibition/" + slug).decode("utf-8", "replace")
    m = re.search(r'data-project="([0-9a-f]{24})"', page)
    if not m:
        raise RuntimeError("на странице выставки нет data-project — вёрстка портала изменилась?")
    return m.group(1)


def _cache_paths() -> tuple[Path, Path]:
    return CACHE / "выставка.json", CACHE / "экспонат-"


def fetch(refresh: bool = False) -> dict:
    """Каталог выставки с подробностями экспонатов; кэш в raw/импорт/artefact/."""
    listing_path, detail_prefix = _cache_paths()
    CACHE.mkdir(parents=True, exist_ok=True)
    if listing_path.exists() and not refresh:
        exhibition = json.loads(listing_path.read_text(encoding="utf-8"))
    else:
        project = exhibition_id()
        query = urllib.parse.urlencode({"project": project, "limit": 50})
        listing = _get_json("/ru/facets/v2/Subject?" + query)
        exhibition = {
            "id": project,
            "slug": EXHIBITION_SLUG,
            "title": EXHIBITION_TITLE,
            "url": f"{SITE}/ru/exhibition/{EXHIBITION_SLUG}",
            "subjects": [],
        }
        for item in listing.get("data") or []:
            exhibition["subjects"].append({
                "id": item["_id"],
                "slug": item.get("slug") or "",
                "title": (item.get("title") or {}).get("ru") or "",
                "audio": bool(item.get("audio")),
            })
        listing_path.write_text(json.dumps(exhibition, ensure_ascii=False, indent=1),
                                encoding="utf-8")
    for subj in exhibition["subjects"]:
        detail_path = Path(str(detail_prefix) + subj["slug"] + ".json")
        if detail_path.exists() and not refresh:
            detail = json.loads(detail_path.read_text(encoding="utf-8"))
        else:
            detail = _get_json("/api/v2/Subject/" + subj["id"])["data"]
            detail_path.write_text(json.dumps(detail, ensure_ascii=False, indent=1),
                                   encoding="utf-8")
        subj["lead"] = _plain((detail.get("lead") or {}).get("ru") or "")
        subj["audio"] = bool(detail.get("audio"))
        subj["url"] = SUBJECT_URL + subj["slug"]
    return exhibition


def _plain(html_text: str) -> str:
    """HTML абзаца → строка без разметки."""
    text = re.sub(r"<[^>]+>", " ", html_text)
    text = text.replace("&nbsp;", " ").replace("&laquo;", "«").replace("&raquo;", "»")
    text = text.replace("&mdash;", "—").replace("&amp;", "&")
    return re.sub(r"\s+", " ", text).strip()


# --- карточки -----------------------------------------------------------

def _urls(value) -> list[str]:
    """Поле `аудиогид` — список ссылок (одиночную строку тоже понимаем)."""
    if isinstance(value, str):
        return [value] if value else []
    return [str(v) for v in value or [] if str(v).strip()]


def plan(exhibition: dict, index: dict) -> tuple[list[dict], list[dict]]:
    """Разложить экспонаты по карточкам: (сопоставленные, без карточки)."""
    rows, orphan = [], []
    for subj in exhibition["subjects"]:
        titles = EXHIBIT_CARDS.get(subj["slug"], ())
        cards = []
        for title in titles:
            card = index.get(st.title_key(title))
            if card is None:
                raise KeyError(f"карточка «{title}» не найдена (экспонат {subj['slug']})")
            cards.append(card)
        row = {"subject": subj, "cards": cards, "note": NOTES.get(subj["slug"], "")}
        (rows if cards else orphan).append(row)
    return rows, orphan


def desired_urls(rows: list[dict], index: dict) -> dict[str, list[str]]:
    """{название карточки: ссылки на экспонаты} — в порядке каталога выставки."""
    out: dict[str, list[str]] = {}
    for row in rows:
        for card in row["cards"]:
            urls = out.setdefault(card.title, [])
            if row["subject"]["url"] not in urls:
                urls.append(row["subject"]["url"])
    return out


def report(exhibition: dict, rows: list[dict], orphan: list[dict]) -> list[str]:
    lines = [f"Выставка «{exhibition['title']}» — {len(exhibition['subjects'])} экспонатов "
             f"({exhibition['url']})", ""]
    with_audio = sum(1 for s in exhibition["subjects"] if s["audio"])
    lines.append(f"Аудиогид есть у {with_audio} из {len(exhibition['subjects'])}.")
    lines.append("")
    lines.append("## Разложено по карточкам")
    lines.append("")
    for row in rows:
        subj = row["subject"]
        mark = "" if subj["audio"] else " (без аудиогида!)"
        titles = "; ".join(
            f"{c.title} [{c.id}], {c.front.get('адрес', '—')}" for c in row["cards"])
        lines.append(f"- «{subj['title']}»{mark} → {titles}")
        lines.append(f"  {subj['url']}")
        if row["note"]:
            lines.append(f"  ! {row['note']}")
    lines.append("")
    lines.append("## Экспонаты без карточки")
    lines.append("")
    if not orphan:
        lines.append("нет")
    for row in orphan:
        subj = row["subject"]
        lines.append(f"- «{subj['title']}» — {subj['lead'][:120]}")
        lines.append(f"  {subj['url']}")
        if row["note"]:
            lines.append(f"  ! {row['note']}")
    return lines


def apply(urls_by_card: dict[str, list[str]], cards: list[st.Card],
          exhibit_urls: set[str], dry_run: bool = False) -> int:
    """Записать поле `аудиогид` в карточки. Возвращает число изменённых карточек.

    Ссылки этой выставки, которых в раскладке больше нет (сопоставление поправили),
    снимаются — чужие ссылки в поле не трогаем.
    """
    changed = 0
    for card in cards:
        current = _urls(card.front.get("аудиогид"))
        desired = urls_by_card.get(card.title)
        keep = [u for u in current if u not in exhibit_urls]
        want = list(desired) + keep if desired is not None else keep
        if want == current:
            continue
        dropped = [u for u in current if u not in want]
        added = [u for u in want if u not in current]
        mark = "~" if dry_run else ("-" if not want and dropped else "+")
        print(f"  {mark} {card.title}: ссылок {len(want)}")
        for url in added:
            print(f"      + {url}")
        for url in dropped:
            print(f"      - {url}")
        changed += 1
        if dry_run:
            continue
        front = dict(card.front)
        if want:
            front["аудиогид"] = want
        else:
            front.pop("аудиогид", None)
        front["updated"] = st.today()
        card.path.write_text(st.render(front, card.body), encoding="utf-8")
    return changed


# --- CLI ----------------------------------------------------------------

def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="tmb artefact",
        description="Аудиогид выставки «Купеческий квартал» (ar.culture.ru) → поле `аудиогид`")
    parser.add_argument("--fetch", action="store_true", help="перекачать кэш выставки")
    parser.add_argument("--apply", action="store_true", help="записать поле `аудиогид` в карточки")
    parser.add_argument("--dry-run", action="store_true", help="с --apply: показать без записи")
    parser.add_argument("--quiet", action="store_true", help="только итог")
    args = parser.parse_args(argv)

    exhibition = fetch(refresh=args.fetch)
    cards = st.iter_cards()
    index = st.build_index(cards)
    rows, orphan = plan(exhibition, index)
    if not args.quiet:
        print("\n".join(report(exhibition, rows, orphan)))
        print()
    urls_by_card = desired_urls(rows, index)
    exhibit_urls = {s["url"] for s in exhibition["subjects"]}
    if args.apply:
        changed = apply(urls_by_card, cards, exhibit_urls, dry_run=args.dry_run)
        verb = "записано бы" if args.dry_run else "обновлено"
        print(f"карточек {verb}: {changed} из {len(urls_by_card)}")
    else:
        print(f"карточек с аудиогидом: {len(urls_by_card)} "
              f"(записать: tmb artefact --apply)")
    return 0


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
"""Реестр объектов культурного наследия города Тамбова — `tmb okn-city`.

Сайт https://city.tambov.gov.ru/okn/ — приложение на Angular: список объектов,
исторические справки и фотографии оно берёт из Directus API
https://npa.tmbadm.ru/items/ (коллекция heritage_objects, словари
heritage_object_categories и heritage_object_types). Снимки отдаются по
https://npa.tmbadm.ru/assets/<directus_files_id>. В записи реестра — название,
номер ОКН (ЕГРКН), адрес, вид и категория охраны, документ, координаты (GeoJSON),
историческая справка (HTML) и список фотографий.

  tmb okn-city              — скачать/обновить кэш и показать состав реестра
  tmb okn-city --описания   — исторические справки → раздел «Реестр ОКН» карточек
  tmb okn-city --фото       — карточки снимков реестра с файлами (CC BY 3.0)
  tmb okn-city --dry-run    — показать, что будет сделано
  tmb okn-city --refresh    — не брать кэш, перекачать из API

Записи реестра сопоставляются с карточками по номеру ОКН, затем по адресу
(улица + номер дома), затем по названию.

Снимки можно хранить у себя: в подвале сайта администрации (city.tambov.gov.ru)
сказано «Все материалы сайта доступны по лицензии: Creative Common Attribution 3.0»
(CC BY 3.0). Значит — `лицензия: CC BY 3.0`, автор — Администрация города Тамбова,
рабочие копии в `данные/фотографии/файлы/<F-id>.jpg` (≤1600 px, JPEG q82),
оригиналы — `raw/фото/<F-id>/`.
"""
from __future__ import annotations

import argparse
import collections
import html
import json
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import tmb_store as st  # noqa: E402

API = "https://npa.tmbadm.ru/items/"
SITE = "https://city.tambov.gov.ru/okn/"
ASSETS = "https://npa.tmbadm.ru/assets/"
CACHE = st.RAW / "импорт" / "okn-city"
# Только опубликованные записи — те, что видно на сайте; черновики и архив не берём.
FILTER = {"filter[status][_eq]": "published", "sort[]": "-date_created"}
FIELDS = ("id,status,name,number,type,category,address,historical_info,"
          "protection_document_details,map,images.*")
UA = {"User-Agent": "tmb-wiki/0.1 (Tambov history wiki; python-urllib)"}

SOURCE = "Реестр объектов культурного наследия города Тамбова"
SECTION = "## Реестр ОКН"
PHOTO_TAG = "Реестр ОКН"
FOLDER = "фотографии"
LICENSE_LINK = "ссылка"
LICENSE = "CC BY 3.0"
LICENSE_URL = "https://creativecommons.org/licenses/by/3.0/"
LICENSOR = "Администрация города Тамбова"
LICENSE_BASIS = ("«Все материалы сайта доступны по лицензии: Creative Common Attribution 3.0» "
                 "(подвал city.tambov.gov.ru)")

STREET_WORDS = re.compile(r"\b(?:улица|ул\.?|переулок|пер\.?|проезд|бульвар|площадь|шоссе|набережная|тупик|аллея)\b")


# --- загрузка и кэш ------------------------------------------------------

def _get(url: str, cache: Path, refresh: bool = False, pause: float = 0.4) -> dict:
    """JSON с кэшем на диске: `raw/импорт/okn-city/…`. 429/5xx переживаем паузами."""
    if cache.exists() and not refresh:
        return json.loads(cache.read_text(encoding="utf-8"))
    cache.parent.mkdir(parents=True, exist_ok=True)
    req = urllib.request.Request(url, headers={**UA, "Accept": "application/json",
                                              "Referer": SITE})
    for attempt in range(4):
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
            cache.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
            time.sleep(pause)
            return payload
        except urllib.error.HTTPError as exc:
            if exc.code in (429, 500, 502, 503, 504) and attempt < 3:
                time.sleep(2 ** attempt)
                continue
            raise
        except (urllib.error.URLError, TimeoutError, ValueError) as exc:
            if attempt < 3:
                time.sleep(2 ** attempt)
                continue
            raise SystemExit(f"реестр ОКН недоступен: {url} — {exc}") from exc
    raise SystemExit(f"реестр ОКН не ответил: {url}")


def load_objects(refresh: bool = False) -> list[dict]:
    """Опубликованные записи реестра; кэш — `raw/импорт/okn-city/objects.json`."""
    cache = CACHE / "objects.json"
    if cache.exists() and not refresh:
        return json.loads(cache.read_text(encoding="utf-8"))["data"]
    items: list[dict] = []
    offset = 0
    while True:
        query = urllib.parse.urlencode(
            {"fields": FIELDS, "limit": 100, "offset": offset, **FILTER},
            quote_via=urllib.parse.quote, safe="[],*")
        payload = _get(f"{API}heritage_objects?{query}", CACHE / f"page-{offset}.json", refresh)
        batch = payload.get("data") or []
        items.extend(batch)
        if len(batch) < 100:
            break
        offset += 100
    cache.write_text(json.dumps({"data": items}, ensure_ascii=False, indent=1), encoding="utf-8")
    return items


def dictionaries(refresh: bool = False) -> tuple[dict[int, str], dict[int, str]]:
    """Словари реестра: категории охраны и виды объектов (id → название)."""
    out = []
    for name in ("heritage_object_categories", "heritage_object_types"):
        payload = _get(f"{API}{name}", CACHE / f"{name}.json", refresh)
        out.append({int(row["id"]): str(row["name"]) for row in payload.get("data") or []})
    return out[0], out[1]


# --- разбор записи -------------------------------------------------------

def clean_html(fragment: str) -> str:
    """HTML исторической справки → абзацы markdown (текст дословно)."""
    text = fragment or ""
    text = re.sub(r"(?i)<br\s*/?>", "\n", text)
    text = re.sub(r"(?i)</p\s*>", "\n\n", text)
    text = re.sub(r"<[^>]+>", "", text)
    text = html.unescape(text).replace("\xa0", " ")
    paragraphs = []
    for chunk in re.split(r"\n\s*\n", text):
        line = re.sub(r"\s+", " ", chunk).strip()
        if line:
            paragraphs.append(line)
    return "\n\n".join(paragraphs)


def point_of(obj: dict) -> list[float] | None:
    """Координаты объекта из GeoJSON: [широта, долгота] (в реестре порядок обратный)."""
    geo = obj.get("map") or {}
    for part in geo.get("geometries") or []:
        if part.get("type") == "Point":
            lon, lat = part["coordinates"][:2]
            return [round(float(lat), 6), round(float(lon), 6)]
    return None


def okn_number(obj: dict) -> str:
    """Номер ЕГРКН, если он настоящий: в реестре есть прочерки-заглушки."""
    raw = str(obj.get("number") or "").strip()
    return raw if raw.isdigit() else ""


def parse_address(text: str) -> tuple[str, str]:
    """«г. Тамбов ул. Октябрьская, д.43» → ("октябрьская", "43")."""
    a = str(text or "").lower().replace("ё", "е")
    a = re.sub(r"г\.?\s*тамбов[а-я]*", " ", a)
    a = re.sub(r"\b(?:д\.?|дом)\b", " ", a)
    a = STREET_WORDS.sub(" ", a)
    a = re.sub(r"[^a-zа-я0-9]+", " ", a)
    street, house = [], []
    for part in (p for p in a.split() if p):
        if not house and not re.search(r"\d", part):
            street.append(part)
        else:
            house.append(part)
    return " ".join(street), "".join(house)


def house_key(house: str) -> str:
    """Номер дома для сравнения: только цифры («9Ж» и «9х» — один дом 9)."""
    m = re.match(r"\d+", house or "")
    return m.group(0) if m else ""


def match_cards(objects: list[dict], cards: list[st.Card]) -> tuple[dict[str, st.Card], list[dict]]:
    """{id записи: карточка} и список несопоставленных записей.

    Порядок: номер ОКН → адрес (улица + номер дома) → название → адрес + название.
    """
    name_index = st.build_index(cards)
    by_okn: dict[str, st.Card] = {}
    by_addr: dict[tuple[str, str], list[st.Card]] = collections.defaultdict(list)
    for card in cards:
        num = str(card.front.get("окн") or "").strip()
        if num:
            by_okn.setdefault(num, card)
        for chunk in re.split(r"[/;]", str(card.front.get("адрес") or "")):
            street, house = parse_address(chunk)
            key = house_key(house)
            if street and key:
                by_addr[(street, key)].append(card)

    matched: dict[str, st.Card] = {}
    missed: list[dict] = []
    for obj in objects:
        card = None
        num = okn_number(obj)
        if num and num in by_okn:
            card = by_okn[num]
        if card is None:
            street, house = parse_address(obj.get("address") or "")
            hits = by_addr.get((street, house_key(house)), [])
            wanted = st.title_key(str(obj.get("name") or ""))
            if len(hits) == 1:
                card = hits[0]
            elif len(hits) > 1:
                card = next((c for c in hits if st.title_key(c.title) == wanted), None)
        if card is None:
            card = st.resolve(str(obj.get("name") or ""), name_index)
        if card is None:
            missed.append(obj)
        else:
            matched[str(obj["id"])] = card
    return matched, missed


# --- источник ------------------------------------------------------------

def ensure_source(index: dict, dry_run: bool = False) -> str:
    """Карточка источника реестра (одна на всё)."""
    card = st.resolve(SOURCE, index)
    if card is not None:
        return card.title
    front = {
        "type": "источник",
        "id": st.next_id("I", st.ids_used()),
        "aliases": ["Реестр ОКН города Тамбова"],
        "вид": "реестр",
        "библиография": "Реестр объектов культурного наследия города Тамбова "
                        "(администрация города Тамбова)",
        "ссылка": SITE,
        "правовой_статус": LICENSE,
        "статус_обработки": "обработан",
        "tags": ["источник"],
    }
    body = (
        "Городской реестр объектов культурного наследия Тамбова на сайте "
        f"[city.tambov.gov.ru/okn]({SITE}). Приложение на Angular берёт записи из "
        "Directus API `npa.tmbadm.ru/items/heritage_objects`: название, номер ОКН "
        "(ЕГРКН), адрес, категория охраны, документ, координаты (GeoJSON), "
        "историческая справка и фотографии (`npa.tmbadm.ru/assets/<uuid>`). "
        f"Лицензия сайта — {LICENSE} ({LICENSE_URL}): {LICENSE_BASIS}; "
        f"правообладатель — {LICENSOR}. "
        "Исторические справки — основа раздела «Реестр ОКН» в карточках зданий, "
        "снимки — карточки-фотографии с файлами (`tmb okn-city --фото`).\n"
    )
    if dry_run:
        print(f"  будет заведена карточка источника «{SOURCE}»")
        return SOURCE
    path, status = st.write_card("источники", SOURCE, front, body)
    print(f"  источник: {status}: {path.relative_to(st.ROOT)}")
    return SOURCE


def _footnote_text(obj: dict) -> str:
    """Сноска на запись реестра: имя, номер ОКН и ссылка на карточку объекта."""
    num = okn_number(obj)
    name = str(obj.get("name") or "").strip()
    parts = [f"[[{SOURCE}]]", f"запись «{name}»"]
    if num:
        parts.append(f"ОКН {num}")
    link = st.md_link("карточка объекта", f"{SITE}{obj['id']}")
    return ", ".join(parts) + f"; {link}."


# --- описания ------------------------------------------------------------

def add_descriptions(objects: list[dict], dry_run: bool = False) -> int:
    """Историческая справка реестра → раздел «Реестр ОКН» карточки."""
    cards = st.iter_cards()
    index = st.build_index(cards)
    matched, missed = match_cards(objects, cards)
    ensure_source(index, dry_run)
    added = present = empty = 0
    for obj in objects:
        card = matched.get(str(obj["id"]))
        text = clean_html(obj.get("historical_info") or "")
        if card is None:
            print(f"  {obj['id']}: карточка не найдена — {obj['name']} ({obj['address']})")
            continue
        if not text:
            empty += 1
            continue
        if SECTION in card.body:
            present += 1
            continue
        if text[-1] not in ".!?…»":
            text += "."
        body = card.body
        ref = st.next_footnote_label(body)
        body = st.add_footnote_def(body, ref, _footnote_text(obj))
        body = st.insert_after_prelude(body, f"{SECTION}\n\n{text}[^{ref}]\n\n")
        if dry_run:
            print(f"  будет: {card.title} — справка {len(text)} знаков (сноска [^{ref}])")
            continue
        front = dict(card.front)
        front["updated"] = st.today()
        card.path.write_text(st.render(st._ordered(front), body), encoding="utf-8")
        added += 1
        print(f"  {card.title}: справка {len(text)} знаков")
    print(f"описаний: записано {added}, уже было {present}, без текста {empty}, "
          f"без карточки {len(missed)}")
    return 0


# --- фотографии ----------------------------------------------------------

def _photo_title(card: st.Card, n: int) -> str:
    return st.sanitize_title(f"{card.title} — фото реестра ОКН {n}")


def fetch_asset(url: str, target: Path) -> Path:
    """Скачать снимок реестра в кэш (raw/фото/<F-id>/…) — исходник для рабочей копии."""
    if target.exists() and target.stat().st_size > 0:
        return target
    target.parent.mkdir(parents=True, exist_ok=True)
    req = urllib.request.Request(url, headers={**UA, "Accept": "image/*", "Referer": SITE})
    for attempt in range(4):
        try:
            with urllib.request.urlopen(req, timeout=120) as resp:
                target.write_bytes(resp.read())
            return target
        except urllib.error.HTTPError as exc:
            if exc.code in (429, 500, 502, 503, 504) and attempt < 3:
                time.sleep(2 ** attempt)
                continue
            raise
        except (urllib.error.URLError, TimeoutError) as exc:
            if attempt < 3:
                time.sleep(2 ** attempt)
                continue
            raise SystemExit(f"снимок реестра недоступен: {url} — {exc}") from exc
    raise SystemExit(f"снимок реестра не ответил: {url}")


def store_photo(fid: str, url: str) -> Path:
    """Скачать снимок и положить рабочую копию в данные/фотографии/файлы/<F-id>.jpg."""
    import tmb_photo

    name = url.rsplit("/", 1)[-1].strip() or fid
    src = fetch_asset(url, st.RAW / "фото" / fid / (name + ".jpg"))
    dst = st.DATA / FOLDER / "файлы" / (fid + ".jpg")
    tmb_photo._shrink(src, dst)
    if dst.stat().st_size > tmb_photo.MAX_BYTES:
        print(f"  {fid}: рабочая копия {dst.stat().st_size // 1024} КБ — больше "
              f"{tmb_photo.MAX_BYTES // 1024} КБ")
    return dst


def _photo_body(front: dict, title: str, footnote: str) -> str:
    """Тело карточки-снимка: картинка, лицензия сайта и источник со сноской."""
    head = f"![{title}]({front['файл']})\n\n" if front.get("файл") else ""
    text = (
        "Снимок из реестра объектов культурного наследия города Тамбова "
        f"(сайт администрации города). Опубликован по лицензии [CC BY 3.0]({LICENSE_URL}); "
        f"основание: {LICENSE_BASIS}; правообладатель — {LICENSOR}.[^1]\n\n"
        f"## Источники\n\n[^1]: {footnote}\n"
    )
    return head + text


def add_photos(objects: list[dict], dry_run: bool = False) -> int:
    """Снимки реестра → карточки-фотографии с файлами (лицензия сайта CC BY 3.0).

    Карточки-ссылки, заведённые до выяснения лицензии, получают файл и лицензию.
    """
    cards = st.iter_cards()
    index = st.build_index(cards)
    matched, missed = match_cards(objects, cards)
    ensure_source(index, dry_run)
    existing = {str(c.front.get("ссылка") or "").strip(): c for c in cards if c.type == "фотография"}
    used = st.ids_used()
    made = adopted = skipped = 0
    for obj in objects:
        card = matched.get(str(obj["id"]))
        if card is None:
            continue
        for n, shot in enumerate(obj.get("images") or [], 1):
            file_id = str(shot.get("directus_files_id") or "").strip()
            if not file_id:
                continue
            url = ASSETS + file_id
            footnote = f"{_footnote_text(obj)} [Снимок]({url})."
            old = existing.get(url)
            if old is not None:
                front = dict(old.front)
                fid = str(front.get("id") or "").strip()
                if front.get("файл") or not fid:
                    skipped += 1
                    continue
                if dry_run:
                    print(f"  будет файл: {old.title} → файлы/{fid}.jpg")
                    continue
                front.update({
                    "лицензия": LICENSE,
                    "автор_фото": LICENSOR,
                    "файл": f"файлы/{fid}.jpg",
                    "updated": st.today(),
                })
                store_photo(fid, url)
                old.path.write_text(st.render(st._ordered(front), _photo_body(front, old.title, footnote)),
                                    encoding="utf-8")
                adopted += 1
                if adopted <= 10 or adopted % 25 == 0:
                    print(f"  файл: {old.path.name} → файлы/{fid}.jpg")
                continue
            title = _photo_title(card, n)
            if (st.DATA / FOLDER / (title + ".md")).exists():
                title = st.sanitize_title(f"{title} ({obj['id']})")
            fid = st.next_id("F", used)
            front = {
                "type": "фотография",
                "id": fid,
                "created": st.today(),
                "updated": st.today(),
                "изображает": [f"[[{card.title}]]"],
                "лицензия": LICENSE,
                "автор_фото": LICENSOR,
                "источник_фото": f"[[{SOURCE}]]",
                "ссылка": url,
                "файл": f"файлы/{fid}.jpg",
                "tags": ["фотография", PHOTO_TAG],
            }
            if dry_run:
                print(f"  будет: {title} → файлы/{fid}.jpg")
                continue
            store_photo(fid, url)
            path, status = st.write_card(FOLDER, title, front, _photo_body(front, title, footnote))
            made += 1
            if made <= 10 or made % 25 == 0:
                print(f"  {status}: {path.name}")
    print(f"фото реестра: заведено {made}, дополнено файлами {adopted}, уже было {skipped}, "
          f"без карточки записей {len(missed)}")
    return 0


def report(objects: list[dict], refresh: bool = False) -> int:
    """Состав реестра и сопоставление с карточками — без записи."""
    categories, types = dictionaries(refresh)
    cards = st.iter_cards()
    matched, missed = match_cards(objects, cards)
    photos = sum(len(obj.get("images") or []) for obj in objects)
    print(f"записей в реестре: {len(objects)}, снимков: {photos}, "
          f"сопоставлено карточек: {len(matched)}")
    for obj in objects:
        card = matched.get(str(obj["id"]))
        cat = categories.get(obj.get("category"), "—")
        kind = types.get(obj.get("type"), "—")
        text = clean_html(obj.get("historical_info") or "")
        print(f"{obj['id']:>3} | {str(obj.get('name'))[:42]:42} | "
              f"{str(obj.get('address'))[:32]:32} | {cat[:12]:12} | {kind[:12]:12} | "
              f"справка {len(text):>5} | фото {len(obj.get('images') or []):>2} | "
              f"→ {card.title if card else '—'}")
    for obj in missed:
        print(f"  не сопоставлено: {obj['id']} — {obj['name']} ({obj['address']})")
    return 0


# --- CLI ----------------------------------------------------------------

def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(
        prog="tmb okn-city",
        description="Реестр объектов культурного наследия города Тамбова (city.tambov.gov.ru/okn)")
    parser.add_argument("--описания", "--descriptions", dest="descriptions", action="store_true",
                        help="исторические справки → раздел «Реестр ОКН» карточек")
    parser.add_argument("--фото", "--photos", dest="photos", action="store_true",
                        help="карточки-фотографии реестра с файлами (CC BY 3.0)")
    parser.add_argument("--refresh", action="store_true",
                        help="не брать кэш, перекачать из API")
    parser.add_argument("--dry-run", action="store_true",
                        help="только показать, что будет сделано")
    args = parser.parse_args(argv)

    objects = load_objects(args.refresh)
    if not objects:
        print(f"в кэше реестра пусто ({CACHE})")
        return 1
    if args.descriptions:
        return add_descriptions(objects, args.dry_run)
    if args.photos:
        return add_photos(objects, args.dry_run)
    return report(objects, args.refresh)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

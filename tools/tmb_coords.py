#!/usr/bin/env python3
"""Сверка координат карточек с OSM — `tmb coords`.

Для каждой карточки с `координаты` и `адрес` ищет в OSM (Nominatim, ответы
кладутся в `raw/osm/nominatim/`) дом по тому же адресу и сравнивает точки.

Правила разные, потому что у утраченного дома по тому же адресу сегодня стоит
уже другой дом: на Пролетарской 154–160А снесли шесть частных домов и построили
один дом 158. Поэтому:

- живые объекты (`статус` не про утрату) — точка должна лежать на своём доме:
  ≤30 м «совпадает», 30–100 м «смещено», >100 м «далеко», дома нет — «нет в OSM»;
- утраченные и повреждённые (`статус` из `STATUS_GONE | STATUS_DAMAGED`) — с домом
  по адресу не сравниваем: смотрим, занят ли адрес другим домом, и далеко ли
  точка от ближайшего найденного адреса на своей улице.

Отчёт — `данные/служебное/Координаты — сверка.md` (разметка `tmb:auto`). Страницу
собирает эта команда, а не `tmb gen`: ей нужен кэш ответов Nominatim.

  tmb coords                 — сверить всё и переписать страницу
  tmb coords --dry-run       — посчитать и напечатать итоги, страницу не писать
  tmb coords --limit 20      — только первые 20 карточек (проба)
  tmb coords --refresh       — не брать ответы из кэша
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import tmb_store as st  # noqa: E402

API = "https://nominatim.openstreetmap.org/search"
UA = {"User-Agent": "tmb-wiki/0.1 (Tambov history wiki; python-urllib)"}
CACHE = st.RAW / "osm" / "nominatim"
CITY = "Тамбов"
# Как город Тамбов пишется в ответе Nominatim (`address.city`): в центре — «Тамбов»,
# у окраин — «городской округ Тамбов». Остальное (Мичуринск, Рассказово, пригородные
# сёла) — не наш город, хотя улица и номер могут совпасть.
CITY_NAMES = {"Тамбов", "городской округ Тамбов"}
PAGE = "Координаты — сверка"
AUTO_NOTE = "<!-- tmb:auto — собрано `tmb coords`, руками не править -->"

NEAR = 30.0     # до этого — точка на своём доме
FAR = 100.0     # больше — ошибка

# Типы карточек, у которых адрес и точка — про место на карте. Фотографии не
# берём: у них координаты — где стоял фотограф, адреса у снимка нет.
COVERED = ("здание", "храм", "сооружение", "учреждение", "предприятие",
           "некрополь", "природа", "территория", "улица")

# Вердикты
OK = "совпадает"
SHIFTED = "смещено"
FARAWAY = "далеко"
ABSENT = "нет в OSM"
TAKEN = "адрес занят другим домом"
NO_ADDRESS = "адрес не «улица, номер»"

LIVING_VERDICTS = (OK, SHIFTED, FARAWAY, ABSENT, NO_ADDRESS)
LOST_VERDICTS = (TAKEN, ABSENT)

ADDR_RE = re.compile(r"^\s*(?P<street>[^,;]+?)\s*,\s*(?P<num>\d+[^\s,;/]*)")


def distance_m(a_lat: float, a_lon: float, b_lat: float, b_lon: float) -> float:
    """Расстояние между точками по земному шару, м."""
    r = 6371000.0
    p1, p2 = math.radians(a_lat), math.radians(b_lat)
    dp = p2 - p1
    dl = math.radians(b_lon - a_lon)
    h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(h))


def _coords(value) -> tuple[float, float] | None:
    if isinstance(value, (list, tuple)) and len(value) == 2:
        try:
            return float(value[0]), float(value[1])
        except (TypeError, ValueError):
            return None
    return None


def parse_address(addr: str) -> tuple[str, str] | None:
    """Первая пара «улица, номер» из поля `адрес`.

    «улица X, 5 / улица Y, 7» → (X, 5); «улица X, 9, 9г, 9Ж» → (X, 9).
    """
    first = str(addr or "").split(" / ")[0].split(";")[0]
    m = ADDR_RE.match(first)
    if not m:
        return None
    return m.group("street").strip(), m.group("num").strip()


def _norm(text: str) -> str:
    text = str(text).lower().replace("ё", "е")
    text = re.sub(r"[^0-9a-zа-я]+", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def same_street(our: str, theirs: str) -> bool:
    """Та же улица: «улица Карла Маркса» = «Карла Маркса улица»."""
    a, b = _norm(our), _norm(theirs)
    if not a or not b:
        return False
    return a == b or set(a.split()) == set(b.split())


def same_number(our: str, theirs: str) -> bool:
    a = re.sub(r"\s+", "", str(our).lower())
    b = re.sub(r"\s+", "", str(theirs).lower())
    return bool(a) and a == b


def _cached(query: str, refresh: bool) -> list[dict]:
    """Ответы Nominatim по запросу (кэш в raw/osm/nominatim/)."""
    key = hashlib.md5(query.encode("utf-8")).hexdigest()[:16]
    path = CACHE / f"{key}.json"
    if path.exists() and not refresh:
        payload = json.loads(path.read_text(encoding="utf-8"))
        return payload if isinstance(payload, list) else []
    params = {"q": query, "format": "json", "limit": 10, "addressdetails": 1,
              "countrycodes": "ru"}
    url = API + "?" + urllib.parse.urlencode(params)
    payload = None
    for attempt in range(3):
        try:
            req = urllib.request.Request(url, headers=UA)
            with urllib.request.urlopen(req, timeout=40) as resp:
                payload = json.loads(resp.read())
            break
        except Exception as exc:  # сеть/лимиты
            print(f"  osm: ошибка ({exc}), ждём…", file=sys.stderr)
            time.sleep(5 * (attempt + 1))
    if payload is None:
        return []
    CACHE.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    time.sleep(1.1)  # политика Nominatim: не больше одного запроса в секунду
    return payload if isinstance(payload, list) else []


def _hit(result: dict) -> dict | None:
    """Результат Nominatim → {osm, lat, lon, number} (только с улицей и номером)."""
    a = result.get("address") or {}
    road, number = str(a.get("road") or ""), str(a.get("house_number") or "")
    if not road or not number:
        return None
    # Только город Тамбов: тот же номер на одноимённой улице есть и в Мичуринске,
    # и в Рассказово, и в пригородных сёлах.
    city = str(a.get("city") or a.get("town") or "")
    if city not in CITY_NAMES:
        return None
    # Пригородные сёла в городском округе Тамбов тоже дают city «городской округ Тамбов»
    # (Покрово-Пригородное, Красненькая) — у них есть village/hamlet, их не берём.
    if a.get("village") or a.get("hamlet"):
        return None
    try:
        lat, lon = float(result["lat"]), float(result["lon"])
    except (KeyError, TypeError, ValueError):
        return None
    osm_id = result.get("osm_id")
    osm_type = result.get("osm_type") or ""
    return {"osm": f"{osm_type}/{osm_id}" if osm_id else "", "lat": lat, "lon": lon,
            "number": number, "road": road, "city": city,
            "kind": f"{result.get('class') or ''}/{result.get('type') or ''}"}


def lookup(street: str, number: str, refresh: bool = False) -> dict:
    """Что в OSM по адресу: «exact» — дом с тем же номером, «street» — все на улице."""
    query = f"{street}, {number}, {CITY}"
    exact: list[dict] = []
    street_hits: list[dict] = []
    for result in _cached(query, refresh):
        hit = _hit(result)
        if not hit or not same_street(street, hit["road"]):
            continue
        street_hits.append(hit)
        if same_number(number, hit["number"]):
            exact.append(hit)
    return {"exact": exact, "street": street_hits}


def analyse(cards: list[st.Card], refresh: bool = False, limit: int = 0,
            lookup_fn=None) -> list[dict]:
    """Вердикт по каждой карточке с координатами: список записей."""
    lookup_fn = lookup_fn or (lambda s, n: lookup(s, n, refresh))
    rows: list[dict] = []
    for card in cards:
        if card.type not in COVERED:
            continue
        coords = _coords(card.front.get("координаты"))
        if not coords:
            continue
        if limit and len(rows) >= limit:
            break
        status = str(card.front.get("статус") or "")
        lost = status in (st.STATUS_GONE | st.STATUS_DAMAGED)
        row: dict = {"title": card.title, "status": status, "lost": lost,
                     "coords": coords, "address": str(card.front.get("адрес") or "")}
        parsed = parse_address(row["address"])
        if not parsed:
            row["verdict"] = NO_ADDRESS
            rows.append(row)
            continue
        street, number = parsed
        row["street"], row["number"] = street, number
        found = lookup_fn(street, number)
        exact, street_hits = found.get("exact", []), found.get("street", [])
        nearest = None
        if street_hits:
            hit = min(street_hits, key=lambda h: distance_m(*coords, h["lat"], h["lon"]))
            nearest = {"number": hit["number"], "osm": hit["osm"],
                       "distance": distance_m(*coords, hit["lat"], hit["lon"])}
        row["nearest"] = nearest
        if exact:
            hit = min(exact, key=lambda h: distance_m(*coords, h["lat"], h["lon"]))
            d = distance_m(*coords, hit["lat"], hit["lon"])
            row["distance"], row["osm"] = d, hit["osm"]
            if lost:
                row["verdict"] = TAKEN
            elif d <= NEAR:
                row["verdict"] = OK
            elif d <= FAR:
                row["verdict"] = SHIFTED
            else:
                row["verdict"] = FARAWAY
        else:
            row["verdict"] = ABSENT
        rows.append(row)
    return rows


def _km(value: float) -> str:
    if value >= 1000:
        return f"{value / 1000:.1f} км"
    return f"{round(value)} м"


def _table(head: list[str], rows: list[list[str]]) -> list[str]:
    out = ["| " + " | ".join(head) + " |", "| " + " | ".join("---" for _ in head) + " |"]
    out += ["| " + " | ".join(r) + " |" for r in rows]
    return out


def render(rows: list[dict]) -> str:
    """Тело страницы «Координаты — сверка»."""
    living = [r for r in rows if not r["lost"]]
    lost = [r for r in rows if r["lost"]]
    with_address = sum(1 for r in rows if r["verdict"] != NO_ADDRESS)

    out: list[str] = []
    out.append(f"Сверено карточек с `координаты`: **{len(rows)}**, из них с адресом — "
               f"**{with_address}**. Дом по адресу ищется в OSM (Nominatim); ответы "
               "кэшируются в `raw/osm/nominatim/`.\n")
    out.append(f"Порог: ≤{round(NEAR)} м — точка на своём доме, {round(NEAR)}–{round(FAR)} м — "
               f"рядом, больше {round(FAR)} м — ошибка. У **утраченных и повреждённых** "
               "по тому же адресу сегодня стоит уже другой дом (напр. на Пролетарской "
               "154–160А — один дом 158), поэтому с домом по адресу они не сверяются: "
               "смотрим, занят ли адрес и где ближайший адрес на своей улице.\n")

    def count(group: list[dict], verdicts) -> dict[str, int]:
        return {v: sum(1 for r in group if r["verdict"] == v) for v in verdicts}

    out.append(f"## Живые объекты ({len(living)})\n")
    counts = count(living, LIVING_VERDICTS)
    out += _table(["вердикт", "карточек"], [[v, str(counts[v])] for v in LIVING_VERDICTS])
    out.append("")

    far = sorted([r for r in living if r["verdict"] == FARAWAY],
                 key=lambda r: -r.get("distance", 0))
    if far:
        out.append(f"### Далеко, больше {round(FAR)} м ({len(far)})\n")
        out += _table(["карточка", "адрес", "OSM", "расстояние"],
                      [[f"[[{r['title']}]]", r["address"], r.get("osm", ""),
                        _km(r["distance"])] for r in far])
        out.append("")

    shifted = sorted([r for r in living if r["verdict"] == SHIFTED],
                     key=lambda r: -r.get("distance", 0))
    if shifted:
        out.append(f"### Смещено, {round(NEAR)}–{round(FAR)} м ({len(shifted)})\n")
        out += _table(["карточка", "адрес", "OSM", "расстояние"],
                      [[f"[[{r['title']}]]", r["address"], r.get("osm", ""),
                        _km(r["distance"])] for r in shifted])
        out.append("")

    absent = [r for r in living if r["verdict"] == ABSENT]
    if absent:
        out.append(f"### Дома по адресу в OSM нет ({len(absent)})\n")
        out.append("Это чаще неполнота OSM, а не ошибка карточки; у кого рядом нашёлся "
                   "другой номер своей улицы — он и указан.\n")
        for r in sorted(absent, key=lambda r: r["title"]):
            near = r.get("nearest")
            tail = ""
            if near:
                tail = f" — ближайший на улице: {near['number']}, {_km(near['distance'])}"
            out.append(f"- [[{r['title']}]] — {r['address'] or 'адрес не указан'}{tail}")
        out.append("")

    no_addr = [r for r in living if r["verdict"] == NO_ADDRESS]
    if no_addr:
        out.append(f"### Без адреса ({len(no_addr)})\n")
        out += [f"- [[{r['title']}]]" for r in sorted(no_addr, key=lambda r: r["title"])]
        out.append("")

    out.append(f"## Утраченные и повреждённые ({len(lost)})\n")
    lost_counts = count(lost, LOST_VERDICTS)
    out += _table(["вердикт", "карточек"],
                  [[TAKEN, str(lost_counts[TAKEN])], ["адреса в OSM нет", str(lost_counts[ABSENT])]])
    out.append("")

    taken = sorted([r for r in lost if r["verdict"] == TAKEN],
                   key=lambda r: (r["title"],))
    if taken:
        out.append(f"### {TAKEN} ({len(taken)})\n")
        out.append("В OSM по тому же адресу стоит здание — но это уже другой дом, "
                   "не тот, что в карточке; расстояние — для справки.\n")
        out += _table(["карточка", "статус", "адрес", "OSM", "расстояние"],
                      [[f"[[{r['title']}]]", r["status"], r["address"],
                        r.get("osm", ""), _km(r.get("distance", 0))] for r in taken])
        out.append("")

    lost_absent = sorted([r for r in lost if r["verdict"] == ABSENT], key=lambda r: r["title"])
    if lost_absent:
        out.append(f"### Адреса в OSM нет ({len(lost_absent)})\n")
        out += _table(["карточка", "статус", "адрес", "ближайший на улице", "расстояние"],
                      [[f"[[{r['title']}]]", r["status"], r["address"],
                        (r.get("nearest") or {}).get("number", "—"),
                        _km(r["nearest"]["distance"]) if r.get("nearest") else "—"]
                       for r in lost_absent])
        out.append("")

    lost_no_coords = [c for c in st.iter_cards()
                      if c.type in COVERED and str(c.front.get("статус") or "")
                      in (st.STATUS_GONE | st.STATUS_DAMAGED)
                      and not _coords(c.front.get("координаты"))]
    if lost_no_coords:
        out.append(f"### Координат в карточке нет ({len(lost_no_coords)})\n")
        out.append("Точки нет — такие дома на карту и в слой «утраченные» не попадают.\n")
        for card in sorted(lost_no_coords, key=lambda c: c.title):
            out.append(f"- [[{card.title}]] — {card.front.get('адрес') or 'адрес не указан'}")
        out.append("")

    return "\n".join(out).rstrip() + "\n"


def build_page(rows: list[dict], write: bool = True) -> Path:
    """Записать `данные/служебное/Координаты — сверка.md`."""
    path = st.DATA / "служебное" / (PAGE + ".md")
    if not write:
        return path
    path.parent.mkdir(parents=True, exist_ok=True)
    front = {"type": "список", "aliases": [], "tags": ["служебное"]}
    text = (st.dump_front(front) + "\n" + AUTO_NOTE + "\n\n# " + PAGE + "\n\n"
            + render(rows))
    path.write_text(text, encoding="utf-8")
    return path


def run(write: bool = True, refresh: bool = False, limit: int = 0) -> int:
    rows = analyse(st.iter_cards(), refresh=refresh, limit=limit)

    def brief(group: list[dict], verdicts) -> str:
        counts = {v: sum(1 for r in group if r["verdict"] == v) for v in verdicts}
        return ", ".join(f"{v} {n}" for v, n in counts.items() if n)

    living = [r for r in rows if not r["lost"]]
    lost = [r for r in rows if r["lost"]]
    text = (f"живых {len(living)} ({brief(living, LIVING_VERDICTS)}); "
            f"утраченных и повреждённых {len(lost)} ({brief(lost, LOST_VERDICTS)})")
    if write:
        path = build_page(rows)
        print(f"координаты: сверено {len(rows)} — {text} → {path.relative_to(st.ROOT)}")
    else:
        print(f"координаты: сверено {len(rows)} — {text} — страница не записана")
    return 0


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="tmb coords")
    parser.add_argument("--dry-run", action="store_true",
                        help="не писать страницу, только посчитать")
    parser.add_argument("--refresh", action="store_true",
                        help="не брать ответы Nominatim из кэша")
    parser.add_argument("--limit", type=int, default=0,
                        help="сверить только первые N карточек (проба)")
    args = parser.parse_args(argv)
    return run(write=not args.dry_run, refresh=args.refresh, limit=args.limit)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

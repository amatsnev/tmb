#!/usr/bin/env python3
"""PastVu: ссылки на старые фото рядом с объектом — `tmb pastvu`.

Запрашивает у открытого API PastVu (https://api.pastvu.com/api2, метод
photo.giveNearestPhotos) фотографии в радиусе и вписывает в карточку
блок `<!-- tmb:auto:pastvu -->` со списком «год — название — ссылка».
Картинки не скачиваем: лицензии у фотографий разные, поэтому только ссылки.

  tmb pastvu             — пройтись по карточкам с координатами
  tmb pastvu --dry-run   — только посчитать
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

API = "https://api.pastvu.com/api2"
CACHE = st.RAW / "импорт" / "pastvu"
UA = {"User-Agent": "tmb-wiki/0.1 (Tambov history wiki; python-urllib)"}

FOLDERS = ("здания", "храмы", "сооружения", "некрополи", "улицы", "территории")
BLOCK_RE = re.compile(r"\n?<!-- tmb:auto:pastvu -->\n.*?<!-- /tmb:auto:pastvu -->\n?", re.S)
RADIUS = 120          # радиус запроса к API, м
KEEP_DISTANCE = 80    # оставляем фото не дальше, м
MAX_PHOTOS = 8


def haversine(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = p2 - p1
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def nearest_photos(lat: float, lon: float) -> list[dict]:
    key = hashlib.md5(f"{lat:.5f},{lon:.5f},{RADIUS}".encode()).hexdigest()[:12]
    cache_path = CACHE / f"{key}.json"
    if cache_path.exists():
        payload = json.loads(cache_path.read_text(encoding="utf-8"))
    else:
        params = {"geo": [lat, lon], "distance": RADIUS, "limit": 30, "type": 1}
        url = API + "?" + urllib.parse.urlencode({"method": "photo.giveNearestPhotos",
                                                   "params": json.dumps(params)})
        payload = None
        for attempt in range(4):
            try:
                req = urllib.request.Request(url, headers=UA)
                with urllib.request.urlopen(req, timeout=40) as resp:
                    payload = json.loads(resp.read())
                break
            except Exception as exc:  # сеть/лимиты
                print(f"  pastvu: ошибка ({exc}), ждём…", file=sys.stderr)
                time.sleep(5 * (attempt + 1))
        if payload is None:
            return []
        CACHE.mkdir(parents=True, exist_ok=True)
        cache_path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        time.sleep(0.25)
    return payload.get("result", {}).get("photos", []) or []


def md_title(text: str) -> str:
    return re.sub(r"\s+", " ", str(text)).replace("[", "(").replace("]", ")").strip()


def block_for(card: st.Card) -> str:
    coord = card.front.get("координаты")
    if not isinstance(coord, list) or len(coord) != 2:
        return ""
    lat, lon = float(coord[0]), float(coord[1])
    photos = nearest_photos(lat, lon)
    rows = []
    for p in photos:
        geo = p.get("geo") or []
        if len(geo) != 2:
            continue
        dist = haversine(lat, lon, float(geo[0]), float(geo[1]))
        if dist > KEEP_DISTANCE:
            continue
        year = p.get("year")
        cid = p.get("cid")
        title = md_title(p.get("title") or "фото")
        rows.append((year or 0, f"- {year or '—'} — [{title}](https://pastvu.com/p/{cid})"))
    if not rows:
        return ""
    rows.sort(key=lambda r: (r[0] == 0, r[0]))
    lines = [line for _, line in rows[:MAX_PHOTOS]]
    return ("<!-- tmb:auto:pastvu -->\n"
            "## Фотографии рядом (PastVu)\n\n"
            "Старые снимки этого места в проекте [PastVu](https://pastvu.com/) — по ссылкам:\n\n"
            + "\n".join(lines) + "\n"
            "<!-- /tmb:auto:pastvu -->")


def run(dry_run: bool = False) -> int:
    cards = [c for c in st.iter_cards(list(FOLDERS)) if c.front.get("координаты")]
    print(f"карточек с координатами: {len(cards)}")
    with_block = 0
    changed = 0
    for i, card in enumerate(cards, 1):
        if dry_run:
            continue
        block = block_for(card)
        body = BLOCK_RE.sub("\n", card.body).rstrip("\n")
        if block:
            with_block += 1
            if "## Источники" in body:
                head, tail = body.split("## Источники", 1)
                body = head.rstrip() + "\n\n" + block + "\n\n## Источники" + tail
            else:
                body = body.rstrip() + "\n\n" + block
        new_body = body.rstrip() + "\n"
        if new_body != card.body:
            card.body = new_body
            card.front["updated"] = st.today()
            card.path.write_text(st.render(st._ordered(card.front), card.body), encoding="utf-8")
            changed += 1
        if i % 50 == 0:
            print(f"  обработано {i}/{len(cards)}", flush=True)
    if not dry_run:
        print(f"tmb pastvu: карточек с фото рядом {with_block}, обновлено {changed}")
    return 0


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="tmb pastvu")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    return run(args.dry_run)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

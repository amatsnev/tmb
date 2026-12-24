#!/usr/bin/env python3
"""Фотослой вики: карточки-фотографии, импорт и карта — `tmb photo …`.

  tmb photo add <файл> …   — карточка «фотография» + рабочая копия файла
  tmb photo list           — таблица карточек-фотографий
  tmb photo check          — чего не хватает в карточках фото
  tmb photo commons        — старые фото со Викисклада (свободные лицензии), с файлами
  tmb photo pastvu         — кандидаты из кэша PastVu (только ссылки) и --adopt <cid>
  tmb photo blocks         — блок «Фотографии» в карточках зданий, улиц, персон
  tmb photo map            — site/static/tmb/photo-map.json для страницы «Карта Тамбова»
  tmb photo years          — служебная страница «Фотографии по годам»

Правило лицензий (SCHEMA.md): нет лицензии — нет файла. `лицензия: ссылка` значит
«файл не храним, только ссылка» (PastVu, Госкаталог); для таких карточек поле `файл`
запрещено. Рабочие копии лежат в `данные/фотографии/файлы/<F-id>.jpg` (≤1600 px),
оригиналы — в `raw/фото/<F-id>/` (в git не попадают).
"""
from __future__ import annotations

import argparse
import collections
import hashlib
import json
import math
import re
import shutil
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import tmb_store as st  # noqa: E402

FOLDER = "фотографии"
FILES_DIR = "файлы"
MAX_SIDE = 1600
JPEG_QUALITY = 82
MAX_BYTES = 400 * 1024
LICENSE_LINK = "ссылка"

# Стороны света — как поле dir у PastVu.
DIRECTIONS = {"n": 0, "ne": 45, "e": 90, "se": 135, "s": 180, "sw": 225, "w": 270, "nw": 315}

BLOCK_RE = re.compile(r"\n?<!-- tmb:auto:фото -->\n.*?<!-- /tmb:auto:фото -->\n?", re.S)
LINK_NAME_RE = re.compile(r"\[\[([^\]|#]+)")
AUTO_NOTE = "<!-- tmb:auto — собрано `tmb gen`, руками не править -->"

UA = {"User-Agent": "tmb-wiki/0.1 (Tambov history wiki; python-urllib)"}
COMMONS_API = "https://commons.wikimedia.org/w/api.php"
CACHE = st.RAW / "импорт"

# Свободные лицензии, файлы с которыми можно хранить у себя. NC/ND — не свободные:
# «CC BY-NC 2.0» не подходит, «CC BY-SA 4.0» и «Public domain» — подходят.
# «Общественное достояние» — так ту же PD подписывает Русская Википедия.
FREE_LICENSE_RE = re.compile(
    r"^(?:public domain|общественное достояние|pd(?:-[a-z0-9]+)*|cc0|"
    r"cc[ -]by(?:-sa)?(?:[ -]\d(?:\.\d)?)?)$", re.I
)
COMMONS_CATEGORIES = [
    "Category:History of Tambov",
    "Category:Postcards of Tambov",
    "Category:Historical images of Tambov",
]


def photos_dir() -> Path:
    return st.DATA / FOLDER


def files_dir() -> Path:
    return photos_dir() / FILES_DIR


def photo_cards() -> list[st.Card]:
    return st.iter_cards([FOLDER])


# --- общие помощники ----------------------------------------------------

def _names(value) -> list[str]:
    """Имена из списка викиссылок (`[[Имя|подпись]]` → `Имя`)."""
    out: list[str] = []
    for item in value or []:
        for m in LINK_NAME_RE.finditer(str(item)):
            name = m.group(1).strip()
            if name not in out:
                out.append(name)
    return out


def _front_year(front: dict) -> tuple[int | None, bool]:
    """(год, приблизительно) из поля `дата`: `~1912`, `1910-1915`, `1860?`."""
    raw = str(front.get("дата") or "").strip()
    if not raw:
        return None, False
    approx = raw.startswith("~") or raw.endswith("?")
    text = raw.strip("~?")
    m = re.match(r"^(\d{4})\s*[-/]\s*~?(\d{4})$", text)
    if m:
        return (int(m.group(1)) + int(m.group(2))) // 2, True
    m = re.match(r"^~?(\d{4})", text)
    if m:
        return int(m.group(1)), approx
    return None, False


def _addr_map(cards: list[st.Card]) -> dict[str, st.Card]:
    """Индекс «адрес → карточка» для --точка и --изображает."""
    out: dict[str, st.Card] = {}
    for card in cards:
        addr = str(card.front.get("адрес") or "").strip()
        if addr:
            out.setdefault(st.title_key(addr), card)
    return out


def _resolve(name: str, index: dict, addr: dict) -> st.Card | None:
    card = st.resolve(name, index)
    if card is not None:
        return card
    return addr.get(st.title_key(name))


def _coords(value) -> list[float] | None:
    if isinstance(value, (list, tuple)) and len(value) == 2:
        try:
            return [round(float(value[0]), 6), round(float(value[1]), 6)]
        except (TypeError, ValueError):
            return None
    return None


def _parse_coords(text: str) -> list[float] | None:
    parts = [p for p in re.split(r"[,;\s]+", str(text).strip()) if p]
    if len(parts) != 2:
        return None
    return _coords(parts)


def haversine(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = p2 - p1
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def _site_path(rel: str) -> str:
    """Путь файла от `данные/` к URL сайта (та же нормализация, что у Quartz)."""
    parts = []
    for segment in rel.replace("\\", "/").split("/"):
        parts.append(segment.replace(" ", "-").replace("&", "-and-")
                     .replace("%", "-percent").replace("?", "").replace("#", ""))
    return "/".join(parts)


def _write_service(name: str, title: str, body: str, extra: dict | None = None) -> Path:
    """Служебная страница в данные/служебное/ (как `tmb gen`, но из своего модуля)."""
    path = st.DATA / "служебное" / (name + ".md")
    path.parent.mkdir(parents=True, exist_ok=True)
    front = {"type": "список", "aliases": [], "tags": ["служебное"]}
    front.update(extra or {})
    text = (st.dump_front(front) + "\n" + AUTO_NOTE + "\n\n# " + title + "\n\n"
            + body.strip() + "\n")
    path.write_text(text, encoding="utf-8")
    return path


# Известные источники фотографий: имя → (вид, ссылка). Остальные заводятся как «архив».
KNOWN_SOURCES = {
    "pastvu": ("медиаархив", "https://pastvu.com/"),
    "госкаталог": ("база данных", "https://goskatalog.ru/"),
    "государственный каталог": ("база данных", "https://goskatalog.ru/"),
    "викисклад": ("медиаархив", "https://commons.wikimedia.org/wiki/Category:Tambov"),
    "старый тамбов (telegram)": ("медиаархив", "https://t.me/old_tambov",
                                 "лицензия не указана — только ссылка"),
}


def ensure_source(name: str, index: dict, url: str = "", dry_run: bool = False) -> str:
    """Карточка источника для поля `источник_фото`: существующая или новая.

    Ссылка в свойствах frontmatter должна вести на существующую карточку
    (правило `tmb links`), поэтому источник заводится сразу — с видом, ссылкой
    и коротким описанием, которое потом дополняется руками.
    """
    card = st.resolve(name, index)
    if card is not None:
        return card.title
    title = st.sanitize_title(name)
    entry = KNOWN_SOURCES.get(st.title_key(name), ("архив", url))
    kind, link = entry[0], entry[1]
    legal = entry[2] if len(entry) > 2 else "по лицензии снимка"
    front = {
        "type": "источник",
        "id": st.next_id("I", st.ids_used()),
        "aliases": [],
        "вид": kind,
        "библиография": title,
        "ссылка": link or url,
        "правовой_статус": legal,
        "tags": ["источник"],
    }
    front = {k: v for k, v in front.items() if v not in (None, "", [])}
    body = (f"Источник фотографий «{title}». Заведена командой `tmb photo` — дополните описание "
            "и уточните правовой статус снимков.\n")
    if dry_run:
        print(f"  будет заведена карточка источника «{title}»")
        return title
    path, status = st.write_card("источники", title, front, body)
    print(f"  источник: {status}: {path.relative_to(st.ROOT)}")
    return title


# --- картинка: сжатие, EXIF, оригинал -----------------------------------

def _exif_hints(path: Path) -> dict:
    """Дата съёмки и координаты из EXIF — как подсказки для `photo add`."""
    from PIL import Image  # мягкая зависимость: без Pillow команда скажет об этом

    hints: dict = {}
    with Image.open(path) as im:
        exif = im.getexif()
        if not exif:
            return hints
        raw_date = str(exif.get(36867) or exif.get(306) or "")  # DateTimeOriginal / DateTime
        m = re.match(r"(\d{4})[:\-](\d{2})[:\-](\d{2})", raw_date)
        if m:
            hints["дата"] = f"{m.group(1)}-{m.group(2)}-{m.group(3)}"
        gps = exif.get_ifd(0x8825) if hasattr(exif, "get_ifd") else None
        if gps:
            lat = _gps_deg(gps.get(2), gps.get(1))
            lon = _gps_deg(gps.get(4), gps.get(3))
            if lat is not None and lon is not None:
                hints["координаты"] = [round(lat, 6), round(lon, 6)]
    return hints


def _gps_deg(values, ref) -> float | None:
    if not values or len(values) < 3:
        return None
    try:
        deg = float(values[0]) + float(values[1]) / 60 + float(values[2]) / 3600
    except (TypeError, ValueError):
        return None
    if str(ref).upper() in ("S", "W"):
        deg = -deg
    return deg


def _shrink(src: Path, dst: Path) -> tuple[int, int, bool]:
    """Рабочая копия для сайта: ≤1600 px, JPEG q82; не влезла в MAX_BYTES — ниже качество/размер."""
    from PIL import Image, ImageOps

    with Image.open(src) as im:
        im = ImageOps.exif_transpose(im)
        if im.mode not in ("RGB", "L"):
            im = im.convert("RGB")
        size = im.size
        resized = max(size) > MAX_SIDE
        if resized:
            im.thumbnail((MAX_SIDE, MAX_SIDE))
        dst.parent.mkdir(parents=True, exist_ok=True)
        quality = JPEG_QUALITY
        while True:
            im.save(dst, "JPEG", quality=quality, optimize=True, progressive=True)
            if dst.stat().st_size <= MAX_BYTES or quality <= 40:
                break
            quality -= 8
        while dst.stat().st_size > MAX_BYTES and max(im.size) > 320:
            im.thumbnail((int(im.size[0] * 0.85), int(im.size[1] * 0.85)))
            resized = True
            im.save(dst, "JPEG", quality=JPEG_QUALITY, optimize=True, progressive=True)
        return im.size[0], im.size[1], resized


def _keep_original(src: Path, fid: str) -> Path:
    target = st.RAW / "фото" / fid / src.name
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, target)
    return target


# --- add ----------------------------------------------------------------

def _lead(front: dict) -> str:
    """Лид-абзац карточки-фотографии из полей (без разбора текста руками)."""
    parts: list[str] = []
    date = str(front.get("дата") or front.get("датировка_текстом") or "").strip()
    shown = _names(front.get("изображает"))
    head = "Фотография"
    if date:
        head += f", {date}"
    if shown:
        head += " — " + ", ".join(shown)
    parts.append(head + ".")
    if front.get("автор_фото"):
        parts.append(f"Автор снимка — {front['автор_фото']}.")
    return " ".join(parts) + "[^1]"


def _source_note(front: dict) -> str:
    """Текст сноски: карточка источника + прямые ссылки на файл."""
    bits: list[str] = []
    src = str(front.get("источник_фото") or "").strip()
    if src:
        bits.append(src if src.startswith("[[") else f"[[{src}]]")
    commons = str(front.get("commons") or "").strip()
    if commons:
        name = commons.split(":", 1)[1] if commons.lower().startswith("file:") else commons
        url = "https://commons.wikimedia.org/wiki/File:" + urllib.parse.quote(name.replace(" ", "_"))
        bits.append(f"[файл на Викискладе]({url})")
    if front.get("pastvu"):
        bits.append(f"[снимок на PastVu](https://pastvu.com/p/{front['pastvu']})")
    url = str(front.get("ссылка") or "").strip()
    if front.get("telegram"):
        bits.append(f"[пост в Telegram]({url})" if url
                    else f"пост в Telegram {front['telegram']}")
    elif url and not front.get("pastvu"):
        bits.append(url)
    return "; ".join(bits) if bits else "источник не указан"


def _body(front: dict, name: str, basis: str = "") -> str:
    head = f"![{name}]({front['файл']})\n\n" if front.get("файл") else ""
    text = head + _lead(front)
    note = _source_note(front)
    if basis:
        note += ". Основание лицензии: " + basis
    text += "\n\n## Источники\n\n[^1]: " + note + "\n"
    return text


def cmd_add(args) -> int:
    src = Path(args.file)
    if not src.is_absolute():
        candidates = [Path.cwd() / src, st.ROOT / src]
        src = next((c for c in candidates if c.exists()), candidates[0])
    if not src.exists():
        print(f"нет файла: {src}")
        return 1
    if not args.license:
        print("нужна лицензия: --лицензия «public domain» / «CC BY-SA 4.0» / «разрешение автора» "
              "(правило: нет лицензии — нет файла, см. SCHEMA.md)")
        return 1
    if args.license.strip().lower() == LICENSE_LINK:
        print("карточка с файлом не может иметь лицензию «ссылка»: файл либо наш, либо только ссылка")
        return 1
    if args.telegram and not str(args.telegram).isdigit():
        print(f"--telegram ждёт номер поста, а не «{args.telegram}»")
        return 1
    if not st.DATE_RE.match(args.date or "") and args.date:
        print(f"год/дата «{args.date}» не по формату SCHEMA (YYYY, ~YYYY, YYYY-YYYY, 1860?)")
        return 1

    cards = st.iter_cards()
    index = st.build_index(cards)
    addr = _addr_map(cards)

    hints = {}
    try:
        hints = _exif_hints(src)
    except ImportError:
        print("нет Pillow — картинку сжать нечем: pip install pillow")
        return 1
    except Exception as exc:  # битый EXIF у сканов — не повод падать
        print(f"  EXIF не прочитан: {exc}")

    date = args.date or hints.get("дата") or ""
    year, _approx = _front_year({"дата": date})

    name = (args.title or src.stem).strip()
    title = f"{name} ({year})" if year and not re.search(r"\(\s*~?\d{4}", name) else name
    title = st.sanitize_title(title)
    if (photos_dir() / (title + ".md")).exists():
        print(f"карточка «{title}» уже есть — выберите другое --название")
        return 1

    shows: list[str] = []
    for raw in args.shows or []:
        found = _resolve(raw, index, addr)
        if found is None:
            print(f"  не нашёл карточку «{raw}» — оставляю красной ссылкой")
            shows.append(f"[[{raw}]]")
        else:
            shows.append(f"[[{found.title}]]")

    street = ""
    if args.street:
        found = _resolve(args.street, index, addr)
        street = f"[[{found.title}]]" if found else f"[[{args.street}]]"

    coords = _parse_coords(args.coords) if args.coords else None
    if coords is None and args.point:
        found = _resolve(args.point, index, addr)
        coords = _coords(found.front.get("координаты")) if found else None
        if coords is None:
            print(f"  у «{args.point}» нет координат — точка не задана")
    if coords is None and hints.get("координаты"):
        coords = hints["координаты"]
    if coords is None:
        with_coords = [_resolve(n, index, addr) for n in _names(shows)]
        with_coords = [c for c in with_coords if c and c.front.get("координаты")]
        if len(with_coords) == 1:
            coords = _coords(with_coords[0].front.get("координаты"))
            print(f"  точка съёмки взята по «{with_coords[0].title}» — поправьте, если снимали не оттуда")

    direction = (args.direction or "").strip().lower()
    if direction and direction not in DIRECTIONS:
        print(f"направление «{direction}» не из списка {', '.join(DIRECTIONS)}")
        return 1

    used = st.ids_used()
    fid = st.next_id("F", used)
    rel = f"{FILES_DIR}/{fid}.jpg"
    source_title = ""
    if args.source:
        source_title = ensure_source(args.source, index, url=args.url or "", dry_run=args.dry_run)

    front: dict = {
        "type": "фотография",
        "id": fid,
        "aliases": [],
        "дата": date,
        "датировка_текстом": args.date_text,
        "автор": args.author,
        "изображает": shows,
        "улица": street,
        "координаты": coords,
        "направление": direction,
        "файл": rel,
        "лицензия": args.license,
        "автор_фото": args.author_photo or "",
        "источник_фото": f"[[{source_title}]]" if source_title else "",
        "pastvu": int(args.pastvu) if args.pastvu else None,
        "commons": args.commons,
        "telegram": int(args.telegram) if args.telegram else None,
        "ссылка": args.url,
        "tags": ["фотография"],
    }
    front = {k: v for k, v in front.items() if v not in (None, "", [])}

    if args.dry_run:
        print(f"будет создана карточка «{title}» ({fid}), файл {rel}")
        print(st.dump_front(st._ordered(front)))
        return 0

    dst = photos_dir() / rel
    w, h, resized = _shrink(src, dst)
    size_kb = dst.stat().st_size // 1024
    original = _keep_original(src, fid)
    path, status = st.write_card(FOLDER, title, front, _body(front, title, args.basis))
    print(f"{status}: {path.relative_to(st.ROOT)} ({w}×{h}{', уменьшено' if resized else ''}, "
          f"{size_kb} КБ)")
    if size_kb * 1024 > MAX_BYTES:
        print(f"  файл больше {MAX_BYTES // 1024} КБ — уменьшите исходник")
    print(f"оригинал: {original.relative_to(st.ROOT)}")
    if not shows:
        print("  «изображает» пусто — карточка не попадёт в блоки «Фотографии» у объектов")
    if coords is None:
        print("  координат нет — на «Карте Тамбова» снимка не будет")
    return 0


# --- list / check -------------------------------------------------------

def cmd_list(args) -> int:
    cards = photo_cards()
    if not cards:
        print("карточек-фотографий пока нет")
        return 0
    print(f"{'id':<7} {'дата':<11} {'название':<44} {'файл':<5} изображает")
    for card in sorted(cards, key=lambda c: (_front_year(c.front)[0] or 9999, c.title)):
        front = card.front
        date = str(front.get("дата") or "")
        has_file = "да" if front.get("файл") else ("ссылка" if front.get("лицензия") == LICENSE_LINK else "нет")
        shows = ", ".join(_names(front.get("изображает")))[:40]
        print(f"{card.id:<7} {date:<11} {card.title[:43]:<44} {has_file:<5} {shows}")
    return 0


def cmd_check(args) -> int:
    problems = 0
    for card in photo_cards():
        front = card.front
        notes: list[str] = []
        if not front.get("дата") and not front.get("датировка_текстом"):
            notes.append("нет даты")
        if not front.get("координаты"):
            notes.append("нет координат")
        if not _names(front.get("изображает")):
            notes.append("не указано, что на фото")
        if not front.get("лицензия"):
            notes.append("нет лицензии")
        rel = str(front.get("файл") or "")
        if rel:
            path = photos_dir() / rel
            if not path.exists():
                notes.append(f"файла нет: данные/фотографии/{rel}")
            elif path.stat().st_size > MAX_BYTES:
                notes.append(f"файл {path.stat().st_size // 1024} КБ — больше {MAX_BYTES // 1024} КБ")
        if not notes:
            continue
        problems += 1
        print(f"{card.id} {card.title}: " + "; ".join(notes))
    print(f"карточек фото: {len(photo_cards())}, с замечаниями: {problems}")
    return 0


# --- commons ------------------------------------------------------------

def _fetch_json(url: str, cache_name: str, params: dict, pause: float = 0.3) -> dict:
    """GET к API с кэшем в raw/импорт/ (повторный запуск работает без сети)."""
    cache_path = CACHE / cache_name
    if cache_path.exists():
        return json.loads(cache_path.read_text(encoding="utf-8"))
    full = url + "?" + urllib.parse.urlencode(params)
    last: Exception | None = None
    for attempt in range(4):
        try:
            req = urllib.request.Request(full, headers=UA)
            with urllib.request.urlopen(req, timeout=60) as resp:
                payload = json.loads(resp.read())
            break
        except Exception as exc:  # сеть/лимиты
            last = exc
            print(f"  запрос не прошёл ({exc}), ждём…", file=sys.stderr)
            time.sleep(3 * (attempt + 1))
    else:
        raise RuntimeError(f"не дождались ответа {url}: {last}")
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    cache_path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    time.sleep(pause)
    return payload


def _commons_members(category: str) -> list[str]:
    titles: list[str] = []
    cont: dict = {}
    while True:
        params = {"action": "query", "list": "categorymembers", "cmtitle": category,
                  "cmtype": "file", "cmlimit": "500", "format": "json"}
        params.update(cont)
        key = hashlib.md5((category + json.dumps(cont, sort_keys=True)).encode()).hexdigest()[:10]
        payload = _fetch_json(COMMONS_API, f"commons-фото/cat-{key}.json", params)
        titles += [m["title"] for m in payload.get("query", {}).get("categorymembers", [])]
        if "continue" in payload:
            cont = payload["continue"]
        else:
            return titles


MONTHS = {"january": 1, "february": 2, "march": 3, "april": 4, "may": 5, "june": 6,
          "july": 7, "august": 8, "september": 9, "october": 10, "november": 11, "december": 12}


def _clean_markup(text: str) -> str:
    text = re.sub(r"<[^>]+>", " ", str(text))
    return re.sub(r"\s+", " ", text.replace("&amp;", "&").replace("&nbsp;", " ")).strip()


def _date_from_commons(raw: str) -> str:
    """`1860s`, `between 1890 and 1900`, `1911-05-02` → формат дат вики (или пусто)."""
    text = str(raw).strip()
    if not text:
        return ""
    m = re.search(r"(\d{4})-(\d{2})-(\d{2})", text)
    if m:
        return f"{m.group(1)}-{m.group(2)}-{m.group(3)}"
    m = re.search(r"(\d{4})s", text)
    if m:
        return f"~{m.group(1)}"
    m = re.search(r"(?:between\s+)?(\d{4})\s*(?:and|[-–—])\s*(\d{4})", text)
    if m and m.group(1) != m.group(2):
        return f"{m.group(1)}-{m.group(2)}"
    m = re.search(r"(\d{4})", text)
    if m:
        return m.group(1)
    return ""


def _commons_files(titles: list[str]) -> dict[str, dict]:
    """imageinfo: {название файла: {url, лицензия, автор, дата, описание}}."""
    out: dict[str, dict] = {}
    batch_size = 25
    for start in range(0, len(titles), batch_size):
        batch = titles[start:start + batch_size]
        key = hashlib.md5("|".join(batch).encode()).hexdigest()[:10]
        params = {"action": "query", "format": "json", "prop": "imageinfo",
                  "iiprop": "url|extmetadata", "iiurlwidth": str(MAX_SIDE),
                  "iiextmetadatafilter": "LicenseShortName|Artist|DateTimeOriginal|ImageDescription|ObjectName",
                  "titles": "|".join(batch)}
        payload = _fetch_json(COMMONS_API, f"commons-фото/info-{key}.json", params)
        for page in payload.get("query", {}).get("pages", {}).values():
            if "imageinfo" not in page:
                continue
            info = page["imageinfo"][0]
            meta = info.get("extmetadata", {})

            def val(field: str) -> str:
                return _clean_markup(meta.get(field, {}).get("value", ""))

            name = page["title"].split(":", 1)[1]
            out[name] = {
                "url": info.get("url", ""),
                "thumb": info.get("thumburl") or info.get("url", ""),
                "лицензия": val("LicenseShortName"),
                "автор": val("Artist"),
                "дата": _date_from_commons(val("DateTimeOriginal")),
                "описание": val("ImageDescription"),
                "название": val("ObjectName"),
            }
    return out


def _download(url: str, dst: Path) -> bool:
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=120) as resp:
        data = resp.read()
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_bytes(data)
    return True


def _commons_key(name: str) -> str:
    """Имя файла Викисклада без префикса `File:` и с пробелами вместо подчёркиваний."""
    text = str(name or "").strip()
    if text.lower().startswith("file:"):
        text = text.split(":", 1)[1]
    return text.replace("_", " ").strip().lower()


def _commons_title(name: str, meta: dict) -> str:
    """Черновое имя карточки по названию файла на Викискладе."""
    base = name
    base = re.sub(r"\.(jpe?g|png|gif|tiff?|webp)$", "", base, flags=re.I)
    base = re.sub(r"\s*\(\d{4}s?,?[^)]*Goskatalog[^)]*\)", "", base, flags=re.I)
    base = base.replace("_", " ").strip()
    return base[:110].strip()


def cmd_commons(args) -> int:
    known = {_commons_key(c.front.get("commons")) for c in photo_cards()
             if str(c.front.get("commons") or "").strip()}
    titles: list[str] = []
    for category in args.category or COMMONS_CATEGORIES:
        got = _commons_members(category)
        print(f"  {category}: файлов {len(got)}")
        titles += got
    titles = list(dict.fromkeys(titles))
    print(f"файлов к разбору: {len(titles)}")
    if not titles:
        return 0
    info = _commons_files(titles)
    index = st.build_index(st.iter_cards())
    commons_src = "Викисклад" if args.dry_run else ensure_source("Викисклад", index)
    made = skipped_license = skipped_dup = 0
    for name, meta in sorted(info.items()):
        if _commons_key(name) in known:
            skipped_dup += 1
            continue
        if not FREE_LICENSE_RE.match(meta["лицензия"] or ""):
            skipped_license += 1
            continue
        if args.limit and made >= args.limit:
            break
        year, _ = _front_year({"дата": meta["дата"]})
        title = _commons_title(name, meta)
        if not title:
            continue
        if year and not re.search(r"\d{4}", title):
            title = f"{title} ({year})"
        title = st.sanitize_title(title)
        if (photos_dir() / (title + ".md")).exists():
            skipped_dup += 1
            continue
        if args.dry_run:
            print(f"  возьмём: {name} — {meta['лицензия']} — {meta['дата']} → {title}")
            made += 1
            continue
        fid = st.next_id("F", st.ids_used())
        rel = f"{FILES_DIR}/{fid}.jpg"
        tmp = st.RAW / "фото" / fid / "commons-original.jpg"
        try:
            _download(meta["thumb"], tmp)
            w, h, _ = _shrink(tmp, photos_dir() / rel)
        except Exception as exc:
            print(f"  не скачалось {name}: {exc}")
            continue
        front: dict = {
            "type": "фотография",
            "id": fid,
            "aliases": [],
            "дата": meta["дата"],
            "автор": "",
            "автор_фото": meta["автор"][:200],
            "изображает": [],
            "файл": rel,
            "лицензия": meta["лицензия"],
            "источник_фото": f"[[{commons_src}]]",
            "commons": "File:" + name,
            "tags": ["фотография"],
        }
        front = {k: v for k, v in front.items() if v not in (None, "", [])}
        path, status = st.write_card(FOLDER, title, front, _body(front, title))
        made += 1
        print(f"  {status}: {path.relative_to(st.ROOT)} — {meta['лицензия']}, {w}×{h}")
    print(f"заведено карточек: {made}, пропущено (лицензия): {skipped_license}, "
          f"уже было: {skipped_dup}")
    if made:
        print("проверьте описания и «изображает» руками: tmb photo check")
    return 0


# --- pastvu -------------------------------------------------------------

def _pastvu_cache() -> dict[int, dict]:
    """Уникальные снимки из кэша `raw/импорт/pastvu/*.json`: {cid: запись}."""
    out: dict[int, dict] = {}
    folder = CACHE / "pastvu"
    if not folder.exists():
        return out
    for path in sorted(folder.glob("*.json")):
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        for photo in payload.get("result", {}).get("photos", []) or []:
            cid = photo.get("cid")
            if cid is None:
                continue
            prev = out.get(cid)
            if prev is None or (photo.get("year") and not prev.get("year")):
                out[int(cid)] = photo
    return out


def cmd_pastvu(args) -> int:
    photos = _pastvu_cache()
    print(f"снимков PastVu в кэше: {len(photos)}")
    if args.adopt:
        return _pastvu_adopt(photos, args)
    cards = [c for c in st.iter_cards() if _coords(c.front.get("координаты"))]
    if not cards:
        print("нет карточек с координатами")
        return 0
    coords = [(c, *_coords(c.front.get("координаты"))) for c in cards]
    rows: list[tuple[float, int, dict, st.Card]] = []
    for cid, photo in photos.items():
        geo = _coords(photo.get("geo"))
        if not geo:
            continue
        best_card, best_dist = None, 1e9
        for card, lat, lon in coords:
            # грубая отсечка по градусам: 1° ≈ 111 км
            if abs(lat - geo[0]) > 0.01 or abs(lon - geo[1]) > 0.01:
                continue
            dist = haversine(lat, lon, geo[0], geo[1])
            if dist < best_dist:
                best_card, best_dist = card, dist
        if best_card is not None and best_dist <= args.radius:
            rows.append((best_dist, cid, photo, best_card))
    rows.sort(key=lambda r: (r[3].title, r[0]))
    lines = ["| Год | Снимок | До карточки | Ближайшее | Ссылка |", "| --- | --- | --- | --- | --- |"]
    for dist, cid, photo, card in rows:
        title = re.sub(r"\s+", " ", str(photo.get("title") or "—")).replace("|", "/")
        lines.append(f"| {photo.get('year') or '—'} | {title} | {dist:.0f} м | [[{card.title}]] | "
                     f"[{cid}](https://pastvu.com/p/{cid}) |")
    body = ("Снимки участников проекта [PastVu](https://pastvu.com/), лежащие в "
            f"{args.radius} м от карточек с координатами. Файлы не копируем: лицензии разные — "
            "только ссылки.\n\n"
            "Завести карточку-ссылку: `tmb photo pastvu --adopt <cid>`; файл — после разрешения "
            "автора: `tmb photo add <файл> --pastvu <cid> --лицензия \"разрешение автора\"`.\n\n"
            + "\n".join(lines))
    if args.dry_run:
        print(f"кандидатов: {len(rows)}")
        return 0
    path = _write_service("Фото — кандидаты", "Фото — кандидаты", body)
    print(f"кандидатов: {len(rows)} → {path.relative_to(st.ROOT)}")
    return 0


def _pastvu_adopt(photos: dict[int, dict], args) -> int:
    cid = int(args.adopt)
    photo = photos.get(cid)
    if photo is None:
        print(f"снимка {cid} нет в кэше PastVu (raw/импорт/pastvu/)")
        return 1
    cards = photo_cards()
    if any(str(c.front.get("pastvu") or "") == str(cid) for c in cards):
        print(f"карточка со снимком {cid} уже есть")
        return 0
    year = photo.get("year")
    date = str(year) if isinstance(year, (int, str)) and str(year).isdigit() else ""
    name = re.sub(r"\s+", " ", str(photo.get("title") or "Фото с PastVu")).strip()
    title = st.sanitize_title(f"{name} ({date})" if date else name)
    if (photos_dir() / (title + ".md")).exists():
        title = st.sanitize_title(f"{title} — PastVu {cid}")
    geo = _coords(photo.get("geo")) or []
    index = st.build_index(st.iter_cards())
    source_title = ensure_source("PastVu", index, dry_run=args.dry_run)
    front: dict = {
        "type": "фотография",
        "id": st.next_id("F", st.ids_used()),
        "aliases": [],
        "дата": date,
        "изображает": [],
        "координаты": geo,
        "направление": str(photo.get("dir") or "").lower(),
        "лицензия": LICENSE_LINK,
        "источник_фото": f"[[{source_title}]]",
        "pastvu": cid,
        "ссылка": f"https://pastvu.com/p/{cid}",
        "tags": ["фотография", "PastVu"],
    }
    front = {k: v for k, v in front.items() if v not in (None, "", [])}
    body = (f"Снимок из проекта [PastVu](https://pastvu.com/p/{cid}); файл у нас не хранится — "
            "лицензия у авторов разная. Нужно описание и привязка к зданиям.[^1]\n\n"
            "## Источники\n\n[^1]: " + _source_note(front) + "\n")
    if args.dry_run:
        print(st.dump_front(st._ordered(front)))
        return 0
    path, status = st.write_card(FOLDER, title, front, body)
    print(f"{status}: {path.relative_to(st.ROOT)}")
    return 0


# --- blocks (блок «Фотографии» в карточках) -----------------------------

def _by_target(photos: list[st.Card], index: dict) -> dict[str, list[st.Card]]:
    """{каноническое имя карточки: [фото, …]} по полю `изображает`."""
    out: dict[str, list[st.Card]] = collections.defaultdict(list)
    for photo in photos:
        for name in _names(photo.front.get("изображает")):
            card = st.resolve(name, index)
            key = card.title if card is not None else name
            if photo not in out[key]:
                out[key].append(photo)
    return out


def _photo_line(photo: st.Card) -> str:
    front = photo.front
    year, _ = _front_year(front)
    label = str(year) if year else str(front.get("датировка_текстом") or "").strip()
    if front.get("файл"):
        line = f"[[{photo.title}]]"
    else:
        url = str(front.get("ссылка") or "")
        line = f"[{photo.title}]({url}) — файла нет" if url else f"[[{photo.title}]]"
    return f"- {label} — {line}" if label else f"- {line}"


def build_blocks(dry_run: bool = False) -> int:
    """Блок `<!-- tmb:auto:фото -->` в карточках объектов и персон."""
    cards = st.iter_cards()
    index = st.build_index(cards)
    photos = [c for c in cards if c.type == "фотография"]
    targets = _by_target(photos, index)
    changed = with_photos = 0
    for card in cards:
        if card.type == "фотография":
            continue
        related = sorted(targets.get(card.title, []),
                         key=lambda c: (_front_year(c.front)[0] or 9999, c.title))
        body = BLOCK_RE.sub("", card.body).rstrip("\n")
        if related:
            with_photos += 1
            lines = [_photo_line(p) for p in related[:8]]
            if len(related) > 8:
                lines.append("- … ещё " + f"{len(related) - 8} — см. [[Фотографии по годам]]")
            block = ("<!-- tmb:auto:фото -->\n"
                     f"## Фотографии ({len(related)})\n\n" + "\n".join(lines) + "\n"
                     "<!-- /tmb:auto:фото -->")
            if "## Источники" in body:
                head, tail = body.split("## Источники", 1)
                body = head.rstrip() + "\n\n" + block + "\n\n## Источники" + tail
            else:
                body = body.rstrip() + "\n\n" + block
        if body.strip() != card.body.strip():
            changed += 1
            if dry_run:
                continue
            card.body = body + "\n"
            card.front["updated"] = st.today()
            card.path.write_text(st.render(st._ordered(card.front), card.body), encoding="utf-8")
    print(f"фото в карточках: у {with_photos} карточек, обновлено {changed}")
    return 0


# --- карта (photo-map.json) и страница по годам -------------------------

def _map_entry(card: st.Card) -> dict | None:
    front = card.front
    coords = _coords(front.get("координаты"))
    if not coords:
        return None
    year, approx = _front_year(front)
    rel = str(front.get("файл") or "")
    entry = {
        "id": card.id,
        "title": card.title,
        "year": year,
        "approx": approx,
        "date": str(front.get("дата") or front.get("датировка_текстом") or ""),
        "lat": coords[0],
        "lon": coords[1],
        "dir": str(front.get("направление") or "").lower() or None,
        "thumb": _site_path(f"{FOLDER}/{rel}") if rel else None,
        "url": str(front.get("ссылка") or "") or None,
        "license": str(front.get("лицензия") or ""),
    }
    targets = []
    for name in _names(front.get("изображает")):
        targets.append(name)
    if targets:
        entry["targets"] = targets
    return {k: v for k, v in entry.items() if v not in (None, "", [])}


def _lost_entries() -> list[dict]:
    """Утраченные и повреждённые здания для слоя «Карта Тамбова»."""
    out: list[dict] = []
    for card in st.iter_cards():
        status = str(card.front.get("статус") or "")
        if status not in (st.STATUS_GONE | st.STATUS_DAMAGED):
            continue
        coords = _coords(card.front.get("координаты"))
        if not coords:
            continue
        raw = str(card.front.get("утрачено_год") or "").strip("~?")
        m = re.match(r"^(\d{4})", raw)
        entry = {
            "title": card.title,
            "lat": coords[0],
            "lon": coords[1],
            "status": status,
            "year": int(m.group(1)) if m else None,
            "cause": str(card.front.get("причина_утраты") or "") or None,
        }
        out.append({k: v for k, v in entry.items() if v is not None})
    out.sort(key=lambda e: (e.get("year") or 9999, e["title"]))
    return out


def _map_payload() -> tuple[dict, dict[str, int]]:
    """Данные `photo-map.json` (наши фото, слой PastVu, утраченные) и их счётчики."""
    entries = [e for e in (_map_entry(c) for c in photo_cards()) if e]
    lost = _lost_entries()
    pastvu: list[dict] = []
    for cid, photo in sorted(_pastvu_cache().items()):
        geo = _coords(photo.get("geo"))
        if not geo:
            continue
        pastvu.append({
            "cid": cid,
            "title": re.sub(r"\s+", " ", str(photo.get("title") or ""))[:120],
            "year": photo.get("year") if isinstance(photo.get("year"), int) else None,
            "lat": geo[0],
            "lon": geo[1],
            "dir": str(photo.get("dir") or "").lower() or None,
        })
    payload = {
        "center": [52.7167, 41.4528],
        "zoom": 13,
        "photos": entries,
        "pastvu": pastvu,
        "lost": lost,
        "generated": st.today(),
    }
    counts = {"photos": len(entries), "pastvu": len(pastvu), "lost": len(lost)}
    return payload, counts


def map_counts() -> dict[str, int]:
    """Счётчики для страницы «Карта Тамбова»: карточки-фотографии, точки, слои."""
    _, counts = _map_payload()
    return {"cards": len(photo_cards()), **counts}


def build_map(dry_run: bool = False) -> int:
    """`site/static/tmb/photo-map.json`: наши фото + слой-ссылки PastVu + утраченные здания."""
    payload, counts = _map_payload()
    photos, pastvu, lost = counts["photos"], counts["pastvu"], counts["lost"]
    target = st.ROOT / "site" / "static" / "tmb" / "photo-map.json"
    if dry_run:
        print(f"photo-map.json: фото {photos}, PastVu {pastvu}, "
              f"утраченных зданий {lost} (не записано)")
        return 0
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    print(f"photo-map.json: фото {photos}, слой PastVu {pastvu}, "
          f"утраченных зданий {lost} → {target.relative_to(st.ROOT)}")
    return 0


def build_years() -> int:
    """Служебная страница «Фотографии по годам»: десятилетия и ссылки на снимки."""
    photos = photo_cards()
    if not photos:
        return _write_service_years("Фотографий пока нет: `tmb photo add` или `tmb photo commons`.")
    buckets: dict[str, list[st.Card]] = collections.defaultdict(list)
    for photo in photos:
        year, _ = _front_year(photo.front)
        key = f"{(year // 10) * 10}-е" if year else "Без даты"
        buckets[key].append(photo)
    lines: list[str] = []
    for key in sorted(buckets, key=lambda k: (k == "Без даты", k)):
        group = sorted(buckets[key], key=lambda c: (_front_year(c.front)[0] or 9999, c.title))
        lines.append(f"## {key} ({len(group)})")
        lines.append("")
        for photo in group:
            date, _ = _front_year(photo.front)
            lines.append(f"- {date} — [[{photo.title}]]" if date else f"- [[{photo.title}]]")
        lines.append("")
    return _write_service_years("\n".join(lines))


def _write_service_years(body: str) -> int:
    path = _write_service("Фотографии по годам", "Фотографии по годам", body)
    print(f"страница фото по годам → {path.relative_to(st.ROOT)}")
    return 0


# --- разбор аргументов --------------------------------------------------

def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="tmb photo", description="Фотослой вики")
    sub = parser.add_subparsers(dest="action", required=True)

    p = sub.add_parser("add", help="добавить снимок: карточка + рабочая копия файла")
    p.add_argument("file", help="файл скана или фотографии")
    p.add_argument("--название", dest="title", help="название карточки (по умолчанию имя файла)")
    p.add_argument("--год", "--дата", dest="date", help="дата по формату SCHEMA: 1912, ~1912, 1910-1915")
    p.add_argument("--датировка-текстом", dest="date_text", help="словами: нач. XX в.")
    p.add_argument("--изображает", dest="shows", action="append", default=[],
                   help="что видно на снимке (имя карточки, адрес) — можно несколько раз")
    p.add_argument("--улица", dest="street")
    p.add_argument("--автор", dest="author", help="фотограф (викиссылка или текст)")
    p.add_argument("--автор-фото", dest="author_photo")
    p.add_argument("--координаты", dest="coords", help="точка съёмки: «52.7141,41.4607»")
    p.add_argument("--точка", dest="point", help="имя карточки или адрес, откуда снят кадр")
    p.add_argument("--направление", dest="direction", help="n|ne|e|se|s|sw|w|nw")
    p.add_argument("--лицензия", dest="license", required=True,
                   help="public domain | CC BY-SA 4.0 | разрешение автора …")
    p.add_argument("--источник-фото", dest="source", help="имя карточки источника")
    p.add_argument("--pastvu", dest="pastvu", help="cid снимка на PastVu")
    p.add_argument("--commons", dest="commons", help="имя файла на Викискладе")
    p.add_argument("--telegram", dest="telegram", help="id поста в Telegram-канале")
    p.add_argument("--основание", dest="basis",
                   help="основание лицензии словами (год смерти автора, дата обнародования)")
    p.add_argument("--ссылка", dest="url")
    p.add_argument("--dry-run", action="store_true")
    p.set_defaults(func=cmd_add)

    p = sub.add_parser("list", help="таблица карточек-фотографий")
    p.set_defaults(func=cmd_list)

    p = sub.add_parser("check", help="чего не хватает в карточках фото")
    p.set_defaults(func=cmd_check)

    p = sub.add_parser("commons", help="старые фото со Викисклада (свободные лицензии)")
    p.add_argument("--категория", dest="category", action="append", default=[],
                   help="категория Викисклада (по умолчанию исторические фото Тамбова)")
    p.add_argument("--limit", type=int, default=0, help="сколько карточек завести за прогон")
    p.add_argument("--dry-run", action="store_true")
    p.set_defaults(func=cmd_commons)

    p = sub.add_parser("pastvu", help="кандидаты из кэша PastVu (ссылки) и --adopt <cid>")
    p.add_argument("--radius", type=float, default=80.0, help="радиус до карточки, м")
    p.add_argument("--adopt", help="завести карточку-ссылку для снимка PastVu по cid")
    p.add_argument("--dry-run", action="store_true")
    p.set_defaults(func=cmd_pastvu)

    p = sub.add_parser("blocks", help="блок «Фотографии» в карточках объектов")
    p.add_argument("--dry-run", action="store_true")
    p.set_defaults(func=lambda a: build_blocks(a.dry_run))

    p = sub.add_parser("map", help="site/static/tmb/photo-map.json")
    p.add_argument("--dry-run", action="store_true")
    p.set_defaults(func=lambda a: build_map(a.dry_run))

    p = sub.add_parser("years", help="служебная страница «Фотографии по годам»")
    p.set_defaults(func=lambda a: build_years())

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

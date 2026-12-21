#!/usr/bin/env python3
"""Telegram-канал «Старый Тамбов»: фото из публичной ленты — `tmb telegram`.

Публичное веб-превью канала https://t.me/s/<канал> отдаётся без входа в Telegram:
id публикации, дата поста, подпись (место и вид, «Автор: …», «Фото 1979 г.») и
прямые ссылки на снимки (cdn…telesco.pe). Команда кэширует разобранные посты в
`raw/импорт/telegram/<канал>/`, пишет служебную страницу «Фото — Telegram» и
умеет завести карточку-ссылку на публикацию.

  tmb telegram                 — разобрать ленту в кэш и обновить кандидатов
  tmb telegram --pages 2       — только первые N страниц ленты (по 20 постов)
  tmb telegram --refresh       — перекачать страницы, не веря кэшу
  tmb telegram --download      — скачать снимки в raw/…/files/ (только для просмотра)
  tmb telegram --list          — напечатать разобранные посты
  tmb telegram --adopt 257     — карточка «фотография» со ссылкой на публикацию

Лицензии на снимки канал не указывает, поэтому в вики файлы не кладём
(SCHEMA.md: «нет лицензии — нет файла»): карточка получает `лицензия: ссылка`,
`telegram: <id поста>` и `ссылка` на публикацию; скачанные для просмотра
оригиналы остаются в `raw/импорт/telegram/<канал>/files/`.
"""
from __future__ import annotations

import argparse
import html
import json
import re
import sys
import time
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import tmb_photo as ph  # noqa: E402
import tmb_store as st  # noqa: E402

CHANNEL = "old_tambov"
CHANNEL_URL = "https://t.me/old_tambov"
CACHE = st.RAW / "импорт" / "telegram"
UA = {"User-Agent": "tmb-wiki/0.1 (Tambov history wiki; python-urllib)"}
SOURCE_NAME = "Старый Тамбов (Telegram)"
SERVICE_PAGE = "Фото — Telegram"
PAGE_PAUSE = 1.0       # пауза между страницами ленты, с
FETCH_ATTEMPTS = 3

MESSAGE_SPLIT_RE = re.compile(r'(?=<div class="tgme_widget_message_wrap)')
POST_RE = re.compile(r'data-post="([^"/]+)/(\d+)"')
PHOTO_ANCHOR_RE = re.compile(r'<a class="tgme_widget_message_photo_wrap[^"]*"[^>]*>')
BG_RE = re.compile(r"background-image:url\('([^']+)'\)")
TIME_RE = re.compile(r'<time datetime="([^"]+)"')
TEXT_RE = re.compile(
    r'<div class="tgme_widget_message_text[^"]*"[^>]*>(.*?)</div>', re.S)
BEFORE_RE = re.compile(r'data-before="(\d+)"')

MONTHS = {
    "января": 1, "февраля": 2, "марта": 3, "апреля": 4, "мая": 5, "июня": 6,
    "июля": 7, "августа": 8, "сентября": 9, "октября": 10, "ноября": 11, "декабря": 12,
    "январь": 1, "февраль": 2, "март": 3, "апрель": 4, "май": 5, "июнь": 6,
    "июль": 7, "август": 8, "сентябрь": 9, "октябрь": 10, "ноябрь": 11, "декабрь": 12,
}
COMPASS = {
    "северо-восток": "ne", "северо-запад": "nw",
    "юго-восток": "se", "юго-запад": "sw",
    "север": "n", "юг": "s", "восток": "e", "запад": "w",
}
DIRECTION_RE = re.compile(
    r"(?:вид|взгляд|смотрит|снято)[^.]{0,60}?\bна\s+"
    r"(северо-восток|северо-запад|юго-восток|юго-запад|север|юг|восток|запад)\b",
    re.I,
)
APPROX_RE = re.compile(
    r"^(?:нач\.|начала|середин[аы]|кон[её]ц|конца|второй половины|первой половины)\s+"
    r"(?:\d{4}\s*[-–—]\s*)?(\d{4})(?:\s*[-–—]\s*(?:\d{4}|\d{2}))?-?х\b"
)
DATE_ONLY_RE = re.compile(r"^~?\d{4}(?:\s*[-–—]\s*(?:\d{4}|\d{2}))?(?:\s*гг?\.?)?$")
DATE_WORDS_RE = re.compile(
    r"^\d{1,2}\s+[А-Яа-яЁёA-Za-z]+\s+\d{4}(?:\s*(?:г\.|года))?$")
AUTHOR_RE = re.compile(r"^Автор[:\s]+(.+)$")
PHOTO_LINE_RE = re.compile(r"^Фото[:\s]+(.+)$")
SIGN_RE = re.compile(r"\s*Старый Тамбов\s*🐝?\s*$")


# --- разбор подписи -----------------------------------------------------

def clean_text(fragment: str) -> str:
    """HTML фрагмента `tgme_widget_message_text` → строки подписи без тегов."""
    text = re.sub(r"<br\s*/?>", "\n", fragment or "")
    text = re.sub(r"</?pre[^>]*>", "", text)
    text = re.sub(r"<[^>]+>", "", text)
    text = html.unescape(text)
    lines = [re.sub(r"[ \t\u00a0]+", " ", line).strip() for line in text.splitlines()]
    lines = [line for line in lines if line]
    while lines:
        tail = lines[-1]
        trimmed = SIGN_RE.sub("", tail).strip()
        if trimmed != tail:
            if trimmed:
                lines[-1] = trimmed
            else:
                lines.pop()
            continue
        if tail == "VIEW IN TELEGRAM" or tail.startswith("Please open Telegram"):
            lines.pop()
            continue
        break
    return "\n".join(lines)


def parse_date(raw: str) -> tuple[str, str]:
    """Строка даты из подписи → (дата по SCHEMA, датировка_текстом)."""
    orig = re.sub(r"\s+", " ", str(raw or "")).strip()
    text = orig.strip(".,")
    if not text:
        return "", ""
    low = text.lower()
    low = re.sub(r"\s*\([^)]*\)", "", low).strip()      # «(19 лет назад)»
    low = re.sub(r"\s*(?:гг?\.?|года|годов|годы)$", "", low).strip(" .,")
    if not low:
        return "", orig

    # 16.08.1949
    m = re.fullmatch(r"(\d{1,2})\.(\d{1,2})\.(\d{4})", low)
    if m:
        day, month, year = int(m.group(1)), int(m.group(2)), int(m.group(3))
        if 1 <= month <= 12 and 1 <= day <= 31:
            return f"{year:04d}-{month:02d}-{day:02d}", ""
        return "", orig

    # «нач. 1930-х», «начала 1980-х», «второй половины 1940-х»
    m = APPROX_RE.match(low)
    if m:
        return f"~{m.group(1)}", orig

    # «1900-х», «1900-1910-х»
    m = re.fullmatch(r"(\d{4})(?:\s*[-–—]\s*(?:\d{4}|\d{2}))?-?х", low)
    if m:
        return f"~{m.group(1)}", orig

    # «7 ноября 1970-х»
    m = re.fullmatch(r"\d{1,2}\s+[а-яё]+\s+(\d{4})-?х", low)
    if m:
        return f"~{m.group(1)}", orig

    # «9-10 июня 1924», «1 мая 1970-1972», «16-18 мая 1982»
    m = re.fullmatch(
        r"(\d{1,2})(?:\s*[-–—]\s*\d{1,2})?\s+([а-яё]+)\s+"
        r"(\d{4})(?:\s*[-–—]\s*(\d{4}|\d{2}))?", low)
    if m and m.group(2) in MONTHS:
        if m.group(4):
            y1, y2 = int(m.group(3)), int(m.group(4))
            if len(m.group(4)) == 2:
                y2 += (y1 // 100) * 100
                if y2 < y1:
                    y2 += 100
            if y2 < y1:
                y1, y2 = y2, y1
            return f"{y1}-{y2}", orig
        year, month = int(m.group(3)), MONTHS[m.group(2)]
        if re.search(r"[-–—]", low):
            return f"{year:04d}-{month:02d}", orig
        return f"{year:04d}-{month:02d}-{int(m.group(1)):02d}", ""

    # «апреля 1950», «мая-июня 1900», «сентябрь-октябрь 1995»
    m = re.fullmatch(r"([а-яё]+)(?:\s*[-–—]\s*([а-яё]+))?\s+(\d{4})", low)
    if m and m.group(1) in MONTHS:
        if m.group(2):
            return m.group(3), orig
        return f"{m.group(3)}-{MONTHS[m.group(1)]:02d}", ""

    # «весны 1995», «лета 1980», «осени 1990», «зимы 1985»
    m = re.fullmatch(r"(?:весн[аы]|лет[ао]|осен[иь]|зим[аы])\s+(\d{4})", low)
    if m:
        return m.group(1), orig

    # «ранее 1915», «до 1915», «после 1915»
    m = re.fullmatch(r"(?:ранее|до|позднее|после)\s+(\d{4})", low)
    if m:
        return f"~{m.group(1)}", orig

    # «1931-32», «1918-1929»
    m = re.fullmatch(r"(\d{4})\s*[-–—]\s*(\d{4}|\d{2})", low)
    if m:
        y1, y2 = int(m.group(1)), int(m.group(2))
        if len(m.group(2)) == 2:
            y2 += (y1 // 100) * 100
            if y2 < y1:
                y2 += 100
        if y2 < y1:
            y1, y2 = y2, y1
        return f"{y1}-{y2}", ""

    # «2012, 2008»
    years = re.findall(r"\d{4}", low)
    if "," in low and len(years) >= 2:
        ys = sorted(int(y) for y in years)
        return f"{ys[0]}-{ys[-1]}", orig

    # «~1992», «2004»
    m = re.fullmatch(r"(~?)(\d{4})", low)
    if m:
        return m.group(1) + m.group(2), ""
    return "", orig


def parse_direction(text: str) -> str:
    """Код стороны света из фразы «вид на северо-восток» (иначе пусто)."""
    m = DIRECTION_RE.search(text or "")
    if not m:
        return ""
    return COMPASS.get(m.group(1).lower(), "")


ABBREV = {"ул", "пл", "д", "г", "гг", "им", "пр", "пер", "см", "рис", "с", "к",
          "в", "обл", "пос", "дер", "р", "оз", "кв", "корп", "стр", "лит", "м"}


def _sentence_cut(line: str, limit: int) -> int:
    """Индекс конца первого предложения (0 — не нашли): «ул.», «В.И.» не режем."""
    for m in re.finditer(r"[.!?](?=\s+[А-ЯЁA-Z0-9«\"(])", line):
        if m.start() > limit:
            break
        word_m = re.search(r"([A-Za-zА-Яа-яЁё0-9]+)[)\"»'\]]*$", line[:m.start()])
        word = word_m.group(1).lower() if word_m else ""
        if word in ABBREV or len(word) <= 1:
            continue
        return m.start()
    return 0


def _shorten(line: str, limit: int = 110) -> str:
    """Первая фраза строки, не длиннее limit знаков (по границе фразы/слова)."""
    line = re.sub(r"\s+", " ", line).strip()
    cut = _sentence_cut(line, limit)
    if cut:
        line = line[:cut]
    if len(line) > limit:
        line = line[:limit].rsplit(" ", 1)[0] or line[:limit]
    line = line.strip(" ,;:—-")
    if line.endswith("."):
        word_m = re.search(r"([A-Za-zА-Яа-яЁё0-9]+)\.$", line)
        word = word_m.group(1).lower() if word_m else ""
        if word not in ABBREV and len(word) > 1:
            line = line[:-1].strip()
    return line


def _date_phrase(lines: list[str]) -> str:
    for line in lines:
        m = PHOTO_LINE_RE.match(line)
        if m:
            return m.group(1).strip()
    for line in reversed(lines):
        if DATE_ONLY_RE.match(line) or DATE_WORDS_RE.match(line):
            return line.strip()
    return ""


def _title_line(lines: list[str], date_phrase: str) -> str:
    for line in lines:
        m = re.match(r"^На фото[:\s]+(.+)$", line)
        if m:
            return _shorten(m.group(1))
    for line in lines:
        if line == date_phrase.strip():
            continue
        if AUTHOR_RE.match(line) or PHOTO_LINE_RE.match(line):
            continue
        if DATE_ONLY_RE.match(line) or DATE_WORDS_RE.match(line):
            continue
        return _shorten(line)
    return ""


def parse_caption(text: str) -> dict:
    """Подпись поста → title, author, date (SCHEMA), date_text, direction."""
    lines = [ln.strip() for ln in (text or "").splitlines() if ln.strip()]
    author = ""
    for line in lines:
        m = AUTHOR_RE.match(line)
        if m:
            author = m.group(1).strip()
            break
    phrase = _date_phrase(lines)
    date, date_text = parse_date(phrase) if phrase else ("", "")
    if not date:
        album = re.search(r"Фотоальбом[^\n]*?(\d{4})\s*г", text or "")
        if album:
            date, date_text = album.group(1), album.group(0)
    return {
        "title": _title_line(lines, phrase),
        "author": author,
        "date": date,
        "date_text": date_text,
        "direction": parse_direction(text or ""),
    }


def parse_page(html_text: str, channel: str = CHANNEL) -> list[dict]:
    """Посты одной страницы t.me/s/<канал> (сообщения без поста пропускаются)."""
    posts: list[dict] = []
    for chunk in MESSAGE_SPLIT_RE.split(html_text or ""):
        meta = POST_RE.search(chunk)
        if not meta or meta.group(1) != channel:
            continue
        pid = int(meta.group(2))
        time_m = TIME_RE.search(chunk)
        text_m = TEXT_RE.search(chunk)
        text = clean_text(text_m.group(1)) if text_m else ""
        photos: list[dict] = []
        for anchor in PHOTO_ANCHOR_RE.finditer(chunk):
            tag = anchor.group(0)
            bg = BG_RE.search(tag)
            if not bg:
                continue
            cls_m = re.search(r'class="([^"]*)"', tag)
            classes = (cls_m.group(1) if cls_m else "").split()
            photos.append({
                "url": html.unescape(bg.group(1)),
                "blurred": "blured" in classes,
            })
        post = {
            "id": pid,
            "url": f"https://t.me/{channel}/{pid}",
            "datetime": time_m.group(1) if time_m else "",
            "text": text,
            "photos": photos,
            "video": bool(re.search(r"tgme_widget_message_video", chunk)),
        }
        post.update(parse_caption(text))
        posts.append(post)
    return posts


# --- сеть и кэш ---------------------------------------------------------

def _cache_dir(channel: str = CHANNEL) -> Path:
    return CACHE / channel


def _fetch(url: str, path: Path, refresh: bool = False, pause: float = 0.0) -> str:
    """Текст страницы: из кэша, иначе из сети (с повторами)."""
    if path.exists() and not refresh:
        return path.read_text(encoding="utf-8")
    last_exc: Exception | None = None
    for attempt in range(FETCH_ATTEMPTS):
        try:
            req = urllib.request.Request(url, headers=UA)
            with urllib.request.urlopen(req, timeout=45) as resp:
                text = resp.read().decode("utf-8", "replace")
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
            if pause:
                time.sleep(pause)
            return text
        except Exception as exc:  # сеть/лимиты — ждём и пробуем ещё
            last_exc = exc
            time.sleep(3 * (attempt + 1))
    raise RuntimeError(f"не скачалось {url}: {last_exc}")


def _next_before(html_text: str) -> str:
    found = BEFORE_RE.findall(html_text or "")
    return found[-1] if found else ""


def load_posts(channel: str = CHANNEL) -> dict[int, dict]:
    path = _cache_dir(channel) / "posts.json"
    if not path.exists():
        return {}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    out: dict[int, dict] = {}
    for key, value in raw.items():
        try:
            out[int(key)] = value
        except (TypeError, ValueError):
            continue
    return out


def fetch_channel(channel: str = CHANNEL, pages: int = 0,
                  refresh: bool = False) -> dict[int, dict]:
    """Разобрать ленту t.me/s/<канал> (со старых страниц по `?before=`) в кэш."""
    folder = _cache_dir(channel)
    folder.mkdir(parents=True, exist_ok=True)
    posts = load_posts(channel)
    before = ""
    seen_before: set[str] = set()
    page = 0
    while True:
        key = f"before_{before}" if before else "latest"
        url = f"https://t.me/s/{channel}" + (f"?before={before}" if before else "")
        html_text = _fetch(url, folder / f"page_{key}.html", refresh=refresh,
                           pause=PAGE_PAUSE)
        page += 1
        got = parse_page(html_text, channel)
        fresh = sum(1 for p in got if p["id"] not in posts)
        for post in got:
            posts[post["id"]] = post
        print(f"  страница {page} ({key}): постов {len(got)}, новых {fresh}")
        nxt = _next_before(html_text)
        if not got or not nxt or nxt in seen_before:
            break
        if pages and page >= pages:
            break
        seen_before.add(before)
        before = nxt
    payload = {str(k): v for k, v in sorted(posts.items())}
    (folder / "posts.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    return posts


# --- страница кандидатов, карточка-ссылка, выгрузка файлов --------------

def _adopted_map() -> dict[int, str]:
    """{id поста: имя карточки} для уже заведённых карточек-ссылок."""
    out: dict[int, str] = {}
    if not ph.photos_dir().exists():
        return out
    for card in ph.photo_cards():
        value = str(card.front.get("telegram") or "").strip()
        if value.isdigit():
            out[int(value)] = card.title
    return out


def _md_cell(value: str) -> str:
    return re.sub(r"\s+", " ", str(value)).replace("|", "/").strip() or "—"


def write_candidates(posts: dict[int, dict], channel: str = CHANNEL,
                     dry_run: bool = False) -> Path | None:
    """Служебная страница «Фото — Telegram»: посты с фото и ссылкой на пост."""
    adopted = _adopted_map()
    with_photo = [p for p in posts.values() if p.get("photos")]
    with_photo.sort(key=lambda p: p["id"], reverse=True)
    lines = [
        "| Год | Подпись | Автор | Пост | Карточка |",
        "| --- | --- | --- | --- | --- |",
    ]
    dated = authors = linked = 0
    for post in with_photo:
        date = post.get("date") or ""
        if date:
            dated += 1
        author = post.get("author") or ""
        if author:
            authors += 1
        card = adopted.get(int(post["id"]))
        if card:
            linked += 1
        lines.append(
            f"| {_md_cell(date)} | {_md_cell(post.get('title') or '—')} | "
            f"{_md_cell(author)} | [{post['id']}]({post['url']}) | "
            f"{'[[' + card + ']]' if card else '—'} |")
    body = (
        "Публичная лента канала [Старый Тамбов 🐝](https://t.me/old_tambov) в Telegram "
        "(`t.me/s/old_tambov`): посты со снимками, подписью (место и вид), автором и годом.\n\n"
        f"Постов с фото: **{len(with_photo)}** (с годом {dated}, с автором {authors}), "
        f"уже с карточкой-ссылкой: **{linked}**.\n\n"
        "Лицензии на снимки канал не указывает, поэтому файлы в вики не кладём "
        "(SCHEMA.md: «нет лицензии — нет файла») — только ссылку на публикацию:\n"
        "`tmb telegram --adopt <пост>` — карточка «фотография» с `лицензия: ссылка` и "
        "`telegram: <пост>`. Оригиналы для просмотра: `tmb telegram --download` → "
        "`raw/импорт/telegram/" + channel + "/files/`.\n\n"
        + "\n".join(lines))
    if dry_run:
        print(f"кандидатов: {len(with_photo)}, с карточкой: {linked}")
        return None
    path = ph._write_service(SERVICE_PAGE, SERVICE_PAGE, body)
    print(f"кандидатов: {len(with_photo)} (с карточкой-ссылкой {linked}) → "
          f"{path.relative_to(st.ROOT)}")
    return path


def adopt_post(posts: dict[int, dict], post_id: int, dry_run: bool = False) -> int:
    """Карточка-ссылка «фотография» на публикацию канала (`--adopt <пост>`)."""
    post = posts.get(int(post_id))
    if post is None:
        print(f"поста {post_id} нет в кэше — сначала `tmb telegram`")
        return 1
    url = post["url"]
    for card in ph.photo_cards():
        if str(card.front.get("telegram") or "") == str(post_id) \
                or str(card.front.get("ссылка") or "") == url:
            print(f"карточка на пост {post_id} уже есть: {card.rel}")
            return 0
    if not post.get("photos"):
        print(f"у поста {post_id} нет снимков — карточку не заводим")
        return 1
    index = st.build_index(st.iter_cards())
    source = ph.ensure_source(SOURCE_NAME, index, url=CHANNEL_URL, dry_run=dry_run)
    base = post.get("title") or "Снимок из Telegram"
    title = f"{base} ({post['date']})" if post.get("date") else base
    title = st.sanitize_title(title)
    if (ph.photos_dir() / f"{title}.md").exists():
        title = st.sanitize_title(f"{title} — Telegram {post_id}")
    front = {
        "type": "фотография",
        "id": st.next_id("F", st.ids_used()),
        "aliases": [],
        "дата": post.get("date") or "",
        "датировка_текстом": post.get("date_text") or "",
        "автор_фото": post.get("author") or "",
        "изображает": [],
        "направление": post.get("direction") or "",
        "лицензия": ph.LICENSE_LINK,
        "источник_фото": f"[[{source}]]",
        "telegram": int(post_id),
        "ссылка": url,
        "tags": ["фотография", "Telegram"],
    }
    front = {k: v for k, v in front.items() if v not in (None, "", [])}
    body = _adopt_body(front, post)
    if dry_run:
        print(st.dump_front(st._ordered(front)) + "\n" + body)
        return 0
    path, status = st.write_card(ph.FOLDER, title, front, body)
    note = ", ".join(x for x in (post.get("date"), post.get("author")) if x)
    print(f"{status}: {path.relative_to(st.ROOT)}" + (f" — {note}" if note else ""))
    return 0


def _adopt_body(front: dict, post: dict) -> str:
    text = post.get("text") or ""
    parts = [ph._lead(front)]
    if text:
        quote = "\n".join("> " + ln if ln else ">" for ln in text.splitlines())
        parts.append("Подпись публикации:\n\n" + quote)
    shots = []
    for i, shot in enumerate(post.get("photos") or [], 1):
        mark = " (скрыто, 18+)" if shot.get("blurred") else ""
        shots.append(f"- [снимок {i}]({shot['url']}){mark}")
    if shots:
        parts.append("Ссылки на снимки:\n\n" + "\n".join(shots))
    parts.append("## Источники\n\n[^1]: " + ph._source_note(front))
    return "\n\n".join(parts) + "\n"


def download_photos(posts: dict[int, dict], channel: str = CHANNEL,
                    limit: int = 0) -> int:
    """Скачать снимки в raw/…/files/<пост>-<n>.jpg — только для просмотра."""
    folder = _cache_dir(channel) / "files"
    folder.mkdir(parents=True, exist_ok=True)
    saved = skipped = failed = 0
    total = 0
    for post in sorted(posts.values(), key=lambda p: p["id"]):
        for i, shot in enumerate(post.get("photos") or [], 1):
            if limit and saved >= limit:
                break
            dst = folder / f"{post['id']:04d}-{i}.jpg"
            if dst.exists() and dst.stat().st_size > 0:
                skipped += 1
                continue
            try:
                req = urllib.request.Request(shot["url"], headers=UA)
                with urllib.request.urlopen(req, timeout=60) as resp:
                    data = resp.read()
                if not data:
                    raise ValueError("пустой ответ")
                dst.write_bytes(data)
                saved += 1
                total += len(data)
                time.sleep(0.15)
            except Exception as exc:  # одна битая ссылка не валит выгрузку
                failed += 1
                print(f"  не скачалось {post['id']}/{i}: {exc}")
    print(f"снимков: скачано {saved}, уже было {skipped}, ошибок {failed}, "
          f"{total / 1048576:.1f} МБ → {folder.relative_to(st.ROOT)}")
    return 0


def list_posts(posts: dict[int, dict], show: int = 0) -> int:
    rows = sorted(posts.values(), key=lambda p: p["id"], reverse=True)
    if show:
        rows = rows[:show]
    for post in rows:
        title = post.get("title") or "—"
        meta = ", ".join(x for x in (post.get("date"), post.get("author")) if x)
        print(f"{post['id']:>4} | {len(post.get('photos') or [])} фото | "
              f"{meta or '—'} | {title[:90]}")
    print(f"всего постов: {len(posts)}, с фото: "
          f"{sum(1 for p in posts.values() if p.get('photos'))}")
    return 0


# --- CLI ----------------------------------------------------------------

def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="tmb telegram",
                                     description="Фото из публичной ленты Telegram-канала")
    parser.add_argument("--channel", default=CHANNEL,
                        help="имя канала в t.me (по умолчанию old_tambov)")
    parser.add_argument("--pages", type=int, default=0,
                        help="сколько страниц ленты (по 20 постов) разобрать; 0 — все")
    parser.add_argument("--refresh", action="store_true",
                        help="перекачать страницы, не беря кэш")
    parser.add_argument("--download", action="store_true",
                        help="скачать снимки в raw/импорт/telegram/<канал>/files/")
    parser.add_argument("--limit", type=int, default=0,
                        help="сколько снимков скачать (с --download)")
    parser.add_argument("--adopt", help="id поста: завести карточку-ссылку «фотография»")
    parser.add_argument("--list", action="store_true", help="напечатать посты")
    parser.add_argument("--show", type=int, default=0, help="сколько постов в --list")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)

    cached = bool(load_posts(args.channel))
    if args.refresh or not cached or args.pages:
        posts = fetch_channel(args.channel, args.pages, args.refresh)
    else:
        posts = load_posts(args.channel)
    if not posts:
        print(f"постов нет в кэше ({_cache_dir(args.channel)})")
        return 1
    if args.list:
        return list_posts(posts, args.show)
    if args.download:
        return download_photos(posts, args.channel, args.limit)
    if args.adopt:
        if not str(args.adopt).isdigit():
            print(f"--adopt ждёт номер поста, а не «{args.adopt}»")
            return 1
        return adopt_post(posts, int(args.adopt), args.dry_run)
    with_photo = sum(1 for p in posts.values() if p.get("photos"))
    print(f"постов: {len(posts)}, с фото: {with_photo}")
    write_candidates(posts, args.channel, args.dry_run)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

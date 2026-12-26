#!/usr/bin/env python3
"""Аудиогид «Мобильный гид» администрации города Тамбова — `tmb mobgid`.

Страница комитета культуры (`city.tambov.gov.ru/.../turizm/mobilnyi-gid`) перечисляет
47 объектов проекта: у каждого название, адрес и ссылка на звуковой файл
`/fileadmin/user_upload/org/kk/mobilniy_gid/GID_<код>_<адрес>.WAV`. Код объекта — тот,
что на табличке рядом с федеральным номером 8-800-450-11-52; в нумерации кодов пропущен
13, поэтому с № 13 списка код идёт на единицу вперёд. Своей страницы у объектов нет,
поэтому ссылка в карточке — прямо на файл.

Кэш (в git не попадает): `raw/импорт/мобильный-гид/`
  страница.html — страница проекта как есть
  список.json   — разобранные строки таблицы (номер, код, название, адрес, ссылка)

Сопоставление — руками (GID_CARDS), ключ — код объекта; «Мобильный гид» называет объект
по прежнему владельцу или назначению, наша карточка — по названию ОКН. Ключи словаря
сверяются со списком страницы, а адрес объекта — с адресом карточки: расхождения и
объекты без карточки печатаются в отчёте.

  tmb mobgid                     — объекты, ссылки и куда они ложатся
  tmb mobgid --fetch             — перекачать страницу заново
  tmb mobgid --apply             — записать ссылки в поле `аудиогид` карточек
  tmb mobgid --apply --dry-run   — показать, что было бы записано
  tmb mobgid --audio             — звук к себе: WAV → m4a в site/static/tmb/audio/
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import urllib.parse
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import tmb_store as st  # noqa: E402

SITE = "https://city.tambov.gov.ru"
PAGE_PATH = "/departments/komitet-kultury/turizm/mobilnyi-gid"
PAGE_URL = SITE + PAGE_PATH
UA = {"User-Agent": "Mozilla/5.0 (compatible; tmb-wiki/0.1; Tambov history wiki)",
      "Accept": "text/html"}
CACHE = st.RAW / "импорт" / "мобильный-гид"
TIMEOUT = 60

# Строка таблицы: три ячейки, во второй — ссылка на .WAV, в имени файла код объекта.
ROW_RE = re.compile(r"<tr>(.*?)</tr>", re.S | re.I)
CELL_RE = re.compile(r"<td>(.*?)</td>", re.S | re.I)
WAV_RE = re.compile(r'href="([^"]*GID_(\d+)[^"]*\.wav)"', re.I | re.S)

# Код объекта («Мобильный гид») → наши карточки. Сверено глазами 2026-12-23.
# Коды — из имён файлов: GID 1–12 совпадают с номером строки, 13 пропущен,
# дальше код = № + 1. Подтверждения: № 5 — «Дом купца В.М. Селезнева, ныне Дворец
# бракосочетания» (страница «Достопримечательности» города); № 6 — «Гранд-отель» на углу
# Носовской и Дворянской, после ремонта 1898 г. — гостиница «Россия» (Тамбовская
# энциклопедия, «Гостиничное хозяйство»); № 9 — «Усадьба Гудовича (ныне узловая
# поликлиника РЖД)», Интернациональная, 93 (страница «Достопримечательности»).
GID_CARDS: dict[int, tuple[str, ...]] = {
    1: ("Здание Дворянского собрания",),                                   # Интернациональная, 15
    2: ("Здание гостиницы Никольских",),                                   # Интернациональная, 22
    # 3 — Тамбовская областная универсальная научная библиотека им. А.С. Пушкина,
    #     Интернациональная, 17 — карточки нет
    4: ("Кинотеатр «Родина»",),                                            # Интернациональная, 26
    5: ("Жилой дом купца В.М. Селезнёва",),                                # Интернациональная, 27А
    6: ("Доходный дом Е.К. Осиповой (Здание гостиницы «Россия» и Купеческого клуба)",),
    7: ("Крестьянский и дворянский поземельный банк",),                    # Интернациональная, 33
    8: ("Доходный дом С.Ф. Никифоровой (Здание женской гимназии Р.К. Ивановой)",),
    9: ("Здание гостиницы",),                                              # Интернациональная, 93
    10: ("Здание вокзала",),                                               # Привокзальная площадь
    11: ("Дом культуры «Знамя труда»",),                                   # Интернациональная, 118
    12: ("Здание Торгового дома «Шоршоров и С-я» и гостиницы «Европейская»",),
    # 14 (№ 13) — «Тамбовконцерт», Державинская, 5 — карточки нет
    15: ("Дом политического просвещения",),                               # Державинская, 3
    16: ("Жилой дом дворянина Г.В. Кондоиди, с 1880 г. - здание городской управы",),
    17: ("Здание Нарышкинской читальни",),                                 # Советская, 97
    18: ("Гостиный двор",),                                                # Советская, 101
    19: ("Здание почтовой конторы",),                                      # Октябрьская, 1
    20: ("Спасо-Преображенский собор",),                                   # Соборная площадь
    21: ("Ансамбль Носовской городской богадельни",),                      # Советская, 122-122А
    22: ("Жилой дом – дом купца Толмачева, Госбанк",),                     # Советская, 120
    23: ("Здание Тамбовского отделения Государственного банка",),         # Октябрьская, 7
    24: ("Здание общегородского назначения — окружной суд и присутственные места",),
    25: ("Здание мужской гимназии",),                                      # Советская, 116
    26: ("Здание общегородского назначения — публичная библиотека, музыкальные классы, историко-этнографический музей",),
    27: ("Здание института благородных девиц",),                           # Советская, 93
    28: ("Здание Реального училища имени императора Александра II",),      # Советская, 110
    29: ("Здание музыкального училища, где бывал композитор С.В. Рахманинов и выступали Ф.И. Шаляпин, Л.В. Собинов",),
    30: ("Усадьба губернатора Булгакова",),                                # Рахманинова, 3
    31: ("Питиримовская гимназия",),                                       # Рахманинова, 4
    32: ("Казанский монастырь",),                                          # М. Горького, 3
    33: ("Дом видного Тамбовского адвоката и революционера, члена партии социалистов-революционеров К.Н. Шатова",),
    34: ("Здание женской гимназии",),                                      # Советская, 108
    35: ("Здание губернской земской управы, где помещался первый губисполком",),
    36: ("Доходный дом П.С. Яковлева",),                                   # Советская, 88
    37: ("Здание духовной семинарии",),                                    # Набережная, 86
    38: ("Церковь Покрова Пресвятой Богородицы",),                         # Кронштадтская площадь
    39: ("Усадьба семьи Чичериных",),                                      # Советская, 63
    40: ("Дом Нарышкиной",),                                               # Советская, 80
    41: ("Римско-католический костёл Воздвижения Святого Креста",),       # Кронштадтская, 14
    42: ("Мариинский детский приют",),                                     # Советская, 59
    43: ("Аптека Карла Гакена",),                                          # Советская, 76
    44: ("Усадьба купца М.В. Асеева",),                                    # Гоголя, 1
    45: ("Жилой дом купца И.А. Суворова",),                                # Октябрьская, 16
    46: ("Городская усадьба купцов А.Ф. и С.Ф. Толмачёвых",),              # Коммунальная, 13
    47: ("Жилой дом с магазином купца А.Ф. Патутина",),                    # Коммунальная, 17-19
    48: ("Доходный дом купца С.М. Патутина",),                             # Коммунальная, 16 (аптека Лана)
}

# Спорное сопоставление и пропуски — печатаются в отчёте.
NOTES = {
    4: "«Мобильный гид» называет дом усадьбой богатого горожанина Н.Д. Матвеева; "
       "по этому адресу в реестре — кинотеатр «Родина» (1939-1941)",
    37: "у «Мобильного гида» адрес Набережная, 86 и домовая церковь Николая Чудотворца; "
        "у нас адрес карточки — Ленинградская, 1 / Набережная улица",
}

# Как в адресе объекта сокращена улица → как она записана в адресе карточки.
STREET_ALIASES = {
    "к маркса": "карла маркса",
    "м горького": "максима горького",
    "рахманинова": "сергея рахманинова",
}
STREET_WORDS = {"улица", "площадь", "переулок", "проезд", "бульвар", "шоссе",
                "набережная", "проспект", "тупик"}


# --- сеть и кэш ---------------------------------------------------------

def _get(url: str) -> bytes:
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
        return resp.read()


def _text(html_text: str) -> str:
    """HTML ячейки → строка без разметки."""
    text = re.sub(r"<[^>]+>", " ", html_text)
    text = text.replace("&nbsp;", " ").replace("&laquo;", "«").replace("&raquo;", "»")
    text = text.replace("&mdash;", "—").replace("&ndash;", "–").replace("&amp;", "&")
    return re.sub(r"\s+", " ", text).strip()


def parse(html: str) -> list[dict]:
    """Строки таблицы «Объекты проекта»: номер, код, название, адрес, ссылка на .WAV."""
    rows: list[dict] = []
    for tr in ROW_RE.findall(html):
        cells = CELL_RE.findall(tr)
        wav = WAV_RE.search(tr)
        if len(cells) < 3 or not wav:
            continue
        number = _text(cells[0])
        if not number.isdigit():
            continue                       # шапка таблицы
        rows.append({
            "n": int(number),
            "gid": int(wav.group(2)),
            "name": _text(cells[1]),
            "addr": _text(cells[2]),
            "wav": urllib.parse.urljoin(SITE, wav.group(1)),
        })
    return rows


def fetch(refresh: bool = False, cache_only: bool = False) -> list[dict]:
    """Список объектов проекта; кэш в raw/импорт/мобильный-гид/.

    cache_only — не ходить в сеть (`tmb gen` в CI: кэша там нет, и это не ошибка).
    """
    CACHE.mkdir(parents=True, exist_ok=True)
    page_path, list_path = CACHE / "страница.html", CACHE / "список.json"
    if list_path.exists() and not refresh:
        return json.loads(list_path.read_text(encoding="utf-8"))
    if cache_only:
        return []
    html = _get(PAGE_URL).decode("utf-8", "replace")
    rows = parse(html)
    if len(rows) < 2:
        raise RuntimeError("на странице «Мобильный гид» не нашлось таблицы объектов — "
                           "вёрстка сайта изменилась?")
    page_path.write_text(html, encoding="utf-8")
    list_path.write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
    return rows


# --- адреса -------------------------------------------------------------

def _street_key(name: str) -> str:
    words = [w for w in re.sub(r"[.,]", " ", name.lower()).split()
             if w and w not in STREET_WORDS]
    key = " ".join(words)
    return STREET_ALIASES.get(key, key)


def _address_parts(addr: str) -> tuple[set[str], set[str]]:
    """Улицы и номера домов из адреса (части через «/» и «;» — тоже улицы)."""
    streets: set[str] = set()
    numbers: set[str] = set()
    for part in re.split(r"[/;]", addr or ""):
        head, _, tail = part.partition(",")
        if head.strip():
            streets.add(_street_key(head))
        numbers |= set(re.findall(r"\d+", tail))
    return streets, numbers


def address_mismatch(row_addr: str, card_addr: str) -> str | None:
    """Почему адрес объекта не сходится с адресом карточки (None — сходится)."""
    row_streets, row_numbers = _address_parts(row_addr)
    card_streets, card_numbers = _address_parts(card_addr)
    if row_streets and card_streets and not (row_streets & card_streets):
        return "улица не та"
    if row_numbers and card_numbers and not (row_numbers & card_numbers):
        return "номер дома не тот"
    return None


# --- карточки -----------------------------------------------------------

def _urls(value) -> list[str]:
    """Поле `аудиогид` — список ссылок (одиночную строку тоже понимаем)."""
    if isinstance(value, str):
        return [value] if value else []
    return [str(v) for v in value or [] if str(v).strip()]


def plan(rows: list[dict], index: dict) -> tuple[list[dict], list[dict]]:
    """Разложить объекты по карточкам: (сопоставленные, без карточки)."""
    mapped, orphan = [], []
    for row in rows:
        titles = GID_CARDS.get(row["gid"], ())
        cards = []
        for title in titles:
            card = index.get(st.title_key(title))
            if card is None:
                raise KeyError(f"карточка «{title}» не найдена (объект GID_{row['gid']})")
            cards.append(card)
        item = {"row": row, "cards": cards, "note": NOTES.get(row["gid"], "")}
        (mapped if cards else orphan).append(item)
    return mapped, orphan


def desired_links(mapped: list[dict]) -> dict[str, list[str]]:
    """{название карточки: ссылки на .WAV} — в порядке списка проекта."""
    out: dict[str, list[str]] = {}
    for item in mapped:
        for card in item["cards"]:
            urls = out.setdefault(card.title, [])
            if item["row"]["wav"] not in urls:
                urls.append(item["row"]["wav"])
    return out


def _warnings(mapped: list[dict], rows: list[dict]) -> list[str]:
    """Расхождения, которые стоит посмотреть глазами: адреса и лишние ключи словаря."""
    out: list[str] = []
    gids = {row["gid"] for row in rows}
    extra = sorted(set(GID_CARDS) - gids)
    if extra:
        out.append("в GID_CARDS есть коды, которых нет на странице: "
                   + ", ".join(f"GID_{g}" for g in extra))
    extra_notes = sorted(set(NOTES) - set(GID_CARDS))
    if extra_notes:
        out.append("в NOTES есть коды без карточки: "
                   + ", ".join(f"GID_{g}" for g in extra_notes))
    for item in mapped:
        row = item["row"]
        for card in item["cards"]:
            why = address_mismatch(row["addr"], str(card.front.get("адрес") or ""))
            if why:
                out.append(f"GID_{row['gid']} «{row['name']}»: {why} — "
                           f"«{row['addr']}» ≠ «{card.front.get('адрес')}» ({card.title})")
    return out


def report(rows: list[dict], mapped: list[dict], orphan: list[dict]) -> list[str]:
    lines = [f"«Мобильный гид» — {len(rows)} объектов ({PAGE_URL})", ""]
    lines.append(f"Сопоставлено с карточками: {len(mapped)}, без карточки: {len(orphan)}.")
    warnings = _warnings(mapped, rows)
    if warnings:
        lines += ["", "## Посмотреть глазами", ""]
        lines += [f"- {w}" for w in warnings]
    lines += ["", "## Разложено по карточкам", ""]
    for item in mapped:
        row = item["row"]
        titles = "; ".join(f"{c.title} [{c.id}], {c.front.get('адрес', '—')}"
                           for c in item["cards"])
        lines.append(f"- {row['n']}. {row['name']} → {titles}")
        lines.append(f"  GID_{row['gid']} · {row['addr']} · {row['wav']}")
        if item["note"]:
            lines.append(f"  ! {item['note']}")
    lines += ["", "## Объекты без карточки", ""]
    if not orphan:
        lines.append("нет")
    for item in orphan:
        row = item["row"]
        lines.append(f"- {row['n']}. {row['name']} — {row['addr']}")
        lines.append(f"  GID_{row['gid']} · {row['wav']}")
        if item["note"]:
            lines.append(f"  ! {item['note']}")
    return lines


def apply(links_by_card: dict[str, list[str]], cards: list[st.Card],
          own_urls: set[str], dry_run: bool = False) -> int:
    """Записать поле `аудиогид` в карточки. Возвращает число изменённых карточек.

    Ссылки этой страницы, которых в раскладке больше нет (сопоставление поправили),
    снимаются; чужие (экспонаты «Артефакта») остаются в начале списка.
    """
    changed = 0
    for card in cards:
        current = _urls(card.front.get("аудиогид"))
        desired = links_by_card.get(card.title)
        keep = [u for u in current if u not in own_urls]
        want = keep + list(desired) if desired is not None else keep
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
        card.path.write_text(st.render(st._ordered(front), card.body), encoding="utf-8")
    return changed


# --- звук к себе: WAV администрации → m4a в статике сайта -----------------

AUDIO_DIR = st.ROOT / "site" / "static" / "tmb" / "audio"
AUDIO_URL = "/static/tmb/audio"
WAV_DIR = CACHE / "wav"
# Речь: моно 24 кГц, AAC 32 кбит/с — две минуты около 0,5 МБ вместо 20 МБ WAV.
AUDIO_OPTS = ("-ac", "1", "-ar", "24000", "-c:a", "aac", "-b:a", "32k",
              "-movflags", "+faststart")


def audio_name(gid: int) -> str:
    """Имя файла звука объекта на сайте (код — тот же, что на табличке)."""
    return f"gid-{gid}.m4a"


def audio_url(gid: int) -> str:
    return f"{AUDIO_URL}/{audio_name(gid)}"


def clock(seconds: float) -> str:
    """1:57 — длительность для подписи."""
    total = int(round(seconds))
    return f"{total // 60}:{total % 60:02d}"


def mp4_seconds(path: Path) -> float:
    """Длительность m4a по блоку `mvhd` — без ffprobe (в CI его может не быть)."""
    blob = path.read_bytes()
    at = blob.find(b"mvhd")
    if at < 0:
        return 0.0
    body = blob[at + 4:]
    if body[0] == 1:  # mvhd версии 1: времена по 8 байт
        timescale = int.from_bytes(body[20:24], "big")
        duration = int.from_bytes(body[24:32], "big")
    else:
        timescale = int.from_bytes(body[12:16], "big")
        duration = int.from_bytes(body[16:20], "big")
    return duration / timescale if timescale else 0.0


def _wav(row: dict, refresh: bool = False) -> Path:
    """WAV объекта в кэше (raw/импорт/мобильный-гид/wav/) — исходник для m4a."""
    WAV_DIR.mkdir(parents=True, exist_ok=True)
    path = WAV_DIR / f"gid-{row['gid']}.wav"
    if path.exists() and not refresh:
        return path
    req = urllib.request.Request(row["wav"], headers=UA)
    with urllib.request.urlopen(req, timeout=300) as resp:
        data = resp.read()
    if not data.startswith(b"RIFF"):
        raise RuntimeError(f"GID_{row['gid']}: по ссылке не WAV — {row['wav']}")
    path.write_bytes(data)
    return path


def _encode(wav: Path, out: Path) -> None:
    out.parent.mkdir(parents=True, exist_ok=True)
    proc = subprocess.run(
        ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", str(wav),
         *AUDIO_OPTS, str(out)], capture_output=True, text=True)
    if proc.returncode != 0 or not out.exists():
        raise RuntimeError(f"ffmpeg: {wav.name} → {out.name}: "
                           f"{proc.stderr.strip()[:200]}")


def audio(rows: list[dict], force: bool = False, dry_run: bool = False,
          quiet: bool = False) -> list[dict]:
    """Звук объекта у себя: скачать WAV и перекодировать в m4a статики сайта.

    Своя копия нужна мобильному: WAV администрации весит 12–36 МБ (все 47 — 1,05 ГБ),
    а m4a — 0,3–0,9 МБ на объект. Исходники лежат в raw/импорт/мобильный-гид/wav/
    (вне git), готовое — site/static/tmb/audio/gid-<код>.m4a.
    """
    AUDIO_DIR.mkdir(parents=True, exist_ok=True)
    meta: list[dict] = []
    for row in rows:
        out = AUDIO_DIR / audio_name(row["gid"])
        seconds = mp4_seconds(out) if out.exists() else 0.0
        need = force or not out.exists() or seconds <= 0
        if need and dry_run:
            meta.append({"gid": row["gid"], "url": audio_url(row["gid"]), "seconds": 0.0})
            if not quiet:
                print(f"  GID_{row['gid']:>2}   —        —  звука нет")
            continue
        if need:
            _encode(_wav(row), out)
            seconds = mp4_seconds(out)
        item = {"gid": row["gid"], "url": audio_url(row["gid"]),
                "seconds": round(seconds, 1), "bytes": out.stat().st_size}
        meta.append(item)
        if not quiet:
            print(f"  GID_{row['gid']:>2} {clock(seconds):>5} "
                  f"{item['bytes'] // 1024:>6} КБ  {row['name']}")
    if meta:
        total = sum(m["seconds"] for m in meta)
        size = sum(m.get("bytes", 0) for m in meta)
        if not quiet:
            print(f"  всего: {len(meta)} объектов, {clock(total)}, {size // 1024} КБ")
    return meta


# --- страница «Мобильный гид» --------------------------------------------

GUIDE_PAGE = "Мобильный гид"
GUIDE_JSON = st.ROOT / "site" / "static" / "tmb" / "guide.json"
CODE_RE = re.compile(r"GID_(\d+)", re.I)


def guide_code(url: str) -> int | None:
    """Код объекта «Мобильного гида» из ссылки на .WAV (GID_46_… → 46)."""
    m = CODE_RE.search(url or "")
    return int(m.group(1)) if m else None


def guide_entries(cards: list[st.Card] | None = None) -> list[dict]:
    """Объекты-гид: карточка, код с таблички, звук, координаты, фото.

    Порядок — по коду объекта (так они пронумерованы у администрации).
    Длительность — из самого m4a (файл лежит в site/static/tmb/audio/).
    """
    import tmb_buildings

    cards = list(cards) if cards is not None else st.iter_cards()
    index = st.build_index(cards)
    shots = tmb_buildings.photo_targets(cards, index)
    items: list[dict] = []
    for card in cards:
        for url in _urls(card.front.get("аудиогид")):
            if "city.tambov.gov.ru" not in url:
                continue
            code = guide_code(url)
            if code is None:
                continue
            entry: dict = {
                "gid": code,
                "title": card.title,
                "addr": str(card.front.get("адрес") or "").strip(),
                "audio": audio_url(code),
                "wav": url,
            }
            coords = tmb_buildings._coords(card.front.get("координаты"))
            if coords:
                entry["lat"], entry["lon"] = coords
            own = shots.get(card.title, [])
            thumb = tmb_buildings._thumb_url(own, card.front)
            if thumb:
                entry["thumb"] = thumb
            out = AUDIO_DIR / audio_name(code)
            if out.exists():
                entry["seconds"] = round(mp4_seconds(out), 1)
            items.append(entry)
    items.sort(key=lambda e: e["gid"])
    return items


def build_guide(dry_run: bool = False) -> int:
    """`site/static/tmb/guide.json` — объекты для страницы «Мобильный гид»."""
    items = guide_entries()
    payload = {
        "center": [52.7167, 41.4528],
        "zoom": 14,
        "objects": items,
        "generated": st.today(),
    }
    if dry_run:
        print(f"guide.json: объектов {len(items)} (не записано)")
        return 0
    GUIDE_JSON.parent.mkdir(parents=True, exist_ok=True)
    GUIDE_JSON.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    with_sound = sum(1 for i in items if i.get("seconds"))
    with_coords = sum(1 for i in items if i.get("lat") is not None)
    total = sum(i.get("seconds", 0) for i in items)
    print(f"guide.json: объектов {len(items)} (со звуком {with_sound}, "
          f"с координатами {with_coords}, звука {clock(total)}) → "
          f"{GUIDE_JSON.relative_to(st.ROOT)}")
    return 0


def render_guide(items: list[dict], orphan: list[dict]) -> str:
    """Текст страницы «Мобильный гид» (рисуется компонентом MobileGuide)."""
    with_sound = sum(1 for i in items if i.get("seconds"))
    with_coords = sum(1 for i in items if i.get("lat") is not None)
    total = sum(i.get("seconds", 0) for i in items)
    size = sum((AUDIO_DIR / audio_name(i["gid"])).stat().st_size
               for i in items if (AUDIO_DIR / audio_name(i["gid"])).exists())
    orphan_names = ", ".join(o.get("name", "") for o in orphan if o.get("name"))
    return (
        "Мобильный гид по историческому центру Тамбова: звуковые рассказы "
        "администрации города о 47 объектах — их слушают прямо здесь, на сайте, "
        "и смотрят на карте.\n\n"
        "- **▶** у объекта — слушать (звук у нас: WAV администрации пережат в m4a, "
        "файл грузится только по нажатию).\n"
        "- **«Рядом со мной»** — спросить у телефона, где вы, и поднять список "
        "по расстоянию: ближайший объект окажется первым.\n"
        "- **«Слушать подряд»** — рассказы пойдут по кодам один за другим.\n\n"
        f"Объектов в вики: **{len(items)}** — со звуком **{with_sound}** "
        f"(всего {clock(total)}, {size // 1024} КБ), с координатами на карте "
        f"**{with_coords}**.\n\n"
        "Номера — коды с табличек «Мобильного гида» (они же в именах файлов "
        "администрации: `GID_46_Kommunalnaja_13.WAV`). Источник — "
        "[[Мобильный гид — Тамбов]]; список всех аудиогидов — [[Аудиогиды]].\n\n"
        + (f"Без карточки в вики пока остались: {orphan_names} — на странице "
           "администрации они есть.\n\n" if orphan_names else "")
        + "Данные страницы — `site/static/tmb/guide.json` (пересобирает `tmb gen`), "
        "звук — `site/static/tmb/audio/gid-<код>.m4a` (`tmb mobgid --audio`)."
    )


def build_guide_page(rows: list[dict] | None = None, dry_run: bool = False) -> Path:
    """Служебная страница «Мобильный гид»: список и карту рисует компонент MobileGuide."""
    import tmb_buildings

    items = guide_entries()
    orphan: list[dict] = []
    if rows:
        cards = st.iter_cards()
        index = st.build_index(cards)
        _, orphan = plan(rows, index)
        orphan = [{"name": o["row"]["name"]} for o in orphan]
    path = st.DATA / "служебное" / (GUIDE_PAGE + ".md")
    if dry_run:
        return path
    return tmb_buildings._write_service(
        GUIDE_PAGE, GUIDE_PAGE, render_guide(items, orphan), {"гид": True})


# --- CLI ----------------------------------------------------------------

def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="tmb mobgid",
        description="Аудиогид «Мобильный гид» (city.tambov.gov.ru) → поле `аудиогид`")
    parser.add_argument("--fetch", action="store_true", help="перекачать страницу заново")
    parser.add_argument("--apply", action="store_true", help="записать поле `аудиогид` в карточки")
    parser.add_argument("--dry-run", action="store_true", help="с --apply: показать без записи")
    parser.add_argument("--audio", action="store_true",
                        help="звук к себе: WAV → site/static/tmb/audio/gid-<код>.m4a")
    parser.add_argument("--force", action="store_true", help="с --audio: перекодировать заново")
    parser.add_argument("--quiet", action="store_true", help="только итог")
    args = parser.parse_args(argv)

    rows = fetch(refresh=args.fetch)
    if args.audio:
        audio(rows, force=args.force, dry_run=args.dry_run, quiet=args.quiet)
        if not args.apply:
            return 0
    cards = st.iter_cards()
    index = st.build_index(cards)
    mapped, orphan = plan(rows, index)
    if not args.quiet:
        print("\n".join(report(rows, mapped, orphan)))
        print()
    links_by_card = desired_links(mapped)
    own_urls = {row["wav"] for row in rows}
    if args.apply:
        changed = apply(links_by_card, cards, own_urls, dry_run=args.dry_run)
        verb = "записано бы" if args.dry_run else "обновлено"
        print(f"карточек {verb}: {changed} из {len(links_by_card)}")
    else:
        print(f"карточек с аудиогидом: {len(links_by_card)} "
              f"(записать: tmb mobgid --apply)")
    return 0


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
"""Импорт из открытых баз: Викигид (ОКН), Викиданные, Wikimedia Commons, Википедия.

Импорт идемпотентен: карточки, уже существующие (по имени или по wikidata),
не перезаписываются; дописываются только пустые поля. Скачанное кэшируется в
raw/импорт/ и при повторном запуске сеть не нужна.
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

import tmb_photo as ph  # noqa: E402
import tmb_store as st  # noqa: E402

UA = {"User-Agent": "tmb-wiki/0.1 (Tambov history wiki; python-urllib)"}
CACHE = st.RAW / "импорт"

Q_TAMBOV = "Q3544"

SOURCE_TITLES = {
    "wikivoyage": "Культурное наследие России — Тамбов",
    "wikidata": "Викиданные",
    "wikipedia": "Русская Википедия",
    "commons": "Викисклад",
}


# --- сеть и кэш ---------------------------------------------------------

def fetch_json(url: str, cache_name: str, data: bytes | None = None,
               headers: dict | None = None, pause: float = 1.0) -> dict:
    """GET/POST JSON с кэшем в raw/импорт/<cache_name>.

    WDQS отдаёт 429 с жёстким лимитом «1 запрос в минуту» — ждём по-настоящему
    долго (65+ секунд), иначе импорт Викиданных не пройдёт.
    """
    path = CACHE / cache_name
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    path.parent.mkdir(parents=True, exist_ok=True)
    last: Exception | None = None
    for attempt in range(6):
        try:
            req = urllib.request.Request(url, data=data, headers={**UA, **(headers or {})})
            with urllib.request.urlopen(req, timeout=180) as resp:
                payload = json.loads(resp.read())
            path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
            time.sleep(pause)
            return payload
        except urllib.error.HTTPError as exc:
            last = exc
            wait = 75 if exc.code == 429 else 10 * (attempt + 1)
            print(f"  HTTP {exc.code} от {urllib.parse.urlsplit(url).netloc}, ждём {wait} с…",
                  file=sys.stderr)
            time.sleep(wait)
        except Exception as exc:  # сеть: ждём и пробуем ещё
            last = exc
            time.sleep(8 * (attempt + 1))
    raise RuntimeError(f"не удалось получить {url}: {last}")


def sparql(query: str, cache_name: str) -> list[dict]:
    """Запрос к Викиданным; возвращает список связываний (строк)."""
    url = "https://query.wikidata.org/sparql?" + urllib.parse.urlencode(
        {"query": query, "format": "json"})
    payload = fetch_json(url, cache_name, headers={"Accept": "application/sparql-results+json"}, pause=2.0)
    return payload["results"]["bindings"]


def api_wikitext(site: str, title: str, cache_name: str) -> str:
    url = f"https://{site}/w/api.php?" + urllib.parse.urlencode(
        {"action": "parse", "format": "json", "prop": "wikitext", "page": title})
    payload = fetch_json(url, cache_name)
    return payload["parse"]["wikitext"]["*"]


# --- общие чистки -------------------------------------------------------

def clean_markup(text: str) -> str:
    """Убрать вики-разметку: ссылки, шаблоны, теги, лишние пробелы."""
    text = re.sub(r"<ref[^>]*>.*?</ref>", "", text, flags=re.S)
    text = re.sub(r"<ref[^>]*/>", "", text)
    text = re.sub(r"\{\{[^{}]*\}\}", "", text)
    text = re.sub(r"\[\[(?:[^\]|]*\|)?([^\]|]*)\]\]", r"\1", text)
    text = text.replace("''", "").replace("&nbsp;", " ").replace("&ndash;", "–")
    text = re.sub(r"<[^>]+>", "", text)
    text = text.replace("  ", " ")
    return re.sub(r"\s+", " ", text).strip()


def norm_person_title(raw: str) -> str:
    """«Свирчевский, Феофил Александрович» → «Свирчевский Феофил Александрович»."""
    return re.sub(r"\s*,\s*", " ", raw.strip())


YEAR_RANGE_RE = re.compile(r"^(\d{4})\s*[-–—]\s*(\d{4})")
YEAR_DECADE_RE = re.compile(r"^(\d{3,4})0?-?е\b|^(\d{3,4})-е")
YEAR_PLAIN_RE = re.compile(r"^~?(\d{4})\b(.*)$")


def parse_year(raw: str) -> tuple[str | None, str | None]:
    """Вернуть (год по формату ISO, датировка текстом)."""
    text = clean_markup(raw)
    if not text:
        return None, None
    m = YEAR_RANGE_RE.match(text)
    if m:
        return f"{m.group(1)}-{m.group(2)}", None
    m = re.match(r"^(\d{3,4})-е\b", text)
    if m:
        start = m.group(1)
        if len(start) == 3:
            start = start + "0"
        return f"{start}/{start[:3]}9", None
    m = YEAR_PLAIN_RE.match(text)
    if m:
        rest = m.group(2).strip()
        if rest in ("", "г.", "г", "гг.", "гг", "года", "годы", "г."):
            return m.group(1), None
    return None, text


# --- Викигид: объекты культурного наследия ------------------------------

def find_templates(text: str, name: str) -> list[str]:
    """Вырезать {{name|…|…}} с учётом вложенных {{ }}."""
    out: list[str] = []
    i = 0
    while True:
        j = text.find("{{" + name, i)
        if j < 0:
            break
        k = j + 2 + len(name)
        if k < len(text) and text[k] not in " \n|}":
            i = k
            continue
        depth = 0
        p = j
        while p < len(text) - 1:
            if text.startswith("{{", p):
                depth += 1
                p += 2
                continue
            if text.startswith("}}", p):
                depth -= 1
                p += 2
                if depth == 0:
                    break
                continue
            p += 1
        out.append(text[j:p])
        i = p
    return out


def split_template_params(body: str) -> dict[str, str]:
    """Разбить тело шаблона на параметры, не ломая [[…|…]] и {{…|…}}."""
    parts: list[str] = []
    cur: list[str] = []
    sq = curly = 0
    i = 0
    while i < len(body):
        two = body[i:i + 2]
        if two == "{{":
            curly += 1
            cur.append(two)
            i += 2
            continue
        if two == "}}":
            curly -= 1
            cur.append(two)
            i += 2
            continue
        if two == "[[":
            sq += 1
            cur.append(two)
            i += 2
            continue
        if two == "]]":
            sq -= 1
            cur.append(two)
            i += 2
            continue
        if body[i] == "|" and sq == 0 and curly == 0:
            parts.append("".join(cur))
            cur = []
            i += 1
            continue
        cur.append(body[i])
        i += 1
    parts.append("".join(cur))
    params: dict[str, str] = {}
    for part in parts[1:]:
        if "=" in part:
            key, value = part.split("=", 1)
            params[key.strip()] = value.strip()
    return params


WIKI_LINK_PERSON_RE = re.compile(r"\[\[\s*:?w:ru:([^\]|]+?)(?:\|([^\]]+))?\]\]|\[\[\s*:?ru:([^\]|]+?)(?:\|([^\]]+))?\]\]")


def classify_monument(params: dict) -> str | None:
    name = clean_markup(params.get("name", ""))
    if re.search(r"(?i)школ|училищ|флигел|приют|богадел", name):
        # школа, флигель или училище остаётся зданием, даже если оно «церковно-приходское»
        return "здание"
    if re.search(r"(?i)церков|собор|храм\b|храм[аы]?\b|монастыр|часовн|кост[её]л|мечет|синагог|колокольн", name):
        return "храм"
    if re.search(r"(?i)могила|мемориальн\w* кладбищ|братск\w* (могил|кладбищ)|некропол|захоронени", name):
        return "некрополь"
    if params.get("type") == "monument":
        return "сооружение"
    if re.search(r"(?i)^(памятник|обелиск|бюст|мемориал|монумент|стела|памятный знак|памятная доска|фонтан|мост|башня|ворота|арка)", name):
        return "сооружение"
    if params.get("type") == "archeology":
        return None  # курганы и поселения — не объекты городской среды, пропускаем
    return "здание"


def sov_author_field(text: str) -> tuple[str | None, str | None]:
    """Разобрать поле author: (викиссылка на персону, текстовая строка)."""
    m = WIKI_LINK_PERSON_RE.search(text)
    if m:
        title = norm_person_title(m.group(1) or m.group(3) or "")
        rest = clean_markup(WIKI_LINK_PERSON_RE.sub("", text))
        rest = strip_author_prefix(rest).strip(" ,;")
        return title, rest or None
    return None, strip_author_prefix(clean_markup(text)) or None


AUTHOR_PREFIX_RE = re.compile(r"^(арх-ры|арх\.|архитектор[ы]?|ск\.|скульптор[ы]?|худ\.|художник[и]?)\s*", re.I)


def strip_author_prefix(text: str) -> str:
    return AUTHOR_PREFIX_RE.sub("", text).strip()


def ensure_source_card(kind: str, card: dict | None = None) -> str:
    """Создать карточку источника (если нет) и вернуть её имя."""
    title = SOURCE_TITLES[kind]
    path = st.card_path("источники", title)
    if path.exists():
        return title
    base = {"type": "источник", "вид": "реестр", "статус_обработки": "обработан",
            "tags": ["источник"]}
    if card:
        base.update(card)
    st.write_card("источники", title, base, "")
    return title



SOURCE_TEXT = {
    "wikivoyage": {
        "вид": "реестр",
        "библиография": "Культурное наследие России/Тамбовская область/Тамбов (части 1–2), Викигид",
        "ссылка": "https://ru.wikivoyage.org/wiki/Культурное_наследие_России/Тамбовская_область/Тамбов",
        "правовой_статус": "CC BY-SA 4.0",
        "пояснение": "Списки объектов культурного наследия Тамбова с номерами ОКН, адресами, "
                     "датировками, авторами проектов и координатами. Основа засева карточек зданий.",
    },
    "wikidata": {
        "вид": "база данных",
        "библиография": "Викиданные (Wikidata), Тамбов Q3544",
        "ссылка": "https://www.wikidata.org/wiki/Q3544",
        "правовой_статус": "CC0 1.0",
        "пояснение": "Машиночитаемые факты: координаты, даты, идентификаторы, ссылки на Википедию и Викисклад.",
    },
    "wikipedia": {
        "вид": "энциклопедия",
        "библиография": "Русская Википедия, статьи о Тамбове",
        "ссылка": "https://ru.wikipedia.org/wiki/Тамбов",
        "правовой_статус": "CC BY-SA 4.0",
        "пояснение": "Обзорные статьи и их библиография. Берём факты со ссылками, текст не копируем.",
    },
    "commons": {
        "вид": "медиаархив",
        "библиография": "Викисклад (Wikimedia Commons), категории Тамбова",
        "ссылка": "https://commons.wikimedia.org/wiki/Category:Tambov",
        "правовой_статус": "по лицензии файла",
        "пояснение": "Фотографии и открытки; у каждого файла своя лицензия — она пишется в карточку.",
    },
}


def card_body(_base: dict) -> str:
    return ""


def create_source_cards() -> None:
    used = st.ids_used()
    for kind, title in SOURCE_TITLES.items():
        path = st.card_path("источники", title)
        if path.exists():
            continue
        front = {"type": "источник", "id": st.next_id("I", used), "вид": "реестр",
                 "tags": ["источник"], **SOURCE_TEXT[kind]}
        body = f"{front.pop('пояснение')}"
        st.write_card("источники", title, front, body)


def short_title(name: str, limit: int = 110) -> str:
    """Слишком длинное описательное имя режем по запятой: остаток уходит в aliases."""
    if len(name) <= limit:
        return name
    cut = name[:limit].rfind(",")
    if cut >= 30:
        return name[:cut].strip()
    cut = name[:limit].rfind(" ")
    return name[:cut].strip() if cut > 0 else name[:limit]


ALIAS_LIMIT = 120


def alias_cap(name: str, limit: int = ALIAS_LIMIT) -> str:
    """Алиас не длиннее limit знаков: длинные имена ломают имена файлов на сайте."""
    if len(name) <= limit:
        return name
    cut = name[:limit].rfind(" ")
    return (name[:cut] if cut > 20 else name[:limit]).strip()


def import_wikivoyage(args) -> int:
    create_source_cards()
    pages = {
        "tambov-1": "Культурное наследие России/Тамбовская область/Тамбов (часть 1)",
        "tambov-2": "Культурное наследие России/Тамбовская область/Тамбов (часть 2)",
    }
    text = "".join(api_wikitext("ru.wikivoyage.org", title, f"wikivoyage/{slug}.json")
                   for slug, title in pages.items())
    templates = find_templates(text, "monument")
    existing = {c.title: c for c in st.iter_cards()}
    index = st.build_index(list(existing.values()))
    by_qid = {str(c.front["wikidata"]): c.title for c in existing.values() if c.front.get("wikidata")}
    used_ids = st.ids_used()
    created = skipped = merged_ids = 0
    report = []
    for tpl in templates:
        p = split_template_params(tpl[2:-2])
        name = clean_markup(p.get("name", ""))
        if not name:
            continue
        ctype = classify_monument(p)
        if ctype is None:
            skipped += 1
            continue
        wdid = p.get("wdid", "").strip() or None
        if wdid and wdid in by_qid:
            skipped += 1
            continue
        folder = st.CLASSES[ctype][0]
        title = short_title(name)
        aliases = [alias_cap(name)] if title != name else []
        if st.resolve(title, index) is not None:
            addr = clean_markup(p.get("address", ""))
            if addr:
                title = short_title(f"{name} ({addr})")
            if st.resolve(title, index) is not None:
                n = 2
                while st.resolve(f"{title} ({n})", index) is not None:
                    n += 1
                title = f"{title} ({n})"
        front: dict = {"type": ctype, "aliases": aliases}
        if wdid:
            front["wikidata"] = wdid
        addr = clean_markup(p.get("address", ""))
        if addr:
            front["адрес"] = addr
        year, year_text = parse_year(p.get("year", ""))
        if year:
            front["год"] = year
        if year_text:
            front["датировка_текстом"] = year_text
        if p.get("style"):
            front["стиль"] = clean_markup(p["style"])
        author_person, author_text = sov_author_field(p.get("author", ""))
        if author_person:
            front["автор_проекта"] = f"[[{author_person}]]"
            role = "скульптор" if re.match(r"\s*ск\.", p.get("author", "")) else "архитектор"
            ensure_person(author_person, used_ids, existing, index, role)
        if author_text:
            front["автор_текстом"] = author_text
        lat, lon = p.get("lat", "").strip(), p.get("long", "").strip()
        if lat and lon:
            try:
                front["координаты"] = [round(float(lat), 6), round(float(lon), 6)]
            except ValueError:
                pass
        okn = (p.get("knid-new") or p.get("knid") or "").strip()
        if okn:
            front["окн"] = okn
        if p.get("protection"):
            front["категория_охраны"] = p["protection"].strip()
        if p.get("wiki"):
            front["wikipedia"] = clean_markup(p["wiki"])
        if p.get("commonscat"):
            front["commons"] = p["commonscat"].strip()
        if p.get("image"):
            front["фото_файл"] = p["image"].strip()
        if p.get("document"):
            front["документ"] = p["document"].strip()
        if p.get("status") == "destroyed":
            front["статус"] = "утрачено"
        front["источник"] = f"[[{SOURCE_TITLES['wikivoyage']}]]"
        front["tags"] = [ctype, "ОКН"]
        front["id"] = st.next_id(st.CLASSES[ctype][1], used_ids)
        title = st.sanitize_title(title)
        body = monument_body(p, ctype, front)
        path, status = st.write_card(folder, title, front, body, merge=False)
        if status == "создано":
            created += 1
            card = st.read_card(path)
            existing[card.title] = card
            index[st.title_key(card.title)] = card
            if front.get("aliases"):
                for alias in front["aliases"]:
                    index.setdefault(st.title_key(str(alias)), card)
        else:
            merged_ids += 1
        report.append((ctype, title))
    print(f"Викигид: шаблонов {len(templates)}, создано карточек {created}, "
          f"пропущено {skipped} (уже есть или не городской объект)")
    for ctype, n in collections.Counter(t for t, _ in report).most_common():
        print(f"  {ctype}: {n}")
    return 0


def ensure_person(title: str, used_ids: set[str], existing: dict, index: dict,
                  role: str = "архитектор") -> None:
    """Создать карточку персоны-заготовку (если её ещё нет)."""
    title = st.sanitize_title(title)
    if st.resolve(title, index) is not None:
        return
    src = SOURCE_TITLES["wikivoyage"]
    front = {"type": "персона", "id": st.next_id("P", used_ids),
             "деятельность": role, "tags": ["персона", role],
             "источник": f"[[{src}]]"}
    body = (f"Упомянут в реестре объектов культурного наследия Тамбова как {role}.[^1]\n\n"
            f"## Источники\n\n[^1]: [[{src}]].\n")
    path, _ = st.write_card("персоны", title, front, body)
    existing[title] = st.read_card(path)
    index[st.title_key(title)] = existing[title]


def monument_body(p: dict, ctype: str, front: dict) -> str:
    src = SOURCE_TITLES["wikivoyage"]
    description = clean_markup(p.get("description", ""))
    lines: list[str] = []
    facts: list[str] = []
    if front.get("адрес"):
        facts.append(f"Адрес: {front['адрес']}")
    if front.get("год"):
        facts.append(f"Датировка: {front['год']}")
    if front.get("датировка_текстом"):
        facts.append(f"Датировка (текстом из реестра): {front['датировка_текстом']}")
    if front.get("автор_проекта"):
        facts.append(f"Автор проекта: {front['автор_проекта']}")
    if front.get("автор_текстом"):
        facts.append(f"Автор (по реестру): {front['автор_текстом']}")
    if front.get("категория_охраны"):
        facts.append(f"Категория охраны в реестре: {front['категория_охраны']}")
    if front.get("статус") == "утрачено":
        facts.append("По данным реестра объект утрачен")
    body = ""
    if description:
        body += f"{description}[^1]\n\n"
    if facts:
        body += "## Сведения\n\n" + "\n".join(f"- {f}" for f in facts) + "[^1]\n\n"
    body += ("## Источники\n\n"
             f"[^1]: [[{src}]], запись «{clean_markup(p.get('name', ''))}»"
             + (f", ОКН {front['окн']}" if front.get("окн") else "") + ".\n")
    return body



# --- лиды статей Википедии ----------------------------------------------

WIKI_LEAD_MARK = "## Из Википедии"


def _wiki_lead_params(batch: list[str]) -> dict:
    return {
        "action": "query", "format": "json", "prop": "extracts|pageprops",
        "exintro": 1, "explaintext": 1, "exlimit": "max",
        "ppprop": "disambiguation", "redirects": 1, "titles": "|".join(batch),
    }


def _resolve_redirect_map(payload: dict, requested: list[str]) -> dict[str, str]:
    mapping = {title: title for title in requested}
    query = payload.get("query", {})
    for entry in query.get("normalized", []):
        for key, value in list(mapping.items()):
            if value == entry["from"]:
                mapping[key] = entry["to"]
        mapping.setdefault(entry["from"], entry["to"])
    for entry in query.get("redirects", []):
        for key, value in list(mapping.items()):
            if value == entry["from"]:
                mapping[key] = entry["to"]
        mapping.setdefault(entry["from"], entry["to"])
    return mapping


def import_wikipedia_lead(args) -> int:
    """Лид статьи Русской Википедии в карточки с полем `wikipedia`."""
    import hashlib

    cards = st.iter_cards()
    todo = [c for c in cards if c.front.get("wikipedia") and WIKI_LEAD_MARK not in c.body]
    if not todo:
        print("wikipedia-lead: нечего делать (у всех карточек с полем wikipedia лид уже есть)")
        return 0
    titles = sorted({str(c.front["wikipedia"]) for c in todo})
    print(f"wikipedia-lead: карточек {len(todo)}, уникальных статей {len(titles)}")
    found: dict[str, tuple[str, str]] = {}
    empty = disambig = missing = 0
    for start in range(0, len(titles), 20):
        batch = titles[start:start + 20]
        key = hashlib.md5("|".join(batch).encode("utf-8")).hexdigest()[:10]
        data = urllib.parse.urlencode(_wiki_lead_params(batch)).encode("utf-8")
        payload = fetch_json(RUWIKI_API, f"wikipedia-lead/{key}.json", data=data,
                             headers={"Content-Type": "application/x-www-form-urlencoded"},
                             pause=0.5)
        mapping = _resolve_redirect_map(payload, batch)
        by_title = {page.get("title"): page for page in
                    payload.get("query", {}).get("pages", {}).values()}
        for title in batch:
            final = mapping.get(title, title)
            page = by_title.get(final)
            if page is None or "missing" in page:
                missing += 1
                continue
            if "disambiguation" in (page.get("pageprops") or {}):
                disambig += 1
                continue
            extract = (page.get("extract") or "").strip()
            if not extract:
                empty += 1
                continue
            found[title] = (extract, final or title)
        print(f"  пакет {start // 20 + 1}/{(len(titles) + 19) // 20}: лидов {len(found)}", flush=True)

    written = 0
    for card in todo:
        hit = found.get(str(card.front["wikipedia"]))
        if not hit:
            continue
        extract, article = hit
        body = card.body
        ref = None
        for label, text in st.footnote_defs(body):
            if article in text:
                ref = label
                break
        if ref is None:
            ref = st.next_footnote_label(body)
            body = st.add_footnote_def(
                body, ref,
                st.md_link(f"Русская Википедия: {article}", st.wiki_url(article)) + ".")
        quote = "\n".join("> " + line for line in extract.splitlines() if line.strip())
        block = f"{WIKI_LEAD_MARK}\n\n{quote}[^{ref}]\n\n"
        card.body = st.insert_after_prelude(body, block)
        card.front["updated"] = st.today()
        card.path.write_text(st.render(st._ordered(card.front), card.body), encoding="utf-8")
        written += 1
    print(f"wikipedia-lead: записано лидов {written} (пусто {empty}, дизамбиг {disambig}, "
          f"нет статьи {missing})")
    return 0


# --- фото из статей Википедии --------------------------------------------

def wiki_free_image(props: dict) -> str:
    """Имя файла свободного фото статьи из `pageprops` (`page_image_free`), иначе «».

    `page_image_free` Википедия ставит только файлам Викисклада; свободный файл,
    загруженный прямо в ru.wikipedia (CC BY-SA, общественное достояние), помечен
    одним `page_image` — его лицензию проверяет `import_wikipedia_photos`.
    """
    return str(props.get("page_image_free") or "").strip().replace("_", " ")


def wiki_page_image(props: dict) -> str:
    """Имя файла-лида статьи без признака свободного (`page_image`), иначе «»."""
    return str(props.get("page_image") or "").strip().replace("_", " ")


def import_wikipedia_photos(args) -> int:
    """Фото лида статьи Википедии → поле `фото_файл` карточек с полем `wikipedia`.

    Берём только свободные файлы: `page_image_free` — сразу, а помеченные одним
    `page_image` (локальные файлы ru.wikipedia) — сверив лицензию с Викискладом и
    ru.wikipedia. Несвободные («Добросовестное использование») пропускаем: по
    правилу «нет лицензии — нет файла» (SCHEMA.md). Ссылку, лицензию и автора
    потом дописывает `tmb import commons`.
    """
    import hashlib

    todo = [c for c in st.iter_cards()
            if c.front.get("wikipedia") and not str(c.front.get("фото_файл") or "").strip()]
    if not todo:
        print("wikipedia-photos: нечего делать (у всех карточек с полем wikipedia есть фото_файл)")
        return 0
    titles = sorted({str(c.front["wikipedia"]) for c in todo})
    print(f"wikipedia-photos: карточек {len(todo)}, уникальных статей {len(titles)}")
    found: dict[str, str] = {}
    pending: dict[str, str] = {}
    missing = disambig = unfree = nofree = 0
    for start in range(0, len(titles), 20):
        batch = titles[start:start + 20]
        key = hashlib.md5("|".join(batch).encode("utf-8")).hexdigest()[:10]
        data = urllib.parse.urlencode({
            "action": "query", "format": "json", "prop": "pageprops",
            "ppprop": "page_image|page_image_free|disambiguation",
            "redirects": 1, "titles": "|".join(batch),
        }).encode("utf-8")
        payload = fetch_json(RUWIKI_API, f"wikipedia-photos/{key}.json", data=data,
                             headers={"Content-Type": "application/x-www-form-urlencoded"},
                             pause=0.5)
        mapping = _resolve_redirect_map(payload, batch)
        by_title = {page.get("title"): page
                    for page in payload.get("query", {}).get("pages", {}).values()}
        for title in batch:
            page = by_title.get(mapping.get(title, title))
            if page is None or "missing" in page:
                missing += 1
                continue
            props = page.get("pageprops") or {}
            if "disambiguation" in props:
                disambig += 1
                continue
            free = wiki_free_image(props)
            if free:
                found[title] = free
            elif wiki_page_image(props):
                pending[title] = wiki_page_image(props)
            else:
                nofree += 1
        print(f"  пакет {start // 20 + 1}/{(len(titles) + 19) // 20}: фото {len(found)}", flush=True)

    if pending:
        names = sorted(set(pending.values()))
        print(f"  лицензии локальных файлов ru.wikipedia: {len(names)}")
        info = _imageinfo(COMMONS_API, names, "wikipedia-photos")
        rest = [n for n in names if n not in info]
        if rest:
            info.update(_imageinfo(RUWIKI_API, rest, "wikipedia-photos-ruwiki"))
        for title, name in pending.items():
            meta = info.get(name)
            if meta and ph.FREE_LICENSE_RE.match(meta["лицензия"] or ""):
                found[title] = name
            else:
                unfree += 1

    written = 0
    for card in todo:
        name = found.get(str(card.front["wikipedia"]))
        if not name:
            continue
        _, status = st.write_card(card.folder, card.title, {"фото_файл": name},
                                  merge=True, protect_body=True)
        if status != "без изменений":
            written += 1
    print(f"wikipedia-photos: записано фото_файл {written} (нет фото {nofree}, "
          f"несвободных {unfree}, нет статьи {missing}, дизамбиг {disambig})")
    if written:
        print("дальше: tmb import commons — ссылка, лицензия и автор фото")
    return 0


# --- персоны из статей Википедии ----------------------------------------

# Статьи Русской Википедии о тамбовских предпринимателях — в основном купцы
# гильдий Тамбова, Усмани и Рассказова. Род занятий — «предприниматель»:
# карточка заводится по лиду статьи (`## Из Википедии`), даты жизни и QID —
# по Викиданным.
WIKI_PERSONS = [
    ("Асеев, Александр Васильевич", "предприниматель"),
    ("Асеев, Василий Тихонович", "предприниматель"),
    ("Асеев, Михаил Васильевич", "предприниматель"),
    ("Дервиз, Павел Григорьевич фон", "предприниматель"),
    ("Жемарин, Иван Сергеевич", "предприниматель"),
    ("Иоффе, Борух-Лейб Давидович", "предприниматель"),
    ("Кожевников, Иван Яковлевич", "предприниматель"),
    ("Марков, Николай Львович", "предприниматель"),
    ("Огарков, Фёдор Васильевич", "предприниматель"),
    ("Сукочев, Александр Григорьевич", "предприниматель"),
    ("Федотов, Иван Васильевич", "предприниматель"),
]


def _wiki_pages(articles: list[str], cache_dir: str, params: dict) -> tuple[dict, dict]:
    """Страницы ru.wikipedia пакетами по 20; вернуть (pages по id, карта заголовков)."""
    import hashlib

    pages: dict = {}
    mapping: dict[str, str] = {}
    for start in range(0, len(articles), 20):
        batch = articles[start:start + 20]
        key = hashlib.md5("|".join(batch).encode("utf-8")).hexdigest()[:10]
        payload = fetch_json(
            RUWIKI_API + "?" + urllib.parse.urlencode(
                {**params, "action": "query", "format": "json", "redirects": 1,
                 "titles": "|".join(batch)}),
            f"{cache_dir}/{key}.json", pause=0.5)
        mapping.update(_resolve_redirect_map(payload, batch))
        pages.update(payload.get("query", {}).get("pages", {}))
    return pages, mapping


def _wd_life_dates(qids: list[str]) -> dict[str, str]:
    """QID → `даты_жизни` по годам рождения и смерти из Викиданных."""
    import hashlib

    out: dict[str, str] = {}
    ids = sorted(set(qids))
    for start in range(0, len(ids), 50):
        batch = ids[start:start + 50]
        key = hashlib.md5("|".join(batch).encode("utf-8")).hexdigest()[:10]
        entities = _wd_entities(batch, f"wikipedia-persons/wd-{key}.json")
        for qid, entity in (entities.get("entities") or {}).items():
            claims = entity.get("claims") or {}
            birth = _wd_time(claims["P569"][0]["mainsnak"]) if claims.get("P569") else None
            death = _wd_time(claims["P570"][0]["mainsnak"]) if claims.get("P570") else None
            dates = f"{birth}-{death}" if birth and death else (birth or death)
            if dates:
                out[qid] = dates
    return out


def import_wikipedia_persons(args) -> int:
    """Карточки персон из статей Википедии (список WIKI_PERSONS). Идемпотентно."""
    src = SOURCE_TITLES["wikipedia"]
    articles = [article for article, _ in WIKI_PERSONS]
    pages, mapping = _wiki_pages(articles, "wikipedia-persons/pages",
                                 {"prop": "extracts|pageprops", "exintro": 1,
                                  "explaintext": 1, "exlimit": "max"})
    by_title = {page.get("title"): page for page in pages.values()}
    leads: dict[str, str] = {}
    qids: dict[str, str] = {}
    for article in articles:
        page = by_title.get(mapping.get(article, article))
        if not page or "missing" in page or "disambiguation" in (page.get("pageprops") or {}):
            continue
        extract = (page.get("extract") or "").strip()
        if extract:
            leads[article] = extract
        qid = (page.get("pageprops") or {}).get("wikibase_item")
        if qid:
            qids[article] = qid
    dates = _wd_life_dates(list(qids.values()))

    existing = {c.title: c for c in st.iter_cards()}
    index = st.build_index(list(existing.values()))
    used_ids = st.ids_used()
    made = skipped = 0
    for article, role in WIKI_PERSONS:
        title = norm_person_title(article)
        extract = leads.get(article)
        if st.resolve(title, index) is not None or not extract:
            skipped += 1
            continue
        front: dict = {"type": "персона", "id": st.next_id("P", used_ids),
                       "aliases": [article], "деятельность": role,
                       "wikipedia": article, "источник": f"[[{src}]]",
                       "tags": ["персона"]}
        qid = qids.get(article)
        if qid:
            front["wikidata"] = qid
            if qid in dates:
                front["даты_жизни"] = dates[qid]
        quote = "\n".join("> " + line for line in extract.splitlines() if line.strip())
        body = (f"{WIKI_LEAD_MARK}\n\n{quote}[^1]\n\n## Источники\n\n"
                f"[^1]: {st.md_link(f'Русская Википедия: {article}', st.wiki_url(article))}.\n")
        path, status = st.write_card("персоны", title, front, body)
        made += status == "создано"
        card = st.read_card(path)
        index[st.title_key(card.title)] = card
    print(f"wikipedia-persons: статей {len(WIKI_PERSONS)}, создано карточек {made}, "
          f"пропущено {skipped} (уже есть или без лида)")
    return 0


# --- предприниматели по названиям зданий (реестр ОКН) -------------------

# Тамбовские купцы-предприниматели без статей в Википедии: известны по названиям
# объектов культурного наследия (реестр «Культурное наследие России — Тамбов») и
# текстам карточек зданий. Кортеж: каноническое имя (оно же имя карточки), алиасы,
# карточки зданий, где персона — владелец (по названию ОКН или по тексту).
BUILDING_PERSONS: list[tuple[str, list[str], list[str]]] = [
    ("Аносов Василий Васильевич", ["Аносов, Василий Васильевич", "Аносов В.В."], [
        "Ансамбль усадьбы купца Аносова",
    ]),
    ("Аносов Василий Михайлович", ["Аносов, купец", "Аносов, Василий Михайлович", "Аносов В.М."], [
        "Жилой дом-особняк – дом купца Аносова с комплексом хозпостроек",
    ]),
    ("Асеев Михаил Васильевич", [], [   # карточка уже есть (Русская Википедия)
        "Доходный дом купца М.В. Асеева",
        "Усадьба купца М.В. Асеева",
        "Комплекс доходных домов М.В. Асеева",
    ]),
    ("Багрянцев Николай Алексеевич", ["Багрянцев, Н.А.", "Багрянцев, Николай Алексеевич", "Багрянцев Н.А"],
     ["Торговая лавка купца Н.А. Багрянцева"]),
    ("Болдырев А.Е", ["Болдырев, А.Е."], ["Доходный дом купца А.Е. Болдырева"]),
    ("Венедиктов В.К", ["Венедиктов, В.К."], ["Дом купца II гильдии В.К. Венедиктова"]),
    ("Волокитин Иван Иванович", ["Волокитин, И.И.", "Волокитин, Иван Иванович", "Волокитин И.И"],
     ["Доходный дом купца И.И. Волокитина"]),
    ("Гимпельсон И.И", ["Гимпельсон, И.И."], ["Доходный дом купца И.И. Гимпельсона"]),
    ("Егоров Дмитрий Фёдорович", ["Егоров, Д.Ф.", "Егоров, Дмитрий Фёдорович", "Егоров Д.Ф"],
     ["Городская усадьба купца Д.Ф. Егорова"]),
    ("Егоров Николай Фёдорович", ["Егоров, Николай Фёдорович", "Егоров Н.Ф."],
     ["Жилой дом купца Н.Ф. Егорова"]),
    ("Егорова Прасковья Николаевна", ["Егорова, П.Н.", "Егорова, Прасковья Николаевна", "Егорова П.Н"],
     ["Паровая вальцовая мельница П.Н. Егоровой"]),
    ("Ефанов (купец)", ["Ефанов, купец"],
     ["Городская усадьба купца Ефанова главный усадебный дом"]),
    ("Замятин Иван Алексеевич", ["Замятин, И.А.", "Замятин, Иван Алексеевич", "Замятин И.А"],
     ["Доходный дом купца И.А. Замятина"]),
    ("Затонский Михаил Фёдорович", ["Затонский, М.Ф.", "Затонский, Михаил Фёдорович", "Затонский М.Ф"],
     ["Доходный дом купца М.Ф. Затонского (Здание аптеки А.А. Лана)"]),
    ("Коротков М.П", ["Коротков, М.П."], ["Дом купца М.П. Короткова"]),
    ("Крашенинников Я.М", ["Крашенинников, Я.М."], ["Жилой дом (Октябрьская улица, 25)"]),
    ("Лебедев Н.Е", ["Лебедев, Н.Е."], ["Доходный дом купца Н.Е. Лебедева"]),
    ("Меньшов П.И", ["Меньшов, П.И."], ["Жилой дом купца П.И. Меньшова"]),
    ("Мокроусов Василий Михайлович", ["Мокроусов, В.М.", "Мокроусов, Василий Михайлович", "Мокроусов В.М"],
     ["Жилой дом с магазином купца 1-й гильдии В.М. Мокроусова"]),
    ("Моняков А.А", ["Моняков, А.А."], [
        "Доходный дом купца II гильдии А.А. Монякова (Здание страховых обществ "
        "«Санкт-Петербургское» и «Саламандра»)",
        "Доходный дом А.А. Монякова",
    ]),
    ("Мухин Д.М", ["Мухин, Д.М."], [
        "Доходный дом купца Д.М. Мухина",
        "Жилой двухэтажный дом",
    ]),
    ("Нагаев Пётр Андреевич", ["Нагаев, П.А.", "Нагаев, Пётр Андреевич", "Нагаев П.А"],
     ["Доходный дом купца П.А. Нагаева"]),
    ("Никонов К.Н", ["Никонов, К.Н."], [
        "Доходный дом купца К.Н. Никонова, где в 1918-1919 гг. размещался "
        "народный университет"]),
    ("Патутин Александр Федотович", ["Патутин, А.Ф.", "Патутин, Александр Федотович", "Патутин А.Ф"],
     ["Жилой дом с магазином купца А.Ф. Патутина"]),
    ("Патутин Сергей Матвеевич", ["Патутин, С.М.", "Патутин, Сергей Матвеевич", "Патутин С.М"], [
        "Городская усадьба купца С.М. Патутина",
        "Доходный дом купца С.М. Патутина",
    ]),
    ("Пикулин Фёдор Никитич", ["Пикулин, Ф.Н.", "Пикулин, Фёдор Никитич", "Пикулин Ф.Н"], [
        "Доходный дом купца Ф.Н. Пикулина (Здание 1-го высшего начального "
        "городского училища)",
        "Доходный дом Пикулина",
        "Здание электротеатра «Зеркало жизни» Ф.Н. Пикулина",
    ]),
    ("Расторгуев П.И", ["Расторгуев, П.И."], ["Жилой дом купца П.И. Расторгуева"]),
    ("Селезнёв В.М", ["Селезнёв, В.М."], ["Жилой дом купца В.М. Селезнёва"]),
    ("Сорокин А.П", ["Сорокин, А.П."], ["Жилой дом (Октябрьская улица, 23)"]),
    ("Суворов Иван Алексеевич", ["Суворов, И.А.", "Суворов, Иван Алексеевич", "Суворов И.А"],
     ["Жилой дом купца И.А. Суворова"]),
    ("Толмачёв Александр Иванович",
     ["Толмачёв, А.И.", "Толмачёв, Александр Иванович", "Толмачёв А.И"], [
        "Городская усадьба купца А.И. Толмачёва",
        "Доходный дом купца А.И. Толмачёва",
        "Доходный дом купца А.И. Толмачёва (Здание гостиницы «Славянская»)",
        "Доходный дом дворянина И.П. Можарова",
    ]),
    ("Толмачёв Александр Фёдорович",
     ["Толмачёв, А.Ф.", "Толмачёв, Александр Фёдорович", "Толмачёв А.Ф"], [
        "Городская усадьба купцов А.Ф. и С.Ф. Толмачёвых",
        "Здание магазина «Кондитерская-булочная братьев Толмачёвых»",
    ]),
    ("Толмачёв Степан Фёдорович",
     ["Толмачёв, С.Ф.", "Толмачёв, Степан Фёдорович", "Толмачёв С.Ф"], [
        "Городская усадьба купцов А.Ф. и С.Ф. Толмачёвых",
        "Здание магазина «Кондитерская-булочная братьев Толмачёвых»",
    ]),
    ("Уткин И.Ф", ["Уткин, И.Ф."], ["Уткинская Богородицкая церковь"]),
    ("Файнберг А.И", ["Файнберг, А.И."], ["Доходный дом купца М.В. Асеева"]),
    ("Фокин Л.М", ["Фокин, Л.М."], ["Жилой дом купца Л.М. Фокина"]),
    ("Широков (купец)", ["Широков, купец"], ["Дом купца Широкова"]),
]

# Упоминание купца в теле карточки здания становится викиссылкой:
# (карточка, как в тексте, как после правки).
BUILDING_PERSON_MENTIONS: list[tuple[str, str, str]] = [
    ("Доходный дом дворянина И.П. Можарова",
     "принадлежал купцу А.И. Толмачёву", "принадлежал купцу [[Толмачёв Александр Иванович|А.И. Толмачёву]]"),
    ("Доходный дом дворянина И.П. Можарова",
     "усадьба Толмачёва принадлежала", "усадьба [[Толмачёв Александр Иванович|Толмачёва]] принадлежала"),
    ("Доходный дом купца А.И. Толмачёва",
     "принадлежал купцу А.И. Толмачёву", "принадлежал купцу [[Толмачёв Александр Иванович|А.И. Толмачёву]]"),
    ("Доходный дом купца А.И. Толмачёва",
     "В нижнем этаже дома Толмачёва", "В нижнем этаже дома [[Толмачёв Александр Иванович|Толмачёва]]"),
    ("Жилой дом купца Н.Ф. Егорова",
     "купцу Николаю Фёдоровичу Егорову",
     "купцу [[Егоров Николай Фёдорович|Николаю Фёдоровичу Егорову]]"),
    ("Жилой дом купца Н.Ф. Егорова",
     "наследницы П.Н. Егоровой", "наследницы [[Егорова Прасковья Николаевна|П.Н. Егоровой]]"),
    ("Доходный дом купца М.В. Асеева",
     "принадлежал купцу М.В. Асееву", "принадлежал купцу [[Асеев Михаил Васильевич|М.В. Асееву]]"),
    ("Доходный дом купца М.В. Асеева",
     "продал его купцу А.И. Файнбергу", "продал его купцу [[Файнберг А.И|А.И. Файнбергу]]"),
    ("Доходный дом купца М.Ф. Затонского (Здание аптеки А.А. Лана)",
     "купцом М.Ф. Затонским", "купцом [[Затонский Михаил Фёдорович|М.Ф. Затонским]]"),
    ("Городская усадьба княгини Е.М. Ишеевой",
     "от тестя купца М.В. Асеева", "от тестя купца [[Асеев Михаил Васильевич|М.В. Асеева]]"),
    ("Жилой дом с магазином купца 1-й гильдии В.М. Мокроусова",
     "Дом принадлежал В.М. Мокроусову", "Дом принадлежал [[Мокроусов Василий Михайлович|В.М. Мокроусову]]"),
    ("Уткинская Богородицкая церковь",
     "на средства купца И. Ф. Уткина", "на средства купца [[Уткин И.Ф|И. Ф. Уткина]]"),
    ("Торговая лавка купца Н.А. Багрянцева",
     "купеческой семье Багрянцевых", "купеческой семье [[Багрянцев Николай Алексеевич|Багрянцевых]]"),
    ("Здание городских училищ имени А.И. Толмачёва",
     "училище им. Толмачёва", "училище им. [[Толмачёв Александр Иванович|Толмачёва]]"),
]


def _okn_of(card: st.Card) -> str:
    return str(card.front.get("окн") or "").strip()


def import_building_persons(args) -> int:
    """Предприниматели (купцы) по названиям ОКН: карточки и связь со зданиями.

    Персон из списка `BUILDING_PERSONS` заводит карточкой, если её ещё нет: статьи
    в Википедии о них нет, поэтому в теле отмечено, по каким объектам культурного
    наследия она заведена, и `источник` — «Культурное наследие России — Тамбов».
    Зданиям проставляется поле `владельцы` (список викиссылок на персон), а
    упоминания купца в тексте (`BUILDING_PERSON_MENTIONS`) становятся ссылками.
    Идемпотентно.
    """
    src = SOURCE_TITLES["wikivoyage"]
    index = st.build_index(st.iter_cards())
    used_ids = st.ids_used()
    made = 0
    owners: dict[str, list[str]] = {}
    for name, aliases, buildings in BUILDING_PERSONS:
        card = st.resolve(name, index)
        refs = [(b, c) for b in buildings if (c := st.resolve(b, index)) is not None]
        for b, _ in refs:
            owners.setdefault(b, [])
        if card is None:
            if not refs:
                continue
            links = ", ".join(f"[[{b}]]" for b, _ in refs)
            sources = "; ".join(
                f"«{b}»" + (f" (ОКН {_okn_of(c)})" if _okn_of(c) else "") for b, c in refs)
            body = (
                "## Сведения\n\n"
                "Тамбовский предприниматель (в названиях ОКН — купец). Статьи в Википедии "
                f"нет: карточка заведена по названиям объектов культурного наследия — "
                f"{links}.[^1]\n\n"
                "## Источники\n\n"
                f"[^1]: [[{src}]], {sources}.\n"
            )
            front = {"type": "персона", "id": st.next_id("P", used_ids),
                     "aliases": aliases, "деятельность": "предприниматель",
                     "источник": f"[[{src}]]", "tags": ["персона"]}
            path, status = st.write_card("персоны", name, front, body)
            made += status == "создано"
            card = st.read_card(path)
            index[st.title_key(card.title)] = card
        for b, _ in refs:
            if card.title not in owners[b]:
                owners[b].append(card.title)

    linked = 0
    for btitle, names in owners.items():
        bcard = st.resolve(btitle, index)
        if bcard is None:
            continue
        current = [str(v) for v in (bcard.front.get("владельцы") or [])]
        want = current + [f"[[{n}]]" for n in names if f"[[{n}]]" not in current]
        if want == current:
            continue
        front = dict(bcard.front)
        front["владельцы"] = want
        front["updated"] = st.today()
        bcard.path.write_text(st.render(st._ordered(front), bcard.body), encoding="utf-8")
        bcard.front = front
        linked += 1

    mentioned = 0
    for btitle, old, new in BUILDING_PERSON_MENTIONS:
        bcard = st.resolve(btitle, index)
        if bcard is None or old not in bcard.body:
            continue
        bcard.body = bcard.body.replace(old, new)
        bcard.front["updated"] = st.today()
        bcard.path.write_text(st.render(st._ordered(bcard.front), bcard.body), encoding="utf-8")
        mentioned += 1

    print(f"building-persons: персон в списке {len(BUILDING_PERSONS)}, создано карточек "
          f"{made}, зданий со «владельцы» {linked}, ссылок в тексте {mentioned}")
    return 0


# --- расширенные факты Викиданных ---------------------------------------

WIKIDATA_API = "https://www.wikidata.org/w/api.php"

WD_FACT_PROPS = {
    "P39": "должности", "P106": "деятельность", "P119": "погребение",
    "P166": "награды", "P69": "образование", "P84": "архитектор",
    "P149": "стиль", "P170": "автор", "P1435": "охрана",
}


def _wd_entities(qids: list[str], cache_name: str) -> dict:
    url = WIKIDATA_API + "?" + urllib.parse.urlencode({
        "action": "wbgetentities", "format": "json", "ids": "|".join(qids),
        "props": "claims|descriptions", "languages": "ru|en"})
    return fetch_json(url, cache_name, pause=0.4)


def _wd_labels(qids: set[str]) -> dict[str, str]:
    import hashlib

    out: dict[str, str] = {}
    ids = sorted(qids)
    for start in range(0, len(ids), 50):
        batch = ids[start:start + 50]
        key = hashlib.md5("|".join(batch).encode("utf-8")).hexdigest()[:10]
        url = WIKIDATA_API + "?" + urllib.parse.urlencode({
            "action": "wbgetentities", "format": "json", "ids": "|".join(batch),
            "props": "labels", "languages": "ru|en"})
        payload = fetch_json(url, f"wikidata/labels-{key}.json", pause=0.4)
        for qid, entity in (payload.get("entities") or {}).items():
            labels = entity.get("labels") or {}
            for lang in ("ru", "en"):
                if lang in labels:
                    out[qid] = labels[lang]["value"]
                    break
    return out


def _wd_time(snak: dict) -> str | None:
    try:
        raw = snak["datavalue"]["value"]["time"]
    except (KeyError, TypeError):
        return None
    m = re.match(r"^([+-])(\d{4})", str(raw))
    if not m or m.group(1) == "-":
        return None
    year = int(m.group(2))
    return str(year) if year >= 1000 else None


def _wd_item_ids(claims: list[dict]) -> list[str]:
    out = []
    for claim in claims:
        try:
            value = claim["mainsnak"]["datavalue"]["value"]
            if isinstance(value, dict) and value.get("id"):
                out.append(value["id"])
        except (KeyError, TypeError):
            continue
    return out


def import_wikidata_facts(args) -> int:
    """Добрать свойства Викиданных: должности, награды, стиль, сайт и прочее."""
    cards = st.iter_cards()
    by_qid: dict[str, list[st.Card]] = {}
    for card in cards:
        qid = str(card.front.get("wikidata") or "")
        if qid.startswith("Q"):
            by_qid.setdefault(qid, []).append(card)
    qids = sorted(by_qid)
    print(f"wikidata-facts: карточек с wikidata {sum(len(v) for v in by_qid.values())}, "
          f"QID {len(qids)}")
    entities: dict[str, dict] = {}
    import hashlib

    for start in range(0, len(qids), 50):
        batch = qids[start:start + 50]
        key = hashlib.md5("|".join(batch).encode("utf-8")).hexdigest()[:10]
        payload = _wd_entities(batch, f"wikidata/facts-{key}.json")
        entities.update(payload.get("entities") or {})
        print(f"  пакет {start // 50 + 1}/{(len(qids) + 49) // 50}", flush=True)

    # какие метки понадобятся
    referenced: set[str] = set()
    for entity in entities.values():
        claims = entity.get("claims") or {}
        for prop in WD_FACT_PROPS:
            referenced.update(_wd_item_ids(claims.get(prop, [])))
    labels = _wd_labels(referenced) if referenced else {}
    print(f"  меток получено: {len(labels)} из {len(referenced)}")

    updated = 0
    for qid, cards in by_qid.items():
        entity = entities.get(qid)
        if not entity:
            continue
        claims = entity.get("claims") or {}
        for card in cards:
            front = card.front
            changed = False

            # описание (ru)
            if not front.get("описание"):
                descs = entity.get("descriptions") or {}
                desc = (descs.get("ru") or descs.get("en") or {}).get("value")
                if desc:
                    front["описание"] = desc
                    changed = True

            # должности (P39) с годами
            positions = []
            for claim in claims.get("P39", []):
                ids = _wd_item_ids([claim])
                if not ids:
                    continue
                name = labels.get(ids[0])
                if not name:
                    continue
                quals = claim.get("qualifiers") or {}
                start_year = _wd_time((quals.get("P580") or [{}])[0]) if quals.get("P580") else None
                end_year = _wd_time((quals.get("P582") or [{}])[0]) if quals.get("P582") else None
                if start_year and end_year and start_year != end_year:
                    span = f"{start_year}-{end_year}"
                elif start_year:
                    span = start_year
                else:
                    span = ""
                positions.append(f"{name} ({span})" if span else name)
            if positions and front.get("должности") != positions:
                front["должности"] = positions
                changed = True

            for prop, field in (("P106", "деятельность"), ("P119", "погребение_текстом"),
                                ("P149", "стиль"), ("P1435", "охрана_текстом")):
                if front.get(field):
                    continue
                names = [labels[i] for i in _wd_item_ids(claims.get(prop, [])) if i in labels]
                if names:
                    front[field] = "; ".join(dict.fromkeys(names))
                    changed = True

            for prop, field in (("P166", "награды"), ("P69", "образование")):
                names = [labels[i] for i in _wd_item_ids(claims.get(prop, [])) if i in labels]
                names = list(dict.fromkeys(names))
                if names and front.get(field) != names:
                    front[field] = names
                    changed = True

            # дата основания (P571)
            if not front.get("основано"):
                for claim in claims.get("P571", []):
                    year = _wd_time(claim.get("mainsnak", {}))
                    if year:
                        front["основано"] = year
                        changed = True
                        break

            # официальный сайт (P856)
            if not front.get("сайт"):
                for claim in claims.get("P856", []):
                    try:
                        url = claim["mainsnak"]["datavalue"]["value"]
                    except (KeyError, TypeError):
                        continue
                    if isinstance(url, str) and url.startswith("http"):
                        front["сайт"] = url
                        changed = True
                        break

            if changed:
                card.front["updated"] = st.today()
                card.path.write_text(st.render(st._ordered(card.front), card.body),
                                     encoding="utf-8")
                updated += 1
    print(f"wikidata-facts: обновлено карточек {updated}")
    return 0



# --- Соборы.ру: описания храмов -----------------------------------------

SOBORY_URL = "https://sobory.ru/article/?object={}"


def fetch_text(url: str, cache_name: str, pause: float = 0.8) -> str:
    """GET HTML-страницы с кэшем в raw/импорт/."""
    path = CACHE / cache_name
    if path.exists():
        return path.read_text(encoding="utf-8", errors="replace")
    path.parent.mkdir(parents=True, exist_ok=True)
    req = urllib.request.Request(url, headers={**UA, "Accept": "text/html"})
    with urllib.request.urlopen(req, timeout=60) as resp:
        text = resp.read().decode("utf-8", errors="replace")
    path.write_text(text, encoding="utf-8")
    time.sleep(pause)
    return text


def _strip_html(fragment: str) -> str:
    fragment = re.sub(r"<br\s*/?>", " ", fragment)
    fragment = re.sub(r"<[^>]+>", " ", fragment)
    return re.sub(r"\s+", " ", html.unescape(fragment)).strip()


def parse_sobory(page: str) -> dict:
    """Разобрать страницу sobory.ru: вид, статус, атрибуты, описание."""
    out: dict = {}
    m = re.search(r'class="attrib_title"[^>]*>(.*?)</span>', page, re.S)
    if m:
        out["вид_статус"] = _strip_html(m.group(1))
    for dt, dd in re.findall(r"<dt>(.*?)</dt>\s*<dd[^>]*>(.*?)</dd>", page, re.S):
        key = _strip_html(dt).rstrip(":")
        out[key] = _strip_html(dd)
    blocks = re.findall(r'class="block_vkladki_content[^"]*"[^>]*>(.*?)</div>', page, re.S)
    texts = sorted((_strip_html(b) for b in blocks), key=len, reverse=True)
    out["описание"] = texts[0] if texts and len(texts[0]) > 80 else ""
    return out


def _sobory_ids_by_okn() -> dict[str, str]:
    """Из данных Викигида: номер ОКН → id на sobory.ru."""
    pages = {
        "tambov-1": "Культурное наследие России/Тамбовская область/Тамбов (часть 1)",
        "tambov-2": "Культурное наследие России/Тамбовская область/Тамбов (часть 2)",
    }
    text = "".join(api_wikitext("ru.wikivoyage.org", title, f"wikivoyage/{slug}.json")
                   for slug, title in pages.items())
    mapping: dict[str, str] = {}
    for tpl in find_templates(text, "monument"):
        params = split_template_params(tpl[2:-2])
        sobory = (params.get("sobory") or "").strip()
        if not sobory:
            continue
        for key in ("knid-new", "knid"):
            okn = (params.get(key) or "").strip()
            if okn:
                mapping[okn] = sobory
    return mapping


def import_sobory(args) -> int:
    """Описания храмов с sobory.ru — по полю sobory из данных Викигида."""
    create_source_cards()
    src_title = "Соборы.ру"
    if not st.card_path("источники", src_title).exists():
        st.write_card("источники", src_title, **{
            "front": {"type": "источник", "id": st.next_id("I", st.ids_used()), "вид": "база данных",
                      "библиография": "Соборы.ру — народный каталог православной архитектуры",
                      "ссылка": "https://sobory.ru/", "статус_обработки": "обработан",
                      "tags": ["источник"]},
            "body": "Описания храмов с сайта sobory.ru (данные сообщества).",
        })
    mapping = _sobory_ids_by_okn()
    print(f"sobory: id из Викигида {len(mapping)}")
    cards = st.iter_cards()
    by_okn = {str(c.front.get("окн") or ""): c for c in cards if c.front.get("окн")}
    done = miss = nogu = 0
    for okn, sid in mapping.items():
        card = by_okn.get(okn)
        if card is None:
            miss += 1
            continue
        if "## Соборы.ру" in card.body:
            continue
        try:
            page = fetch_text(SOBORY_URL.format(sid), f"sobory/{sid}.html")
        except Exception as exc:  # noqa: BLE001
            print(f"  {sid}: не скачалось ({exc})")
            continue
        info = parse_sobory(page)
        front = card.front
        changed = False
        if info.get("Архитектурный стиль") and not front.get("стиль"):
            front["стиль"] = info["Архитектурный стиль"]
            changed = True
        year_raw = (info.get("Год постройки") or "").strip(" .")
        if year_raw and not front.get("год") and not front.get("датировка_текстом"):
            year = re.sub(r"[^\d/~]", "", year_raw)
            if re.fullmatch(r"\d{4}", year):
                front["год"] = year
                changed = True
        if info.get("Престолы") and not front.get("престолы"):
            front["престолы"] = info["Престолы"]
            changed = True
        if info.get("Епархия") and not front.get("епархия"):
            front["епархия"] = info["Епархия"]
            changed = True
        status = info.get("вид_статус", "")
        if "Действует" in status and not front.get("статус"):
            front["статус"] = "существует"
            changed = True
        descr = info.get("описание") or ""
        if descr:
            body = card.body
            ref = st.next_footnote_label(body)
            body = st.add_footnote_def(
                body, ref, st.md_link(f"Соборы.ру: карточка объекта {sid}", st.sobory_url(sid)) + ".")
            quote = "\n".join("> " + line for line in [descr] if line.strip())
            block = (f"## Соборы.ру\n\n{quote}[^{ref}]\n\n")
            card.body = st.insert_after_prelude(body, block)
            done += 1
            if changed:
                front["updated"] = st.today()
            card.path.write_text(st.render(st._ordered(front), card.body), encoding="utf-8")
        else:
            nogu += 1
            if changed:
                front["updated"] = st.today()
                card.path.write_text(st.render(st._ordered(front), card.body), encoding="utf-8")
    print(f"sobory: описаний записано {done}, без описания {nogu}, карточек не нашли {miss}")
    return 0


def cli(rest: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="tmb import")
    sub = parser.add_subparsers(dest="what", required=True)
    for name, func, help_text in (
        ("wikivoyage", import_wikivoyage, "объекты культурного наследия из Викигида"),
        ("wikidata", import_wikidata, "персоны и объекты из Викиданных"),
        ("commons", import_commons, "фото и лицензии из Викисклада"),
        ("wikipedia", import_wikipedia, "обзорные статьи Википедии"),
        ("wikipedia-lead", import_wikipedia_lead, "лиды статей Википедии в карточки"),
        ("wikipedia-photos", import_wikipedia_photos,
         "фото лидов статей Википедии (свободные) в поле фото_файл"),
        ("wikipedia-persons", import_wikipedia_persons,
         "персоны-предприниматели из статей Википедии"),
        ("building-persons", import_building_persons,
         "предприниматели по названиям зданий (ОКН) и связь со зданиями"),
        ("wikidata-facts", import_wikidata_facts, "расширенные факты Викиданных"),
        ("sobory", import_sobory, "описания храмов с sobory.ru"),
    ):
        p = sub.add_parser(name, help=help_text)
        p.set_defaults(func=func)
    args = parser.parse_args(rest)
    return args.func(args)


Q_PERSONS = """
SELECT ?p ?pLabel ?pDescription ?birth ?death ?image ?article
       (GROUP_CONCAT(DISTINCT ?occLabel; separator="; ") AS ?occs)
       (GROUP_CONCAT(DISTINCT ?burialLabel; separator="; ") AS ?burials)
WHERE {
  ?p wdt:P19 wd:Q3544 .
  OPTIONAL { ?p wdt:P569 ?birth . }
  OPTIONAL { ?p wdt:P570 ?death . }
  OPTIONAL { ?p wdt:P18 ?image . }
  OPTIONAL { ?p wdt:P119 ?burial . ?burial rdfs:label ?burialLabel . FILTER(lang(?burialLabel)="ru") }
  OPTIONAL { ?p wdt:P106 ?occ . ?occ rdfs:label ?occLabel . FILTER(lang(?occLabel)="ru") }
  OPTIONAL { ?article schema:about ?p ; schema:isPartOf <https://ru.wikipedia.org/> . }
  SERVICE wikibase:label { bd:serviceParam wikibase:language "ru,en". }
}
GROUP BY ?p ?pLabel ?pDescription ?birth ?death ?image ?article
"""

Q_OBJECTS = """
SELECT ?item ?itemLabel ?itemDescription ?typeLabel ?coord ?image ?article ?heritageLabel
WHERE {
  ?item wdt:P131 wd:Q3544 .
  OPTIONAL { ?item wdt:P31 ?type . }
  OPTIONAL { ?item wdt:P625 ?coord . }
  OPTIONAL { ?item wdt:P18 ?image . }
  OPTIONAL { ?item wdt:P1435 ?heritage .
             ?heritage rdfs:label ?heritageLabel . FILTER(lang(?heritageLabel)="ru") }
  OPTIONAL { ?article schema:about ?item ; schema:isPartOf <https://ru.wikipedia.org/> . }
  SERVICE wikibase:label { bd:serviceParam wikibase:language "ru,en". }
}
"""

QID_RE = re.compile(r"^Q\d+$")

# тип из Викиданных (по метке) → наш класс
WD_TYPE_RULES: list[tuple[re.Pattern, str]] = [
    (re.compile(r"(?i)улица|переулок|проспект|площадь|бульвар|набережная|шоссе|проезд|тупик"), "улица"),
    (re.compile(r"(?i)церковь|собор|монастырь|храм|часовня|синагога|кост[её]л|мечеть|колокольня"), "храм"),
    (re.compile(r"(?i)памятник|скульптура|статуя|мемориал|обелиск|братская могила|монумент|"
                r"стадион|аэродром"), "сооружение"),
    (re.compile(r"(?i)кладбище|некрополь|захоронение"), "некрополь"),
    (re.compile(r"(?i)соревнование|фестиваль|конкурс|выставка|конференция|форум"), "событие"),
    (re.compile(r"(?i)река|озеро|пруд|парк|сквер|лес|овраг|родник|остров|канал"), "природа"),
    (re.compile(r"(?i)район|слобода|урочище|микрорайон|село|посёлок|городское поселение|"
                r"административн|территори|кремль|город\b"), "территория"),
    (re.compile(r"(?i)завод|фабрика|предприятие|комбинат|мануфактура|типография|издательство|"
                r"электростанция|депо|мельница"), "предприятие"),
    (re.compile(r"(?i)организация|учреждение|университет|институт|театр|музей|библиотека|"
                r"школа|гимназия|училище|колледж|семинария|больница|банк|общество|суд|"
                r"администрация|учебное заведение|компания|архив|транспортн\w+ система|"
                r"троллейбусная|трамвайная|лагерь"), "учреждение"),
    (re.compile(r"(?i)здание|дом|усадьба|памятник архитектуры|достопримечательность|"
                r"архитектурн|сооружение|корпус|башня|мост|вокзал|железнодорожная станция"), "здание"),
]


def wd_year(value: str | None) -> str | None:
    if not value:
        return None
    m = re.match(r"^(-?\d{4})", value)
    if not m:
        return None
    year = m.group(1)
    return year if not year.startswith("-") else None


def wd_file_name(image_url: str | None) -> str | None:
    """URL Special:FilePath/Name.jpg → Name.jpg (декодированный)."""
    if not image_url:
        return None
    name = image_url.rsplit("/", 1)[-1]
    return urllib.parse.unquote(name) or None


def classify_wd(type_label: str, description: str = "") -> str | None:
    for pattern, ctype in WD_TYPE_RULES:
        if pattern.search(type_label or ""):
            return ctype
    for pattern, ctype in WD_TYPE_RULES:
        if pattern.search(description or ""):
            return ctype
    return None


def _binding(row: dict, key: str) -> str:
    return row.get(key, {}).get("value", "")


def import_wikidata(args) -> int:
    create_source_cards()
    src = SOURCE_TITLES["wikidata"]
    existing = {c.title: c for c in st.iter_cards()}
    index = st.build_index(list(existing.values()))
    by_qid = {str(c.front["wikidata"]): c for c in existing.values() if c.front.get("wikidata")}
    used_ids = st.ids_used()

    persons = sparql(Q_PERSONS, "wikidata/persons-p19.json")
    made = updated = skipped = 0
    for row in persons:
        qid = _binding(row, "p").rsplit("/", 1)[-1]
        label = _binding(row, "pLabel")
        if not QID_RE.match(qid) or not label or label == qid:
            skipped += 1
            continue
        if qid in by_qid:
            path, status = st.write_card(
                by_qid[qid].folder, by_qid[qid].title,
                {"фото_файл": wd_file_name(_binding(row, "image"))}, merge=True, protect_body=True)
            updated += status != "без изменений"
            continue
        title = short_title(st.sanitize_title(label))
        if title.lower().startswith("список"):
            skipped += 1
            continue
        birth = wd_year(_binding(row, "birth"))
        death = wd_year(_binding(row, "death"))
        dates = f"{birth}/{death}" if birth and death else (birth or death)
        front: dict = {"type": "персона", "id": st.next_id("P", used_ids), "wikidata": qid,
                       "aliases": [], "tags": ["персона"], "источник": f"[[{src}]]"}
        if dates:
            front["даты_жизни"] = dates
        if _binding(row, "occs"):
            front["деятельность"] = _binding(row, "occs")
        if _binding(row, "article"):
            front["wikipedia"] = urllib.parse.unquote(
                _binding(row, "article").rsplit("/", 1)[-1]).replace("_", " ")
        photo = wd_file_name(_binding(row, "image"))
        if photo:
            front["фото_файл"] = photo
        if _binding(row, "burials"):
            front["погребение_текстом"] = _binding(row, "burials")
        descr = _binding(row, "pDescription")
        body = "Персона из Викиданных"
        body += (f": {descr}." if descr else ".")
        body += f"[^1]\n\n## Источники\n\n[^1]: {{}}.\n".format(
            st.md_link(f"Викиданные: {qid}", st.wikidata_url(qid)))
        path, status = st.write_card("персоны", title, front, body, merge=True, protect_body=True)
        if status == "создано":
            made += 1
        else:
            updated += 1
        card = st.read_card(path)
        by_qid[qid] = card
        index[st.title_key(card.title)] = card
    print(f"Викиданные/персоны: строк {len(persons)}, создано {made}, дополнено {updated}, пропущено {skipped}")

    objects = sparql(Q_OBJECTS, "wikidata/objects-p131.json")
    made = updated = skipped = 0
    skipped_types: collections.Counter = collections.Counter()
    for row in objects:
        qid = _binding(row, "item").rsplit("/", 1)[-1]
        label = _binding(row, "itemLabel")
        if not QID_RE.match(qid) or not label or label == qid:
            skipped += 1
            continue
        if qid in by_qid:
            skipped += 1
            continue
        type_label = _binding(row, "typeLabel")
        descr = _binding(row, "itemDescription")
        ctype = classify_wd(type_label, descr)
        if ctype is None:
            skipped += 1
            skipped_types[type_label or "(без типа)"] += 1
            continue
        folder = st.CLASSES[ctype][0]
        title = short_title(st.sanitize_title(label))
        if st.resolve(title, index) is not None:
            title = f"{title} (Викиданные)"
            if st.resolve(title, index) is not None:
                skipped += 1
                continue
        front = {"type": ctype, "id": st.next_id(st.CLASSES[ctype][1], used_ids),
                 "wikidata": qid, "aliases": [], "tags": [ctype], "источник": f"[[{src}]]"}
        coord = _binding(row, "coord")
        m = re.search(r"Point\(\s*([-\d.]+)\s+([-\d.]+)\s*\)", coord)
        if m:
            front["координаты"] = [round(float(m.group(2)), 6), round(float(m.group(1)), 6)]
        if _binding(row, "heritageLabel"):
            front["охрана_текстом"] = _binding(row, "heritageLabel")
        if _binding(row, "article"):
            front["wikipedia"] = urllib.parse.unquote(
                _binding(row, "article").rsplit("/", 1)[-1]).replace("_", " ")
        photo = wd_file_name(_binding(row, "image"))
        if photo:
            front["фото_файл"] = photo
        body = f"{ctype.capitalize()} из Викиданных"
        body += (f": {descr}." if descr else ".")
        body += f"[^1]\n\n## Источники\n\n[^1]: {{}}.\n".format(
            st.md_link(f"Викиданные: {qid}", st.wikidata_url(qid)))
        path, status = st.write_card(folder, title, front, body, merge=True, protect_body=True)
        if status == "создано":
            made += 1
        else:
            updated += 1
        card = st.read_card(path)
        by_qid[qid] = card
        index[st.title_key(card.title)] = card
    print(f"Викиданные/объекты: строк {len(objects)}, создано {made}, дополнено {updated}, пропущено {skipped}")
    if skipped_types:
        print("  пропущены типы: " + ", ".join(f"{k}×{v}" for k, v in skipped_types.most_common(12)))
    return 0


def save_card(card: st.Card) -> None:
    """Перезаписать существующую карточку (front и body уже изменены в памяти)."""
    card.front["updated"] = st.today()
    card.path.write_text(st.render(st._ordered(card.front), card.body), encoding="utf-8")


COMMONS_API = "https://commons.wikimedia.org/w/api.php"
RUWIKI_API = "https://ru.wikipedia.org/w/api.php"


MONTHS = {"january": 1, "february": 2, "march": 3, "april": 4, "may": 5, "june": 6,
          "july": 7, "august": 8, "september": 9, "october": 10, "november": 11, "december": 12}


def clean_photo_date(raw: str) -> str | None:
    """Привести дату съёмки из Викисклада к формату SCHEMA: 2011, 2011-10-22."""
    text = str(raw).strip()
    if not text:
        return None
    m = re.search(r"(\d{4})-(\d{2})-(\d{2})", text)
    if m:
        return f"{m.group(1)}-{m.group(2)}-{m.group(3)}"
    m = re.search(r"(\d{1,2})\s+([A-Za-z]+)\s+(\d{4})", text)
    if m and m.group(2).lower() in MONTHS:
        return f"{m.group(3)}-{MONTHS[m.group(2).lower()]:02d}-{int(m.group(1)):02d}"
    m = re.search(r"(\d{4})", text)
    if m:
        return m.group(1)
    return None


def _imageinfo(site_api: str, names: list[str], cache_prefix: str) -> dict[str, dict]:
    """Метаданные файлов: {имя файла без File:: {url, лицензия, автор, дата}}.

    Запрос идёт POST-ом: имена файлов русские и длинные, GET-URL не влезает.
    """
    import hashlib
    out: dict[str, dict] = {}
    total = (len(names) + 24) // 25
    for number, start in enumerate(range(0, len(names), 25), start=1):
        batch = names[start:start + 25]
        titles = "|".join("File:" + n for n in batch)
        key = hashlib.md5(titles.encode("utf-8")).hexdigest()[:10]
        data = urllib.parse.urlencode({
            "action": "query", "format": "json", "prop": "imageinfo",
            "iiprop": "url|extmetadata",
            "iiextmetadatafilter": "LicenseShortName|Artist|DateTimeOriginal",
            "titles": titles,
        }).encode("utf-8")
        payload = fetch_json(site_api, f"commons/{cache_prefix}-{key}.json", data=data,
                             headers={"Content-Type": "application/x-www-form-urlencoded"},
                             pause=0.7)
        print(f"  {cache_prefix}: пакет {number}/{total}", flush=True)
        # Имена из Викигида приходят с подчёркиваниями («Тамбов._Конюшня.jpg»),
        # API отдаёт их нормализованными (с пробелами) — возвращаем исходное имя,
        # иначе карточка не находит свой файл.
        alias = {n["to"].split(":", 1)[1]: n["from"].split(":", 1)[1]
                 for n in payload.get("query", {}).get("normalized") or []}
        alias.update({n["to"].split(":", 1)[1]: n["from"].split(":", 1)[1]
                      for n in payload.get("query", {}).get("converted") or []})
        for page in payload.get("query", {}).get("pages", {}).values():
            if "imageinfo" not in page:
                continue
            info = page["imageinfo"][0]
            meta = info.get("extmetadata", {})

            def val(field: str) -> str:
                return clean_markup(str(meta.get(field, {}).get("value", "")))

            name = page["title"].split(":", 1)[1]
            name = alias.get(name, name)
            out[name] = {"url": info.get("url", ""), "лицензия": val("LicenseShortName"),
                         "автор_фото": val("Artist"),
                         "дата_съёмки": clean_photo_date(val("DateTimeOriginal")) or ""}
    return out


def import_commons(args) -> int:
    create_source_cards()
    src = SOURCE_TITLES["commons"]
    cards = st.iter_cards()
    wanted: dict[str, list[st.Card]] = collections.defaultdict(list)
    for card in cards:
        name = str(card.front.get("фото_файл") or "").strip()
        if name:
            wanted[name].append(card)
    names = sorted(wanted)
    print(f"файлов к запросу: {len(names)}")
    if not names:
        return 0
    info = _imageinfo(COMMONS_API, names, "commons")
    missing = [n for n in names if n not in info]
    if missing:
        info.update(_imageinfo(RUWIKI_API, missing, "ruwiki"))
        print(f"не найдено на Викискладе, спросили ru.wikipedia: {len(missing)}, "
              f"нашлось {sum(1 for n in missing if n in info)}")
    got = 0
    licenses = collections.Counter()
    for name, meta in info.items():
        for card in wanted.get(name, []):
            front = card.front
            front["фото"] = code_url(name)
            if meta["лицензия"]:
                front["лицензия"] = meta["лицензия"]
                licenses[meta["лицензия"]] += 1
            else:
                licenses["(без лицензии)"] += 1
            if meta["автор_фото"]:
                front["автор_фото"] = meta["автор_фото"][:200]
            if meta["дата_съёмки"]:
                front["дата_съёмки"] = meta["дата_съёмки"][:60]
            else:
                front.pop("дата_съёмки", None)
            front["источник_фото"] = f"[[{src}]]"
            if "![" not in card.body:
                card.body = f"![{card.title}]({front['фото']})\n\n{card.body}"
            save_card(card)
            got += 1
    print(f"карточек с фото: {got}")
    for lic, n in licenses.most_common(10):
        print(f"  {n:>4}  {lic}")
    return 0


def code_url(filename: str) -> str:
    return "https://commons.wikimedia.org/wiki/Special:FilePath/" + urllib.parse.quote(filename)


WIKI_ARTICLES = [
    # статья в ru.wikipedia, папка, каноническое имя, алиасы, доп. поля
    ("История Тамбова", "списки", "История Тамбова", [], {"тема": "история города"}),
    ("Тамбовская губерния", "территории", "Тамбовская губерния", [], {"вид": "губерния"}),
    ("Тамбовская епархия", "учреждения", "Тамбовская епархия", [], {"вид": "епархия"}),
    ("Тамбовский государственный университет", "учреждения",
     "Тамбовский государственный университет", ["ТГУ имени Г. Р. Державина", "ТГУ"], {"вид": "университет"}),
    ("Тамбовский областной краеведческий музей", "учреждения",
     "Тамбовский областной краеведческий музей", [], {"вид": "музей"}),
    ("Цна (приток Мокши)", "природа", "Цна", ["Цна (приток Мокши)"], {"вид": "река"}),
]


def _article_sections(wikitext: str) -> list[tuple[int, str]]:
    out = []
    for m in re.finditer(r"^(=+)\s*(.+?)\s*\1\s*$", wikitext, re.M):
        out.append((len(m.group(1)) - 1, m.group(2).strip()))
    return out


def import_wikipedia(args) -> int:
    create_source_cards()
    src = SOURCE_TITLES["wikipedia"]
    existing = {c.title: c for c in st.iter_cards()}
    index = st.build_index(list(existing.values()))
    used_ids = st.ids_used()
    for i, (article, folder, title, aliases, extra) in enumerate(WIKI_ARTICLES):
        wikitext = api_wikitext("ru.wikipedia.org", article, f"wikipedia/a{i}.json")
        sections = _article_sections(wikitext)
        outline = []
        for level, name in sections:
            if name in ("Примечания", "Литература", "Ссылки", "См. также",
                        "Библиография", "Источники", "Галерея"):
                continue
            outline.append(("  " * max(level - 1, 0)) + f"- {name}")
        ctype = st.FOLDER_TO_TYPE[folder]
        front = {"type": ctype, "id": st.next_id(st.CLASSES[ctype][1], used_ids),
                 "aliases": aliases, "wikipedia": article,
                 "источник": f"[[{src}]]", "tags": [ctype], **extra}
        body = [f"Обзорная статья Русской Википедии «{article}». Разделы ниже — план наполнения "
                "карточки из источников.[^1]", "", "## Разделы статьи", ""]
        body += outline or ["- (разделов нет)"]
        body += ["", "## Источники", "",
                 f"[^1]: {st.md_link(f'Русская Википедия: {article}', st.wiki_url(article))}."]
        path, status = st.write_card(folder, title, front, "\n".join(body) + "\n", merge=True)
        print(f"  {status}: {path.relative_to(st.ROOT)}")
        card = st.read_card(path)
        index[st.title_key(card.title)] = card
    return 0


if __name__ == "__main__":
    sys.exit(cli(sys.argv[1:]))

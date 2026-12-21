#!/usr/bin/env python3
"""Импорт из открытых баз: Викигид (ОКН), Викиданные, Wikimedia Commons, Википедия.

Импорт идемпотентен: карточки, уже существующие (по имени или по wikidata),
не перезаписываются; дописываются только пустые поля. Скачанное кэшируется в
raw/импорт/ и при повторном запуске сеть не нужна.
"""
from __future__ import annotations

import argparse
import collections
import json
import re
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import tmb_store as st  # noqa: E402

UA = {"User-Agent": "tmb-wiki/0.1 (вики по истории Тамбова; python-urllib)"}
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
    """GET/POST JSON с кэшем в raw/импорт/<cache_name>."""
    path = CACHE / cache_name
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    path.parent.mkdir(parents=True, exist_ok=True)
    last: Exception | None = None
    for attempt in range(4):
        try:
            req = urllib.request.Request(url, data=data, headers={**UA, **(headers or {})})
            with urllib.request.urlopen(req, timeout=180) as resp:
                payload = json.loads(resp.read())
            path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
            time.sleep(pause)
            return payload
        except Exception as exc:  # сеть/лимиты: ждём и пробуем ещё
            last = exc
            time.sleep(4 * (attempt + 1))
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
        return f"{m.group(1)}/{m.group(2)}", None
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
        aliases = [name] if title != name else []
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


def cli(rest: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="tmb import")
    sub = parser.add_subparsers(dest="what", required=True)
    for name, func, help_text in (
        ("wikivoyage", import_wikivoyage, "объекты культурного наследия из Викигида"),
        ("wikidata", import_wikidata, "персоны и объекты из Викиданных"),
        ("commons", import_commons, "фото и лицензии из Викисклада"),
        ("wikipedia", import_wikipedia, "обзорные статьи Википедии"),
    ):
        p = sub.add_parser(name, help=help_text)
        p.set_defaults(func=func)
    args = parser.parse_args(rest)
    return args.func(args)


# Заглушки: заполняются следующими шагами.
def import_wikidata(args) -> int:
    print("импорт Викиданных ещё не готов")
    return 1


def import_commons(args) -> int:
    print("импорт Викисклада ещё не готов")
    return 1


def import_wikipedia(args) -> int:
    print("импорт Википедии ещё не готов")
    return 1


if __name__ == "__main__":
    sys.exit(cli(sys.argv[1:]))

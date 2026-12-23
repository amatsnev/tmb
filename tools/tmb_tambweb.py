#!/usr/bin/env python3
"""Тамбовская энциклопедия (tambweb.ru) — полный скан и сверка — `tmb tambweb`.

Сайт на TikiWiki: категории перечислены на главной ссылками
`tiki-listpagesabc.php?categId=N`, статьи категории — там же (листинг по 25,
пагинация `offset=`), страница статьи — SEF-URL `/<href>` c текстом в
`<article class="wikitext">`, рубрикой `.wikiinfo` и рубриками-крошками
`ul.pathcategory`.

Кэш (в git не попадает): `raw/импорт/tambweb/`
  home.html                 — главная
  categories.json           — {id: название} всех рубрик
  list<id>/{off-XXXX.html, items.json, subs.json} — листинги рубрик
  pages/<слаг>.html         — скачанные статьи
  articles.jsonl            — разобранные статьи (одна JSON-строка на статью)
  matches.json              — результат сверки с карточками
  scan-report.md            — отчёт: что есть, что совпало, что можно обновить
  candidates/*.md           — статьи ТЭ, которых у нас нет (по рубрикам)

В `данные/` команда ничего не пишет: скан и сверка, решение о правках — за
человеком.

  tmb tambweb list    — рубрики и полные листинги статей
  tmb tambweb fetch   — скачать статьи (кэш, пауза между запросами)
  tmb tambweb parse   — HTML → articles.jsonl
  tmb tambweb match   — сверка статей с нашими карточками → отчёт
  tmb tambweb scan    — list + fetch + parse + match
  tmb tambweb apply   — внести ТЭ в совпавшие карточки: раздел «Из Тамбовской
                        энциклопедии» со сноской, пустые даты_жизни,
                        деятельность, описание; --dry-run — показать без записи
"""
from __future__ import annotations

import argparse
import collections
import html
import json
import math
import re
import sys
import threading
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
import http.cookiejar
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import tmb_store as st  # noqa: E402

BASE = "https://tambweb.ru/"
UA = {"User-Agent": "tmb-wiki/0.1 (Tambov history wiki; python-urllib)"}
CACHE = st.RAW / "импорт" / "tambweb"
PAGES = CACHE / "pages"
CANDIDATES = CACHE / "candidates"
PAGE_SIZE = 25       # сколько отдаёт TikiWiki по умолчанию (старый кэш «Персоналий»)
LIST_PAGE = 1000     # maxRecords: просим по 1000 статей на страницу листинга
INTERVAL = 0.2      # пауза между запросами на весь процесс, с (≈5 запросов/с)
TIMEOUT = 60
WORKERS = 4
FETCHED_MIN = 1500  # меньше этого — недоскачанная/ошибочная страница

TE_LINK = "[[Тамбовская энциклопедия]]"

# Что стоит добрать в карточку, если поле пустое.
KEY_FIELDS = {
    "персона": ("даты_жизни", "деятельность", "роль", "похоронен_на", "жил_в", "работал_в"),
    "здание": ("год", "архитектор", "владелец", "стиль", "статус"),
    "храм": ("год", "архитектор", "стиль", "статус"),
    "сооружение": ("год", "автор", "статус"),
    "учреждение": ("вид", "основано", "располагалось_в"),
    "предприятие": ("отрасль", "основано", "владельцы"),
    "улица": ("вид", "прежние_названия"),
    "территория": ("вид", "даты_существования"),
    "событие": ("дата", "место", "участники"),
    "некрополь": ("вид", "даты", "где_находится"),
}

_tlock = threading.Lock()
_last = [0.0]
_thread = threading.local()


def _throttle() -> None:
    with _tlock:
        wait = _last[0] + INTERVAL - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        _last[0] = time.monotonic()


def _opener():
    op = getattr(_thread, "opener", None)
    if op is None:
        jar = http.cookiejar.CookieJar()
        op = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(jar), urllib.request.HTTPRedirectHandler())
        op.addheaders = list(UA.items())
        _thread.opener = op
    return op


def get_text(url: str, retries: int = 3) -> str:
    """GET с паузой и повторами; кинет последнюю ошибку, если так и не вышло."""
    last_error: Exception | None = None
    for attempt in range(retries):
        _throttle()
        try:
            with _opener().open(url, timeout=TIMEOUT) as resp:
                return resp.read().decode("utf-8", "replace")
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            last_error = exc
            time.sleep(2 * (attempt + 1))
    raise RuntimeError(f"не скачалось {url}: {last_error}")


def slug(href: str) -> str:
    return re.sub(r"\W+", "_", href).strip("_")


def strip_tags(s: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", s))).strip()


# --- list ---------------------------------------------------------------

CAT_RE = re.compile(r'href="[^"]*tiki-listpagesabc\.php\?categId=(\d+)[^"]*"[^>]*>(.*?)</a>', re.S)
ITEM_RE = re.compile(r'<a href="([^"]+)" class="titleabc"[^>]*>(.*?)</a>', re.S)
SUB_RE = re.compile(r'<div class="subcommentabc">(.*?)</div>', re.S)
SUBALL_RE = re.compile(r'<div class="subcommentabc">.*?</div>', re.S)


def fetch_categories(refresh: bool = False) -> dict[str, str]:
    path = CACHE / "home.html"
    if refresh or not path.exists():
        CACHE.mkdir(parents=True, exist_ok=True)
        path.write_text(get_text(BASE), encoding="utf-8")
    s = path.read_text(encoding="utf-8")
    cats: dict[str, str] = {}
    for m in CAT_RE.finditer(s):
        name = strip_tags(m.group(2))
        if name:
            cats[m.group(1)] = name
    (CACHE / "categories.json").write_text(
        json.dumps(cats, ensure_ascii=False, indent=1), encoding="utf-8")
    return cats


def parse_list_page(s: str) -> dict[str, dict[str, str]]:
    out: dict[str, dict[str, str]] = {}
    for m in ITEM_RE.finditer(s):
        href = html.unescape(m.group(1))
        inner = m.group(2)
        sub_m = SUB_RE.search(inner)
        sub = strip_tags(sub_m.group(1)) if sub_m else ""
        title = strip_tags(SUBALL_RE.sub("", inner))
        if title:
            out[href] = {"title": title, "sub": sub}
    return out


def list_category(cid: str, refresh: bool = False) -> dict[str, dict[str, str]]:
    """Все страницы листинга рубрики → list<cid>/{off-*.html, items.json, subs.json}.

    Просим по LIST_PAGE статей на страницу (maxRecords); старый кэш «Персоналий»
    (list27: страницы по 25, без meta.json) читаем как есть.
    """
    folder = CACHE / f"list{cid}"
    folder.mkdir(parents=True, exist_ok=True)
    legacy = (folder / "items.json").exists() and not (folder / "meta.json").exists()
    size = PAGE_SIZE if legacy else LIST_PAGE
    items: dict[str, dict[str, str]] = {}
    offset = 0
    while offset <= size * 2000:
        path = folder / f"off-{offset:04d}.html"
        if refresh or not path.exists() or path.stat().st_size < 500:
            url = BASE + "tiki-listpagesabc.php?" + urllib.parse.urlencode(
                {"categId": cid, "offset": offset, "maxRecords": size})
            path.write_text(get_text(url), encoding="utf-8")
        page = parse_list_page(path.read_text(encoding="utf-8"))
        if not page:
            break
        items.update(page)
        if len(page) < size:
            break
        offset += size
    (folder / "items.json").write_text(
        json.dumps({h: v["title"] for h, v in items.items()}, ensure_ascii=False, indent=1),
        encoding="utf-8")
    (folder / "subs.json").write_text(
        json.dumps({h: v["sub"] for h, v in items.items()}, ensure_ascii=False, indent=1),
        encoding="utf-8")
    (folder / "meta.json").write_text(
        json.dumps({"page_size": size, "offset_last": offset}, ensure_ascii=False, indent=1),
        encoding="utf-8")
    return items


def all_items() -> dict[str, dict[str, str]]:
    """Объединение листингов всех рубрик: href → {title, sub, cats}."""
    cats_path = CACHE / "categories.json"
    cats = json.loads(cats_path.read_text(encoding="utf-8"))
    union: dict[str, dict] = {}
    for cid, cname in cats.items():
        folder = CACHE / f"list{cid}"
        items = json.loads((folder / "items.json").read_text(encoding="utf-8"))
        subs_path = folder / "subs.json"
        subs = json.loads(subs_path.read_text(encoding="utf-8")) if subs_path.exists() else {}
        for href, title in items.items():
            rec = union.setdefault(href, {"title": title, "sub": subs.get(href, ""), "cats": []})
            if cid not in rec["cats"]:
                rec["cats"].append(cid)
    return union


def cmd_list(args) -> int:
    cats = fetch_categories(refresh=args.refresh)
    print(f"рубрик: {len(cats)}")
    total = 0
    for cid, cname in sorted(cats.items(), key=lambda kv: int(kv[0])):
        items = list_category(cid, refresh=args.refresh)
        total += len(items)
        print(f"  {cid:>2} {cname}: {len(items)}")
    union = all_items()
    print(f"всего статей в листингах (без повторов по рубрикам): {len(union)}"
          f" (с повторами: {total})")
    return 0


# --- fetch --------------------------------------------------------------

def cmd_fetch(args) -> int:
    union = all_items()
    PAGES.mkdir(parents=True, exist_ok=True)
    todo = []
    for href in union:
        path = PAGES / f"{slug(href)}.html"
        if path.exists() and path.stat().st_size >= FETCHED_MIN:
            continue
        todo.append(href)
    print(f"статей в листингах: {len(union)}, в кэше: {len(union) - len(todo)}, скачать: {len(todo)}")
    if args.limit:
        todo = todo[:args.limit]
    failed: list[str] = []
    done = [0]

    def one(href: str) -> tuple[str, bool]:
        path = PAGES / f"{slug(href)}.html"
        url = BASE + urllib.parse.quote(href, safe="/_-()")
        try:
            s = get_text(url)
        except RuntimeError as exc:
            print(f"  ошибка: {exc}", flush=True)
            return href, False
        path.write_text(s, encoding="utf-8")
        with _tlock:
            done[0] += 1
            if done[0] % 100 == 0 or done[0] == len(todo):
                print(f"  {done[0]}/{len(todo)}", flush=True)
        return href, True

    with ThreadPoolExecutor(max_workers=args.workers) as ex:
        for href, ok in ex.map(one, todo):
            if not ok:
                failed.append(href)
    if failed:
        (CACHE / "fetch-failed.txt").write_text("\n".join(failed) + "\n", encoding="utf-8")
    print(f"готово: скачано {len(todo) - len(failed)}, ошибок {len(failed)}")
    return 0 if not failed else 1


# --- parse --------------------------------------------------------------

def _article_text(body: str) -> tuple[str, list[str], list[str], list[str]]:
    """Текст статьи, ссылки на статьи ТЭ, внешние ссылки, картинки."""
    wiki_links: list[str] = []
    external: list[str] = []
    for m in re.finditer(r"<a\s+([^>]+)>", body):
        attrs = m.group(1)
        cls = re.search(r'class="([^"]*)"', attrs)
        href = re.search(r'href="([^"]*)"', attrs)
        if not href:
            continue
        cls_val = cls.group(1) if cls else ""
        if "wiki wiki_page" in cls_val:
            wiki_links.append(html.unescape(href.group(1)))
        elif "wiki external" in cls_val:
            external.append(html.unescape(href.group(1)))
    images = [html.unescape(src) for src in re.findall(r'<img[^>]+src="([^"]+)"', body)]
    images = [src for src in images if "/themes/tmbwiki/images/" not in src and "/home/" not in src]

    s = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", body, flags=re.S)
    s = re.sub(r"<br\s*/?>|</p>|</li>|</h[1-6]>|</div>|</tr>", "\n", s, flags=re.I)
    s = re.sub(r"<[^>]+>", "", s)
    s = html.unescape(s)
    lines = [re.sub(r"[ \t\u00a0]+", " ", ln).strip() for ln in s.split("\n")]
    text = "\n".join(ln for ln in lines if ln)
    return text, wiki_links, external, images


def parse_article(s: str) -> dict:
    m = re.search(r'<article[^>]*class="wikitext[^"]*"[^>]*>(.*?)</article>', s, re.S)
    body = m.group(1) if m else ""
    text, wiki_links, external, images = _article_text(body)
    h1 = re.search(r"<h1[^>]*>(.*?)</h1>", s, re.S)
    rubric = re.search(r'<div class="wikiinfo[^"]*">(.*?)</div>', s, re.S)
    pathcat = re.search(r'<ul class="pathcategory">(.*?)</ul>', s, re.S)
    cats: list[list[str]] = []
    if pathcat:
        for cm in re.finditer(r'href="[^"]*categId=(\d+)[^"]*"[^>]*>(.*?)</a>', pathcat.group(1), re.S):
            cats.append([cm.group(1), strip_tags(cm.group(2))])
    return {
        "h1": strip_tags(h1.group(1)) if h1 else "",
        "rubric": strip_tags(rubric.group(1)) if rubric else "",
        "cats": cats,
        "text": text,
        "wiki_links": wiki_links,
        "external": external,
        "images": images,
        "missing": not body.strip() or "Страница не найдена" in s,
    }


def cmd_parse(args) -> int:
    union = all_items()
    rows: list[dict] = []
    empty = missing = 0
    for href, meta in union.items():
        path = PAGES / f"{slug(href)}.html"
        if not path.exists():
            missing += 1
            continue
        art = parse_article(path.read_text(encoding="utf-8", errors="replace"))
        if art["missing"] or len(art["text"]) < 40:
            empty += 1
        rec = {
            "href": href,
            "url": BASE + href,
            "title": meta["title"],
            "sub": meta["sub"],
            "list_cats": meta["cats"],
            **art,
        }
        rows.append(rec)
    out = CACHE / "articles.jsonl"
    with out.open("w", encoding="utf-8") as fh:
        for rec in rows:
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
    chars = sum(len(r["text"]) for r in rows)
    print(f"разобрано статей: {len(rows)}, пустых/отсутствующих: {empty + missing}, "
          f"знаков текста: {chars}, дамп: {out}")
    return 0


# --- match --------------------------------------------------------------

def norm(s: str) -> str:
    s = unicodedata.normalize("NFD", s)
    s = "".join(ch for ch in s if unicodedata.category(ch) != "Mn")
    s = s.lower().replace("ё", "е").replace("_", " ")
    s = re.sub(r"[^\w]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def tokens(s: str) -> frozenset[str]:
    return frozenset(norm(s).split())


# Ходовые окончания для грубой основы: «АЛЕКСАНДРОВСКОЙ ШКОЛЫ ЗДАНИЕ» и
# «Здание Александровской школы» должны сойтись слово в слово.
ENDINGS = ("иями", "ями", "ами", "ого", "его", "ому", "ему", "ыми", "ими", "ых", "их",
           "ая", "яя", "ое", "ее", "ые", "ие", "ой", "ей", "ий", "ый", "ом", "ем",
           "ам", "ям", "ах", "ях", "ов", "ев", "ия", "ие", "ью", "ию",
           "а", "я", "о", "е", "ы", "и", "у", "ю", "ь", "й")
CAND_SCORE = 0.45     # порог взвешенного совпадения основ для кандидата «глазами»


def stem(w: str) -> str:
    if w.isdigit() or len(w) <= 4:
        return w
    for end in ENDINGS:
        if len(w) - len(end) >= 4 and w.endswith(end):
            return w[:-len(end)]
    return w


def stems(s: str) -> frozenset[str]:
    return frozenset(stem(w) for w in norm(s).split())


def load_articles() -> list[dict]:
    path = CACHE / "articles.jsonl"
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def years_of(text: str) -> list[str]:
    found = re.findall(r"(?<!\d)(1[5-9]\d\d|20[0-2]\d)(?!\d)", text)
    return sorted(set(found))


def card_gaps(card: st.Card) -> list[str]:
    """Пустые ключевые поля карточки — что ТЭ может заполнить."""
    fields = KEY_FIELDS.get(card.type, ())
    return [name for name in fields if card.front.get(name) in (None, "", [])]


def cmd_match(args) -> int:
    articles = load_articles()
    cards = st.iter_cards()
    by_tokens: dict[frozenset[str], list[tuple[str, str]]] = {}
    by_stems: dict[frozenset[str], list[tuple[str, str]]] = {}
    card_stems: dict[str, frozenset[str]] = {}
    by_title = {c.title: c for c in cards}
    df: collections.Counter[str] = collections.Counter()
    for art in articles:
        df.update(stems(art["title"]))
    for card in cards:
        forms = [card.title] + [str(a) for a in (card.front.get("aliases") or [])]
        union: frozenset[str] = frozenset()
        for form in forms:
            if tokens(form):
                by_tokens.setdefault(tokens(form), []).append((card.title, form))
                by_stems.setdefault(stems(form), []).append((card.title, form))
                union |= stems(form)
        card_stems[card.title] = union
        df.update(union)
    docs = len(articles) + len(cards)

    def idf(t: str) -> float:
        return math.log((docs + 1) / (df[t] + 1)) + 0.3

    inverted: dict[str, set[str]] = collections.defaultdict(set)
    for card_title, ss in card_stems.items():
        for t in ss:
            inverted[t].add(card_title)

    matched: dict[str, dict] = {}
    fuzzy: dict[str, dict] = {}
    mentions: dict[str, set[str]] = collections.defaultdict(set)
    unmatched: list[dict] = []

    def add_match(card_title: str, art: dict, form: str, kind: str) -> None:
        rec = matched.setdefault(card_title, {"articles": [], "forms": [], "kind": kind})
        if art["title"] not in rec["articles"]:
            rec["articles"].append(art["title"])
        if form not in rec["forms"]:
            rec["forms"].append(form)
        if kind == "exact":
            rec["kind"] = kind

    for art in articles:
        seen: set[str] = set()
        for card_title, form in by_tokens.get(tokens(art["title"])) or []:
            seen.add(card_title)
            add_match(card_title, art, form, "exact")
        if not seen:
            for card_title, form in by_stems.get(stems(art["title"])) or []:
                if card_title not in seen:
                    seen.add(card_title)
                    add_match(card_title, art, form, "stems")
        if not seen:
            # кандидат по общим основам: совпасть должна самая редкая основа статьи
            ss = stems(art["title"])
            if ss:
                top = max(ss, key=idf)
                counter: collections.Counter[str] = collections.Counter()
                for t in ss:
                    for card_title in inverted.get(t, ()):
                        counter[card_title] += 1
                wa = sum(idf(t) for t in ss)
                scored: list[tuple[float, str]] = []
                for card_title, _shared in counter.most_common(40):
                    inter = ss & card_stems[card_title]
                    if len(inter) < 2 or top not in inter:
                        continue
                    wb = sum(idf(t) for t in card_stems[card_title])
                    wi = sum(idf(t) for t in inter)
                    ca, cb = wi / wa, wi / wb
                    score = 2 * ca * cb / (ca + cb) if ca + cb else 0.0
                    if score >= CAND_SCORE:
                        scored.append((score, card_title))
                for score, card_title in sorted(scored, reverse=True)[:3]:
                    rec = fuzzy.setdefault(card_title, {"score": 0.0, "articles": []})
                    rec["score"] = max(rec["score"], round(score, 2))
                    if art["title"] not in rec["articles"]:
                        rec["articles"].append(art["title"])
        if not seen:
            unmatched.append(art)
        # упоминания наших карточек внутри статьи (викиссылки текста)
        for link in art["wiki_links"]:
            for card_title, _form in (by_tokens.get(tokens(link))
                                      or by_stems.get(stems(link)) or []):
                mentions[card_title].add(art["title"])

    by_kind: dict[str, collections.Counter[str]] = collections.defaultdict(collections.Counter)
    with_te: list[str] = []
    gaps: dict[str, list[str]] = {}
    for card_title, rec in matched.items():
        card = by_title[card_title]
        by_kind[card.type][rec["kind"]] += 1
        rec.update(type=card.type, id=card.id, folder=card.folder, te_ref=TE_LINK in card.body)
        if rec["te_ref"]:
            with_te.append(card_title)
        gaps[card_title] = card_gaps(card)

    out = {
        "articles": len(articles),
        "cards": len(cards),
        "matched_cards": len(matched),
        "matched_by_kind": {t: dict(c) for t, c in by_kind.items()},
        "matched_with_te_ref": len(with_te),
        "fuzzy_cards": len(fuzzy),
        "fuzzy_pairs": sum(len(v["articles"]) for v in fuzzy.values()),
        "unmatched_articles": len(unmatched),
        "matched": matched,
        "fuzzy": fuzzy,
        "mentions": {k: sorted(v) for k, v in sorted(mentions.items())},
    }
    (CACHE / "matches.json").write_text(
        json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    write_report(articles, cards, matched, fuzzy, unmatched, gaps, by_kind, with_te)
    return 0


def _art_index(articles: list[dict]) -> dict[str, dict]:
    return {a["title"]: a for a in articles}


def write_report(articles, cards, matched, fuzzy, unmatched, gaps, by_kind, with_te) -> None:
    art_by_title = _art_index(articles)
    card_by_title = {c.title: c for c in cards}
    cats = json.loads((CACHE / "categories.json").read_text(encoding="utf-8"))
    exact_n = sum(1 for r in matched.values() if r["kind"] == "exact")
    fuzzy_pairs = sum(len(v["articles"]) for v in fuzzy.values())
    lines: list[str] = ["# Скан Тамбовской энциклопедии (tambweb.ru)", ""]
    lines += [
        f"- статей в листингах рубрик: {len(articles)}",
        f"- знаков текста в скачанных статьях: {sum(len(a['text']) for a in articles)}",
        f"- наших карточек: {len(cards)}",
        f"- совпало с нашими карточками точно по названию: {exact_n}",
        f"- совпало по основам слов (сверить): {len(matched) - exact_n}",
        f"- из всех совпадений уже со сноской на ТЭ: {len(with_te)}",
        f"- кандидатов по общим словам (проверить глазами): {fuzzy_pairs} пар на {len(fuzzy)} карточек",
        f"- статей ТЭ без нашей карточки: {len(unmatched)}",
        "",
        "## Рубрики",
        "",
        "| id | рубрика | статей в листинге |",
        "|---|---|---|",
    ]
    for cid, cname in sorted(cats.items(), key=lambda kv: int(kv[0])):
        items = json.loads((CACHE / f"list{cid}" / "items.json").read_text(encoding="utf-8"))
        lines.append(f"| {cid} | {cname} | {len(items)} |")
    lines += ["", "## Совпадения по классам карточек", "",
              "| класс | точно | по основам |", "|---|---|---|"]
    for t, kinds in sorted(by_kind.items(), key=lambda kv: -(kv[1]["exact"] + kv[1]["stems"])):
        lines.append(f"| {t} | {kinds['exact']} | {kinds['stems']} |")

    lines += ["", "## Кандидаты на обновление (наша карточка ← статья ТЭ)", ""]
    todo = sorted((t for t in matched if not matched[t]["te_ref"]),
                  key=lambda t: (matched[t]["kind"] != "exact", matched[t]["type"], t))
    if not todo:
        lines.append("нет")
    for t in todo:
        rec = matched[t]
        details = []
        for at in rec["articles"][:3]:
            a = art_by_title.get(at)
            if not a:
                continue
            yrs = years_of(a["text"])
            yr_txt = f", годы: {', '.join(yrs[:6])}" if yrs else ""
            details.append(f"«{at}» ({a['rubric'] or a['sub'] or '—'}; "
                           f"{len(a['text'])} зн.{yr_txt})")
        gap = gaps.get(t) or []
        gap_txt = f"; пусто у нас: {', '.join(gap)}" if gap else ""
        mark = "точно" if rec["kind"] == "exact" else "по основам"
        lines.append(f"- [{mark}] {t} ({rec['type']}, {rec['id']}): "
                     + "; ".join(details) + gap_txt)

    lines += ["", "## Кандидаты по общим основам — проверить глазами", "",
              "| статья ТЭ | наша карточка | совпадение |", "|---|---|---|"]
    if not fuzzy:
        lines.append("| — | — | — |")
    for card_title, rec in sorted(fuzzy.items()):
        card = card_by_title[card_title]
        for at in rec["articles"]:
            lines.append(f"| {at} | {card_title} ({card.type}) | {rec['score']} |")

    lines += ["", "## Статьи ТЭ, которых у нас нет", ""]
    CANDIDATES.mkdir(parents=True, exist_ok=True)
    for old in CANDIDATES.glob("*.md"):
        old.unlink()
    rev_fuzzy: dict[str, list[str]] = collections.defaultdict(list)
    for card_title, rec in fuzzy.items():
        for at in rec["articles"]:
            rev_fuzzy[at].append(f"{card_title} ({rec['score']})")
    groups: dict[str, list[dict]] = collections.defaultdict(list)
    for a in unmatched:
        cids = [c for c, _n in a["cats"]] or (a["list_cats"] or ["0"])[:1]
        groups[cids[0]].append(a)
    for cid in sorted(groups, key=int):
        cname = cats.get(cid, "без рубрики")
        fname = f"{int(cid):02d}-{re.sub(r'[^\wа-яА-ЯёЁ]+', '_', cname).strip('_').lower()}.md"
        lines.append(f"- {cname} ({cid}): {len(groups[cid])} → `candidates/{fname}`")
        body = [f"# {cname}: статьи ТЭ, которых у нас нет", ""]
        for a in sorted(groups[cid], key=lambda x: x["title"]):
            sub = a["rubric"] or a["sub"]
            note = ""
            if rev_fuzzy.get(a["title"]):
                note = f" — возможно наша: {', '.join(rev_fuzzy[a['title']])}"
            body.append(f"- {a['title']}" + (f" — {sub}" if sub else "") + note
                        + f" — {a['url']}")
        (CANDIDATES / fname).write_text("\n".join(body) + "\n", encoding="utf-8")

    path = CACHE / "scan-report.md"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"отчёт: {path}")
    print(f"кандидаты: {CANDIDATES} ({len(groups)} рубрик)")


# --- apply --------------------------------------------------------------

MAX_PARA = 1600        # знаков первого абзаца статьи на карточку

# Карточки, которым статья ТЭ не подходит как есть — нужны руки.
SKIP = {
    "Тамбов. Покровская церковь":
        "статья ТЭ — о Покровской церкви, а карточка — снимок: дата и автор фотографии "
        "из статьи не следуют",
    "Безобразов Александр Михайлович":
        "в карточке смешаны два человека: цитата Википедии о сенаторе (1783–1871), "
        "а даты_жизни и QID — 1853–1931",
}

# Карточки, которым подходит статья ТЭ с другим заголовком (сверено глазами).
# «МУЖСКОЙ ГИМНАЗИИ ЗДАНИЕ» — памятник в Моршанске (Лотикова, 52), а тамбовская
# гимназия (Советская, 116) — статья «МУЖСКАЯ ГИМНАЗИЯ». Снимок Покровской церкви
# (фотография) получает не статью, а храм — [[Церковь Покрова Пресвятой Богородицы]].
EXTRA_ARTICLES = {
    "Здание мужской гимназии": "МУЖСКА́Я ГИМНА́ЗИЯ",
    "Церковь Покрова Пресвятой Богородицы": "ПОКРО́ВСКАЯ ЦЕ́РКОВЬ, Тамбов",
}

# Поля не-персон, которые статья ТЭ называет прямо (сверено глазами по тексту).
MANUAL_FIELDS = {
    "Гостиный двор": {"стиль": "классицизм"},          # «в стиле русского классицизма»
    "Дом культуры «Знамя труда»": {"архитектор": "А.Т. Свирчевский"},
    "Дом политического просвещения": {"архитектор": "В.Г. Самородов"},
    "Первое духовное училище": {"архитектор": "Шитов"},  # «по плану архитектора Шитова»
    "Питиримовская гимназия": {"год": "1910-1912"},    # «Строилась в 1910–1912»
    "Тамбовская епархия": {"основано": "1682"},
    "Тамбовский троллейбус": {"основано": "1955"},     # первая очередь 5 ноября 1955
    "Котовск": {"вид": "город"},
    "Тамбовская губерния": {"даты_существования": "1796-1928"},  # губерния с 1796, упразднена 1928
}

YEAR_RE = re.compile(r"(?<!\d)(1[5-9]\d\d|20[0-2]\d)(?!\d)")


def deacc(s: str) -> str:
    """Снять ударения ТЭ (комбинируемый акут U+0301), не ломая «й» и «ё»."""
    return unicodedata.normalize("NFC", unicodedata.normalize("NFD", s).replace("\u0301", ""))


def _paren_inner(text: str):
    """Содержимое скобок верхнего уровня по порядку (вложенные скобки — часть внутреннего)."""
    i = 0
    while True:
        i = text.find("(", i)
        if i < 0:
            return
        depth = 0
        j = i
        while j < len(text):
            if text[j] == "(":
                depth += 1
            elif text[j] == ")":
                depth -= 1
                if depth == 0:
                    break
            j += 1
        yield text[i + 1:j]
        i = j + 1


def date_block(text: str) -> str:
    """Скобки с годами жизни: «(07 (19).08.1837, Москва – 21.09 (03.10).1901, Москва)»."""
    for inner in _paren_inner(text):
        if YEAR_RE.search(inner) or "?" in inner:
            return inner
    return ""


def parse_life_dates(block: str) -> str:
    """Блок дат ТЭ → канон `YYYY-YYYY` / `YYYY` / `~YYYY-YYYY` / `?-YYYY`. """
    m = re.search(r"\s+[–—-]\s+|[–—]|(?<=\d\d)-(?=\d{4}|\?)", block)
    left, right = (block[:m.start()], block[m.end():]) if m else (block, "")

    def one(part: str, last: bool = False) -> str:
        ys = YEAR_RE.findall(part)
        if not ys:
            return ""
        y = ys[-1] if last else ys[0]
        if re.search(r"ок\.|около|не ранее|не позднее|после|предпол", part):
            y = "~" + y
        return y

    birth, death = one(left), one(right, last=True)
    if birth and death:
        if int(birth.lstrip("~")) > int(death.lstrip("~")):
            return ""  # опечатка в статье (рождение позже смерти) — не берём
        if birth.lstrip("~") == death.lstrip("~"):
            return birth
        return f"{birth}-{death}"
    if birth:
        return birth
    if death:
        return f"?-{death}"  # год рождения неизвестен, известен год смерти
    return ""


def _caps_head_fix(para: str) -> str:
    """Шапку из прописных («БАЛАШОВ (Балашев) …», «ПОКРОВСКАЯ ЦЕРКОВЬ …») — в обычный
    регистр: первое слово с заглавной, остальные слова шапки — строчными."""
    words = para.split(" ")
    first_done = False
    for i, w in enumerate(words):
        letters = [ch for ch in w if ch.isalpha()]
        if not letters:
            continue
        if any(ch.islower() for ch in letters):
            break
        if len(letters) < 2 or not re.search(r"[АЕЁИОУЫЭЮЯ]", "".join(letters)):
            continue  # «В.» или аббревиатура без гласных — не трогаем
        low = "".join(ch.lower() if ch.isupper() else ch for ch in w)
        if not first_done:
            k = next(j for j, ch in enumerate(low) if ch.isalpha())
            low = low[:k] + low[k].upper() + low[k + 1:]
            first_done = True
        words[i] = low
    return " ".join(words)


def lead_paragraph(art: dict, card_title: str) -> str:
    """Первый абзац статьи: ударения сняты, название — как называется карточка."""
    para = re.sub(r"\s+", " ", deacc(art["text"].split("\n")[0])).strip()
    title_u = re.sub(r"\s+", " ", deacc(art["title"]).replace("_", " ")).strip().upper()
    if title_u and para.upper().startswith(title_u):
        para = card_title + para[len(title_u):]
    else:
        para = _caps_head_fix(para)
    return para


def trim_para(para: str, limit: int = MAX_PARA) -> tuple[str, bool]:
    if len(para) <= limit:
        return para, False
    cut = para[:limit]
    pos = max(cut.rfind(". "), cut.rfind("! "), cut.rfind("? "))
    if pos >= limit // 3:
        cut = cut[:pos + 1]
    else:
        sp = cut.rfind(" ")
        if sp > 0:
            cut = cut[:sp]
    cut = cut.rstrip()
    if not cut.endswith((".", "!", "?")):
        cut += "…"
    return cut, True


def occupation_of(art: dict) -> str:
    """Занятия из рубрики ТЭ, если такие значения есть в таблице сфер `tmb_persons`."""
    import tmb_persons
    known = set().union(*tmb_persons.RUBRIC_TOKENS.values())
    rub = art.get("rubric") or art.get("sub") or ""
    hits: list[str] = []
    for part in re.split(r"[,;]", rub):
        part = part.strip().lower()
        if part in known and part not in hits:
            hits.append(part)
    return "; ".join(hits)


def insert_te_section(body: str, label: str, para: str) -> str:
    """Раздел — до первого авто-блока (tmb_related/photo его пересобирают и съедают
    по переводу строки вокруг, прилипание к цитате) и до «## Источники»."""
    section = f"## Из Тамбовской энциклопедии\n\n{para}[^{label}]\n\n"
    if body.startswith("## Источники") or body.startswith("<!-- tmb:auto:"):
        return section + body
    stops = [i for i in (body.find("\n## Источники"), body.find("\n<!-- tmb:auto:"))
             if i >= 0]
    if not stops:
        return body.rstrip() + "\n\n" + section
    i = min(stops)
    return body[:i].rstrip("\n") + "\n\n" + section + body[i + 1:]


def cmd_apply(args) -> int:
    path = CACHE / "matches.json"
    if not path.exists():
        print("нет matches.json — сначала `tmb tambweb match`")
        return 1
    data = json.loads(path.read_text(encoding="utf-8"))
    arts = {a["title"]: a for a in load_articles()}
    cards = {c.title: c for c in st.iter_cards()}
    jobs: list[tuple[str, str]] = []
    for title, rec in data["matched"].items():
        if title not in EXTRA_ARTICLES:
            jobs.append((title, rec["articles"][0]))
    for title, art_title in EXTRA_ARTICLES.items():
        jobs.append((title, art_title))
    updated: list[str] = []
    skipped: list[tuple[str, str]] = []
    applied: list[tuple[str, str, str]] = []
    conflicts: list[tuple[str, str, str]] = []
    no_date: list[tuple[str, str]] = []
    trimmed = 0
    for title, art_title in jobs:
        card = cards.get(title)
        if card is None:
            skipped.append((title, "карточка не найдена"))
            continue
        has_section = TE_LINK in card.body          # раздел уже стоит — доливаем поля
        if not has_section and title in SKIP:
            skipped.append((title, SKIP[title]))
            continue
        if not has_section and args.limit and len(updated) >= args.limit:
            break
        art = arts.get(art_title)
        if art is None:
            skipped.append((title, f"статья «{art_title}» не найдена в дампе"))
            continue
        raw_para = art["text"].split("\n")[0].strip()
        if not has_section and len(raw_para) < 40:
            skipped.append((title, "первый абзац статьи пуст/слишком короток"))
            continue

        front = dict(card.front)
        for key, value in MANUAL_FIELDS.get(title, {}).items():
            if front.get(key) in (None, "", []):
                front[key] = value
                applied.append((title, key, value))
        if card.type == "персона":
            blk = date_block(raw_para)
            parsed = parse_life_dates(blk) if blk else ""
            old = str(front.get("даты_жизни") or "")
            if not old:
                if parsed:
                    front["даты_жизни"] = parsed
                    applied.append((title, "даты_жизни", parsed))
                else:
                    no_date.append((title, blk or raw_para[:90]))
            elif parsed:
                oy, ny = re.findall(r"\d{4}", old), re.findall(r"\d{4}", parsed)
                if oy and ny and (oy[0] != ny[0]
                                  or (len(oy) > 1 and len(ny) > 1 and oy[1] != ny[1])):
                    conflicts.append((title, old, f"{parsed} — «{art_title}»"))
            if not front.get("деятельность"):
                occ = occupation_of(art)
                if occ:
                    front["деятельность"] = occ
                    applied.append((title, "деятельность", occ))
            if not front.get("описание"):
                rub = (art.get("rubric") or art.get("sub") or "").strip()
                if rub:
                    front["описание"] = rub
                    applied.append((title, "описание", rub))

        body = card.body
        if not has_section:
            para = lead_paragraph(art, title)
            para, cut = trim_para(para)
            trimmed += 1 if cut else 0
            label = st.next_footnote_label(body)
            art_display = deacc(art["title"]).replace("_", " ")
            body = st.add_footnote_def(
                body, label, f"[[Тамбовская энциклопедия]], статья «{art_display}».")
            body = insert_te_section(body, label, para)
        if body == card.body and front == card.front:
            continue
        front["updated"] = st.today()
        if args.dry_run:
            updated.append(title)
            if len(updated) <= 3:
                print("=" * 20, title)
                print(body)
            continue
        card.path.write_text(st.render(front, body), encoding="utf-8")
        updated.append(title)

    report = ["# Применение Тамбовской энциклопедии к карточкам", ""]
    report.append(f"- дата: {st.today()}")
    report.append(f"- обновлено карточек: {len(updated)}"
                  + (" (dry-run, не записано)" if args.dry_run else ""))
    report.append(f"- первый абзац обрезан по {MAX_PARA} знаков: {trimmed}")
    report.append(f"- пропущено: {len(skipped)}")
    report.append(f"- заполнено полей: {len(applied)}")
    report.append(f"- расхождений дат с уже заполненными: {len(conflicts)}")
    report += ["", "## Пропуски (нужны руки)", ""]
    for title, why in skipped:
        report.append(f"- {title} — {why}")
    report += ["", "## Заполненные поля", ""]
    for title, key, value in applied:
        report.append(f"- {title}: {key} = {value}")
    report += ["", "## Расхождения дат — наши даты не менялись", ""]
    for title, old, new in conflicts:
        report.append(f"- {title}: у нас {old}, в статье ТЭ {new}")
    report += ["", "## Персоны, которым даты не заполнены", ""]
    for title, blk in no_date:
        report.append(f"- {title} — «{blk}»")
    (CACHE / "apply-report.md").write_text("\n".join(report) + "\n", encoding="utf-8")
    print(f"обновлено карточек: {len(updated)}"
          + (" (dry-run)" if args.dry_run else ""))
    print(f"пропущено: {len(skipped)}; полей заполнено: {len(applied)}; "
          f"расхождений дат: {len(conflicts)}; без дат: {len(no_date)}; обрезано абзацев: {trimmed}")
    print(f"отчёт: {CACHE / 'apply-report.md'}")
    return 0


# --- CLI ----------------------------------------------------------------

def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="tmb tambweb",
                                     description="Тамбовская энциклопедия: скан и сверка")
    sub = parser.add_subparsers(dest="cmd", required=True)
    for name, help_text in (("list", "рубрики и полные листинги статей"),
                            ("fetch", "скачать статьи в кэш"),
                            ("parse", "HTML → articles.jsonl"),
                            ("match", "сверка с нашими карточками → отчёт"),
                            ("apply", "внести ТЭ в совпавшие карточки (раздел, сноска, поля)"),
                            ("scan", "list + fetch + parse + match")):
        p = sub.add_parser(name, help=help_text)
        p.add_argument("--refresh", action="store_true", help="заново скачать листинги")
        p.add_argument("--limit", type=int, default=0, help="fetch: только первые N")
        p.add_argument("--dry-run", action="store_true", help="apply: показать, не писать")
        p.add_argument("--workers", type=int, default=WORKERS)
    args = parser.parse_args(argv)
    if args.cmd == "list":
        return cmd_list(args)
    if args.cmd == "fetch":
        return cmd_fetch(args)
    if args.cmd == "parse":
        return cmd_parse(args)
    if args.cmd == "match":
        return cmd_match(args)
    if args.cmd == "apply":
        return cmd_apply(args)
    if args.cmd == "scan":
        if cmd_list(args) != 0:
            return 1
        if cmd_fetch(args) != 0:
            return 1
        cmd_parse(args)
        return cmd_match(args)
    return 0


if __name__ == "__main__":
    sys.exit(main())

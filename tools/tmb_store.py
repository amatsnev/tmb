#!/usr/bin/env python3
"""Хранилище карточек вики: чтение, запись, индексы, викиссылки.

Формат файла: YAML frontmatter между строками `---`, затем markdown-тело.
Имя файла без `.md` — каноническое имя сущности (оно уникально во всём дереве).
"""
from __future__ import annotations

import datetime
import re
from dataclasses import dataclass, field
from pathlib import Path

import yaml

# libyaml (CSafeLoader) читает frontmatter в разы быстрее; без него — обычный safe_load.
_YAML_LOADER = getattr(yaml, "CSafeLoader", yaml.SafeLoader)

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "данные"
RAW = ROOT / "raw"
EXTRACTS = ROOT / "извлечения"

# type -> (папка, префикс id)
CLASSES = {
    "персона": ("персоны", "P"),
    "здание": ("здания", "B"),
    "сооружение": ("сооружения", "S"),
    "храм": ("храмы", "H"),
    "учреждение": ("учреждения", "U"),
    "предприятие": ("предприятия", "E"),
    "улица": ("улицы", "R"),
    "территория": ("территории", "T"),
    "природа": ("природа", "N"),
    "событие": ("события", "V"),
    "некрополь": ("некрополи", "K"),
    "карта": ("карты", "M"),
    "фотография": ("фотографии", "F"),
    "источник": ("источники", "I"),
    "термин": ("термины", "W"),
    "символика": ("символика", "X"),
    "маршрут": ("маршруты", "A"),
    "список": ("списки", "L"),
}
FOLDER_TO_TYPE = {folder: t for t, (folder, _) in CLASSES.items()}
PREFIX_TO_TYPE = {prefix: t for t, (_, prefix) in CLASSES.items()}

WIKILINK_RE = re.compile(r"\[\[([^\[\]|#]+?)(?:#[^\[\]|]*)?(?:\|[^\[\]]*)?\]\]")
# YYYY, YYYY-MM, YYYY-MM-DD, ~YYYY, YYYY/YYYY; граница диапазона может быть `?`
# (неизвестна, напр. `?-1781` — известен только год смерти); допускается хвост `?`.
# Дата: YYYY, YYYY-MM, YYYY-MM-DD, ~YYYY, диапазон YYYY-YYYY (канон) или старый YYYY/YYYY;
# `?` вместо границы диапазона — она неизвестна; в конце `?` — «дата сомнительна».
_DATE_BOUND = r"(?:~?\d{4}|\?)"
DATE_RE = re.compile(
    rf"^(?:{_DATE_BOUND}[-/]{_DATE_BOUND}|~?\d{{4}}(?:-\d{{2}}(?:-\d{{2}})?)?)\?$"
    rf"|^(?:{_DATE_BOUND}[-/]{_DATE_BOUND}|~?\d{{4}}(?:-\d{{2}}(?:-\d{{2}})?)?)$"
)
DATE_FIELDS = {
    "год", "дата", "даты_жизни", "дата_утверждения", "основано", "закрыто",
    "разрушен", "закрыт", "даты_существования", "created", "updated", "дата_съёмки",
    "годы_в_должности", "утрачено_год",
}
STATUS_VALUES = {"существует", "утрачено", "перестроено", "строится", "неизвестно",
                 "руинировано", "аварийное", "пострадало"}
# Утраченные: объекта нет. Повреждённые: стоит, но не intact — руина, аварийное, горело.
STATUS_GONE = {"утрачено"}
STATUS_DAMAGED = {"руинировано", "аварийное", "пострадало"}
# Причина утраты или повреждения — поле `причина_утраты`.
LOSS_CAUSES = {"снос", "пожар", "разрушение", "разборка", "перестройка", "иное"}
# Статусы, при которых осмысленны причина_утраты и утрачено_год.
STATUS_LOSSY = STATUS_GONE | STATUS_DAMAGED | {"перестроено"}
BOOLEAN_TRUE = {"true", "yes"}


class CardError(Exception):
    """Ошибка разбора карточки."""


@dataclass
class Card:
    path: Path
    front: dict
    body: str

    @property
    def title(self) -> str:
        return self.path.stem

    @property
    def rel(self) -> str:
        return str(self.path.relative_to(ROOT))

    @property
    def type(self) -> str:
        return str(self.front.get("type", ""))

    @property
    def id(self) -> str:
        return str(self.front.get("id", ""))

    @property
    def folder(self) -> str:
        return self.path.parent.name

    def links(self) -> list[tuple[str, int]]:
        """Все викиссылки карточки: (цель, строка в теле или 0 для frontmatter)."""
        out: list[tuple[str, int]] = []
        for n, line in enumerate(self.body.splitlines(), start=1):
            for m in WIKILINK_RE.finditer(line):
                out.append((m.group(1).strip(), n))
        for value in _walk_strings(self.front):
            for m in WIKILINK_RE.finditer(value):
                out.append((m.group(1).strip(), 0))
        return out

    def text(self) -> str:
        """Тело без викиссылок-целей: подписи остаются, скобки снимаются."""
        return WIKILINK_RE.sub(lambda m: m.group(0).split("|")[-1].rstrip("]").lstrip("["), self.body)


def _walk_strings(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for v in value.values():
            yield from _walk_strings(v)
    elif isinstance(value, (list, tuple)):
        for v in value:
            yield from _walk_strings(v)


def today() -> str:
    return datetime.date.today().isoformat()


def title_key(name: str) -> str:
    """Ключ сравнения имён: без регистра, «ё»→«е», без лишних пробелов."""
    return re.sub(r"\s+", " ", name.replace("ё", "е").replace("Ё", "Е")).strip().lower()


def split_frontmatter(text: str) -> tuple[dict, str]:
    if not text.startswith("---"):
        raise CardError("нет frontmatter: файл должен начинаться с `---`")
    end = text.find("\n---", 3)
    if end < 0:
        raise CardError("frontmatter не закрыт строкой `---`")
    raw = text[3:end].lstrip("\n")
    body = text[end + 4:].lstrip("\n")
    try:
        front = yaml.load(raw, Loader=_YAML_LOADER) or {}
    except yaml.YAMLError as exc:
        raise CardError(f"нечитаемый YAML: {exc}") from exc
    if not isinstance(front, dict):
        raise CardError("frontmatter должен быть словарём")
    return front, body


def read_card(path: Path) -> Card:
    front, body = split_frontmatter(path.read_text(encoding="utf-8"))
    return Card(path=path, front=front, body=body)


def card_paths(folders: list[str] | None = None) -> list[Path]:
    """Пути карточек дерева данные/ в порядке обхода.

    `index.md` в папке класса — страница раздела (её тело сайт показывает на
    `/<папка>/`), а не карточка: в подсчёт, validate и ссылки она не входит.
    """
    paths: list[Path] = []
    for path in sorted(DATA.rglob("*.md")):
        if path.parent.name not in FOLDER_TO_TYPE:
            continue
        if path.name == "index.md":
            continue
        if folders and path.parent.name not in folders:
            continue
        paths.append(path)
    return paths


def iter_cards(folders: list[str] | None = None) -> list[Card]:
    """Все карточки дерева данные/ (служебное/ не входит — там генерируемое).

    Читаются только папки классов из CLASSES: главная страница `данные/index.md`
    и служебные файлы карточками не считаются.
    """
    return [read_card(path) for path in card_paths(folders)]


def build_index(cards: list[Card]) -> dict[str, Card]:
    """Индекс по каноническому имени и алиасам: ключ title_key -> карточка."""
    index: dict[str, Card] = {}
    for card in cards:
        index[title_key(card.title)] = card
        for alias in _aliases(card.front):
            index.setdefault(title_key(alias), card)
    return index


def _aliases(front: dict) -> list[str]:
    value = front.get("aliases") or []
    if isinstance(value, str):
        value = [value]
    return [str(v) for v in value if str(v).strip()]


def resolve(target: str, index: dict[str, Card]) -> Card | None:
    """Найти карточку по цели ссылки: по имени, по пути, по алиасу."""
    name = target.replace("\\", "/").split("/")[-1].strip()
    if name.endswith(".md"):
        name = name[:-3]
    return index.get(title_key(name))


# --- запись -------------------------------------------------------------

_SAFE_SCALAR = re.compile(r"^[^\s:#\[\]{}\"'|>&*!%@`,?~-][^:#\[\]{}\"'|>&*!%@`\n]*$")
_DATE_LIKE = re.compile(r"^[~?\d][\d\-/?]*$")
_BOOL_LIKE = {"true", "false", "null", "yes", "no", "~", "on", "off"}


def _needs_quote(text: str) -> bool:
    if text == "" or _DATE_LIKE.match(text):
        return True
    if text.lower() in _BOOL_LIKE:
        return True
    if not _SAFE_SCALAR.match(text):
        return True
    if text != text.strip():
        return True
    return False


def _yaml_scalar(value) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return repr(value) if isinstance(value, float) else str(value)
    text = str(value)
    if _needs_quote(text):
        return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'
    return text


def dump_front(front: dict) -> str:
    """Детерминированный YAML: порядок ключей сохраняется, даты всегда в кавычках."""
    lines = ["---"]
    for key, value in front.items():
        if value is None or value == "" or value == []:
            continue
        if isinstance(value, (list, tuple)):
            lines.append(f"{key}:")
            for item in value:
                lines.append(f"  - {_yaml_scalar(item)}")
        elif isinstance(value, dict):
            lines.append(f"{key}:")
            for k, v in value.items():
                lines.append(f"  {k}: {_yaml_scalar(v)}")
        else:
            lines.append(f"{key}: {_yaml_scalar(value)}")
    lines.append("---")
    return "\n".join(lines) + "\n"


def sanitize_title(title: str) -> str:
    """Имя файла без запрещённых символом и лишних пробелов."""
    cleaned = title.replace("[[", "").replace("]]", "").strip()
    cleaned = re.sub(r'[\\/:*?"<>|\n\r\t]+', " ", cleaned)
    cleaned = cleaned.replace("«", "«").replace("»", "»")
    return re.sub(r"\s+", " ", cleaned).strip(" .")


def card_path(folder: str, title: str) -> Path:
    return DATA / folder / (sanitize_title(title) + ".md")


def render(front: dict, body: str) -> str:
    body = body.strip()
    return dump_front(front) + "\n" + (body + "\n" if body else "")


def write_card(folder: str, title: str, front: dict, body: str = "",
               merge: bool = False, protect_body: bool = False) -> tuple[Path, str]:
    """Записать карточку. merge=True — дополнить существующую, не затирая заполненное."""
    path = card_path(folder, title)
    front = dict(front)
    front.setdefault("type", FOLDER_TO_TYPE.get(folder, ""))
    now = today()
    if merge and path.exists():
        old = read_card(path)
        changed = False
        merged = dict(old.front)
        for key, value in front.items():
            if value is None or value == "" or value == []:
                continue
            current = merged.get(key)
            if current is None or current == "" or current == []:
                merged[key] = value
                changed = True
        if not merged.get("updated"):
            merged["updated"] = now
            changed = True
        if changed:
            merged["updated"] = now
        new_body = old.body
        if not protect_body and (not old.body.strip() or _is_stub(old.body)) and body.strip():
            new_body = body
            changed = True
        if not changed:
            return path, "без изменений"
        path.write_text(render(_ordered(merged), new_body), encoding="utf-8")
        return path, "дополнено"
    front.setdefault("created", now)
    front["updated"] = now
    if path.exists() and not merge:
        return path, "уже есть"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(render(_ordered(front), body), encoding="utf-8")
    return path, "создано"


KEY_ORDER = ["type", "id", "aliases", "created", "updated"]


def _ordered(front: dict) -> dict:
    """Порядок ключей: служебные сверху, дальше — как были."""
    out: dict = {}
    for key in KEY_ORDER:
        if key in front:
            out[key] = front[key]
    for key, value in front.items():
        if key not in out:
            out[key] = value
    return out


def _is_stub(body: str) -> bool:
    """Заготовка: короткое тело без сносок и разделов."""
    return len(body) < 200 and "## " not in body and "[^" not in body


def ids_used() -> set[str]:
    used: set[str] = set()
    for card in iter_cards():
        if card.id:
            used.add(card.id)
    return used


def next_id(prefix: str, used: set[str]) -> str:
    num = 0
    for value in used:
        if value.startswith(prefix + "-"):
            try:
                num = max(num, int(value.split("-", 1)[1]))
            except ValueError:
                continue
    num += 1
    new = f"{prefix}-{num:04d}"
    used.add(new)
    return new


def is_auto(text: str) -> bool:
    return text.lstrip().startswith("<!-- tmb:auto")


# --- сноски и вставка блоков в тело карточки ----------------------------

FOOTNOTE_DEF_RE = re.compile(r"^\[\^([^\]\s]+)\]:[ \t]*(.*)$", re.M)
FOOTNOTE_REF_RE = re.compile(r"\[\^([^\]\s]+)\](?!:)")
LEAD_BLOCK_RE = re.compile(r"^<!-- tmb:lead -->\n?.*?\n?<!-- /tmb:lead -->\n*", re.S | re.M)
IMAGE_LINE_RE = re.compile(r"^(?:!\[[^\n]*\]\([^\n]*\)\s*\n+)+")


def footnote_defs(body: str) -> list[tuple[str, str]]:
    return [(m.group(1), m.group(2)) for m in FOOTNOTE_DEF_RE.finditer(body)]


def footnote_for(body: str, hint: str | None = None) -> str | None:
    """Метка подходящей сноски: по тексту источника (hint), иначе первая."""
    defs = footnote_defs(body)
    if not defs:
        return None
    if hint:
        key = hint.strip().strip("[]").split("|")[0].strip()
        for label, text in defs:
            if key and key in text:
                return label
    return defs[0][0]


def next_footnote_label(body: str) -> str:
    numbers = [int(label) for label, _ in footnote_defs(body) if label.isdigit()]
    return str(max(numbers, default=0) + 1)


def add_footnote_def(body: str, label: str, text: str) -> str:
    if re.search(rf"^\[\^{re.escape(label)}\]:", body, re.M):
        return body
    line = f"[^{label}]: {text}"
    if "## Источники" in body:
        return body.rstrip() + "\n" + line + "\n"
    return body.rstrip() + "\n\n## Источники\n\n" + line + "\n"


def ensure_footnote(body: str, hint: str | None, source_text: str) -> tuple[str, str]:
    """Вернуть (тело, метка) — при необходимости добавив определение сноски."""
    label = footnote_for(body, hint)
    if label:
        return body, label
    label = next_footnote_label(body)
    return add_footnote_def(body, label, source_text), label


def insert_after_images(body: str, block: str) -> str:
    """Вставить блок в начало тела, но после ведущих картинок."""
    m = IMAGE_LINE_RE.match(body)
    if m:
        return body[:m.end()] + block + body[m.end():]
    return block + body


def insert_after_prelude(body: str, block: str) -> str:
    """Вставить блок после ведущих картинок и блока tmb:lead."""
    keep = ""
    tail = body
    m = IMAGE_LINE_RE.match(tail)
    if m:
        keep += tail[:m.end()]
        tail = tail[m.end():]
    m = LEAD_BLOCK_RE.match(tail)
    if m:
        keep += tail[:m.end()]
        tail = tail[m.end():]
    return keep + block + tail


# --- ссылки на внешние источники ----------------------------------------

def wikidata_url(qid: str) -> str:
    return f"https://www.wikidata.org/wiki/{qid.strip()}"


def wiki_url(article: str) -> str:
    import urllib.parse
    return "https://ru.wikipedia.org/wiki/" + urllib.parse.quote(article.strip().replace(" ", "_"))


def sobory_url(sid: str) -> str:
    return f"https://sobory.ru/article/?object={str(sid).strip()}"


def md_link(label: str, url: str) -> str:
    return f"[{label}]({url})"

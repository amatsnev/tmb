#!/usr/bin/env python3
"""Аудиогиды: теги источников и сводная таблица — `tmb audioguides`.

Поле `аудиогид` карточки — список ссылок на озвучку объекта. Источников два:
  «Артефакт» (`ar.culture.ru`) — виртуальная выставка «Купеческий квартал: голоса
      торговых улиц», ссылка на страницу экспоната (ставит `tmb artefact`);
  «Мобильный гид» (`city.tambov.gov.ru`) — проект администрации города, ссылка на
      файл .WAV (ставит `tmb mobgid`).
По домену ссылки команда ставит вложенные теги `аудиогид/артефакт` и
`аудиогид/мобильный-гид` (как `персона/век/…` у персон — руками не пишутся) и собирает
сводную таблицу `списки/Аудиогиды.md` (её же обновляет `tmb gen`).

  tmb audioguides           — счётчики, теги и таблица (записать)
  tmb audioguides --check   — ничего не писать, показать, что изменилось бы
"""
from __future__ import annotations

import argparse
import collections
import re
import sys
import urllib.parse
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import tmb_store as st  # noqa: E402

TAG_PREFIX = "аудиогид/"
ARTEFACT = "артефакт"
MOBGID = "мобильный-гид"
SOURCES = (ARTEFACT, MOBGID)
HOSTS = {"ar.culture.ru": ARTEFACT, "city.tambov.gov.ru": MOBGID}
SOURCE_NAME = {ARTEFACT: "«Артефакт»", MOBGID: "«Мобильный гид»"}
LIST_TITLE = "Аудиогиды"
LIST_SUBJECT = "аудиогиды"
CODE_RE = re.compile(r"GID_(\d+)")
GROUPS = (("здание", "Здания"), ("храм", "Храмы"), ("сооружение", "Сооружения"),
          ("учреждение", "Учреждения"), ("улица", "Улицы"), ("", "Прочее"))


# --- ссылки и источники -------------------------------------------------

def urls(card: st.Card) -> list[str]:
    """Ссылки поля `аудиогид` (одиночную строку тоже понимаем)."""
    value = card.front.get("аудиогид")
    if isinstance(value, str):
        value = [value]
    return [str(u).strip() for u in (value or []) if str(u).strip()]


def source_of(url: str) -> str | None:
    """Источник ссылки по домену; чужие ссылки — None."""
    host = (urllib.parse.urlsplit(str(url)).hostname or "").lower()
    if host.startswith("www."):
        host = host[4:]
    return HOSTS.get(host)


def sources(card: st.Card) -> list[str]:
    """Источники аудиогида карточки в постоянном порядке."""
    found = {source_of(u) for u in urls(card)} - {None}
    return [s for s in SOURCES if s in found]


def code_of(url: str) -> str | None:
    """Код объекта «Мобильного гида» из имени файла (GID_45_… → 45)."""
    m = CODE_RE.search(str(url))
    return m.group(1) if m else None


def slug_of(url: str) -> str:
    """Слаг экспоната «Артефакта» — последний отрезок пути."""
    path = urllib.parse.urlsplit(str(url)).path.rstrip("/")
    return path.rsplit("/", 1)[-1]


# --- теги ---------------------------------------------------------------

def own_tags(card: st.Card) -> list[str]:
    """Теги карточки без наших производных (`аудиогид/…`)."""
    return [str(t) for t in (card.front.get("tags") or [])
            if not str(t).startswith(TAG_PREFIX)]


def derived_tags(card: st.Card) -> list[str]:
    """Наши теги: по одному на источник аудиогида."""
    return [TAG_PREFIX + s for s in sources(card)]


def card_tags(card: st.Card) -> list[str]:
    """Свои теги как были + производные."""
    return own_tags(card) + derived_tags(card)


def sync_tags(apply: bool = True) -> tuple[int, list[str]]:
    """Проставить производные теги. Возвращает (сколько карточек изменилось, образец)."""
    changed = 0
    sample: list[str] = []
    for card in st.iter_cards():
        tags = card_tags(card)
        if tags == [str(t) for t in (card.front.get("tags") or [])]:
            continue
        changed += 1
        if len(sample) < 5:
            sample.append(f"{card.title}: {', '.join(derived_tags(card)) or '—'}")
        if not apply:
            continue
        front = dict(card.front)
        front["tags"] = tags
        front["updated"] = st.today()
        card.path.write_text(st.render(st._ordered(front), card.body), encoding="utf-8")
    return changed, sample


# --- сводная таблица ----------------------------------------------------

def _mobgid_cell(url: str) -> str:
    code = code_of(url)
    return f"[код {code}]({url})" if code else f"[файл]({url})"


def _artefact_cell(url: str) -> str:
    return f"[{slug_of(url)}]({url})"


def _cell(links: list[str], render) -> str:
    return " · ".join(render(u) for u in links) if links else "—"


def _group(card: st.Card) -> str:
    return card.type if card.type in dict(GROUPS) else ""


def render(cards: list[st.Card]) -> str:
    """Тело сводной таблицы `списки/Аудиогиды.md` — только из карточек."""
    with_audio = [c for c in cards if urls(c)]
    per: collections.Counter[str] = collections.Counter()
    both = 0
    for card in with_audio:
        srcs = sources(card)
        per.update(srcs)
        if len(srcs) > 1:
            both += 1
    out = [f"Аудиогиды по объектам: карточек со звуком — {len(with_audio)}; "
           f"{SOURCE_NAME[MOBGID]} — {per[MOBGID]}, {SOURCE_NAME[ARTEFACT]} — {per[ARTEFACT]}, "
           f"оба источника — {both}. Таблица собирается из поля `аудиогид` карточек "
           "командой `tmb audioguides` (и `tmb gen`)[^1]. Слушать «Мобильный гид» можно "
           "прямо на сайте: [[Мобильный гид]] — список объектов с плеером и картой.", ""]
    for ctype, label in GROUPS:
        group = sorted((c for c in with_audio if _group(c) == ctype),
                       key=lambda c: c.title)
        if not group:
            continue
        out += [f"## {label}", "", f"Карточек: {len(group)}.", ""]
        out += ["| Объект | Адрес | Мобильный гид | Артефакт |",
                "| --- | --- | --- | --- |"]
        for card in group:
            links = urls(card)
            mob = [u for u in links if source_of(u) == MOBGID]
            art = [u for u in links if source_of(u) == ARTEFACT]
            addr = str(card.front.get("адрес") or "—")
            out.append(f"| [[{card.title}]] | {addr} | {_cell(mob, _mobgid_cell)} | "
                       f"{_cell(art, _artefact_cell)} |")
        out.append("")
    out += ["## Источники", "",
            "[^1]: [[Мобильный гид — Тамбов]] — звуковые экскурсии администрации города "
            "Тамбова (ссылки на файлы `.WAV`, в таблице — код объекта из имени файла); "
            "[[Артефакт — Купеческий квартал]] — виртуальная выставка Центральной городской "
            "библиотеки на портале «Артефакт» (ссылки на страницы экспонатов, в таблице — "
            "слаг экспоната). Теги `аудиогид/мобильный-гид` и `аудиогид/артефакт` стоят "
            "в карточках по этим же ссылкам."]
    return "\n".join(out)


def build_list(dry_run: bool = False) -> Path:
    """Записать (или показать, с dry_run) сводную таблицу `списки/Аудиогиды.md`."""
    import tmb_collect as ct

    return ct.write_collection(LIST_TITLE, LIST_SUBJECT, render(st.iter_cards()), dry_run)


# --- отчёт и CLI --------------------------------------------------------

def summary() -> list[str]:
    cards = st.iter_cards()
    with_audio = [c for c in cards if urls(c)]
    per: collections.Counter[str] = collections.Counter()
    both = 0
    unknown: list[str] = []
    for card in with_audio:
        srcs = sources(card)
        per.update(srcs)
        if len(srcs) > 1:
            both += 1
        if any(source_of(u) is None for u in urls(card)):
            unknown.append(card.title)
    lines = [f"карточек с аудиогидом: {len(with_audio)}; "
             f"{SOURCE_NAME[MOBGID]} — {per[MOBGID]}, {SOURCE_NAME[ARTEFACT]} — {per[ARTEFACT]}, "
             f"оба источника — {both}"]
    if unknown:
        lines.append("ссылки незнакомых источников: " + ", ".join(unknown))
    return lines


def run(apply: bool = True) -> int:
    changed, sample = sync_tags(apply=apply)
    verb = "записано" if apply else "изменилось бы"
    print(f"теги: карточек {verb}: {changed}")
    for line in sample:
        print("  ", line)
    for line in summary():
        print(line)
    if apply:
        path = build_list()
        print("записано:", path.relative_to(st.ROOT))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="tmb audioguides",
        description="Теги источников аудиогидов и сводная таблица `списки/Аудиогиды.md`")
    parser.add_argument("--check", action="store_true",
                        help="ничего не писать, показать что изменилось бы")
    args = parser.parse_args(argv)
    return run(apply=not args.check)


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
"""Классификация персон: века и сферы занятий.

Оси две, обе — вложенными тегами в `tags` карточки:

  `персона/век/XIX`       — век рождения (из поля `даты_жизни`, иначе `годы_в_должности`)
  `персона/сфера/спорт`   — сфера занятий (из `деятельность`, `должность` и ролевых тегов)

  tmb persons              — проставить теги (идемпотентно)
  tmb persons --check      — что изменится, ничего не пишет
  tmb persons --list       — какие занятия и должности не отнесены ни к одной сфере

Теги ставит только эта команда (импорт их не пишет и не затирает). Сводные таблицы
«Персоны по векам» и «Персоны по сферам» собираются по тем же правилам в `tmb collect`
(значит, и в `tmb gen`) — это `build_all` ниже.
"""
from __future__ import annotations

import argparse
import collections
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import tmb_store as st  # noqa: E402

CENTURY_PREFIX = "персона/век/"
SPHERE_PREFIX = "персона/сфера/"
GENERATED_PREFIXES = (CENTURY_PREFIX, SPHERE_PREFIX)

# Сфера → занятия из поля `деятельность` (значения Викиданных как есть, без нормализации).
# Занятие может стоять в нескольких сферах: «музыкальный педагог» — и музыка, и наука.
RUBRIC_TOKENS: dict[str, set[str]] = {
    "спорт": {
        "спортсмен", "футболист", "футбольный тренер", "футбольный судья", "хоккеист",
        "хоккейный тренер", "тренер", "тренер по боксу", "шахматист", "шахматный композитор",
        "теннисист", "велогонщик", "бегун на короткие дистанции", "легкоатлет", "метатель диска",
        "лыжник", "лыжный гонщик", "горнолыжник", "биатлонист", "конькобежец", "пловец",
        "гребец на каноэ", "тяжелоатлет", "борец", "боец смешанных единоборств",
        "волейболист", "художественный гимнаст", "спортивный стрелок",
    },
    "наука": {
        "учёный", "военный учёный", "учёный-литературовед", "физик", "химик", "математик",
        "биолог", "ботаник", "геолог", "географ", "генетик", "астроном", "эколог",
        "микробиолог", "гидробиолог", "физиолог", "анатом", "паразитолог", "статистик",
        "археолог", "историк", "историк искусства", "историк литературы", "военный историк",
        "литературовед", "филолог", "лингвист", "лингвист-индолог", "социолингвист",
        "славист", "востоковед", "кореевед", "англист", "философ", "психолог", "экономист",
        "изобретатель", "исследователь", "профессор", "доцент", "ректор", "преподаватель",
        "преподаватель университета", "преподаватель публичного права", "педагог",
        "музыкальный педагог", "театральный педагог", "учитель", "библиотекарь", "архивист",
    },
    "медицина": {
        "врач", "психотерапевт", "фармаколог", "учёный-медик",
    },
    "литература": {
        "писатель", "поэт", "прозаик", "публицист", "литературный критик", "переводчик",
        "эссеист", "мемуарист", "писатель-фантаст", "писатель-путешественник",
        "поэт-песенник", "автор-исполнитель", "издатель",
    },
    "искусство": {
        "художник", "скульптор", "художник-гравёр", "художник по текстилю",
        "театральный художник-декоратор", "дизайнер", "текстильный дизайнер", "фотограф",
        "деятель искусств",
    },
    "музыка": {
        "композитор", "музыкант", "пианист", "певец", "оперный певец", "дирижёр", "хормейстер",
        "гитарист", "балалаечник", "клавишник", "аранжировщик", "музыковед",
        "музыкальный критик", "музыкальный продюсер", "звукорежиссёр", "автор песен",
        "автор-исполнитель", "поэт-песенник", "музыкальный педагог", "кинокомпозитор",
    },
    "театр и кино": {
        "актёр", "киноактёр", "театральный актёр", "телеактёр", "режиссёр", "кинорежиссёр",
        "театральный режиссёр", "сценарист", "кинопродюсер", "телепродюсер",
        "организатор кинопроизводства", "директор театра", "артист цирка", "комик", "юморист",
        "шоумен", "игрок КВН", "театральный педагог", "театральный художник-декоратор",
        "звукорежиссёр", "кинокомпозитор",
    },
    "архитектура": {
        "архитектор",
    },
    "церковь": {
        "православный священник", "православный епископ", "католический священник",
        "христианское духовенство", "богослов",
    },
    "власть и право": {
        "политик", "государственный деятель", "государственный служащий", "городской голова",
        "дипломат", "революционер", "диссидент", "правозащитник", "активист",
        "комиссар движения «Наши»", "прокурор", "полицейский", "милиционер", "юрист",
        "адвокат",
    },
    "военное дело": {
        "военнослужащий", "офицер", "военачальник", "солдат", "снайпер", "разведчик",
        "партизан", "командир дивизии", "лётчик", "военный лётчик", "лётчик-испытатель",
        "военный инженер", "военный учёный", "военный историк", "военный корреспондент",
    },
    "торговля": {
        "предприниматель", "бизнесмен", "торговец", "инвестор",
    },
    "журналистика": {
        "журналист", "тележурналист", "ведущий", "телеведущий", "пресс-секретарь",
        "главный редактор", "редактор", "редактор текста", "ютубер", "видеоблогер",
        "медиавед", "медиаменеджер", "военный корреспондент",
    },
    "техника": {
        "инженер", "инженер-конструктор", "инженер-механик", "военный инженер",
        "изобретатель", "специалист в области информатики",
    },
}

# Запасной путь: если ни занятия, ни должности нет — смотрим `описание` (слова в нём).
# Срабатывает только когда первые два источника пусты, поэтому ложных срабатываний нет.
DESCRIPTION_KEYWORDS: dict[str, tuple[str, ...]] = {
    "медицина": ("хирург", "врач", "доктор медицины", "медик"),
    "литература": ("писатель", "поэт", "публицист"),
    "искусство": ("художник", "скульптор"),
    "музыка": ("композитор", "музыкант", "певец"),
    "театр и кино": ("артист", "актёр", "режиссёр"),
    "архитектура": ("архитектор",),
    "церковь": ("священник", "епископ", "митрополит", "протоиерей"),
    "наука": ("учёный", "историк", "краевед", "профессор", "педагог"),
    "спорт": ("спортсмен", "футболист", "тренер"),
    "военное дело": ("генерал", "полковник", "офицер", "герой советского союза",
                     "кавалер ордена славы", "военачальник", "лётчик"),
    "власть и право": ("мэр", "глава города", "градоначальник", "губернатор", "депутат"),
}

# Порядок разделов в сборнике «Персоны по сферам» и в тегах.
SPHERE_ORDER = list(RUBRIC_TOKENS)

# Должность (поле `должность` и ролевые теги вроде «губернатор») → сфера.
ROLE_RUBRICS: dict[str, tuple[str, ...]] = {
    "епископ Тамбовский": ("церковь",),
    "генерал-губернатор": ("власть и право",),
    "губернатор": ("власть и право",),
    "вице-губернатор": ("власть и право",),
    "правитель наместничества": ("власть и право",),
    "губернский предводитель дворянства": ("власть и право",),
    "архитектор": ("архитектура",),
    "скульптор": ("искусство",),
}

_TOKEN_SPHERES: dict[str, tuple[str, ...]] = {}
for _sphere, _tokens in RUBRIC_TOKENS.items():
    for _token in _tokens:
        _TOKEN_SPHERES.setdefault(_token, ())
        _TOKEN_SPHERES[_token] += (_sphere,)

ROMAN = (
    (1000, "M"), (900, "CM"), (500, "D"), (400, "CD"), (100, "C"), (90, "XC"),
    (50, "L"), (40, "XL"), (10, "X"), (9, "IX"), (5, "V"), (4, "IV"), (1, "I"),
)


def roman(number: int) -> str:
    out = []
    for value, sign in ROMAN:
        while number >= value:
            out.append(sign)
            number -= value
    return "".join(out)


# --- карточка → занятия, века, теги ------------------------------------

def activity_tokens(card: st.Card) -> list[str]:
    """Занятия из поля `деятельность`: значения Викиданных через «;»."""
    raw = str(card.front.get("деятельность") or "")
    return [part.strip() for part in raw.split(";") if part.strip()]


def own_tags(card: st.Card) -> list[str]:
    """Теги карточки как есть, без наших производных (век, сфера)."""
    return [str(t) for t in (card.front.get("tags") or [])
            if not str(t).startswith(GENERATED_PREFIXES)]


def role_names(card: st.Card) -> list[str]:
    """Должности персоны: поле `должность` и ролевые теги (кроме `персона` и наших)."""
    out = []
    duty = str(card.front.get("должность") or "").strip()
    if duty:
        out.append(duty)
    for tag in own_tags(card):
        if tag != "персона" and tag not in out:
            out.append(tag)
    return out


def description_spheres(card: st.Card) -> list[str]:
    """Сферы по полю `описание`, когда занятия и должности ничего не дали."""
    text = str(card.front.get("описание") or "").lower()
    if not text:
        return []
    found = [sphere for sphere, words in DESCRIPTION_KEYWORDS.items()
             if any(word in text for word in words)]
    return [sphere for sphere in SPHERE_ORDER if sphere in found]


def spheres(card: st.Card) -> list[str]:
    """Сферы занятий персоны в порядке SPHERE_ORDER."""
    found: set[str] = set()
    for token in activity_tokens(card):
        found.update(_TOKEN_SPHERES.get(token, ()))
    for role in role_names(card):
        found.update(ROLE_RUBRICS.get(role, ()))
    if not found:
        found.update(description_spheres(card))
    return [sphere for sphere in SPHERE_ORDER if sphere in found]


def life_years(card: st.Card) -> list[int]:
    """Годы из `даты_жизни`, иначе из `годы_в_должности` (для тех, у кого дат нет).

    `даты_жизни` с `?` вместо года рождения (`?-1781`) — это год смерти: век
    рождения по нему не считаем, спускаемся к `годы_в_должности`.
    """
    for key in ("даты_жизни", "годы_в_должности"):
        raw = str(card.front.get(key) or "")
        if key == "даты_жизни" and raw.strip().startswith("?"):
            continue
        years = [int(y) for y in re.findall(r"\b(1[5-9]\d{2}|20\d{2})\b", raw)]
        if years:
            return years
    return []


def century(card: st.Card) -> str | None:
    """Век первой из известных дат персоны, римскими цифрами."""
    years = life_years(card)
    if not years:
        return None
    return roman((min(years) - 1) // 100 + 1)


def derived_tags(card: st.Card) -> list[str]:
    """Наши теги персоны: век, затем сферы."""
    tags = []
    cent = century(card)
    if cent:
        tags.append(CENTURY_PREFIX + cent)
    tags += [SPHERE_PREFIX + sphere for sphere in spheres(card)]
    return tags


def card_tags(card: st.Card) -> list[str]:
    """Полный набор тегов: свои (как были) + производные."""
    return own_tags(card) + derived_tags(card)


# --- tmb persons --------------------------------------------------------

def sync_tags(apply: bool = True) -> tuple[int, list[str]]:
    """Проставить производные теги. Возвращает (сколько карточек изменилось, образец)."""
    changed = 0
    sample: list[str] = []
    for card in st.iter_cards(["персоны"]):
        tags = card_tags(card)
        if tags == list(card.front.get("tags") or []):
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


def report() -> None:
    """Чего классификация не знает: занятия и должности без сферы."""
    cards = st.iter_cards(["персоны"])
    unknown_tokens: collections.Counter[str] = collections.Counter()
    unknown_roles: collections.Counter[str] = collections.Counter()
    without_sphere: list[str] = []
    for card in cards:
        for token in activity_tokens(card):
            if token not in _TOKEN_SPHERES:
                unknown_tokens[token] += 1
        for role in role_names(card):
            if role != "персона" and role not in ROLE_RUBRICS:
                unknown_roles[role] += 1
        if not spheres(card):
            without_sphere.append(card.title)
    print(f"персон: {len(cards)}, известных занятий: {len(_TOKEN_SPHERES)}, "
          f"сфер: {len(SPHERE_ORDER)}")
    if unknown_tokens:
        print("занятия без сферы: " + ", ".join(f"{t} ({n})"
                                                for t, n in unknown_tokens.most_common()))
    if unknown_roles:
        print("должности без сферы: " + ", ".join(f"{t} ({n})"
                                                  for t, n in unknown_roles.most_common()))
    print(f"персон без сферы: {len(without_sphere)}")
    if without_sphere:
        print("  " + ", ".join(without_sphere[:20])
              + (f" … ещё {len(without_sphere) - 20}" if len(without_sphere) > 20 else ""))


def summary() -> None:
    cards = st.iter_cards(["персоны"])
    spheres_count: collections.Counter[str] = collections.Counter()
    centuries_count: collections.Counter[str] = collections.Counter()
    for card in cards:
        spheres_count.update(spheres(card))
        cent = century(card)
        if cent:
            centuries_count[cent] += 1
    print("по сферам: " + ", ".join(f"{s} — {spheres_count[s]}" for s in SPHERE_ORDER))
    counts = sorted(centuries_count.items(), key=lambda kv: _roman_value(kv[0]))
    print("по векам: " + ", ".join(f"{c} — {n}" for c, n in counts))


# --- сборники (зовёт tmb collect / tmb gen) -----------------------------

def _table(header: list[str], rows: list[list[str]]) -> list[str]:
    out = ["| " + " | ".join(header) + " |", "| " + " | ".join("---" for _ in header) + " |"]
    out += ["| " + " | ".join(row) + " |" for row in rows]
    out.append("")
    return out


def _write(title: str, subject: str, body: list[str], dry_run: bool) -> Path:
    import tmb_collect as ct

    return ct.write_collection(title, subject, "\n".join(body), dry_run)


def _life(card: st.Card) -> str:
    """Годы жизни; если их нет — годы в должности (по ним и взят век)."""
    if card.front.get("даты_жизни"):
        return str(card.front["даты_жизни"])
    if card.front.get("годы_в_должности"):
        return f"в должности {card.front['годы_в_должности']}"
    return "—"


def _occupation(card: st.Card) -> str:
    """Занятие для таблиц: `деятельность`, иначе должность, иначе описание."""
    for key in ("деятельность", "должность", "описание"):
        value = str(card.front.get(key) or "").strip()
        if value:
            return value
    return "—"


def build_centuries(dry_run: bool = False) -> int:
    """Сборник «Персоны по векам»: века рождения, внутри — по годам."""
    cards = st.iter_cards(["персоны"])
    by_century: dict[str, list[st.Card]] = collections.defaultdict(list)
    undated: list[st.Card] = []
    for card in cards:
        cent = century(card)
        if cent:
            by_century[cent].append(card)
        else:
            undated.append(card)

    dated = sum(len(v) for v in by_century.values())
    body = [f"Персоны по векам рождения: {dated} из {len(cards)} карточек с датами "
            "(поле `даты_жизни`, для должностных лиц без дат — `годы_в_должности`). "
            "Собирается из карточек автоматически; тот же век стоит тегом "
            "`персона/век/…`. Сферы занятий — на странице [[Персоны по сферам]][^1].", ""]
    for cent in sorted(by_century, key=lambda c: _roman_value(c)):
        rows = sorted(by_century[cent],
                      key=lambda c: (min(life_years(c) or [9999]), c.title))
        body += [f"## {cent} век", "", f"Персон: {len(rows)}.", ""]
        body += _table(["Годы жизни", "Персона", "Занятие"],
                       [[_life(c), f"[[{c.title}]]", _occupation(c)]
                        for c in rows])
    if undated:
        body += ["## Без дат жизни", "", f"Персон: {len(undated)}.", ""]
        body += _table(["Персона", "Должность / занятие"],
                       [[f"[[{c.title}]]", _occupation(c)]
                        for c in sorted(undated, key=lambda c: c.title)])
    body += ["## Источники", "",
             "[^1]: поле `даты_жизни` карточек; основа — [[Викиданные]] и [[Русская Википедия]]."]
    _write("Персоны по векам", "персоны по векам", body, dry_run)
    return dated


def _roman_value(value: str) -> int:
    table = {"I": 1, "V": 5, "X": 10, "L": 50, "C": 100}
    total, prev = 0, 0
    for ch in reversed(value):
        num = table.get(ch, 0)
        total += -num if num < prev else num
        prev = max(prev, num)
    return total


def build_spheres(dry_run: bool = False) -> int:
    """Сборник «Персоны по сферам»: занятия из Викиданных и должности."""
    cards = st.iter_cards(["персоны"])
    by_sphere: dict[str, list[st.Card]] = collections.defaultdict(list)
    for card in cards:
        for sphere in spheres(card):
            by_sphere[sphere].append(card)
    classified = sum(len(v) for v in by_sphere.values())
    body = [f"Персоны по сферам занятий: {len(cards)} карточек, из них в сферы разнесены "
            f"{sum(1 for c in cards if spheres(c))}. Сфера берётся из поля `деятельность` "
            "(значения [[Викиданные|Викиданных]]) и должности (`должность`, ролевые теги), "
            "тот же набор стоит тегом `персона/сфера/…`. Века рождения — на странице "
            "[[Персоны по векам]][^1].", ""]
    body += _table(["Сфера", "Персон"],
                   [[sphere, str(len(by_sphere.get(sphere, [])))] for sphere in SPHERE_ORDER])
    for sphere in SPHERE_ORDER:
        rows = sorted(by_sphere.get(sphere, []), key=lambda c: c.title)
        if not rows:
            continue
        body += [f"## {sphere}", "", f"Персон: {len(rows)}.", ""]
        body += _table(["Персона", "Годы жизни", "Занятие"],
                       [[f"[[{c.title}]]", _life(c), _occupation(c)]
                        for c in rows])
    body += ["## Источники", "",
             "[^1]: поля `деятельность` и `должность` карточек; основа — [[Викиданные]] "
             "и [[Русская Википедия]]."]
    _write("Персоны по сферам", "персоны по сферам занятий", body, dry_run)
    return classified


SECTION_AUTO = "<!-- tmb:auto — собирается `tmb gen`, руками не править -->"


def _cell_link(target: str, alias: str) -> str:
    """Викиссылка для ячейки таблицы: разделитель алиаса экранирован (`\\|`)."""
    return f"[[{target}\\|{alias}]]"


def _role_cell(role: str) -> str:
    """Должность в таблице категорий: ссылка на сборник, где она расписана по годам."""
    import tmb_collect as ct

    if role == "епископ Тамбовский":
        return _cell_link("Епископы Тамбовской епархии", role)
    if role in ct.GUBERNIA_ROLES:
        return _cell_link(f"Правители Тамбовской губернии#{role.capitalize()}", role)
    return role


def build_section(dry_run: bool = False) -> Path:
    """Страница раздела «Персоны» (`данные/персоны/index.md`): категории и списки.

    Quartz берёт `index.md` папки как тело её страницы (`/персоны/`), а ниже сам
    показывает алфавитный список карточек. Здесь — категории по векам, сферам и
    должностям (ссылки ведут в разделы сборников) и ссылки на сами сборники.
    Якоря рассчитаны на заголовки без счётчиков (`## XIX век`, `## спорт`).
    """
    cards = st.iter_cards(["персоны"])
    centuries: collections.Counter[str] = collections.Counter()
    undated = 0
    for card in cards:
        cent = century(card)
        if cent:
            centuries[cent] += 1
        else:
            undated += 1
    sphere_counts: collections.Counter[str] = collections.Counter()
    roles: collections.Counter[str] = collections.Counter()
    for card in cards:
        sphere_counts.update(spheres(card))
        roles.update(role_names(card))

    body: list[str] = [
        f"{len(cards)} карточек персон: от воевод и епископов XVII века до современных "
        "спортсменов и политиков. Категории — по векам рождения, сферам занятий и "
        "должностям; полные списки — в сборниках. В конце страницы — все карточки "
        "раздела по алфавиту.",
        "",
        "## Категории",
        "",
        "### По векам рождения",
        "",
    ]
    rows = [[_cell_link(f"Персоны по векам#{cent} век", f"{cent} век"), str(centuries[cent])]
            for cent in sorted(centuries, key=_roman_value)]
    if undated:
        rows.append([_cell_link("Персоны по векам#Без дат жизни", "без дат жизни"), str(undated)])
    body += _table(["Век", "Персон"], rows)
    body += ["### По сферам занятий", ""]
    body += _table(["Сфера", "Персон"],
                   [[_cell_link(f"Персоны по сферам#{sphere}", sphere), str(sphere_counts[sphere])]
                    for sphere in SPHERE_ORDER if sphere_counts[sphere]])
    body += ["### По должностям", ""]
    body += _table(["Должность", "Персон"],
                   [[_role_cell(role), str(count)] for role, count in roles.most_common()])
    body += [
        "## Списки",
        "",
        "- [[Персоны по векам]] — все персоны по векам и годам рождения",
        "- [[Персоны по сферам]] — по сферам занятий",
        "- [[Правители Тамбовской губернии]] — губернаторы, вице-губернаторы, "
        "предводители дворянства по годам",
        "- [[Епископы Тамбовской епархии]] — епископы Тамбовские по годам",
        "- [[служебное/Каталог#Персона|Каталог]] — все персоны одним списком",
        "- [[служебное/Статистика|Статистика]] — сколько всего собрано",
    ]
    path = st.DATA / "персоны" / "index.md"
    if dry_run:
        return path
    text = st.dump_front({"title": "Персоны"}) + "\n" + SECTION_AUTO + "\n\n" \
        + "\n".join(body).strip() + "\n"
    path.write_text(text, encoding="utf-8")
    return path


def build_all(dry_run: bool = False) -> int:
    dated = build_centuries(dry_run)
    classified = build_spheres(dry_run)
    build_section(dry_run)
    if not dry_run:
        print(f"сборники: Персоны по векам ({dated}), Персоны по сферам ({classified}) → данные/списки/")
    return 0


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="tmb persons")
    parser.add_argument("--check", action="store_true", help="показать изменения, ничего не писать")
    parser.add_argument("--list", action="store_true", help="что не отнесено ни к одной сфере")
    args = parser.parse_args(argv)
    if args.list:
        report()
        summary()
        return 0
    changed, sample = sync_tags(apply=not args.check)
    if args.check:
        print(f"теги изменились бы у {changed} карточек")
    else:
        print(f"теги персон обновлены: {changed} карточек")
    for line in sample:
        print("  ", line)
    if not args.check:
        build_all()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

#!/usr/bin/env python3
"""Состояние сохранности зданий: `tmb status` и страница «Утраченные здания».

  tmb status                      — отчёт: где в тексте сказано про снос, пожар,
                                    разрушение, и что предлагается записать в поля
                                    статус / причина_утраты / утрачено_год
  tmb status --apply              — записать однозначные случаи
  tmb status --apply --all        — записать и неоднозначные (год «по состоянию на…»,
                                    год перед словом, «предположительно»)
  tmb status --apply --dry-run    — показать, что было бы записано, ничего не меняя

Блоки `<!-- tmb:auto:… -->` (PastVu, связанное) из текста выкидываются: слова
«утрачена» в названиях чужих снимков — не про эту карточку. Отчёт пишется
в `данные/служебное/Утрата — кандидаты.md`, сводная страница
`данные/служебное/Утраченные здания.md` собирается `tmb gen`.
"""
from __future__ import annotations

import argparse
import collections
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import tmb_store as st  # noqa: E402

AUTO_RE = re.compile(r"<!-- tmb:auto[^>]*-->.*?<!-- /tmb:auto[^>]*-->", re.S)
AUTO_NOTE = "<!-- tmb:auto — собрано `tmb gen`, руками не править -->"

# Слова-причины. Порядок важен: первое совпадение в фразе задаёт причину.
CAUSE_PATTERNS: list[tuple[str, re.Pattern]] = [
    ("снос", re.compile(r"(?<![а-яё])снес(?:ти|[её]н[а-яё]{0,3}|ен[а-яё]{0,3})", re.I)),
    ("разборка", re.compile(r"(?<![а-яё])разобран(?:а|о|ы)?(?![а-яё])", re.I)),
    # «пожар», но не «пожарный»: пожарное общество и пожарная часть — не про утрату
    ("пожар", re.compile(r"(?<![а-яё])пожар(?:а|у|ом|е|ы|ов)?(?![а-яё])", re.I)),
    ("разрушение", re.compile(
        r"(?<![а-яё])(?:разрушен[а-яё]{0,3}|разрушени[а-яё]{0,3}|взорван[а-яё]{0,3}|уничтожен[а-яё]{0,3})",
        re.I)),
    ("перестройка", re.compile(r"(?<![а-яё])перестроен[а-яё]{0,3}", re.I)),
]

MONTHS = {
    "января": "01", "февраля": "02", "марта": "03", "апреля": "04", "мая": "05",
    "июня": "06", "июля": "07", "августа": "08", "сентября": "09", "октября": "10",
    "ноября": "11", "декабря": "12",
    "январь": "01", "февраль": "02", "март": "03", "апрель": "04", "май": "05",
    "июнь": "06", "июль": "07", "август": "08", "сентябрь": "09", "октябрь": "10",
    "ноябрь": "11", "декабрь": "12",
}

# Год сразу после слова: «снесён в 2020 г.», «пожара 3 октября 2019 г.»
YEAR_AFTER_RE = re.compile(
    r"^\s*(?P<approx>по состоянию на\s+)?(?:в|во|к)?\s*"
    r"(?:(?P<day>\d{1,2})\s+(?P<month>[а-яё]+)\s+|(?P<month_only>[а-яё]+)\s+)?"
    r"(?P<year>1[5-9]\d{2}|20[0-2]\d)\s*(?:г\.|года|году|гг\.)?"
)
# Год перед словом: «В 1931 году признана аварийной и снесена»
YEAR_BEFORE_RE = re.compile(r"(?:в|во)\s+(?P<year>1[5-9]\d{2}|20[0-2]\d)\s*(?:году|г\.|года)", re.I)

HEDGE_RE = re.compile(r"предположительн|возможн|вероятн|якобы|по-видимому|будто", re.I)
# «6 из 10 домов снесено», «часть корпусов разобрана» — это не про всю карточку.
PARTIAL_RE = re.compile(r"(?<![а-яё])часть|частично|(?<![а-яё])\d+\s+из\s+\d+", re.I)
RUIN_RE = re.compile(r"руинир", re.I)
DAMAGED_RE = re.compile(r"пострада", re.I)
BURNED_RE = re.compile(r"сгорел[а-яё]{0,3}|выгорел[а-яё]{0,3}", re.I)
FOOTNOTE_RE = re.compile(r"\[\^[^\]]*\]")


def scan_text(body: str) -> str:
    """Текст карточки без автоблоков (там чужие названия снимков, а не факты о здании)."""
    return AUTO_RE.sub(" ", body)


def sentences(text: str) -> list[str]:
    parts = re.split(r"(?<=[.!?;])\s+|\n+", text)
    return [re.sub(r"\s+", " ", p).strip() for p in parts if p and p.strip()]


def _status_for(sentence: str, cause: str) -> str:
    if RUIN_RE.search(sentence):
        return "руинировано"
    if DAMAGED_RE.search(sentence):
        return "пострадало"
    if cause == "перестройка":
        return "перестроено"
    if cause == "пожар" and not BURNED_RE.search(sentence):
        return "пострадало"
    return "утрачено"


def _year_after(sentence: str, end: int) -> tuple[str | None, bool, bool]:
    """(дата, приблизительно, «прямо после слова»)."""
    tail = sentence[end:end + 45]
    m = YEAR_AFTER_RE.match(tail)
    if not m:
        return None, False, False
    approx = bool(m.group("approx"))
    month = None
    day = None
    if m.group("month"):
        mon = m.group("month").lower()
        if mon not in MONTHS:
            return None, False, False
        month, day = MONTHS[mon], int(m.group("day"))
    elif m.group("month_only"):
        mon = m.group("month_only").lower()
        if mon in MONTHS:
            month = MONTHS[mon]
        # «на его месте в 2009 г.» месяцем не является — просто год без месяца
    date = m.group("year")
    if month and day:
        date = f"{date}-{month}-{day:02d}"
    elif month and m.group("month_only"):
        return date, True, True  # «июнь 2016» — месяц без числа, точность до месяца
    return date, approx, True


def analyze_card(card: st.Card) -> list[dict]:
    """Предложения по карточке: [{status, cause, date, confidence, quote}]."""
    text = scan_text(card.body)
    out: list[dict] = []
    for sentence in sentences(text):
        best = None
        for cause, pattern in CAUSE_PATTERNS:
            m = pattern.search(sentence)
            if m and (best is None or m.start() < best[1].start()):
                best = (cause, m)
        if best is None:
            continue
        cause, m = best
        status = _status_for(sentence, cause)
        date, approx, direct = _year_after(sentence, m.end())
        hedged = bool(HEDGE_RE.search(sentence) or PARTIAL_RE.search(sentence))
        # Обрывок перечисления: «… (1996; разобрана в 2009 …)» — висячая скобка, к карточке
        # целиком фраза не относится.
        fragment = sentence.count(")") > sentence.count("(") or sentence.startswith((")", ";"))
        if date is None:
            before = YEAR_BEFORE_RE.search(sentence[:m.start()])
            if before:
                date, approx, direct = before.group("year"), False, False
        if date and approx and not date.endswith("?"):
            date += "?"
        if hedged or fragment:
            confidence = "низкая"
        elif direct and not approx:
            confidence = "высокая"
        elif card.front.get("статус") in st.STATUS_GONE | st.STATUS_DAMAGED:
            confidence = "высокая"
        else:
            confidence = "низкая"
        out.append({
            "status": status, "cause": cause, "date": date,
            "confidence": confidence,
            "quote": FOOTNOTE_RE.sub("", sentence)[:180].strip(),
        })
    # одна карточка — одно предложение: берём самое уверенное
    order = {"высокая": 0, "низкая": 1}
    out.sort(key=lambda p: (order[p["confidence"]], p["date"] is None, p["quote"]))
    return out[:1]


def proposals() -> list[tuple[st.Card, dict | None, str]]:
    """[(карточка, предложение или None, вердикт)] по всем зданиям и сооружениям."""
    cards = [c for c in st.iter_cards() if c.type in
             ("здание", "храм", "сооружение", "учреждение", "предприятие", "некрополь")]
    result = []
    for card in cards:
        found = analyze_card(card)
        if not found:
            continue
        prop = found[0]
        current = str(card.front.get("статус") or "")
        verdict = "записать"
        if current and current != prop["status"]:
            verdict = f"конфликт (сейчас «{current}»)"
        elif card.front.get("причина_утраты") and card.front["причина_утраты"] != prop["cause"]:
            verdict = f"конфликт причины (сейчас «{card.front['причина_утраты']}»)"
        elif card.front.get("утрачено_год") and prop["date"] and str(card.front["утрачено_год"]) != prop["date"]:
            verdict = f"конфликт года (сейчас «{card.front['утрачено_год']}»)"
        result.append((card, prop, verdict))
    return result


def _write_candidates(rows: list[tuple[st.Card, dict, str]]) -> Path:
    path = st.DATA / "служебное" / "Утрата — кандидаты.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = [
        "| Карточка | Статус сейчас | Предложение | Год | Уверенность | Фраза из текста |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for card, prop, verdict in rows:
        current = str(card.front.get("статус") or "—")
        quote = prop["quote"].replace("|", "/")
        lines.append(
            f"| [[{card.title}]] | {current} | {verdict}: {prop['status']}, {prop['cause']} "
            f"| {prop['date'] or '—'} | {prop['confidence']} | {quote} |")
    body = (
        "Что в текстах карточек сказано про снос, пожар, разрушение, разборку и перестройку. "
        "Ничего не записано — это очередь на проверку.\n\n"
        "Записать однозначные случаи: `tmb status --apply`; все, включая спорные — "
        "`tmb status --apply --all`. Поля: `статус`, `причина_утраты`, `утрачено_год` "
        "(см. SCHEMA.md).\n\n" + "\n".join(lines))
    text = (st.dump_front({"type": "список", "aliases": [], "tags": ["служебное"]})
            + "\n" + AUTO_NOTE + "\n\n# Утрата — кандидаты\n\n" + body.strip() + "\n")
    path.write_text(text, encoding="utf-8")
    return path


def _insert_after_status(front: dict, updates: dict) -> dict:
    """Новые поля — сразу после `статус` (или в конец, если статуса не было)."""
    out: dict = {}
    placed = False
    for key, value in front.items():
        if key in updates:
            continue
        out[key] = value
        if key == "статус" and not placed:
            out.update(updates)
            placed = True
    if not placed:
        out.update(updates)
    return out


def cmd_apply(rows: list[tuple[st.Card, dict, str]], all_cases: bool, dry_run: bool) -> int:
    applied = skipped = 0
    for card, prop, verdict in rows:
        if not verdict.startswith("записать"):
            skipped += 1
            print(f"  пропуск (конфликт): {card.title} — {verdict}")
            continue
        if prop["confidence"] != "высокая" and not all_cases:
            skipped += 1
            continue
        updates: dict = {}
        if not card.front.get("статус"):
            updates["статус"] = prop["status"]
        if prop["cause"] and not card.front.get("причина_утраты"):
            updates["причина_утраты"] = prop["cause"]
        if prop["date"] and not card.front.get("утрачено_год"):
            updates["утрачено_год"] = prop["date"]
        if not updates:
            skipped += 1
            continue
        text = ", ".join(f"{k} = {v}" for k, v in updates.items())
        if dry_run:
            print(f"  было бы: {card.title}: {text}")
            applied += 1
            continue
        card.front = _insert_after_status(card.front, updates)
        card.front["updated"] = st.today()
        card.path.write_text(st.render(st._ordered(card.front), card.body), encoding="utf-8")
        applied += 1
        print(f"  записано: {card.title}: {text}")
    print(f"tmb status --apply: записано {applied}, пропущено {skipped}"
          + (" (dry-run, ничего не изменено)" if dry_run else ""))
    return 0


def build_lost_page() -> int:
    """Страница «Утраченные здания»: по десятилетиям утраты и по виду повреждения."""
    cards = [c for c in st.iter_cards()
             if c.type in ("здание", "храм", "сооружение", "учреждение", "предприятие", "некрополь")]
    gone = [c for c in cards if str(c.front.get("статус") or "") in st.STATUS_GONE]
    damaged = [c for c in cards if str(c.front.get("статус") or "") in st.STATUS_DAMAGED]
    rebuilt = [c for c in cards if str(c.front.get("статус") or "") == "перестроено"]

    def year_of(card: st.Card) -> int | None:
        raw = str(card.front.get("утрачено_год") or "").strip("~?")
        m = re.match(r"^(\d{4})", raw)
        return int(m.group(1)) if m else None

    def line(card: st.Card) -> str:
        front = card.front
        bits = []
        if front.get("утрачено_год"):
            bits.append(str(front["утрачено_год"]))
        if front.get("причина_утраты"):
            bits.append(str(front["причина_утраты"]))
        tail = f" — {', '.join(bits)}" if bits else ""
        return f"- [[{card.title}]]{tail}"

    def decade_of(card: st.Card) -> str:
        year = year_of(card)
        return f"{(year // 10) * 10}-е" if year else "Год не указан"

    out: list[str] = []
    out.append(f"Утрачено: **{len(gone)}**, повреждено (руина, аварийное, горело): "
               f"**{len(damaged)}**, перестроено: **{len(rebuilt)}**. "
               "Собрано по полю `статус`; что ещё не размечено — "
               "[[Утрата — кандидаты]].\n")
    out.append("## Утрачено\n")
    buckets: dict[str, list[st.Card]] = collections.defaultdict(list)
    for card in gone:
        buckets[decade_of(card)].append(card)
    for key in sorted(buckets, key=lambda k: (k == "Год не указан", k)):
        group = sorted(buckets[key], key=lambda c: (year_of(c) or 9999, c.title))
        out.append(f"### {key} ({len(group)})\n")
        out += [line(c) for c in group]
        out.append("")
    if damaged:
        out.append("## Повреждено\n")
        out += [line(c) for c in sorted(damaged, key=lambda c: c.title)]
        out.append("")
    if rebuilt:
        out.append("## Перестроено\n")
        out += [line(c) for c in sorted(rebuilt, key=lambda c: c.title)]
        out.append("")
    minimum = "\n".join(out).rstrip()
    path = st.DATA / "служебное" / "Утраченные здания.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    text = (st.dump_front({"type": "список", "aliases": [], "tags": ["служебное"]})
            + "\n" + AUTO_NOTE + "\n\n# Утраченные здания\n\n" + minimum + "\n")
    path.write_text(text, encoding="utf-8")
    print(f"утраченные здания: утрачено {len(gone)}, повреждено {len(damaged)}, "
          f"перестроено {len(rebuilt)} → {path.relative_to(st.ROOT)}")
    return 0


def run(args) -> int:
    rows = proposals()
    if not args.apply:
        path = _write_candidates(rows)
        high = sum(1 for _c, p, v in rows if p["confidence"] == "высокая" and v.startswith("записать"))
        print(f"кандидатов: {len(rows)}, из них уверенных: {high} → {path.relative_to(st.ROOT)}")
        for card, prop, verdict in rows[:args.show]:
            print(f"  {prop['confidence'][:6]:6} {card.title[:44]:44} {verdict}: {prop['status']}, "
                  f"{prop['cause']}, {prop['date'] or '—'}")
        return 0
    return cmd_apply(rows, args.all, args.dry_run)


def cli(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="tmb status")
    parser.add_argument("--apply", action="store_true",
                        help="записать статус/причину/год в карточки (по умолчанию — только отчёт)")
    parser.add_argument("--all", action="store_true", help="с --apply: писать и неуверенные случаи")
    parser.add_argument("--dry-run", action="store_true", help="с --apply: показать, не записывая")
    parser.add_argument("--show", type=int, default=25)
    return run(parser.parse_args(argv))


if __name__ == "__main__":
    sys.exit(cli(sys.argv[1:]))

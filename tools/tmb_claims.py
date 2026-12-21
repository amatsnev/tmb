#!/usr/bin/env python3
"""Источники, OCR и утверждения: `tmb src | ocr | chunks | claim`.

Пайплайн наполнения из книги:
  src add  →  карточка источника в данные/источники/
  ocr      →  PDF/DjVu в raw/<слаг>/text/p-NNN.txt (+ pages.json)
  chunks   →  нарезка по страницам: raw/<слаг>/chunks/*.md — это подаётся LLM
  claim add→  кандидаты-утверждения из извлечения/<слаг>.jsonl
  claim …  →  список, конфликты, применение к карточкам
"""
from __future__ import annotations

import argparse
import collections
import datetime
import hashlib
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import tmb_store as st  # noqa: E402

TRANSLIT = {
    "а": "a", "б": "b", "в": "v", "г": "g", "д": "d", "е": "e", "ё": "e", "ж": "zh",
    "з": "z", "и": "i", "й": "j", "к": "k", "л": "l", "м": "m", "н": "n", "о": "o",
    "п": "p", "р": "r", "с": "s", "т": "t", "у": "u", "ф": "f", "х": "h", "ц": "c",
    "ч": "ch", "ш": "sh", "щ": "sch", "ъ": "", "ы": "y", "ь": "", "э": "e", "ю": "yu",
    "я": "ya",
}


def slugify(text: str) -> str:
    out = []
    for ch in text.lower():
        if ch in TRANSLIT:
            out.append(TRANSLIT[ch])
        elif ch.isascii() and (ch.isalnum() or ch == "-"):
            out.append(ch)
        elif ch in " .,;:/\\|":
            out.append("-")
    slug = re.sub(r"-+", "-", "".join(out)).strip("-")
    return slug or "istochnik"


# --- реестр источников --------------------------------------------------

def source_cards() -> list[st.Card]:
    return st.iter_cards(["источники"])


def find_source(slug: str) -> st.Card | None:
    for card in source_cards():
        if str(card.front.get("слаг", "")) == slug or slugify(card.title) == slug:
            return card
    return None


def cmd_src(rest: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="tmb src")
    sub = parser.add_subparsers(dest="action", required=True)

    p = sub.add_parser("list")
    p.add_argument("-v", "--verbose", action="store_true")

    p = sub.add_parser("add")
    p.add_argument("name", help="название источника")
    p.add_argument("--автор", dest="author")
    p.add_argument("--год", dest="year")
    p.add_argument("--вид", dest="kind", default="книга",
                   choices=["книга", "статья", "справочник", "газета", "архив", "реестр",
                            "база данных", "энциклопедия", "медиаархив"])
    p.add_argument("--файл", dest="file")
    p.add_argument("--ссылка", dest="url")
    p.add_argument("--библиография", dest="bib")
    p.add_argument("--правовой-статус", dest="status")
    p.add_argument("--слаг", dest="slug")

    args = parser.parse_args(rest)

    if args.action == "list":
        cards = source_cards()
        if not cards:
            print("реестр источников пуст: `tmb src add …`")
            return 0
        print(f"{'слаг':30} {'вид':14} {'стр':>5}  название")
        for card in sorted(cards, key=lambda c: str(c.front.get("слаг", ""))):
            slug = str(card.front.get("слаг", "")) or slugify(card.title)
            kind = str(card.front.get("вид", ""))
            pages = str(card.front.get("обработано_страниц", ""))
            print(f"{slug:30} {kind:14} {pages:>5}  {card.title}")
            if args.verbose:
                for key in ("библиография", "файл", "ссылка", "статус_обработки", "правовой_статус"):
                    if card.front.get(key):
                        print(f"{'':30}   {key}: {card.front[key]}")
        return 0

    slug = args.slug or slugify(args.name)
    existing = find_source(slug)
    front: dict = {"type": "источник", "слаг": slug, "вид": args.kind, "tags": ["источник"]}
    if args.author:
        front["автор"] = args.author
    if args.year:
        front["год"] = str(args.year)
    if args.file:
        front["файл"] = args.file
    if args.url:
        front["ссылка"] = args.url
    if args.bib:
        front["библиография"] = args.bib
    if args.status:
        front["правовой_статус"] = args.status
    front.setdefault("статус_обработки", "не обработан")
    if existing:
        path, status = st.write_card("источники", existing.title, front, "", merge=True,
                                     protect_body=True)
        print(f"{status}: {path.relative_to(st.ROOT)}")
        return 0
    used = st.ids_used()
    front["id"] = st.next_id("I", used)
    body = f"Источник для наполнения вики. Слаг для файлов: `{slug}`."
    path, status = st.write_card("источники", args.name, front, body)
    print(f"{status}: {path.relative_to(st.ROOT)} (слаг {slug})")
    return 0


# --- OCR ----------------------------------------------------------------

def _tesseract(png: bytes, lang: str = "rus") -> str:
    with tempfile.TemporaryDirectory() as tmp:
        img = Path(tmp) / "page.png"
        img.write_bytes(png)
        res = subprocess.run(["tesseract", str(img), "stdout", "-l", lang],
                             capture_output=True, text=True, check=False)
        return res.stdout


def cmd_ocr(rest: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="tmb ocr")
    parser.add_argument("slug")
    parser.add_argument("--dpi", type=int, default=200)
    parser.add_argument("--force", action="store_true", help="перечитать все страницы")
    parser.add_argument("--min-text", type=int, default=60,
                        help="если текста на странице меньше — включить OCR")
    args = parser.parse_args(rest)

    card = find_source(args.slug)
    if card is None:
        print(f"источник «{args.slug}» не найден в данные/источники/")
        return 1
    workdir = st.RAW / args.slug
    src_file = Path(card.front.get("файл", "")) if card.front.get("файл") else None
    if src_file and not src_file.is_absolute():
        src_file = st.ROOT / src_file
    if not src_file or not src_file.exists():
        found = sorted(workdir.glob("source.*")) if workdir.exists() else []
        if not found:
            print(f"файл источника не найден: укажите `--файл` при `tmb src add` "
                  f"или положите raw/{args.slug}/source.pdf")
            return 1
        src_file = found[0]
    if src_file.suffix.lower() in (".txt", ".md"):
        return _text_pages(args, card, src_file, workdir)
    if src_file.suffix.lower() != ".pdf":
        print(f"поддержаны PDF и TXT, а тут {src_file.suffix}")
        return 1
    try:
        import fitz  # PyMuPDF
    except ImportError:
        print("нужен PyMuPDF: pip install pymupdf")
        return 1

    text_dir = workdir / "text"
    text_dir.mkdir(parents=True, exist_ok=True)
    doc = fitz.open(src_file)
    pages_meta = []
    ocr_pages = 0
    for number, page in enumerate(doc, start=1):
        out = text_dir / f"p-{number:03d}.txt"
        if out.exists() and not args.force:
            text = out.read_text(encoding="utf-8")
            ocr = False
        else:
            text = page.get_text("text") or ""
            ocr = False
            if len(text.strip()) < args.min_text:
                pix = page.get_pixmap(dpi=args.dpi)
                text = _tesseract(pix.tobytes("png"))
                ocr = True
                ocr_pages += 1
            out.write_text(text, encoding="utf-8")
        pages_meta.append({"стр": number, "знаков": len(text.strip()), "ocr": ocr})
    info = {
        "файл": str(src_file.relative_to(st.ROOT)),
        "страниц": len(pages_meta),
        "страниц_ocr": ocr_pages,
        "знаков": sum(p["знаков"] for p in pages_meta),
        "страницы": pages_meta,
        "обработано": st.today(),
    }
    (workdir / "pages.json").write_text(json.dumps(info, ensure_ascii=False, indent=1),
                                        encoding="utf-8")
    st.write_card("источники", card.title, {
        "статус_обработки": "текст готов",
        "обработано_страниц": info["страниц"],
        "знаков": info["знаков"],
    }, "", merge=True, protect_body=True)
    print(f"{args.slug}: страниц {info['страниц']}, из них OCR {ocr_pages}, "
          f"знаков {info['знаков']} → {text_dir.relative_to(st.ROOT)}")
    return 0




def _text_pages(args, card: st.Card, src_file: Path, workdir: Path, page_size: int = 3500) -> int:
    """Разбить готовый текст (archive.org djvu.txt и т. п.) на условные «страницы».

    Пагинации исходника в djvu.txt нет, поэтому страницы нарезаны по объёму —
    в pages.json это помечено (`пагинация: по объёму`), цитировать лучше по названию
    главы/фрагмента, а не по номеру страницы.
    """
    text = src_file.read_text(encoding="utf-8", errors="replace").replace("\r\n", "\n")
    lines = text.split("\n")
    pages: list[list[str]] = []
    current: list[str] = []
    size = 0
    for line in lines:
        current.append(line)
        size += len(line) + 1
        if size >= page_size:
            pages.append(current)
            current, size = [], 0
    if current:
        pages.append(current)
    text_dir = workdir / "text"
    text_dir.mkdir(parents=True, exist_ok=True)
    for old in text_dir.glob("p-*.txt"):
        old.unlink()
    meta = []
    for number, chunk in enumerate(pages, start=1):
        body = "\n".join(chunk).strip()
        (text_dir / f"p-{number:03d}.txt").write_text(body, encoding="utf-8")
        meta.append({"стр": number, "знаков": len(body), "ocr": False})
    info = {
        "файл": str(src_file.relative_to(st.ROOT)),
        "страниц": len(meta),
        "страниц_ocr": 0,
        "знаков": sum(m["знаков"] for m in meta),
        "пагинация": "по объёму (в исходном тексте номеров страниц нет)",
        "страницы": meta,
        "обработано": st.today(),
    }
    (workdir / "pages.json").write_text(json.dumps(info, ensure_ascii=False, indent=1),
                                        encoding="utf-8")
    st.write_card("источники", card.title, {
        "статус_обработки": "текст готов",
        "обработано_страниц": info["страниц"],
        "знаков": info["знаков"],
    }, "", merge=True, protect_body=True)
    print(f"{args.slug}: условных страниц {info['страниц']}, знаков {info['знаков']} "
          f"→ {text_dir.relative_to(st.ROOT)}")
    return 0

def cmd_chunks(rest: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="tmb chunks")
    parser.add_argument("slug")
    parser.add_argument("--pages", required=True, help="например 40-80 или 12,15-20")
    parser.add_argument("--size", type=int, default=3500, help="знаков на фрагмент")
    args = parser.parse_args(rest)

    card = find_source(args.slug)
    title = card.title if card else args.slug
    pages = _parse_pages(args.pages)
    text_dir = st.RAW / args.slug / "text"
    if not text_dir.exists():
        print(f"нет текста: сначала `tmb ocr {args.slug}`")
        return 1
    out_dir = st.RAW / args.slug / "chunks"
    out_dir.mkdir(parents=True, exist_ok=True)
    for old in out_dir.glob("*.md"):
        old.unlink()
    chunk, size, first, last, num = [], 0, None, None, 0
    produced = 0

    def flush():
        nonlocal chunk, size, first, last, produced
        if not chunk:
            return
        produced += 1
        header = (f"# {title} — фрагмент {produced}, страницы {first}–{last}\n\n"
                  f"Извлеки утверждения о Тамбове в JSONL (поля: subject, predicate, value, "
                  f"год, стр, цитата). Цитата — дословно, страница — из пометки [с. N].\n\n")
        path = out_dir / f"{produced:03d}-s{first:03d}-{last:03d}.md"
        path.write_text(header + "\n".join(chunk), encoding="utf-8")
        chunk, size, first, last = [], 0, None, None

    for number in pages:
        page_file = text_dir / f"p-{number:03d}.txt"
        if not page_file.exists():
            continue
        text = page_file.read_text(encoding="utf-8").strip()
        if not text:
            continue
        block = f"\n[с. {number}]\n{text}\n"
        if size + len(block) > args.size and chunk:
            flush()
        chunk.append(block)
        size += len(block)
        first = number if first is None else first
        last = number
    flush()
    print(f"фрагментов: {produced} → {out_dir.relative_to(st.ROOT)}")
    st.write_card("источники", title, {"статус_обработки": "нарезан на фрагменты"},
                  "", merge=True, protect_body=True)
    return 0


def _parse_pages(spec: str) -> list[int]:
    pages: list[int] = []
    for part in spec.split(","):
        part = part.strip()
        if not part:
            continue
        if "-" in part:
            a, b = part.split("-", 1)
            pages.extend(range(int(a), int(b) + 1))
        else:
            pages.append(int(part))
    return pages


# --- утверждения --------------------------------------------------------

CLAIM_KEYS = ("subject", "predicate", "value", "стр", "цитата")
CLAIM_STATUSES = ("кандидат", "принято", "спорно", "отклонено")


def claim_id(rec: dict) -> str:
    key = "|".join(str(rec.get(k, "")) for k in ("subject", "predicate", "value"))
    return "c" + hashlib.md5(key.encode("utf-8")).hexdigest()[:10]


def read_claims(slug: str) -> list[dict]:
    path = st.EXTRACTS / f"{slug}.jsonl"
    if not path.exists():
        return []
    out = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line:
            out.append(json.loads(line))
    return out


def write_claims(slug: str, records: list[dict]) -> None:
    path = st.EXTRACTS / f"{slug}.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as fh:
        for rec in records:
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")


def _normalize_claim(rec: dict) -> tuple[dict | None, str]:
    missing = [k for k in CLAIM_KEYS if not str(rec.get(k, "")).strip()]
    if missing:
        return None, f"нет полей: {', '.join(missing)}"
    status = str(rec.get("статус", "кандидат"))
    if status not in CLAIM_STATUSES:
        return None, f"статус «{status}» не из {CLAIM_STATUSES}"
    rec = {k: rec[k] for k in CLAIM_KEYS if k in rec} | {
        "статус": status,
        "слаг": rec.get("слаг", ""),
        "добавлено": rec.get("добавлено", st.today()),
    }
    rec["id"] = claim_id(rec)
    return rec, ""


def cmd_claim(rest: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="tmb claim")
    sub = parser.add_subparsers(dest="action", required=True)

    p = sub.add_parser("add", help="принять JSONL-файл утверждений")
    p.add_argument("--слаг", dest="slug", required=True)
    p.add_argument("--файл", dest="file", required=True)

    p = sub.add_parser("list", help="что уже есть")
    p.add_argument("--слаг", dest="slug")
    p.add_argument("--статус", dest="status")

    p = sub.add_parser("conflicts", help="спорные утверждения")

    p = sub.add_parser("set-status", help="сменить статус утверждения")
    p.add_argument("id")
    p.add_argument("--слаг", dest="slug", required=True)
    p.add_argument("статус", choices=CLAIM_STATUSES)

    args = parser.parse_args(rest)

    if args.action == "add":
        src = Path(args.file)
        if not src.exists():
            print(f"нет файла {src}")
            return 1
        records = read_claims(args.slug)
        for rec in records:
            rec.setdefault("статус", "кандидат")
            if not rec.get("id"):
                rec["id"] = claim_id(rec)
        known = {r.get("id") for r in records}
        added = skipped = bad = 0
        for lineno, line in enumerate(src.read_text(encoding="utf-8").splitlines(), start=1):
            line = line.strip()
            if not line:
                continue
            try:
                raw = json.loads(line)
            except json.JSONDecodeError as exc:
                print(f"  строка {lineno}: не JSON ({exc})")
                bad += 1
                continue
            rec, err = _normalize_claim(raw)
            if err:
                print(f"  строка {lineno}: {err}")
                bad += 1
                continue
            rec["слаг"] = args.slug
            if rec["id"] in known:
                skipped += 1
                continue
            records.append(rec)
            known.add(rec["id"])
            added += 1
        write_claims(args.slug, records)
        print(f"{args.slug}: добавлено {added}, уже было {skipped}, отбраковано {bad}")
        return 0 if bad == 0 else 1

    if args.action == "list":
        slugs = [args.slug] if args.slug else sorted(
            p.stem for p in st.EXTRACTS.glob("*.jsonl"))
        total = 0
        for slug in slugs:
            records = read_claims(slug)
            counted = collections.Counter(r.get("статус", "кандидат") for r in records)
            if args.status:
                records = [r for r in records if r.get("статус") == args.status]
                counted = collections.Counter({args.status: len(records)})
            if not records:
                continue
            total += len(records)
            stats = ", ".join(f"{k} {v}" for k, v in sorted(counted.items()))
            print(f"{slug}: {len(records)} ({stats})")
            for rec in records[:10] if not args.status else records:
                print(f"    [{rec.get('статус')}] {rec.get('subject')} · {rec.get('predicate')}"
                      f" = {rec.get('value')} (с. {rec.get('стр')})")
        print(f"всего утверждений: {total}")
        return 0

    if args.action == "conflicts":
        found = 0
        for path in sorted(st.EXTRACTS.glob("*.jsonl")):
            for rec in read_claims(path.stem):
                if rec.get("статус") == "спорно":
                    found += 1
                    print(f"{path.stem} [{rec.get('id')}] {rec.get('subject')} · "
                          f"{rec.get('predicate')} = {rec.get('value')} (с. {rec.get('стр')})")
                    print(f"    «{rec.get('цитата')}»")
        print(f"спорных: {found}")
        return 0 if found == 0 else 1

    if args.action == "set-status":
        records = read_claims(args.slug)
        hit = 0
        for rec in records:
            if rec.get("id") == args.id:
                rec["статус"] = args.статус
                hit += 1
        if hit:
            write_claims(args.slug, records)
        print(f"обновлено: {hit}")
        return 0 if hit else 1
    return 1


def cli(cmd: str, rest: list[str]) -> int:
    handlers = {"src": cmd_src, "ocr": cmd_ocr, "chunks": cmd_chunks, "claim": cmd_claim}
    return handlers[cmd](rest)


if __name__ == "__main__":
    sys.exit(cli(sys.argv[1], sys.argv[2:]))

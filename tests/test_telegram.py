#!/usr/bin/env python3
"""Тесты импортёра Telegram-канала (`tmb_telegram`): даты, направление, разбор поста.

Быстрые — чистые функции разбора подписи и HTML. Интеграционный копирует дерево
во временный каталог, кладёт туда кэш постов и зовёт `tmb telegram --adopt`.

Run: python3 -m unittest discover -s tests
"""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "tools"))

import tmb_telegram as tg  # noqa: E402

SAMPLE_PAGE = """
<div class="tgme_widget_message_wrap js-widget_message_wrap">
<div class="tgme_widget_message text_not_supported_wrap js-widget_message" data-post="old_tambov/257">
  <a class="tgme_widget_message_photo_wrap 5445151107 1267798" href="https://t.me/old_tambov/257" style="width:800px;background-image:url('https://cdn4.telesco.pe/file/AAA.jpg')">
    <div class="tgme_widget_message_photo" style="padding-top:60.75%"></div>
  </a>
  <div class="tgme_widget_message_text js-message_text" dir="auto">Перекресток улиц Октябрьской и Красной, вид в сторону Базарной ул. <br/><br/><pre>Автор: М.С. Моргис</pre><br/><br/>Фото 1979 г. <br/><br/><a href="https://t.me/old_tambov"><b>Старый Тамбов</b></a><tg-emoji emoji-id="1"><i class="emoji"><b>🐝</b></i></tg-emoji></div>
  <div class="tgme_widget_message_footer"><time datetime="2026-01-22T11:30:55+00:00" class="time">11:30</time></div>
</div>
</div>
<div class="tgme_widget_message_wrap js-widget_message_wrap">
<div class="tgme_widget_message text_not_supported_wrap js-widget_message" data-post="old_tambov/260">
  <a class="tgme_widget_message_photo_wrap blured 99" href="https://t.me/old_tambov/260" style="width:800px;background-image:url('https://cdn4.telesco.pe/file/BBB.jpg')"></a>
  <div class="tgme_widget_message_text js-message_text" dir="auto">Интернациональная ул., 88, 92, 116. Вид на восток. <br/><br/>Фото 1969 г.</div>
  <div class="tgme_widget_message_footer"><time datetime="2026-01-23T09:00:00+00:00" class="time">09:00</time></div>
</div>
</div>
"""


def copy_workspace(destination: Path) -> Path:
    for name in ("tools", "данные", "извлечения"):
        shutil.copytree(REPO / name, destination / name,
                        ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    return destination


def run_cli(workspace: Path, *args: str, timeout: int = 300) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(workspace / "tools" / "tmb.py"), *args],
        cwd=workspace, capture_output=True, text=True, timeout=timeout,
    )


class DateTest(unittest.TestCase):
    def test_dates_from_captions(self):
        cases = {
            "1979 г.": ("1979", ""),
            "2004": ("2004", ""),
            "~1992 г.": ("~1992", ""),
            "16.08.1949": ("1949-08-16", ""),
            "16.08.1949 г.": ("1949-08-16", ""),
            "1 мая 1953 г.": ("1953-05-01", ""),
            "9-10 июня 1924 г.": ("1924-06", "9-10 июня 1924 г."),
            "1 мая 1970-1972 гг.": ("1970-1972", "1 мая 1970-1972 гг."),
            "апреля 1950 г.": ("1950-04", ""),
            "апреля-мая 1935 г.": ("1935", "апреля-мая 1935 г."),
            "сентябрь-октябрь 1995 г.": ("1995", "сентябрь-октябрь 1995 г."),
            "весны 1995": ("1995", "весны 1995"),
            "1918-1929 гг.": ("1918-1929", ""),
            "1931-32 гг.": ("1931-1932", ""),
            "1995-1997 гг.": ("1995-1997", ""),
            "1900-х гг.": ("~1900", "1900-х гг."),
            "1900-1910-х гг.": ("~1900", "1900-1910-х гг."),
            "нач. 1930-х гг.": ("~1930", "нач. 1930-х гг."),
            "начала 1980-х гг.": ("~1980", "начала 1980-х гг."),
            "конца 1950-х гг.": ("~1950", "конца 1950-х гг."),
            "второй половины 1940-х гг.": ("~1940", "второй половины 1940-х гг."),
            "середины 2000-х гг.": ("~2000", "середины 2000-х гг."),
            "7 ноября 1970-х гг.": ("~1970", "7 ноября 1970-х гг."),
            "ранее 1915 г.": ("~1915", "ранее 1915 г."),
            "2012, 2008 гг.": ("2008-2012", "2012, 2008 гг."),
            "4 ОКТЯБРЯ 1963": ("1963-10-04", ""),
            "21 июля 2005 г. (19 лет назад)": ("2005-07-21", ""),
            "": ("", ""),
        }
        for raw, expected in cases.items():
            with self.subTest(raw=raw):
                self.assertEqual(tg.parse_date(raw), expected)


class CaptionTest(unittest.TestCase):
    def test_direction(self):
        cases = {
            "Вид на юго-запад.": "sw",
            "Интернациональная ул. Вид на восток.": "e",
            "Вид на городской парк культуры и отдыха.": "",
            "Вид на р. Студенец с Советской ул.": "",
            "Вид с гостиницы \"Толна\" (ныне \"Державинская\") на восток.": "e",
            "Перекресток улиц, вид в сторону Базарной ул.": "",
        }
        for text, expected in cases.items():
            with self.subTest(text=text):
                self.assertEqual(tg.parse_direction(text), expected)

    def test_caption_fields(self):
        text = ("Перекресток улиц Октябрьской и Красной, вид в сторону Базарной ул.\n"
                "Автор: М.С. Моргис\nФото 1979 г.")
        got = tg.parse_caption(text)
        self.assertEqual(got["author"], "М.С. Моргис")
        self.assertEqual(got["date"], "1979")
        self.assertEqual(got["title"], "Перекресток улиц Октябрьской и Красной, вид в сторону Базарной ул.")
        self.assertEqual(got["direction"], "")

    def test_album_year_and_title_on_photo(self):
        got = tg.parse_caption("Гостиница «Турист»\nАвтор: Э.Л. Эттингер\n"
                               "Фотоальбом «Тамбов», Г.И. Сельцер, 1987 г.")
        self.assertEqual(got["date"], "1987")
        self.assertIn("Фотоальбом", got["date_text"])
        got = tg.parse_caption("Основание города\nТамбов был основан в 1636 году.\n"
                               "На фото: Гостиница «Европейская» (дом Шоршорова)")
        self.assertEqual(got["title"], "Гостиница «Европейская» (дом Шоршорова)")
        self.assertEqual(got["date"], "")

    def test_shorten_keeps_abbreviations(self):
        self.assertEqual(tg._shorten("Первомайская пл."), "Первомайская пл.")
        self.assertEqual(tg._shorten("Первомайская демонстрация на пл. Ленина. Вид на север."),
                         "Первомайская демонстрация на пл. Ленина")
        self.assertEqual(tg._shorten("Советская ул., 21 (по центру). Вид на юго-восток."),
                         "Советская ул., 21 (по центру)")


class ParsePageTest(unittest.TestCase):
    def test_page_parse(self):
        posts = tg.parse_page(SAMPLE_PAGE, "old_tambov")
        self.assertEqual([p["id"] for p in posts], [257, 260])
        first, second = posts
        self.assertEqual(first["url"], "https://t.me/old_tambov/257")
        self.assertEqual(first["date"], "1979")
        self.assertEqual(first["author"], "М.С. Моргис")
        self.assertEqual(first["datetime"], "2026-01-22T11:30:55+00:00")
        self.assertEqual(len(first["photos"]), 1)
        self.assertEqual(first["photos"][0]["url"], "https://cdn4.telesco.pe/file/AAA.jpg")
        self.assertFalse(first["photos"][0]["blurred"])
        self.assertNotIn("Старый Тамбов", first["text"])
        self.assertTrue(second["photos"][0]["blurred"])
        self.assertEqual(second["direction"], "e")
        self.assertEqual(second["date"], "1969")

    def test_clean_text_strips_signature_and_service(self):
        raw = ("Улица. <br/><pre>Автор: Иван</pre><br/><br/>Фото 1970 г."
               "<br/><a href='#'><b>Старый Тамбов </b></a><b>🐝</b>")
        self.assertEqual(tg.clean_text(raw), "Улица.\nАвтор: Иван\nФото 1970 г.")


class AdoptTest(unittest.TestCase):
    """`tmb telegram --adopt` на временной копии дерева + validate/links."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.workspace = copy_workspace(Path(self._tmp.name))
        cache = self.workspace / "raw" / "импорт" / "telegram" / "old_tambov"
        cache.mkdir(parents=True, exist_ok=True)
        payload = {
            "257": {
                "id": 257,
                "url": "https://t.me/old_tambov/257",
                "datetime": "2026-01-22T11:30:55+00:00",
                "text": ("Перекресток улиц Октябрьской и Красной, вид в сторону Базарной ул.\n"
                         "Автор: М.С. Моргис\nФото 1979 г."),
                "title": "Перекресток улиц Октябрьской и Красной, вид в сторону Базарной ул",
                "author": "М.С. Моргис",
                "date": "1979",
                "date_text": "",
                "direction": "",
                "photos": [{"url": "https://cdn4.telesco.pe/file/AAA.jpg", "blurred": False}],
                "video": False,
            },
            "260": {
                "id": 260,
                "url": "https://t.me/old_tambov/260",
                "datetime": "",
                "text": "Интернациональная ул., 88, 92, 116. Вид на восток.\nФото 1969 г.",
                "title": "Интернациональная ул., 88, 92, 116",
                "author": "",
                "date": "1969",
                "date_text": "",
                "direction": "e",
                "photos": [{"url": "https://cdn4.telesco.pe/file/BBB.jpg", "blurred": True}],
                "video": False,
            },
        }
        (cache / "posts.json").write_text(json.dumps(payload, ensure_ascii=False),
                                          encoding="utf-8")

    def _card(self, name: str) -> Path:
        return self.workspace / "данные" / "фотографии" / (name + ".md")

    def test_adopt_creates_link_card(self):
        result = run_cli(self.workspace, "telegram", "--adopt", "257")
        self.assertEqual(result.returncode, 0, result.stderr)
        card = self._card("Перекресток улиц Октябрьской и Красной, вид в сторону Базарной ул (1979)")
        self.assertTrue(card.exists(), result.stdout)
        text = card.read_text(encoding="utf-8")
        self.assertIn("type: фотография", text)
        self.assertIn('дата: "1979"', text)
        self.assertIn("лицензия: ссылка", text)
        self.assertIn("telegram: 257", text)
        self.assertIn('ссылка: "https://t.me/old_tambov/257"', text)
        self.assertIn("[[Старый Тамбов (Telegram)]]", text)
        self.assertNotIn("файл:", text)
        source = self.workspace / "данные" / "источники" / "Старый Тамбов (Telegram).md"
        self.assertTrue(source.exists(), "карточка источника должна завестись сама")
        again = run_cli(self.workspace, "telegram", "--adopt", "257")
        self.assertIn("уже есть", again.stdout)
        for cmd in ("validate", "links"):
            check = run_cli(self.workspace, cmd)
            self.assertEqual(check.returncode, 0, check.stdout + check.stderr)

    def test_candidates_page(self):
        result = run_cli(self.workspace, "telegram")
        self.assertEqual(result.returncode, 0, result.stderr)
        page = self.workspace / "данные" / "служебное" / "Фото — Telegram.md"
        self.assertTrue(page.exists())
        body = page.read_text(encoding="utf-8")
        self.assertIn("[257](https://t.me/old_tambov/257)", body)
        self.assertIn("Постов с фото: **2**", body)
        self.assertIn("с автором 1", body)

    def test_list_shows_posts(self):
        result = run_cli(self.workspace, "telegram", "--list")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("257", result.stdout)
        self.assertIn("М.С. Моргис", result.stdout)


if __name__ == "__main__":
    unittest.main()

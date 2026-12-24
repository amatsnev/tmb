#!/usr/bin/env python3
"""Тесты импортёра фото из статей Википедии (`tmb import wikipedia-photos`).

Правило лицензий — главное здесь: берём только `page_image_free`, а
несвободный `page_image` (добросовестное использование) пропускаем.

Run: python3 -m unittest discover -s tests
"""
from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "tools"))

import tmb_import as im  # noqa: E402
import tmb_photo as ph  # noqa: E402


class FreeImageTest(unittest.TestCase):
    def test_takes_free_page_image(self):
        props = {"page_image_free": "Derzhavin_by_Borovikovsky_(1811).jpg"}
        self.assertEqual(im.wiki_free_image(props), "Derzhavin by Borovikovsky (1811).jpg")

    def test_skips_nonfree_page_image(self):
        props = {"page_image": "Zinger_ME.jpg"}
        self.assertEqual(im.wiki_free_image(props), "")

    def test_empty_props(self):
        self.assertEqual(im.wiki_free_image({}), "")
        self.assertEqual(im.wiki_free_image({"page_image_free": "  "}), "")

    def test_page_image_goes_to_license_check(self):
        props = {"page_image": "Памятник_С._Н._Сергееву-Ценскому.jpg"}
        self.assertEqual(im.wiki_page_image(props), "Памятник С. Н. Сергееву-Ценскому.jpg")
        self.assertEqual(im.wiki_free_image(props), "")

    def test_local_file_licenses(self):
        """`page_image` — ещё не приговор: свободный локальный файл ru.wikipedia берём."""
        for license_name in ("CC BY-SA 3.0", "Общественное достояние", "Public domain"):
            with self.subTest(license=license_name):
                self.assertIsNotNone(ph.FREE_LICENSE_RE.match(license_name))
        for license_name in ("Добросовестное использование", "Fair use"):
            with self.subTest(license=license_name):
                self.assertIsNone(ph.FREE_LICENSE_RE.match(license_name))


class NothingToDoTest(unittest.TestCase):
    """Когда `фото_файл` уже у всех карточек с `wikipedia`, импортёр молчит и в сеть не идёт."""

    def test_no_cards_to_fill(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            shutil.copytree(REPO / "tools", root / "tools",
                            ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
            card = root / "данные" / "персоны" / "Тестовая персона.md"
            card.parent.mkdir(parents=True, exist_ok=True)
            card.write_text(
                "---\ntype: персона\nid: P-0001\ncreated: \"2026-01-01\"\n"
                "updated: \"2026-01-01\"\nwikipedia: Тестовая статья\n"
                "фото_файл: Test.jpg\nлицензия: public domain\ntags: [персона]\n---\n\n"
                "Текст карточки.[^1]\n\n## Источники\n\n[^1]: [[Русская Википедия]].\n",
                encoding="utf-8")
            result = subprocess.run(
                [sys.executable, str(root / "tools" / "tmb.py"), "import", "wikipedia-photos"],
                cwd=root, capture_output=True, text=True, timeout=120)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("нечего делать", result.stdout)


if __name__ == "__main__":
    unittest.main()

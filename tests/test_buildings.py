#!/usr/bin/env python3
"""Тесты статистики по зданиям (`tmb_buildings`).

Run: python3 -m unittest discover -s tests
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "tools"))

import tmb_buildings as tb  # noqa: E402
import tmb_store as st  # noqa: E402
from tmb_store import Card  # noqa: E402


def building(title: str, front: dict | None = None, body: str = "") -> Card:
    return Card(path=REPO / "данные" / "здания" / f"{title}.md",
                front={"type": "здание", **(front or {})},
                body=body or "## Сведения\n")


def photo(title: str, target: str, front: dict | None = None) -> Card:
    return Card(path=REPO / "данные" / "фотографии" / f"{title}.md",
                front={"type": "фотография", "изображает": [f"[[{target}]]"], **(front or {})},
                body="Снимок.[^1]\n")


class PhotoTargetsTest(unittest.TestCase):
    def test_links_photo_to_building(self):
        cards = [building("Дом А"), building("Дом Б"),
                 photo("Снимок 1", "Дом А", {"файл": "файлы/F-0001.jpg"})]
        got = tb.photo_targets(cards, st.build_index(cards))
        self.assertEqual(list(got), ["Дом А"])
        self.assertEqual([p.title for p in got["Дом А"]], ["Снимок 1"])

    def test_skips_unknown_target_and_non_photo(self):
        cards = [building("Дом А"), building("Дом Б"),
                 photo("Снимок 1", "Нет такого"),
                 Card(path=REPO / "данные" / "здания" / "Дом В.md",
                      front={"type": "здание", "изображает": ["[[Дом А]]"]}, body="x")]
        self.assertEqual(tb.photo_targets(cards, st.build_index(cards)), {})


class FootnoteSourcesTest(unittest.TestCase):
    def test_collects_wikilinks_from_definitions_only(self):
        body = ("Текст со ссылкой [[Другая карточка]].[^1]\n\n"
                "## Источники\n\n"
                "[^1]: [[Культурное наследие России — Тамбов]], запись «Дом».\n")
        self.assertEqual(tb._sources_from_footnotes(body),
                         {"Культурное наследие России — Тамбов"})


class RenderTest(unittest.TestCase):
    def test_pct_rounds(self):
        self.assertEqual(tb._pct(1, 3), "33%")
        self.assertEqual(tb._pct(311, 483), "64%")
        self.assertEqual(tb._pct(0, 0), "0%")

    def test_table_format(self):
        self.assertEqual(tb._table(["А", "Б"], [["1", 2]]),
                         ["| А | Б |", "| --- | --- |", "| 1 | 2 |", ""])


if __name__ == "__main__":
    unittest.main()

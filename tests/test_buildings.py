#!/usr/bin/env python3
"""Тесты статистики по зданиям (`tmb_buildings`).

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


class MapEntriesTest(unittest.TestCase):
    def test_kinds_coords_and_photo_flag(self):
        cards = [
            building("Дом А", {
                "координаты": [52.7, 41.4],
                "фото": "https://commons.wikimedia.org/wiki/Special:FilePath/A.jpg",
            }),
            building("Дом Б", {"координаты": [52.71, 41.41]}),
            building("Без координат", {}),
            Card(path=REPO / "данные" / "персоны" / "Персона.md",
                 front={"type": "персона", "координаты": [52.7, 41.4]}, body="x"),
        ]
        entries, stats = tb.map_entries(cards)
        self.assertEqual([e["title"] for e in entries], ["Дом А", "Дом Б"])
        self.assertEqual(stats["cards"], 3)
        self.assertEqual(stats["total"], 2)
        self.assertEqual(stats["no_coords"], 1)
        self.assertEqual(stats["photo"], 1)
        self.assertEqual(stats["no_photo"], 1)
        self.assertEqual(stats["kind:здание"], 2)

    def test_own_photo_card_gives_thumb_and_shots(self):
        cards = [
            building("Дом А", {"координаты": [52.7, 41.4], "статус": "утрачено"}),
            photo("Снимок 1", "Дом А", {"файл": "файлы/F-0001.jpg"}),
        ]
        entries, stats = tb.map_entries(cards)
        entry = entries[0]
        self.assertTrue(entry["photo"])
        self.assertEqual(entry["shots"], 1)
        self.assertEqual(entry["thumb"], "фотографии/файлы/F-0001.jpg")
        self.assertEqual(entry["status"], "утрачено")
        self.assertEqual(stats["photo"], 1)

    def test_commons_thumb_asks_smaller_copy(self):
        cards = [building("Дом А", {
            "координаты": [52.7, 41.4],
            "фото": "https://commons.wikimedia.org/wiki/Special:FilePath/A.jpg",
        })]
        entries, _ = tb.map_entries(cards)
        self.assertEqual(
            entries[0]["thumb"],
            "https://commons.wikimedia.org/wiki/Special:FilePath/A.jpg?width=320",
        )

    def test_page_marks_frontmatter_and_counts(self):
        body = tb._render_map_page({
            "total": 2, "photo": 1, "no_photo": 1, "no_coords": 3, "kind:здание": 2,
        })
        self.assertIn("без фото", body)
        self.assertIn("**2**", body)
        self.assertIn("Без координат — **3**", body)


class MapBuildTest(unittest.TestCase):
    def test_buildings_writes_map_and_page(self):
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp)
            for name in ("tools", "данные", "извлечения"):
                shutil.copytree(REPO / name, workspace / name,
                                ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
            result = subprocess.run(
                [sys.executable, str(workspace / "tools" / "tmb.py"), "buildings"],
                cwd=workspace, capture_output=True, text=True, timeout=300,
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            payload = workspace / "site" / "static" / "tmb" / "building-map.json"
            self.assertTrue(payload.exists(), "building-map.json не записан")
            data = json.loads(payload.read_text(encoding="utf-8"))
            self.assertGreater(len(data["buildings"]), 100)
            for entry in data["buildings"]:
                self.assertIn("lat", entry)
                self.assertIn("lon", entry)
                self.assertIn("photo", entry)
            self.assertIn("building-map.json", result.stdout)
            page = (workspace / "данные" / "служебное" / "Карта зданий.md").read_text(
                encoding="utf-8")
            self.assertIn("карта_зданий: true", page)
            self.assertIn("с фото", page)


if __name__ == "__main__":
    unittest.main()

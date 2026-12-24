#!/usr/bin/env python3
"""Unit tests for the dups helpers in tools/tmb.py (stdlib unittest)."""
from __future__ import annotations

import difflib
import random
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))

import tmb  # noqa: E402
from tmb_store import Card  # noqa: E402


def brute_force(cores: set[str], cutoff: float) -> set[frozenset[str]]:
    """Reference implementation: every pair through SequenceMatcher.ratio()."""
    items = sorted(cores)
    found = set()
    for i, core_a in enumerate(items):
        for core_b in items[i + 1:]:
            if difflib.SequenceMatcher(None, core_a, core_b).ratio() >= cutoff:
                found.add(frozenset((core_a, core_b)))
    return found


class DupCoreTest(unittest.TestCase):
    def test_strips_address_suffix(self):
        self.assertEqual(tmb._dup_core("Жилой дом (Советская улица, 5)"), "жилой дом")
        self.assertEqual(tmb._dup_core("Торговая лавка (ул. Коммунальная, 20)"),
                         "торговая лавка")
        self.assertEqual(tmb._dup_core("Здание женской гимназии"), "здание женской гимназии")

    def test_keeps_non_address_parentheses(self):
        self.assertEqual(tmb._dup_core("Никольская церковь (Тамбов)"),
                         "никольская церковь (тамбов)")

    def test_strips_okn_city_photo_number(self):
        # Нумерованные снимки одного объекта — не дубли между собой.
        self.assertEqual(tmb._dup_core("Дом Н.А. Никифорова — фото реестра ОКН 3"),
                         "дом н.а. никифорова")
        self.assertEqual(
            tmb._dup_core("Усадьба тамбовского мещанина И.С. Степанова. Флигель — фото реестра ОКН 6"),
            "усадьба тамбовского мещанина и.с. степанова. флигель")


class SimilarCoresTest(unittest.TestCase):
    def test_matches_brute_force_on_fixed_sample(self):
        cores = {
            "тарабанская улица", "тамбовская улица", "московская улица",
            "носовская улица", "жилой дом", "жилой дом с магазином",
            "пакгауз-1", "пакгауз-2", "флигель лечебницы (левый)",
            "флигель лечебницы (правый)", "ницше", "",
        }
        cores.discard("")
        for cutoff in (0.5, 0.7, 0.87, 0.95):
            with self.subTest(cutoff=cutoff):
                self.assertEqual(tmb._similar_cores(cores, cutoff),
                                 brute_force(cores, cutoff))

    def test_matches_brute_force_on_random_strings(self):
        rng = random.Random(20261221)
        alphabet = "абвгдежзиклмнопрстуфхцчшщыэюя 0123456789"
        for round_no in range(20):
            cores = set()
            while len(cores) < 25:
                length = rng.randint(2, 14)
                text = "".join(rng.choice(alphabet) for _ in range(length)).strip()
                if text:
                    cores.add(text)
            for cutoff in (0.6, 0.8, 0.87):
                with self.subTest(round_no=round_no, cutoff=cutoff):
                    self.assertEqual(tmb._similar_cores(cores, cutoff),
                                     brute_force(cores, cutoff))

    def test_short_cores_and_boundary(self):
        cores = {"a", "aa", "ab", "abc", "abcd"}
        for cutoff in (0.75, 0.8, 0.87, 1.0):
            with self.subTest(cutoff=cutoff):
                self.assertEqual(tmb._similar_cores(cores, cutoff),
                                 brute_force(cores, cutoff))

    def test_identical_strings_are_not_pairs(self):
        # Same core is deduplicated by the set; a core never pairs with itself.
        self.assertEqual(tmb._similar_cores({"жилой дом"}, 0.8), set())


def _card(title: str, coords, ctype: str = "здание") -> Card:
    return Card(path=Path("/tmp/данные/здания") / f"{title}.md",
                front={"type": ctype, "координаты": coords}, body="")


class DistanceTest(unittest.TestCase):
    def test_zero_and_one_degree(self):
        self.assertEqual(tmb._distance_m((52.7, 41.45), (52.7, 41.45)), 0.0)
        # один градус широты — около 111 км
        self.assertAlmostEqual(tmb._distance_m((52.0, 41.0), (53.0, 41.0)), 111195, delta=200)


class NearPairsTest(unittest.TestCase):
    def test_finds_close_pairs_sorted_by_distance(self):
        cards = [
            _card("А", [52.7000, 41.4500]),
            _card("Б", [52.7000, 41.4500]),       # та же точка
            _card("В", [52.7001, 41.4500]),       # ~11 м
            _card("Далеко", [52.75, 41.45]),      # далеко
        ]
        pairs = tmb._near_pairs(cards, 25)
        self.assertEqual([(round(d), a.title, b.title) for d, a, b in pairs],
                         [(0, "А", "Б"), (11, "А", "В"), (11, "Б", "В")])

    def test_skips_other_classes_and_cards_without_points(self):
        cards = [
            _card("Дом", [52.7, 41.45]),
            _card("Улица", [52.7, 41.45], ctype="улица"),
            Card(path=Path("/tmp/данные/здания/Без точки.md"),
                 front={"type": "здание"}, body=""),
        ]
        self.assertEqual(tmb._near_pairs(cards, 50), [])


if __name__ == "__main__":
    unittest.main()

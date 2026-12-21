#!/usr/bin/env python3
"""Тесты разбора утраты (`tmb_status`): причина, статус, год, уверенность.

Run: python3 -m unittest discover -s tests
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "tools"))

import tmb_status as ts  # noqa: E402
from tmb_store import Card  # noqa: E402


def card(body: str, status: str | None = None) -> Card:
    front: dict = {"type": "здание"}
    if status:
        front["статус"] = status
    return Card(path=REPO / "данные" / "здания" / "Тест.md", front=front, body=body)


class LossParsingTest(unittest.TestCase):
    def one(self, body: str, status: str | None = None) -> dict | None:
        found = ts.analyze_card(card(body, status))
        return found[0] if found else None

    def test_demolished_with_exact_year(self):
        prop = self.one("Снесён в 2020 г.[^1]")
        self.assertEqual(prop["status"], "утрачено")
        self.assertEqual(prop["cause"], "снос")
        self.assertEqual(prop["date"], "2020")
        self.assertEqual(prop["confidence"], "высокая")

    def test_state_as_of_date_is_doubtful(self):
        # «по состоянию на 2016 г.» — год сомнителен, в поле идёт с «?»
        prop = self.one("Исключён из списка выявленных ОКН и снесён по состоянию на июнь 2016 г.",
                        status="утрачено")
        self.assertEqual(prop["date"], "2016?")
        self.assertEqual(prop["confidence"], "высокая")

    def test_damaged_by_fire(self):
        prop = self.one("Здание пострадало в результате пожара в 2010 г.")
        self.assertEqual(prop["status"], "пострадало")
        self.assertEqual(prop["cause"], "пожар")
        self.assertEqual(prop["date"], "2010")

    def test_ruin_with_full_date(self):
        prop = self.one("Руинирован в результате пожара 3 октября 2019 г.")
        self.assertEqual(prop["status"], "руинировано")
        self.assertEqual(prop["cause"], "пожар")
        self.assertEqual(prop["date"], "2019-10-03")

    def test_fire_society_is_not_a_fire(self):
        self.assertIsNone(self.one(
            "Дмитрием Михайловичем (член правления Вольного пожарного общества)."))

    def test_dismantled_files_are_not_a_building(self):
        self.assertIsNone(self.one("хранится 4709 разобранных и занумерованных дел[^1]"))

    def test_part_of_ensemble_is_not_whole(self):
        prop = self.one("Исключён из списка выявленных ОКН, 6 из 10 домов снесено "
                        "по состоянию на 2016 г.[^1]")
        self.assertEqual(prop["confidence"], "низкая", "часть корпусов нельзя писать как утрату здания")

    def test_year_before_word_is_low_confidence(self):
        prop = self.one("> В 1931 году признана «аварийной» и снесена якобы потому, что мешала "
                        "движению транспорта.")
        self.assertEqual(prop["status"], "утрачено")
        self.assertEqual(prop["date"], "1931")
        self.assertEqual(prop["confidence"], "низкая")

    def test_hedged_rebuild_is_low_confidence(self):
        prop = self.one("Современный дом предположительно является сильно перестроенным зданием.")
        self.assertEqual(prop["status"], "перестроено")
        self.assertEqual(prop["cause"], "перестройка")
        self.assertEqual(prop["confidence"], "низкая")

    def test_auto_blocks_are_ignored(self):
        body = ("## Сведения\n\nЗдание стоит.[^1]\n\n"
                "<!-- tmb:auto:pastvu -->\n## Фотографии рядом (PastVu)\n\n"
                "- 1900 — [Уткинская церковь (утрачена)](https://pastvu.com/p/1)\n"
                "<!-- /tmb:auto:pastvu -->\n")
        self.assertIsNone(self.one(body), "название чужого снимка — не факт о здании")

    def test_fragment_of_list_is_low_confidence(self):
        prop = self.one("снесён в довоенные годы) Часовня над могилой монахини Миропии (1996;")
        self.assertIsNotNone(prop)
        self.assertEqual(prop["confidence"], "низкая")


if __name__ == "__main__":
    unittest.main()

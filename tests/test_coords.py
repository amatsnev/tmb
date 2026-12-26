#!/usr/bin/env python3
"""Тесты сверки координат с OSM (`tmb_coords`).

Run: python3 -m unittest discover -s tests
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "tools"))

import tmb_coords as tc  # noqa: E402
from tmb_store import Card  # noqa: E402


def card(title: str, address: str | None = None, coords: list | None = None,
         status: str | None = None, ctype: str = "здание") -> Card:
    front: dict = {"type": ctype}
    if address:
        front["адрес"] = address
    if coords:
        front["координаты"] = coords
    if status:
        front["статус"] = status
    return Card(path=REPO / "данные" / "здания" / f"{title}.md", front=front, body="")


def fake_lookup(exact: list[dict] | None = None, street: list[dict] | None = None):
    def lookup(street_name: str, number: str) -> dict:
        # как настоящий: «exact» — только дома с тем же номером
        hits = [h for h in (exact or []) if tc.same_number(number, h["number"])]
        return {"exact": hits, "street": street or []}
    return lookup


class AddressParsingTest(unittest.TestCase):
    def test_simple(self):
        self.assertEqual(tc.parse_address("Советская улица, 100"), ("Советская улица", "100"))

    def test_first_of_two_addresses(self):
        self.assertEqual(tc.parse_address("Набережная улица, 22 / улица Гоголя, 1"),
                         ("Набережная улица", "22"))

    def test_ensemble_with_literas(self):
        self.assertEqual(tc.parse_address("Студенецкая улица, 9, 9г, 9Ж"),
                         ("Студенецкая улица", "9"))

    def test_letter_number_kept(self):
        self.assertEqual(tc.parse_address("улица Карла Маркса, 175А"),
                         ("улица Карла Маркса", "175А"))

    def test_place_without_number(self):
        self.assertIsNone(tc.parse_address("площадь Ленина"))
        self.assertIsNone(tc.parse_address(""))


class StreetMatchTest(unittest.TestCase):
    def test_same_spelling(self):
        self.assertTrue(tc.same_street("улица Карла Маркса", "улица Карла Маркса"))

    def test_word_order(self):
        self.assertTrue(tc.same_street("улица Карла Маркса", "Карла Маркса улица"))

    def test_other_street(self):
        self.assertFalse(tc.same_street("улица Карла Маркса", "улица Куйбышева"))

    def test_number_case(self):
        self.assertTrue(tc.same_number("175А", "175а"))
        self.assertFalse(tc.same_number("175", "175А"))


def hit(lat, lon, number="10", osm="way/1"):
    return {"lat": lat, "lon": lon, "number": number, "osm": osm, "road": "Улица", "city": "Тамбов",
            "kind": "building/yes"}


BASE = (52.7167, 41.4528)


def shifted_coords(metres: float) -> list[float]:
    """Точка на `metres` севернее BASE (1° широты ≈ 111 320 м)."""
    return [round(BASE[0] + metres / 111320.0, 6), BASE[1]]


class VerdictTest(unittest.TestCase):
    def analyse_one(self, card_obj, **kw):
        rows = tc.analyse([card_obj], lookup_fn=fake_lookup(**kw))
        self.assertEqual(len(rows), 1)
        return rows[0]

    def test_living_on_own_house(self):
        row = self.analyse_one(card("Дом", "Улица, 10", shifted_coords(8)),
                               exact=[hit(*BASE, "10")])
        self.assertEqual(row["verdict"], tc.OK)
        self.assertLess(row["distance"], 30)

    def test_living_shifted(self):
        row = self.analyse_one(card("Дом", "Улица, 10", shifted_coords(60)),
                               exact=[hit(*BASE, "10")])
        self.assertEqual(row["verdict"], tc.SHIFTED)

    def test_living_far_away(self):
        row = self.analyse_one(card("Дом", "Улица, 10", shifted_coords(1000)),
                               exact=[hit(*BASE, "10")])
        self.assertEqual(row["verdict"], tc.FARAWAY)

    def test_living_address_absent_keeps_nearest(self):
        row = self.analyse_one(card("Дом", "Улица, 10", shifted_coords(50)),
                               street=[hit(*BASE, "8")])
        self.assertEqual(row["verdict"], tc.ABSENT)
        self.assertEqual(row["nearest"]["number"], "8")

    def test_lost_house_with_new_building_on_its_address(self):
        # Ключевой случай: на месте снесённого дома стоит другой — сверяем не с ним,
        # а только фиксируем, что адрес занят (Пролетарская 154–160А → дом 158).
        row = self.analyse_one(card("Дом", "Улица, 10", shifted_coords(60), status="утрачено"),
                               exact=[hit(*BASE, "10")])
        self.assertEqual(row["verdict"], tc.TAKEN)

    def test_lost_house_address_gone(self):
        row = self.analyse_one(card("Дом", "Улица, 10", shifted_coords(60), status="утрачено"),
                               street=[])
        self.assertEqual(row["verdict"], tc.ABSENT)

    def test_damaged_counts_as_lost(self):
        row = self.analyse_one(card("Дом", "Улица, 10", shifted_coords(5), status="руинировано"),
                               exact=[hit(*BASE, "10")])
        self.assertEqual(row["verdict"], tc.TAKEN)

    def test_unparsed_address(self):
        row = self.analyse_one(card("Памятник", "площадь Ленина", shifted_coords(5)))
        self.assertEqual(row["verdict"], tc.NO_ADDRESS)

    def test_photo_is_not_checked(self):
        rows = tc.analyse([card("Снимок", "Улица, 10", shifted_coords(5), ctype="фотография")],
                          lookup_fn=fake_lookup())
        self.assertEqual(rows, [])

    def test_card_without_coords_skipped(self):
        self.assertEqual(tc.analyse([card("Дом", "Улица, 10", None)], lookup_fn=fake_lookup()), [])


class RenderTest(unittest.TestCase):
    def rows(self):
        return tc.analyse(
            [card("Живой дом", "Улица, 10", shifted_coords(8)),
             card("Снесённый дом", "Улица, 12", shifted_coords(40), status="утрачено"),
             card("Дом без адреса в OSM", "Улица, 14", shifted_coords(70))],
            lookup_fn=fake_lookup(exact=[hit(*BASE, "10"), hit(*BASE, "12")]))

    def test_sections_and_counts(self):
        text = tc.render(self.rows())
        self.assertIn("## Живые объекты (2)", text)
        self.assertIn("## Утраченные и повреждённые (1)", text)
        self.assertIn("совпадает", text)
        self.assertIn(tc.TAKEN, text)
        self.assertIn("[[Снесённый дом]]", text)
        self.assertIn("[[Дом без адреса в OSM]]", text)


if __name__ == "__main__":
    unittest.main()

#!/usr/bin/env python3
"""Тесты раскладки аудиогида «Артефакта» (`tmb_artefact`).

Сеть не нужна: каталог выставки подменяется словарём, карточки — объектами Card.
Проверяется, что экспонат ложится в свои карточки, ссылки не дублируются,
несопоставленное попадает в «без карточки», а `--apply` пишет поле `аудиогид`.

Run: python3 -m unittest discover -s tests
"""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "tools"))

import tmb_artefact as af  # noqa: E402
import tmb_store as st  # noqa: E402
from tmb_store import Card  # noqa: E402


def card(folder: str, title: str, front: dict | None = None, body: str = "## Сведения\n") -> Card:
    return Card(path=REPO / "данные" / folder / f"{title}.md",
                front={"type": st.FOLDER_TO_TYPE[folder], **(front or {})}, body=body)


# Слаги экспонатов, чьи ссылки считаются ссылками этой выставки (для --apply).
EXHIBIT_SLUGS = ("dom-kupca-shorshorova", "old-exhibit", "new-exhibit", "exhibit-only")


def subject(slug: str, title: str, audio: bool = True) -> dict:
    return {"id": "0" * 24, "slug": slug, "title": title, "audio": audio,
            "lead": "Улица Коммунальная, 10.", "url": af.SUBJECT_URL + slug}


def exhibition(*subjects: dict) -> dict:
    return {"id": "0" * 24, "slug": af.EXHIBITION_SLUG, "title": af.EXHIBITION_TITLE,
            "url": "https://ar.culture.ru/ru/exhibition/" + af.EXHIBITION_SLUG,
            "subjects": list(subjects)}


class PlanTest(unittest.TestCase):
    def setUp(self):
        self.cards = [
            card("здания", "Здание Торгового дома «Шоршоров и С-я» и гостиницы «Европейская»",
                 {"адрес": "Коммунальная улица, 10"}),
            card("улицы", "Носовская улица"),
        ]
        self.index = st.build_index(self.cards)

    def test_subject_lands_on_its_card(self):
        away = exhibition(subject("dom-kupca-shorshorova", "Дом купца Шоршорова"))
        rows, orphan = af.plan(away, self.index)
        self.assertEqual(orphan, [])
        self.assertEqual([c.title for c in rows[0]["cards"]],
                         ["Здание Торгового дома «Шоршоров и С-я» и гостиницы «Европейская»"])
        urls = af.desired_urls(rows, self.index)
        self.assertEqual(urls, {
            "Здание Торгового дома «Шоршоров и С-я» и гостиницы «Европейская»":
                [af.SUBJECT_URL + "dom-kupca-shorshorova"]})

    def test_two_subjects_of_one_street_are_kept_in_order(self):
        away = exhibition(subject("ulica-nosovskaya-chetnaya-storona", "Улица Носовская. Четная"),
                          subject("ulica-nosovskaya-nechetnaya-storona", "Улица Носовская. Нечетная"))
        rows, _ = af.plan(away, self.index)
        urls = af.desired_urls(rows, self.index)
        self.assertEqual(urls["Носовская улица"], [
            af.SUBJECT_URL + "ulica-nosovskaya-chetnaya-storona",
            af.SUBJECT_URL + "ulica-nosovskaya-nechetnaya-storona",
        ])

    def test_unknown_exhibit_goes_to_orphans(self):
        away = exhibition(subject("usadba-kupca-isaeva", "Усадьба купца Исаева"))
        rows, orphan = af.plan(away, self.index)
        self.assertEqual(rows, [])
        self.assertEqual([r["subject"]["slug"] for r in orphan], ["usadba-kupca-isaeva"])
        text = "\n".join(af.report(away, rows, orphan))
        self.assertIn("Усадьба купца Исаева", text)
        self.assertIn("карточки нет", text)

    def test_missing_card_in_mapping_is_loud(self):
        away = exhibition(subject("dom-kupca-shorshorova", "Дом купца Шоршорова"))
        index = st.build_index([self.cards[1]])
        with self.assertRaises(KeyError):
            af.plan(away, index)

    def test_vinokhodova_lands_on_aseev_house(self):
        # Угловой дом Коммунальная 21 / Носовская 7 — карточка Асеева,
        # а Носовская 9 (следующее здание по улице) — не он.
        cards = self.cards + [
            card("здания", "Доходный дом купца М.В. Асеева",
                 {"адрес": "Коммунальная улица, 21 / Носовская улица, 7"}),
            card("здания", "Жилой дом (Носовская улица, 9)", {"адрес": "Носовская улица, 9"}),
        ]
        away = exhibition(subject("magazin-vinohodova", "Магазин Виноходовой"))
        rows, _ = af.plan(away, st.build_index(cards))
        self.assertEqual([c.title for c in rows[0]["cards"]], ["Доходный дом купца М.В. Асеева"])
        self.assertIn("Носовская 9 — следующее", rows[0]["note"])
        self.assertIn("! ", "\n".join(af.report(away, rows, [])))


class ApplyTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "Дом.md"
        self.path.write_text(st.render(
            {"type": "здание", "id": "B-0001", "created": "2026-01-01", "updated": "2026-01-01"},
            "## Сведения\n"), encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    def _card(self) -> Card:
        return st.read_card(self.path)

    def _apply(self, urls: dict, dry_run: bool = False) -> int:
        exhibit = {af.SUBJECT_URL + slug for slug in EXHIBIT_SLUGS}
        return af.apply(urls, [self._card()], exhibit, dry_run=dry_run)

    def test_apply_writes_list_of_urls(self):
        urls = {"Дом": [af.SUBJECT_URL + "dom-kupca-shorshorova"]}
        changed = self._apply(urls)
        self.assertEqual(changed, 1)
        front = self._card().front
        self.assertEqual(front["аудиогид"], [af.SUBJECT_URL + "dom-kupca-shorshorova"])
        self.assertEqual(af._urls(front["аудиогид"]), [af.SUBJECT_URL + "dom-kupca-shorshorova"])

    def test_apply_is_idempotent(self):
        urls = {"Дом": [af.SUBJECT_URL + "dom-kupca-shorshorova"]}
        self._apply(urls)
        changed = self._apply(urls)
        self.assertEqual(changed, 0)

    def test_dry_run_does_not_touch_file(self):
        before = self.path.read_text(encoding="utf-8")
        changed = self._apply({"Дом": [af.SUBJECT_URL + "x"]}, dry_run=True)
        self.assertEqual(changed, 1)
        self.assertEqual(self.path.read_text(encoding="utf-8"), before)

    def test_stale_link_of_this_exhibition_is_removed(self):
        # Ссылка на экспонат этой выставки, которого в раскладке больше нет, — снимается;
        # поле без ссылок уходит из карточки целиком.
        self._apply({"Дом": [af.SUBJECT_URL + "old-exhibit"]})
        self.assertEqual(self._apply({}), 1)
        self.assertNotIn("аудиогид", self._card().front)

    def test_foreign_audioguide_link_survives(self):
        foreign = "https://example.org/audioguide/дом"
        self._apply({"Дом": [foreign]})
        self.assertEqual(self._apply({"Дом": [af.SUBJECT_URL + "new-exhibit"]}), 1)
        self.assertEqual(self._card().front["аудиогид"],
                         [af.SUBJECT_URL + "new-exhibit", foreign])


class PlainTest(unittest.TestCase):
    def test_html_to_text(self):
        got = af._plain("<p>Улица&nbsp;Коммунальная, 10.</p><p>В XIX веке&nbsp;— гостиница</p>")
        self.assertEqual(got, "Улица Коммунальная, 10. В XIX веке — гостиница")


if __name__ == "__main__":
    unittest.main()

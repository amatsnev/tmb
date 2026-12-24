#!/usr/bin/env python3
"""Тесты тегов и сводной таблицы аудиогидов (`tmb_audioguides`).

Проверяется, что источник ссылки узнаётся по домену, производные теги
`аудиогид/артефакт` / `аудиогид/мобильный-гид` встают после своих тегов карточки
и снимаются, когда ссылки нет, а таблица собирается из поля `аудиогид`.

Run: python3 -m unittest discover -s tests
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "tools"))

import tmb_audioguides as ag  # noqa: E402
import tmb_store as st  # noqa: E402
from tmb_store import Card  # noqa: E402

ART = "https://ar.culture.ru/ru/subject/bratya-tolmachevy"
WAV = ("https://city.tambov.gov.ru/fileadmin/user_upload/org/kk/mobilniy_gid/"
       "GID_46_Kommunalnaja_13.WAV")


def card(ctype: str, title: str, front: dict | None = None) -> Card:
    folder = st.CLASSES[ctype][0]
    return Card(path=REPO / "данные" / folder / f"{title}.md",
                front={"type": ctype, **(front or {})}, body="## Сведения\n")


class SourceTest(unittest.TestCase):
    def test_source_by_host(self):
        self.assertEqual(ag.source_of(ART), ag.ARTEFACT)
        self.assertEqual(ag.source_of(WAV), ag.MOBGID)
        self.assertIsNone(ag.source_of("https://example.org/audio.mp3"))

    def test_sources_keep_fixed_order(self):
        c = card("здание", "Дом", {"аудиогид": [WAV, ART]})
        self.assertEqual(ag.sources(c), [ag.ARTEFACT, ag.MOBGID])

    def test_codes_and_slugs(self):
        self.assertEqual(ag.code_of(WAV), "46")
        self.assertIsNone(ag.code_of(ART))
        self.assertEqual(ag.slug_of(ART), "bratya-tolmachevy")
        self.assertEqual(ag.slug_of(ART + "/"), "bratya-tolmachevy")


class TagsTest(unittest.TestCase):
    def test_derived_tags_follow_own(self):
        c = card("здание", "Дом", {"tags": ["здание", "ОКН", "здание/Коммунальная"],
                                   "аудиогид": [ART, WAV]})
        self.assertEqual(ag.card_tags(c), ["здание", "ОКН", "здание/Коммунальная",
                                           "аудиогид/артефакт", "аудиогид/мобильный-гид"])

    def test_no_links_no_audio_tags(self):
        c = card("здание", "Дом", {"tags": ["здание", "аудиогид/артефакт"]})
        self.assertEqual(ag.derived_tags(c), [])
        self.assertEqual(ag.card_tags(c), ["здание"])

    def test_single_link_gives_one_tag(self):
        c = card("храм", "Собор", {"tags": ["храм"], "аудиогид": WAV})
        self.assertEqual(ag.derived_tags(c), ["аудиогид/мобильный-гид"])

    def test_own_tag_аудиогид_kept(self):
        # У источников тег «аудиогид» свой — производные его не затирают.
        c = card("источник", "Мобильный гид — Тамбов", {"tags": ["источник", "аудиогид"]})
        self.assertEqual(ag.card_tags(c), ["источник", "аудиогид"])


class TableTest(unittest.TestCase):
    def test_counts_and_cells(self):
        house = card("здание", "Городская усадьба купцов А.Ф. и С.Ф. Толмачёвых",
                     {"адрес": "Коммунальная улица, 13", "аудиогид": [ART, WAV]})
        other = card("здание", "Дом без звука", {"адрес": "Советская улица, 1"})
        street = card("улица", "Носовская улица", {"аудиогид": [ART]})
        body = ag.render([house, other, street])
        self.assertIn("карточек со звуком — 2", body)
        self.assertIn("«Мобильный гид» — 1", body)
        self.assertIn("«Артефакт» — 2", body)
        self.assertIn("оба источника — 1", body)
        self.assertIn("## Здания", body)
        self.assertIn("## Улицы", body)
        self.assertNotIn("Дом без звука", body)
        row = next(line for line in body.splitlines() if line.startswith("| [[Городская"))
        self.assertIn("| Коммунальная улица, 13 |", row)
        self.assertIn("[код 46](" + WAV + ")", row)
        self.assertIn("[bratya-tolmachevy](" + ART + ")", row)
        street_row = next(line for line in body.splitlines() if line.startswith("| [[Носовская"))
        self.assertIn("| — | — |", street_row)     # ни адреса, ни Мобильного гида

    def test_unknown_source_not_shown_but_told(self):
        c = card("здание", "Дом", {"аудиогид": ["https://example.org/audio.mp3"]})
        body = ag.render([c])
        self.assertNotIn("example.org", body)
        self.assertIn("карточек со звуком — 1", body)


if __name__ == "__main__":
    unittest.main()

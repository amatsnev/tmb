#!/usr/bin/env python3
"""Тесты аудиогида «Мобильный гид» (`tmb_mobgid`).

Сеть не нужна: страница проекта подменяется строкой HTML, карточки — объектами Card.
Проверяется разбор таблицы, раскладка по карточкам, сверка адресов, «без карточки»
и запись поля `аудиогид` (чужие ссылки — «Артефакта» — остаются в начале списка).

Run: python3 -m unittest discover -s tests
"""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "tools"))

import tmb_mobgid as mg  # noqa: E402
import tmb_store as st  # noqa: E402
from tmb_store import Card  # noqa: E402


def card(folder: str, title: str, front: dict | None = None, body: str = "## Сведения\n") -> Card:
    return Card(path=REPO / "данные" / folder / f"{title}.md",
                front={"type": st.FOLDER_TO_TYPE[folder], **(front or {})}, body=body)


PAGE = """<table class="contenttable">
 <tbody>
  <tr><td><p>№ п/п</p></td><td><p>Наименование объекта</p></td>
      <td><p>Адрес</p></td></tr>
  <tr>
   <td><p>1</p></td>
   <td><p><a href="/fileadmin/user_upload/org/kk/mobilniy_gid/GID_1_Internacionalnaja_15.WAV">Здание бывшего&nbsp;дворянского собрания</a></p></td>
   <td><p>Интернациональная, 15</p></td>
  </tr>
  <tr>
   <td><p>13</p></td>
   <td><p><a href="/fileadmin/user_upload/org/kk/mobilniy_gid/GID_14_Derzhavinskaja_5.WAV">Тамбовконцерт</a></p></td>
   <td><p>Державинская, 5</p></td>
  </tr>
 </tbody>
</table>"""


class ParseTest(unittest.TestCase):
    def test_rows_keep_code_from_file_name(self):
        rows = mg.parse(PAGE)
        self.assertEqual(len(rows), 2)
        first, second = rows
        self.assertEqual(first["n"], 1)
        self.assertEqual(first["gid"], 1)
        self.assertEqual(first["name"], "Здание бывшего дворянского собрания")
        self.assertEqual(first["addr"], "Интернациональная, 15")
        self.assertEqual(first["wav"], mg.SITE +
                         "/fileadmin/user_upload/org/kk/mobilniy_gid/GID_1_Internacionalnaja_15.WAV")
        # № 13 списка — код 14: в нумерации кодов пропущен 13
        self.assertEqual(second["n"], 13)
        self.assertEqual(second["gid"], 14)

    def test_header_and_foreign_rows_are_skipped(self):
        html = ("<tr><td><p>№ п/п</p></td><td><p>Наименование</p></td><td><p>Адрес</p></td></tr>"
                "<tr><td><p>1</p></td><td><p>что-то без файла</p></td><td><p>адрес</p></td></tr>")
        self.assertEqual(mg.parse(html), [])


class AddressTest(unittest.TestCase):
    def test_same_house_ok(self):
        self.assertIsNone(mg.address_mismatch("Интернациональная, 22", "Интернациональная улица, 22"))
        self.assertIsNone(mg.address_mismatch("Советская, 122-122А",
                                              "Советская улица, 122, 122А, 122Б"))

    def test_abbreviated_street_and_dual_address(self):
        self.assertIsNone(mg.address_mismatch("К.Маркса, 142",
                                              "улица Карла Маркса, 142 / Коммунальная улица, 10"))
        self.assertIsNone(mg.address_mismatch("М.Горького, 3",
                                              "улица Максима Горького, 3, улица Сергея Рахманинова, 2"))
        self.assertIsNone(mg.address_mismatch("Интернациональная, 29",
                                              "Носовская улица, 1 / Интернациональная улица, 29"))
        self.assertIsNone(mg.address_mismatch("Соборная площадь", "Соборная площадь, 4"))

    def test_wrong_house_or_street_is_caught(self):
        self.assertEqual(mg.address_mismatch("Державинская, 5", "Державинская улица, 3"),
                         "номер дома не тот")
        self.assertEqual(mg.address_mismatch("Набережная, 86",
                                             "Ленинградская улица, 1 / Набережная улица"),
                         "номер дома не тот")
        self.assertEqual(mg.address_mismatch("Советская, 80", "Октябрьская улица, 80"),
                         "улица не та")


class PlanTest(unittest.TestCase):
    def setUp(self):
        self.temp_card = card("здания", "Здание Дворянского собрания",
                              {"адрес": "Интернациональная улица, 15"})
        self.index = st.build_index([self.temp_card])

    def test_row_lands_on_its_card(self):
        rows = [{"n": 1, "gid": 1, "name": "Здание дворянского собрания",
                 "addr": "Интернациональная, 15", "wav": "https://example.org/GID_1.WAV"}]
        with mock.patch.object(mg, "GID_CARDS", {1: ("Здание Дворянского собрания",)}):
            mapped, orphan = mg.plan(rows, self.index)
        self.assertEqual(orphan, [])
        self.assertEqual([c.title for c in mapped[0]["cards"]], ["Здание Дворянского собрания"])
        with mock.patch.object(mg, "GID_CARDS", {1: ("Здание Дворянского собрания",)}):
            links = mg.desired_links(mapped)
        self.assertEqual(links, {"Здание Дворянского собрания": ["https://example.org/GID_1.WAV"]})

    def test_unknown_code_goes_to_orphans(self):
        rows = [{"n": 3, "gid": 3, "name": "Библиотека", "addr": "Интернациональная, 17",
                 "wav": "https://example.org/GID_3.WAV"}]
        with mock.patch.object(mg, "GID_CARDS", {}):
            mapped, orphan = mg.plan(rows, self.index)
        self.assertEqual(mapped, [])
        self.assertEqual([i["row"]["gid"] for i in orphan], [3])
        with mock.patch.object(mg, "GID_CARDS", {1: ("Здание Дворянского собрания",)}):
            text = "\n".join(mg.report(rows, mapped, orphan))
        self.assertIn("Библиотека", text)
        self.assertIn("без карточки: 1", text)

    def test_missing_card_in_mapping_is_loud(self):
        rows = [{"n": 1, "gid": 1, "name": "Дом", "addr": "Интернациональная, 15",
                 "wav": "https://example.org/GID_1.WAV"}]
        with mock.patch.object(mg, "GID_CARDS", {1: ("Такой карточки нет",)}):
            with self.assertRaises(KeyError):
                mg.plan(rows, self.index)

    def test_warnings_catch_wrong_house_and_extra_code(self):
        row = {"n": 1, "gid": 99, "name": "Дом на другом адресе",
               "addr": "Державинская, 5", "wav": "https://example.org/GID_99.WAV"}
        other = card("здания", "Дом политического просвещения",
                     {"адрес": "Державинская улица, 3"})
        mapped = [{"row": row, "cards": [other], "note": ""}]
        with mock.patch.object(mg, "GID_CARDS", {1: ("Дом политического просвещения",),
                                                 99: ("Дом политического просвещения",)}), \
             mock.patch.object(mg, "NOTES", {}):
            warnings = mg._warnings(mapped, [row])
        text = "\n".join(warnings)
        self.assertIn("номер дома не тот", text)
        self.assertIn("GID_1", text)          # код словаря, которого нет на странице
        self.assertIn("GID_99", text)


class ApplyTest(unittest.TestCase):
    WAV = mg.SITE + "/fileadmin/user_upload/org/kk/mobilniy_gid/GID_1_Internacionalnaja_15.WAV"
    ART = "https://ar.culture.ru/ru/subject/bratya-tolmachevy"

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

    def _apply(self, links: dict, dry_run: bool = False) -> int:
        return mg.apply(links, [self._card()], {self.WAV}, dry_run=dry_run)

    def test_apply_writes_link_to_wav(self):
        self.assertEqual(self._apply({"Дом": [self.WAV]}), 1)
        self.assertEqual(self._card().front["аудиогид"], [self.WAV])

    def test_apply_is_idempotent(self):
        self._apply({"Дом": [self.WAV]})
        self.assertEqual(self._apply({"Дом": [self.WAV]}), 0)

    def test_dry_run_does_not_touch_file(self):
        before = self.path.read_text(encoding="utf-8")
        self.assertEqual(self._apply({"Дом": [self.WAV]}, dry_run=True), 1)
        self.assertEqual(self.path.read_text(encoding="utf-8"), before)

    def test_artefact_link_stays_first(self):
        mg.apply({"Дом": [self.ART]}, [self._card()], {self.WAV})
        self.assertEqual(self._apply({"Дом": [self.WAV]}), 1)
        self.assertEqual(self._card().front["аудиогид"], [self.ART, self.WAV])

    def test_stale_link_of_this_source_is_removed(self):
        self._apply({"Дом": [self.WAV]})
        self.assertEqual(self._apply({}), 1)
        self.assertNotIn("аудиогид", self._card().front)


class GuideTest(unittest.TestCase):
    """Страница «Мобильный гид»: список объектов, звук у себя, длительность."""

    def test_guide_code_from_url(self):
        self.assertEqual(mg.guide_code(
            mg.SITE + "/fileadmin/user_upload/org/kk/mobilniy_gid/"
            "GID_46_Kommunalnaja_13.WAV"), 46)
        self.assertEqual(mg.guide_code(mg.SITE + "/x/gid_3_a.WAV"), 3)
        self.assertIsNone(mg.guide_code("https://ar.culture.ru/ru/subject/bratya-tolmachevy"))

    def test_clock(self):
        self.assertEqual(mg.clock(117.4), "1:57")
        self.assertEqual(mg.clock(0), "0:00")
        self.assertEqual(mg.clock(59.6), "1:00")

    def _mvhd(self, timescale: int, duration: int, version: int = 0) -> bytes:
        head = bytes([version, 0, 0, 0])
        if version == 1:
            body = head + b"\0" * 16 + timescale.to_bytes(4, "big") \
                + duration.to_bytes(8, "big")
        else:
            body = head + b"\0" * 8 + timescale.to_bytes(4, "big") \
                + duration.to_bytes(4, "big")
        return b"\0\0\0\0ftypmp42" + b"\0\0\0\x20mvhd" + body

    def test_mp4_seconds_reads_mvhd(self):
        with tempfile.TemporaryDirectory() as tmp:
            for version, expected in ((0, 117.0), (1, 117.0)):
                path = Path(tmp) / f"a{version}.m4a"
                path.write_bytes(self._mvhd(24000, 24000 * 117, version))
                self.assertAlmostEqual(mg.mp4_seconds(path), expected, places=1)
            broken = Path(tmp) / "b.m4a"
            broken.write_bytes(b"RIFF....WAVE")
            self.assertEqual(mg.mp4_seconds(broken), 0.0)

    def test_guide_entries_by_code_and_fields(self):
        high = card("здания", "Городская усадьба купцов А.Ф. и С.Ф. Толмачёвых",
                    {"аудиогид": [
                        "https://ar.culture.ru/ru/subject/bratya-tolmachevy",
                        mg.SITE + "/f/GID_46_Kommunalnaja_13.WAV"],
                     "адрес": "Коммунальная улица, 13",
                     "координаты": [52.723444, 41.452111]})
        low = card("здания", "Аптека Карла Гакена",
                   {"аудиогид": [mg.SITE + "/f/GID_43_Sovetskaja_76.WAV"],
                    "адрес": "Советская улица, 76",
                    "координаты": [52.72, 41.45]})
        items = mg.guide_entries([high, low])
        self.assertEqual([i["gid"] for i in items], [43, 46])
        last = items[-1]
        self.assertEqual(last["audio"], "/static/tmb/audio/gid-46.m4a")
        self.assertEqual(last["addr"], "Коммунальная улица, 13")
        self.assertEqual((last["lat"], last["lon"]), (52.723444, 41.452111))
        self.assertNotIn("seconds", last)  # файла звука ещё нет

    def test_artefact_link_is_not_a_guide_object(self):
        only_art = card("здания", "Дом жилой с магазином",
                        {"аудиогид": ["https://ar.culture.ru/ru/subject/"
                                      "ul-kommunalnaya-d-no-14-16"]})
        self.assertEqual(mg.guide_entries([only_art]), [])

    def test_render_guide_counts(self):
        items = [{"gid": 1, "title": "Дом", "addr": "Улица, 1", "audio": "/a/1.m4a",
                  "wav": "https://x/GID_1.WAV", "seconds": 90.0, "lat": 52.7, "lon": 41.4},
                 {"gid": 2, "title": "Дом два", "addr": "Улица, 2", "audio": "/a/2.m4a",
                  "wav": "https://x/GID_2.WAV"}]
        text = mg.render_guide(items, [{"name": "Тамбовконцерт"}])
        self.assertIn("Объектов в вики: **2**", text)
        self.assertIn("со звуком **1**", text)
        self.assertIn("с координатами на карте **1**", text)
        self.assertIn("Тамбовконцерт", text)


if __name__ == "__main__":
    unittest.main()

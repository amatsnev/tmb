#!/usr/bin/env python3
"""Unit tests for tools/tmb_store.py (stdlib unittest, no pytest needed).

Run: python3 -m unittest discover -s tests -v
"""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))

import tmb_store as st  # noqa: E402


class SplitFrontmatterTest(unittest.TestCase):
    def test_parses_mapping_and_body(self):
        text = "---\ntype: здание\nгод: \"1895\"\n---\n\n# Тело\n"
        front, body = st.split_frontmatter(text)
        self.assertEqual(front, {"type": "здание", "год": "1895"})
        self.assertEqual(body, "# Тело\n")

    def test_empty_frontmatter_is_empty_dict(self):
        front, body = st.split_frontmatter("---\n---\nтело\n")
        self.assertEqual(front, {})
        self.assertEqual(body, "тело\n")

    def test_missing_opening_delimiter(self):
        with self.assertRaises(st.CardError):
            st.split_frontmatter("type: здание\n---\n")

    def test_unclosed_frontmatter(self):
        with self.assertRaises(st.CardError):
            st.split_frontmatter("---\ntype: здание\n")

    def test_non_mapping_frontmatter(self):
        with self.assertRaises(st.CardError):
            st.split_frontmatter("---\n- a\n- b\n---\nтело\n")

    def test_unreadable_yaml(self):
        with self.assertRaises(st.CardError):
            st.split_frontmatter("---\ntype: [незакрытый\n---\nтело\n")


class DumpFrontTest(unittest.TestCase):
    def test_dates_are_always_quoted(self):
        front = {"год": "1895", "даты_жизни": "1875/1944", "дата": "1860?"}
        out = st.dump_front(front)
        self.assertIn('год: "1895"', out)
        self.assertIn('даты_жизни: "1875/1944"', out)
        self.assertIn('дата: "1860?"', out)

    def test_empty_values_are_skipped(self):
        out = st.dump_front({"type": "здание", "aliases": [], "год": "", "стиль": None})
        self.assertNotIn("aliases", out)
        self.assertNotIn("год", out)
        self.assertNotIn("стиль", out)

    def test_key_order_is_preserved(self):
        out = st.dump_front({"type": "здание", "id": "B-1", "адрес": "Советская улица, 1"})
        keys = [line.split(":", 1)[0] for line in out.splitlines()[1:-1]]
        self.assertEqual(keys, ["type", "id", "адрес"])

    def test_lists_and_bools(self):
        out = st.dump_front({"tags": ["здание", "ОКН"], "aliases": ["Альфа"]})
        self.assertIn("tags:\n  - здание\n  - ОКН\n", out)
        self.assertIn("aliases:\n  - Альфа\n", out)

    def test_round_trip(self):
        front = {
            "type": "здание",
            "id": "B-0001",
            "aliases": ["Дом со шпилем"],
            "год": "1895",
            "статус": "существует",
            "окн": "681410132290005",
            "координаты": [52.710726, 41.460904],
            "tags": ["здание", "ОКН"],
        }
        parsed, body = st.split_frontmatter(st.dump_front(front) + "\nтело\n")
        self.assertEqual(parsed, front)
        self.assertEqual(body, "тело\n")


class TitleKeyAndResolveTest(unittest.TestCase):
    def test_title_key_normalizes_case_yo_and_spaces(self):
        self.assertEqual(st.title_key("  Фёдоров   Иван "), "федоров иван")

    def _cards(self):
        return [
            st.Card(path=Path("данные/персоны/Фёдоров Иван.md"),
                    front={"aliases": ["Федоров И."]}, body=""),
            st.Card(path=Path("данные/здания/Жилой дом (Советская улица, 5).md"),
                    front={}, body=""),
        ]

    def test_resolve_by_title_alias_path_and_suffix(self):
        cards = self._cards()
        index = st.build_index(cards)
        for target in ("Фёдоров Иван", "федоров иван", "Федоров И.",
                       "персоны/Фёдоров Иван.md", "данные\\персоны\\Фёдоров Иван"):
            found = st.resolve(target, index)
            self.assertIsNotNone(found, target)
            self.assertEqual(found.title, "Фёдоров Иван")

    def test_resolve_unknown_returns_none(self):
        index = st.build_index(self._cards())
        self.assertIsNone(st.resolve("Нет такой карточки", index))


class CardLinksTest(unittest.TestCase):
    def _card(self):
        return st.Card(
            path=Path("данные/здания/Пример.md"),
            front={"архитектор": "[[Мозгалевский Евгений Александрович]]", "город": None},
            body="Текст про [[Советская улица|Советскую]] и [[Тамбов]].\n",
        )

    def test_links_from_body_have_line_numbers(self):
        links = self._card().links()
        self.assertIn(("Советская улица", 1), links)
        self.assertIn(("Тамбов", 1), links)

    def test_links_from_frontmatter_have_line_zero(self):
        links = self._card().links()
        self.assertIn(("Мозгалевский Евгений Александрович", 0), links)

    def test_text_keeps_alias_label_only(self):
        self.assertEqual(self._card().text().strip(),
                         "Текст про Советскую и Тамбов.")

    def test_wikilink_with_heading_anchor(self):
        card = st.Card(path=Path("данные/здания/Якорь.md"), front={},
                       body="см. [[Советская улица#История]]\n")
        self.assertEqual(card.links(), [("Советская улица", 1)])


class SanitizeTitleTest(unittest.TestCase):
    def test_strips_forbidden_characters_and_spaces(self):
        self.assertEqual(st.sanitize_title("  Дом / №5: «Тест»?  "), "Дом №5 «Тест»")
        self.assertEqual(st.sanitize_title("[[Советская улица]]"), "Советская улица")

    def test_card_path_uses_folder_and_title(self):
        with mock.patch.object(st, "DATA", Path("/tmp/data")):
            path = st.card_path("здания", "Жилой дом")
        self.assertEqual(path, Path("/tmp/data/здания/Жилой дом.md"))


class FootnoteTest(unittest.TestCase):
    BODY = (
        "Дом построен в 1895 году.[^1]\n\n"
        "## Источники\n\n"
        "[^1]: [[Культурное наследие России — Тамбов]].\n"
        "[^2]: [[Тамбовская энциклопедия]], с. 412.\n"
    )

    def test_footnote_defs(self):
        self.assertEqual(st.footnote_defs(self.BODY), [
            ("1", "[[Культурное наследие России — Тамбов]]."),
            ("2", "[[Тамбовская энциклопедия]], с. 412."),
        ])

    def test_footnote_for_prefers_hint(self):
        self.assertEqual(st.footnote_for(self.BODY, "Тамбовская энциклопедия"), "2")
        self.assertEqual(st.footnote_for(self.BODY), "1")
        self.assertIsNone(st.footnote_for("без сносок"))

    def test_next_footnote_label(self):
        self.assertEqual(st.next_footnote_label(self.BODY), "3")
        self.assertEqual(st.next_footnote_label("нет сносок"), "1")

    def test_add_footnote_def_appends_to_existing_section(self):
        body = "Текст.[^1]\n\n## Источники\n\n[^1]: Источник.\n"
        out = st.add_footnote_def(body, "2", "Второй.")
        self.assertTrue(out.endswith("[^1]: Источник.\n[^2]: Второй.\n"))
        self.assertEqual(out.count("## Источники"), 1)

    def test_add_footnote_def_creates_section_and_is_idempotent(self):
        out = st.add_footnote_def("Текст.", "1", "Источник.")
        self.assertIn("## Источники", out)
        self.assertEqual(st.add_footnote_def(out, "1", "Другой текст."), out)

    def test_ensure_footnote_reuses_matching_label(self):
        body, label = st.ensure_footnote(self.BODY, "Тамбовская энциклопедия", "новый")
        self.assertEqual(label, "2")
        self.assertEqual(body, self.BODY)

    def test_ensure_footnote_adds_new_label(self):
        body, label = st.ensure_footnote("Текст без сносок.", None, "[[Источник]].")
        self.assertEqual(label, "1")
        self.assertIn("[^1]: [[Источник]].", body)


class BlockInsertTest(unittest.TestCase):
    IMAGES = "![Фото](a.jpg)\n\n"

    def test_insert_after_images(self):
        body = self.IMAGES + "Первый абзац.\n"
        out = st.insert_after_images(body, "БЛОК\n\n")
        self.assertEqual(out, self.IMAGES + "БЛОК\n\nПервый абзац.\n")

    def test_insert_after_images_without_images(self):
        self.assertEqual(st.insert_after_images("Текст.\n", "БЛОК\n"),
                         "БЛОК\nТекст.\n")

    def test_insert_after_prelude_keeps_images_and_lead(self):
        body = self.IMAGES + "<!-- tmb:lead -->\nЛид.\n<!-- /tmb:lead -->\nОстаток.\n"
        out = st.insert_after_prelude(body, "БЛОК\n")
        self.assertTrue(out.startswith(self.IMAGES))
        self.assertIn("<!-- tmb:lead -->\nЛид.\n<!-- /tmb:lead -->\nБЛОК\nОстаток.\n", out)


class WriteCardTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        patcher = mock.patch.multiple(st, DATA=root / "данные", ROOT=root)
        patcher.start()
        self.addCleanup(patcher.stop)

    def _path(self, title):
        return st.card_path("здания", title)

    def test_creates_card_with_defaults(self):
        path, status = st.write_card("здания", "Дом 1", {"год": "1895"}, "Тело.[^1]\n")
        self.assertEqual(status, "создано")
        front, body = st.split_frontmatter(path.read_text(encoding="utf-8"))
        self.assertEqual(front["type"], "здание")
        self.assertIn("created", front)
        self.assertIn("updated", front)
        self.assertEqual(body, "Тело.[^1]\n")

    def test_second_create_without_merge_keeps_existing(self):
        path, _ = st.write_card("здания", "Дом 1", {"год": "1895"}, "Тело.\n")
        before = path.read_text(encoding="utf-8")
        _, status = st.write_card("здания", "Дом 1", {"год": "1900"}, "Другое.\n")
        self.assertEqual(status, "уже есть")
        self.assertEqual(path.read_text(encoding="utf-8"), before)

    def test_merge_fills_only_empty_fields(self):
        path, _ = st.write_card("здания", "Дом 1",
                                {"год": "1895", "стиль": "модерн"}, "Содержательное тело " * 20)
        _, status = st.write_card("здания", "Дом 1",
                                  {"год": "1900", "архитектор": "[[Кто-то]]"},
                                  "Новое тело " * 20, merge=True)
        self.assertEqual(status, "дополнено")
        front, body = st.split_frontmatter(path.read_text(encoding="utf-8"))
        self.assertEqual(front["год"], "1895")
        self.assertEqual(front["стиль"], "модерн")
        self.assertEqual(front["архитектор"], "[[Кто-то]]")
        self.assertTrue(body.startswith("Содержательное тело"))

    def test_merge_without_changes_is_noop(self):
        path, _ = st.write_card("здания", "Дом 1", {"год": "1895"}, "Тело.\n")
        before = path.read_text(encoding="utf-8")
        _, status = st.write_card("здания", "Дом 1", {"год": "1900"}, "", merge=True)
        self.assertEqual(status, "без изменений")
        self.assertEqual(path.read_text(encoding="utf-8"), before)

    def test_merge_replaces_stub_body(self):
        path, _ = st.write_card("здания", "Дом 1", {"год": "1895"}, "Заготовка.")
        _, status = st.write_card("здания", "Дом 1", {}, "Полное тело.[^1]\n", merge=True)
        self.assertEqual(status, "дополнено")
        _, body = st.split_frontmatter(path.read_text(encoding="utf-8"))
        self.assertEqual(body, "Полное тело.[^1]\n")

    def test_protect_body_keeps_existing_stub(self):
        path, _ = st.write_card("здания", "Дом 1", {"год": "1895"}, "Заготовка.")
        _, _ = st.write_card("здания", "Дом 1", {"стиль": "модерн"},
                             "Полное тело.[^1]\n", merge=True, protect_body=True)
        _, body = st.split_frontmatter(path.read_text(encoding="utf-8"))
        self.assertEqual(body.strip(), "Заготовка.")


class IdAndAutoTest(unittest.TestCase):
    def test_next_id_starts_at_one_and_skips_used(self):
        used: set[str] = set()
        self.assertEqual(st.next_id("B", used), "B-0001")
        used.add("B-0001")
        self.assertEqual(st.next_id("B", used), "B-0002")
        # next_id берёт следующий номер за максимальным, дыры не заполняет
        used.add("B-0010")
        self.assertEqual(st.next_id("B", used), "B-0011")
        used.add("B-0011")
        self.assertEqual(st.next_id("B", used), "B-0012")

    def test_is_auto(self):
        self.assertTrue(st.is_auto("<!-- tmb:auto — собрано -->\n# Каталог"))
        self.assertFalse(st.is_auto("# Каталог\n<!-- tmb:auto -->"))

    def test_external_urls(self):
        self.assertEqual(st.wikidata_url(" Q1 "), "https://www.wikidata.org/wiki/Q1")
        self.assertEqual(st.wiki_url("2-е Тамбовское духовное училище"),
                         "https://ru.wikipedia.org/wiki/2-%D0%B5_%D0%A2%D0%B0%D0%BC%D0%B1%D0%BE%D0%B2%D1%81%D0%BA%D0%BE%D0%B5_%D0%B4%D1%83%D1%85%D0%BE%D0%B2%D0%BD%D0%BE%D0%B5_%D1%83%D1%87%D0%B8%D0%BB%D0%B8%D1%89%D0%B5")
        self.assertEqual(st.sobory_url("123"), "https://sobory.ru/article/?object=123")


if __name__ == "__main__":
    unittest.main()

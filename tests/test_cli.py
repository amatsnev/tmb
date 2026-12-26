#!/usr/bin/env python3
"""Integration tests for the tmb CLI (stdlib unittest).

Each test class copies `tools/`, `данные/` and `извлечения/` into a temporary
directory and runs `tools/tmb.py` there as a subprocess, so the real workspace
is never modified.

Run: python3 -m unittest discover -s tests -v
The `gen` idempotency test rewrites every card and takes minutes; set
TMB_SLOW=1 to include it (skipped by default).
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
TOOLS = REPO / "tools"


def copy_workspace(destination: Path) -> Path:
    """Copy everything the CLI reads into `destination` and return it."""
    for name in ("tools", "данные", "извлечения"):
        shutil.copytree(REPO / name, destination / name,
                        ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    return destination


def run_cli(workspace: Path, *args: str, timeout: int = 600) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(workspace / "tools" / "tmb.py"), *args],
        cwd=workspace, capture_output=True, text=True, timeout=timeout,
    )


def tree_hashes(root: Path) -> dict[str, str]:
    digests: dict[str, str] = {}
    for path in sorted(root.rglob("*")):
        if path.is_file():
            digests[str(path.relative_to(root))] = hashlib.sha256(path.read_bytes()).hexdigest()
    return digests


class VersionAssetsTest(unittest.TestCase):
    def test_adds_version_and_build_meta_once(self):
        sys.path.insert(0, str(TOOLS))
        import tmb_site

        with tempfile.TemporaryDirectory() as tmp:
            dep = Path(tmp)
            (dep / "index.css").write_text("body{}", encoding="utf-8")
            (dep / "postscript.js").write_text("console.log(1)", encoding="utf-8")
            (dep / "static").mkdir()
            (dep / "static" / "contentIndex.json").write_text('{"a":{}}', encoding="utf-8")
            page = dep / "a" / "b.html"
            page.parent.mkdir(parents=True)
            page.write_text(
                '<!DOCTYPE html><html><head><title>x</title>'
                '<script>const fetchData = fetch("../static/contentIndex.json")</script>'
                '<script src="../postscript.js"></script>'
                '<link rel="stylesheet" href="../index.css"/></head></html>',
                encoding="utf-8",
            )
            patched = tmb_site._version_assets(dep)
            self.assertEqual(patched, 1)
            html = page.read_text(encoding="utf-8")
            self.assertRegex(html, r'postscript\.js\?v=[0-9a-f]{8}')
            self.assertRegex(html, r'index\.css\?v=[0-9a-f]{8}')
            self.assertRegex(html, r'static/contentIndex\.json\?v=[0-9a-f]{8}')
            meta = re.search(r'<meta name="tmb-build" content="([0-9a-f]{8})">', html)
            self.assertIsNotNone(meta, html)
            self.assertIn(f"?v={meta.group(1)}", html)

            tmb_site._version_assets(dep)
            again = page.read_text(encoding="utf-8")
            self.assertEqual(again.count('name="tmb-build"'), 1)
            self.assertEqual(again.count("?v="), 3)

            # смена индекса меняет хеш сборки, повторный ?v не дублируется
            (dep / "static" / "contentIndex.json").write_text('{"a":{"b":1}}', encoding="utf-8")
            tmb_site._version_assets(dep)
            changed = page.read_text(encoding="utf-8")
            meta2 = re.search(r'<meta name="tmb-build" content="([0-9a-f]{8})">', changed)
            self.assertNotEqual(meta2.group(1), meta.group(1))
            self.assertEqual(changed.count("?v="), 3)
            self.assertIn(f'static/contentIndex.json?v={meta2.group(1)}', changed)


class SplitContentIndexTest(unittest.TestCase):
    def test_moves_card_texts_to_separate_file_once(self):
        sys.path.insert(0, str(TOOLS))
        import tmb_site

        with tempfile.TemporaryDirectory() as tmp:
            dep = Path(tmp)
            static = dep / "static"
            static.mkdir()
            index = static / "contentIndex.json"
            index.write_text(
                json.dumps({
                    "здания/дом": {
                        "slug": "здания/дом",
                        "filePath": "здания/дом.md",
                        "title": "Дом",
                        "links": ["улицы/Улица"],
                        "tags": ["здание"],
                        "content": "Текст дома",
                    },
                    "улицы/Улица": {
                        "slug": "улицы/Улица",
                        "filePath": "улицы/Улица.md",
                        "title": "Улица",
                        "links": [],
                        "tags": [],
                        "content": "Текст улицы",
                    },
                }, ensure_ascii=False),
                encoding="utf-8",
            )
            moved = tmb_site._split_content_index(dep)
            self.assertEqual(moved, 2)

            light = json.loads(index.read_text(encoding="utf-8"))
            self.assertEqual(set(light["здания/дом"]), {"slug", "filePath", "title", "links", "tags"})
            self.assertEqual(light["здания/дом"]["filePath"], "здания/дом.md")
            texts = json.loads((static / "searchContent.json").read_text(encoding="utf-8"))
            self.assertEqual(texts, {"здания/дом": "Текст дома", "улицы/Улица": "Текст улицы"})

            # повторный прогон ничего не ломает и тексты не затирает
            self.assertEqual(tmb_site._split_content_index(dep), 0)
            self.assertEqual(
                json.loads((static / "searchContent.json").read_text(encoding="utf-8")),
                {"здания/дом": "Текст дома", "улицы/Улица": "Текст улицы"},
            )

    def test_no_index_is_silent_zero(self):
        sys.path.insert(0, str(TOOLS))
        import tmb_site

        with tempfile.TemporaryDirectory() as tmp:
            dep = Path(tmp)
            (dep / "static").mkdir()
            self.assertEqual(tmb_site._split_content_index(dep), 0)
            self.assertFalse((dep / "static" / "searchContent.json").exists())


class VendorPatchesTest(unittest.TestCase):
    """Патчи вендорских скриптов: идемпотентны, без шаблона — предупреждение."""

    @staticmethod
    def _site():
        sys.path.insert(0, str(TOOLS))
        import tmb_site

        return tmb_site

    def test_search_patches_apply_once(self):
        tmb_site = self._site()
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "search.inline.ts"
            path.write_text(
                'import { FullSlug, normalizeRelativeURLs, resolveRelative } from "../../util/path"\n'
                "let indexPopulated = false\n"
                "async function fillDocument(data: ContentIndex) {\n"
                "  if (indexPopulated) return\n"
                "}\n"
                "  registerEscapeHandler(container, hideSearch)\n"
                "  await fillDocument(data)\n"
                "}\n"
                '    container.classList.add("active")\n'
                "    searchBar.focus()\n"
                "  }\n"
                '  async function onType(e: HTMLElementEventMap["input"]) {\n'
                "    if (!searchLayout || !index) return\n"
                "  }\n"
                "        content: fileData.content,\n",
                encoding="utf-8",
            )
            self.assertTrue(tmb_site._patch_search_lazy_index(path))
            self.assertTrue(tmb_site._patch_search_texts(path))
            once = path.read_text(encoding="utf-8")
            self.assertIn("function ensureIndex(): Promise<void> {", once)
            self.assertIn("prepareSearchData(data)", once)
            self.assertIn("static/searchContent.json", once)
            self.assertIn("getFullSlug", once)
            self.assertIn("registerEscapeHandler(container, hideSearch)\n  searchData = data", once)
            self.assertIn("void ensureIndex()", once)
            self.assertIn("await ensureIndex()", once)

            # повторный прогон — тот же текст
            self.assertTrue(tmb_site._patch_search_lazy_index(path))
            self.assertTrue(tmb_site._patch_search_texts(path))
            self.assertEqual(path.read_text(encoding="utf-8"), once)

    def test_search_patch_warns_when_template_missing(self):
        tmb_site = self._site()
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "search.inline.ts"
            path.write_text("// другая версия Quartz\n", encoding="utf-8")
            self.assertFalse(tmb_site._patch_search_lazy_index(path))
            self.assertEqual(path.read_text(encoding="utf-8"), "// другая версия Quartz\n")

    def test_texts_patch_warns_without_lazy_hook(self):
        tmb_site = self._site()
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "search.inline.ts"
            path.write_text(
                'import { FullSlug, normalizeRelativeURLs, resolveRelative } from "../../util/path"\n',
                encoding="utf-8",
            )
            self.assertFalse(tmb_site._patch_search_texts(path))

    def test_popover_patch_applies_once(self):
        tmb_site = self._site()
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "popover.inline.ts"
            path.write_text(tmb_site.POPOVER_OLD + "\n", encoding="utf-8")
            self.assertTrue(tmb_site._patch_popover_delegate(path))
            once = path.read_text(encoding="utf-8")
            self.assertIn("popoverHandlersAttached", once)
            self.assertIn('document.addEventListener("mouseover"', once)
            self.assertNotIn("link.addEventListener(\"mouseenter\", mouseEnterHandler)", once)
            self.assertTrue(tmb_site._patch_popover_delegate(path))
            self.assertEqual(path.read_text(encoding="utf-8"), once)

    def test_popover_patch_upgrades_v1_delegation(self):
        """Прошлый патч (v1) в /opt/quartz тоже должен получать фикс."""
        tmb_site = self._site()
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "popover.inline.ts"
            path.write_text(tmb_site.POPOVER_DELEGATE_V1 + "\n", encoding="utf-8")
            self.assertTrue(tmb_site._patch_popover_delegate(path))
            once = path.read_text(encoding="utf-8")
            self.assertIn(tmb_site.POPOVER_MARK, once)
            self.assertNotIn("if (activeAnchor === link) clearActivePopover()", once)
            self.assertTrue(tmb_site._patch_popover_delegate(path))
            self.assertEqual(path.read_text(encoding="utf-8"), once)

    def test_popover_mark_is_in_text_for_idempotency(self):
        """Маркер ищется в тексте файла: после патча повторный sync не ругается."""
        tmb_site = self._site()
        self.assertIn(tmb_site.POPOVER_MARK, tmb_site.POPOVER_NEW)
        self.assertNotIn(tmb_site.POPOVER_MARK, tmb_site.POPOVER_OLD)
        self.assertNotIn(tmb_site.POPOVER_MARK, tmb_site.POPOVER_DELEGATE_V1)

    def test_popover_patch_warns_when_template_missing(self):
        tmb_site = self._site()
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "popover.inline.ts"
            path.write_text("// другая версия Quartz\n", encoding="utf-8")
            self.assertFalse(tmb_site._patch_popover_delegate(path))

    def test_encoder_patch_idempotent(self):
        tmb_site = self._site()
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "search.inline.ts"
            path.write_text(tmb_site.SEARCH_WS_OLD + "\n", encoding="utf-8")
            saved = tmb_site.SEARCH_INLINE
            tmb_site.SEARCH_INLINE = path
            try:
                self.assertTrue(tmb_site._patch_search_encoder())
                once = path.read_text(encoding="utf-8")
                self.assertIn(tmb_site.SEARCH_WS_NEW, once)
                self.assertTrue(tmb_site._patch_search_encoder())
                self.assertEqual(path.read_text(encoding="utf-8"), once)
            finally:
                tmb_site.SEARCH_INLINE = saved

    def test_graph_patch_applies_once(self):
        tmb_site = self._site()
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "graph.inline.ts"
            anchors = "\n".join(old for old, _ in tmb_site.GRAPH_LAZY_PAIRS)
            path.write_text(anchors + "\n", encoding="utf-8")
            self.assertTrue(tmb_site._patch_graph_lazy(path))
            once = path.read_text(encoding="utf-8")
            self.assertIn('button.className = "tmb-graph-show"', once)
            self.assertIn("Показать граф связей", once)
            self.assertIn("function wake(ms = 400)", once)
            self.assertIn("if (localGraphDrawn) void renderLocalGraph()", once)
            self.assertIn("scheduleFrame()", once)
            self.assertNotIn(
                "app.renderer.render(stage)\n    requestAnimationFrame(animate)", once
            )
            self.assertNotIn("localGraphObserver", once)
            # повторный прогон — тот же текст
            self.assertTrue(tmb_site._patch_graph_lazy(path))
            self.assertEqual(path.read_text(encoding="utf-8"), once)

    def test_graph_patch_upgrades_visibility_variant(self):
        tmb_site = self._site()
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "graph.inline.ts"
            path.write_text(tmb_site.GRAPH_LOCAL_BLOCK_VISIBLE + "\n", encoding="utf-8")
            self.assertTrue(tmb_site._patch_graph_lazy(path))
            patched = path.read_text(encoding="utf-8")
            self.assertIn("tmb-graph-show", patched)
            self.assertNotIn("localGraphObserver", patched)
            self.assertTrue(tmb_site._patch_graph_lazy(path))
            self.assertEqual(path.read_text(encoding="utf-8"), patched)

    def test_graph_patch_warns_when_template_missing(self):
        tmb_site = self._site()
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "graph.inline.ts"
            path.write_text("// другая версия Quartz\n", encoding="utf-8")
            self.assertFalse(tmb_site._patch_graph_lazy(path))
            self.assertEqual(path.read_text(encoding="utf-8"), "// другая версия Quartz\n")


class ReadOnlyCommandsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        cls.workspace = copy_workspace(Path(cls._tmp.name))

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def test_validate_passes_on_current_data(self):
        result = run_cli(self.workspace, "validate")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("проблем нет", result.stdout)

    def test_links_passes_on_current_data(self):
        result = run_cli(self.workspace, "links")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("все ссылки на месте", result.stdout)

    def test_stats_counts_cards(self):
        result = run_cli(self.workspace, "stats")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertRegex(result.stdout, r"карточек: \d+, ссылок: \d+, битых: 0")


class ValidatorCatchesErrorsTest(unittest.TestCase):
    """A broken card added to a copy of the tree must be reported."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.workspace = copy_workspace(Path(self._tmp.name))

    def _add_card(self, name: str, text: str) -> None:
        path = self.workspace / "данные" / "здания" / (name + ".md")
        path.write_text(text, encoding="utf-8")

    def test_validate_reports_problems(self):
        # Три вида поломок в отдельных файлах: нечитаемый YAML, дубль имени, кривой wikidata.
        self._add_card("Сломанная карточка", "---\ntype: [не yaml\n---\nтело\n")
        self._add_card("Карточка с кривым wikidata",
                       "---\ntype: здание\nid: B-9998\nwikidata: 12345\n---\n\nТело.\n")
        # Одно имя в двух папках: по отдельности карточки валидны, вместе — дубль имени.
        for folder, ctype, cid in (("здания", "здание", "B-9001"),
                                   ("учреждения", "учреждение", "U-9001")):
            path = self.workspace / "данные" / folder / "Эхо-тест.md"
            path.write_text(f"---\ntype: {ctype}\nid: {cid}\n---\n\nТело карточки.\n",
                            encoding="utf-8")
        result = run_cli(self.workspace, "validate")
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("Сломанная карточка", result.stdout)
        self.assertIn("имя совпадает с", result.stdout)
        self.assertIn("wikidata", result.stdout)

    def test_links_fails_on_broken_property_link(self):
        self._add_card("Карточка с битым свойством",
                       "---\ntype: здание\nid: B-9997\nархитектор: \"[[Нет такого архитектора]]\"\n---\n\nТело.\n")
        result = run_cli(self.workspace, "links")
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("Нет такого архитектора", result.stdout)

    def test_links_allows_missing_body_link_and_reports_target(self):
        self._add_card("Карточка с красной ссылкой",
                       "---\ntype: здание\nid: B-9996\n---\n\nСм. [[Неизвестный дом]].[^1]\n\n"
                       "## Источники\n\n[^1]: [[Культурное наследие России — Тамбов]].\n")
        result = run_cli(self.workspace, "links")
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertIn("Неизвестный дом", result.stdout)


class RootPageLinksTest(unittest.TestCase):
    """Страницы верхнего уровня `данные/*.md` — не карточки, но их ссылки проверяются,
    а сами они — не красные ссылки для карточек."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.workspace = copy_workspace(Path(self._tmp.name))

    def test_links_reports_missing_target_in_root_page(self):
        page = self.workspace / "данные" / "О проекте.md"
        page.write_text(page.read_text(encoding="utf-8") + "\n- [[Неизвестная страница]]\n",
                        encoding="utf-8")
        result = run_cli(self.workspace, "links", "--show", "50")
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertIn("Неизвестная страница", result.stdout)

    def test_card_link_to_root_page_is_not_red(self):
        card = self.workspace / "данные" / "термины" / "Тестовая сноска.md"
        # папка `термины/` пустая и в git её нет — в чистом клоне создаём сами
        card.parent.mkdir(parents=True, exist_ok=True)
        card.write_text("---\ntype: термин\nid: W-9998\n---\n\nСм. [[О проекте]].\n",
                        encoding="utf-8")
        result = run_cli(self.workspace, "links")
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertIn("все ссылки на месте", result.stdout)


@unittest.skipUnless(os.environ.get("TMB_SLOW"), "set TMB_SLOW=1 to run the slow gen test")
class GenIdempotencyTest(unittest.TestCase):
    def test_gen_is_idempotent_and_keeps_validators_green(self):
        with tempfile.TemporaryDirectory() as tmp:
            workspace = copy_workspace(Path(tmp))
            first = run_cli(workspace, "gen")
            self.assertEqual(first.returncode, 0, first.stdout + first.stderr)
            before = tree_hashes(workspace / "данные")
            second = run_cli(workspace, "gen")
            self.assertEqual(second.returncode, 0, second.stdout + second.stderr)
            after = tree_hashes(workspace / "данные")
            changed = sorted(k for k in set(before) | set(after)
                             if before.get(k) != after.get(k))
            self.assertEqual(changed, [], f"tmb gen changed files on a repeated run: {changed[:10]}")
            for command in ("validate", "links"):
                result = run_cli(workspace, command)
                self.assertEqual(result.returncode, 0, f"{command}: {result.stdout}")


if __name__ == "__main__":
    unittest.main()

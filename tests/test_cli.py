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
import os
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

    def test_validate_reports_broken_frontmatter(self):
        self._add_card("Сломанная карточка", "---\ntype: [не yaml\n---\nтело\n")
        result = run_cli(self.workspace, "validate")
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("Сломанная карточка", result.stdout)

    def test_validate_reports_duplicate_name(self):
        self._add_card("Жилой дом (Октябрьская улица, 15)",
                       "---\ntype: здание\nid: B-9999\n---\n\nДубль имени.\n")
        result = run_cli(self.workspace, "validate")
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("имя совпадает с", result.stdout)

    def test_validate_reports_bad_wikidata_id(self):
        self._add_card("Карточка с кривым wikidata",
                       "---\ntype: здание\nid: B-9998\nwikidata: 12345\n---\n\nТело.\n")
        result = run_cli(self.workspace, "validate")
        self.assertEqual(result.returncode, 1, result.stdout)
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


@unittest.skipUnless(os.environ.get("TMB_SLOW"), "set TMB_SLOW=1 to run the slow gen test")
class GenIdempotencyTest(unittest.TestCase):
    def test_gen_is_idempotent(self):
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

    def test_gen_makes_validate_and_links_pass(self):
        with tempfile.TemporaryDirectory() as tmp:
            workspace = copy_workspace(Path(tmp))
            gen = run_cli(workspace, "gen")
            self.assertEqual(gen.returncode, 0, gen.stdout + gen.stderr)
            validate = run_cli(workspace, "validate")
            self.assertEqual(validate.returncode, 0, validate.stdout)
            links = run_cli(workspace, "links")
            self.assertEqual(links.returncode, 0, links.stdout)


if __name__ == "__main__":
    unittest.main()

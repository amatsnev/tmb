#!/usr/bin/env python3
"""Тесты фотослоя (`tmb_photo`): разбор дат и лицензий, карточка, файл, блоки, карта.

Быстрые — чистые функции. Интеграционные копируют дерево во временный каталог
и запускают `tools/tmb.py photo …` там же, как `tests/test_cli.py`.

Run: python3 -m unittest discover -s tests
"""
from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "tools"))

import tmb_photo as ph  # noqa: E402


def copy_workspace(destination: Path) -> Path:
    for name in ("tools", "данные", "извлечения"):
        shutil.copytree(REPO / name, destination / name,
                        ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    return destination


def run_cli(workspace: Path, *args: str, timeout: int = 300) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(workspace / "tools" / "tmb.py"), *args],
        cwd=workspace, capture_output=True, text=True, timeout=timeout,
    )


class ParsingTest(unittest.TestCase):
    def test_year_from_card_date(self):
        cases = {
            "1912": (1912, False),
            "~1912": (1912, True),
            "1860?": (1860, True),
            "1910-1915": (1912, True),
            "1910/1915": (1912, True),
            "1912-05-02": (1912, False),
            "": (None, False),
        }
        for raw, expected in cases.items():
            with self.subTest(raw=raw):
                self.assertEqual(ph._front_year({"дата": raw}), expected)

    def test_date_from_commons(self):
        cases = {
            "1860s": "~1860",
            "between 1890 and 1900": "1890-1900",
            "1890-1900": "1890-1900",
            "1911-05-02": "1911-05-02",
            "около 1900": "1900",
            "": "",
        }
        for raw, expected in cases.items():
            with self.subTest(raw=raw):
                self.assertEqual(ph._date_from_commons(raw), expected)

    def test_free_licenses_only(self):
        for license_name in ("Public domain", "CC0", "CC BY 4.0", "CC BY-SA 4.0",
                             "CC BY-SA 3.0", "PD-Russia"):
            with self.subTest(license=license_name):
                self.assertIsNotNone(ph.FREE_LICENSE_RE.match(license_name))
        for license_name in ("CC BY-NC 2.0", "CC BY-ND 4.0", "CC BY-NC-SA 4.0",
                             "Fair use", "", "All rights reserved"):
            with self.subTest(license=license_name):
                self.assertIsNone(ph.FREE_LICENSE_RE.match(license_name))

    def test_commons_known_key_normalizes_prefix_and_underscores(self):
        for raw in ("File:Tambov seminary.jpg", "Tambov_seminary.jpg",
                    " File:tambov_seminary.jpg ", "tambov seminary.jpg"):
            with self.subTest(raw=raw):
                self.assertEqual(ph._commons_key(raw), "tambov seminary.jpg")
        self.assertEqual(ph._commons_key(""), "")
        self.assertEqual(ph._commons_key(None), "")

    def test_commons_title_strips_noise(self):
        self.assertEqual(
            ph._commons_title("Tambov, Portrait of an unknown man "
                              "(1860s, Brovkin Kh.D, Goskatalog 66390225).jpg", {}),
            "Tambov, Portrait of an unknown man",
        )
        self.assertEqual(ph._commons_title("Земство_Тамбов_2.gif", {}), "Земство Тамбов 2")

    def test_site_path_like_quartz(self):
        self.assertEqual(ph._site_path("фотографии/файлы/F-0001.jpg"),
                         "фотографии/файлы/F-0001.jpg")
        self.assertEqual(ph._site_path("фотографии/файлы/имя с пробелом.jpg"),
                         "фотографии/файлы/имя-с-пробелом.jpg")


class PhotoAddTest(unittest.TestCase):
    """`tmb photo add` на временной копии дерева: карточка, файл, проверки, блоки, карта."""

    def setUp(self):
        from PIL import Image

        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.workspace = copy_workspace(Path(self._tmp.name))
        self.image = Path(self._tmp.name) / "скан.jpg"
        Image.new("RGB", (2400, 1600), (140, 150, 160)).save(self.image, "JPEG", quality=90)

    def _add(self, *extra: str) -> subprocess.CompletedProcess:
        return run_cli(
            self.workspace, "photo", "add", str(self.image),
            "--название", "Тестовый снимок", "--год", "1912",
            "--изображает", "Аптека Карла Гакена",
            "--точка", "Советская улица, 76",
            "--лицензия", "public domain",
            "--источник-фото", "Тестовый архив",
            *extra,
        )

    def _photo_files(self) -> list[Path]:
        folder = self.workspace / "данные" / "фотографии" / "файлы"
        return sorted(folder.glob("F-*.jpg")) if folder.exists() else []

    def test_add_creates_card_and_shrunk_file(self):
        before = len(self._photo_files())
        result = self._add()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        card = self.workspace / "данные" / "фотографии" / "Тестовый снимок (1912).md"
        self.assertTrue(card.exists(), "карточка не создана")
        text = card.read_text(encoding="utf-8")
        self.assertIn("id: F-", text)
        self.assertIn("файл: файлы/F-", text)
        self.assertIn("[[Аптека Карла Гакена]]", text)
        # источник заводится карточкой: ссылка в свойствах должна вести на существующую
        self.assertTrue((self.workspace / "данные" / "источники" / "Тестовый архив.md").exists())
        files = self._photo_files()
        self.assertEqual(len(files), before + 1, "рабочая копия файла не появилась")
        fresh = max(files, key=lambda p: p.stat().st_mtime)
        self.assertLessEqual(fresh.stat().st_size, ph.MAX_BYTES)
        self.assertLess(fresh.stat().st_size, self.image.stat().st_size,
                        "рабочая копия должна быть легче исходника")
        for command in ("validate", "links"):
            check = run_cli(self.workspace, command)
            self.assertEqual(check.returncode, 0, f"{command}: {check.stdout}{check.stderr}")

    def test_add_without_license_refused(self):
        result = run_cli(self.workspace, "photo", "add", str(self.image),
                         "--название", "Без лицензии", "--год", "1912")
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)

    def test_blocks_and_map_pick_up_photo(self):
        self.assertEqual(self._add().returncode, 0)
        blocks = run_cli(self.workspace, "photo", "blocks")
        self.assertEqual(blocks.returncode, 0, blocks.stdout + blocks.stderr)
        building = (self.workspace / "данные" / "здания" / "Аптека Карла Гакена.md").read_text(
            encoding="utf-8")
        self.assertIn("<!-- tmb:auto:фото -->", building)
        self.assertIn("[[Тестовый снимок (1912)]]", building)

        result = run_cli(self.workspace, "photo", "map")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        payload = (self.workspace / "site" / "static" / "tmb" / "photo-map.json")
        self.assertTrue(payload.exists(), "photo-map.json не записан")
        data = payload.read_text(encoding="utf-8")
        self.assertIn("Тестовый снимок (1912)", data)
        self.assertIn('"year": 1912', data)
        self.assertIn("фотографии/файлы/F-", data)


if __name__ == "__main__":
    unittest.main()

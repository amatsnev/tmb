#!/usr/bin/env python3
"""Сборка сайта: Quartz 4 + копирование статики.

Quartz живёт отдельно (`/opt/quartz`), чтобы не тащить его node_modules и
исходники в репозиторий вики. Содержимое сайта — дерево `данные/`.

  tmb site init    — скачать Quartz (если нет), поставить зависимости, поправить конфиг
  tmb site build   — пересобрать служебное и собрать статику в site/public/
  tmb site deploy  — выложить site/public/ в /var/www/tmb (nginx)
"""
from __future__ import annotations

import argparse
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import tmb_store as st  # noqa: E402

QUARTZ_DIR = Path("/opt/quartz")
PUBLIC = st.ROOT / "site" / "public"
DEPLOY_DIR = Path("/var/www/tmb")
QUARTZ_TARBALL = "https://codeload.github.com/jackyzha0/quartz/tar.gz/refs/heads/v4"

SITE_TITLE = "Вики по истории Тамбова"
SITE_URL = "192.168.155.31"
DEPLOY_PORT = 8090


def run(cmd: list[str], cwd: Path | None = None, check: bool = True) -> int:
    print("+", " ".join(cmd), f"(в {cwd})" if cwd else "")
    return subprocess.run(cmd, cwd=str(cwd) if cwd else None, check=check).returncode


def cmd_init(args) -> int:
    if not (QUARTZ_DIR / "package.json").exists():
        QUARTZ_DIR.mkdir(parents=True, exist_ok=True)
        print("скачиваю Quartz…")
        with urllib.request.urlopen(QUARTZ_TARBALL, timeout=600) as resp, \
                tempfile.TemporaryDirectory() as tmp:
            archive = Path(tmp) / "quartz.tar.gz"
            archive.write_bytes(resp.read())
            with tarfile.open(archive) as tar:
                members = tar.getmembers()
                root = members[0].name.split("/")[0]
                for member in members:
                    if not member.name.startswith(root + "/"):
                        continue
                    member.name = member.name[len(root) + 1:]
                    if not member.name:
                        continue
                    tar.extract(member, tmp, filter="data")
            src = Path(tmp)
            for item in src.iterdir():
                if item.name in ("quartz.tar.gz",):
                    continue
                target = QUARTZ_DIR / item.name
                if item.is_dir():
                    shutil.copytree(item, target, dirs_exist_ok=True)
                else:
                    shutil.copy2(item, target)
        print("Quartz скачан в", QUARTZ_DIR)
    if not (QUARTZ_DIR / "node_modules").exists():
        run(["npm", "install", "--no-audit", "--no-fund"], cwd=QUARTZ_DIR)
    apply_config()
    return 0


def apply_config() -> None:
    """Прописать в quartz.config.ts название, язык, адрес и игнор-паттерны."""
    path = QUARTZ_DIR / "quartz.config.ts"
    if not path.exists():
        print("нет quartz.config.ts — сначала `tmb site init`")
        return
    text = path.read_text(encoding="utf-8")
    replacements = [
        (r'pageTitle:\s*"[^"]*"', f'pageTitle: "{SITE_TITLE}"'),
        (r'pageTitleSuffix:\s*"[^"]*"', 'pageTitleSuffix: ""'),
        (r'locale:\s*"[^"]*"', 'locale: "ru-RU"'),
        (r'baseUrl:\s*"[^"]*"', f'baseUrl: "{SITE_URL}"'),
        (r'ignorePatterns:\s*\[[^\]]*\]',
         'ignorePatterns: ["private", "templates", ".obsidian", "raw", "node_modules"]'),
        (r'markdownLinkResolution:\s*"[^"]*"', 'markdownLinkResolution: "shortest"'),
    ]
    for pattern, repl in replacements:
        text, count = re.subn(pattern, repl, text, count=1)
        if not count:
            print(f"  предупреждение: не нашёл шаблон {pattern}")
    # OG-картинки тянут шрифты из сети и валят сборку без интернета — гасим.
    text = re.sub(r"^(\s*)Plugin\.CustomOgImages\(\),", r"\1// Plugin.CustomOgImages(),", text,
                  flags=re.M)
    path.write_text(text, encoding="utf-8")
    print("quartz.config.ts поправлен")


def cmd_build(args) -> int:
    if not (QUARTZ_DIR / "node_modules").exists():
        print("Quartz не установлен: `tmb site init`")
        return 1
    run([sys.executable, str(st.ROOT / "tools" / "tmb.py"), "gen"])
    if not (st.DATA / "index.md").exists():
        print("нет данные/index.md — главная страница сайта")
        return 1
    PUBLIC.mkdir(parents=True, exist_ok=True)
    code = run(["npx", "quartz", "build", "-d", str(st.DATA), "-o", str(PUBLIC)],
               cwd=QUARTZ_DIR, check=False)
    if code != 0:
        print("сборка Quartz завершилась с ошибкой:", code)
        return code
    pages = len(list(PUBLIC.rglob("*.html")))
    print(f"готово: {pages} HTML-страниц в {PUBLIC.relative_to(st.ROOT)}")
    return 0


NGINX_CONF = """server {{
    listen 80;
    listen [::]:80;
    listen {port};
    listen [::]:{port};
    server_name _;

    root {root};
    index index.html;

    location / {{
        try_files $uri $uri/ $uri.html =404;
    }}

    error_page 404 /404.html;
    location = /404.html {{
        internal;
    }}

    gzip on;
    gzip_types text/plain text/css application/javascript application/json image/svg+xml;

    location ~* \\.(css|js|woff2?|png|jpg|jpeg|svg|webp|ico)$ {{
        expires 7d;
        add_header Cache-Control "public";
    }}
}}
"""


def cmd_deploy(args) -> int:
    if not (PUBLIC / "index.html").exists():
        print("нет site/public/index.html — сначала `tmb site build`")
        return 1
    DEPLOY_DIR.parent.mkdir(parents=True, exist_ok=True)
    if DEPLOY_DIR.exists():
        shutil.rmtree(DEPLOY_DIR)
    shutil.copytree(PUBLIC, DEPLOY_DIR)
    conf_dir = Path("/etc/nginx/conf.d")
    conf_dir.mkdir(parents=True, exist_ok=True)
    conf = conf_dir / "tmb.conf"
    conf.write_text(NGINX_CONF.format(port=DEPLOY_PORT, root=DEPLOY_DIR), encoding="utf-8")
    print("nginx-конфиг:", conf)
    if run(["nginx", "-t"], check=False) != 0:
        print("nginx -t не прошёл, конфиг оставлен на месте — проверьте вывод выше")
        return 1
    run(["nginx", "-s", "reload"], check=False)
    print(f"сайт выложен: http://127.0.0.1:{DEPLOY_PORT}/")
    return 0


def cli(rest: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="tmb site")
    sub = parser.add_subparsers(dest="action", required=True)
    sub.add_parser("init").set_defaults(func=cmd_init)
    sub.add_parser("build").set_defaults(func=cmd_build)
    sub.add_parser("deploy").set_defaults(func=cmd_deploy)
    args = parser.parse_args(rest)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(cli(sys.argv[1:]))

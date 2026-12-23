#!/usr/bin/env python3
"""Сборка сайта: Quartz 4 + копирование статики.

Quartz живёт отдельно (`/opt/quartz`), чтобы не тащить его node_modules и
исходники в репозиторий вики. Содержимое сайта — дерево `данные/`.

  tmb site init    — скачать Quartz (если нет), поставить зависимости, поправить конфиг
  tmb site build   — пересобрать служебное и собрать статику в site/public/
  tmb site build --for-pages — то же + пометить версию ассетов и .nojekyll (для GitHub Pages)
  tmb site deploy  — выложить site/public/ в /var/www/tmb (nginx)

Переменные окружения (нужны для сборки в CI, где /opt недоступен на запись):

  TMB_QUARTZ_DIR — куда класть/откуда брать Quartz (по умолчанию /opt/quartz)
  TMB_QUARTZ_REF — что скачивать при `init`: ref/тег/коммит Quartz (по умолчанию refs/heads/v4)
  TMB_BASE_URL   — адрес сайта для quartz.config.ts (`amatsnev.github.io/tmb`), перекрывает
                   прописанный в репозитории при `sync` (локально остаётся 192.168.155.31)
"""
from __future__ import annotations

import argparse
import json
import os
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

QUARTZ_DIR = Path(os.environ.get("TMB_QUARTZ_DIR", "/opt/quartz"))
PUBLIC = st.ROOT / "site" / "public"
DEPLOY_DIR = Path("/var/www/tmb")
QUARTZ_REF = os.environ.get("TMB_QUARTZ_REF", "refs/heads/v4")
QUARTZ_TARBALL = f"https://codeload.github.com/jackyzha0/quartz/tar.gz/{QUARTZ_REF}"

DEPLOY_PORT = 8090

BASE_URL_RE = re.compile(r'(baseUrl:\s*")[^"]*(")')


def _set_base_url(path: Path, base_url: str) -> None:
    """Подменить baseUrl в разложенном quartz.config.ts (наш в репозитории не трогаем)."""
    text = path.read_text(encoding="utf-8")
    new, n = BASE_URL_RE.subn(lambda m: m.group(1) + base_url + m.group(2), text, count=1)
    if not n:
        print("  baseUrl: в quartz.config.ts не найден — оставлен как есть")
        return
    path.write_text(new, encoding="utf-8")
    print(f"  baseUrl: {base_url}")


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
    return cmd_sync(args)


QUARTZ_SRC = st.ROOT / "site" / "quartz"
SYNC_MANIFEST = QUARTZ_DIR / ".tmb-sync.json"


SEARCH_INLINE = QUARTZ_DIR / "quartz" / "components" / "scripts" / "search.inline.ts"
SEARCH_WS_OLD = "const isWhitespace = code === 32 || code === 9 || code === 10 || code === 13"
SEARCH_WS_NEW = r"const isWhitespace = !/[\p{L}\p{N}]/u.test(char)"


def _patch_search_encoder() -> bool:
    """Поиск Quartz: разделитель токенов — любой знак, кроме буквы и цифры.

    Вендорский `search.inline.ts` режет текст только по пробелам, поэтому
    `«Модерн»` в заголовках и тексте — один токен с кавычками, и запрос
    `модерн` (без ёлочек) его не находит. Меняем условие в энкодере: тогда
    кавычки, тире, скобки и точки становятся разделителями. Патч идемпотентен
    и применяется к расходному `/opt/quartz` при каждом `tmb site sync`.
    """
    if not SEARCH_INLINE.exists():
        print("  поиск: нет search.inline.ts — патч пропущен")
        return False
    text = SEARCH_INLINE.read_text(encoding="utf-8")
    if SEARCH_WS_NEW in text:
        return True
    if SEARCH_WS_OLD not in text:
        print("  поиск: шаблон энкодера не найден (новая версия Quartz?) — патч пропущен")
        return False
    SEARCH_INLINE.write_text(text.replace(SEARCH_WS_OLD, SEARCH_WS_NEW, 1), encoding="utf-8")
    print("  поиск: токены делятся по любым не-буквам/цифрам (запрос «модерн» находит «Модерн»)")
    return True


def cmd_sync(args=None) -> int:
    """Разложить наш слой (`site/quartz/`) в /opt/quartz.

    В репозитории — свои quartz.config.ts, quartz.layout.ts, пакет quartz/tmb/
    (компоненты, позже плагины) и site/static/ (наши ассеты: Leaflet и т. п.).
    /opt/quartz остаётся расходным: скачал заново — синхронизировал — собрал.
    Единственная правка чужого файла — патч токенизатора поиска при каждом sync
    (см. `_patch_search_encoder`): без неё запрос без кавычек не находит слова
    в «ёлочках» — «модерн» не находил «Модерн».
    """
    if not (QUARTZ_DIR / "package.json").exists():
        print("Quartz не установлен: `tmb site init`")
        return 1
    if not QUARTZ_SRC.exists():
        print("нет site/quartz/ в репозитории")
        return 1
    shutil.copy2(QUARTZ_SRC / "quartz.config.ts", QUARTZ_DIR / "quartz.config.ts")
    shutil.copy2(QUARTZ_SRC / "quartz.layout.ts", QUARTZ_DIR / "quartz.layout.ts")
    copied = ["quartz.config.ts", "quartz.layout.ts"]
    # Адрес сайта: в репозитории он локальный (192.168.155.31), в CI подменяется
    # на github.io/<репозиторий> — от baseUrl зависят sitemap, og:url и 404.
    base_url = os.environ.get("TMB_BASE_URL", "")
    if base_url:
        _set_base_url(QUARTZ_DIR / "quartz.config.ts", base_url)
    our_tmb = QUARTZ_SRC / "tmb"
    dst_tmb = QUARTZ_DIR / "quartz" / "tmb"
    if our_tmb.exists():
        if dst_tmb.exists():
            shutil.rmtree(dst_tmb)
        shutil.copytree(our_tmb, dst_tmb)
        copied += sorted(str(p.relative_to(our_tmb)) for p in our_tmb.rglob("*") if p.is_file())
    custom_scss = QUARTZ_SRC / "custom.scss"
    if custom_scss.exists():
        shutil.copy2(custom_scss, QUARTZ_DIR / "quartz" / "styles" / "custom.scss")
        copied.append("custom.scss")
    our_static = st.ROOT / "site" / "static"
    if our_static.exists():
        dst_static = QUARTZ_DIR / "quartz" / "static"
        dst_static.mkdir(parents=True, exist_ok=True)
        shutil.copytree(our_static, dst_static, dirs_exist_ok=True)
        copied += sorted("static/" + str(p.relative_to(our_static))
                         for p in our_static.rglob("*") if p.is_file())
    if _patch_search_encoder():
        copied.append("patched:quartz/components/scripts/search.inline.ts")
    SYNC_MANIFEST.write_text(json.dumps({
        "source": str(QUARTZ_SRC),
        "files": copied,
        "synced": st.today(),
    }, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"tmb site sync: разложено файлов {len(copied)} → {QUARTZ_DIR}")
    for name in copied:
        print("  ", name)
    return 0


def cmd_build(args) -> int:
    if not (QUARTZ_DIR / "node_modules").exists():
        print("Quartz не установлен: `tmb site init`")
        return 1
    run([sys.executable, str(st.ROOT / "tools" / "tmb.py"), "gen"])
    # gen пишет и генерируемую статику (site/static/tmb/photo-map.json): без sync
    # она не попадёт в /opt/quartz и, значит, не окажется в сборке.
    cmd_sync(args)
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
    if getattr(args, "for_pages", False):
        # GitHub Pages: .nojekyll — иначе Jekyll не отдаёт пути, начинающиеся с «_»;
        # версия ассетов — чтобы давно открытая вкладка подхватила новый бандл.
        (PUBLIC / ".nojekyll").write_text("", encoding="utf-8")
        print(f"версия ассетов: {_version_assets(PUBLIC)}")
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
        add_header Cache-Control "no-cache";
    }}

    error_page 404 /404.html;
    location = /404.html {{
        internal;
    }}

    gzip on;
    gzip_types text/plain text/css application/javascript application/json image/svg+xml;

    # У index.css / index.js в имени нет хеша: длинный кэш после пересборки
    # оставлял бы у читателя старые стили и скрипты — пусть браузер сверяется по ETag.
    location ~* \\.(css|js)$ {{
        add_header Cache-Control "no-cache";
    }}

    location ~* \\.(woff2?|png|jpg|jpeg|svg|webp|ico)$ {{
        expires 7d;
        add_header Cache-Control "public";
    }}
}}
"""


ASSET_VER_RE = re.compile(r'(href|src)="([^"]*?)(index\.css|prescript\.js|postscript\.js)"')
BUILD_META_RE = re.compile(r'<meta name="tmb-build" content="[^"]*"\s*/?>')


def _version_assets(dep: Path) -> int:
    """Дописать ?v=<хеш сборки> к index.css и скриптам Quartz и мету сборки.

    У этих файлов нет хеша в имени, а браузеры держат их в кеше — после пересборки
    могла оставаться старая версия стилей/скриптов. Хеш меняется при любой правке
    ассетов, поэтому новая сборка сама «пробивает» кеш. Туда же в <head> кладётся
    `<meta name="tmb-build" content="…">`: открытая вкладка Quartz-SPA держит
    старый postscript.js при переходах, и наш `build-guard.ts` по этой мете
    перезагружает её, когда хеш не совпал со скриптом в памяти.
    Возвращает число страниц.
    """
    import hashlib

    hashes = []
    for name in ("index.css", "prescript.js", "postscript.js"):
        path = dep / name
        if path.exists():
            hashes.append(hashlib.md5(path.read_bytes()).hexdigest())
    build_id = hashlib.md5("".join(hashes).encode()).hexdigest()[:8] if hashes else ""
    if not build_id:
        return 0
    patched = 0
    for html in dep.rglob("*.html"):
        text = html.read_text(encoding="utf-8")
        new = ASSET_VER_RE.sub(lambda m: f'{m.group(1)}="{m.group(2)}{m.group(3)}?v={build_id}"', text)
        meta = f'<meta name="tmb-build" content="{build_id}">'
        if BUILD_META_RE.search(new):
            new = BUILD_META_RE.sub(meta, new, count=1)
        elif "<head>" in new:
            new = new.replace("<head>", "<head>" + meta, 1)
        if new != text:
            html.write_text(new, encoding="utf-8")
            patched += 1
    print(f"ассеты помечены версией {build_id}: страниц {patched}")
    return patched


def cmd_deploy(args) -> int:
    if not (PUBLIC / "index.html").exists():
        print("нет site/public/index.html — сначала `tmb site build`")
        return 1
    DEPLOY_DIR.parent.mkdir(parents=True, exist_ok=True)
    # Атомарно: сначала полная копия и версионирование в соседнем каталоге,
    # и только потом подмена. Иначе сбой копирования (или параллельная сборка,
    # чистка site/public) оставлял бы живой сайт удалённым.
    staging = DEPLOY_DIR.with_name(DEPLOY_DIR.name + ".new")
    if staging.exists():
        shutil.rmtree(staging)
    shutil.copytree(PUBLIC, staging)
    _version_assets(staging)
    old = DEPLOY_DIR.with_name(DEPLOY_DIR.name + ".old")
    if old.exists():
        shutil.rmtree(old)
    if DEPLOY_DIR.exists():
        DEPLOY_DIR.rename(old)
    staging.rename(DEPLOY_DIR)
    if old.exists():
        shutil.rmtree(old)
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
    sub.add_parser("sync").set_defaults(func=cmd_sync)
    p_build = sub.add_parser("build")
    p_build.add_argument("--for-pages", action="store_true",
                         help="добавить .nojekyll и версию ассетов — сборка для GitHub Pages")
    p_build.set_defaults(func=cmd_build)
    sub.add_parser("deploy").set_defaults(func=cmd_deploy)
    args = parser.parse_args(rest)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(cli(sys.argv[1:]))

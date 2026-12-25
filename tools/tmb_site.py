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

POPOVER_INLINE = QUARTZ_DIR / "quartz" / "components" / "scripts" / "popover.inline.ts"


def _write_if_changed(path: Path, text: str) -> bool:
    """Записать файл, только если текст действительно изменился."""
    if path.read_text(encoding="utf-8") == text:
        return False
    path.write_text(text, encoding="utf-8")
    return True


def _replace_all(text: str, pairs: list[tuple[str, str]]) -> str | None:
    """Заменить все пары «было → стало»; None, если хоть одного шаблона нет."""
    for old, new in pairs:
        if old not in text:
            return None
        text = text.replace(old, new, 1)
    return text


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


# --- поиск: ленивый индекс ---------------------------------------------------
#
# Вендорский `search.inline.ts` в конце `setupSearch` делает `await fillDocument(data)`:
# FlexSearch-индекс по всем 1399 документам (1,3 МБ поля `content`) строится на
# КАЖДОЙ загрузке страницы — в замере это ~2,6 с процессорного времени в Node,
# на телефоне в разы больше, даже если поиск никто не открывал. Переносим
# `fillDocument` на первое открытие поиска (`showSearch` / первая буква в поле).

SEARCH_LAZY_MARK = "function ensureIndex(): Promise<void> {"
SEARCH_LAZY_ANCHOR = "let indexPopulated = false\nasync function fillDocument(data: ContentIndex) {"
SEARCH_LAZY_BLOCK = """let indexPopulated = false
// tmb: индекс строится не на каждой загрузке страницы, а при первом открытии
// поиска (см. ensureIndex): это секунды работы на телефоне
let searchData: ContentIndex | null = null
let indexBuild: Promise<void> | null = null
async function ensureIndex(): Promise<void> {
  if (indexPopulated) return
  if (!indexBuild && searchData) {
    const data = searchData
    indexBuild = (async () => {
      await prepareSearchData(data)
      await fillDocument(data)
    })()
  }
  if (indexBuild) await indexBuild
}
async function prepareSearchData(data: ContentIndex): Promise<void> {
  // tmb: хук для _patch_search_texts (тексты карточек из searchContent.json)
}
async function fillDocument(data: ContentIndex) {"""


def _patch_search_lazy_index(path: Path | None = None) -> bool:
    """Поиск: FlexSearch-индекс строится при первом открытии поиска, а не на загрузке.

    Идемпотентно; если шаблон в новой версии Quartz не найден — предупреждение и
    файл не трогаем (сборка идёт дальше, просто без ускорения).
    """
    path = path or SEARCH_INLINE
    if not path.exists():
        print("  поиск: нет search.inline.ts — патч ленивого индекса пропущен")
        return False
    text = path.read_text(encoding="utf-8")
    if SEARCH_LAZY_MARK in text:
        return True
    new = _replace_all(text, [
        (SEARCH_LAZY_ANCHOR, SEARCH_LAZY_BLOCK),
        (
            "  registerEscapeHandler(container, hideSearch)\n  await fillDocument(data)\n}",
            "  registerEscapeHandler(container, hideSearch)\n  searchData = data\n}",
        ),
        (
            '    container.classList.add("active")\n    searchBar.focus()\n  }',
            '    container.classList.add("active")\n    searchBar.focus()\n    void ensureIndex()\n  }',
        ),
        (
            '  async function onType(e: HTMLElementEventMap["input"]) {\n    if (!searchLayout || !index) return',
            '  async function onType(e: HTMLElementEventMap["input"]) {\n    if (!searchLayout || !index) return\n    await ensureIndex()',
        ),
    ])
    if new is None:
        print("  поиск: шаблон для ленивого индекса не найден (новая версия Quartz?) — патч пропущен")
        return False
    path.write_text(new, encoding="utf-8")
    print("  поиск: FlexSearch-индекс строится при первом открытии поиска, а не на каждой странице")
    return True


# --- поиск: тексты карточек отдельно от индекса -------------------------------
#
# `static/contentIndex.json` — 3,4 МБ (534 КБ gzip), из них 1,3 МБ — поле
# `content` (текст карточек), нужное только поиску. `_split_content_index` в
# `cmd_build` выносит тексты в `static/searchContent.json`; граф, проводник и
# переходы по ссылкам читают лёгкий индекс (1,17 МБ / 115 КБ gzip). Здесь —
# подкачка текстов в ленивом `ensureIndex` до построения индекса.

SEARCH_TEXTS_MARK = '"/static/searchContent.json" + (build'
SEARCH_TEXTS_HOOK = (
    "async function prepareSearchData(data: ContentIndex): Promise<void> {\n"
    "  // tmb: хук для _patch_search_texts (тексты карточек из searchContent.json)\n"
    "}"
)
SEARCH_TEXTS_OLD_URL = '    const url = pathToRoot(getFullSlug(window)) + "/static/searchContent.json"'
SEARCH_TEXTS_NEW_URL = """    // версия сборки (?v=) — чтобы после пересборки не читался старый файл из кеша
    const build = document.querySelector('meta[name="tmb-build"]')?.getAttribute("content") || ""
    const url = pathToRoot(getFullSlug(window)) + "/static/searchContent.json" + (build ? "?v=" + build : "")"""
SEARCH_TEXTS_IMPL = """let searchTextsLoaded = false
async function prepareSearchData(data: ContentIndex): Promise<void> {
  // tmb: тексты карточек лежат отдельно (static/searchContent.json) и читаются
  // один раз — когда поиск реально открыли
  if (searchTextsLoaded) return
  searchTextsLoaded = true
  try {
""" + SEARCH_TEXTS_NEW_URL + """
    const resp = await fetch(url)
    if (!resp.ok) return
    const texts = (await resp.json()) as Record<string, string>
    for (const [slug, content] of Object.entries(texts)) {
      const item = data[slug as FullSlug]
      if (item) item.content = content
    }
  } catch (err) {
    console.warn("[tmb] searchContent.json не прочитан:", err)
  }
}"""


def _patch_search_texts(path: Path | None = None) -> bool:
    """Поиск: тексты карточек подкачиваются из static/searchContent.json.

    Нужен вместе с `_split_content_index` (cmd_build): без поля `content` в
    contentIndex.json поиск по словам не нашёл бы ничего, пока тексты не
    прочитаны. Патч идемпотентен и зависит от `_patch_search_lazy_index` —
    вставляет реализацию в его хук `prepareSearchData`.
    """
    path = path or SEARCH_INLINE
    if not path.exists():
        print("  поиск: нет search.inline.ts — патч текстов пропущен")
        return False
    text = path.read_text(encoding="utf-8")
    if SEARCH_TEXTS_MARK in text:
        return True
    if SEARCH_TEXTS_OLD_URL in text:
        # уже пропатчено раньше, но без ?v= — обновляем строку с URL
        path.write_text(text.replace(SEARCH_TEXTS_OLD_URL, SEARCH_TEXTS_NEW_URL, 1),
                        encoding="utf-8")
        print("  поиск: searchContent.json читается с ?v=<хеш сборки>")
        return True
    new = _replace_all(text, [
        (
            'import { FullSlug, normalizeRelativeURLs, resolveRelative } from "../../util/path"',
            'import { FullSlug, getFullSlug, normalizeRelativeURLs, pathToRoot, resolveRelative } from "../../util/path"',
        ),
        (SEARCH_TEXTS_HOOK, SEARCH_TEXTS_IMPL),
        ("        content: fileData.content,", '        content: fileData.content ?? "",'),
    ])
    if new is None:
        print("  поиск: хук prepareSearchData не найден — патч текстов пропущен")
        return False
    path.write_text(new, encoding="utf-8")
    print("  поиск: тексты карточек читаются из static/searchContent.json при первом поиске")
    return True


# --- попапы: делегирование ----------------------------------------------------
#
# Вендорский `popover.inline.ts` на каждом `nav` вешает по два слушателя
# (`mouseenter`/`mouseleave`) на КАЖДУЮ `a.internal` — на «Каталоге» это 1431
# ссылка и 2882 слушателя. Заменяем на два слушателя документа: `closest("a.internal")`
# ищет ссылку под курсором.
#
# Версия 2: класс `active-popover` снимается по факту ухода курсора со ссылки
# или с попапа, а не по сверке с `activeAnchor`. `showPopover()` перед показом
# сам зовёт `clearActivePopover()`, который обнуляет `activeAnchor`, поэтому
# условие `activeAnchor === link` не выполнялось никогда и попап залипал на
# экране до наведения на следующую ссылку (замер: курсор уведён на боковую
# колонку, а `.popover.active-popover` виден и через 2,5 с). Заодно ссылки
# внутри попапа (в «Каталог — Персоны» их 539) больше не открывают свой попап:
# до делегирования содержимое попапа создавалось после `nav` и слушателей не
# получало.

POPOVER_MARK = "tmb-popover-v2"
POPOVER_OLD = """document.addEventListener("nav", () => {
  const links = [...document.querySelectorAll("a.internal")] as HTMLAnchorElement[]
  for (const link of links) {
    link.addEventListener("mouseenter", mouseEnterHandler)
    link.addEventListener("mouseleave", clearActivePopover)
    window.addCleanup(() => {
      link.removeEventListener("mouseenter", mouseEnterHandler)
      link.removeEventListener("mouseleave", clearActivePopover)
    })
  }
})"""
POPOVER_DELEGATE_V1 = """// tmb: попапы через делегирование — два слушателя документа вместо пары на
// каждую внутреннюю ссылку (на «Каталоге» их 1431)
let popoverHandlersAttached = false
document.addEventListener("nav", () => {
  if (popoverHandlersAttached) return
  popoverHandlersAttached = true
  document.addEventListener("mouseover", (ev) => {
    const link = (ev.target as Element | null)?.closest?.("a.internal") as HTMLAnchorElement | null
    if (!link || link === activeAnchor || link.dataset.noPopover === "true") return
    void mouseEnterHandler.call(link, ev)
  })
  document.addEventListener("mouseout", (ev) => {
    const link = (ev.target as Element | null)?.closest?.("a.internal") as HTMLAnchorElement | null
    if (!link) return
    const to = ev.relatedTarget as Node | null
    if (to && link.contains(to)) return
    if (activeAnchor === link) clearActivePopover()
  })
})"""
POPOVER_NEW = """// tmb-popover-v2
// tmb: попапы через делегирование — два слушателя документа вместо пары на
// каждую внутреннюю ссылку (на «Каталоге» их 1431).
// v2: active-popover снимается по уходу курсора со ссылки или с попапа и не
// сверяется с activeAnchor: showPopover() его обнуляет, и попап залипал.
let popoverHandlersAttached = false
document.addEventListener("nav", () => {
  if (popoverHandlersAttached) return
  popoverHandlersAttached = true
  const asElement = (node: EventTarget | null): Element | null =>
    node instanceof Element ? node : ((node as Node | null)?.parentElement ?? null)
  document.addEventListener("mouseover", (ev) => {
    const link = asElement(ev.target)?.closest("a.internal") as HTMLAnchorElement | null
    if (!link || link === activeAnchor || link.dataset.noPopover === "true") return
    // ссылки внутри попапа свой попап не открывают: до делегирования содержимое
    // попапа создавалось после nav и слушателей не получало
    if (link.closest(".popover")) return
    void mouseEnterHandler.call(link, ev)
  })
  document.addEventListener("mouseout", (ev) => {
    const from = asElement(ev.target)
    if (!from) return
    const leftLink = from.closest("a.internal")
    const leftPopover = from.closest(".popover")
    if (!leftLink && !leftPopover) return
    const to = asElement(ev.relatedTarget)
    if (to && (leftLink?.contains(to) || leftPopover?.contains(to))) return
    // курсор ушёл внутрь попапа — он остаётся виден, пока курсор на нём
    if (to?.closest(".popover")) return
    clearActivePopover()
  })
})"""


def _patch_popover_delegate(path: Path | None = None) -> bool:
    """Попапы: слушатели на document вместо пары на каждую `a.internal`.

    Понимает и вендорский блок, и прошлую версию патча (v1) — иначе фикс не
    доедет до уже пропатченного `/opt/quartz`.
    """
    path = path or POPOVER_INLINE
    if not path.exists():
        print("  попапы: нет popover.inline.ts — патч делегирования пропущен")
        return False
    text = path.read_text(encoding="utf-8")
    if POPOVER_MARK in text:
        return True
    for old in (POPOVER_OLD, POPOVER_DELEGATE_V1):
        if old in text:
            path.write_text(text.replace(old, POPOVER_NEW, 1), encoding="utf-8")
            print("  попапы: mouseover/mouseout на document; active-popover снимается "
                  "по уходу курсора со ссылки или с попапа")
            return True
    print("  попапы: шаблон обработчика не найден (новая версия Quartz?) — патч пропущен")
    return False


# --- граф связей: по кнопке и сон цикла кадров --------------------------------
#
# Вендорский `graph.inline.ts` на каждом `nav` сразу строит pixi-приложение
# (WebGL), запускает d3-симуляцию и крутит `requestAnimationFrame(animate)` с
# `app.renderer.render(stage)` в каждом кадре — бесконечно, даже когда граф
# давно устоялся и вкладка просто открыта. В замере (headless без GPU) это
# ~1 с скрипта и ~8 с задач главного потока на обычной карточке; подписи узлов
# рисуются как Text с resolution = devicePixelRatio * 4.
#
# Патч делает две вещи:
#   1) локальный граф не строится сам: вместо холста в блоке — кнопка
#      «Показать граф связей» (класс `tmb-graph-show`, стиль — в custom.scss),
#      pixi/WebGL и d3 поднимаются по клику;
#   2) цикл кадров спит, пока не идёт симуляция (alpha > alphaMin) и с
#      последнего движения не прошло 400 мс; просыпается на наведение
#      (renderPixiFromD3), перетаскивание (dragstarted) и зум.

GRAPH_INLINE = QUARTZ_DIR / "quartz" / "components" / "scripts" / "graph.inline.ts"
GRAPH_LAZY_MARK = "tmb-graph-show"
GRAPH_LOCAL_BLOCK_OLD = """  await renderLocalGraph()
  const handleThemeChange = () => {
    void renderLocalGraph()
  }"""
GRAPH_LOCAL_BLOCK_CLICK = """  // tmb: локальный граф рисуется по кнопке «Показать граф»: pixi/WebGL и
  // симуляция d3 на каждой странице — ~1 с скрипта и постоянный цикл кадров
  let localGraphDrawn = false
  async function drawLocalGraph() {
    localGraphDrawn = true
    await renderLocalGraph()
  }
  for (const container of document.getElementsByClassName("graph-container")) {
    const holder = container as HTMLElement
    const button = document.createElement("button")
    button.type = "button"
    button.className = "tmb-graph-show"
    button.textContent = "Показать граф связей"
    button.addEventListener("click", () => {
      button.remove()
      void drawLocalGraph()
    })
    holder.appendChild(button)
  }

  const handleThemeChange = () => {
    if (localGraphDrawn) void renderLocalGraph()
  }"""
# Что было вставлено прошлой версией патча (рендер по видимости) — такие файлы
# обновляем на кнопку, чтобы `tmb site sync` работал и на уже пропатченном
# /opt/quartz.
GRAPH_LOCAL_BLOCK_VISIBLE = """  // tmb: локальный граф рисуется, только когда его блок подъезжает к экрану:
  // pixi/WebGL и симуляция d3 на каждой странице — ~1 с скрипта и постоянный
  // цикл кадров; на телефоне граф и так уезжает под статью
  let localGraphDrawn = false
  const localGraphObserver = new IntersectionObserver(
    (entries) => {
      if (!entries.some((entry) => entry.isIntersecting)) return
      localGraphObserver.disconnect()
      localGraphDrawn = true
      void renderLocalGraph()
    },
    { rootMargin: "200px 0px" },
  )
  for (const container of document.getElementsByClassName("graph-container")) {
    localGraphObserver.observe(container)
  }
  window.addCleanup(() => localGraphObserver.disconnect())

  const handleThemeChange = () => {
    if (localGraphDrawn) void renderLocalGraph()
  }"""
GRAPH_LAZY_PAIRS = [
    (
        "  function renderPixiFromD3() {\n    renderNodes()\n    renderLinks()\n    renderLabels()\n  }",
        "  function renderPixiFromD3() {\n    renderNodes()\n    renderLinks()\n    renderLabels()\n    wake()\n  }",
    ),
    (
        '        .on("start", function dragstarted(event) {\n          if (!event.active) simulation.alphaTarget(1).restart()',
        '        .on("start", function dragstarted(event) {\n          wake()\n          if (!event.active) simulation.alphaTarget(1).restart()',
    ),
    (
        "            if (!activeNodes.includes(label)) {\n              label.alpha = scaleOpacity\n            }\n          }\n        }),",
        "            if (!activeNodes.includes(label)) {\n              label.alpha = scaleOpacity\n            }\n          }\n          wake()\n        }),",
    ),
    (
        "  let stopAnimation = false\n  function animate(time: number) {\n    if (stopAnimation) return",
        """  let stopAnimation = false
  // tmb: цикл кадров рисует, только пока идёт симуляция или недавно было
  // движение (наведение, перетаскивание, зум); когда всё устоялось — спит
  let awakeUntil = 0
  let frameRequested = false
  function scheduleFrame() {
    if (stopAnimation || frameRequested) return
    frameRequested = true
    requestAnimationFrame(animate)
  }
  function wake(ms = 400) {
    awakeUntil = Math.max(awakeUntil, performance.now() + ms)
    scheduleFrame()
  }
  function animate(time: number) {
    frameRequested = false
    if (stopAnimation) return""",
    ),
    (
        "    tweens.forEach((t) => t.update(time))\n    app.renderer.render(stage)\n    requestAnimationFrame(animate)\n  }\n\n  requestAnimationFrame(animate)\n  return () => {",
        """    tweens.forEach((t) => t.update(time))
    app.renderer.render(stage)
    if (simulation.alpha() > simulation.alphaMin() || performance.now() < awakeUntil) {
      scheduleFrame()
    }
  }

  wake()
  return () => {""",
    ),
    (GRAPH_LOCAL_BLOCK_OLD, GRAPH_LOCAL_BLOCK_CLICK),
]


def _patch_graph_lazy(path: Path | None = None) -> bool:
    """Граф связей: локальный — по кнопке «Показать граф», цикл кадров спит.

    Идемпотентно; все шесть якорей вендорского `graph.inline.ts` должны найтись,
    иначе — предупреждение, файл не трогаем (сборка идёт дальше как была).
    """
    path = path or GRAPH_INLINE
    if not path.exists():
        print("  граф: нет graph.inline.ts — патч пропущен")
        return False
    text = path.read_text(encoding="utf-8")
    if GRAPH_LAZY_MARK in text:
        return True
    if GRAPH_LOCAL_BLOCK_VISIBLE in text:
        # уже пропатчено прошлой версией (рендер по видимости) — меняем на кнопку
        path.write_text(text.replace(GRAPH_LOCAL_BLOCK_VISIBLE, GRAPH_LOCAL_BLOCK_CLICK, 1),
                        encoding="utf-8")
        print("  граф: локальный граф теперь рисуется по кнопке «Показать граф связей»")
        return True
    new = _replace_all(text, GRAPH_LAZY_PAIRS)
    if new is None:
        print("  граф: шаблон graph.inline.ts не найден (новая версия Quartz?) — патч пропущен")
        return False
    path.write_text(new, encoding="utf-8")
    print("  граф: локальный граф рисуется по кнопке «Показать граф связей», цикл кадров спит после симуляции")
    return True


def cmd_sync(args=None) -> int:
    """Разложить наш слой (`site/quartz/`) в /opt/quartz.

    В репозитории — свои quartz.config.ts, quartz.layout.ts, пакет quartz/tmb/
    (компоненты, позже плагины) и site/static/ (наши ассеты: Leaflet и т. п.).
    /opt/quartz остаётся расходным: скачал заново — синхронизировал — собрал.
    Чужие файлы правятся только патчами при каждом sync (все — идемпотентны и
    при отсутствии шаблона печатают предупреждение):
      `_patch_search_encoder`      — токенизатор поиска: «модерн» находит «Модерн»;
      `_patch_search_lazy_index`   — FlexSearch строится при первом открытии поиска;
      `_patch_search_texts`        — тексты карточек из static/searchContent.json;
      `_patch_popover_delegate`    — попапы через mouseover/mouseout на document,
                                     `active-popover` снимается по уходу курсора
                                     со ссылки или с попапа;
      `_patch_graph_lazy`          — граф по кнопке «Показать граф», цикл кадров спит.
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
    if _patch_search_lazy_index():
        copied.append("patched:quartz/components/scripts/search.inline.ts (ленивый индекс)")
    if _patch_search_texts():
        copied.append("patched:quartz/components/scripts/search.inline.ts (тексты из searchContent.json)")
    if _patch_popover_delegate():
        copied.append("patched:quartz/components/scripts/popover.inline.ts (делегирование)")
    if _patch_graph_lazy():
        copied.append("patched:quartz/components/scripts/graph.inline.ts (ленивый рендер и сон)")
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
    # Тексты карточек — отдельным файлом: в contentIndex.json они нужны только
    # поиску, а грузится он на каждой странице (534 КБ gzip → 115 КБ gzip).
    _split_content_index(PUBLIC)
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
# `static/contentIndex.json` стоит не в атрибуте, а в инлайновом скрипте
# (`const fetchData = fetch("../static/contentIndex.json")`), поэтому отдельной
# регуляркой: дописываем к нему тот же ?v=<хеш сборки>.
CONTENT_INDEX_URL_RE = re.compile(r'(static/contentIndex\.json)(\?v=[0-9a-f]{8})?')
BUILD_META_RE = re.compile(r'<meta name="tmb-build" content="[^"]*"\s*/?>')

CONTENT_INDEX_NAME = "contentIndex.json"
SEARCH_CONTENT_NAME = "searchContent.json"


def _split_content_index(dep: Path) -> int:
    """Вынести тексты карточек из static/contentIndex.json в searchContent.json.

    `contentIndex.json` (3,4 МБ / 534 КБ gzip) читается на каждой странице — им
    живут граф связей, проводник и попапы. Поле `content` (1,3 МБ, тексты всех
    карточек) нужно только полнотекстовому поиску. После `quartz build` тексты
    уезжают в `static/searchContent.json` (`{slug: content}`), его читает патч
    `_patch_search_texts`, когда поиск открыли; лёгкий индекс без них — 1,15 МБ
    / 112 КБ gzip — остаётся на месте `contentIndex.json`. `filePath` не трогаем:
    по нему `FileTrieNode` в проводнике строит дерево папок.
    Идемпотентно: повторный вызов на уже разделённом файле ничего не меняет.
    Возвращает число карточек, у которых текст вынесен.
    """
    index_path = dep / "static" / CONTENT_INDEX_NAME
    if not index_path.exists():
        print(f"  индекс: нет static/{CONTENT_INDEX_NAME} — деление пропущено")
        return 0
    try:
        data = json.loads(index_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as err:
        print(f"  индекс: {CONTENT_INDEX_NAME} не разобран — деление пропущено:", err)
        return 0
    if not isinstance(data, dict) or not data:
        print(f"  индекс: {CONTENT_INDEX_NAME} пуст — деление пропущено")
        return 0
    texts: dict[str, str] = {}
    for slug, item in data.items():
        if not isinstance(item, dict):
            continue
        content = item.pop("content", None)
        if isinstance(content, str):
            texts[slug] = content
    texts_path = dep / "static" / SEARCH_CONTENT_NAME
    if not texts and texts_path.exists():
        # файл уже разделён раньше — вторым проходом не затираем тексты
        return 0
    index_path.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")),
                          encoding="utf-8")
    texts_path.write_text(json.dumps(texts, ensure_ascii=False, separators=(",", ":")),
                          encoding="utf-8")
    print(f"  индекс: тексты {len(texts)} карточек → static/{SEARCH_CONTENT_NAME}, "
          f"static/{CONTENT_INDEX_NAME} {index_path.stat().st_size // 1024} КБ")
    return len(texts)


def _version_assets(dep: Path) -> int:
    """Дописать ?v=<хеш сборки> к index.css и скриптам Quartz и мету сборки.

    У этих файлов нет хеша в имени, а браузеры держат их в кеше — после пересборки
    могла оставаться старая версия стилей/скриптов. Хеш меняется при любой правке
    ассетов, поэтому новая сборка сама «пробивает» кеш. Туда же в <head> кладётся
    `<meta name="tmb-build" content="…">`: открытая вкладка Quartz-SPA держит
    старый postscript.js при переходах, и наш `build-guard.ts` по этой мете
    перезагружает её, когда хеш не совпал со скриптом в памяти.

    Туда же версионируется `static/contentIndex.json`: он лежит в инлайновом
    `fetch(...)` и без `?v=` держится в кеше (GitHub Pages отдаёт его с
    `max-age=600`) — после пересборки страница могла получить новый HTML со
    старым индексом. Его содержимое входит в хеш сборки, поэтому новый каталог
    даёт новый `?v=` и стилям, и скриптам.
    Возвращает число страниц.
    """
    import hashlib

    hashes = []
    for name in ("index.css", "prescript.js", "postscript.js"):
        path = dep / name
        if path.exists():
            hashes.append(hashlib.md5(path.read_bytes()).hexdigest())
    index_path = dep / "static" / CONTENT_INDEX_NAME
    if index_path.exists():
        hashes.append(hashlib.md5(index_path.read_bytes()).hexdigest())
    build_id = hashlib.md5("".join(hashes).encode()).hexdigest()[:8] if hashes else ""
    if not build_id:
        return 0
    patched = 0
    for html in dep.rglob("*.html"):
        text = html.read_text(encoding="utf-8")
        new = ASSET_VER_RE.sub(lambda m: f'{m.group(1)}="{m.group(2)}{m.group(3)}?v={build_id}"', text)
        new = CONTENT_INDEX_URL_RE.sub(lambda m: f"{m.group(1)}?v={build_id}", new)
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

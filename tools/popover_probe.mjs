#!/usr/bin/env node
// Проверка попапов-предпросмотра: попап должен гаснуть, когда курсор ушёл.
//
//   python3 -m http.server 8123 --directory site/public &
//   node tools/popover_probe.mjs http://127.0.0.1:8123/служебное/Каталог.html
//
// Проба наводит курсор на внутреннюю ссылку в тексте, ждёт попап, уводит
// курсор на участок без ссылок и попапов и смотрит, остался ли попап видимым.
// Регресс `activeAnchor === link` (залипший попап) ловится тут: в замере на
// «Каталоге» после ухода курсора оставались `active: 1, visible: 1`.
//
// Выход: 0 — попап погас; 1 — попап остался висеть; 2 — ошибка пробы.
import { spawn } from "node:child_process"
import { existsSync, mkdtempSync, rmSync } from "node:fs"
import { tmpdir } from "node:os"
import { join } from "node:path"

const argv = process.argv.slice(2)
const opt = (name, fallback) => {
  const i = argv.indexOf("--" + name)
  return i >= 0 && argv[i + 1] ? argv[i + 1] : fallback
}
const urls = argv.filter((a, i) => !a.startsWith("--") && argv[i - 1] !== "--chrome")
if (urls.length === 0) {
  console.error("usage: node tools/popover_probe.mjs <url>... [--chrome path]")
  process.exit(2)
}
const chromeBin =
  opt("chrome", "") ||
  process.env.CHROME ||
  ["chromium", "chromium-browser", "google-chrome", "/usr/bin/chromium"].find(
    (c) => existsSync(c) || c.includes("/"),
  )
if (!chromeBin) {
  console.error("не найден chromium: укажите --chrome /path/to/chromium")
  process.exit(2)
}

const sleep = (ms) => new Promise((r) => setTimeout(r, ms))
const port = 9400 + Math.floor(Math.random() * 400)
const profile = mkdtempSync(join(tmpdir(), "tmb-popover-"))
const chrome = spawn(
  chromeBin,
  [
    "--headless=new",
    "--no-sandbox",
    "--disable-gpu",
    "--mute-audio",
    "--window-size=1280,900",
    `--remote-debugging-port=${port}`,
    `--user-data-dir=${profile}`,
    "about:blank",
  ],
  { stdio: ["ignore", "ignore", "ignore"] },
)

async function waitChrome() {
  for (let i = 0; i < 80; i++) {
    try {
      const resp = await fetch(`http://127.0.0.1:${port}/json/version`)
      if (resp.ok) return
    } catch (e) {
      /* ещё не поднялся */
    }
    await sleep(250)
  }
  throw new Error("chromium не ответил на CDP")
}

class Tab {
  constructor(ws) {
    this.ws = ws
    this.id = 0
    this.pending = new Map()
    ws.addEventListener("message", (ev) => {
      const msg = JSON.parse(ev.data)
      if (msg.id && this.pending.has(msg.id)) {
        const { resolve, reject } = this.pending.get(msg.id)
        this.pending.delete(msg.id)
        msg.error ? reject(new Error(JSON.stringify(msg.error))) : resolve(msg.result)
      }
    })
  }
  send(method, params = {}) {
    const id = ++this.id
    return new Promise((resolve, reject) => {
      this.pending.set(id, { resolve, reject })
      this.ws.send(JSON.stringify({ id, method, params }))
    })
  }
  async ev(expression) {
    const res = await this.send("Runtime.evaluate", {
      expression,
      returnByValue: true,
      awaitPromise: true,
    })
    if (res.exceptionDetails) throw new Error(JSON.stringify(res.exceptionDetails))
    return res.result.value
  }
  move(x, y) {
    return this.send("Input.dispatchMouseEvent", {
      type: "mouseMoved",
      x,
      y,
      buttons: 0,
      pointerType: "mouse",
    })
  }
}

// попапы в DOM, из них «активные» (класс) и реально видимые (стиль)
const STATE = `(() => {
  const pops = [...document.querySelectorAll(".popover")]
  const visible = pops.filter((p) => {
    const s = getComputedStyle(p)
    return s.visibility !== "hidden" && +s.opacity > 0.5
  })
  return {
    popovers: pops.length,
    active: pops.filter((p) => p.classList.contains("active-popover")).length,
    visible: visible.length,
    hovered: pops.filter((p) => p.matches(":hover")).length,
  }
})()`

const PICK_LINK = `(() => {
  const cands = [...document.querySelectorAll("article a.internal")].filter((a) => {
    if (a.dataset.noPopover === "true") return false
    const r = a.getBoundingClientRect()
    return r.width > 8 && r.height > 8 && r.top > 80 && r.bottom < innerHeight - 80 &&
      r.left > 0 && r.right < innerWidth
  })
  if (!cands.length) return null
  const a = cands[0]
  const r = a.getBoundingClientRect()
  return { x: Math.round(r.left + r.width / 2), y: Math.round(r.top + r.height / 2), href: a.getAttribute("href") }
})()`

// точка вне ссылок и вне попапа — туда «уводим мышь»
const PICK_SPOT = `(() => {
  const pops = [...document.querySelectorAll(".popover")].filter((p) => p.classList.contains("active-popover"))
  const rects = pops.map((p) => p.getBoundingClientRect())
  for (let y = 100; y < innerHeight - 100; y += 20) {
    for (let x = 5; x < innerWidth - 5; x += 20) {
      const el = document.elementFromPoint(x, y)
      if (!el || el.closest("a.internal")) continue
      if (rects.some((r) => x >= r.left && x <= r.right && y >= r.top && y <= r.bottom)) continue
      return { x, y }
    }
  }
  return null
})()`

async function probe(url) {
  const resp = await fetch(`http://127.0.0.1:${port}/json/new?about:blank`, { method: "PUT" })
  if (!resp.ok) throw new Error("не открылась вкладка: " + resp.status)
  const target = await resp.json()
  const ws = new WebSocket(target.webSocketDebuggerUrl)
  await new Promise((resolve, reject) => {
    ws.addEventListener("open", resolve)
    ws.addEventListener("error", reject)
  })
  const tab = new Tab(ws)
  try {
    await tab.send("Page.enable")
    await tab.send("Runtime.enable")
    await tab.send("Page.navigate", { url })
    await sleep(5000)

    const link = await tab.ev(PICK_LINK)
    if (!link) throw new Error("на странице нет внутренней ссылки в окне")
    await tab.move(link.x, link.y)
    await sleep(1500)
    const shown = await tab.ev(STATE)

    const spot = await tab.ev(PICK_SPOT)
    if (!spot) throw new Error("не нашлась точка вне ссылок и попапа")
    await tab.move(spot.x, spot.y)
    await sleep(1000)
    const left = await tab.ev(STATE)
    await sleep(1500)
    const later = await tab.ev(STATE)

    const stuck = later.active > 0 || later.visible > 0 || later.hovered > 0
    return { url, link: link.href, shown, left, later, ok: !stuck }
  } finally {
    ws.close()
    await fetch(`http://127.0.0.1:${port}/json/close/${target.id}`).catch(() => {})
  }
}

let failed = false
try {
  await waitChrome()
  for (const url of urls) {
    const res = await probe(url)
    console.log(JSON.stringify(res))
    if (!res.ok) failed = true
  }
} catch (err) {
  console.error("проба не удалась:", err && err.message ? err.message : err)
  process.exitCode = 2
} finally {
  chrome.kill("SIGKILL")
  await sleep(300)
  rmSync(profile, { recursive: true, force: true })
}
process.exit(process.exitCode ?? (failed ? 1 : 0))

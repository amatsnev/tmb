#!/usr/bin/env node
// Замер «сколько стоит страница» — headless Chromium + CDP.
//
//   python3 tools/tmb.py site build
//   python3 -m http.server 8123 --directory site/public &
//   node tools/perf_probe.mjs http://127.0.0.1:8123/служебное/Каталог.html
//
// Каждая ссылка из аргументов открывается в своей вкладке, ждёт `--wait` секунд
// (по умолчанию 15) и на выходе получает строку JSON:
//
//   url        — адрес
//   script     — ScriptDuration, с: сколько процессорного времени заняли скрипты
//   task       — TaskDuration, с: сколько главный поток был занят задачами
//   layout     — LayoutDuration, с: расчёт вёрстки
//   nodes      — число DOM-узлов
//   listeners  — число зарегистрированных слушателей событий
//   heapMB     — занятая куча JS, МБ
//   fcpMs      — первая отрисовка контента, мс
//
// Машина без GPU (как в CI и на сервере) даёт завышенные абсолютные цифры —
// смотреть на них имеет смысл только в сравнении «до/после».
import { spawn } from "node:child_process"
import { existsSync, mkdtempSync, rmSync } from "node:fs"
import { tmpdir } from "node:os"
import { join } from "node:path"

const argv = process.argv.slice(2)
const opt = (name, fallback) => {
  const i = argv.indexOf("--" + name)
  return i >= 0 && argv[i + 1] ? argv[i + 1] : fallback
}
// аргументы опций (`--wait 15`, `--chrome /path`) — не адреса
const optionValues = new Set([opt("wait", ""), opt("chrome", "")].filter(Boolean))
const urls = argv.filter((a, i) => !a.startsWith("--") && !optionValues.has(a) && argv[i - 1] !== "--wait" && argv[i - 1] !== "--chrome")
if (urls.length === 0) {
  console.error("usage: node tools/perf_probe.mjs <url>... [--wait 15] [--chrome path]")
  process.exit(2)
}
const waitSeconds = Number(opt("wait", "15"))
const chromeBin =
  opt("chrome", "") ||
  process.env.CHROME ||
  ["chromium", "chromium-browser", "google-chrome", "/usr/bin/chromium"].find((c) =>
    existsSync(c) || c.includes("/"),
  )
if (!chromeBin) {
  console.error("не найден chromium: укажите --chrome /path/to/chromium")
  process.exit(2)
}

const sleep = (ms) => new Promise((r) => setTimeout(r, ms))
const port = 9300 + Math.floor(Math.random() * 400)
const profile = mkdtempSync(join(tmpdir(), "tmb-perf-"))
const chrome = spawn(
  chromeBin,
  [
    "--headless=new",
    "--no-sandbox",
    "--disable-gpu",
    "--hide-scrollbars",
    "--mute-audio",
    `--remote-debugging-port=${port}`,
    `--user-data-dir=${profile}`,
    "about:blank",
  ],
  { stdio: ["ignore", "ignore", "ignore"] },
)

async function waitChrome() {
  for (let i = 0; i < 60; i++) {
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
    this.events = []
    ws.addEventListener("message", (ev) => {
      const msg = JSON.parse(ev.data)
      if (msg.id && this.pending.has(msg.id)) {
        const { resolve, reject } = this.pending.get(msg.id)
        this.pending.delete(msg.id)
        msg.error ? reject(new Error(JSON.stringify(msg.error))) : resolve(msg.result)
      } else if (msg.method) {
        this.events.push(msg)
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
  async waitFor(method, timeoutMs) {
    const started = Date.now()
    while (Date.now() - started < timeoutMs) {
      const i = this.events.findIndex((e) => e.method === method)
      if (i >= 0) {
        const [ev] = this.events.splice(i, 1)
        return ev
      }
      await sleep(100)
    }
    return null
  }
}

async function open(url) {
  const resp = await fetch(`http://127.0.0.1:${port}/json/new?${encodeURIComponent(url)}`, {
    method: "PUT",
  })
  if (!resp.ok) throw new Error("не открылась вкладка: " + resp.status)
  const target = await resp.json()
  const ws = new WebSocket(target.webSocketDebuggerUrl)
  await new Promise((resolve, reject) => {
    ws.addEventListener("open", resolve)
    ws.addEventListener("error", reject)
  })
  const tab = new Tab(ws)
  await tab.send("Page.enable")
  await tab.send("Performance.enable")
  await tab.send("Runtime.enable")
  await tab.waitFor("Page.loadEventFired", 60000)
  await sleep(waitSeconds * 1000)
  const { metrics } = await tab.send("Performance.getMetrics")
  const pick = (name) => (metrics.find((m) => m.name === name) || {}).value || 0
  const probe = await tab.send("Runtime.evaluate", {
    returnByValue: true,
    expression: `JSON.stringify({
      nodes: document.getElementsByTagName("*").length,
      fcpMs: Math.round((performance.getEntriesByName("first-contentful-paint")[0] || {}).startTime || 0),
    })`,
  })
  const extra = JSON.parse(probe.result.value)
  ws.close()
  await fetch(`http://127.0.0.1:${port}/json/close/${target.id}`).catch(() => {})
  return {
    url,
    script: +pick("ScriptDuration").toFixed(2),
    task: +pick("TaskDuration").toFixed(2),
    layout: +pick("LayoutDuration").toFixed(2),
    nodes: extra.nodes,
    listeners: pick("JSEventListeners"),
    heapMB: Math.round(pick("JSHeapUsedSize") / 1048576),
    fcpMs: extra.fcpMs,
  }
}

try {
  await waitChrome()
  for (const url of urls) {
    const result = await open(url)
    console.log(JSON.stringify(result))
  }
} finally {
  chrome.kill("SIGKILL")
  await sleep(300)
  rmSync(profile, { recursive: true, force: true })
}
process.exit(0)

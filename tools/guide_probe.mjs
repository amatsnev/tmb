#!/usr/bin/env node
// Проверка страницы «Мобильный гид»: список объектов отрисован, карта поднялась,
// плеер по нажатию ▶ действительно играет.
//
//   python3 -m http.server 8124 --directory site/public &
//   node tools/guide_probe.mjs http://127.0.0.1:8124/служебное/Мобильный-гид.html
//
// Выход: 0 — всё на месте; 1 — что-то из проверок не прошло; 2 — ошибка пробы.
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
  console.error("usage: node tools/guide_probe.mjs <url>... [--chrome path]")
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
const port = 9800 + Math.floor(Math.random() * 200)
const profile = mkdtempSync(join(tmpdir(), "tmb-guide-"))
const chrome = spawn(
  chromeBin,
  [
    "--headless=new",
    "--no-sandbox",
    "--disable-gpu",
    "--mute-audio",
    "--autoplay-policy=no-user-gesture-required",
    "--window-size=390,844",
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
}

// Что должно быть на странице после отрисовки.
const STATE = `(() => {
  const items = [...document.querySelectorAll(".tmb-guide-item")]
  const audios = [...document.querySelectorAll(".tmb-guide-item audio")]
  const tiles = [...document.querySelectorAll(".tmb-guide-map img.leaflet-tile")]
  const loaded = tiles.filter((t) => t.complete && t.naturalWidth > 0)
  const pins = [...document.querySelectorAll(".tmb-guide-pin")]
  const first = items[0]
  return {
    items: items.length,
    players: audios.length,
    pins: pins.length,
    tiles: tiles.length,
    tilesLoaded: loaded.length,
    firstTitle: first ? first.querySelector(".tmb-guide-title")?.textContent?.trim() : "",
    firstSrc: audios[0] ? audios[0].getAttribute("src") : "",
    firstTime: first ? first.querySelector(".tmb-audio-time")?.textContent : "",
    hasNear: !!document.querySelector(".tmb-guide-near"),
    hasPlayAll: !!document.querySelector(".tmb-guide-playall"),
    count: document.querySelector(".tmb-guide-count")?.textContent || "",
    status: document.querySelector(".tmb-guide-status")?.textContent || "",
  }
})()`

// Нажать ▶ первого объекта и посмотреть, пошёл ли звук.
const PRESS_PLAY = `(async () => {
  const btn = document.querySelector(".tmb-guide-item .tmb-audio-btn")
  if (!btn) return { error: "нет кнопки ▶" }
  btn.click()
  await new Promise((r) => setTimeout(r, 2500))
  const audio = document.querySelector(".tmb-guide-item audio")
  const time = document.querySelector(".tmb-guide-item .tmb-audio-time")?.textContent
  return {
    paused: audio.paused,
    currentTime: Math.round(audio.currentTime * 10) / 10,
    duration: Math.round(audio.duration * 10) / 10,
    readyState: audio.readyState,
    error: audio.error ? audio.error.code : null,
    timeLabel: time,
    playing: document.querySelector(".tmb-audio.is-playing") !== null,
  }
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
    await sleep(6000)
    const state = await tab.ev(STATE)
    const play = await tab.ev(PRESS_PLAY)
    const ok =
      state.items > 0 &&
      state.players === state.items &&
      state.pins > 0 &&
      state.tilesLoaded > 0 &&
      play.paused === false &&
      play.currentTime > 0 &&
      play.error === null
    return { url, state, play, ok }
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
    console.log(JSON.stringify(res, null, 1))
    if (!res.ok) failed = true
  }
} catch (err) {
  console.error("проба не прошла:", err)
  process.exitCode = 2
} finally {
  chrome.kill()
  try {
    rmSync(profile, { recursive: true, force: true, maxRetries: 5, retryDelay: 200 })
  } catch (e) {
    /* профиль chromium мог ещё не отпустить файлы — каталог в /tmp, не беда */
  }
}
if (process.exitCode === undefined) process.exit(failed ? 1 : 0)

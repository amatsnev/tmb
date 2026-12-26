// Страница «Мобильный гид»: список объектов «Мобильного гида» с плеером
// у каждого, карта с номерами и «рядом со мной» по геолокации браузера.
//
// Данные — site/static/tmb/guide.json (`tmb gen`), звук —
// site/static/tmb/audio/gid-<код>.m4a (`tmb mobgid --audio`). Плееры те же,
// что на карточке (audioguide.inline.ts): после отрисовки списка посылаем
// событие `tmb:players`, и они оживают.

import { absUrl, loadLeaflet } from "./map-loader"
import { buildIndex, escapeHtml, linkHtml, loadIndex, titleToSlug } from "./map-links"

type GuideObject = {
  gid: number
  title: string
  addr?: string
  audio: string
  wav: string
  seconds?: number
  lat?: number
  lon?: number
  thumb?: string
}

const PLAY_ICON =
  `<svg class="tmb-audio-play-icon" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">` +
  `<path d="M8 5.5v13l11-6.5z"/></svg>`
const PAUSE_ICON =
  `<svg class="tmb-audio-pause-icon" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">` +
  `<rect x="7" y="5" width="3.6" height="14" rx="1.2"/>` +
  `<rect x="13.4" y="5" width="3.6" height="14" rx="1.2"/></svg>`

let map: any = null
let here: any = null
let markers = new Map<number, any>()

function fmt(sec: number): string {
  if (!Number.isFinite(sec) || sec <= 0) return ""
  const t = Math.round(sec)
  return `${Math.floor(t / 60)}:${String(t % 60).padStart(2, "0")}`
}

function fmtDistance(m: number): string {
  if (!Number.isFinite(m)) return ""
  if (m < 1000) return `${Math.round(m / 10) * 10} м`
  return `${(m / 1000).toFixed(1).replace(".", ",")} км`
}

// Расстояние по прямой между двумя точками (формула гаверсинуса), метры.
function distance(lat1: number, lon1: number, lat2: number, lon2: number): number {
  const R = 6371000
  const toRad = (d: number) => (d * Math.PI) / 180
  const dLat = toRad(lat2 - lat1)
  const dLon = toRad(lon2 - lon1)
  const a =
    Math.sin(dLat / 2) ** 2 +
    Math.cos(toRad(lat1)) * Math.cos(toRad(lat2)) * Math.sin(dLon / 2) ** 2
  return 2 * R * Math.asin(Math.sqrt(a))
}

async function loadGuide(assets: string): Promise<GuideObject[]> {
  const build =
    document.querySelector('meta[name="tmb-build"]')?.getAttribute("content") || ""
  const url = absUrl(assets + "guide.json") + (build ? `?v=${build}` : "")
  const resp = await fetch(url)
  if (!resp.ok) throw new Error(`guide.json: ${resp.status}`)
  const data = await resp.json()
  return Array.isArray(data?.objects) ? data.objects : []
}

function playerHtml(o: GuideObject, assetRoot: string): string {
  const dur = fmt(o.seconds || 0)
  const src = new URL(`static/tmb/audio/gid-${o.gid}.m4a`, assetRoot).href
  return (
    `<div class="tmb-audio" data-code="${o.gid}">` +
    `<button class="tmb-audio-btn" type="button" aria-label="Слушать: код ${o.gid}">` +
    `${PLAY_ICON}${PAUSE_ICON}</button>` +
    `<input class="tmb-audio-seek" type="range" min="0" max="1000" step="1" value="0"` +
    ` aria-label="Позиция звука">` +
    `<span class="tmb-audio-time">${dur || "0:00"}</span>` +
    `<audio class="tmb-audio-el" preload="none" src="${escapeHtml(src)}"></audio>` +
    `<a class="tmb-audio-fallback" href="${escapeHtml(o.wav)}" target="_blank" rel="noopener">` +
    `звук не открылся — послушать на сайте администрации</a>` +
    `</div>`
  )
}

function itemHtml(
  o: GuideObject,
  assetRoot: string,
  slugFor: (title: string) => string | null,
): string {
  const titleHtml = linkHtml(assetRoot, slugFor(o.title), o.title).replace(
    'class="internal"',
    'class="internal tmb-guide-title"',
  )
  const titleOnly = escapeHtml(o.title)
  const thumb = o.thumb
    ? `<img class="tmb-guide-thumb" loading="lazy" alt="" src="${escapeHtml(
        new URL(o.thumb, assetRoot).href,
      )}">`
    : `<span class="tmb-guide-thumb tmb-guide-thumb-empty"></span>`
  return (
    `<li class="tmb-guide-item" data-gid="${o.gid}"` +
    ` data-lat="${o.lat ?? ""}" data-lon="${o.lon ?? ""}">` +
    `<span class="tmb-guide-num">${o.gid}</span>` +
    thumb +
    `<div class="tmb-guide-body">` +
    (titleHtml.includes("<a ") ? titleHtml : `<span class="tmb-guide-title">${titleOnly}</span>`) +
    (o.addr ? `<div class="tmb-guide-addr">${escapeHtml(o.addr)}</div>` : "") +
    playerHtml(o, assetRoot) +
    `</div>` +
    `<span class="tmb-guide-dist"></span>` +
    `</li>`
  )
}

function initLeaflet(container: HTMLElement, o: { center: number[]; zoom: number }): void {
  const box = container.querySelector<HTMLElement>(".tmb-guide-map")
  if (!box) return
  const assets = container.dataset.assets || "/static/tmb/"
  loadLeaflet(assets + "leaflet/")
    .then((L: any) => {
      if (!box.isConnected) return
      map = L.map(box, { scrollWheelZoom: false, zoomControl: true }).setView(
        o.center,
        14,
      )
      L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
        maxZoom: 19,
        attribution: "© OpenStreetMap",
      }).addTo(map)
      (window as any).addCleanup?.(() => {
        try {
          map?.remove()
        } catch (e) {
          /* карта уже убрана */
        }
        map = null
        markers = []
      })
    })
    .catch((err: unknown) => console.warn("[tmb] карта гида не поднялась:", err))
}

function drawMarkers(container: HTMLElement, items: GuideObject[]): void {
  if (!map) return
  for (const marker of markers.values()) map.removeLayer(marker)
  markers.clear()
  const L = (window as any).L
  if (!L) return
  for (const o of items) {
    if (o.lat == null || o.lon == null) continue
    const marker = L.marker([o.lat, o.lon], {
      icon: L.divIcon({
        className: "tmb-guide-pin",
        html: `<span>${o.gid}</span>`,
        iconSize: [26, 26],
        iconAnchor: [13, 13],
      }),
      title: o.title,
    }).addTo(map)
    marker.on("click", () => focusItem(container, o.gid, true))
    markers.set(o.gid, marker)
  }
}

function focusItem(container: HTMLElement, gid: number, scroll: boolean): void {
  const item = container.querySelector<HTMLElement>(`.tmb-guide-item[data-gid="${gid}"]`)
  if (!item) return
  for (const el of Array.from(container.querySelectorAll(".tmb-guide-item.is-active"))) {
    el.classList.remove("is-active")
  }
  item.classList.add("is-active")
  if (scroll) item.scrollIntoView({ behavior: "smooth", block: "center" })
  const audio = item.querySelector<HTMLAudioElement>("audio")
  if (audio) void audio.play().catch(() => undefined)
}

function askLocation(
  container: HTMLElement,
  items: GuideObject[],
  status: HTMLElement,
): void {
  if (!("geolocation" in navigator)) {
    status.textContent = "Браузер не умеет определять местоположение."
    return
  }
  status.textContent = "Спрашиваю у телефона, где вы…"
  navigator.geolocation.getCurrentPosition(
    (pos) => {
      const { latitude, longitude } = pos.coords
      const list = container.querySelector<HTMLElement>(".tmb-guide-list")
      const rows = new Map<number, HTMLElement>()
      for (const row of Array.from(
        container.querySelectorAll<HTMLElement>(".tmb-guide-item"),
      )) {
        rows.set(Number(row.dataset.gid), row)
      }
      const withDist = items
        .map((o) => ({
          o,
          d: o.lat != null && o.lon != null ? distance(latitude, longitude, o.lat, o.lon) : Infinity,
        }))
        .sort((a, b) => a.d - b.d)
      if (list) {
        for (const { o, d } of withDist) {
          const row = rows.get(o.gid)
          if (!row) continue
          row.querySelector(".tmb-guide-dist")!.textContent = fmtDistance(d)
          row.dataset.dist = String(Math.round(d))
          list.appendChild(row)
        }
      }
      const near = withDist[0]
      status.textContent = near
        ? `Ближайший объект — «${near.o.title}», ${fmtDistance(near.d)} по прямой.`
        : "Объекты поблизости не найдены."
      const L = (window as any).L
      if (map && L) {
        if (here) map.removeLayer(here)
        here = L.circleMarker([latitude, longitude], {
          radius: 7,
          color: "#1f7a3d",
          weight: 2,
          fillColor: "#1f7a3d",
          fillOpacity: 0.5,
        })
          .addTo(map)
          .bindPopup("Вы здесь")
        const points: [number, number][] = [[latitude, longitude]]
        for (const o of items) {
          if (o.lat != null && o.lon != null) points.push([o.lat, o.lon])
        }
        map.fitBounds(points, { padding: [30, 30] })
      }
    },
    (err) => {
      status.textContent =
        err.code === 1
          ? "Без разрешения на геолокацию «Рядом со мной» не работает — включите доступ к местоположению в браузере."
          : "Не получилось узнать, где вы. Попробуйте ещё раз на улице или по мобильной сети."
    },
    { enableHighAccuracy: true, timeout: 15000, maximumAge: 60000 },
  )
}

function setupPlayAll(container: HTMLElement): void {
  const btn = container.querySelector<HTMLButtonElement>(".tmb-guide-playall")
  btn?.addEventListener("click", () => {
    const players = Array.from(container.querySelectorAll<HTMLElement>(".tmb-audio"))
    players.forEach((p, i) => {
      p.dataset.autonext = i + 1 < players.length ? "1" : ""
    })
    players[0]?.querySelector<HTMLButtonElement>(".tmb-audio-btn")?.click()
  })
}

function highlightPlaying(container: HTMLElement): void {
  // `play` не всплывает — ловим на фазе перехвата.
  container.addEventListener(
    "play",
    (ev) => {
      const audio = ev.target as HTMLElement | null
      const row = audio?.closest?.(".tmb-audio")?.closest<HTMLElement>(".tmb-guide-item")
      if (!row) return
      for (const el of Array.from(container.querySelectorAll(".tmb-guide-item.is-active"))) {
        el.classList.remove("is-active")
      }
      row.classList.add("is-active")
      const gid = Number(row.dataset.gid)
      const marker = markers.get(gid)
      if (marker && map) map.panTo(marker.getLatLng())
    },
    true,
  )
}

async function initGuide(): Promise<void> {
  const container = document.querySelector<HTMLElement>(".tmb-guide")
  if (!container || container.dataset.ready === "1") return
  container.dataset.ready = "1"
  const root = container.dataset.root || "."
  const assets = container.dataset.assets || root + "/static/tmb/"
  const list = container.querySelector<HTMLElement>(".tmb-guide-list")
  const status = container.querySelector<HTMLElement>(".tmb-guide-status")
  const count = container.querySelector<HTMLElement>(".tmb-guide-count")
  if (!list || !status) return

  let items: GuideObject[] = []
  try {
    items = await loadGuide(assets)
  } catch (err) {
    console.warn("[tmb] guide.json не прочитан:", err)
    status.textContent = "Список объектов не загрузился — обновите страницу."
    return
  }
  const index = await loadIndex(assets)
  const bySegment = buildIndex(index)
  const slugFor = (title: string) => titleToSlug(title, bySegment)
  const assetRoot = new URL(root || "./", document.baseURI).href

  list.innerHTML = items.map((o) => itemHtml(o, assetRoot, slugFor)).join("")
  if (count) count.textContent = `объектов ${items.length}`
  document.dispatchEvent(new CustomEvent("tmb:players"))

  initLeaflet(container, { center: [52.7167, 41.4528], zoom: 14 })
  // маркеры — когда Leaflet уже поднялся (loadLeaflet кеширует промис)
  loadLeaflet(assets + "leaflet/")
    .then(() => drawMarkers(container, items))
    .catch(() => undefined)

  setupPlayAll(container)
  highlightPlaying(container)
  container
    .querySelector<HTMLButtonElement>(".tmb-guide-near")
    ?.addEventListener("click", () => askLocation(container, items, status))

  (window as any).addCleanup?.(() => {
    container.dataset.ready = ""
  })
}

document.addEventListener("nav", () => void initGuide())

// Логика страницы «Фотокарта»: слой наших фотографий и слой-ссылки PastVu,
// фильтр по годам. Данные — /static/tmb/photo-map.json (см. tools/tmb_photo.py),
// ссылки на карточки — по /static/contentIndex.json Quartz-а.

import { absUrl, loadLeaflet, loadYandex, persistYandexStyles, watchYandexStyles } from "./map-loader"
import { buildIndex, escapeHtml, linkHtml, loadIndex, titleToSlug } from "./map-links"
import "./build-guard"

type PhotoEntry = {
  id?: string
  title: string
  year?: number | null
  approx?: boolean
  date?: string
  lat: number
  lon: number
  dir?: string
  thumb?: string
  url?: string
  license?: string
  targets?: string[]
}

type PastvuEntry = {
  cid: number
  title: string
  year?: number | null
  lat: number
  lon: number
}

type LostEntry = {
  title: string
  lat: number
  lon: number
  status: string
  year?: number | null
  cause?: string
}

// Объект с координатами из building-map.json, у которого нет ни одного снимка.
type ObjectEntry = {
  title: string
  kind: string
  lat: number
  lon: number
  photo: boolean
  addr?: string
  date?: string
  status?: string
}

type Payload = {
  center?: [number, number]
  zoom?: number
  photos?: PhotoEntry[]
  pastvu?: PastvuEntry[]
  lost?: LostEntry[]
}

type Item = {
  lat: number
  lon: number
  year: number | null
  kind: "photo" | "pastvu" | "lost" | "object"
  html: string
  title: string
}

type Layer = {
  set: (items: Item[]) => void
  visible: (on: boolean) => void
}

const dataCache = new Map<
  string,
  Promise<{ payload: Payload; index: Record<string, any>; objects: ObjectEntry[] }>
>()

function loadData(assets: string) {
  const key = assets
  const cached = dataCache.get(key)
  if (cached) return cached
  const promise = (async () => {
    const payloadResp = await fetch(absUrl(assets + "photo-map.json"), { cache: "no-cache" })
    if (!payloadResp.ok) throw new Error("photo-map.json: " + payloadResp.status)
    const payload = (await payloadResp.json()) as Payload
    const index = await loadIndex(assets)
    let objects: ObjectEntry[] = []
    try {
      const objResp = await fetch(absUrl(assets + "building-map.json"), { cache: "no-cache" })
      if (objResp.ok) {
        const data = (await objResp.json()) as { buildings?: ObjectEntry[] }
        // на «Фотокарту» идут только объекты без снимков: с фото они уже есть точками съёмки
        objects = (data.buildings || []).filter((b) => !b.photo)
      }
    } catch (err) {
      console.warn("[tmb] building-map.json не прочитан:", err)
    }
    return { payload, index, objects }
  })()
  dataCache.set(key, promise)
  return promise
}

function makePhotoItem(assetRoot: string, entry: PhotoEntry, slugFor: (t: string) => string | null): Item {
  const slug = slugFor(entry.title)
  const parts: string[] = ['<div class="tmb-pm-popup">']
  if (entry.thumb) {
    const img = new URL(assetRoot + entry.thumb, document.baseURI).href
    const imgTag = `<img src="${img}" alt="${escapeHtml(entry.title)}" loading="lazy">`
    parts.push(slug ? `<a class="internal" href="${new URL(assetRoot + slug, document.baseURI).href}">${imgTag}</a>` : imgTag)
  }
  parts.push(`<div class="tmb-pm-popup-title">${linkHtml(assetRoot, slug, entry.title)}</div>`)
  const date = entry.date || (entry.year ? String(entry.year) : "")
  if (date) parts.push(`<div class="tmb-pm-popup-meta">${escapeHtml(date)}</div>`)
  if (entry.targets && entry.targets.length) {
    const links = entry.targets
      .slice(0, 4)
      .map((t) => linkHtml(assetRoot, slugFor(t), t))
      .join(", ")
    parts.push(`<div class="tmb-pm-popup-targets">на фото: ${links}</div>`)
  }
  if (entry.url) {
    parts.push(
      `<a class="external" href="${escapeHtml(entry.url)}" target="_blank" rel="noopener">открыть источник</a>`,
    )
  }
  parts.push("</div>")
  return {
    lat: entry.lat,
    lon: entry.lon,
    year: typeof entry.year === "number" ? entry.year : null,
    kind: "photo",
    title: entry.title,
    html: parts.join(""),
  }
}

function makePastvuItem(entry: PastvuEntry): Item {
  const href = `https://pastvu.com/p/${entry.cid}`
  const year = entry.year ? `${entry.year} · ` : ""
  const html =
    '<div class="tmb-pm-popup">' +
    `<div class="tmb-pm-popup-title">${escapeHtml(entry.title || "снимок на PastVu")}</div>` +
    `<div class="tmb-pm-popup-meta">${escapeHtml(year)}PastVu</div>` +
    `<a class="external" href="${href}" target="_blank" rel="noopener">открыть на PastVu</a>` +
    "</div>"
  return {
    lat: entry.lat,
    lon: entry.lon,
    year: typeof entry.year === "number" ? entry.year : null,
    kind: "pastvu",
    title: entry.title,
    html,
  }
}

function makeLostItem(
  assetRoot: string,
  entry: LostEntry,
  slugFor: (t: string) => string | null,
): Item {
  const slug = slugFor(entry.title)
  const meta = [entry.status, entry.cause, entry.year ? String(entry.year) : ""]
    .filter(Boolean)
    .join(", ")
  const html =
    '<div class="tmb-pm-popup tmb-pm-popup-lost">' +
    `<div class="tmb-pm-popup-title">${linkHtml(assetRoot, slug, entry.title)}</div>` +
    `<div class="tmb-pm-popup-meta">${escapeHtml(meta)}</div>` +
    "</div>"
  return {
    lat: entry.lat,
    lon: entry.lon,
    year: typeof entry.year === "number" ? entry.year : null,
    kind: "lost",
    title: entry.title,
    html,
  }
}

const OBJ_LABELS: Record<string, string> = {
  "здание": "Здание",
  "храм": "Храм",
  "сооружение": "Сооружение",
  "учреждение": "Учреждение",
  "предприятие": "Предприятие",
}

function makeObjectItem(
  assetRoot: string,
  entry: ObjectEntry,
  slugFor: (t: string) => string | null,
): Item {
  const slug = slugFor(entry.title)
  const meta = [OBJ_LABELS[entry.kind] || entry.kind, entry.date, entry.status]
    .filter(Boolean)
    .join(" · ")
  const html =
    '<div class="tmb-pm-popup">' +
    `<div class="tmb-pm-popup-title">${linkHtml(assetRoot, slug, entry.title)}</div>` +
    (meta ? `<div class="tmb-pm-popup-meta">${escapeHtml(meta)}</div>` : "") +
    (entry.addr ? `<div class="tmb-pm-popup-meta">${escapeHtml(entry.addr)}</div>` : "") +
    '<div class="tmb-pm-popup-obj">объект без фото</div>' +
    "</div>"
  return {
    lat: entry.lat,
    lon: entry.lon,
    year: null,
    kind: "object",
    title: entry.title,
    html,
  }
}

// --- снимки в одной точке -------------------------------------------------
//
// Несколько снимков с одинаковыми координатами (открытки одного вида, дубли)
// кластеризатор не разводит на любом зуме — поэтому такая точка рисуется одной
// меткой, а её попап показывает все снимки списком.

function groupItems(items: Item[]): Item[][] {
  const groups = new Map<string, Item[]>()
  for (const item of items) {
    const key = `${item.lat.toFixed(6)},${item.lon.toFixed(6)}`
    const found = groups.get(key)
    if (found) found.push(item)
    else groups.set(key, [item])
  }
  return Array.from(groups.values())
}

function groupHint(items: Item[]): string {
  return items.length > 1 ? `${items[0].title} и ещё ${items.length - 1}` : items[0].title
}

function groupHtml(items: Item[]): string {
  if (items.length === 1) return items[0].html
  return `<div class="tmb-pm-popup-group">${items.map((i) => i.html).join("")}</div>`
}

// --- провайдеры ---------------------------------------------------------

const PRESETS: Record<string, { mark: string; cluster: string }> = {
  photo: { mark: "islands#blueCircleDotIcon", cluster: "islands#invertedBlueClusterIcons" },
  pastvu: { mark: "islands#grayCircleDotIcon", cluster: "islands#invertedGrayClusterIcons" },
  lost: { mark: "islands#brownCircleDotIcon", cluster: "islands#invertedBrownClusterIcons" },
  object: { mark: "islands#greenCircleDotIcon", cluster: "islands#invertedGreenClusterIcons" },
}

function yandexLayer(
  ymaps: any,
  map: any,
  kind: "photo" | "pastvu" | "lost" | "object",
): Layer {
  const useCluster = typeof ymaps.Clusterer === "function"
  const collection = useCluster
    ? new ymaps.Clusterer({
        preset: PRESETS[kind].cluster,
        groupByCoordinates: false,
        // На большом зуме кластеризация выключается: соседние точки расходятся
        // на отдельные метки, а не остаются вечным кружком с числом.
        maxZoom: 19,
        // Клик по кружку с числом приближает карту и дробит кластер на метки;
        // свой балун у кластера не нужен (иначе вместо приближения откроется
        // общий балун со списком снимков).
        hasBalloon: false,
      })
    : new ymaps.GeoObjectCollection()
  map.geoObjects.add(collection)
  const preset = PRESETS[kind].mark
  return {
    set(items: Item[]) {
      collection.removeAll()
      const marks = groupItems(items).map(
        (group) =>
          new ymaps.Placemark(
            [group[0].lat, group[0].lon],
            { hintContent: groupHint(group), balloonContentBody: groupHtml(group) },
            { preset },
          ),
      )
      if (useCluster) {
        collection.add(marks)
      } else {
        marks.forEach((m: any) => collection.add(m))
      }
    },
    visible(on: boolean) {
      collection.options.set("visible", on)
    },
  }
}

function leafletLayer(
  L: any,
  map: any,
  kind: "photo" | "pastvu" | "lost" | "object",
): Layer {
  const group = L.layerGroup().addTo(map)
  const style =
    kind === "photo"
      ? { radius: 8, color: "#284b63", fillColor: "#284b63", fillOpacity: 0.65, weight: 1.5 }
      : kind === "lost"
        ? { radius: 7, color: "#8a5a2b", fillColor: "#b07a45", fillOpacity: 0.35, weight: 1.5, dashArray: "3 3" }
        : kind === "object"
          ? { radius: 5, color: "#3f7d4e", fillColor: "#3f7d4e", fillOpacity: 0.5, weight: 1.5 }
          : { radius: 5, color: "#777", fillColor: "#999", fillOpacity: 0.5, weight: 1 }
  return {
    set(items: Item[]) {
      group.clearLayers()
      for (const point of groupItems(items)) {
        const marker = L.circleMarker([point[0].lat, point[0].lon], style)
        marker.bindPopup(groupHtml(point), { maxWidth: 260, minWidth: 200 })
        marker.bindTooltip(groupHint(point))
        marker.addTo(group)
      }
    },
    visible(on: boolean) {
      if (on) group.addTo(map)
      else map.removeLayer(group)
    },
  }
}

// --- сама карта ---------------------------------------------------------

async function setup(node: HTMLElement): Promise<void> {
  const canvas = node.querySelector<HTMLElement>(".tmb-pm-canvas")
  const statusEl = node.querySelector<HTMLElement>(".tmb-pm-status")
  const countEl = node.querySelector<HTMLElement>(".tmb-pm-count")
  const fromEl = node.querySelector<HTMLInputElement>(".tmb-pm-from")
  const toEl = node.querySelector<HTMLInputElement>(".tmb-pm-to")
  const yearsEl = node.querySelector<HTMLElement>(".tmb-pm-years")
  const resetEl = node.querySelector<HTMLButtonElement>(".tmb-pm-reset")
  const photosEl = node.querySelector<HTMLInputElement>(".tmb-pm-photos")
  const pastvuEl = node.querySelector<HTMLInputElement>(".tmb-pm-pastvu")
  const lostEl = node.querySelector<HTMLInputElement>(".tmb-pm-lost")
  const objectsEl = node.querySelector<HTMLInputElement>(".tmb-pm-objects")
  if (!canvas || !fromEl || !toEl) return

  const root = node.dataset.root || ""
  const assets = node.dataset.assets || root + "/static/tmb/"
  const provider = node.dataset.provider || "yandex"
  const say = (text: string) => {
    if (statusEl) statusEl.textContent = text
  }

  say("загружаю снимки…")
  const { payload, index, objects: objectEntries } = await loadData(assets)
  const bySegment = buildIndex(index)
  const slugFor = (title: string) => titleToSlug(title, bySegment)

  const assetRoot = new URL(root || "./", document.baseURI).href
  const photos = (payload.photos || []).map((e) => makePhotoItem(assetRoot, e, slugFor))
  const pastvu = (payload.pastvu || []).map(makePastvuItem)
  const lost = (payload.lost || []).map((e) => makeLostItem(assetRoot, e, slugFor))
  const objects = objectEntries.map((e) => makeObjectItem(assetRoot, e, slugFor))

  if (!photos.length && !pastvu.length && !lost.length && !objects.length) {
    say("снимков пока нет: `tmb photo add` или `tmb photo commons`.")
    return
  }

  const years = [...photos, ...pastvu, ...lost].map((i) => i.year).filter((y): y is number => y != null)
  const minYear = years.length ? Math.min(...years) : 1800
  const maxYear = years.length ? Math.max(...years) : new Date().getFullYear()
  for (const el of [fromEl, toEl]) {
    el.min = String(minYear)
    el.max = String(maxYear)
  }
  fromEl.value = String(minYear)
  toEl.value = String(maxYear)

  const center: [number, number] = payload.center || [52.7167, 41.4528]
  const zoom = payload.zoom || 13

  let photoLayer: Layer
  let pastvuLayer: Layer
  let lostLayer: Layer
  let objectLayer: Layer
  let cleanup: (() => void) | undefined

  if (provider === "yandex") {
    const ymaps = await loadYandex()
    const map = new ymaps.Map(canvas, {
      center,
      zoom,
      controls: ["zoomControl", "fullscreenControl"],
    })
    persistYandexStyles()
    watchYandexStyles()
    photoLayer = yandexLayer(ymaps, map, "photo")
    pastvuLayer = yandexLayer(ymaps, map, "pastvu")
    lostLayer = yandexLayer(ymaps, map, "lost")
    objectLayer = yandexLayer(ymaps, map, "object")
    cleanup = () => map.destroy()
  } else {
    const L = await loadLeaflet(assets)
    const map = L.map(canvas, { scrollWheelZoom: false }).setView(center, zoom)
    L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
      maxZoom: 19,
      attribution: "© OpenStreetMap",
    }).addTo(map)
    photoLayer = leafletLayer(L, map, "photo")
    pastvuLayer = leafletLayer(L, map, "pastvu")
    lostLayer = leafletLayer(L, map, "lost")
    objectLayer = leafletLayer(L, map, "object")
    cleanup = () => map.remove()
  }
  ;(window as any).addCleanup?.(cleanup)

  const state = { from: minYear, to: maxYear }

  const inRange = (item: Item) => item.year == null || (item.year >= state.from && item.year <= state.to)

  const render = () => {
    const showPhotos = photosEl ? photosEl.checked : true
    const showPastvu = pastvuEl ? pastvuEl.checked : false
    const showLost = lostEl ? lostEl.checked : false
    const showObjects = objectsEl ? objectsEl.checked : false
    const visiblePhotos = showPhotos ? photos.filter(inRange) : []
    const visiblePastvu = showPastvu ? pastvu.filter(inRange) : []
    const visibleLost = showLost ? lost.filter(inRange) : []
    const visibleObjects = showObjects ? objects.filter(inRange) : []
    photoLayer.set(visiblePhotos)
    pastvuLayer.set(visiblePastvu)
    lostLayer.set(visibleLost)
    objectLayer.set(visibleObjects)
    if (yearsEl) {
      yearsEl.textContent =
        state.from === state.to ? String(state.from) : `${state.from}–${state.to}`
    }
    if (countEl) {
      const shots = visiblePhotos.length + visiblePastvu.length
      const parts = [`${shots} снимков`]
      if (showLost) parts.push(`${visibleLost.length} утраченных зданий`)
      if (showObjects) parts.push(`${visibleObjects.length} объектов без фото`)
      countEl.textContent = parts.join(", ")
    }
    say("")
  }

  const clamp = () => {
    let from = Number(fromEl.value)
    let to = Number(toEl.value)
    if (from > to) {
      // тянем не тот ползунок, который двигали: «до» подстраивается под «от»
      if (document.activeElement === fromEl) {
        to = from
        toEl.value = String(to)
      } else {
        from = to
        fromEl.value = String(from)
      }
    }
    state.from = from
    state.to = to
    render()
  }

  fromEl.addEventListener("input", clamp)
  toEl.addEventListener("input", clamp)
  photosEl?.addEventListener("change", render)
  pastvuEl?.addEventListener("change", render)
  lostEl?.addEventListener("change", render)
  objectsEl?.addEventListener("change", render)
  resetEl?.addEventListener("click", () => {
    fromEl.value = String(minYear)
    toEl.value = String(maxYear)
    state.from = minYear
    state.to = maxYear
    render()
  })

  render()
}

function initPhotoMaps() {
  const nodes = document.querySelectorAll<HTMLElement>(".tmb-pm")
  for (const node of Array.from(nodes)) {
    if (node.dataset.tmbReady === "1") continue
    node.dataset.tmbReady = "1"
    setup(node).catch((err) => {
      console.warn("[tmb] фотокарта не поднялась:", err)
      const statusEl = node.querySelector<HTMLElement>(".tmb-pm-status")
      if (statusEl) statusEl.textContent = "карта не загрузилась: " + (err?.message || err)
    })
  }
}

document.addEventListener("nav", initPhotoMaps)
if (document.readyState !== "loading") initPhotoMaps()

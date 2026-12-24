// Логика общей карты Тамбова (страница «Карта Тамбова»): слой объектов города
// с фильтром «все / с фото / без фото», слои наших снимков, PastVu и утраченных
// зданий с фильтром по годам. Данные — /static/tmb/building-map.json
// (tools/tmb_buildings.py) и /static/tmb/photo-map.json (tools/tmb_photo.py),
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

// Объект с координатами из building-map.json (здание, храм, сооружение и т. д.).
type BuildingEntry = {
  id?: string
  title: string
  kind: string
  lat: number
  lon: number
  photo: boolean
  addr?: string
  date?: string
  status?: string
  shots?: number
  thumb?: string
}

type PhotoPayload = {
  center?: [number, number]
  zoom?: number
  photos?: PhotoEntry[]
  pastvu?: PastvuEntry[]
  lost?: LostEntry[]
}

type Data = {
  photo: PhotoPayload
  buildings: BuildingEntry[]
  index: Record<string, any>
}

type LayerKind = "object" | "photo" | "pastvu" | "lost"

type Item = {
  lat: number
  lon: number
  year: number | null
  layer: LayerKind
  // у объектов: класс карточки (здание, храм, …), признак «есть фото» и сохранность
  cls?: string
  photo?: boolean
  lost?: boolean
  title: string
  html: string
}

type Layer = {
  set: (items: Item[]) => void
}

type ObjectMode = "all" | "photo" | "nophoto"

const KIND_LABELS: Record<string, string> = {
  "здание": "Здание",
  "храм": "Храм",
  "сооружение": "Сооружение",
  "учреждение": "Учреждение",
  "предприятие": "Предприятие",
}

const LOST_STATUSES = new Set(["утрачено", "руинировано", "аварийное", "пострадало"])

const KIND_PRESETS: Record<string, string> = {
  "здание": "islands#blueCircleDotIcon",
  "храм": "islands#violetCircleDotIcon",
  "сооружение": "islands#greenCircleDotIcon",
  "учреждение": "islands#orangeCircleDotIcon",
  "предприятие": "islands#oliveCircleDotIcon",
}

const LOST_PRESET = "islands#grayCircleDotIcon"

const MARK_PRESETS: Record<Exclude<LayerKind, "object">, string> = {
  photo: "islands#blueCircleDotIcon",
  pastvu: "islands#grayCircleDotIcon",
  lost: "islands#brownCircleDotIcon",
}

const CLUSTER_PRESETS: Record<LayerKind, string> = {
  object: "islands#invertedBlueClusterIcons",
  photo: "islands#invertedBlueClusterIcons",
  pastvu: "islands#invertedGrayClusterIcons",
  lost: "islands#invertedBrownClusterIcons",
}

const KIND_COLORS: Record<string, string> = {
  "здание": "#284b63",
  "храм": "#7b4f9d",
  "сооружение": "#3f7d4e",
  "учреждение": "#c07a2c",
  "предприятие": "#7d7b2c",
}

const LOST_COLOR = "#7a7a7a"

const dataCache = new Map<string, Promise<Data>>()

function loadData(assets: string): Promise<Data> {
  const cached = dataCache.get(assets)
  if (cached) return cached
  const promise = (async () => {
    const [photoResp, buildResp] = await Promise.all([
      fetch(absUrl(assets + "photo-map.json"), { cache: "no-cache" }),
      fetch(absUrl(assets + "building-map.json"), { cache: "no-cache" }),
    ])
    if (!photoResp.ok) throw new Error("photo-map.json: " + photoResp.status)
    if (!buildResp.ok) throw new Error("building-map.json: " + buildResp.status)
    const photo = (await photoResp.json()) as PhotoPayload
    const buildings =
      ((await buildResp.json()) as { buildings?: BuildingEntry[] }).buildings || []
    const index = await loadIndex(assets)
    return { photo, buildings, index }
  })()
  dataCache.set(assets, promise)
  return promise
}

// --- пункты попапов ------------------------------------------------------

function makePhotoItem(
  assetRoot: string,
  entry: PhotoEntry,
  slugFor: (t: string) => string | null,
): Item {
  const slug = slugFor(entry.title)
  const parts: string[] = ['<div class="tmb-cm-popup">']
  if (entry.thumb) {
    const img = new URL(entry.thumb, assetRoot).href
    const imgTag = `<img src="${img}" alt="${escapeHtml(entry.title)}" loading="lazy">`
    parts.push(
      slug ? `<a class="internal" href="${new URL(assetRoot + slug, document.baseURI).href}">${imgTag}</a>` : imgTag,
    )
  }
  parts.push(`<div class="tmb-cm-popup-title">${linkHtml(assetRoot, slug, entry.title)}</div>`)
  const date = entry.date || (entry.year ? String(entry.year) : "")
  if (date) parts.push(`<div class="tmb-cm-popup-meta">${escapeHtml(date)}</div>`)
  if (entry.targets && entry.targets.length) {
    const links = entry.targets
      .slice(0, 4)
      .map((t) => linkHtml(assetRoot, slugFor(t), t))
      .join(", ")
    parts.push(`<div class="tmb-cm-popup-targets">на фото: ${links}</div>`)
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
    layer: "photo",
    title: entry.title,
    html: parts.join(""),
  }
}

function makePastvuItem(entry: PastvuEntry): Item {
  const href = `https://pastvu.com/p/${entry.cid}`
  const year = entry.year ? `${entry.year} · ` : ""
  const html =
    '<div class="tmb-cm-popup">' +
    `<div class="tmb-cm-popup-title">${escapeHtml(entry.title || "снимок на PastVu")}</div>` +
    `<div class="tmb-cm-popup-meta">${escapeHtml(year)}PastVu</div>` +
    `<a class="external" href="${href}" target="_blank" rel="noopener">открыть на PastVu</a>` +
    "</div>"
  return {
    lat: entry.lat,
    lon: entry.lon,
    year: typeof entry.year === "number" ? entry.year : null,
    layer: "pastvu",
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
    '<div class="tmb-cm-popup">' +
    `<div class="tmb-cm-popup-title">${linkHtml(assetRoot, slug, entry.title)}</div>` +
    `<div class="tmb-cm-popup-meta">${escapeHtml(meta)}</div>` +
    "</div>"
  return {
    lat: entry.lat,
    lon: entry.lon,
    year: typeof entry.year === "number" ? entry.year : null,
    layer: "lost",
    title: entry.title,
    html,
  }
}

function makeObjectItem(
  assetRoot: string,
  entry: BuildingEntry,
  slugFor: (t: string) => string | null,
): Item {
  const slug = slugFor(entry.title)
  const parts: string[] = ['<div class="tmb-cm-popup">']
  if (entry.thumb) {
    // thumb у объекта — либо адрес Викисклада, либо путь от корня сайта
    // (`фотографии/файлы/F-0020.jpg`): разрешаем от корня, а не от адреса
    // страницы карты — иначе получается /служебное/фотографии/файлы/… → 404.
    const img = new URL(entry.thumb, assetRoot).href
    const imgTag = `<img src="${escapeHtml(img)}" alt="${escapeHtml(entry.title)}" loading="lazy">`
    parts.push(
      slug ? `<a class="internal" href="${new URL(assetRoot + slug, document.baseURI).href}">${imgTag}</a>` : imgTag,
    )
  }
  parts.push(`<div class="tmb-cm-popup-title">${linkHtml(assetRoot, slug, entry.title)}</div>`)
  const meta = [KIND_LABELS[entry.kind] || entry.kind, entry.date, entry.status]
    .filter(Boolean)
    .join(" · ")
  if (meta) parts.push(`<div class="tmb-cm-popup-meta">${escapeHtml(meta)}</div>`)
  if (entry.addr) parts.push(`<div class="tmb-cm-popup-meta">${escapeHtml(entry.addr)}</div>`)
  const shots = entry.shots
    ? `снимков: ${entry.shots}`
    : entry.photo
      ? "есть фото"
      : "без фото"
  parts.push(`<div class="tmb-cm-popup-photo">${entry.photo ? "с фото — " : ""}${escapeHtml(shots)}</div>`)
  parts.push("</div>")
  return {
    lat: entry.lat,
    lon: entry.lon,
    year: null,
    layer: "object",
    cls: entry.kind,
    photo: Boolean(entry.photo),
    lost: LOST_STATUSES.has(entry.status || ""),
    title: entry.title,
    html: parts.join(""),
  }
}

// --- точки в одной координате ---------------------------------------------
//
// Несколько снимков или объектов с одинаковыми координатами (открытки одного
// вида, два корпуса по одному адресу) кластеризатор не разводит на любом зуме —
// поэтому такая точка рисуется одной меткой, а её попап показывает список всех.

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
  return `<div class="tmb-cm-popup-group">${items.map((i) => i.html).join("")}</div>`
}

// --- провайдеры ---------------------------------------------------------

function markPreset(kind: LayerKind, group: Item[]): string {
  if (kind === "object") {
    if (group.some((i) => i.lost)) return LOST_PRESET
    return KIND_PRESETS[group[0].cls || ""] || "islands#blueCircleDotIcon"
  }
  return MARK_PRESETS[kind]
}

function yandexLayer(ymaps: any, map: any, kind: LayerKind): Layer {
  const useCluster = typeof ymaps.Clusterer === "function"
  const collection = useCluster
    ? new ymaps.Clusterer({
        preset: CLUSTER_PRESETS[kind],
        groupByCoordinates: false,
        // На большом зуме кластеризация выключается: соседние точки расходятся
        // на отдельные метки, а не остаются вечным кружком с числом.
        maxZoom: 19,
        // Клик по кружку с числом приближает карту и дробит кластер на метки;
        // свой балун у кластера не нужен (иначе вместо приближения откроется
        // общий балун со списком).
        hasBalloon: false,
      })
    : new ymaps.GeoObjectCollection()
  map.geoObjects.add(collection)
  return {
    set(items: Item[]) {
      collection.removeAll()
      const marks = groupItems(items).map(
        (group) =>
          new ymaps.Placemark(
            [group[0].lat, group[0].lon],
            { hintContent: groupHint(group), balloonContentBody: groupHtml(group) },
            { preset: markPreset(kind, group) },
          ),
      )
      if (useCluster) {
        collection.add(marks)
      } else {
        marks.forEach((m: any) => collection.add(m))
      }
    },
  }
}

function leafletStyle(kind: LayerKind, group: Item[]): Record<string, any> {
  if (kind === "object") {
    const lost = group.some((i) => i.lost)
    const color = lost ? LOST_COLOR : KIND_COLORS[group[0].cls || ""] || "#284b63"
    return {
      radius: group.some((i) => i.photo) ? 7 : 5,
      color,
      fillColor: color,
      fillOpacity: 0.5,
      weight: 1.5,
      dashArray: lost ? "3 3" : undefined,
    }
  }
  if (kind === "photo") {
    return { radius: 8, color: "#284b63", fillColor: "#284b63", fillOpacity: 0.65, weight: 1.5 }
  }
  if (kind === "lost") {
    return {
      radius: 7,
      color: "#8a5a2b",
      fillColor: "#b07a45",
      fillOpacity: 0.35,
      weight: 1.5,
      dashArray: "3 3",
    }
  }
  return { radius: 5, color: "#777", fillColor: "#999", fillOpacity: 0.5, weight: 1 }
}

function leafletLayer(L: any, map: any, kind: LayerKind): Layer {
  const group = L.layerGroup().addTo(map)
  return {
    set(items: Item[]) {
      group.clearLayers()
      for (const point of groupItems(items)) {
        const marker = L.circleMarker([point[0].lat, point[0].lon], leafletStyle(kind, point))
        marker.bindPopup(groupHtml(point), { maxWidth: 260, minWidth: 200 })
        marker.bindTooltip(groupHint(point))
        marker.addTo(group)
      }
    },
  }
}

// --- сама карта ---------------------------------------------------------

type Built = {
  layers: Record<LayerKind, Layer>
  view: () => { center: [number, number]; zoom: number }
  // Подписка на смену вида (перетаскивание, зум) — чтобы записать его в адрес.
  watchView: (cb: () => void) => void
  destroy: () => void
}

// Подложка OSM — стандартные тайлы openstreetmap.org (те же, что у мини-карты).
// Раньше здесь был Carto Positron (без магазинов и POI), но с 2025 г. Carto без
// API-ключа отдаёт вместо карты заглушку «API KEY REQUIRED» — и с любым Referer.
// Esri Light Gray не подходит: у него нет тайлов z≥17, а карта с карточки
// открывается как раз на z=17.
const OSM_TILES = "https://tile.openstreetmap.org/{z}/{x}/{y}.png"
const OSM_ATTRIBUTION = "© OpenStreetMap contributors"

// Вид карты в адресе страницы: «Карта Тамбова?lat=..&lon=..&z=..». Так на карту
// приходят с карточки объекта (ссылка на мини-карте) — карта открывается на нём,
// а не на всём городе, и с зумом квартала: соседние дома видны и кликабельны.
const VIEW_ZOOM = 17

function viewFromAddress(): { center: [number, number]; zoom: number } | null {
  const params = new URLSearchParams(window.location.search)
  const rawLat = params.get("lat")
  const rawLon = params.get("lon")
  if (rawLat == null || rawLon == null) return null
  const lat = Number(rawLat)
  const lon = Number(rawLon)
  if (!Number.isFinite(lat) || !Number.isFinite(lon)) return null
  if (Math.abs(lat) > 90 || Math.abs(lon) > 180) return null
  const rawZoom = Number(params.get("z"))
  const zoom =
    params.get("z") != null && Number.isFinite(rawZoom)
      ? Math.min(21, Math.max(3, Math.round(rawZoom)))
      : VIEW_ZOOM
  return { center: [lat, lon], zoom }
}

async function buildMap(
  canvas: HTMLElement,
  provider: string,
  center: [number, number],
  zoom: number,
  assets: string,
): Promise<Built> {
  if (provider === "yandex") {
    const ymaps = await loadYandex()
    // Пока грузился API, SPA-переход мог убрать страницу карты из документа.
    // На отцепленном узле Яндекс падает внутри себя, и это ломает очередь
    // `ymaps.ready` для всех следующих карт — поэтому не строим.
    if (!canvas.isConnected) throw new Error("карта уже не на странице")
    const map = new ymaps.Map(canvas, {
      center,
      zoom,
      controls: ["zoomControl", "fullscreenControl"],
    })
    persistYandexStyles()
    watchYandexStyles()
    return {
      layers: {
        object: yandexLayer(ymaps, map, "object"),
        photo: yandexLayer(ymaps, map, "photo"),
        pastvu: yandexLayer(ymaps, map, "pastvu"),
        lost: yandexLayer(ymaps, map, "lost"),
      },
      view: () => {
        const c = map.getCenter() as number[]
        return { center: [c[0], c[1]] as [number, number], zoom: map.getZoom() }
      },
      // actionend — конец перетаскивания или зума
      watchView: (cb: () => void) => map.events.add("actionend", cb),
      destroy: () => map.destroy(),
    }
  }
  // assets — это /static/tmb/ (там же photo-map.json и building-map.json),
  // а leaflet.js и leaflet.css лежат в /static/tmb/leaflet/ — как у мини-карты.
  const L = await loadLeaflet(assets + "leaflet/")
  if (!canvas.isConnected) throw new Error("карта уже не на странице")
  const map = L.map(canvas, { scrollWheelZoom: false }).setView(center, zoom)
  L.tileLayer(OSM_TILES, {
    maxZoom: 19,
    attribution: OSM_ATTRIBUTION,
  }).addTo(map)
  return {
    layers: {
      object: leafletLayer(L, map, "object"),
      photo: leafletLayer(L, map, "photo"),
      pastvu: leafletLayer(L, map, "pastvu"),
      lost: leafletLayer(L, map, "lost"),
    },
    view: () => {
      const c = map.getCenter()
      return { center: [c.lat, c.lng] as [number, number], zoom: map.getZoom() }
    },
    watchView: (cb: () => void) => map.on("moveend zoomend", cb),
    destroy: () => map.remove(),
  }
}

async function setup(node: HTMLElement): Promise<void> {
  const canvas = node.querySelector<HTMLElement>(".tmb-cm-canvas")
  const statusEl = node.querySelector<HTMLElement>(".tmb-cm-status")
  const countEl = node.querySelector<HTMLElement>(".tmb-cm-count")
  const fromEl = node.querySelector<HTMLInputElement>(".tmb-cm-from")
  const toEl = node.querySelector<HTMLInputElement>(".tmb-cm-to")
  const yearsEl = node.querySelector<HTMLElement>(".tmb-cm-years")
  const resetEl = node.querySelector<HTMLButtonElement>(".tmb-cm-reset")
  const objectsEl = node.querySelector<HTMLInputElement>(".tmb-cm-objects")
  const photosEl = node.querySelector<HTMLInputElement>(".tmb-cm-photos")
  const pastvuEl = node.querySelector<HTMLInputElement>(".tmb-cm-pastvu")
  const lostEl = node.querySelector<HTMLInputElement>(".tmb-cm-lost")
  const modeEls = Array.from(node.querySelectorAll<HTMLInputElement>(".tmb-cm-mode"))
  if (!canvas || !fromEl || !toEl) return

  const root = node.dataset.root || ""
  const assets = node.dataset.assets || root + "/static/tmb/"
  let provider = node.dataset.provider === "osm" ? "osm" : "yandex"
  const say = (text: string) => {
    if (statusEl) statusEl.textContent = text
  }

  // Страницу могли убрать из документа, пока грузились данные или API подложки
  // (SPA-переход): тогда карту строить не на чем, и после каждого await сверяемся.
  let disposed = false
  const gone = () => disposed || !node.isConnected

  say("загружаю карту…")
  const { photo, buildings, index } = await loadData(assets)
  if (gone()) return
  const bySegment = buildIndex(index)
  const slugFor = (title: string) => titleToSlug(title, bySegment)

  const assetRoot = new URL(root || "./", document.baseURI).href
  const objects = buildings.map((e) => makeObjectItem(assetRoot, e, slugFor))
  const photos = (photo.photos || []).map((e) => makePhotoItem(assetRoot, e, slugFor))
  const pastvu = (photo.pastvu || []).map(makePastvuItem)
  const lost = (photo.lost || []).map((e) => makeLostItem(assetRoot, e, slugFor))

  if (!objects.length && !photos.length && !pastvu.length && !lost.length) {
    say("данных карты пока нет: `tmb gen`.")
    return
  }

  const years = [...photos, ...pastvu, ...lost]
    .map((i) => i.year)
    .filter((y): y is number => y != null)
  const minYear = years.length ? Math.min(...years) : 1800
  const maxYear = years.length ? Math.max(...years) : new Date().getFullYear()
  for (const el of [fromEl, toEl]) {
    el.min = String(minYear)
    el.max = String(maxYear)
  }
  fromEl.value = String(minYear)
  toEl.value = String(maxYear)

  const fromAddress = viewFromAddress()
  const center: [number, number] = fromAddress?.center || photo.center || [52.7167, 41.4528]
  const zoom = fromAddress ? fromAddress.zoom : photo.zoom || 13

  let built: Built | null = null
  let currentCanvas: HTMLElement = canvas
  const canvasClass = canvas.className

  // Вид карты пишем в адрес (replaceState, без записи в историю): вернувшись
  // на карту с карточки или кнопкой «назад», застаёшь её там же, где оставил,
  // и можно идти по улице дальше. Адрес страницы сверяем перед записью — таймер
  // мог сработать уже после SPA-перехода на другую страницу.
  const pagePath = window.location.pathname
  let urlTimer: number | undefined
  const writeViewToAddress = () => {
    if (!built || window.location.pathname !== pagePath) return
    const view = built.view()
    const url = new URL(window.location.href)
    url.searchParams.set("lat", view.center[0].toFixed(6))
    url.searchParams.set("lon", view.center[1].toFixed(6))
    url.searchParams.set("z", String(view.zoom))
    window.history.replaceState(window.history.state, "", url)
  }
  const writeViewSoon = () => {
    window.clearTimeout(urlTimer)
    urlTimer = window.setTimeout(writeViewToAddress, 400)
  }

  // Пересоздание карты на другой подложке: старую уничтожаем, контейнер меняем
  // на свежий (Яндекс и Leaflet оставляют на нём свои классы и DOM), новую
  // строим с тем же центром и зумом.
  const mount = async (next: string, view: { center: [number, number]; zoom: number }) => {
    if (gone()) return
    if (built) {
      try {
        built.destroy()
      } catch (err) {
        /* карта уже уничтожена */
      }
      built = null
    }
    const fresh = document.createElement("div")
    fresh.className = canvasClass
    currentCanvas.replaceWith(fresh)
    currentCanvas = fresh
    built = await buildMap(fresh, next, view.center, view.zoom, assets)
    if (gone()) {
      try {
        built.destroy()
      } catch (err) {
        /* карта уже уничтожена */
      }
      built = null
      return
    }
    built.watchView(writeViewSoon)
  }

  await mount(provider, { center, zoom })
  if (gone() || !built) return

  ;(window as any).addCleanup?.(() => {
    disposed = true
    window.clearTimeout(urlTimer)
    if (!built) return
    try {
      built.destroy()
    } catch (err) {
      /* карта уже уничтожена */
    }
    built = null
  })

  const state = { from: minYear, to: maxYear, mode: "all" as ObjectMode }

  const inRange = (item: Item) =>
    item.year == null || (item.year >= state.from && item.year <= state.to)

  const totalWithPhoto = objects.filter((i) => i.photo).length
  const totalNoPhoto = objects.length - totalWithPhoto

  const render = () => {
    if (!built) return
    const showObjects = objectsEl ? objectsEl.checked : true
    const showPhotos = photosEl ? photosEl.checked : true
    const showPastvu = pastvuEl ? pastvuEl.checked : false
    const showLost = lostEl ? lostEl.checked : false
    const visibleObjects = showObjects
      ? objects.filter((item) =>
          state.mode === "all" ? true : state.mode === "photo" ? Boolean(item.photo) : !item.photo,
        )
      : []
    const visiblePhotos = showPhotos ? photos.filter(inRange) : []
    const visiblePastvu = showPastvu ? pastvu.filter(inRange) : []
    const visibleLost = showLost ? lost.filter(inRange) : []
    built.layers.object.set(visibleObjects)
    built.layers.photo.set(visiblePhotos)
    built.layers.pastvu.set(visiblePastvu)
    built.layers.lost.set(visibleLost)
    if (yearsEl) {
      yearsEl.textContent =
        state.from === state.to ? String(state.from) : `${state.from}–${state.to}`
    }
    if (countEl) {
      const parts: string[] = []
      if (showObjects) {
        parts.push(
          `объектов ${visibleObjects.length} из ${objects.length} ` +
            `(с фото ${totalWithPhoto}, без фото ${totalNoPhoto})`,
        )
      }
      parts.push(`снимков ${visiblePhotos.length + visiblePastvu.length}`)
      if (showLost) parts.push(`утраченных ${visibleLost.length}`)
      countEl.textContent = parts.join(" · ")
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
  objectsEl?.addEventListener("change", render)
  photosEl?.addEventListener("change", render)
  pastvuEl?.addEventListener("change", render)
  lostEl?.addEventListener("change", render)
  for (const el of modeEls) {
    el.addEventListener("change", () => {
      if (!el.checked) return
      state.mode = (el.value as ObjectMode) || "all"
      render()
    })
  }
  resetEl?.addEventListener("click", () => {
    fromEl.value = String(minYear)
    toEl.value = String(maxYear)
    state.from = minYear
    state.to = maxYear
    render()
  })

  const basemapEls = Array.from(node.querySelectorAll<HTMLInputElement>(".tmb-cm-basemap"))
  const markBasemap = (value: string) => {
    for (const el of basemapEls) el.checked = el.value === value
  }
  markBasemap(provider)

  const switchBasemap = async (next: string) => {
    if (next === provider || !built) return
    const view = built.view()
    say("переключаю подложку…")
    try {
      await mount(next, view)
      provider = next
      markBasemap(provider)
      render()
    } catch (err) {
      console.warn("[tmb] подложка не переключилась:", err)
      markBasemap(provider)
      const msg = `подложка «${next}» не загрузилась: ${(err as Error)?.message ?? err}`
      try {
        await mount(provider, view)
        render()
        say(msg)
      } catch (again) {
        console.warn("[tmb] прежняя подложка не вернулась:", again)
        say(msg)
      }
    }
  }

  for (const el of basemapEls) {
    el.addEventListener("change", () => {
      if (!el.checked) return
      switchBasemap(el.value === "osm" ? "osm" : "yandex")
    })
  }

  render()
}

function initCityMaps() {
  const nodes = document.querySelectorAll<HTMLElement>(".tmb-cm")
  for (const node of Array.from(nodes)) {
    if (node.dataset.tmbReady === "1") continue
    node.dataset.tmbReady = "1"
    setup(node).catch((err) => {
      console.warn("[tmb] карта не поднялась:", err)
      const statusEl = node.querySelector<HTMLElement>(".tmb-cm-status")
      if (statusEl) statusEl.textContent = "карта не загрузилась: " + (err?.message || err)
    })
  }
}

document.addEventListener("nav", initCityMaps)
if (document.readyState !== "loading") initCityMaps()

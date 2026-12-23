// Логика страницы «Карта зданий»: объекты с координатами на большой карте и
// фильтр «все / с фото / без фото». Данные — /static/tmb/building-map.json
// (см. tools/tmb_buildings.py), ссылки на карточки — по /static/contentIndex.json.

import { absUrl, loadLeaflet, loadYandex, persistYandexStyles, watchYandexStyles } from "./map-loader"
import { buildIndex, escapeHtml, linkHtml, loadIndex, titleToSlug } from "./map-links"
import "./build-guard"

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

type Payload = {
  center?: [number, number]
  zoom?: number
  buildings?: BuildingEntry[]
}

type Item = {
  lat: number
  lon: number
  kind: string
  photo: boolean
  lost: boolean
  html: string
  title: string
}

type Layer = {
  set: (items: Item[]) => void
}

type Mode = "all" | "photo" | "nophoto"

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

const KIND_COLORS: Record<string, string> = {
  "здание": "#284b63",
  "храм": "#7b4f9d",
  "сооружение": "#3f7d4e",
  "учреждение": "#c07a2c",
  "предприятие": "#7d7b2c",
}

const LOST_PRESET = "islands#grayCircleDotIcon"
const LOST_COLOR = "#7a7a7a"

function makeItem(
  assetRoot: string,
  entry: BuildingEntry,
  slugFor: (t: string) => string | null,
): Item {
  const slug = slugFor(entry.title)
  const parts: string[] = ['<div class="tmb-bm-popup">']
  if (entry.thumb) {
    const img = new URL(entry.thumb, document.baseURI).href
    const imgTag = `<img src="${escapeHtml(img)}" alt="${escapeHtml(entry.title)}" loading="lazy">`
    parts.push(slug ? `<a class="internal" href="${new URL(assetRoot + slug, document.baseURI).href}">${imgTag}</a>` : imgTag)
  }
  parts.push(`<div class="tmb-bm-popup-title">${linkHtml(assetRoot, slug, entry.title)}</div>`)
  const meta = [KIND_LABELS[entry.kind] || entry.kind, entry.date, entry.status]
    .filter(Boolean)
    .join(" · ")
  if (meta) parts.push(`<div class="tmb-bm-popup-meta">${escapeHtml(meta)}</div>`)
  if (entry.addr) parts.push(`<div class="tmb-bm-popup-meta">${escapeHtml(entry.addr)}</div>`)
  const shots = entry.shots
    ? `снимков: ${entry.shots}`
    : entry.photo
      ? "есть фото"
      : "без фото"
  parts.push(`<div class="tmb-bm-popup-photo">${entry.photo ? "с фото — " : ""}${escapeHtml(shots)}</div>`)
  parts.push("</div>")
  return {
    lat: entry.lat,
    lon: entry.lon,
    kind: entry.kind,
    photo: Boolean(entry.photo),
    lost: LOST_STATUSES.has(entry.status || ""),
    title: entry.title,
    html: parts.join(""),
  }
}

// Несколько объектов с одинаковыми координатами (например, два корпуса по
// одному адресу) кластеризатор не разводит на любом зуме — рисуем одной меткой,
// а в попапе показываем список всех.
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
  return `<div class="tmb-bm-popup-group">${items.map((i) => i.html).join("")}</div>`
}

// --- провайдеры ---------------------------------------------------------

function yandexLayer(ymaps: any, map: any): Layer {
  const useCluster = typeof ymaps.Clusterer === "function"
  const collection = useCluster
    ? new ymaps.Clusterer({
        preset: "islands#invertedBlueClusterIcons",
        groupByCoordinates: false,
        // На большом зуме кластеризация выключается: соседние точки расходятся
        // на отдельные метки, а не остаются вечным кружком с числом.
        maxZoom: 19,
        // Клик по кружку с числом приближает карту и дробит кластер на метки;
        // свой балун у кластера не нужен (иначе вместо приближения откроется
        // общий балун со списком объектов).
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
            {
              preset: group.some((i) => i.lost)
                ? LOST_PRESET
                : KIND_PRESETS[group[0].kind] || "islands#blueCircleDotIcon",
            },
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

function leafletLayer(L: any, map: any): Layer {
  const group = L.layerGroup().addTo(map)
  return {
    set(items: Item[]) {
      group.clearLayers()
      for (const point of groupItems(items)) {
        const color = point.some((i) => i.lost)
          ? LOST_COLOR
          : KIND_COLORS[point[0].kind] || "#284b63"
        const marker = L.circleMarker([point[0].lat, point[0].lon], {
          radius: point.some((i) => i.photo) ? 7 : 5,
          color,
          fillColor: color,
          fillOpacity: 0.5,
          weight: 1.5,
          dashArray: point.some((i) => i.lost) ? "3 3" : undefined,
        })
        marker.bindPopup(groupHtml(point), { maxWidth: 260, minWidth: 200 })
        marker.bindTooltip(groupHint(point))
        marker.addTo(group)
      }
    },
  }
}

// --- сама карта ---------------------------------------------------------

async function setup(node: HTMLElement): Promise<void> {
  const canvas = node.querySelector<HTMLElement>(".tmb-bm-canvas")
  const statusEl = node.querySelector<HTMLElement>(".tmb-bm-status")
  const countEl = node.querySelector<HTMLElement>(".tmb-bm-count")
  const modeEls = Array.from(node.querySelectorAll<HTMLInputElement>(".tmb-bm-mode"))
  if (!canvas || !modeEls.length) return

  const root = node.dataset.root || ""
  const assets = node.dataset.assets || root + "/static/tmb/"
  const provider = node.dataset.provider || "yandex"
  const say = (text: string) => {
    if (statusEl) statusEl.textContent = text
  }

  say("загружаю здания…")
  const payloadResp = await fetch(absUrl(assets + "building-map.json"), { cache: "no-cache" })
  if (!payloadResp.ok) throw new Error("building-map.json: " + payloadResp.status)
  const payload = (await payloadResp.json()) as Payload
  const index = await loadIndex(assets)
  const bySegment = buildIndex(index)
  const slugFor = (title: string) => titleToSlug(title, bySegment)
  const assetRoot = new URL(root || "./", document.baseURI).href

  const buildings = (payload.buildings || []).map((e) => makeItem(assetRoot, e, slugFor))
  if (!buildings.length) {
    say("зданий с координатами пока нет: `tmb gen`.")
    return
  }

  const center: [number, number] = payload.center || [52.7167, 41.4528]
  const zoom = payload.zoom || 13

  let layer: Layer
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
    layer = yandexLayer(ymaps, map)
    cleanup = () => map.destroy()
  } else {
    const L = await loadLeaflet(assets)
    const map = L.map(canvas, { scrollWheelZoom: false }).setView(center, zoom)
    L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
      maxZoom: 19,
      attribution: "© OpenStreetMap",
    }).addTo(map)
    layer = leafletLayer(L, map)
    cleanup = () => map.remove()
  }
  ;(window as any).addCleanup?.(cleanup)

  const totalPhoto = buildings.filter((b) => b.photo).length
  const totalNoPhoto = buildings.length - totalPhoto

  let mode: Mode = "all"
  const render = () => {
    const shown = buildings.filter((item) =>
      mode === "all" ? true : mode === "photo" ? item.photo : !item.photo,
    )
    layer.set(shown)
    if (countEl) {
      countEl.textContent =
        `показано ${shown.length} из ${buildings.length} ` +
        `(с фото ${totalPhoto}, без фото ${totalNoPhoto})`
    }
    say("")
  }

  for (const el of modeEls) {
    el.addEventListener("change", () => {
      if (!el.checked) return
      mode = (el.value as Mode) || "all"
      render()
    })
  }

  render()
}

function initBuildingMaps() {
  const nodes = document.querySelectorAll<HTMLElement>(".tmb-bm")
  for (const node of Array.from(nodes)) {
    if (node.dataset.tmbReady === "1") continue
    node.dataset.tmbReady = "1"
    setup(node).catch((err) => {
      console.warn("[tmb] карта зданий не поднялась:", err)
      const statusEl = node.querySelector<HTMLElement>(".tmb-bm-status")
      if (statusEl) statusEl.textContent = "карта не загрузилась: " + (err?.message || err)
    })
  }
}

document.addEventListener("nav", initBuildingMaps)
if (document.readyState !== "loading") initBuildingMaps()

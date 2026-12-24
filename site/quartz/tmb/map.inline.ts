// Мини-карта в боковой колонке.
//
// Провайдер выбирается в map-config.ts: "yandex" — JavaScript API Яндекс Карт,
// "osm" — Leaflet с тайлами OpenStreetMap (лежит в /static/tmb/leaflet/).
// Загрузчики провайдеров — в map-loader.ts (ими же пользуется «Фотокарта»).

import { CITY_MAP_SLUG, CITY_MAP_ZOOM, MAP_PROVIDER } from "./map-config"
import { loadLeaflet, loadYandex, persistYandexStyles, watchYandexStyles } from "./map-loader"

// Мини-карта могла исчезнуть из документа, пока грузился API провайдера:
// SPA-переход на другую страницу убирает её узел (micromorph), а промис
// загрузчика резолвится уже потом. Строить карту на таком узле нельзя — Яндекс
// падает внутри себя (`getAttribute` у null), и это ломает общую очередь
// `ymaps.ready`: тогда не поднимается и «Карта Тамбова», куда мы только что
// перешли (клик по «На карте города» сразу после открытия карточки).
function canvasGone(node: HTMLElement, canvas: HTMLElement): boolean {
  return !node.isConnected || node.querySelector(".tmb-map-canvas") !== canvas
}

function initYandexMap(node: HTMLElement, canvas: HTMLElement, lat: number, lon: number) {
  loadYandex()
    .then((ymaps: any) => {
      if (canvasGone(node, canvas)) return
      const map = new ymaps.Map(canvas, {
        center: [lat, lon],
        zoom: 16,
        controls: ["zoomControl"],
      })
      persistYandexStyles()
      watchYandexStyles()
      setTimeout(persistYandexStyles, 500)
      const lost = node.dataset.lost === "1"
      const state = node.dataset.state || ""
      const placemark = new ymaps.Placemark(
        [lat, lon],
        {},
        { preset: lost ? "islands#grayCircleDotIcon" : "islands#darkBlueCircleDotIcon" },
      )
      map.geoObjects.add(placemark)
      const title = node.dataset.title || ""
      if (title) {
        // у 2.1 всплывающую подсказку задаём свойствами, а не в конструкторе
        placemark.properties.set("hintContent", state ? `${title} — ${state}` : title)
      }
      window.addCleanup?.(() => {
        try {
          map.destroy()
        } catch (e) {
          /* карта уже уничтожена */
        }
      })
    })
    .catch((err: unknown) => {
      console.warn("[tmb] Яндекс-карта не инициализирована:", err)
      node.dataset.tmbMapReady = ""
    })
}

// --- источник подложки: OSM (Leaflet) -----------------------------------------

function initOsmMap(node: HTMLElement, canvas: HTMLElement, lat: number, lon: number) {
  loadLeaflet(node.dataset.assets || "/static/tmb/leaflet/")
    .then((L: any) => {
      if (canvasGone(node, canvas)) return
      const map = L.map(canvas, {
        scrollWheelZoom: false,
        attributionControl: true,
        zoomControl: true,
      }).setView([lat, lon], 16)
      L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
        maxZoom: 19,
        attribution: "© OpenStreetMap",
      }).addTo(map)
      const lost = node.dataset.lost === "1"
      const state = node.dataset.state || ""
      const marker = L.circleMarker([lat, lon], lost
        ? { radius: 8, color: "#8a8a8a", weight: 2, dashArray: "3 3", fillOpacity: 0.35 }
        : { radius: 8, color: "#284b63", weight: 2, fillOpacity: 0.6 }).addTo(map)
      const title = node.dataset.title || ""
      if (title) marker.bindPopup(state ? `${title} — ${state}` : title)
      setTimeout(() => map.invalidateSize(), 200)
      window.addCleanup?.(() => map.remove())
    })
    .catch((err: unknown) => {
      console.warn("[tmb] карта не инициализирована:", err)
      node.dataset.tmbMapReady = ""
    })
}

// Мини-карта инициализируется, когда её блок подъезжает к экрану: загрузка
// JavaScript API Яндекса — это сотни килобайт скрипта и десяток мегабайт
// памяти, а на телефоне карта стоит под статьёй (в правой колонке, которая
// уезжает вниз). Без этого API грузился впустую на каждой из 528 карточек.
const MAPS_NEAR_MARGIN = "300px 0px"

let mapsObserver: IntersectionObserver | null = null
const mapStarters = new WeakMap<Element, () => void>()

function whenMapNear(node: HTMLElement, start: () => void): void {
  if (typeof IntersectionObserver === "undefined") {
    start()
    return
  }
  if (!mapsObserver) {
    mapsObserver = new IntersectionObserver(
      (entries) => {
        for (const entry of entries) {
          if (!entry.isIntersecting) continue
          mapsObserver?.unobserve(entry.target)
          const run = mapStarters.get(entry.target)
          mapStarters.delete(entry.target)
          run?.()
        }
      },
      { rootMargin: MAPS_NEAR_MARGIN },
    )
  }
  mapStarters.set(node, start)
  mapsObserver.observe(node)
  window.addCleanup?.(() => mapsObserver?.unobserve(node))
}

function initMaps() {
  fixCityMapLinks()
  const nodes = document.querySelectorAll<HTMLElement>(".tmb-map")
  for (const node of nodes) {
    if (node.dataset.tmbMapReady) continue
    // В разметке две копии карты: на мобиле одна, на десктопе другая
    // (.mobile-only / .desktop-only). Скрытую не трогаем — у неё нулевой
    // размер, и Яндекс-карта в таком контейнере не рисуется.
    if (node.getClientRects().length === 0) continue
    node.dataset.tmbMapReady = "1"
    const lat = Number(node.dataset.lat)
    const lon = Number(node.dataset.lon)
    if (!Number.isFinite(lat) || !Number.isFinite(lon)) continue
    const canvas = node.querySelector<HTMLElement>(".tmb-map-canvas")
    if (!canvas) continue
    whenMapNear(node, () => {
      if (canvasGone(node, canvas)) return
      if (MAP_PROVIDER === "yandex") {
        initYandexMap(node, canvas, lat, lon)
      } else {
        initOsmMap(node, canvas, lat, lon)
      }
    })
  }
}

// Ссылка «На карте города» несёт координаты объекта и зум в query. Но Quartz-SPA
// при переходе переписывает относительные href как `pathname + hash`
// (normalizeRelativeURLs), и `?lat=..&lon=..&z=17` у ссылки пропадает: карточка,
// открытая кликом с карты или из каталога, ведёт на общую карту без зума и без
// объекта в центре. Поэтому на каждом `nav` собираем href заново — абсолютным
// URL, который normalizeRelativeURLs уже не трогает.
function fixCityMapLinks(): void {
  const links = document.querySelectorAll<HTMLAnchorElement>(".tmb-map-link.city")
  for (const link of Array.from(links)) {
    const node = link.closest<HTMLElement>(".tmb-map")
    if (!node) continue
    const lat = Number(node.dataset.lat)
    const lon = Number(node.dataset.lon)
    if (!Number.isFinite(lat) || !Number.isFinite(lon)) continue
    const href = link.getAttribute("href")
    const url = new URL(href || `../${CITY_MAP_SLUG}`, document.baseURI)
    url.searchParams.set("lat", lat.toFixed(6))
    url.searchParams.set("lon", lon.toFixed(6))
    url.searchParams.set("z", String(CITY_MAP_ZOOM))
    link.href = url.href
  }
}

// --- панорама рядом с объектом ------------------------------------------------
// Кнопка «Панорама рядом» стоит под картой (в самом окне карты она мелкая).
// Клик — один вызов ymaps.panorama.locate (на бесплатном тарифе их 100 в сутки),
// найденная панорама открывается в большом модальном плеере.

function openPanorama(player: any, overlay: HTMLElement) {
  try {
    player.destroy()
  } catch (e) {
    /* уже закрыт */
  }
  overlay.remove()
}

function showPanorama(ymaps: any, panorama: any): void {
  const overlay = document.createElement("div")
  overlay.className = "tmb-pano"
  overlay.innerHTML =
    '<div class="tmb-pano-box">' +
    '<button class="tmb-pano-close" type="button" aria-label="Закрыть">×</button>' +
    '<div class="tmb-pano-canvas"></div>' +
    "</div>"
  document.body.appendChild(overlay)
  const canvas = overlay.querySelector(".tmb-pano-canvas") as HTMLElement
  const player = new ymaps.panorama.Player(canvas, panorama, {
    controls: ["zoomControl", "fullscreenControl"],
  })
  const close = () => openPanorama(player, overlay)
  const onKey = (e: KeyboardEvent) => {
    if (e.key === "Escape") close()
  }
  overlay.querySelector(".tmb-pano-close")?.addEventListener("click", close)
  overlay.addEventListener("click", (e) => {
    if (e.target === overlay) close()
  })
  document.addEventListener("keydown", onKey)
  window.addCleanup?.(() => {
    document.removeEventListener("keydown", onKey)
    close()
  })
}

function openPanoramaNear(node: HTMLElement, button: HTMLElement): void {
  if (button.dataset.busy) return
  const lat = Number(node.dataset.lat)
  const lon = Number(node.dataset.lon)
  if (!Number.isFinite(lat) || !Number.isFinite(lon)) return
  const original = button.textContent || "Панорама рядом"
  button.dataset.busy = "1"
  button.textContent = "Ищем панораму…"
  loadYandex()
    .then((ymaps: any) =>
      ymaps.panorama.locate([lat, lon]).then((panoramas: any[]) => ({ ymaps, panoramas })),
    )
    .then(({ ymaps, panoramas }) => {
      delete button.dataset.busy
      button.textContent = original
      if (!panoramas || panoramas.length === 0) {
        button.textContent = "Панорамы рядом нет"
        setTimeout(() => {
          button.textContent = original
        }, 3500)
        return
      }
      showPanorama(ymaps, panoramas[0])
    })
    .catch((err: unknown) => {
      delete button.dataset.busy
      button.textContent = "Панорама недоступна"
      setTimeout(() => {
        button.textContent = original
      }, 3500)
      console.warn("[tmb] панорама не открылась:", err)
    })
}

document.addEventListener("click", (ev) => {
  const target = ev.target as HTMLElement | null
  const button = target?.closest?.(".tmb-map-panorama") as HTMLElement | null
  if (!button) return
  const node = button.closest(".tmb-map") as HTMLElement | null
  if (!node) return
  ev.preventDefault()
  openPanoramaNear(node, button)
})

document.addEventListener("nav", initMaps)

// Копия карты, скрытая на текущей ширине, инициализируется при смене раскладки
// (поворот телефона, окно десктопа).
window.matchMedia("(min-width: 800px)").addEventListener("change", initMaps)


// Мини-карта в боковой колонке: подтягивает Leaflet из локальных ассетов
// (/static/tmb/leaflet/) и рисует маркер по координатам из frontmatter.
//
// Важно: Quartz при SPA-переходе удаляет из <head> всё без data-persist, поэтому
// наш <link> на leaflet.css и <script> помечаем data-persist — иначе после перехода
// скрипт Leaflet уже в window, а стилей нет: панели тайлов перестают быть absolute
// и карта «уезжает» поверх текста.

declare global {
  interface Window {
    __tmbLeaflet?: Promise<any>
  }
}

function absUrl(rel: string): string {
  return new URL(rel, document.baseURI).href
}

function ensureLeafletCss(assets: string): void {
  const cssId = "tmb-leaflet-css"
  const existing = document.getElementById(cssId) as HTMLLinkElement | null
  const href = absUrl(assets + "leaflet.css")
  if (existing) {
    if (existing.href !== href) existing.href = href
    return
  }
  const link = document.createElement("link")
  link.id = cssId
  link.rel = "stylesheet"
  link.href = href
  link.dataset.persist = ""
  document.head.appendChild(link)
}

function loadLeaflet(assets: string): Promise<any> {
  ensureLeafletCss(assets)
  const have = (window as any).L
  if (have) return Promise.resolve(have)
  if (window.__tmbLeaflet) return window.__tmbLeaflet
  window.__tmbLeaflet = new Promise((resolve, reject) => {
    const script = document.createElement("script")
    script.id = "tmb-leaflet-js"
    script.src = absUrl(assets + "leaflet.js")
    script.dataset.persist = ""
    script.onload = () => resolve((window as any).L)
    script.onerror = () => {
      window.__tmbLeaflet = undefined
      reject(new Error("leaflet не загрузился: " + script.src))
    }
    document.head.appendChild(script)
  })
  return window.__tmbLeaflet
}

function initMaps() {
  const nodes = document.querySelectorAll<HTMLElement>(".tmb-map")
  for (const node of nodes) {
    if (node.dataset.tmbMapReady) continue
    node.dataset.tmbMapReady = "1"
    const lat = Number(node.dataset.lat)
    const lon = Number(node.dataset.lon)
    if (!Number.isFinite(lat) || !Number.isFinite(lon)) continue
    const canvas = node.querySelector<HTMLElement>(".tmb-map-canvas")
    if (!canvas) continue
    loadLeaflet(node.dataset.assets || "/static/tmb/leaflet/")
      .then((L: any) => {
        const map = L.map(canvas, {
          scrollWheelZoom: false,
          attributionControl: true,
          zoomControl: true,
        }).setView([lat, lon], 16)
        L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
          maxZoom: 19,
          attribution: "© OpenStreetMap",
        }).addTo(map)
        const marker = L.circleMarker([lat, lon], {
          radius: 8,
          color: "#284b63",
          weight: 2,
          fillOpacity: 0.6,
        }).addTo(map)
        const title = node.dataset.title || ""
        if (title) marker.bindPopup(title)
        setTimeout(() => map.invalidateSize(), 200)
        window.addCleanup?.(() => map.remove())
      })
      .catch((err: unknown) => {
        console.warn("[tmb] карта не инициализирована:", err)
        node.dataset.tmbMapReady = ""
      })
  }
}

document.addEventListener("nav", initMaps)

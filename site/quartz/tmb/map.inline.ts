// Мини-карта в боковой колонке.
//
// Провайдер выбирается в map-config.ts: "yandex" — JavaScript API Яндекс Карт,
// "osm" — Leaflet с тайлами OpenStreetMap (лежит в /static/tmb/leaflet/).
//
// Важно: Quartz при SPA-переходе удаляет из <head> всё без data-persist, поэтому
// подключаемые скрипт и стили помечаем data-persist — иначе после перехода
// скрипт уже загружен, а стилей нет: панели тайлов перестают быть absolute
// и карта «уезжает» поверх текста.

import { MAP_PROVIDER, YANDEX_API_KEY, YANDEX_API_VERSION } from "./map-config"

declare global {
  interface Window {
    __tmbLeaflet?: Promise<any>
    __tmbYmaps?: Promise<any>
  }
}

function absUrl(rel: string): string {
  return new URL(rel, document.baseURI).href
}

// --- источник подложки: Яндекс -------------------------------------------------

function loadYandex(): Promise<any> {
  const have = (window as any).ymaps
  if (have) {
    return new Promise((resolve) => have.ready(() => resolve(have)))
  }
  if (window.__tmbYmaps) return window.__tmbYmaps
  window.__tmbYmaps = new Promise((resolve, reject) => {
    const script = document.createElement("script")
    script.id = "tmb-ymaps-js"
    script.src =
      `https://api-maps.yandex.ru/${YANDEX_API_VERSION}/?apikey=${encodeURIComponent(YANDEX_API_KEY)}` +
      `&lang=ru_RU`
    script.dataset.persist = ""
    script.onload = () => {
      const ym = (window as any).ymaps
      if (!ym) {
        window.__tmbYmaps = undefined
        reject(new Error("ymaps не появился"))
        return
      }
      ym.ready(() => resolve(ym))
    }
    script.onerror = () => {
      window.__tmbYmaps = undefined
      reject(new Error("ymaps не загрузился: " + script.src))
    }
    document.head.appendChild(script)
  })
  return window.__tmbYmaps
}

// Яндекс при создании карты впрыскивает свои стили в <head> обычными <style>.
// Quartz при SPA-переходе удаляет всё без data-persist — карта остаётся без CSS
// (схлопывается в 0x0, видна только строка копирайта). Поэтому помечаем их.
function persistYandexStyles(): void {
  for (const el of Array.from(document.head.querySelectorAll("style"))) {
    if (!el.hasAttribute("data-persist") && (el.textContent || "").includes("ymaps")) {
      el.setAttribute("data-persist", "")
    }
  }
}

// Яндекс добавляет стили порциями (и после загрузки тайлов тоже), поэтому следим
// за <head> и помечаем новые: одноразовый проход ловил не все.
function watchYandexStyles(): void {
  const w = window as any
  if (w.__tmbStyleObserver) return
  const observer = new MutationObserver((mutations) => {
    for (const mutation of mutations) {
      for (const node of Array.from(mutation.addedNodes)) {
        const el = node as HTMLElement
        if (!el || el.nodeType !== 1) continue
        if (el.tagName === "STYLE" && (el.textContent || "").includes("ymaps")) {
          el.setAttribute("data-persist", "")
        }
        el.querySelectorAll?.("style").forEach((s) => {
          if ((s.textContent || "").includes("ymaps")) s.setAttribute("data-persist", "")
        })
      }
    }
  })
  observer.observe(document.head, { childList: true, subtree: true })
  w.__tmbStyleObserver = observer
}

function initYandexMap(node: HTMLElement, canvas: HTMLElement, lat: number, lon: number) {
  loadYandex()
    .then((ymaps: any) => {
      const map = new ymaps.Map(canvas, {
        center: [lat, lon],
        zoom: 16,
        controls: ["zoomControl"],
      })
      persistYandexStyles()
      watchYandexStyles()
      setTimeout(persistYandexStyles, 500)
      const placemark = new ymaps.Placemark(
        [lat, lon],
        {},
        { preset: "islands#darkBlueCircleDotIcon" },
      )
      map.geoObjects.add(placemark)
      const title = node.dataset.title || ""
      if (title) {
        // у 2.1 всплывающую подсказку задаём свойствами, а не в конструкторе
        placemark.properties.set("hintContent", title)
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

function initOsmMap(node: HTMLElement, canvas: HTMLElement, lat: number, lon: number) {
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
    if (MAP_PROVIDER === "yandex") {
      initYandexMap(node, canvas, lat, lon)
    } else {
      initOsmMap(node, canvas, lat, lon)
    }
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


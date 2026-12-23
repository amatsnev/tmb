import { QuartzComponent, QuartzComponentConstructor, QuartzComponentProps } from "../components/types"
import { pathToRoot } from "../util/path"
import { classNames } from "../util/lang"
import style from "./map.scss"
import script from "./map.inline"
import { CITY_MAP_SLUG, CITY_MAP_ZOOM, MAP_PROVIDER } from "./map-config"

type Fm = Record<string, unknown>

const Map: QuartzComponent = (props: QuartzComponentProps) => {
  if (!props) return null
  const { fileData, displayClass } = props
  const fm = (fileData?.frontmatter ?? {}) as Fm
  if (typeof fm.type !== "string") return null
  const coord = fm["координаты"]
  if (!Array.isArray(coord) || coord.length !== 2) return null
  const lat = Number(coord[0])
  const lon = Number(coord[1])
  if (!Number.isFinite(lat) || !Number.isFinite(lon)) return null
  const root = pathToRoot(fileData.slug!)
  const assets = root + "/static/tmb/leaflet/"
  // Обратная дорога на общую карту: открывается на этом объекте (зум квартала),
  // дальше — соседние дома и шаг по улице по кликам в попапах (citymap.inline.ts).
  const cityMapHref =
    `${root}/${CITY_MAP_SLUG}?lat=${lat.toFixed(6)}&lon=${lon.toFixed(6)}&z=${CITY_MAP_ZOOM}`
  const title = String(fm.title ?? "")
  // Утраченное или повреждённое здание на мини-карте — серым маркером.
  const status = typeof fm["статус"] === "string" ? fm["статус"] : ""
  const state = ["утрачено", "руинировано", "аварийное", "пострадало"].includes(status)
    ? status
    : ""
  const lost = state === "утрачено" || state === "руинировано"
  const externalHref =
    MAP_PROVIDER === "yandex"
      ? `https://yandex.ru/maps/?ll=${lon}%2C${lat}&z=17&pt=${lon},${lat}`
      : `https://www.openstreetmap.org/?mlat=${lat}&mlon=${lon}#map=17/${lat}/${lon}`
  const externalLabel =
    MAP_PROVIDER === "yandex" ? "Открыть в Яндекс Картах" : "Открыть на OpenStreetMap"
  return (
    <div
      class={classNames(displayClass, "tmb-map")}
      data-lat={lat}
      data-lon={lon}
      data-title={title}
      data-state={state}
      data-lost={lost ? "1" : ""}
      data-assets={assets}
      data-provider={MAP_PROVIDER}
    >
      <div class="tmb-map-canvas"></div>
      <div class="tmb-map-actions">
        <a class="tmb-map-link city" href={cityMapHref}>
          На карте города
        </a>
        <a class="tmb-map-link external" target="_blank" rel="noopener" href={externalHref}>
          {externalLabel}
        </a>
        {MAP_PROVIDER === "yandex" && (
          <button class="tmb-map-panorama" type="button">
            Панорама рядом
          </button>
        )}
      </div>
    </div>
  )
}

Map.css = style
Map.afterDOMLoaded = script

export default (() => Map) satisfies QuartzComponentConstructor

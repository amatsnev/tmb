import { QuartzComponent, QuartzComponentConstructor, QuartzComponentProps } from "../components/types"
import { pathToRoot } from "../util/path"
import style from "./map.scss"
import script from "./map.inline"

type Fm = Record<string, unknown>

const Map: QuartzComponent = (props: QuartzComponentProps) => {
  if (!props) return null
  const { fileData } = props
  const fm = (fileData?.frontmatter ?? {}) as Fm
  if (typeof fm.type !== "string") return null
  const coord = fm["координаты"]
  if (!Array.isArray(coord) || coord.length !== 2) return null
  const lat = Number(coord[0])
  const lon = Number(coord[1])
  if (!Number.isFinite(lat) || !Number.isFinite(lon)) return null
  const assets = pathToRoot(fileData.slug!) + "/static/tmb/leaflet/"
  const title = String(fm.title ?? "")
  return (
    <div
      class="tmb-map"
      data-lat={lat}
      data-lon={lon}
      data-title={title}
      data-assets={assets}
    >
      <div class="tmb-map-canvas"></div>
      <a
        class="tmb-map-link external"
        target="_blank"
        rel="noopener"
        href={`https://www.openstreetmap.org/?mlat=${lat}&mlon=${lon}#map=17/${lat}/${lon}`}
      >
        Открыть на OpenStreetMap
      </a>
    </div>
  )
}

Map.css = style
Map.afterDOMLoaded = script

export default (() => Map) satisfies QuartzComponentConstructor

import { QuartzComponent, QuartzComponentConstructor, QuartzComponentProps } from "../components/types"
import { pathToRoot } from "../util/path"
import style from "./buildingmap.scss"
import script from "./buildingmap.inline"
import { MAP_PROVIDER } from "./map-config"

// Карта зданий (страница «Карта зданий»): рисуется только на страницах,
// у которых во frontmatter стоит `карта_зданий: true`. Данные —
// /static/tmb/building-map.json (собирает `tmb gen` из tools/tmb_buildings.py),
// фильтр «все / с фото / без фото», ссылки на карточки — по contentIndex.json.

type Fm = Record<string, unknown>

const BuildingMap: QuartzComponent = (props: QuartzComponentProps) => {
  if (!props) return null
  const { fileData } = props
  const fm = (fileData?.frontmatter ?? {}) as Fm
  if (!fm["карта_зданий"]) return null
  const root = pathToRoot(fileData.slug!)
  return (
    <div
      class="tmb-bm"
      data-root={root}
      data-assets={root + "/static/tmb/"}
      data-provider={MAP_PROVIDER}
    >
      <div class="tmb-bm-panel">
        <span class="tmb-bm-label">Показывать:</span>
        <label>
          <input class="tmb-bm-mode" type="radio" name="tmb-bm-mode" value="all" checked /> все
        </label>
        <label>
          <input class="tmb-bm-mode" type="radio" name="tmb-bm-mode" value="photo" /> с фото
        </label>
        <label>
          <input class="tmb-bm-mode" type="radio" name="tmb-bm-mode" value="nophoto" /> без фото
        </label>
        <span class="tmb-bm-count"></span>
      </div>
      <div class="tmb-bm-canvas"></div>
      <div class="tmb-bm-status"></div>
    </div>
  )
}

BuildingMap.css = style
BuildingMap.afterDOMLoaded = script

export default (() => BuildingMap) satisfies QuartzComponentConstructor

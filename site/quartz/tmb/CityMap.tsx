import { QuartzComponent, QuartzComponentConstructor, QuartzComponentProps } from "../components/types"
import { pathToRoot } from "../util/path"
import style from "./citymap.scss"
import script from "./citymap.inline"
import { MAP_PROVIDER } from "./map-config"

// Общая карта Тамбова (страница «Карта Тамбова»): рисуется только на страницах,
// у которых во frontmatter стоит `карта: true`. Слои — объекты города
// (/static/tmb/building-map.json, `tmb_buildings.build_map`), наши снимки,
// PastVu и утраченные здания (/static/tmb/photo-map.json, `tmb_photo.build_map`).
// Ссылки на карточки — по /static/contentIndex.json Quartz-а.

type Fm = Record<string, unknown>

const CityMap: QuartzComponent = (props: QuartzComponentProps) => {
  if (!props) return null
  const { fileData } = props
  const fm = (fileData?.frontmatter ?? {}) as Fm
  if (!fm["карта"]) return null
  const root = pathToRoot(fileData.slug!)
  return (
    <div
      class="tmb-cm"
      data-root={root}
      data-assets={root + "/static/tmb/"}
      data-provider={MAP_PROVIDER}
    >
      <div class="tmb-cm-panel">
        <div class="tmb-cm-filter">
          <span class="tmb-cm-label">Годы:</span>
          <span class="tmb-cm-years">…</span>
          <input class="tmb-cm-from" type="range" min="1800" max="2030" step="1" value="1800" />
          <input class="tmb-cm-to" type="range" min="1800" max="2030" step="1" value="2030" />
          <button class="tmb-cm-reset" type="button">все</button>
        </div>
        <div class="tmb-cm-layers">
          <label><input class="tmb-cm-objects" type="checkbox" checked /> объекты</label>
          <label><input class="tmb-cm-photos" type="checkbox" checked /> наши фото</label>
          <label><input class="tmb-cm-pastvu" type="checkbox" /> PastVu</label>
          <label><input class="tmb-cm-lost" type="checkbox" /> утраченные здания</label>
        </div>
        <div class="tmb-cm-modes">
          <span class="tmb-cm-label">Объекты:</span>
          <label>
            <input class="tmb-cm-mode" type="radio" name="tmb-cm-mode" value="all" checked /> все
          </label>
          <label>
            <input class="tmb-cm-mode" type="radio" name="tmb-cm-mode" value="photo" /> с фото
          </label>
          <label>
            <input class="tmb-cm-mode" type="radio" name="tmb-cm-mode" value="nophoto" /> без фото
          </label>
        </div>
        <div class="tmb-cm-basemaps">
          <span class="tmb-cm-label">Подложка:</span>
          <label>
            <input class="tmb-cm-basemap" type="radio" name="tmb-cm-basemap" value="yandex" /> Яндекс
          </label>
          <label>
            <input class="tmb-cm-basemap" type="radio" name="tmb-cm-basemap" value="osm" /> OSM без
            магазинов
          </label>
        </div>
        <span class="tmb-cm-count"></span>
      </div>
      <div class="tmb-cm-canvas"></div>
      <div class="tmb-cm-status"></div>
    </div>
  )
}

CityMap.css = style
CityMap.afterDOMLoaded = script

export default (() => CityMap) satisfies QuartzComponentConstructor

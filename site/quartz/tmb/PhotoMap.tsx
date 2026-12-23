import { QuartzComponent, QuartzComponentConstructor, QuartzComponentProps } from "../components/types"
import { pathToRoot } from "../util/path"
import style from "./photomap.scss"
import script from "./photomap.inline"
import { MAP_PROVIDER } from "./map-config"

// Карта старых фотографий (страница «Фотокарта»): рисуется только на страницах,
// у которых во frontmatter стоит `фотокарта: true`. Данные — /static/tmb/photo-map.json
// (собирает `tmb photo map` из карточек класса «фотография» и кэша PastVu),
// ссылки на карточки — по /static/contentIndex.json, чтобы не повторять slugify Quartz.

type Fm = Record<string, unknown>

const PhotoMap: QuartzComponent = (props: QuartzComponentProps) => {
  if (!props) return null
  const { fileData } = props
  const fm = (fileData?.frontmatter ?? {}) as Fm
  if (!fm["фотокарта"]) return null
  const root = pathToRoot(fileData.slug!)
  return (
    <div
      class="tmb-pm"
      data-root={root}
      data-assets={root + "/static/tmb/"}
      data-provider={MAP_PROVIDER}
    >
      <div class="tmb-pm-panel">
        <div class="tmb-pm-filter">
          <span class="tmb-pm-label">Годы:</span>
          <span class="tmb-pm-years">…</span>
          <input class="tmb-pm-from" type="range" min="1800" max="2030" step="1" value="1800" />
          <input class="tmb-pm-to" type="range" min="1800" max="2030" step="1" value="2030" />
          <button class="tmb-pm-reset" type="button">все</button>
        </div>
        <div class="tmb-pm-layers">
          <label><input class="tmb-pm-photos" type="checkbox" checked /> наши фото</label>
          <label><input class="tmb-pm-pastvu" type="checkbox" /> слой PastVu</label>
          <label><input class="tmb-pm-lost" type="checkbox" /> утраченные здания</label>
          <label><input class="tmb-pm-objects" type="checkbox" /> объекты без фото</label>
          <span class="tmb-pm-count"></span>
        </div>
      </div>
      <div class="tmb-pm-canvas"></div>
      <div class="tmb-pm-status"></div>
    </div>
  )
}

PhotoMap.css = style
PhotoMap.afterDOMLoaded = script

export default (() => PhotoMap) satisfies QuartzComponentConstructor

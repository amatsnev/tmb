import { QuartzComponent, QuartzComponentConstructor, QuartzComponentProps } from "../components/types"
import { pathToRoot } from "../util/path"
import style from "./mobileguide.scss"
import script from "./mobileguide.inline"

// Страница «Мобильный гид» (данные/служебное/Мобильный гид.md, `гид: true`):
// список объектов «Мобильного гида» администрации города с плеером у каждого
// и картой. Данные — site/static/tmb/guide.json (`tmb gen`), звук —
// site/static/tmb/audio/gid-<код>.m4a (`tmb mobgid --audio`).
// Разметку списка и карту строит mobileguide.inline.ts: 45 объектов в HTML
// страницы не пишем — они приходят JSON-ом и рисуются по месту.
const MobileGuide: QuartzComponent = (props: QuartzComponentProps) => {
  if (!props) return null
  const fm = (props.fileData?.frontmatter ?? {}) as Record<string, unknown>
  if (!fm["гид"]) return null
  const root = pathToRoot(props.fileData.slug!)
  return (
    <div class="tmb-guide" data-root={root} data-assets={root + "/static/tmb/"}>
      <div class="tmb-guide-bar">
        <button class="tmb-guide-near" type="button">
          Рядом со мной
        </button>
        <button class="tmb-guide-playall" type="button">
          Слушать подряд
        </button>
        <span class="tmb-guide-count"></span>
      </div>
      <div class="tmb-guide-map"></div>
      <div class="tmb-guide-status"></div>
      <ol class="tmb-guide-list"></ol>
    </div>
  )
}

MobileGuide.css = style
MobileGuide.afterDOMLoaded = script

export default (() => MobileGuide) satisfies QuartzComponentConstructor

import { QuartzComponent, QuartzComponentConstructor } from "../components/types"
import style from "./garland.scss"
import script from "./garland.inline"
import { inNewYearSeason } from "./garland-season"

// Новогодняя гирлянда вверху каждой страницы (сезон — garland-season.ts).
//
// В HTML остаётся только пустой контейнер, а шнур и лампочки рисует
// garland.inline.ts: их геометрия зависит от ширины окна, и держать по сорок
// лампочек в полутора тысячах страниц незачем. Стоит в шапке сайта
// (quartz.layout.ts → sharedPageComponents.header) — значит на всех страницах,
// включая главную, списки и 404.
//
// Полоса фиксированная, но в пустом поле над содержимым (см. garland.scss):
// вёрстку не сдвигает и ничего не перекрывает.
const Garland: QuartzComponent = () => {
  // После 13 января контейнер не отдаём вовсе — в пересобранных страницах
  // гирлянды нет ни в HTML, ни в DOM.
  if (!inNewYearSeason()) return null
  return <div class="tmb-garland" aria-hidden="true"></div>
}

Garland.css = style
Garland.afterDOMLoaded = script

export default (() => Garland) satisfies QuartzComponentConstructor

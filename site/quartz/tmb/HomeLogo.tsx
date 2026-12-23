import { QuartzComponent, QuartzComponentConstructor, QuartzComponentProps } from "../components/types"
import { pathToRoot } from "../util/path"
import style from "./logo.scss"

// Крупная иконка сайта на главной странице — над заголовком «Вики по истории
// Тамбова». На остальных страницах не рисуется.
const HomeLogo: QuartzComponent = ({ fileData }: QuartzComponentProps) => {
  if (fileData.slug !== "index") return null
  const root = pathToRoot(fileData.slug!)
  return (
    <img class="tmb-logo-hero" src={root + "/static/icon.png"} alt="" width={112} height={112} />
  )
}

HomeLogo.css = style

export default (() => HomeLogo) satisfies QuartzComponentConstructor

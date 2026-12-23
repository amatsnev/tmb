import { QuartzComponent, QuartzComponentConstructor, QuartzComponentProps } from "../components/types"
import { pathToRoot } from "../util/path"
import { classNames } from "../util/lang"
import { i18n } from "../i18n"
import style from "./logo.scss"

// Шапка сайта — вместо штатного PageTitle: та же ссылка на главную, но слева от
// названия иконка сайта (site/static/icon.png, она же favicon).
const PageTitle: QuartzComponent = ({ fileData, cfg, displayClass }: QuartzComponentProps) => {
  const title = cfg?.pageTitle ?? i18n(cfg.locale).propertyDefaults.title
  const root = pathToRoot(fileData.slug!)
  return (
    <h2 class={classNames(displayClass, "page-title")}>
      <a href={root} class="tmb-logo-link">
        <img class="tmb-logo" src={root + "/static/icon.png"} alt="" width={32} height={32} />
        <span>{title}</span>
      </a>
    </h2>
  )
}

PageTitle.css = style

export default (() => PageTitle) satisfies QuartzComponentConstructor

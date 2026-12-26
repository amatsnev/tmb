import { PageLayout, SharedLayout } from "./quartz/cfg"
import * as Component from "./quartz/components"
import { QuartzComponentProps } from "./quartz/components/types"
import { simplifySlug } from "./quartz/util/path"
import Infobox from "./quartz/tmb/Infobox"
import Map from "./quartz/tmb/Map"
import CityMap from "./quartz/tmb/CityMap"
import MobileGuide from "./quartz/tmb/MobileGuide"
import Audioguide from "./quartz/tmb/Audioguide"
import PageTitle from "./quartz/tmb/PageTitle"
import Home from "./quartz/tmb/Home"
import Footer from "./quartz/tmb/Footer"
import Garland from "./quartz/tmb/Garland"

// На главной свой заголовок и обложка (Home): штатные заголовок статьи,
// хлебные крошки и строка «дата · время чтения» там не нужны.
const notIndex = (page: { fileData: { slug?: string } }) => page.fileData.slug !== "index"

// Граф связей рисуется глубиной 1 — текущая страница и её соседи. На «хабах»
// окрестность разрастается до почти всей вики: «Каталог» ссылается на 1385
// карточек из 1399 (1388 узлов, pixi.js кладёт секунды на их подписи),
// «Викификатор» — 1154, списки — 500+, крупные улицы — 100–160. Поэтому граф
// показываем только там, где степень страницы (исходящие + входящие ссылки) не
// больше порога. Выше 60 — 18 страниц из 1399; у 1359 карточек окрестность 3–10.
const GRAPH_MAX_DEGREE = 60

// (обычный объект, а не Map: имя Map в этом файле занято компонентом Map из tmb/)
let backlinkCounts: Record<string, number> | null = null
function backlinksOf(allFiles: QuartzComponentProps["allFiles"]): Record<string, number> {
  if (!backlinkCounts) {
    const counts: Record<string, number> = Object.create(null)
    for (const file of allFiles) {
      for (const link of file.links ?? []) {
        counts[link] = (counts[link] ?? 0) + 1
      }
    }
    backlinkCounts = counts
  }
  return backlinkCounts
}

const graphFits = ({ fileData, allFiles }: QuartzComponentProps): boolean => {
  const slug = fileData.slug
  if (!slug) return false
  const out = fileData.links?.length ?? 0
  const back = backlinksOf(allFiles)[simplifySlug(slug)] ?? 0
  return out + back <= GRAPH_MAX_DEGREE
}

// components shared across all pages
export const sharedPageComponents: SharedLayout = {
  head: Component.Head(),
  // Новогодняя гирлянда вверху каждой страницы (сезон — tmb/garland-season.ts:
  // с 1 декабря по 13 января, дальше компонент не отдаёт даже контейнер).
  header: [Garland()],
  afterBody: [],
  // Подвал свой (tmb/Footer): вместо «Quartz v…» и чужих ссылок на GitHub и Discord
  // Quartz — версия данных (дата последнего обновления карточек), их число и ссылки
  // на «О проекте» и исходники.
  footer: Footer({
    repo: "https://github.com/amatsnev/tmb",
  }),
}

// components for pages that display a single page (e.g. a single note)
export const defaultContentPageLayout: PageLayout = {
  beforeBody: [
    Home(),
    Component.ConditionalRender({
      component: Component.Breadcrumbs(),
      condition: notIndex,
    }),
    Component.ConditionalRender({
      component: Component.ArticleTitle(),
      condition: notIndex,
    }),
    Component.ConditionalRender({
      component: Component.ContentMeta(),
      condition: notIndex,
    }),
    Component.TagList(),
    // Плашка «Аудиогид» — сразу под шапкой карточки, если в поле `аудиогид`
    // есть ссылки на экспонаты «Артефакта» (`tmb artefact`).
    Audioguide(),
    // На телефоне инфобокс и карта стоят в правой колонке (она уезжает под
    // статью и там сжимается в ряд) — поэтому на мобиле они рендерятся здесь,
    // сразу под заголовком, а на десктопе остаются в правой колонке.
    Component.MobileOnly(Infobox()),
    Component.MobileOnly(Map()),
    CityMap(),
    // Страница «Мобильный гид» (`гид: true`): список объектов со звуком и картой.
    MobileGuide(),
  ],
  left: [
    PageTitle(),
    Component.MobileOnly(Component.Spacer()),
    Component.Flex({
      components: [
        {
          Component: Component.Search(),
          grow: true,
        },
        { Component: Component.Darkmode() },
        { Component: Component.ReaderMode() },
      ],
    }),
    Component.Explorer(),
  ],
  right: [
    Component.DesktopOnly(Infobox()),
    Component.DesktopOnly(Map()),
    Component.DesktopOnly(Component.TableOfContents()),
    Component.Backlinks(),
    Component.ConditionalRender({
      component: Component.Graph({ localGraph: { showTags: false } }),
      condition: graphFits,
    }),
  ],
}

// components for pages that display lists of pages  (e.g. tags or folders)
export const defaultListPageLayout: PageLayout = {
  beforeBody: [
    Component.Breadcrumbs(),
    Component.ArticleTitle(),
    Component.ContentMeta(),
  ],
  left: [
    PageTitle(),
    Component.MobileOnly(Component.Spacer()),
    Component.Flex({
      components: [
        {
          Component: Component.Search(),
          grow: true,
        },
        { Component: Component.Darkmode() },
      ],
    }),
    Component.Explorer(),
  ],
  right: [],
}

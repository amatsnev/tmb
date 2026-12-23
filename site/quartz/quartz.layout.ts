import { PageLayout, SharedLayout } from "./quartz/cfg"
import * as Component from "./quartz/components"
import Infobox from "./quartz/tmb/Infobox"
import Map from "./quartz/tmb/Map"
import CityMap from "./quartz/tmb/CityMap"
import Audioguide from "./quartz/tmb/Audioguide"
import PageTitle from "./quartz/tmb/PageTitle"
import HomeLogo from "./quartz/tmb/HomeLogo"

// components shared across all pages
export const sharedPageComponents: SharedLayout = {
  head: Component.Head(),
  header: [],
  afterBody: [],
  footer: Component.Footer({
    links: {
      GitHub: "https://github.com/jackyzha0/quartz",
      "Discord Community": "https://discord.gg/cRFFHYye7t",
    },
  }),
}

// components for pages that display a single page (e.g. a single note)
export const defaultContentPageLayout: PageLayout = {
  beforeBody: [
    HomeLogo(),
    Component.ConditionalRender({
      component: Component.Breadcrumbs(),
      condition: (page) => page.fileData.slug !== "index",
    }),
    Component.ArticleTitle(),
    Component.ContentMeta(),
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
    Component.Graph(),
  ],
}

// components for pages that display lists of pages  (e.g. tags or folders)
export const defaultListPageLayout: PageLayout = {
  beforeBody: [
    HomeLogo(),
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

import { QuartzConfig } from "./quartz/cfg"
import * as Plugin from "./quartz/plugins"
import { TmbReferences } from "./quartz/tmb/plugins/references"
import { TmbRelativeAssets } from "./quartz/tmb/plugins/relativeAssets"
import { TmbMetrika } from "./quartz/tmb/plugins/metrika"

/**
 * Quartz 4 Configuration
 *
 * See https://quartz.jzhao.xyz/configuration for more information.
 */
const config: QuartzConfig = {
  configuration: {
    pageTitle: "Вики по истории Тамбова",
    pageTitleSuffix: "",
    enableSPA: true,
    enablePopovers: true,
    // Штатные провайдеры Quartz (plausible и прочие) не подключены: посетителей
    // считает «Яндекс.Метрика» — свой плагин TmbMetrika (номер счётчика в
    // site/quartz/tmb/plugins/metrika.ts).
    analytics: null,
    locale: "ru-RU",
    baseUrl: "192.168.155.31",
    ignorePatterns: ["private", "templates", ".obsidian", "raw", "node_modules"],
    defaultDateType: "modified",
    theme: {
      fontOrigin: "googleFonts",
      cdnCaching: true,
      typography: {
        // Только те начертания, что реально используются: было три семейства
        // с курсивом (42 файла woff2 и блокирующий CSS с fonts.googleapis.com),
        // стало — без курсивов и лишних весов.
        header: { name: "Schibsted Grotesk", weights: [400, 700] },
        body: { name: "Source Sans Pro", weights: [400, 600], includeItalic: false },
        code: { name: "IBM Plex Mono", weights: [400] },
      },
      colors: {
        lightMode: {
          light: "#faf8f8",
          lightgray: "#e5e5e5",
          gray: "#b8b8b8",
          darkgray: "#4e4e4e",
          dark: "#2b2b2b",
          secondary: "#284b63",
          tertiary: "#84a59d",
          highlight: "rgba(143, 159, 169, 0.15)",
          textHighlight: "#fff23688",
        },
        darkMode: {
          light: "#161618",
          lightgray: "#393639",
          gray: "#646464",
          darkgray: "#d4d4d4",
          dark: "#ebebec",
          secondary: "#7b97aa",
          tertiary: "#84a59d",
          highlight: "rgba(143, 159, 169, 0.15)",
          textHighlight: "#b3aa0288",
        },
      },
    },
  },
  plugins: {
    transformers: [
      Plugin.FrontMatter(),
      Plugin.CreatedModifiedDate({
        priority: ["frontmatter", "git", "filesystem"],
      }),
      Plugin.SyntaxHighlighting({
        theme: {
          light: "github-light",
          dark: "github-dark",
        },
        keepBackground: false,
      }),
      // mermaid выключен: в данные/ нет ни одного блока ```mermaid, а его скрипт
      // (5,5 КБ инлайном) и preconnect на cdnjs грузились на каждой странице.
      // Появились диаграммы — верните `mermaid: true`.
      Plugin.ObsidianFlavoredMarkdown({ enableInHtmlEmbed: false, mermaid: false }),
      Plugin.GitHubFlavoredMarkdown(),
      Plugin.TableOfContents(),
      Plugin.CrawlLinks({ markdownLinkResolution: "shortest" }),
      TmbRelativeAssets(),
      Plugin.Description(),
      // LaTeX (KaTeX) не подключён: в данные/ нет ни одной формулы (`$…$`, `\(`,
      // `\begin{`), а его CSS с jsdelivr (23 КБ) и copy-tex.min.js — два
      // блокирующих внешних запроса на каждой странице. Понадобятся формулы —
      // верните строку: Plugin.Latex({ renderEngine: "katex" }).
      TmbReferences(),
      TmbMetrika(),
    ],
    filters: [Plugin.RemoveDrafts()],
    emitters: [
      Plugin.AliasRedirects(),
      Plugin.ComponentResources(),
      Plugin.ContentPage(),
      Plugin.FolderPage(),
      Plugin.TagPage(),
      Plugin.ContentIndex({
        enableSiteMap: true,
        enableRSS: true,
      }),
      Plugin.Assets(),
      Plugin.Static(),
      Plugin.Favicon(),
      Plugin.NotFoundPage(),
      // Comment out CustomOgImages to speed up build time
      // Plugin.CustomOgImages(),
    ],
  },
}

export default config

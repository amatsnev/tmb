import { QuartzTransformerPlugin } from "../../plugins/types"
import { visit } from "unist-util-visit"
import { Element, Root } from "hast"
import {
  FullSlug,
  joinSegments,
  pathToRoot,
  resolveRelative,
  slugifyFilePath,
} from "../../util/path"

const SRC_TAGS = new Set(["img", "video", "audio", "iframe", "source"])

/**
 * Относительные картинки карточек. По контракту (`SCHEMA.md`) поле `файл` и
 * ссылка на снимок — путь от папки карточки (`файлы/F-0001.jpg`), как в Obsidian.
 * `CrawlLinks` считает такую ссылку путём от корня хранилища и превращает в
 * `../файлы/F-0001.jpg` (от страницы `/фотографии/…` это `/файлы/…` — 404),
 * хотя `Assets` кладёт файл в `/фотографии/файлы/F-0001.jpg`.
 *
 * Чиним только там, где файл действительно лежит рядом с карточкой (есть в
 * `allSlugs`): ссылка пересчитывается на `путь_до_корня + папка_карточки/файл`.
 */
export const TmbRelativeAssets: QuartzTransformerPlugin = () => {
  return {
    name: "TmbRelativeAssets",
    htmlPlugins(ctx) {
      const assets = new Set(ctx.allSlugs)
      return [
        () => {
          return (tree: Root, file) => {
            const slug = file.data.slug as FullSlug | undefined
            if (!slug) return
            const folder = slug.split("/").slice(0, -1).join("/")
            if (!folder) return
            const root = pathToRoot(slug)
            const prefix = root === "." ? "./" : root + "/"

            visit(tree, "element", (node: Element) => {
              if (!node.tagName || !SRC_TAGS.has(node.tagName)) return
              const src = node.properties?.src
              if (typeof src !== "string" || !src.startsWith(prefix)) return
              const rel = src.slice(prefix.length)
              if (!rel) return
              const candidate = slugifyFilePath(joinSegments(folder, rel) as FullSlug)
              if (!assets.has(candidate)) return
              node.properties.src = resolveRelative(slug, candidate)
            })
          }
        },
      ]
    },
  }
}

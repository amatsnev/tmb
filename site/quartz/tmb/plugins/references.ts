import { QuartzTransformerPlugin } from "../../plugins/types"
import { visit } from "unist-util-visit"
import { Element, Root } from "hast"

function toText(node: Element): string {
  let out = ""
  const walk = (n: any) => {
    if (!n) return
    if (n.type === "text") out += n.value
    if (Array.isArray(n.children)) n.children.forEach(walk)
  }
  walk(node)
  return out.trim()
}

/**
 * Сноски-источники: клик по номеру ведёт сразу на карточку источника,
 * а не к списку сносок. Английский заголовок «Footnotes» убираем — у нас
 * в карточке свой раздел «## Источники».
 */
export const TmbReferences: QuartzTransformerPlugin = () => {
  return {
    name: "TmbReferences",
    htmlPlugins() {
      return [
        () => {
          return (tree: Root) => {
            const sourceByFn = new Map<string, { href: string; label: string }>()

            visit(tree, "element", (node: Element) => {
              const id = node.properties?.id
              if (node.tagName !== "li" || typeof id !== "string") return
              if (!id.startsWith("user-content-fn-")) return
              // предпочитаем внешнюю ссылку (Википедия, Викиданные, Соборы.ру) —
              // на неё и должен вести клик по сноске; если внешней нет, берём внутреннюю
              let external: { href: string; label: string } | null = null
              let internal: { href: string; label: string } | null = null
              visit(node, "element", (child: Element) => {
                if (child.tagName !== "a") return
                const href = child.properties?.href
                if (typeof href !== "string" || href.startsWith("#")) return
                const item = { href, label: toText(child) }
                if (/^https?:\/\//.test(href)) {
                  if (!external) external = item
                } else if (!internal) {
                  internal = item
                }
              })
              const found = external ?? internal
              if (found) sourceByFn.set(id, found)
            })

            visit(tree, "element", (node: Element) => {
              if (node.tagName !== "a" || !node.properties) return
              if (!("dataFootnoteRef" in node.properties)) return
              const href = node.properties.href
              if (typeof href !== "string" || !href.startsWith("#")) return
              const target = sourceByFn.get(href.slice(1))
              if (!target) return
              node.properties.href = target.href
              node.properties.title = `Источник: ${target.label}`
              const classes = Array.isArray(node.properties.className)
                ? node.properties.className
                : []
              node.properties.className = [...classes, "tmb-ref"]
            })

            visit(tree, "element", (node: Element, index, parent) => {
              if (
                node.tagName === "h2" &&
                node.properties?.id === "footnote-label" &&
                parent &&
                typeof index === "number"
              ) {
                parent.children.splice(index, 1)
                return index
              }
            })
          }
        },
      ]
    },
  }
}

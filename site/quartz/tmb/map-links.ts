// Общие помощники карт («Фотокарта», «Карта зданий»): экранирование HTML и
// ссылки на карточки по /static/contentIndex.json Quartz-а — логику slugify
// на Python не повторяем.

import { absUrl } from "./map-loader"

export function escapeHtml(text: string): string {
  return String(text)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
}

export async function loadIndex(assets: string): Promise<Record<string, any>> {
  try {
    // версия сборки (?v=) — та же, что у contentIndex.json в HTML: иначе карта
    // какое-то время читала бы индекс из кеша (GitHub Pages: max-age=600)
    const build =
      document.querySelector('meta[name="tmb-build"]')?.getAttribute("content") || ""
    const url = absUrl(assets + "../contentIndex.json") + (build ? `?v=${build}` : "")
    const resp = await fetch(url, { cache: "force-cache" })
    if (!resp.ok) return {}
    return await resp.json()
  } catch (err) {
    console.warn("[tmb] contentIndex.json не прочитан:", err)
    return {}
  }
}

// Карточка → slug: сегмент пути карточки в Quartz — её имя файла, пробелы в дефисы.
// Точное правило sluggify из Quartz повторяем только для частых случаев.
export function titleToSlug(title: string, bySegment: Map<string, string>): string | null {
  const key = title
    .replace(/\s+/g, "-")
    .replace(/&/g, "-and-")
    .replace(/%/g, "-percent")
    .replace(/\?/g, "")
    .replace(/#/g, "")
  return bySegment.get(key) ?? bySegment.get(title) ?? null
}

export function buildIndex(index: Record<string, any>): Map<string, string> {
  const bySegment = new Map<string, string>()
  for (const slug of Object.keys(index)) {
    const segment = slug.split("/").pop() || slug
    bySegment.set(segment, slug)
  }
  return bySegment
}

export function linkHtml(assetRoot: string, slug: string | null, text: string): string {
  const label = escapeHtml(text)
  if (!slug) return label
  const href = new URL(assetRoot + slug, document.baseURI).href
  return `<a class="internal" href="${href}">${label}</a>`
}
